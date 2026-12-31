"""再平衡与新增现金分配。"""

from __future__ import annotations

import math
from typing import Any, Sequence

from .analysis import current_holdings
from .data import PortfolioValidationError
from .models import Portfolio


def allocate_cents(total_cents: int, weights: Sequence[float]) -> list[int]:
    """按权重把整数分（cents）分配完毕，使用最大余数法保证精确守恒。"""
    n = len(weights)
    if n == 0:
        return []
    if total_cents <= 0:
        return [0] * n
    total_weight = sum(weights)
    if total_weight <= 0:
        weights = [1.0] * n
        total_weight = float(n)
    exact = [total_cents * weight / total_weight for weight in weights]
    floors = [int(math.floor(value)) for value in exact]
    remainder = total_cents - sum(floors)
    order = sorted(
        range(n),
        key=lambda i: (-(exact[i] - floors[i]), i),
    )
    for index in order[:remainder]:
        floors[index] += 1
    return floors


def rebalance_portfolio(
    portfolio: Portfolio,
    nav_data: dict[str, Any],
    cash: float = 0.0,
) -> dict[str, Any]:
    """计算再平衡建议。

    - cash <= 0：标准再平衡。按目标权重分配当前总市值，卖出高配、买入低配，
      买卖合计在分级别精确守恒。
    - cash > 0：只买不卖。将新增现金按各基金正缺口
      max(0, (当前总市值 + 现金) * 目标权重 - 当前市值) 的比例分配；
      若缺口总额超过现金则按比例缩减，现金全部用于买入；卖出金额为 0。
    """
    if not math.isfinite(cash):
        raise PortfolioValidationError("cash 必须是有限数字")
    if cash < 0:
        raise PortfolioValidationError("cash 不能为负数")

    holdings, _ = current_holdings(portfolio, nav_data)
    current_cents = [int(round(row["current_value"] * 100)) for row in holdings]
    total_cents = sum(current_cents)
    if total_cents <= 0:
        raise PortfolioValidationError("组合当前总市值必须大于 0")
    total_value = total_cents / 100.0

    target_weights = [fund.target_weight for fund in portfolio.funds]
    cash_cents = int(round(cash * 100))

    if cash_cents == 0:
        mode = "rebalance"
        target_cents = allocate_cents(total_cents, target_weights)
        deltas = [target_cents[i] - current_cents[i] for i in range(len(holdings))]
        amounts: list[int] = []
        actions: list[str] = []
        for delta in deltas:
            if delta > 0:
                actions.append("buy")
                amounts.append(delta)
            elif delta < 0:
                actions.append("sell")
                amounts.append(-delta)
            else:
                actions.append("hold")
                amounts.append(0)
        buy_total_cents = sum(amounts[i] for i, a in enumerate(actions) if a == "buy")
        sell_total_cents = sum(amounts[i] for i, a in enumerate(actions) if a == "sell")
        cash_used_cents = 0
        cash_left_cents = 0
        target_values = [cents / 100.0 for cents in target_cents]
    else:
        mode = "cash"
        total_after = (total_cents + cash_cents) / 100.0
        deficits: list[float] = []
        target_after_values: list[float] = []
        for index, row in enumerate(holdings):
            target_after = total_after * target_weights[index]
            current_value = current_cents[index] / 100.0
            target_after_values.append(target_after)
            deficits.append(max(0.0, target_after - current_value))
        total_deficit = sum(deficits)
        if total_deficit <= 0:
            alloc_weights = target_weights
            budget_cents = cash_cents
        else:
            alloc_weights = deficits
            deficit_cents_est = total_deficit * 100.0
            if deficit_cents_est < cash_cents - 1e-9:
                budget_cents = max(0, min(cash_cents, int(round(deficit_cents_est))))
            else:
                budget_cents = cash_cents
        buys = allocate_cents(budget_cents, alloc_weights)
        actions = ["buy" if amount > 0 else "hold" for amount in buys]
        amounts = buys
        target_values = target_after_values
        buy_total_cents = sum(buys)
        sell_total_cents = 0
        cash_used_cents = buy_total_cents
        cash_left_cents = cash_cents - cash_used_cents

    funds_result: list[dict[str, Any]] = []
    for index, row in enumerate(holdings):
        current_value = current_cents[index] / 100.0
        target_value = target_values[index]
        funds_result.append(
            {
                "code": row["code"],
                "name": row["name"],
                "category": row["category"],
                "target_weight": row["target_weight"],
                "current_weight": current_cents[index] / total_cents,
                "current_value": current_value,
                "target_value": round(target_value, 2),
                "deviation_amount": round(target_value - current_value, 2),
                "action": actions[index],
                "amount": amounts[index] / 100.0,
            }
        )

    return {
        "portfolio": {
            "name": portfolio.name,
            "base_currency": portfolio.base_currency,
        },
        "mode": mode,
        "total_value": total_value,
        "cash_input": cash_cents / 100.0,
        "funds": funds_result,
        "summary": {
            "buy_total": buy_total_cents / 100.0,
            "sell_total": sell_total_cents / 100.0,
            "net_amount": (buy_total_cents - sell_total_cents) / 100.0,
            "cash_input": cash_cents / 100.0,
            "cash_used": cash_used_cents / 100.0,
            "cash_left": cash_left_cents / 100.0,
        },
    }
