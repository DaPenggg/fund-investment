"""估值条件（创业板指/科创50 仅低估时配置）与条件卫星测试。"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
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
    apply_valuation_to_model,
    evaluate_valuation,
    format_valuation_summary,
    load_valuation_config,
    load_valuation_snapshot,
)

ROOT = Path(__file__).resolve().parent.parent


def _snapshot(chinext: float | None, star: float | None, status: str = "ok") -> dict:
    return {
        "schema_version": "1.0",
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
    def test_default_snapshot_is_pending_without_fabricated_numbers(self) -> None:
        snapshot = load_valuation_snapshot()
        self.assertEqual(snapshot["as_of"], "2026-12-31")
        self.assertIn("待接入", snapshot["source"])
        for code, name in (("399006", "创业板指"), ("000688", "科创50")):
            item = snapshot["indices"][code]
            self.assertEqual(item["name"], name)
            self.assertIsNone(item["pe"])
            self.assertIsNone(item["pb"])
            self.assertIsNone(item["percentile"])
            self.assertEqual(item["status"], "pending_data")
        config = load_valuation_config()
        self.assertAlmostEqual(config["buy_percentile_threshold"], 0.30)
        self.assertEqual(config["fallback_category"], "货币指数")

    def test_evaluate_pending_low_high_and_threshold(self) -> None:
        pending = evaluate_valuation(load_valuation_snapshot(), load_valuation_config())
        for code in ("399006", "000688"):
            info = pending["indices"][code]
            self.assertFalse(info["triggered"])
            self.assertEqual(info["status"], "pending_data")
            self.assertEqual(info["label"], "待估值数据→未触发")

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

    def test_format_valuation_summary_contains_statuses(self) -> None:
        text = format_valuation_summary()
        self.assertIn("创业板指", text)
        self.assertIn("科创50", text)
        self.assertIn("待估值数据→未触发", text)
        self.assertIn("30%", text)
        self.assertIn("货币指数", text)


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
        self.assertAlmostEqual(eff["货币指数"], 0.25)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        self.assertAlmostEqual(sum(result["effective_sub_allocation"].values()), 1.0)
        self.assertAlmostEqual(result["effective_sub_allocation"]["货币指数"], 0.25)
        for condition in result["valuation_conditions"]:
            self.assertFalse(condition["triggered"])
            self.assertEqual(condition["moved_to"], "货币指数")
            self.assertIn("待估值数据→未触发", condition["state"])

    def test_low_valuation_triggers_both_satellites(self) -> None:
        result = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.10, 0.20))
        eff = self._effective(result)
        self.assertAlmostEqual(eff["创业板指数"], 0.10)
        self.assertAlmostEqual(eff["科创板指数"], 0.05)
        self.assertAlmostEqual(eff["货币指数"], 0.10)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        sub = result["effective_sub_allocation"]
        self.assertAlmostEqual(sub["创业板指"], 0.10)
        self.assertAlmostEqual(sub["科创50"], 0.05)
        self.assertAlmostEqual(sub["货币指数"], 0.10)
        self.assertAlmostEqual(sum(sub.values()), 1.0)
        self.assertTrue(all(c["triggered"] for c in result["valuation_conditions"]))
        self.assertIn("低估→已触发", result["conditional_display"][0])

    def test_high_valuation_does_not_trigger(self) -> None:
        result = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.80, 0.70))
        eff = self._effective(result)
        self.assertAlmostEqual(eff["创业板指数"], 0.0)
        self.assertAlmostEqual(eff["科创板指数"], 0.0)
        self.assertAlmostEqual(eff["货币指数"], 0.25)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        self.assertTrue(all(not c["triggered"] for c in result["valuation_conditions"]))
        self.assertIn("未低估→未触发", result["conditional_display"][0])

    def test_one_triggered_one_not_fallback_partial(self) -> None:
        result = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.10, 0.80))
        eff = self._effective(result)
        self.assertAlmostEqual(eff["创业板指数"], 0.10)
        self.assertAlmostEqual(eff["科创板指数"], 0.0)
        self.assertAlmostEqual(eff["货币指数"], 0.15)
        self.assertAlmostEqual(sum(eff.values()), 1.0)
        sub = result["effective_sub_allocation"]
        self.assertAlmostEqual(sub["创业板指"], 0.10)
        self.assertAlmostEqual(sub["科创50"], 0.0)
        self.assertAlmostEqual(sub["货币指数"], 0.15)

    def test_triggered_model_exports_growth_funds_from_pool(self) -> None:
        pool = build_fund_pool(run_default_screening(rule="index_strict"))
        triggered = apply_valuation_to_model(self.raw_model, snapshot=_snapshot(0.10, 0.20))
        exported = build_model_portfolio_from_pool(
            triggered, pool, total_assets=100000.0
        )
        codes = {item["code"] for item in exported["funds"]}
        self.assertIn("159915", codes)
        self.assertIn("588000", codes)
        cat_weights = {cat: 0.0 for cat in INDEX_CATEGORIES}
        for item in exported["funds"]:
            cat_weights[item["category"]] += item["target_weight"]
        self.assertAlmostEqual(cat_weights["创业板指数"], 0.10, places=6)
        self.assertAlmostEqual(cat_weights["科创板指数"], 0.05, places=6)
        self.assertAlmostEqual(cat_weights["货币指数"], 0.10, places=6)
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
        for expected in ("创业板指", "科创50", "待估值数据→未触发", "30%"):
            self.assertIn(expected, text.stdout)
        as_json = self.run_cli("valuation", "--json")
        self.assertEqual(as_json.returncode, 0, as_json.stderr)
        payload = json.loads(as_json.stdout)
        self.assertIn("399006", payload["indices"])
        self.assertIn("000688", payload["indices"])
        self.assertFalse(payload["indices"]["399006"]["triggered"])
        self.assertAlmostEqual(payload["threshold"], 0.30)
        # 10a 文本输出显示条件仓位
        models = self.run_cli("models", "--target", "10", "--json")
        self.assertEqual(models.returncode, 0, models.stderr)
        m10a = next(m for m in json.loads(models.stdout)["models"] if m["id"] == "10a")
        self.assertEqual(len(m10a["valuation_conditions"]), 2)
        self.assertIn("待估值数据→未触发", m10a["conditional_display"][0])


if __name__ == "__main__":
    unittest.main()
