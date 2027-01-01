"""item 25：再平衡规则引擎、规则回测、HTML 渲染与配置加载测试。"""

from __future__ import annotations

import contextlib
import io
import json
import math
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fund_portfolio.rebalance_rules import (
    BACKTEST_STRATEGY_ORDER,
    DEFAULT_RULES,
    DEFAULT_RULES_PATH,
    DEFAULT_VALUATION_PATH,
    DISCLAIMER,
    backtest_rebalance_rules,
    evaluate_rebalance_rules,
    load_rebalance_rules,
    main,
    render_rebalance_rules_html,
)

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


def make_eval(
    buckets: dict[str, tuple[float, float]],
    *,
    model_id: str = "8a",
    positions: list[dict] | None = None,
    total_value: float | None = None,
) -> dict:
    """构造 holdings.evaluate_holdings 形状的测试输入。

    buckets: {桶名: (目标权重, 当前市值)}
    """
    total = sum(val for _, val in buckets.values()) if total_value is None else total_value
    rows = []
    for name, (target, value) in buckets.items():
        cur_w = (value / total) if total > 0 else 0.0
        diff = total * target - value
        rows.append(
            {
                "bucket": name,
                "target_weight": target,
                "current_weight": cur_w,
                "target_value": round(total * target, 2),
                "current_value": round(value, 2),
                "raw_diff": round(diff, 2),
                "diff": round(diff, 2),
                "deviation": cur_w - target,
                "deviation_pct_points": (cur_w - target) * 100,
                "action": "hold",
                "held_codes": [],
                "fund_hint": "",
            }
        )
    return {
        "model": {"id": model_id, "name": "测试模型", "targets": {k: v[0] for k, v in buckets.items()}},
        "buckets": rows,
        "positions": positions or [],
        "summary": {
            "total_market_value": round(total, 2),
            "total_value": round(total, 2),
            "added_cash": 0.0,
        },
        "warnings": [],
    }


def simple_rules(**overrides) -> dict:
    rules = {
        "valuation_rules": {"enabled": False},
        "cooldown": {"enabled": False},
    }
    rules.update(overrides)
    return rules


class TestRulesConfig(unittest.TestCase):
    def test_default_rules_and_json_loadable(self) -> None:
        raw = json.loads(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))
        loaded = load_rebalance_rules()
        for key in (
            "bands",
            "min_trade_amount",
            "min_trade_weight",
            "new_cash_policy",
            "valuation_rules",
            "turnover_cap",
            "cooldown",
            "fee_notes",
            "lot_notes",
            "max_single_fund_weight",
        ):
            self.assertIn(key, raw)
            self.assertIn(key, loaded)
            self.assertIn(key, DEFAULT_RULES)
        self.assertEqual(raw["bands"]["mode"], "either")
        self.assertAlmostEqual(raw["min_trade_amount"], 200.0)
        self.assertAlmostEqual(raw["new_cash_policy"]["reserve_ratio"], 0.0)
        self.assertIn("021550", " ".join(loaded["fee_notes"]))
        self.assertIn("1.50%", " ".join(loaded["fee_notes"]))
        self.assertTrue(loaded["valuation_rules"]["enabled"])
        self.assertIn("红利", loaded["valuation_rules"]["block_high_buckets"])
        self.assertIn("纳斯达克100", loaded["valuation_rules"]["warn_only_buckets"])
        self.assertIn("黄金", loaded["valuation_rules"]["not_applicable_buckets"])

    def test_load_explicit_path_and_bad_path_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "rules.json"
            path.write_text(json.dumps({"rules_version": "test-x", "min_trade_amount": 500}), encoding="utf-8")
            loaded = load_rebalance_rules(path)
            self.assertEqual(loaded["rules_version"], "test-x")
            self.assertEqual(loaded["min_trade_amount"], 500)
            self.assertIn("bands", loaded)
        result = evaluate_rebalance_rules(make_eval({"A": (1.0, 1000)}), rules="/nonexistent/rules.json")
        self.assertTrue(any("DEFAULT_RULES" in w or "回退" in w for w in result["warnings"]))

    def test_malformed_rules_are_coerced_with_warnings(self) -> None:
        result = evaluate_rebalance_rules(
            make_eval({"A": (1.0, 1000)}),
            rules={"bands": {"mode": "weird", "absolute": -1}, "min_trade_weight": 99, "cooldown": {"days": -5}},
        )
        self.assertTrue(result["warnings"])
        self.assertEqual(result["rules"]["bands"]["mode"], "either")
        self.assertAlmostEqual(result["rules"]["bands"]["absolute"], 0.05)


class TestBandsAndMinTrade(unittest.TestCase):
    def test_absolute_band_trigger_and_no_trigger(self) -> None:
        # 偏离 6% > 5% -> 卖出 A 买入 B
        hit = evaluate_rebalance_rules(make_eval({"A": (0.5, 5600), "B": (0.5, 4400)}), rules=simple_rules())
        self.assertTrue(hit["summary"]["action_required"])
        by_b = {a["bucket"]: a for a in hit["actions"]}
        self.assertEqual(by_b["A"]["action"], "sell")
        self.assertEqual(by_b["B"]["action"], "buy")
        self.assertAlmostEqual(by_b["A"]["amount"], 600.0)
        self.assertAlmostEqual(hit["summary"]["buy_total"], hit["summary"]["sell_total"])
        self.assertTrue(any("带宽" in c for c in by_b["A"]["checks"]))
        # 偏离 2% < 5% -> 不动
        no_hit = evaluate_rebalance_rules(make_eval({"A": (0.5, 5200), "B": (0.5, 4800)}), rules=simple_rules())
        self.assertFalse(no_hit["summary"]["action_required"])
        self.assertTrue(all(a["action"] == "hold" for a in no_hit["actions"]))
        self.assertAlmostEqual(no_hit["summary"]["buy_total"], 0.0)
        self.assertAlmostEqual(no_hit["summary"]["sell_total"], 0.0)

    def test_relative_band_mode(self) -> None:
        # 目标 5%，当前 8%：绝对偏离 3% < 5%，相对偏离 60% > 25%
        ev = make_eval({"A": (0.05, 800), "B": (0.05, 200), "C": (0.90, 9000)})
        either = evaluate_rebalance_rules(ev, rules=simple_rules())
        by_b = {a["bucket"]: a for a in either["actions"]}
        self.assertEqual(by_b["A"]["action"], "sell")
        self.assertEqual(by_b["B"]["action"], "buy")
        self.assertAlmostEqual(by_b["A"]["amount"], 300.0)
        abs_only = evaluate_rebalance_rules(
            ev, rules=simple_rules(bands={"mode": "absolute", "absolute": 0.05, "relative": 0.25})
        )
        self.assertFalse(abs_only["summary"]["action_required"])
        both = evaluate_rebalance_rules(
            ev, rules=simple_rules(bands={"mode": "both", "absolute": 0.05, "relative": 0.25})
        )
        self.assertFalse(both["summary"]["action_required"])

    def test_min_trade_amount_blocks_small_trade(self) -> None:
        # 总市值 3000，偏离 6% -> 180 元 < 200 元
        ev = make_eval({"A": (0.5, 1680), "B": (0.5, 1320)})
        res = evaluate_rebalance_rules(ev, rules=simple_rules())
        self.assertFalse(res["summary"]["action_required"])
        self.assertTrue(all(a["action"] == "hold" for a in res["actions"]))
        self.assertTrue(any("低于最小交易门槛" in a["reason"] for a in res["actions"]))
        # 调低最小额即可成交
        res2 = evaluate_rebalance_rules(ev, rules=simple_rules(min_trade_amount=100))
        self.assertTrue(res2["summary"]["action_required"])
        self.assertAlmostEqual(res2["summary"]["buy_total"], 180.0)

    def test_min_trade_weight_blocks_small_relative_trade(self) -> None:
        ev = make_eval({"A": (0.5, 560000), "B": (0.5, 440000)})
        res = evaluate_rebalance_rules(ev, rules=simple_rules(min_trade_weight=0.10))
        self.assertFalse(res["summary"]["action_required"])
        res2 = evaluate_rebalance_rules(ev, rules=simple_rules(min_trade_weight=0.05))
        self.assertTrue(res2["summary"]["action_required"])
        self.assertAlmostEqual(res2["summary"]["buy_total"], 60000.0)


class TestNewCashPolicy(unittest.TestCase):
    def test_cash_only_buys_no_sell_and_within_cash(self) -> None:
        ev = make_eval({"A": (0.5, 8000), "B": (0.5, 2000)})
        res = evaluate_rebalance_rules(ev, rules=simple_rules(), new_cash=1000.0)
        self.assertEqual(res["summary"]["mode"], "cash")
        self.assertAlmostEqual(res["summary"]["sell_total"], 0.0)
        self.assertLessEqual(res["summary"]["buy_total"], 1000.0 + 1e-9)
        self.assertAlmostEqual(res["summary"]["buy_total"], 1000.0)
        self.assertTrue(all(a["action"] != "sell" for a in res["actions"]))
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["A"]["action"], "hold")
        self.assertEqual(by_b["B"]["action"], "buy")
        self.assertAlmostEqual(by_b["B"]["amount"], 1000.0)

    def test_reserve_ratio_keeps_cash(self) -> None:
        ev = make_eval({"A": (0.5, 8000), "B": (0.5, 2000)})
        rules = simple_rules(new_cash_policy={"reserve_ratio": 0.2})
        res = evaluate_rebalance_rules(ev, rules=rules, new_cash=1000.0)
        self.assertAlmostEqual(res["summary"]["buy_total"], 800.0)
        self.assertAlmostEqual(res["summary"]["cash_reserved"], 200.0)
        self.assertAlmostEqual(res["summary"]["cash_left"], 200.0)
        self.assertAlmostEqual(res["summary"]["new_cash"], 1000.0)

    def test_cash_deficit_proportional_split(self) -> None:
        ev = make_eval(
            {"A": (0.3, 6000), "B": (0.3, 3000), "C": (0.4, 1000)}
        )
        # 放开最小额/最小权重以验证缺口比例分配数值；与 rebalance.rebalance_portfolio cash 示例一致
        rules = simple_rules(min_trade_amount=10, min_trade_weight=0.0)
        res = evaluate_rebalance_rules(ev, rules=rules, new_cash=500.0)
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["A"]["action"], "hold")
        self.assertEqual(by_b["B"]["action"], "buy")
        self.assertEqual(by_b["C"]["action"], "buy")
        self.assertAlmostEqual(by_b["B"]["amount"], 22.39, places=2)
        self.assertAlmostEqual(by_b["C"]["amount"], 477.61, places=2)
        self.assertAlmostEqual(res["summary"]["buy_total"], 500.0)
        self.assertAlmostEqual(res["summary"]["buy_total"], res["summary"]["cash_used"])
        self.assertAlmostEqual(
            sum(a["amount"] for a in res["actions"] if a["action"] == "buy"),
            res["summary"]["buy_total"],
        )
        # 默认最小额/权重下，小额 B（22.39 元）会被跳过，余款留存或分给可交易桶
        res_default = evaluate_rebalance_rules(ev, rules=simple_rules(), new_cash=500.0)
        self.assertAlmostEqual(
            res_default["summary"]["buy_total"],
            sum(a["amount"] for a in res_default["actions"] if a["action"] == "buy"),
        )

    def test_lowest_underweight_first(self) -> None:
        ev = make_eval(
            {"A": (0.25, 1000), "B": (0.25, 2000), "C": (0.25, 3000), "D": (0.25, 4000)}
        )
        rules = simple_rules(
            new_cash_policy={"allocation_method": "lowest_underweight_first", "reserve_ratio": 0.0}
        )
        res = evaluate_rebalance_rules(ev, rules=rules, new_cash=2500.0)
        by_b = {a["bucket"]: a for a in res["actions"]}
        # total_after=12500，每桶目标 3125；A 缺口 2125、B 缺口 1125、C 缺口 125（低于最小额）
        self.assertEqual(by_b["A"]["action"], "buy")
        self.assertAlmostEqual(by_b["A"]["amount"], 2125.0)
        self.assertAlmostEqual(by_b["B"]["amount"], 375.0)
        self.assertAlmostEqual(res["summary"]["buy_total"], 2500.0)
        self.assertEqual(by_b["C"]["action"], "hold")
        self.assertEqual(by_b["D"]["action"], "hold")

    def test_cash_precision_and_min_trade_filtering(self) -> None:
        ev = make_eval(
            {"A": (0.25, 2500.01), "B": (0.25, 2499.99), "C": (0.25, 2500.0), "D": (0.25, 2500.0)}
        )
        res = evaluate_rebalance_rules(ev, rules=simple_rules(), new_cash=123.45)
        self.assertLessEqual(res["summary"]["buy_total"], 123.45 + 1e-9)
        for a in res["actions"]:
            cents = a["amount"] * 100
            self.assertAlmostEqual(cents, round(cents), places=6)
            if a["action"] == "buy" and a["amount"] > 0:
                self.assertGreaterEqual(a["amount"], 200.0)
                self.assertGreaterEqual(a["amount"] / 10000.0, 0.005 - 1e-9)
        self.assertAlmostEqual(
            res["summary"]["buy_total"],
            sum(a["amount"] for a in res["actions"] if a["action"] == "buy"),
            places=6,
        )

    def test_cash_negative_or_nonfinite_is_safe(self) -> None:
        ev = make_eval({"A": (0.5, 6000), "B": (0.5, 4000)})
        neg = evaluate_rebalance_rules(ev, rules=simple_rules(), new_cash=-50)
        self.assertTrue(any("负数" in w for w in neg["warnings"]))
        self.assertAlmostEqual(neg["summary"]["new_cash"], 0.0)
        nan = evaluate_rebalance_rules(ev, rules=simple_rules(), new_cash=float("nan"))
        self.assertTrue(nan["warnings"])
        self.assertAlmostEqual(nan["summary"]["new_cash"], 0.0)


class TestValuationRules(unittest.TestCase):
    def setUp(self) -> None:
        self.snapshot = json.loads(DEFAULT_VALUATION_PATH.read_text(encoding="utf-8"))

    def test_real_snapshot_blocks_high_dividend_buy(self) -> None:
        ev = make_eval({"红利": (0.5, 4000), "债券": (0.5, 6000)})
        res = evaluate_rebalance_rules(ev, valuation=self.snapshot, new_cash=2000.0)
        self.assertIn("红利", res["summary"]["blocked_by_valuation"])
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["红利"]["action"], "blocked")
        self.assertAlmostEqual(by_b["红利"]["amount"], 0.0)
        self.assertIn("禁止追高", by_b["红利"]["reason"])
        self.assertTrue(any("000015" in c and "高估" in c for c in by_b["红利"]["checks"]))
        # 000922 / H30269 在快照里也是高估；930955 缺分位应如实 pending 提示
        self.assertTrue(any("930955" in w and "待获取" in w for w in res["warnings"]))

    def test_us_high_only_warns_not_blocks(self) -> None:
        val = {
            "as_of": "2026-12-31",
            "indices": {
                "NDX": {
                    "name": "纳斯达克100",
                    "kind": "us",
                    "percentile": 0.95,
                    "status": "ok",
                    "state": "高估",
                }
            },
        }
        ev = make_eval({"纳斯达克100": (0.5, 4000), "债券": (0.5, 6000)})
        res = evaluate_rebalance_rules(ev, valuation=val, new_cash=2000.0)
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["纳斯达克100"]["action"], "buy")
        self.assertAlmostEqual(by_b["纳斯达克100"]["amount"], 2000.0)
        self.assertNotIn("纳斯达克100", res["summary"]["blocked_by_valuation"])
        self.assertTrue(any("仅风险提示" in w and "不纳入机械估值均值回归" in w for w in res["warnings"]))
        self.assertTrue(any("美股仅风险提示" in c for c in by_b["纳斯达克100"]["checks"]))

    def test_us_with_explicit_flag_false_not_blocked(self) -> None:
        val = {
            "as_of": "2026-12-31",
            "indices": {
                "SP500": {
                    "name": "标普500",
                    "kind": "us",
                    "percentile": 0.99,
                    "status": "ok",
                    "state": "高估",
                    "included_in_mean_reversion": False,
                },
                "000015": {
                    "name": "上证红利",
                    "kind": "dividend",
                    "percentile": 0.99,
                    "status": "ok",
                    "state": "高估",
                    "included_in_mean_reversion": False,
                },
            },
        }
        ev = make_eval({"标普500": (0.5, 4000), "债券": (0.5, 6000)})
        res = evaluate_rebalance_rules(ev, valuation=val, new_cash=2000.0)
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["标普500"]["action"], "buy")
        self.assertNotIn("标普500", res["summary"]["blocked_by_valuation"])

    def test_low_valuation_allows_buy_and_na_buckets(self) -> None:
        val = {
            "as_of": "2026-12-31",
            "indices": {
                "399006": {
                    "name": "创业板指",
                    "kind": "growth_conditional",
                    "percentile": 0.09,
                    "status": "ok",
                    "state": "低估",
                },
                "518880": {
                    "name": "黄金",
                    "kind": "gold",
                    "percentile": None,
                    "status": "not_applicable",
                    "state": "不适用PE/PB",
                },
            },
        }
        ev = make_eval({"创业板指": (0.5, 4000), "债券": (0.5, 6000)})
        res = evaluate_rebalance_rules(ev, valuation=val, new_cash=2000.0)
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["创业板指"]["action"], "buy")
        self.assertTrue(any("低估桶允许买入" in c for c in by_b["创业板指"]["checks"]))
        # 黄金/债券/货币 不适用 PE/PB
        ev2 = make_eval({"黄金": (0.3, 1000), "债券": (0.4, 3000), "货币": (0.3, 3000)})
        res2 = evaluate_rebalance_rules(ev2, valuation=val, new_cash=1000.0)
        by_b2 = {a["bucket"]: a for a in res2["actions"]}
        self.assertEqual(by_b2["黄金"]["valuation"]["state"], "not_applicable")
        self.assertIn("N/A", by_b2["黄金"]["reason"] + " ".join(by_b2["黄金"]["checks"]))
        self.assertEqual(by_b2["债券"]["valuation"]["state"], "not_applicable")
        self.assertEqual(by_b2["货币"]["valuation"]["state"], "not_applicable")

    def test_missing_valuation_warns_without_crash_or_block(self) -> None:
        ev = make_eval({"红利": (0.5, 4000), "债券": (0.5, 6000)})
        res = evaluate_rebalance_rules(ev, valuation={}, new_cash=2000.0)
        self.assertTrue(res["summary"]["action_required"])
        self.assertEqual(res["summary"]["blocked_by_valuation"], [])
        self.assertTrue(any("缺数据" in w or "估值快照缺少" in w for w in res["warnings"]))
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["红利"]["action"], "buy")

    def test_valuation_can_be_disabled(self) -> None:
        ev = make_eval({"红利": (0.5, 4000), "债券": (0.5, 6000)})
        rules = simple_rules(valuation_rules={"enabled": False})
        res = evaluate_rebalance_rules(ev, rules=rules, valuation=self.snapshot, new_cash=2000.0)
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["红利"]["action"], "buy")
        self.assertEqual(res["summary"]["blocked_by_valuation"], [])

    def test_high_valuation_allows_sell_rebalance(self) -> None:
        val = {
            "as_of": "2026-12-31",
            "indices": {
                "000015": {"name": "上证红利", "kind": "dividend", "percentile": 0.9, "status": "ok", "state": "高估"}
            },
        }
        ev = make_eval({"红利": (0.3, 6000), "债券": (0.7, 4000)})
        res = evaluate_rebalance_rules(ev, valuation=val, rules=simple_rules())
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["红利"]["action"], "sell")
        self.assertEqual(by_b["债券"]["action"], "buy")
        self.assertTrue(any("允许再平衡减仓" in c for c in by_b["红利"]["checks"]))


class TestTurnoverCooldownAndRobustness(unittest.TestCase):
    def test_turnover_cap_scales_both_sides(self) -> None:
        ev = make_eval({"A": (0.5, 90000), "B": (0.5, 10000)})
        res = evaluate_rebalance_rules(ev, rules=simple_rules())
        self.assertTrue(res["summary"]["turnover_capped"])
        self.assertAlmostEqual(res["summary"]["turnover_rate"], 0.30)
        self.assertAlmostEqual(res["summary"]["buy_total"], 15000.0)
        self.assertAlmostEqual(res["summary"]["sell_total"], 15000.0)
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertAlmostEqual(by_b["A"]["amount"], 15000.0)
        self.assertAlmostEqual(by_b["B"]["amount"], 15000.0)
        self.assertTrue(any("turnover_cap" in c for c in by_b["A"]["checks"]))
        self.assertTrue(any("换手上限" in w for w in res["warnings"]))

    def test_max_trade_amount_cap(self) -> None:
        ev = make_eval({"A": (0.5, 90000), "B": (0.5, 10000)})
        rules = simple_rules(turnover_cap={"max_turnover_rate": None, "max_trade_amount": 4000})
        res = evaluate_rebalance_rules(ev, rules=rules)
        self.assertAlmostEqual(res["summary"]["buy_total"], 2000.0)
        self.assertAlmostEqual(res["summary"]["sell_total"], 2000.0)
        self.assertTrue(res["summary"]["turnover_capped"])

    def test_cooldown_blocks_normal_allows_extreme_and_new_cash(self) -> None:
        ev = make_eval({"A": (0.5, 5600), "B": (0.5, 4400)})
        rules = {"valuation_rules": {"enabled": False}, "cooldown": {"enabled": True, "days": 30}}
        cool = evaluate_rebalance_rules(
            ev, rules=rules, today="2027-01-10", last_rebalance_date="2027-01-05"
        )
        self.assertTrue(cool["summary"]["cooldown_active"])
        self.assertEqual(cool["summary"]["cooldown_days_remaining"], 25)
        self.assertFalse(cool["summary"]["action_required"])
        self.assertTrue(any("冷却期内" in a["reason"] for a in cool["actions"]))
        self.assertTrue(any("cooldown" in c for a in cool["actions"] for c in a["checks"]))
        # 极端偏离 >=10% 允许
        ev_ext = make_eval({"A": (0.5, 7000), "B": (0.5, 3000)})
        ext = evaluate_rebalance_rules(
            ev_ext, rules={**rules, "turnover_cap": {"max_turnover_rate": None}}, today="2027-01-10", last_rebalance_date="2027-01-05"
        )
        self.assertTrue(ext["summary"]["action_required"])
        self.assertAlmostEqual(ext["summary"]["buy_total"], 2000.0)
        # 新增现金买入在冷却期允许
        cash = evaluate_rebalance_rules(
            make_eval({"A": (0.5, 8000), "B": (0.5, 2000)}),
            rules=rules,
            new_cash=1000.0,
            today="2027-01-10",
            last_rebalance_date="2027-01-05",
        )
        self.assertTrue(cash["summary"]["action_required"])
        self.assertAlmostEqual(cash["summary"]["buy_total"], 1000.0)
        # 非法日期产生警告不崩溃
        bad = evaluate_rebalance_rules(ev, rules=rules, today="bad-date", last_rebalance_date="2027-13-40")
        self.assertTrue(any("日期格式非法" in w for w in bad["warnings"]))

    def test_precision_conservation(self) -> None:
        ev = make_eval(
            {"A": (0.2, 4000.01), "B": (0.3, 1000.0), "C": (0.5, 4999.99)}
        )
        res = evaluate_rebalance_rules(
            ev, rules=simple_rules(turnover_cap={"max_turnover_rate": None, "max_trade_amount": None})
        )
        self.assertAlmostEqual(res["summary"]["buy_total"], res["summary"]["sell_total"], places=6)
        self.assertAlmostEqual(res["summary"]["buy_total"], 2000.0)
        for a in res["actions"]:
            cents = a["amount"] * 100
            self.assertAlmostEqual(cents, round(cents), places=6)
        self.assertAlmostEqual(
            sum(a["amount"] for a in res["actions"] if a["action"] == "buy"),
            res["summary"]["buy_total"],
            places=6,
        )
        self.assertAlmostEqual(
            sum(a["amount"] for a in res["actions"] if a["action"] == "sell"),
            res["summary"]["sell_total"],
            places=6,
        )

    def test_empty_zero_and_malformed_inputs(self) -> None:
        empty = evaluate_rebalance_rules(
            {"model": {"id": "8a", "name": "x"}, "buckets": [], "positions": [], "summary": {"total_value": 0}}
        )
        self.assertFalse(empty["summary"]["action_required"])
        self.assertEqual(empty["actions"], [])
        self.assertTrue(any("总市值为 0" in w or "空持仓" in w for w in empty["warnings"]))
        for bad in (None, "not-a-dict", 123, {}):
            res = evaluate_rebalance_rules(bad)  # type: ignore[arg-type]
            self.assertIsInstance(res, dict)
            self.assertIn("summary", res)
            self.assertIn("warnings", res)
        zero_ev = make_eval({"A": (0.5, 0), "B": (0.5, 0)})
        zero = evaluate_rebalance_rules(zero_ev, new_cash=1000)
        self.assertFalse(zero["summary"]["action_required"])
        self.assertAlmostEqual(zero["summary"]["cash_left"], 1000.0)

    def test_unknown_bucket_and_diversification_warnings(self) -> None:
        positions = [
            {"code": "510880", "current_weight": 0.5, "market_value": 5000, "latest_nav": 3.0},
            {"code": "021550.OF", "current_weight": 0.1, "market_value": 1000, "latest_nav": 1.1},
        ]
        ev = make_eval(
            {"红利": (0.4, 6000), "神秘桶": (0.6, 4000)},
            positions=positions,
        )
        res = evaluate_rebalance_rules(ev, rules=simple_rules())
        self.assertTrue(any("未知资产桶" in w and "神秘桶" in w for w in res["warnings"]))
        self.assertTrue(any("超过单只上限" in w for w in res["warnings"]))
        ev2 = make_eval({"红利": (0.5, 5000), "债券": (0.5, 5000)})
        ev2["buckets"][0]["held_codes"] = ["510880", "021550.OF"]
        res2 = evaluate_rebalance_rules(ev2, rules=simple_rules())
        self.assertTrue(any("重复/重叠暴露" in w for w in res2["warnings"]))

    def test_estimated_shares_and_lot_notes(self) -> None:
        positions = [
            {
                "code": "510880",
                "current_weight": 0.5,
                "market_value": 5000,
                "latest_nav": 2.5,
            }
        ]
        ev = make_eval({"红利": (0.5, 5600), "债券": (0.5, 4400)}, positions=positions)
        rules = simple_rules(cooldown={"enabled": False})
        res = evaluate_rebalance_rules(ev, rules=rules)
        by_b = {a["bucket"]: a for a in res["actions"]}
        self.assertEqual(by_b["红利"]["action"], "sell")
        self.assertTrue(any("100 份/手" in (a.get("lot_note") or "") for a in res["actions"]))
        self.assertAlmostEqual(by_b["红利"]["estimated_shares"], round(600.0 / 2.5, 2))


class TestBacktest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.result = backtest_rebalance_rules("8a")

    def test_strategies_and_metrics(self) -> None:
        res = self.result
        self.assertEqual(res["strategy_order"], BACKTEST_STRATEGY_ORDER)
        self.assertEqual(set(res["strategies"].keys()), set(BACKTEST_STRATEGY_ORDER))
        self.assertIn("start", res["window"])
        self.assertIn("end", res["window"])
        self.assertGreater(res["window"]["trading_days"], 100)
        for sid in BACKTEST_STRATEGY_ORDER:
            m = res["strategies"][sid]
            for key in (
                "cagr",
                "max_drawdown",
                "annualized_volatility",
                "sharpe",
                "total_turnover",
                "trade_count",
                "rebate",
            ) if False else (
                "cagr",
                "max_drawdown",
                "annualized_volatility",
                "sharpe",
                "total_turnover",
                "trade_count",
                "cost_drag",
                "ending_nav",
            ):
                self.assertIn(key, m)
            self.assertTrue(math.isfinite(m["cagr"]))
            self.assertGreaterEqual(m["max_drawdown"], 0.0)
            self.assertLessEqual(m["max_drawdown"], 1.0)
            self.assertTrue(math.isfinite(m["annualized_volatility"]))
            self.assertGreater(m["ending_nav"], 0.0)
            self.assertGreaterEqual(m["total_turnover"], 0.0)
            self.assertGreaterEqual(m["cost_drag"], -1e-9)
        bh = res["strategies"]["buy_and_hold"]
        self.assertEqual(bh["trade_count"], 0)
        self.assertAlmostEqual(bh["total_turnover"], 0.0)
        self.assertAlmostEqual(bh["total_cost"], 0.0)
        self.assertLess(res["strategies"]["band"]["trade_count"], res["strategies"]["monthly"]["trade_count"])
        self.assertGreater(res["strategies"]["monthly"]["total_cost"], 0.0)

    def test_benchmark_structure_for_svg(self) -> None:
        res = self.result
        bt = res["benchmark"]
        dates = bt["dates"]
        self.assertGreaterEqual(len(dates), 2)
        self.assertLessEqual(len(dates), 120)
        self.assertEqual(dates[0], res["window"]["start"])
        self.assertEqual(dates[-1], res["window"]["end"])
        for sid in BACKTEST_STRATEGY_ORDER:
            item = bt["series"][sid]
            self.assertEqual(len(item["nav"]), len(dates))
            self.assertEqual(len(item["drawdown"]), len(dates))
            self.assertTrue(all(isinstance(x, (int, float)) for x in item["nav"]))
            self.assertTrue(all(0.0 <= x <= 1.0 for x in item["drawdown"]))
            self.assertIn(sid, bt["metrics"])
        json.dumps(res, ensure_ascii=False)  # 必须可 JSON 序列化给前端

    def test_backtest_warnings_and_limitations(self) -> None:
        res = self.result
        joined = " ".join(res["warnings"])
        self.assertIn("510880", joined)
        self.assertIn("021550", joined)
        self.assertTrue(any("不代表未来" in x for x in res["assumptions"]["limitations"]))
        self.assertIn("disclaimer", res)
        self.assertIn("cost_rate", res["assumptions"])
        # 不加载未来估值做择时
        self.assertIn("weight_basis", res["model"])

    def test_short_window_custom_nav_and_missing_proxy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "tiny.csv"
            rows = ["date,fund_code,nav"]
            for d, v in (
                ("2024-01-02", 1.0),
                ("2024-01-03", 1.01),
                ("2024-01-04", 1.02),
                ("2024-01-05", 1.03),
            ):
                rows.append(f"{d},510880,{v}")
                rows.append(f"{d},511010,{v}")
                rows.append(f"{d},511880,{v}")
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
            res = backtest_rebalance_rules("6a", nav_path=path, chart_points=20)
            self.assertEqual(res["window"]["start"], "2024-01-02")
            self.assertEqual(res["window"]["end"], "2024-01-05")
            self.assertTrue(any("较短" in w for w in res["warnings"]))
            self.assertGreater(res["strategies"]["buy_and_hold"]["ending_nav"], 1.0)
            # 缺少 货币 代理时应剔除并警告，而不是崩溃
            path2 = Path(td) / "missing.csv"
            path2.write_text(
                "\n".join(rows[:1] + [r for r in rows[1:] if ",511880," not in r]) + "\n",
                encoding="utf-8",
            )
            res2 = backtest_rebalance_rules("6a", nav_path=path2)
            self.assertTrue(any("货币" in w and "剔除" in w for w in res2["warnings"]))
            with self.assertRaises(ValueError):
                backtest_rebalance_rules("6a", nav_path=Path(td) / "nope.csv")
            with self.assertRaises(ValueError):
                backtest_rebalance_rules("no-such-model")


class TestHtmlRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bt = backtest_rebalance_rules("8a", chart_points=30)
        ev = make_eval({"红利": (0.5, 4000), "债券": (0.5, 6000)})
        cls.payload = evaluate_rebalance_rules(
            ev, valuation=json.loads(DEFAULT_VALUATION_PATH.read_text(encoding="utf-8")), new_cash=2000.0
        )
        cls.payload_full = {**cls.payload, "backtest": cls.bt}

    def test_standalone_and_fragment(self) -> None:
        html = render_rebalance_rules_html(self.payload_full, standalone=True)
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn("rebalance-rules", html)
        for needle in (
            "再平衡规则引擎",
            "rbr-chips",
            "rbr-bars",
            "rbr-actions",
            "rbr-cash-input",
            "rbr-cash-range",
            "rbr-cash-preview",
            "新增现金实时试算",
            "规则回测对比",
            "查看规则说明与免责声明",
            "rbr-svg",
            "CAGR",
            "非投资建议",
        ):
            self.assertIn(needle, html)
        frag = render_rebalance_rules_html(self.payload_full, standalone=False)
        self.assertNotIn("<!DOCTYPE html>", frag)
        self.assertIn('<section class="rbr"', frag)

    def test_no_external_urls_or_assets(self) -> None:
        html = render_rebalance_rules_html(self.payload_full, standalone=True)
        lowered = html.lower()
        self.assertNotIn("http://", lowered)
        self.assertNotIn("https://", lowered)
        self.assertNotIn("<script src", lowered)
        self.assertNotIn("<link", lowered)
        self.assertNotIn("url(", lowered)
        self.assertNotIn("//cdn", lowered)

    def test_inline_script_valid_with_node(self) -> None:
        html = render_rebalance_rules_html(self.payload_full, standalone=True)
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        self.assertEqual(len(scripts), 1)
        self.assertIn("RBR_DATA", scripts[0])
        self.assertIn("addEventListener", scripts[0])
        # RBR_DATA 必须是合法 JSON
        m = re.search(r"var RBR_DATA = (\{.*?\});\n\(function", scripts[0], re.S)
        self.assertIsNotNone(m)
        parsed = json.loads(m.group(1))
        self.assertIn("buckets", parsed)
        self.assertIn("rules", parsed)
        if NODE:
            with tempfile.TemporaryDirectory() as td:
                js_path = Path(td) / "inline.js"
                js_path.write_text(scripts[0], encoding="utf-8")
                proc = subprocess.run([NODE, "--check", str(js_path)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_html_escaping_and_missing_backtest_placeholder(self) -> None:
        ev = make_eval({"<script>alert(1)</script>": (0.5, 6000), "债券": (0.5, 4000)})
        payload = evaluate_rebalance_rules(ev, valuation={}, rules=simple_rules())
        payload["actions"][0]["reason"] = payload["actions"][0]["reason"] + " <img src=x onerror=alert(1)>"
        html = render_rebalance_rules_html(payload)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("onerror=alert(1)>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("未提供回测数据", html)
        self.assertIn(DISCLAIMER[:12], html)

    def test_html_action_cards_and_blocked(self) -> None:
        html = render_rebalance_rules_html(self.payload_full)
        self.assertIn('data-action="blocked"', html)
        self.assertIn("估值阻止买入：红利", html)
        self.assertIn("rbr-act blocked", html)
        self.assertIn("rbr-warnlist", html)

    def test_cli_json_and_html_smoke(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--json", "--no-backtest", "--new-cash", "1000"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertIn("summary", payload)
        self.assertIn("actions", payload)
        self.assertNotIn("backtest", payload)
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            code2 = main(["--html", "--no-backtest", "--new-cash", "0"])
        self.assertEqual(code2, 0)
        self.assertIn("再平衡规则引擎", buf2.getvalue())
        buf3 = io.StringIO()
        with contextlib.redirect_stdout(buf3):
            code3 = main(["--demo", "--no-backtest", "--new-cash", "0"])
        self.assertEqual(code3, 0)
        self.assertIn("再平衡规则评估", buf3.getvalue())


if __name__ == "__main__":
    unittest.main()
