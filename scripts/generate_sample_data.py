"""生成确定性的示例净值数据 data/sample_nav.csv。

用法: python3 scripts/generate_sample_data.py
固定随机种子，重复运行结果完全一致。
"""

from __future__ import annotations

import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20261231
START = date(2024, 1, 2)
END = date(2026, 12, 31)

# 代码: (年化漂移, 年化波动, 市场因子暴露, 起始净值)
# 合成示例净值（非真实行情），对应 data/sample_portfolio.json 中的指数基金示例
FUND_PARAMS: dict[str, tuple[float, float, float, float]] = {
    "110020": (0.08, 0.22, 0.75, 1.0),  # A股宽基指数示例
    "161725": (0.05, 0.28, 0.65, 1.0),  # 红利指数示例（波动较大）
    "163402": (0.06, 0.14, 0.55, 1.0),  # A股宽基指数示例 2
    "000171": (0.035, 0.035, 0.15, 1.0),  # 债券指数示例（平稳）
    "000198": (0.02, 0.0001, 0.0, 1.0),  # 货币指数示例（极低波动、单调递增）
}


def business_days(start: date, end: date) -> list[date]:
    days: list[date] = []
    current = start
    while current <= end:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def generate() -> list[tuple[date, str, float]]:
    rng = random.Random(SEED)
    days = business_days(START, END)
    navs = {code: params[3] for code, params in FUND_PARAMS.items()}
    rows: list[tuple[date, str, float]] = []
    for day in days:
        market_z = rng.gauss(0.0, 1.0)
        for code, (drift, vol, beta, _) in FUND_PARAMS.items():
            idio = rng.gauss(0.0, 1.0)
            if code == "000198":
                # 货币型：小额每日计息，夹带极微弱扰动并保证非负收益
                r = drift / 252.0 + 0.00001 * idio
                r = max(r, 0.00001)
            else:
                daily_vol = vol / math.sqrt(252.0)
                factor = beta * market_z + math.sqrt(max(0.0, 1.0 - beta * beta)) * idio
                r = drift / 252.0 + daily_vol * factor
                r = max(r, -0.09)  # 限制极端单日跌幅
            navs[code] = navs[code] * (1.0 + r)
            rows.append((day, code, round(navs[code], 4)))
    return rows


def main() -> None:
    out_path = Path(__file__).resolve().parent.parent / "data" / "sample_nav.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows = generate()
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "fund_code", "nav"])
        for day, code, nav in rows:
            writer.writerow([day.isoformat(), code, f"{nav:.4f}"])
    print(f"已生成 {out_path}，共 {len(rows)} 行")


if __name__ == "__main__":
    main()
