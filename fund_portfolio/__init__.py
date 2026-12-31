"""基金组合分析工具（纯 Python 标准库）。"""

from __future__ import annotations

__version__ = "0.1.0"

from .analysis import analyze_portfolio
from .data import load_nav_csv, load_portfolio
from .rebalance import rebalance_portfolio
from .report import build_markdown_report, write_markdown_report

__all__ = [
    "__version__",
    "analyze_portfolio",
    "build_markdown_report",
    "load_nav_csv",
    "load_portfolio",
    "rebalance_portfolio",
    "write_markdown_report",
]
