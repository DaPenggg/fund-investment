"""指数基金组合使用的类别常量（仅被动指数/ETF/联接/QDII 指数/债券指数/货币指数）。"""

from __future__ import annotations

INDEX_CATEGORIES: tuple[str, ...] = (
    "A股宽基指数",
    "红利指数",
    "海外指数",
    "债券指数",
    "货币指数",
    "黄金指数",
)
EQUITY_INDEX_CATEGORIES: tuple[str, ...] = (
    "A股宽基指数",
    "红利指数",
    "海外指数",
    "黄金指数",
)
QDII_INDEX_CATEGORIES: tuple[str, ...] = ("海外指数",)
