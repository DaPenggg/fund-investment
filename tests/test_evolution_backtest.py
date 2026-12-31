"""策略回测器、成本、切分与无前视信号测试。"""

from __future__ import annotations

import unittest
from datetime import date, timedelta

from fund_portfolio.evolution.backtest import (
    MarketData,
    compute_desired_weights,
    compute_rsi,
    make_splits,
    parse_data_split,
    run_backtest,
)
from fund_portfolio.evolution.genes import default_gene, normalize_weights


def make_market(values: dict[str, list[float]], periods_per_year: int = 252) -> MarketData:
    codes = list(values.keys())
    n = len(next(iter(values.values())))
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(n)]
    navs = {code: list(values[code]) for code in codes}
    returns = {}
    for code in codes:
        series = navs[code]
        rets = [0.0]
        for i in range(1, n):
            rets.append(series[i] / series[i - 1] - 1.0)
        returns[code] = rets
    return MarketData(
        codes=codes,
        dates=dates,
        navs=navs,
        returns=returns,
        periods_per_year=periods_per_year,
        frequency="daily" if periods_per_year == 252 else "weekly",
    )


class TestBacktest(unittest.TestCase):
    def test_rsi_known_values(self) -> None:
        up = [1.0 + 0.1 * i for i in range(30)]
        self.assertAlmostEqual(compute_rsi(up, 25, 14), 100.0)
        down = [2.0 - 0.05 * i for i in range(30)]
        self.assertAlmostEqual(compute_rsi(down, 25, 14), 0.0)
        flat = [1.0] * 30
        self.assertAlmostEqual(compute_rsi(flat, 25, 14), 50.0)
        self.assertIsNone(compute_rsi(up, 3, 14))

    def test_desired_weights_no_lookahead(self) -> None:
        values = {
            "A": [1.0 + 0.01 * i for i in range(40)],
            "B": [1.0 + 0.002 * i for i in range(40)],
        }
        gene = default_gene({"A": 0.5, "B": 0.5})
        gene["momentum_weight"] = 0.3
        gene["momentum_lookback"] = 10
        gene["rsi_weight"] = 0.2
        market = make_market(values)
        base = compute_desired_weights(gene, market, 25)
        self.assertAlmostEqual(sum(base.values()), 1.0)
        mutated_values = {
            code: [v if idx <= 25 else v * 5.0 for idx, v in enumerate(series)]
            for code, series in values.items()
        }
        mutated_market = make_market(mutated_values)
        self.assertEqual(base, compute_desired_weights(gene, mutated_market, 25))

    def test_backtest_hand_calculation_single_asset(self) -> None:
        # 252 个日区间翻倍：年化收益约 100%，无波动，基线相同
        values = {"A": [1.0 * (2.0 ** (i / 252.0)) for i in range(253)]}
        market = make_market(values)
        gene = default_gene({"A": 1.0})
        result = run_backtest(
            gene,
            market,
            0,
            252,
            cost_rate=0.001,
            risk_free_rate=0.02,
            baseline_weights={"A": 1.0},
            include_curve=True,
        )
        self.assertAlmostEqual(result["metrics"]["period_return"], 1.0, places=4)
        self.assertAlmostEqual(result["metrics"]["annualized_return"], 1.0, places=4)
        self.assertAlmostEqual(result["metrics"]["max_drawdown"], 0.0, places=6)
        self.assertEqual(result["trades"], 0)
        self.assertEqual(result["trading_cost"], 0.0)
        self.assertAlmostEqual(result["baseline"]["metrics"]["period_return"], 1.0, places=4)
        self.assertEqual(len(result["nav_curve"]["strategy"]), 253)
        self.assertAlmostEqual(result["nav_curve"]["strategy"][-1], 2.0, places=4)

    def test_backtest_costs_reduce_return_and_turnover_recorded(self) -> None:
        values = {
            "A": [1.0 * (1.01 ** i) for i in range(120)],
            "B": [1.0] * 120,
        }
        market = make_market(values)
        gene = default_gene({"A": 0.5, "B": 0.5})
        gene["rebalance_threshold"] = 0.02
        baseline = {"A": 0.5, "B": 0.5}
        no_cost = run_backtest(
            gene,
            market,
            0,
            119,
            cost_rate=0.0,
            baseline_weights=baseline,
        )
        with_cost = run_backtest(
            gene,
            market,
            0,
            119,
            cost_rate=0.01,
            baseline_weights=baseline,
        )
        self.assertGreater(with_cost["trades"], 0)
        self.assertGreater(with_cost["trading_cost"], 0.0)
        self.assertGreater(with_cost["turnover"], 0.0)
        self.assertLess(
            with_cost["metrics"]["period_return"], no_cost["metrics"]["period_return"]
        )
        self.assertGreater(with_cost["baseline"]["trades"], 0)
        self.assertGreater(with_cost["baseline"]["trading_cost"], 0.0)
        # 结果确定性：重复运行完全一致
        repeat = run_backtest(
            gene,
            market,
            0,
            119,
            cost_rate=0.01,
            baseline_weights=baseline,
        )
        self.assertEqual(with_cost, repeat)

    def test_normalize_weights_and_rsi_zero_weight_baseline(self) -> None:
        self.assertEqual(normalize_weights({"A": 1, "B": 3}), {"A": 0.25, "B": 0.75})
        gene = default_gene({"A": 0.6, "B": 0.4})
        market = make_market({"A": [1.0, 1.01, 1.02, 1.03], "B": [1.0, 1.0, 1.0, 1.0]})
        weights = compute_desired_weights(gene, market, 3)
        self.assertAlmostEqual(weights["A"], 0.6)
        self.assertAlmostEqual(weights["B"], 0.4)

    def test_splits_have_purge_and_cover_ratios(self) -> None:
        splits = make_splits(522, ratios=(0.5, 0.25, 0.25), purge=5, warmup=60)
        train = splits["train"]
        validation = splits["validation"]
        holdout = splits["holdout"]
        self.assertEqual(train["end"], 260)
        self.assertEqual(validation["start"], 266)
        self.assertEqual(validation["end"], 390)
        self.assertEqual(holdout["start"], 396)
        self.assertEqual(holdout["end"], 521)
        self.assertEqual(validation["start"] - train["end"] - 1, 5)
        self.assertEqual(holdout["start"] - validation["end"] - 1, 5)
        self.assertGreater(train["end"], train["start"])
        self.assertEqual(parse_data_split("0.5,0.25,0.25"), (0.5, 0.25, 0.25))
        self.assertEqual(parse_data_split("50/25/25"), (0.5, 0.25, 0.25))
        with self.assertRaises(ValueError):
            parse_data_split("0.8,0.2")
        with self.assertRaises(ValueError):
            parse_data_split("0.5,0.5,0.5")
        with self.assertRaises(ValueError):
            make_splits(10)


if __name__ == "__main__":
    unittest.main()
