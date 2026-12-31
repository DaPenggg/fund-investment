"""指数基金组合使用的类别常量（仅被动指数/ETF/联接/QDII 指数/债券指数/货币指数）。

投资范围按用户偏好收敛：
- A股仅保留红利指数与条件触发（低估时）的创业板指数、科创板指数；
- 美股只保留海外指数（纳斯达克100 / 标普500）；
- 防守仓位保留债券指数与货币指数；不配置黄金与 A股宽基。
"""

from __future__ import annotations

INDEX_CATEGORIES: tuple[str, ...] = (
    "红利指数",
    "创业板指数",
    "科创板指数",
    "海外指数",
    "债券指数",
    "货币指数",
)
EQUITY_INDEX_CATEGORIES: tuple[str, ...] = (
    "红利指数",
    "创业板指数",
    "科创板指数",
    "海外指数",
)
QDII_INDEX_CATEGORIES: tuple[str, ...] = ("海外指数",)
CONDITIONAL_INDEX_CATEGORIES: tuple[str, ...] = ("创业板指数", "科创板指数")
