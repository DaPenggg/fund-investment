"""组合分析逻辑测试。"""

from __future__ import annotations

import json
import unittest
from datetime import date, timedelta
from pathlib import Path

from fund_portfolio.analysis import analyze_portfolio
from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.models import Fund, NavSeries, Portfolio

ROOT = Path(__file__).resolve().parent.parent


def weekly_series(code: str, values: list[float], start: date = date(2024, 1, 1)) -> NavSeries:
    dates = [start + timedelta(days=7 * i) for i in range(len(values))]
    return NavSeries(code=code, dates=dates, navs=values)


class TestAnalysis(unittest.TestCase):
    def test_sample_portfolio_analysis(self) -> None:
        portfolio = load_portfolio(ROOT / "data" / "sample_portfolio.json")
        nav = load_nav_csv(ROOT / "data" / "sample_nav.csv")
        result = analyze_portfolio(portfolio, nav, risk_free_rate=0.02)
        self.assertEqual(result["portfolio"]["frequency"], "daily")
        self.assertEqual(result["portfolio"]["annualization_factor"], 252)
        self.assertEqual(len(result["allocation"]["funds"]), 5)
        self.assertAlmostEqual(
            sum(row["current_weight"] for row in result["allocation"]["funds"]), 1.0
        )
        self.assertAlmostEqual(
            sum(row["target_weight"] for row in result["allocation"]["category_distribution"]),
            1.0,
        )
        self.assertEqual(len(result["correlation"]["matrix"]), 5)
        self.assertIn("portfolio", result["performance"])
        self.assertEqual(len(result["performance"]["funds"]), 5)
        self.assertTrue(result["diversification"]["hints"])
        # 结果必须可直接 JSON 序列化
        json.dumps(result, ensure_ascii=False)

    def test_current_weight_uses_latest_nav_and_shares(self) -> None:
        funds = [
            Fund(code="A", name="A", category="股票型", target_weight=0.5, shares=100),
            Fund(code="B", name="B", category="债券型", target_weight=0.5, shares=100),
        ]
        portfolio = Portfolio(name="测试", funds=funds)
        nav = {
            "A": weekly_series("A", [1.0, 2.0]),
            "B": weekly_series("B", [1.0, 1.0]),
        }
        result = analyze_portfolio(portfolio, nav)
        rows = {row["code"]: row for row in result["allocation"]["funds"]}
        self.assertAlmostEqual(rows["A"]["current_value"], 200.0)
        self.assertAlmostEqual(rows["B"]["current_value"], 100.0)
        self.assertAlmostEqual(rows["A"]["current_weight"], 2 / 3)
        self.assertAlmostEqual(rows["B"]["current_weight"], 1 / 3)
        self.assertAlmostEqual(rows["A"]["weight_deviation"], 2 / 3 - 0.5)

    def test_weekly_frequency_and_category_distribution(self) -> None:
        funds = [
            Fund(code="A", name="A", category="股票型", target_weight=0.6, amount=600),
            Fund(code="B", name="B", category="债券型", target_weight=0.4, amount=400),
        ]
        portfolio = Portfolio(name="周频组合", funds=funds)
        nav = {
            "A": weekly_series("A", [1.0, 1.02, 1.04, 1.01, 1.05]),
            "B": weekly_series("B", [1.0, 1.01, 1.02, 1.03, 1.04]),
        }
        result = analyze_portfolio(portfolio, nav)
        self.assertEqual(result["portfolio"]["frequency"], "weekly")
        self.assertEqual(result["portfolio"]["annualization_factor"], 52)
        categories = result["allocation"]["category_distribution"]
        self.assertEqual([c["category"] for c in categories], ["股票型", "债券型"])
        self.assertAlmostEqual(categories[0]["target_weight"], 0.6)
        self.assertAlmostEqual(categories[1]["current_weight"], 0.4)

    def test_diversification_hints_for_concentrated_portfolio(self) -> None:
        funds = [
            Fund(code="A", name="A", category="股票型", target_weight=0.7, amount=700),
            Fund(code="B", name="B", category="股票型", target_weight=0.3, amount=300),
        ]
        portfolio = Portfolio(name="集中组合", funds=funds)
        # 两只基金净值完全同步，相关性为 1，类别集中度 100%
        series = [1.0, 1.05, 1.10, 1.08, 1.15]
        nav = {"A": weekly_series("A", series), "B": weekly_series("B", series)}
        result = analyze_portfolio(portfolio, nav)
        hints = "\n".join(result["diversification"]["hints"])
        self.assertIn("少于 3 只", hints)
        self.assertIn("超过 50%", hints)
        self.assertIn("类别集中度超过 80%", hints)
        self.assertIn("相关性", hints)


if __name__ == "__main__":
    unittest.main()
