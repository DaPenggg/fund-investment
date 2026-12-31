#!/usr/bin/env python3
"""生成 GitHub Pages 静态前瞻预测页（forecast.html / forecast.json）。

用法:
    python3 scripts/build_forecast_page.py --out-dir site_dist

可在 scripts/build_pages.py 构建 Pages 后调用本脚本，或直接复制
`fund_portfolio.forecast_pages.render_forecast_section_html(payload)` 的输出来嵌入现有页面。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fund_portfolio.forecast_pages import main

if __name__ == "__main__":
    raise SystemExit(main())
