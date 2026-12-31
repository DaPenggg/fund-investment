"""再平衡与新增现金分配测试。"""

from __future__ import annotations

import unittest
from datetime import date

from fund_portfolio.data import PortfolioValidationError
from fund_portfolio.models import Fund, NavSeries, Portfolio
from fund_portfolio.rebalance import allocate_cents, rebalance_portfolio


def make_nav(codes: list[str]) -> dict[str, NavSeries]:
    dates = [date(2024, 1, 1), date(2024, 1, 2)]
    return {
        code: NavSeries(code=code, dates=dates, navs=[1.0, 1.0]) for code in codes
    }


def make_portfolio(specs: list[tuple[str, float, float]]) -> tuple[Portfolio, dict[str, NavSeries]]:
    """specs: [(code, target_weight, amount)]，amount 模式便于精确控制市值。"""
    funds = [
        Fund(code=code, name=code, category="测试", target_weight=weight, amount=amount)
        for code, weight, amount in specs
    ]
    return Portfolio(name="测试组合", funds=funds), make_nav([code for code, _, _ in specs])


class TestAllocateCents(unittest.TestCase):
    def test_exact_sum_and_order(self) -> None:
        allocation = allocate_cents(100, [0.5, 0.3, 0.2])
        self.assertEqual(allocation, [50, 30, 20])
        self.assertEqual(sum(allocate_cents(101, [1, 1, 1])), 101)

    def test_zero_and_empty(self) -> None:
        self.assertEqual(allocate_cents(0, [0.5, 0.5]), [0, 0])
        self.assertEqual(allocate_cents(100, []), [])


class TestRebalance(unittest.TestCase):
    def test_pure_rebalance_sell_and_buy(self) -> None:
        portfolio, nav = make_portfolio([("A", 0.5, 6000), ("B", 0.5, 4000)])
        result = rebalance_portfolio(portfolio, nav)
        self.assertEqual(result["mode"], "rebalance")
        self.assertAlmostEqual(result["summary"]["buy_total"], 1000.0)
        self.assertAlmostEqual(result["summary"]["sell_total"], 1000.0)
        self.assertAlmostEqual(result["summary"]["net_amount"], 0.0)
        by_code = {row["code"]: row for row in result["funds"]}
        self.assertEqual(by_code["A"]["action"], "sell")
        self.assertAlmostEqual(by_code["A"]["amount"], 1000.0)
        self.assertEqual(by_code["B"]["action"], "buy")
        self.assertAlmostEqual(by_code["B"]["amount"], 1000.0)

    def test_pure_rebalance_conservation_with_fractional_cents(self) -> None:
        portfolio, nav = make_portfolio(
            [("A", 1 / 3, 1000.01), ("B", 1 / 3, 1000.02), ("C", 1 / 3, 1000.03)]
        )
        result = rebalance_portfolio(portfolio, nav)
        buys = sum(row["amount"] for row in result["funds"] if row["action"] == "buy")
        sells = sum(row["amount"] for row in result["funds"] if row["action"] == "sell")
        self.assertAlmostEqual(buys, sells, places=6)
        self.assertAlmostEqual(buys, result["summary"]["buy_total"], places=6)
        self.assertAlmostEqual(sells, result["summary"]["sell_total"], places=6)
        for row in result["funds"]:
            cents = row["amount"] * 100
            self.assertAlmostEqual(cents, round(cents), places=6)
            self.assertGreaterEqual(row["amount"], 0.0)

    def test_hold_when_already_balanced(self) -> None:
        portfolio, nav = make_portfolio([("A", 0.5, 5000), ("B", 0.5, 5000)])
        result = rebalance_portfolio(portfolio, nav)
        self.assertTrue(all(row["action"] == "hold" for row in result["funds"]))
        self.assertAlmostEqual(result["summary"]["buy_total"], 0.0)
        self.assertAlmostEqual(result["summary"]["sell_total"], 0.0)

    def test_cash_only_buys_no_sell_and_within_cash(self) -> None:
        portfolio, nav = make_portfolio([("A", 0.5, 8000), ("B", 0.5, 2000)])
        result = rebalance_portfolio(portfolio, nav, cash=1000)
        self.assertEqual(result["mode"], "cash")
        self.assertAlmostEqual(result["summary"]["sell_total"], 0.0)
        self.assertLessEqual(result["summary"]["buy_total"], 1000.0 + 1e-9)
        self.assertAlmostEqual(result["summary"]["buy_total"], 1000.0)
        by_code = {row["code"]: row for row in result["funds"]}
        self.assertEqual(by_code["A"]["action"], "hold")
        self.assertEqual(by_code["A"]["amount"], 0.0)
        self.assertEqual(by_code["B"]["action"], "buy")
        self.assertAlmostEqual(by_code["B"]["amount"], 1000.0)
        self.assertTrue(all(row["action"] != "sell" for row in result["funds"]))

    def test_cash_scaled_across_multiple_underweights(self) -> None:
        portfolio, nav = make_portfolio(
            [("A", 0.3, 6000), ("B", 0.3, 3000), ("C", 0.4, 1000)]
        )
        result = rebalance_portfolio(portfolio, nav, cash=500)
        self.assertAlmostEqual(result["summary"]["buy_total"], 500.0)
        self.assertAlmostEqual(result["summary"]["sell_total"], 0.0)
        self.assertAlmostEqual(result["summary"]["cash_left"], 0.0)
        by_code = {row["code"]: row for row in result["funds"]}
        self.assertEqual(by_code["A"]["action"], "hold")
        self.assertEqual(by_code["B"]["action"], "buy")
        self.assertEqual(by_code["C"]["action"], "buy")
        # B 缺口 150，C 缺口 3200，按缺口比例分 500：B 约 22.39，C 约 477.61
        self.assertAlmostEqual(by_code["B"]["amount"], 22.39, places=2)
        self.assertAlmostEqual(by_code["C"]["amount"], 477.61, places=2)

    def test_cash_rounding_two_decimals_and_conservation(self) -> None:
        portfolio, nav = make_portfolio(
            [("A", 0.2, 1000.01), ("B", 0.3, 1000.02), ("C", 0.5, 1000.03)]
        )
        result = rebalance_portfolio(portfolio, nav, cash=123.45)
        buys = sum(
            row["amount"] for row in result["funds"] if row["action"] == "buy"
        )
        self.assertAlmostEqual(buys, 123.45, places=6)
        self.assertAlmostEqual(buys, result["summary"]["buy_total"], places=6)
        for row in result["funds"]:
            cents = row["amount"] * 100
            self.assertAlmostEqual(cents, round(cents), places=6)

    def test_currency_case_uses_shares_and_latest_nav(self) -> None:
        funds = [
            Fund(code="A", name="A", category="股票型", target_weight=0.5, shares=100),
            Fund(code="B", name="B", category="债券型", target_weight=0.5, shares=100),
        ]
        portfolio = Portfolio(name="份额组合", funds=funds)
        dates = [date(2024, 1, 1), date(2024, 1, 2)]
        nav = {
            "A": NavSeries(code="A", dates=dates, navs=[1.0, 2.0]),
            "B": NavSeries(code="B", dates=dates, navs=[1.0, 1.0]),
        }
        result = rebalance_portfolio(portfolio, nav)
        self.assertAlmostEqual(result["total_value"], 300.0)
        by_code = {row["code"]: row for row in result["funds"]}
        self.assertAlmostEqual(by_code["A"]["current_value"], 200.0)
        self.assertAlmostEqual(by_code["B"]["current_value"], 100.0)
        self.assertEqual(by_code["A"]["action"], "sell")
        self.assertEqual(by_code["B"]["action"], "buy")
        self.assertAlmostEqual(by_code["A"]["amount"], 50.0)

    def test_negative_cash_rejected(self) -> None:
        portfolio, nav = make_portfolio([("A", 0.5, 5000), ("B", 0.5, 5000)])
        with self.assertRaises(PortfolioValidationError):
            rebalance_portfolio(portfolio, nav, cash=-1)


if __name__ == "__main__":
    unittest.main()
