"""生成确定性的合成指数基金池数据（data/fund_metadata.csv 与 data/fund_universe_nav.csv）。

注意：全部基金名称、代码、净值、规模、费率等均为合成示例数据，仅用于演示“只配置被动指数基金”的
筛选与模型组合流程，不代表任何真实基金或真实业绩。固定随机种子，可重复生成。

数据区间：2022-01-04 至 2026-12-31（约 5 年日频）。
用法: python3 scripts/generate_fund_universe.py
"""

from __future__ import annotations

import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20261231
START = date(2022, 1, 4)
END = date(2026, 12, 31)

META_FIELDS = [
    "fund_code",
    "name",
    "category",
    "sub_type",
    "is_index",
    "tracking_index",
    "index_name",
    "inception_date",
    "scale_billion",
    "fee_rate_pct",
    "manager_name",
    "manager_tenure_years",
    "manager_fund_count",
    "company",
    "tracking_error_pct",
    "institutional_holding_pct",
    "turnover_pct",
    "premium_discount_pct",
]

# 全部为被动指数基金/ETF/联接/QDII 指数/债券指数/货币或同业存单指数（合成示例）
FUNDS: list[dict[str, object]] = [
    # ---------- A股宽基指数（4 通过 + 2 成立时间/跟踪误差淘汰） ----------
    {
        "fund_code": "510300",
        "name": "示例沪深300ETF",
        "category": "A股宽基指数",
        "sub_type": "沪深300",
        "is_index": "true",
        "tracking_index": "沪深300",
        "index_name": "沪深300",
        "inception_date": "2012-05-28",
        "scale_billion": 35.0,
        "fee_rate_pct": 0.20,
        "manager_name": "张明",
        "manager_tenure_years": 7.2,
        "manager_fund_count": 4,
        "company": "示例基金公司A",
        "tracking_error_pct": 0.35,
        "institutional_holding_pct": 35.0,
        "turnover_pct": 85.0,
        "premium_discount_pct": 0.05,
        "_drift": 0.100,
        "_vol": 0.140,
        "_beta": 0.85,
    },
    {
        "fund_code": "510500",
        "name": "示例中证500ETF",
        "category": "A股宽基指数",
        "sub_type": "中证500",
        "is_index": "true",
        "tracking_index": "中证500",
        "index_name": "中证500",
        "inception_date": "2013-02-06",
        "scale_billion": 24.0,
        "fee_rate_pct": 0.20,
        "manager_name": "李娜",
        "manager_tenure_years": 5.5,
        "manager_fund_count": 5,
        "company": "示例基金公司A",
        "tracking_error_pct": 0.45,
        "institutional_holding_pct": 40.0,
        "turnover_pct": 95.0,
        "premium_discount_pct": 0.08,
        "_drift": 0.080,
        "_vol": 0.170,
        "_beta": 0.80,
    },
    {
        "fund_code": "512100",
        "name": "示例中证1000ETF",
        "category": "A股宽基指数",
        "sub_type": "中证1000",
        "is_index": "true",
        "tracking_index": "中证1000",
        "index_name": "中证1000",
        "inception_date": "2016-09-20",
        "scale_billion": 18.0,
        "fee_rate_pct": 0.25,
        "manager_name": "王强",
        "manager_tenure_years": 5.1,
        "manager_fund_count": 3,
        "company": "示例基金公司B",
        "tracking_error_pct": 0.60,
        "institutional_holding_pct": 30.0,
        "turnover_pct": 110.0,
        "premium_discount_pct": 0.10,
        "_drift": 0.070,
        "_vol": 0.200,
        "_beta": 0.75,
    },
    {
        "fund_code": "159919",
        "name": "示例沪深300ETF（深市）",
        "category": "A股宽基指数",
        "sub_type": "沪深300",
        "is_index": "true",
        "tracking_index": "沪深300",
        "index_name": "沪深300",
        "inception_date": "2012-08-15",
        "scale_billion": 20.0,
        "fee_rate_pct": 0.20,
        "manager_name": "钱伟",
        "manager_tenure_years": 6.2,
        "manager_fund_count": 4,
        "company": "示例基金公司B",
        "tracking_error_pct": 0.40,
        "institutional_holding_pct": 38.0,
        "turnover_pct": 80.0,
        "premium_discount_pct": 0.06,
        "_drift": 0.095,
        "_vol": 0.140,
        "_beta": 0.85,
    },
    {
        "fund_code": "563360",
        "name": "示例中证A500ETF",
        "category": "A股宽基指数",
        "sub_type": "中证A500",
        "is_index": "true",
        "tracking_index": "中证A500",
        "index_name": "中证A500",
        "inception_date": "2024-09-20",
        "scale_billion": 30.0,
        "fee_rate_pct": 0.15,
        "manager_name": "周岚",
        "manager_tenure_years": 2.0,
        "manager_fund_count": 2,
        "company": "示例基金公司C",
        "tracking_error_pct": 0.30,
        "institutional_holding_pct": 25.0,
        "turnover_pct": 70.0,
        "premium_discount_pct": 0.05,
        "_drift": 0.080,
        "_vol": 0.150,
        "_beta": 0.80,
    },
    {
        "fund_code": "159338",
        "name": "示例中证A500ETF（另一只）",
        "category": "A股宽基指数",
        "sub_type": "中证A500",
        "is_index": "true",
        "tracking_index": "中证A500",
        "index_name": "中证A500",
        "inception_date": "2024-10-15",
        "scale_billion": 22.0,
        "fee_rate_pct": 0.15,
        "manager_name": "乔木",
        "manager_tenure_years": 2.0,
        "manager_fund_count": 2,
        "company": "示例基金公司C",
        "tracking_error_pct": 2.60,
        "institutional_holding_pct": 20.0,
        "turnover_pct": 65.0,
        "premium_discount_pct": 0.06,
        "_drift": 0.078,
        "_vol": 0.150,
        "_beta": 0.80,
    },
    # ---------- 红利指数（2 通过 + 1 规模/费率淘汰） ----------
    {
        "fund_code": "515080",
        "name": "示例红利低波ETF",
        "category": "红利指数",
        "sub_type": "红利低波",
        "is_index": "true",
        "tracking_index": "中证红利低波动",
        "index_name": "红利低波",
        "inception_date": "2019-01-18",
        "scale_billion": 22.0,
        "fee_rate_pct": 0.50,
        "manager_name": "林涛",
        "manager_tenure_years": 5.8,
        "manager_fund_count": 3,
        "company": "示例基金公司D",
        "tracking_error_pct": 0.50,
        "institutional_holding_pct": 28.0,
        "turnover_pct": 60.0,
        "premium_discount_pct": 0.06,
        "_drift": 0.075,
        "_vol": 0.130,
        "_beta": 0.55,
    },
    {
        "fund_code": "510880",
        "name": "示例红利ETF",
        "category": "红利指数",
        "sub_type": "红利",
        "is_index": "true",
        "tracking_index": "上证红利",
        "index_name": "红利",
        "inception_date": "2007-01-17",
        "scale_billion": 30.0,
        "fee_rate_pct": 0.50,
        "manager_name": "徐帆",
        "manager_tenure_years": 6.0,
        "manager_fund_count": 3,
        "company": "示例基金公司D",
        "tracking_error_pct": 0.55,
        "institutional_holding_pct": 30.0,
        "turnover_pct": 55.0,
        "premium_discount_pct": 0.04,
        "_drift": 0.070,
        "_vol": 0.140,
        "_beta": 0.55,
    },
    {
        "fund_code": "515180",
        "name": "示例红利ETF（高费率）",
        "category": "红利指数",
        "sub_type": "红利",
        "is_index": "true",
        "tracking_index": "中证红利",
        "index_name": "红利",
        "inception_date": "2019-06-10",
        "scale_billion": 1.5,
        "fee_rate_pct": 0.95,
        "manager_name": "顾言",
        "manager_tenure_years": 5.0,
        "manager_fund_count": 2,
        "company": "示例基金公司D",
        "tracking_error_pct": 0.60,
        "institutional_holding_pct": 35.0,
        "turnover_pct": 50.0,
        "premium_discount_pct": 0.05,
        "_drift": 0.065,
        "_vol": 0.140,
        "_beta": 0.55,
    },
    # ---------- 海外指数（2 通过 + 1 溢价淘汰） ----------
    {
        "fund_code": "513100",
        "name": "示例纳指100ETF",
        "category": "海外指数",
        "sub_type": "纳斯达克100",
        "is_index": "true",
        "tracking_index": "纳斯达克100",
        "index_name": "纳斯达克100",
        "inception_date": "2013-05-15",
        "scale_billion": 28.0,
        "fee_rate_pct": 0.65,
        "manager_name": "陈晨",
        "manager_tenure_years": 6.0,
        "manager_fund_count": 3,
        "company": "示例基金公司E",
        "tracking_error_pct": 1.20,
        "institutional_holding_pct": 25.0,
        "turnover_pct": 120.0,
        "premium_discount_pct": 0.35,
        "_drift": 0.100,
        "_vol": 0.220,
        "_beta": 0.65,
    },
    {
        "fund_code": "513500",
        "name": "示例标普500ETF",
        "category": "海外指数",
        "sub_type": "标普500",
        "is_index": "true",
        "tracking_index": "标普500",
        "index_name": "标普500",
        "inception_date": "2013-12-06",
        "scale_billion": 26.0,
        "fee_rate_pct": 0.60,
        "manager_name": "赵敏",
        "manager_tenure_years": 6.2,
        "manager_fund_count": 4,
        "company": "示例基金公司E",
        "tracking_error_pct": 1.10,
        "institutional_holding_pct": 30.0,
        "turnover_pct": 90.0,
        "premium_discount_pct": 0.30,
        "_drift": 0.080,
        "_vol": 0.160,
        "_beta": 0.60,
    },
    {
        "fund_code": "159941",
        "name": "示例纳指100ETF（高溢价）",
        "category": "海外指数",
        "sub_type": "纳斯达克100",
        "is_index": "true",
        "tracking_index": "纳斯达克100",
        "index_name": "纳斯达克100",
        "inception_date": "2015-05-20",
        "scale_billion": 15.0,
        "fee_rate_pct": 0.80,
        "manager_name": "孙悦",
        "manager_tenure_years": 5.2,
        "manager_fund_count": 3,
        "company": "示例基金公司E",
        "tracking_error_pct": 2.40,
        "institutional_holding_pct": 22.0,
        "turnover_pct": 100.0,
        "premium_discount_pct": 3.80,
        "_drift": 0.095,
        "_vol": 0.220,
        "_beta": 0.65,
    },
    # ---------- 债券指数（3 通过 + 1 规模过大淘汰） ----------
    {
        "fund_code": "511010",
        "name": "示例国债ETF",
        "category": "债券指数",
        "sub_type": "国债",
        "is_index": "true",
        "tracking_index": "上证5年期国债",
        "index_name": "国债",
        "inception_date": "2013-03-05",
        "scale_billion": 12.0,
        "fee_rate_pct": 0.30,
        "manager_name": "孙悦",
        "manager_tenure_years": 6.0,
        "manager_fund_count": 2,
        "company": "示例基金公司F",
        "tracking_error_pct": 0.25,
        "institutional_holding_pct": 40.0,
        "turnover_pct": 20.0,
        "premium_discount_pct": 0.05,
        "_drift": 0.032,
        "_vol": 0.018,
        "_beta": 0.05,
    },
    {
        "fund_code": "511260",
        "name": "示例十年国债ETF",
        "category": "债券指数",
        "sub_type": "十年国债",
        "is_index": "true",
        "tracking_index": "上证10年期国债",
        "index_name": "十年国债",
        "inception_date": "2017-08-24",
        "scale_billion": 18.0,
        "fee_rate_pct": 0.30,
        "manager_name": "吴桐",
        "manager_tenure_years": 5.4,
        "manager_fund_count": 2,
        "company": "示例基金公司F",
        "tracking_error_pct": 0.35,
        "institutional_holding_pct": 45.0,
        "turnover_pct": 25.0,
        "premium_discount_pct": 0.12,
        "_drift": 0.035,
        "_vol": 0.035,
        "_beta": 0.10,
    },
    {
        "fund_code": "511360",
        "name": "示例短融ETF",
        "category": "债券指数",
        "sub_type": "短融",
        "is_index": "true",
        "tracking_index": "中证短融",
        "index_name": "短融",
        "inception_date": "2019-01-10",
        "scale_billion": 25.0,
        "fee_rate_pct": 0.25,
        "manager_name": "郑凯",
        "manager_tenure_years": 5.1,
        "manager_fund_count": 2,
        "company": "示例基金公司F",
        "tracking_error_pct": 0.30,
        "institutional_holding_pct": 50.0,
        "turnover_pct": 30.0,
        "premium_discount_pct": 0.04,
        "_drift": 0.026,
        "_vol": 0.009,
        "_beta": 0.02,
    },
    {
        "fund_code": "511220",
        "name": "示例城投债ETF（规模过大）",
        "category": "债券指数",
        "sub_type": "城投债",
        "is_index": "true",
        "tracking_index": "中证城投债",
        "index_name": "城投债",
        "inception_date": "2014-11-13",
        "scale_billion": 60.0,
        "fee_rate_pct": 0.50,
        "manager_name": "冯雪",
        "manager_tenure_years": 5.0,
        "manager_fund_count": 3,
        "company": "示例基金公司F",
        "tracking_error_pct": 0.60,
        "institutional_holding_pct": 55.0,
        "turnover_pct": 35.0,
        "premium_discount_pct": 0.08,
        "_drift": 0.030,
        "_vol": 0.015,
        "_beta": 0.04,
    },
    # ---------- 货币指数（2 通过 + 1 规模过小淘汰） ----------
    {
        "fund_code": "511880",
        "name": "示例银华日利货币ETF",
        "category": "货币指数",
        "sub_type": "货币ETF",
        "is_index": "true",
        "tracking_index": "货币ETF",
        "index_name": "货币ETF",
        "inception_date": "2013-04-01",
        "scale_billion": 45.0,
        "fee_rate_pct": 0.25,
        "manager_name": "唐宁",
        "manager_tenure_years": 9.5,
        "manager_fund_count": 5,
        "company": "示例基金公司G",
        "tracking_error_pct": 0.10,
        "institutional_holding_pct": None,
        "turnover_pct": 5.0,
        "premium_discount_pct": 0.02,
        "_drift": 0.021,
        "_vol": 0.0002,
        "_beta": 0.0,
    },
    {
        "fund_code": "511990",
        "name": "示例华宝添益货币ETF",
        "category": "货币指数",
        "sub_type": "货币ETF",
        "is_index": "true",
        "tracking_index": "货币ETF",
        "index_name": "货币ETF",
        "inception_date": "2013-01-01",
        "scale_billion": 40.0,
        "fee_rate_pct": 0.25,
        "manager_name": "叶青",
        "manager_tenure_years": 6.0,
        "manager_fund_count": 4,
        "company": "示例基金公司G",
        "tracking_error_pct": 0.10,
        "institutional_holding_pct": None,
        "turnover_pct": 5.0,
        "premium_discount_pct": 0.02,
        "_drift": 0.0205,
        "_vol": 0.0002,
        "_beta": 0.0,
    },
    {
        "fund_code": "511620",
        "name": "示例货币ETF（规模过小）",
        "category": "货币指数",
        "sub_type": "货币ETF",
        "is_index": "true",
        "tracking_index": "货币ETF",
        "index_name": "货币ETF",
        "inception_date": "2015-06-01",
        "scale_billion": 8.0,
        "fee_rate_pct": 0.30,
        "manager_name": "方圆",
        "manager_tenure_years": 5.0,
        "manager_fund_count": 3,
        "company": "示例基金公司G",
        "tracking_error_pct": 0.15,
        "institutional_holding_pct": None,
        "turnover_pct": 5.0,
        "premium_discount_pct": 0.03,
        "_drift": 0.019,
        "_vol": 0.0002,
        "_beta": 0.0,
    },
    # ---------- 黄金指数（可选，1 只） ----------
    {
        "fund_code": "518880",
        "name": "示例黄金ETF",
        "category": "黄金指数",
        "sub_type": "黄金",
        "is_index": "true",
        "tracking_index": "上海金",
        "index_name": "黄金",
        "inception_date": "2013-07-18",
        "scale_billion": 32.0,
        "fee_rate_pct": 0.50,
        "manager_name": "沈默",
        "manager_tenure_years": 5.2,
        "manager_fund_count": 3,
        "company": "示例基金公司H",
        "tracking_error_pct": 0.40,
        "institutional_holding_pct": 30.0,
        "turnover_pct": 40.0,
        "premium_discount_pct": 0.08,
        "_drift": 0.060,
        "_vol": 0.140,
        "_beta": 0.30,
    },
]

CATEGORY_FACTORS = ("A股宽基指数", "红利指数", "海外指数", "债券指数", "货币指数", "黄金指数")


def business_days(start: date, end: date) -> list[date]:
    days: list[date] = []
    current = start
    while current <= end:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def generate() -> tuple[list[dict[str, object]], list[tuple[date, str, float]]]:
    rngs = {
        category: random.Random(SEED + idx * 97)
        for idx, category in enumerate(CATEGORY_FACTORS)
    }
    days = business_days(START, END)
    funds = {str(item["fund_code"]): item for item in FUNDS}
    inception = {
        code: date.fromisoformat(str(item["inception_date"])) for code, item in funds.items()
    }
    navs = {code: 1.0 for code in funds}
    rows: list[tuple[date, str, float]] = []
    for day in days:
        factors = {category: rng.gauss(0.0, 1.0) for category, rng in rngs.items()}
        for code, item in funds.items():
            category = str(item["category"])
            idio_z = rngs[category].gauss(0.0, 1.0)
            if day < inception[code] or day < START:
                continue
            drift = float(item["_drift"])
            vol = float(item["_vol"])
            beta = float(item["_beta"])
            if category == "货币指数":
                r = drift / 252.0 + 0.00001 * idio_z
                r = max(r, 0.00001)
            else:
                daily_vol = vol / math.sqrt(252.0)
                factor = beta * factors[category] + math.sqrt(max(0.0, 1.0 - beta * beta)) * idio_z
                r = drift / 252.0 + daily_vol * factor
                r = max(r, -0.08)
            navs[code] = navs[code] * (1.0 + r)
            rows.append((day, code, round(navs[code], 4)))
    return FUNDS, rows


def main() -> None:
    data_dir = Path(__file__).resolve().parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    funds, nav_rows = generate()

    meta_path = data_dir / "fund_metadata.csv"
    with meta_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=META_FIELDS)
        writer.writeheader()
        for item in funds:
            writer.writerow({field: item[field] for field in META_FIELDS})

    nav_path = data_dir / "fund_universe_nav.csv"
    with nav_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "fund_code", "nav"])
        for day, code, nav in nav_rows:
            writer.writerow([day.isoformat(), code, f"{nav:.4f}"])
    print(f"已生成 {meta_path}（{len(funds)} 只指数基金）与 {nav_path}（{len(nav_rows)} 行）")


if __name__ == "__main__":
    main()
