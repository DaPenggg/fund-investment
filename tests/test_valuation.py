"""估值快照（真实数据）、条件卫星、手动配置与估值均值回归测试。"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fund_portfolio.categories import INDEX_CATEGORIES
from fund_portfolio.model_portfolios import (
    build_model_portfolio_from_pool,
    get_model,
    load_model_library,
)
from fund_portfolio.screening import build_fund_pool, run_default_screening
from fund_portfolio.valuation import (
    ValuationError,
    apply_valuation_to_model,
    evaluate_valuation,
    format_valuation_summary,
    load_valuation_config,
    load_valuation_snapshot,
    validate_manual_override,
    write_manual_override,
)

ROOT = Path(__file__).resolve().parent.parent


def _snapshot(chinext: float | None, star: float | None, status: str = "ok") -> dict:
    return {
        "schema_version": "1.1",
        "as_of": "2026-12-31",
        "source": "unit-test",
        "indices": {
            "399006": {
                "name": "创业板指",
                "code": "399006",
                "pe": 20.0,
                "pb": 3.0,
                "percentile": chinext,
                "status": status if chinext is not None else "pending_data",
                "note": "test",
            },
            "000688": {
                "name": "科创50",
                "code": "000688",
                "pe": 30.0,
                "pb": 3.5,
                "percentile": star,
                "status": status if star is not None else "pending_data",
                "note": "test",
            },
        },
    }


class TestValuationSnapshot(unittest.TestCase):
    def test_default_snapshot_is_real_data_and_not_fabricated(self) -> None:
        snapshot = load_valuation_snapshot()
        self.assertEqual(snapshot["as_of"], "2026-12-31")
        self.assertIn("蛋卷", snapshot["source"])
        self.assertIn("真实", snapshot["source"])
        self.assertIn("0-1", snapshot["percentile_convention"])
        # 红利真实高估（0-1 综合分位 >= 0.70）
        for code, name in (("000015", "上证红利"), ("000922", "中证红利"), ("H30269", "红利低波")):
            item = snapshot["indices"][code]
            self.assertEqual(item["name"], name)
            self.assertIsNotNone(item["pe"])
            self.assertIsNotNone(item["pb"])
            self.assertIsNotNone(item["percentile"])
            self.assertGreaterEqual(item["percentile"], 0.70)
            self.assertEqual(item["state"], "高估")
            self.assertEqual(item["status"], "ok")
            self.assertTrue(item["as_of"].startswith("2026-12"))
            self.assertTrue(item["source_url"].startswith("https://danjuanfunds.com/"))
            self.assertIn("pe_percentile", item)
            self.assertIn("pb_percentile", item)
            self.assertIsNotNone(item["percentile_window"])
        # 成长：创业板低估、科创50中性（真实数据）
        self.assertLessEqual(snapshot["indices"]["399006"]["percentile"], 0.30)
        self.assertEqual(snapshot["indices"]["399006"]["state"], "低估")
        self.assertEqual(snapshot["indices"]["000688"]["state"], "中性")
        self.assertTrue(0.30 < snapshot["indices"]["000688"]["percentile"] < 0.70)
        # 美股真实数据
        for code in ("NDX", "SP500"):
            item = snapshot["indices"][code]
            self.assertIsNotNone(item["pe"])
            self.assertIsNotNone(item["percentile"])
            self.assertEqual(item["status"], "ok")
            self.assertIn(item["as_of"], ("2026-12-30", "2026-12-31"))
        # 黄金不适用 PE/PB，不编造
        gold = snapshot["indices"]["518880"]
        self.assertIsNone(gold["pe"])
        self.assertIsNone(gold["percentile"])
        self.assertEqual(gold["status"], "not_applicable")
        self.assertIn("不适用", gold["label"] if "label" in gold else gold["state"] + "PE/PB")
        config = load_valuation_config()
        self.assertAlmostEqual(config["buy_percentile_threshold"], 0.30)
        self.assertAlmostEqual(config["high_percentile_threshold"], 0.70)
        self.assertEqual(config["fallback_category"], "货币指数")
        self.assertEqual(config["manual_overrides"], {})

    def test_evaluate_pending_low_high_and_threshold(self) -> None:
        # 真实默认快照：创业板低估触发、科创50中性未触发
        real = evaluate_valuation()
        self.assertTrue(real["indices"]["399006"]["triggered"])
        self.assertEqual(real["indices"]["399006"]["label"], "低估→已触发")
        self.assertFalse(real["indices"]["000688"]["triggered"])
        self.assertEqual(real["indices"]["000688"]["label"], "未低估→未触发")
        self.assertTrue(real["dividend_high_valuation_confirmed"])
        self.assertEqual(set(real["high_valuation_dividend_codes"]), {"000015", "000922", "H30269"})
        self.assertEqual(real["indices"]["518880"]["status"], "not_applicable")
        self.assertEqual(real["indices"]["518880"]["state_label"], "不适用")

        # 缺失/pending 处理：保持不触发
        pending = evaluate_valuation(_snapshot(None, None))
        for code in ("399006", "000688"):
            info = pending["indices"][code]
            self.assertFalse(info["triggered"])
            self.assertEqual(info["status"], "pending_data")
            self.assertEqual(info["label"], "待估值数据→未触发")
            self.assertEqual(info["state_label"], "待数据")

        low = evaluate_valuation(_snapshot(0.15, 0.25))
        self.assertTrue(low["indices"]["399006"]["triggered"])
        self.assertTrue(low["indices"]["000688"]["triggered"])
        self.assertEqual(low["indices"]["399006"]["label"], "低估→已触发")

        high = evaluate_valuation(_snapshot(0.55, 0.82))
        self.assertFalse(high["indices"]["399006"]["triggered"])
        self.assertFalse(high["indices"]["000688"]["triggered"])
        self.assertEqual(high["indices"]["399006"]["label"], "未低估→未触发")

        # 阈值可配置：默认 0.30 下 0.25 触发，阈值降到 0.20 后不再触发
        boundary = evaluate_valuation(_snapshot(0.25, 0.25))
        self.assertTrue(boundary["indices"]["399006"]["triggered"])
        config = copy.deepcopy(load_valuation_config())
        config["buy_percentile_threshold"] = 0.20
        stricter = evaluate_valuation(_snapshot(0.25, 0.25), config)
        self.assertFalse(stricter["indices"]["399006"]["triggered"])
        self.assertEqual(stricter["indices"]["399006"]["label"], "未低估→未触发")

    def test_manual_overrides_validation_and_apply(self) -> None:
        # 0-1 范围校验
        with self.assertRaises(ValuationError):
            validate_manual_override("000922", {"percentile": 1.2, "source": "x", "as_of": "2026-12-31"})
        with self.assertRaises(ValuationError):
            validate_manual_override("000922", {"percentile": -0.1, "source": "x", "as_of": "2026-12-31"})
        # 必须带来源/日期
        with self.assertRaises(ValuationError):
            validate_manual_override("000922", {"percentile": 0.5, "source": "manual"})
        with self.assertRaises(ValuationError):
            validate_manual_override("000922", {"percentile": 0.5, "as_of": "2026-12-31"})
        # 合法手动覆盖（可临时传入，不写盘）
        override = validate_manual_override(
            "000922", {"percentile": 0.85, "source": "同花顺 MCP 手动", "as_of": "2026-12-31", "status": "ok"}
        )
        cfg = copy.deepcopy(load_valuation_config())
        cfg["manual_overrides"] = {"000922": override}
        ev = evaluate_valuation(load_valuation_snapshot(), cfg)
        self.assertAlmostEqual(ev["indices"]["000922"]["percentile"], 0.85)
        self.assertEqual(ev["indices"]["000922"]["label"], "高估（分位 85%）")
        self.assertTrue(ev["indices"]["000922"]["manual_override"])
        self.assertIn("000922", ev["manual_overrides_applied"])
        # pending 手动覆盖允许无来源/日期，且不触发
        pending_override = validate_manual_override("399006", {"percentile": None, "status": "pending_data"})
        ev2 = evaluate_valuation(load_valuation_snapshot(), {"manual_overrides": {"399006": pending_override}})
        self.assertFalse(ev2["indices"]["399006"]["triggered"])
        self.assertEqual(ev2["indices"]["399006"]["status"], "pending_data")
        # 写盘函数用临时配置，验证写后读与非法被拒
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "valuation_config.json"
            cfg_path.write_text(json.dumps(load_valuation_config(), ensure_ascii=False), encoding="utf-8")
            write_manual_override(
                "399006", 0.5, source="manual test", as_of="2026-12-31", config_path=cfg_path
            )
            loaded = load_valuation_config(cfg_path)
            self.assertAlmostEqual(loaded["manual_overrides"]["399006"]["percentile"], 0.5)
            with self.assertRaises(ValuationError):
                write_manual_override(
                    "399006", 1.5, source="manual test", as_of="2026-12-31", config_path=cfg_path
                )

    def test_format_valuation_summary_contains_statuses(self) -> None:
        text = format_valuation_summary()
        for expected in (
            "创业板指",
            "科创50",
            "低估→已触发",
            "未低估→未触发",
            "30%",
            "70%",
            "上证红利",
            "中证红利",
            "红利低波",
            "高估",
            "黄金",
            "不适用PE/PB",
            "蛋卷",
        ):
            self.assertIn(expected, text)


class TestValuationConditionalModel(unittest.TestCase):
    def setUp(self) -> None:
        self.raw_model = dict(get_model("10a", load_model_library()))
        # 使用原始名义权重，避免二次 enrich 干扰
        self.raw_model["effective_index_category_weights"] = None

    def _effective(self, model: dict) -> dict:
        return model["effective_index_category_weights"]

    def test_unknown_pending_does_not_trigger_and_conserves_total(self) -> None:
        result = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(None, None))
        eff = self._effective(result)
        self.assertAlmostEqual(eff["创业板指数"], 0.0)
        self.assertAlmostEqual(eff["科创板指数"], 0.0)
        self.assertAlmostEqual(eff["红利指数"], 0.25)
        self.assertAlmostEqual(eff["海外指数"], 0.35)
        self.assertAlmostEqual(eff["债券指数"], 0.15)
        self.assertAlmostEqual(eff["黄金指数"], 0.05)
        # 基础货币 5% + 条件卫星 15% 未触发转货币 = 20%
        self.assertAlmostEqual(eff["货币指数"], 0.20)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        self.assertAlmostEqual(sum(result["effective_sub_allocation"].values()), 1.0)
        self.assertAlmostEqual(result["effective_sub_allocation"]["货币指数"], 0.20)
        for condition in result["valuation_conditions"]:
            self.assertFalse(condition["triggered"])
            self.assertEqual(condition["moved_to"], "货币指数")
            self.assertIn("待估值数据→未触发", condition["state"])

    def test_low_valuation_triggers_both_satellites(self) -> None:
        result = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.10, 0.20))
        eff = self._effective(result)
        self.assertAlmostEqual(eff["创业板指数"], 0.10)
        self.assertAlmostEqual(eff["科创板指数"], 0.05)
        self.assertAlmostEqual(eff["货币指数"], 0.05)
        self.assertAlmostEqual(eff["黄金指数"], 0.05)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        sub = result["effective_sub_allocation"]
        self.assertAlmostEqual(sub["创业板指"], 0.10)
        self.assertAlmostEqual(sub["科创50"], 0.05)
        self.assertAlmostEqual(sub["黄金指数"], 0.05)
        self.assertAlmostEqual(sub["货币指数"], 0.05)
        self.assertAlmostEqual(sum(sub.values()), 1.0)
        self.assertTrue(all(c["triggered"] for c in result["valuation_conditions"]))
        self.assertIn("低估→已触发", result["conditional_display"][0])

    def test_high_valuation_does_not_trigger(self) -> None:
        result = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.80, 0.70))
        eff = self._effective(result)
        self.assertAlmostEqual(eff["创业板指数"], 0.0)
        self.assertAlmostEqual(eff["科创板指数"], 0.0)
        self.assertAlmostEqual(eff["货币指数"], 0.20)
        self.assertAlmostEqual(eff["黄金指数"], 0.05)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        self.assertTrue(all(not c["triggered"] for c in result["valuation_conditions"]))
        self.assertIn("未低估→未触发", result["conditional_display"][0])

    def test_one_triggered_one_not_fallback_partial(self) -> None:
        result = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.10, 0.80))
        eff = self._effective(result)
        self.assertAlmostEqual(eff["创业板指数"], 0.10)
        self.assertAlmostEqual(eff["科创板指数"], 0.0)
        self.assertAlmostEqual(eff["货币指数"], 0.10)
        self.assertAlmostEqual(eff["黄金指数"], 0.05)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        sub = result["effective_sub_allocation"]
        self.assertAlmostEqual(sub["创业板指"], 0.10)
        self.assertAlmostEqual(sub["科创50"], 0.0)
        self.assertAlmostEqual(sub["货币指数"], 0.10)
        self.assertAlmostEqual(sub["黄金指数"], 0.05)

    def test_triggered_model_exports_growth_funds_from_pool(self) -> None:
        pool = build_fund_pool(run_default_screening(rule="index_strict"))
        triggered = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.10, 0.20))
        exported = build_model_portfolio_from_pool(
            triggered, pool, total_assets=100000.0
        )
        codes = {item["code"] for item in exported["funds"]}
        self.assertIn("159915", codes)
        self.assertIn("588000", codes)
        self.assertIn("518880", codes)
        cat_weights = {cat: 0.0 for cat in INDEX_CATEGORIES}
        for item in exported["funds"]:
            cat_weights[item["category"]] += item["target_weight"]
        self.assertAlmostEqual(cat_weights["创业板指数"], 0.10, places=6)
        self.assertAlmostEqual(cat_weights["科创板指数"], 0.05, places=6)
        self.assertAlmostEqual(cat_weights["黄金指数"], 0.05, places=6)
        self.assertAlmostEqual(cat_weights["货币指数"], 0.05, places=6)
        self.assertAlmostEqual(sum(item["target_weight"] for item in exported["funds"]), 1.0, places=6)


class TestValuationCli(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "fund_portfolio", *args],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )

    def test_valuation_cli_text_and_json(self) -> None:
        text = self.run_cli("valuation")
        self.assertEqual(text.returncode, 0, text.stderr)
        for expected in (
            "创业板指",
            "科创50",
            "低估→已触发",
            "未低估→未触发",
            "30%",
            "上证红利",
            "高估",
            "黄金",
        ):
            self.assertIn(expected, text.stdout)
        as_json = self.run_cli("valuation", "--json")
        self.assertEqual(as_json.returncode, 0, as_json.stderr)
        payload = json.loads(as_json.stdout)
        for code in ("399006", "000688", "000015", "000922", "H30269", "NDX", "SP500", "518880"):
            self.assertIn(code, payload["indices"])
        self.assertTrue(payload["indices"]["399006"]["triggered"])
        self.assertFalse(payload["indices"]["000688"]["triggered"])
        self.assertAlmostEqual(payload["threshold"], 0.30)
        self.assertTrue(payload["dividend_high_valuation_confirmed"])
        # 临时 --set 覆盖（不写盘）
        override = self.run_cli(
            "valuation", "--set", "000922=0.80", "--source", "manual", "--as-of", "2026-12-31", "--json"
        )
        self.assertEqual(override.returncode, 0, override.stderr)
        override_payload = json.loads(override.stdout)
        self.assertAlmostEqual(override_payload["indices"]["000922"]["percentile"], 0.80)
        self.assertTrue(override_payload["indices"]["000922"]["manual_override"])
        # 非法值报错
        bad = self.run_cli("valuation", "--set", "000922=1.5", "--source", "manual", "--as-of", "2026-12-31")
        self.assertNotEqual(bad.returncode, 0)
        # 10a 文本输出显示条件仓位与黄金
        models = self.run_cli("models", "--target", "10", "--json")
        self.assertEqual(models.returncode, 0, models.stderr)
        m10a = next(m for m in json.loads(models.stdout)["models"] if m["id"] == "10a")
        self.assertEqual(len(m10a["valuation_conditions"]), 2)
        self.assertIn("低估→已触发", m10a["conditional_display"][0])
        self.assertIn("未低估→未触发", m10a["conditional_display"][1])
        self.assertAlmostEqual(m10a["effective_index_category_weights"]["黄金指数"], 0.05)


if __name__ == "__main__":
    unittest.main()
