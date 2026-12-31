"""基金组合的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Fund:
    """组合中的一只基金。

    持仓金额来源二选一：
    - shares：持有份额，当前市值 = 最新净值 * shares；
    - amount：持有金额（元），当前市值直接取该金额。
    """

    code: str
    name: str
    category: str
    target_weight: float
    shares: float | None = None
    amount: float | None = None


@dataclass(frozen=True)
class Portfolio:
    """基金组合配置。"""

    name: str
    funds: list[Fund]
    base_currency: str = "CNY"


@dataclass(frozen=True)
class FundPerformance:
    """单只基金或组合的绩效指标。"""

    period_return: float
    annualized_return: float
    annualized_volatility: float
    max_drawdown: float
    sharpe_ratio: float | None

    def to_dict(self) -> dict[str, float | None]:
        return {
            "period_return": self.period_return,
            "annualized_return": self.annualized_return,
            "annualized_volatility": self.annualized_volatility,
            "max_drawdown": self.max_drawdown,
            "sharpe_ratio": self.sharpe_ratio,
        }


@dataclass(frozen=True)
class NavSeries:
    """按日期升序排列的净值序列。"""

    code: str
    dates: list[date]
    navs: list[float]
