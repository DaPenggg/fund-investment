"""从真实指数基金池数据（data/fund_universe_nav.csv）生成示例组合与示例净值。

数据来源：天天基金/东方财富真实复权净值（由 scripts/fetch_eastmoney.py 抓取，截至 2026-12-31）。
本脚本不联网，仅从仓库内真实数据提取以下偏好资产组合（不配置 A股宽基与黄金）：
- 021550.OF 博时中证红利低波动100ETF联接A（红利指数，默认首选，跟踪 930955.CSI）25%
- 512890 红利低波ETF华泰柏瑞（红利指数，原场内备选/对比，跟踪 H30269）15%
- 513100 纳指ETF国泰（海外指数）15%
- 513500 标普500ETF博时（海外指数）20%
- 511010 国债ETF国泰（债券指数）15%
- 511880 银华日利ETF（货币指数）10%
创业板指与科创50 仅在估值历史分位 <= 阈值时配置；示例组合不包含当前未触发低估条件的条件卫星。
注意：021550.OF 成立于 2024-07-19，故示例组合共同区间从 2024-07-19 开始（不伪造更早历史）；这是短窗口演示，不代表长期。

用法: python3 scripts/generate_sample_data.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SAMPLE_FUNDS: list[tuple[str, float]] = [
    ("021550.OF", 0.25),
    ("512890", 0.15),
    ("513100", 0.15),
    ("513500", 0.20),
    ("511010", 0.15),
    ("511880", 0.10),
]
TOTAL_ASSETS = 100000.0


def load_metadata() -> dict[str, dict[str, str]]:
    with (DATA_DIR / "fund_metadata.csv").open("r", encoding="utf-8-sig", newline="") as handle:
        return {row["fund_code"]: row for row in csv.DictReader(handle)}


def load_universe_nav() -> dict[str, dict[str, tuple[str, float]]]:
    by_code: dict[str, dict[str, tuple[str, float]]] = {}
    with (DATA_DIR / "fund_universe_nav.csv").open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            code = row["fund_code"].strip()
            raw_nav = row["nav"].strip()
            by_code.setdefault(code, {})[row["date"].strip()] = (raw_nav, float(raw_nav))
    return by_code


def main() -> None:
    metadata = load_metadata()
    nav_by_code = load_universe_nav()
    codes = [code for code, _ in SAMPLE_FUNDS]
    missing = [code for code in codes if code not in nav_by_code or code not in metadata]
    if missing:
        raise SystemExit(f"真实基金池缺少示例基金: {missing}")
    common_dates = sorted(
        set.intersection(*(set(nav_by_code[code].keys()) for code in codes))
    )
    if len(common_dates) < 2:
        raise SystemExit("示例基金共同交易日不足")
    start_date = common_dates[0]
    end_date = common_dates[-1]

    with (DATA_DIR / "sample_nav.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["date", "fund_code", "nav"])
        for day in common_dates:
            for code in codes:
                writer.writerow([day, code, nav_by_code[code][day][0]])

    funds = []
    for code, weight in SAMPLE_FUNDS:
        meta = metadata[code]
        # 按最新共同交易日真实净值与总资产计算份额
        latest_nav = nav_by_code[code][end_date][1]
        shares = round(TOTAL_ASSETS * weight / latest_nav, 6)
        funds.append(
            {
                "code": code,
                "name": meta["name"],
                "category": meta["category"],
                "target_weight": weight,
                "shares": shares,
            }
        )
    portfolio = {
        "name": "红利+低估创业板+美股 指数示例组合",
        "base_currency": "CNY",
        "data_source": "天天基金/东方财富（复权净值）",
        "as_of": end_date,
        "start_date": start_date,
        "observations": len(common_dates),
        "total_assets": TOTAL_ASSETS,
        "note": "真实指数基金偏好示例组合（红利默认 021550.OF 博时红利低波100 A，保留 512890 原场内红利低波对比；美股/债券/货币；创业板与科创50仅在低估时配置，示例组合不含条件卫星与黄金；条件卫星按真实估值动态触发）。021550.OF 成立 2024-07-19，示例共同区间自 2024-07-19 起（约 2.5 年短窗口，不伪造历史）；仅研究演示，不构成投资建议；历史业绩不代表未来。",
        "funds": funds,
    }
    (DATA_DIR / "sample_portfolio.json").write_text(
        json.dumps(portfolio, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"已生成样例组合与真实净值: {len(codes)} 只基金，{len(common_dates)} 个共同交易日 "
        f"({start_date} ~ {end_date})"
    )


if __name__ == "__main__":
    main()
