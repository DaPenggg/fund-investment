"""组合分析：配置、类别分布、绩效、相关性与分散度提示。"""

from __future__ import annotations

from typing import Any

from .data import (
    align_nav_series,
    detect_frequency,
    latest_navs,
)
from .metrics import (
    compute_performance,
    correlation_matrix,
    portfolio_nav_from_returns,
    returns_from_navs,
)
from .models import Portfolio


def current_holdings(
    portfolio: Portfolio, nav_data: dict[str, Any]
) -> tuple[list[dict[str, Any]], float]:
    """计算每只基金最新市值与当前权重。

    - shares 模式：当前市值 = 最新净值 * shares；
    - amount 模式：当前市值 = amount。
    """
    codes = [fund.code for fund in portfolio.funds]
    latest = latest_navs(nav_data, codes)
    rows: list[dict[str, Any]] = []
    total_value = 0.0
    for fund in portfolio.funds:
        latest_nav = latest[fund.code]
        if fund.shares is not None:
            value = fund.shares * latest_nav
        else:
            value = float(fund.amount or 0.0)
        total_value += value
        rows.append(
            {
                "code": fund.code,
                "name": fund.name,
                "category": fund.category,
                "target_weight": fund.target_weight,
                "latest_nav": latest_nav,
                "shares": fund.shares,
                "amount": fund.amount,
                "current_value": value,
            }
        )
    if total_value <= 0:
        raise ValueError("组合当前总市值必须大于 0")
    for row in rows:
        row["current_weight"] = row["current_value"] / total_value
        row["weight_deviation"] = row["current_weight"] - row["target_weight"]
    return rows, total_value


def build_diversification_hints(
    funds: list[dict[str, Any]],
    category_distribution: list[dict[str, Any]],
    codes: list[str],
    matrix: list[list[float | None]],
) -> list[str]:
    """生成简单的分散度提示。"""
    hints: list[str] = []
    fund_count = len(funds)
    if fund_count < 3:
        hints.append(f"基金数量为 {fund_count} 只（少于 3 只），分散度不足。")

    for row in funds:
        if row["target_weight"] > 0.5:
            hints.append(
                f"基金 {row['code']}（{row['name']}）目标权重 {row['target_weight']:.1%}，"
                "单一基金超过 50%，集中度较高。"
            )
        elif row["current_weight"] > 0.5:
            hints.append(
                f"基金 {row['code']}（{row['name']}）当前权重 {row['current_weight']:.1%}，"
                "单一基金超过 50%，集中度较高。"
            )

    for item in category_distribution:
        if item["target_weight"] > 0.8:
            hints.append(
                f"类别「{item['category']}」目标权重 {item['target_weight']:.1%}，"
                "类别集中度超过 80%。"
            )

    high_pairs: list[tuple[str, str, float]] = []
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            corr = matrix[i][j]
            if corr is not None and abs(corr) >= 0.85:
                high_pairs.append((codes[i], codes[j], corr))
    for code_i, code_j, corr in sorted(high_pairs, key=lambda x: -abs(x[2])):
        hints.append(f"基金 {code_i} 与 {code_j} 相关性 {corr:.2f}，分散效果有限。")

    if not hints:
        hints.append("组合分散度良好：基金数量、单一基金/类别集中度与相关性均处于合理区间。")
    return hints


def analyze_portfolio(
    portfolio: Portfolio,
    nav_data: dict[str, Any],
    risk_free_rate: float = 0.02,
) -> dict[str, Any]:
    """执行完整组合分析，返回可直接 JSON 序列化的字典。"""
    codes = [fund.code for fund in portfolio.funds]
    dates, aligned_navs = align_nav_series(nav_data, codes)
    frequency, annualization = detect_frequency(dates)

    holdings, total_value = current_holdings(portfolio, nav_data)

    # 类别分布：按配置中首次出现的类别顺序汇总
    category_map: dict[str, dict[str, float]] = {}
    for row in holdings:
        item = category_map.setdefault(
            row["category"],
            {"target_weight": 0.0, "current_weight": 0.0, "current_value": 0.0},
        )
        item["target_weight"] += row["target_weight"]
        item["current_weight"] += row["current_weight"]
        item["current_value"] += row["current_value"]
    category_distribution = [
        {
            "category": category,
            "target_weight": values["target_weight"],
            "current_weight": values["current_weight"],
            "weight_deviation": values["current_weight"] - values["target_weight"],
            "current_value": values["current_value"],
        }
        for category, values in category_map.items()
    ]

    returns_by_fund = {code: returns_from_navs(aligned_navs[code]) for code in codes}
    weights = {fund.code: fund.target_weight for fund in portfolio.funds}
    portfolio_nav = portfolio_nav_from_returns(returns_by_fund, weights)
    portfolio_perf = compute_performance(
        portfolio_nav, annualization, risk_free_rate
    ).to_dict()

    fund_performances: list[dict[str, Any]] = []
    for fund in portfolio.funds:
        perf = compute_performance(
            aligned_navs[fund.code], annualization, risk_free_rate
        ).to_dict()
        fund_performances.append(
            {
                "code": fund.code,
                "name": fund.name,
                "category": fund.category,
                **perf,
            }
        )

    corr_codes, corr_matrix = correlation_matrix(returns_by_fund)
    hints = build_diversification_hints(
        holdings, category_distribution, corr_codes, corr_matrix
    )

    return {
        "portfolio": {
            "name": portfolio.name,
            "base_currency": portfolio.base_currency,
            "start_date": dates[0].isoformat(),
            "as_of": dates[-1].isoformat(),
            "frequency": frequency,
            "annualization_factor": annualization,
            "observations": len(dates),
            "risk_free_rate": risk_free_rate,
        },
        "allocation": {
            "total_value": total_value,
            "funds": holdings,
            "category_distribution": category_distribution,
        },
        "performance": {
            "portfolio": portfolio_perf,
            "funds": fund_performances,
        },
        "correlation": {
            "codes": corr_codes,
            "matrix": corr_matrix,
        },
        "diversification": {
            "fund_count": len(holdings),
            "max_target_weight": max(row["target_weight"] for row in holdings),
            "hints": hints,
        },
    }
