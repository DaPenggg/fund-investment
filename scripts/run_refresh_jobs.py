#!/usr/bin/env python3
"""运行基金投资定期刷新任务编排（薄 CLI）。

用法：
    python3 scripts/run_refresh_jobs.py --list
    python3 scripts/run_refresh_jobs.py --dry-run --group quick --json
    python3 scripts/run_refresh_jobs.py --group quick --json
    python3 scripts/run_refresh_jobs.py --jobs valuation,hithink_fund --no-retry
    python3 scripts/run_refresh_jobs.py --jobs deploy          # opt-in，需 FUND_INVESTMENT_ALLOW_DEPLOY=1

私有日志/状态默认在 ~/.local/share/fund-investment/（lock、logs/、refresh_status.json），
不在仓库内；测试/隔离可用 --root <临时目录> 或 --state-dir。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fund_portfolio.refresh_jobs import main


if __name__ == "__main__":
    raise SystemExit(main())
