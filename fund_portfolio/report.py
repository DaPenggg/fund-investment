"""生成 Markdown 格式的投研报告。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .analysis import analyze_portfolio
from .rebalance import rebalance_portfolio
from .models import Portfolio


def _pct(value: float, digits: int = 2, signed: bool = False) -> str:
    if signed:
        return f"{value * 100:+.{digits}f}%"
    return f"{value * 100:.{digits}f}%"


def _num(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "-"
    return f"{value:.{digits}f}"


def _money(value: float) -> str:
    return f"{value:,.2f}"


def build_markdown_report(
    portfolio: Portfolio,
    nav_data: dict[str, Any],
    risk_free_rate: float = 0.02,
    cash: float = 0.0,
) -> str:
    """生成 Markdown 投研报告文本。"""
    analysis = analyze_portfolio(portfolio, nav_data, risk_free_rate)
    rebalance = rebalance_portfolio(portfolio, nav_data, cash)

    meta = analysis["portfolio"]
    allocation = analysis["allocation"]
    performance = analysis["performance"]
    correlation = analysis["correlation"]
    diversification = analysis["diversification"]
    frequency_label = "日频" if meta["frequency"] == "daily" else "周频"

    lines: list[str] = []
    lines.append(f"# 基金组合投研报告：{meta['name']}")
    lines.append("")
    lines.append(
        f"- 数据区间：{meta['start_date']} 至 {meta['as_of']}"
        f"（{meta['observations']} 个观测点，{frequency_label}，年化因子 {meta['annualization_factor']}）"
    )
    lines.append(f"- 无风险利率：{_pct(meta['risk_free_rate'])}")
    lines.append(f"- 组合当前总市值：{_money(allocation['total_value'])} {meta['base_currency']}")
    lines.append("")

    lines.append("## 1. 组合配置")
    lines.append("")
    lines.append("| 代码 | 名称 | 类别 | 目标权重 | 当前权重 | 权重偏差 | 最新净值 | 当前市值 |")
    lines.append("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |")
    for row in allocation["funds"]:
        lines.append(
            f"| {row['code']} | {row['name']} | {row['category']} | "
            f"{_pct(row['target_weight'])} | {_pct(row['current_weight'])} | "
            f"{_pct(row['weight_deviation'], signed=True)} | "
            f"{row['latest_nav']:.4f} | {_money(row['current_value'])} |"
        )
    lines.append("")

    lines.append("### 类别分布")
    lines.append("")
    lines.append("| 类别 | 目标权重 | 当前权重 | 权重偏差 | 当前市值 |")
    lines.append("| --- | ---: | ---: | ---: | ---: |")
    for row in allocation["category_distribution"]:
        lines.append(
            f"| {row['category']} | {_pct(row['target_weight'])} | "
            f"{_pct(row['current_weight'])} | {_pct(row['weight_deviation'], signed=True)} | "
            f"{_money(row['current_value'])} |"
        )
    lines.append("")

    lines.append("## 2. 绩效分析")
    lines.append("")
    lines.append("| 对象 | 区间收益 | 年化收益 | 年化波动 | 最大回撤 | 夏普比率 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
    port_perf = performance["portfolio"]
    lines.append(
        f"| 组合 | {_pct(port_perf['period_return'])} | "
        f"{_pct(port_perf['annualized_return'])} | "
        f"{_pct(port_perf['annualized_volatility'])} | "
        f"{_pct(port_perf['max_drawdown'])} | {_num(port_perf['sharpe_ratio'])} |"
    )
    for row in performance["funds"]:
        lines.append(
            f"| {row['code']} {row['name']} | {_pct(row['period_return'])} | "
            f"{_pct(row['annualized_return'])} | {_pct(row['annualized_volatility'])} | "
            f"{_pct(row['max_drawdown'])} | {_num(row['sharpe_ratio'])} |"
        )
    lines.append("")

    lines.append("## 3. 相关性矩阵")
    lines.append("")
    codes = correlation["codes"]
    lines.append("| | " + " | ".join(codes) + " |")
    lines.append("| --- | " + " | ".join(["---:"] * len(codes)) + " |")
    for i, code in enumerate(codes):
        values = " | ".join(
            "1.00" if i == j else _num(correlation["matrix"][i][j]) for j in range(len(codes))
        )
        lines.append(f"| {code} | {values} |")
    lines.append("")

    lines.append("## 4. 分散度提示")
    lines.append("")
    for hint in diversification["hints"]:
        lines.append(f"- {hint}")
    lines.append("")

    lines.append("## 5. 再平衡建议")
    lines.append("")
    summary = rebalance["summary"]
    if rebalance["mode"] == "cash":
        lines.append(
            f"新增现金 {_money(rebalance['cash_input'])}，只买不卖："
            "按各基金正缺口比例分配，卖出金额为 0。"
        )
    else:
        lines.append("按目标权重再平衡：卖出高配、买入低配，买卖金额守恒。")
    lines.append("")
    lines.append("| 代码 | 名称 | 当前市值 | 当前权重 | 目标权重 | 目标市值 | 操作 | 金额 |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |")
    action_label = {"buy": "买入", "sell": "卖出", "hold": "持有不动"}
    for row in rebalance["funds"]:
        lines.append(
            f"| {row['code']} | {row['name']} | {_money(row['current_value'])} | "
            f"{_pct(row['current_weight'])} | {_pct(row['target_weight'])} | "
            f"{_money(row['target_value'])} | {action_label[row['action']]} | "
            f"{_money(row['amount'])} |"
        )
    lines.append("")
    lines.append(f"- 买入合计：{_money(summary['buy_total'])}")
    lines.append(f"- 卖出合计：{_money(summary['sell_total'])}")
    lines.append(f"- 净投入：{_money(summary['net_amount'])}")
    if rebalance["mode"] == "cash":
        lines.append(f"- 新增现金：{_money(summary['cash_input'])}，已使用：{_money(summary['cash_used'])}，剩余：{_money(summary['cash_left'])}")
    lines.append("")
    return "\n".join(lines)


def write_markdown_report(
    portfolio: Portfolio,
    nav_data: dict[str, Any],
    out_path: str,
    risk_free_rate: float = 0.02,
    cash: float = 0.0,
) -> str:
    """生成并写入 Markdown 报告，返回报告路径。"""
    content = build_markdown_report(portfolio, nav_data, risk_free_rate, cash)
    path = Path(out_path)
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path)
