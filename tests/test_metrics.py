"""指标计算单元测试（含手算样例）。"""

from __future__ import annotations

import math
import unittest

from fund_portfolio.metrics import (
    annualized_return,
    annualized_volatility,
    compute_performance,
    correlation_matrix,
    max_drawdown,
    pearson_correlation,
    period_return,
    portfolio_nav_from_returns,
    returns_from_navs,
    sharpe_ratio,
)


class TestReturnsAndPerformance(unittest.TestCase):
    def test_returns_from_navs(self) -> None:
        returns = returns_from_navs([100.0, 110.0, 99.0])
        self.assertAlmostEqual(returns[0], 0.10)
        self.assertAlmostEqual(returns[1], -0.10)

    def test_hand_calculated_metrics(self) -> None:
        # 净值 100 -> 110 -> 99：收益 +10%、-10%
        navs = [100.0, 110.0, 99.0]
        self.assertAlmostEqual(period_return(navs), -0.01)

        # 年化因子取 2（周频口径便于手算）：N-1=2 个区间，几何年化 = 0.99^(2/2)-1 = -0.01
        self.assertAlmostEqual(annualized_return(navs, periods_per_year=2), -0.01)

        # 收益率样本标准差 = sqrt(((0.1)^2 + (-0.1)^2) / 1) = sqrt(0.02)
        # 年化波动 = sqrt(0.02) * sqrt(2) = 0.2
        vol = annualized_volatility(returns_from_navs(navs), periods_per_year=2)
        self.assertAlmostEqual(vol, 0.2)

        # 最大回撤：110 -> 99，回撤 1 - 99/110 = 0.1
        self.assertAlmostEqual(max_drawdown(navs), 0.1)

        # 夏普 = (-0.01 - 0.02) / 0.2 = -0.15
        self.assertAlmostEqual(sharpe_ratio(-0.01, 0.2, 0.02), -0.15)

        perf = compute_performance(navs, periods_per_year=2, risk_free_rate=0.02)
        self.assertAlmostEqual(perf.period_return, -0.01)
        self.assertAlmostEqual(perf.annualized_return, -0.01)
        self.assertAlmostEqual(perf.annualized_volatility, 0.2)
        self.assertAlmostEqual(perf.max_drawdown, 0.1)
        self.assertAlmostEqual(perf.sharpe_ratio, -0.15)

    def test_geometric_annualized_return(self) -> None:
        # 单个区间：1.0 -> 1.21，年化因子 2 => 1.21^2 - 1 = 0.4641
        self.assertAlmostEqual(annualized_return([1.0, 1.21], 2), 0.4641)
        # 日频 252：约一年 252 个区间，翻倍年化约为 2^(252/252)-1 = 1.0
        navs = [1.0] + [2.0 ** (i / 252.0) for i in range(1, 253)]
        self.assertAlmostEqual(annualized_return(navs, 252), 1.0, places=9)

    def test_max_drawdown_multiple_peaks(self) -> None:
        navs = [100.0, 120.0, 90.0, 110.0, 150.0, 120.0]
        # 最大回撤为 120 -> 90：1 - 90/120 = 0.25
        self.assertAlmostEqual(max_drawdown(navs), 0.25)
        # 单调上涨回撤为 0
        self.assertAlmostEqual(max_drawdown([1.0, 1.1, 1.2]), 0.0)

    def test_zero_volatility_sharpe_is_none(self) -> None:
        self.assertIsNone(sharpe_ratio(0.05, 0.0, 0.02))
        # 净值 1 -> 2 -> 4，两期收益率均为 +100%，波动为 0
        perf = compute_performance([1.0, 2.0, 4.0], 252, 0.02)
        self.assertEqual(perf.annualized_volatility, 0.0)
        self.assertIsNone(perf.sharpe_ratio)

    def test_portfolio_nav_from_returns(self) -> None:
        returns = {"A": [0.10, -0.10], "B": [0.0, 0.0]}
        weights = {"A": 0.5, "B": 0.5}
        navs = portfolio_nav_from_returns(returns, weights)
        self.assertAlmostEqual(navs[0], 1.0)
        self.assertAlmostEqual(navs[1], 1.05)
        self.assertAlmostEqual(navs[2], 1.05 * 0.95)


class TestCorrelation(unittest.TestCase):
    def test_correlation_values(self) -> None:
        self.assertAlmostEqual(pearson_correlation([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertAlmostEqual(pearson_correlation([1, 2, 3], [6, 4, 2]), -1.0)
        self.assertIsNone(pearson_correlation([1, 1, 1], [1, 2, 3]))
        self.assertIsNone(pearson_correlation([1], [2]))

    def test_correlation_matrix_shape_and_diagonal(self) -> None:
        codes, matrix = correlation_matrix({"A": [0.1, -0.1, 0.2], "B": [0.2, -0.2, 0.4]})
        self.assertEqual(codes, ["A", "B"])
        self.assertEqual(len(matrix), 2)
        self.assertEqual(matrix[0][0], 1.0)
        self.assertEqual(matrix[1][1], 1.0)
        self.assertAlmostEqual(matrix[0][1], 1.0)
        self.assertAlmostEqual(matrix[1][0], 1.0)


if __name__ == "__main__":
    unittest.main()
