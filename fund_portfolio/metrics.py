"""绩效指标计算：收益、波动、回撤、夏普与相关性。"""

from __future__ import annotations

import math
from typing import Sequence

from .models import FundPerformance


def returns_from_navs(navs: Sequence[float]) -> list[float]:
    """由净值序列计算逐期收益率 r_t = NAV_t / NAV_{t-1} - 1。"""
    if len(navs) < 2:
        raise ValueError("计算收益率至少需要 2 个净值点")
    return [navs[i] / navs[i - 1] - 1.0 for i in range(1, len(navs))]


def period_return(navs: Sequence[float]) -> float:
    """区间收益率 = NAV_end / NAV_start - 1。"""
    if len(navs) < 2:
        raise ValueError("计算区间收益率至少需要 2 个净值点")
    return navs[-1] / navs[0] - 1.0


def annualized_return(navs: Sequence[float], periods_per_year: int) -> float:
    """几何年化收益率。

    N 个净值点对应 N-1 个收益率区间：
    (NAV_end / NAV_start) ** (periods_per_year / (N - 1)) - 1。
    """
    if len(navs) < 2:
        raise ValueError("计算年化收益率至少需要 2 个净值点")
    if periods_per_year <= 0:
        raise ValueError("年化因子必须为正数")
    n_periods = len(navs) - 1
    growth = navs[-1] / navs[0]
    return growth ** (periods_per_year / n_periods) - 1.0


def annualized_volatility(returns: Sequence[float], periods_per_year: int) -> float:
    """年化波动率 = 收益率样本标准差（ddof=1） * sqrt(年化因子)。"""
    if periods_per_year <= 0:
        raise ValueError("年化因子必须为正数")
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(periods_per_year)


def max_drawdown(navs: Sequence[float]) -> float:
    """最大回撤 = max(1 - NAV_t / running_max(NAV))，返回 [0, 1) 之间的正数。"""
    if len(navs) < 2:
        raise ValueError("计算最大回撤至少需要 2 个净值点")
    peak = navs[0]
    worst = 0.0
    for nav in navs:
        if nav > peak:
            peak = nav
        drawdown = 1.0 - nav / peak
        if drawdown > worst:
            worst = drawdown
    return worst


def sharpe_ratio(
    ann_return: float, ann_volatility: float, risk_free_rate: float
) -> float | None:
    """夏普比率 = (年化收益率 - 无风险利率) / 年化波动率；波动率为 0 时返回 None。"""
    if ann_volatility <= 0:
        return None
    return (ann_return - risk_free_rate) / ann_volatility


def portfolio_nav_from_returns(
    returns_by_fund: dict[str, list[float]],
    weights: dict[str, float],
    initial_nav: float = 1.0,
) -> list[float]:
    """按初始权重加权日收益率并累乘得到组合净值（固定权重口径）。

    组合日收益率 r_p,t = Σ w_i * r_i,t；组合净值 NAV_p,t = NAV_p,t-1 * (1 + r_p,t)。
    """
    if not returns_by_fund:
        raise ValueError("至少需要一只基金的收益率序列")
    length = len(next(iter(returns_by_fund.values())))
    if length == 0:
        raise ValueError("收益率序列不能为空")
    for code, series in returns_by_fund.items():
        if len(series) != length:
            raise ValueError(f"基金 {code} 的收益率序列长度不一致")
    portfolio_returns = []
    for index in range(length):
        r = sum(weights[code] * series[index] for code, series in returns_by_fund.items())
        portfolio_returns.append(r)
    navs = [initial_nav]
    for r in portfolio_returns:
        navs.append(navs[-1] * (1.0 + r))
    return navs


def compute_performance(
    navs: Sequence[float], periods_per_year: int, risk_free_rate: float
) -> FundPerformance:
    """一次性计算区间收益、年化收益、年化波动、最大回撤和夏普比率。"""
    returns = returns_from_navs(navs)
    ann_return = annualized_return(navs, periods_per_year)
    ann_vol = annualized_volatility(returns, periods_per_year)
    return FundPerformance(
        period_return=period_return(navs),
        annualized_return=ann_return,
        annualized_volatility=ann_vol,
        max_drawdown=max_drawdown(navs),
        sharpe_ratio=sharpe_ratio(ann_return, ann_vol, risk_free_rate),
    )


def pearson_correlation(x: Sequence[float], y: Sequence[float]) -> float | None:
    """皮尔逊相关系数；样本不足或任一方差为 0 时返回 None。"""
    if len(x) != len(y) or len(x) < 2:
        return None
    n = len(x)
    mean_x = sum(x) / n
    mean_y = sum(y) / n
    cov = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y))
    var_x = sum((a - mean_x) ** 2 for a in x)
    var_y = sum((b - mean_y) ** 2 for b in y)
    if var_x <= 0 or var_y <= 0:
        return None
    result = cov / math.sqrt(var_x * var_y)
    # 消除浮点误差导致的 1.0000000000000002
    return max(-1.0, min(1.0, result))


def correlation_matrix(
    returns_by_fund: dict[str, list[float]]
) -> tuple[list[str], list[list[float | None]]]:
    """计算基金间收益率相关性矩阵（对角线为 1，无常数序列时为 None）。"""
    codes = list(returns_by_fund.keys())
    matrix: list[list[float | None]] = []
    for i, code_i in enumerate(codes):
        row: list[float | None] = []
        for j, code_j in enumerate(codes):
            if i == j:
                series = returns_by_fund[code_i]
                row.append(1.0 if len(series) >= 2 else None)
            else:
                row.append(pearson_correlation(returns_by_fund[code_i], returns_by_fund[code_j]))
        matrix.append(row)
    return codes, matrix
