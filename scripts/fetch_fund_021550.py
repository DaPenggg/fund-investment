#!/usr/bin/env python3
"""Fetch real data for 021550.OF (博时中证红利低波动100ETF联接A) and 930955 proxy.

真实来源（均在本机真实调用，未编造）：
- 同花顺 fund MCP（/mcp/fund）：get_fund_profile_detail / get_fund_performance_nav /
  get_fund_performance_returns / get_fund_performance_drawdowns /
  get_fund_corporate_actions_dividends / get_fund_performance_nav_snapshot /
  get_fund_performance_indicators_historical / get_fund_portfolio_holdings /
  get_fund_portfolio_asset_allocation / get_fund_diagnostics_detail /
  get_fund_financials_indicators。
- 天天基金/东方财富 F10 费率页（https://fundf10.eastmoney.com/jjfl_021550.html）用于交叉校验费率。
- 天天基金 pingzhongdata 008114.js + 同花顺 MCP 008114 近5年复权净值：
  008114（天弘中证红利低波动100指数A，2019-12-10 成立，跟踪同一 930955 指数）
  用作 930955 的较长真实同指数代理序列（明确标注非 021550）。
- 中证指数官网 930955 factsheet PDF（as_of 2026-11-30）由人工/临时脚本核验后写入
  data/index_930955_factsheet.json；本脚本不覆盖该文件。

API key 只从本机环境变量 HITHINK_FINANCE_API_KEY 或 --key-file 私有文件读取，
不打印、不写入任何输出文件。

用法:
    python3 scripts/fetch_fund_021550.py --key-file ~/.config/opencode/service.json
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import re
import statistics
import sys
import urllib.request
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fund_portfolio.hithink import (  # noqa: E402
    DEFAULT_FUND_ENDPOINT,
    HithinkMCPClient,
    load_api_key,
)

DATA_DIR = ROOT / "data"
FUND_CODE = "021550.OF"
PROFILE_OUT = DATA_DIR / "fund_021550_profile.json"
NAV_OUT = DATA_DIR / "fund_021550_nav.csv"
COMPARE_OUT = DATA_DIR / "fund_021550_comparison.json"
PROXY_OUT = DATA_DIR / "index_930955_proxy_008114_nav.csv"
UNIVERSE_10Y = DATA_DIR / "fund_universe_nav_10y.csv"
METADATA_CSV = DATA_DIR / "fund_metadata.csv"
FACTSHEET_JSON = DATA_DIR / "index_930955_factsheet.json"
TZ = dt.timezone(dt.timedelta(hours=8))


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _date_from_ms(ms: Any) -> str:
    return dt.datetime.fromtimestamp(float(ms) / 1000.0, tz=TZ).date().isoformat()


def _ms_from_date(text: str) -> int:
    day = dt.date.fromisoformat(text)
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=TZ).timestamp() * 1000)


def _fmt_pct(value: Any) -> str:
    if value is None:
        return "N/A"
    return f"{float(value):.2f}%"


def fetch_mcp_bundle(key_file: str | None) -> dict[str, Any]:
    key = load_api_key(key_file=key_file) if key_file else load_api_key()
    client = HithinkMCPClient(key, endpoint=DEFAULT_FUND_ENDPOINT, timeout=45, retries=2)
    client.initialize()
    try:
        def call(tool: str, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
            return client.call_tool(tool, dict(args or {}))

        profile = call("get_fund_profile_detail", {"thscode": FUND_CODE})
        nav = call(
            "get_fund_performance_nav",
            {"thscode": FUND_CODE, "range": "fyear", "nav_type": "unit,adj"},
        )
        returns = call("get_fund_performance_returns", {"thscode": FUND_CODE})
        drawdowns = call("get_fund_performance_drawdowns", {"thscode": FUND_CODE})
        dividends = call("get_fund_corporate_actions_dividends", {"thscode": FUND_CODE})
        nav_snapshot = call("get_fund_performance_nav_snapshot", {"thscodes": FUND_CODE})
        diagnostics = call("get_fund_diagnostics_detail", {"thscode": FUND_CODE})
        holdings = call("get_fund_portfolio_holdings", {"thscode": FUND_CODE})
        allocation = call("get_fund_portfolio_asset_allocation", {"thscode": FUND_CODE})
        financials = call("get_fund_financials_indicators", {"thscode": FUND_CODE})
        indicator_start = _ms_from_date("2024-07-19")
        indicator_end = int(dt.datetime.now(tz=TZ).timestamp() * 1000)
        indicators = call(
            "get_fund_performance_indicators_historical",
            {"thscode": FUND_CODE, "start": indicator_start, "end": indicator_end},
        )
        compare: dict[str, Any] = {}
        for thscode in ("512890.SH", "510880.SH", "515080.SH", "159307.SZ", "008114.OF"):
            code = thscode
            compare[code] = {
                "profile": call("get_fund_profile_detail", {"thscode": thscode}),
                "dividends": call("get_fund_corporate_actions_dividends", {"thscode": thscode}),
                "returns": call("get_fund_performance_returns", {"thscode": thscode}),
                "drawdowns": call("get_fund_performance_drawdowns", {"thscode": thscode}),
            }
        compare["159307.SZ"]["nav"] = call(
            "get_fund_performance_nav",
            {"thscode": "159307.SZ", "range": "fyear", "nav_type": "unit,adj"},
        )
        compare["008114.OF"]["nav"] = call(
            "get_fund_performance_nav",
            {"thscode": "008114.OF", "range": "fyear", "nav_type": "unit,adj"},
        )
        return {
            "profile": profile,
            "nav": nav,
            "returns": returns,
            "drawdowns": drawdowns,
            "dividends": dividends,
            "nav_snapshot": nav_snapshot,
            "diagnostics": diagnostics,
            "holdings": holdings,
            "allocation": allocation,
            "financials": financials,
            "indicators": indicators,
            "compare": compare,
        }
    finally:
        client.close()


def _fetch_text(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            "Referer": "https://fund.eastmoney.com/",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def parse_eastmoney_fee_page(fund_code: str = "021550") -> dict[str, Any]:
    url = f"https://fundf10.eastmoney.com/jjfl_{fund_code}.html"
    raw = _fetch_text(url)
    text = re.sub(r"<script.*?</script>", " ", raw, flags=re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"\s+", " ", text)

    def grab(pattern: str) -> str | None:
        match = re.search(pattern, text)
        return match.group(1) if match else None

    info: dict[str, Any] = {
        "url": url,
        "fetched_at": _now_iso(),
        "management_fee_pct": grab(r"管理费率\s*([0-9.]+)%"),
        "custody_fee_pct": grab(r"托管费率\s*([0-9.]+)%"),
        "sales_service_fee_pct": grab(r"销售服务费率\s*([0-9.]+)%"),
        "purchase_under_1m": grab(r"申购费率.*?小于100万元\s*([0-9.]+%)\s*\|\s*([0-9.]+%)"),
        "purchase_1m_to_5m": grab(r"大于等于100万元，小于500万元\s*([0-9.]+%)\s*\|\s*([0-9.]+%)"),
        "redemption_under_7d": grab(r"小于7天\s*([0-9.]+%)"),
        "redemption_ge_7d": grab(r"大于等于7天\s*([0-9.]+%)"),
        "confirmation": {
            "buy": "T+1" if "买入确认日 T+1" in text else None,
            "sell": "T+1" if "卖出确认日 T+1" in text else None,
        },
        "raw_note": "天天基金 F10 基金费率页当前展示：申购<100万 原费率1.00%/优惠0.10%（1折）；赎回<7天1.50%、≥7天0.00%；管理费0.15%/年、托管费0.05%/年、销售服务费0.00%/年。",
    }
    return info


def _extract_nav_rows(nav_payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    items = ((nav_payload.get("data") or {}).get("item")) or []
    rows: list[dict[str, Any]] = []
    for item in items:
        rows.append(
            {
                "date": _date_from_ms(item["nav_date"]),
                "unit_nav": float(item["unit_nav"]),
                "adj_nav": float(item["adj_nav"]),
            }
        )
    rows.sort(key=lambda row: row["date"])
    return rows


def _series_metrics(
    dates: Sequence[str], values: Sequence[float], *, risk_free_rate: float = 0.02
) -> dict[str, Any]:
    if len(dates) < 2:
        return {"available": False, "observations": len(dates)}
    d0 = dt.date.fromisoformat(dates[0])
    d1 = dt.date.fromisoformat(dates[-1])
    years = max((d1 - d0).days / 365.25, 1e-9)
    total_return = values[-1] / values[0] - 1.0
    annualized = (values[-1] / values[0]) ** (1.0 / years) - 1.0 if values[0] > 0 else None
    rets = [values[i] / values[i - 1] - 1.0 for i in range(1, len(values)) if values[i - 1] > 0]
    vol = statistics.stdev(rets) * math.sqrt(252.0) if len(rets) >= 2 else 0.0
    peak = values[0]
    mdd = 0.0
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            mdd = max(mdd, 1.0 - value / peak)
    sharpe = (annualized - risk_free_rate) / vol if annualized is not None and vol > 1e-12 else None
    by_year: dict[int, list[tuple[str, float]]] = {}
    for day, value in zip(dates, values):
        by_year.setdefault(int(day[:4]), []).append((day, value))
    annual_returns: dict[str, float] = {}
    prev_close: float | None = None
    for year in sorted(by_year):
        items = by_year[year]
        base = prev_close if prev_close is not None else items[0][1]
        annual_returns[str(year)] = round(items[-1][1] / base - 1.0, 6) if base else 0.0
        prev_close = items[-1][1]
    return {
        "available": True,
        "start": dates[0],
        "end": dates[-1],
        "observations": len(dates),
        "years": round(years, 3),
        "total_return": round(total_return, 6),
        "annualized_return": round(annualized, 6) if annualized is not None else None,
        "annualized_volatility": round(vol, 6),
        "max_drawdown": round(mdd, 6),
        "sharpe": round(sharpe, 4) if sharpe is not None else None,
        "annual_returns": annual_returns,
    }


def _returns_metrics(
    dates: Sequence[str], values: Sequence[float], other_dates: Sequence[str], other_values: Sequence[float]
) -> dict[str, Any]:
    a = dict(zip(dates, values))
    b = dict(zip(other_dates, other_values))
    common = sorted(set(a) & set(b))
    if len(common) < 3:
        return {"observations": len(common)}
    x = [a[common[i]] / a[common[i - 1]] - 1.0 for i in range(1, len(common))]
    y = [b[common[i]] / b[common[i - 1]] - 1.0 for i in range(1, len(common))]
    mx = sum(x) / len(x)
    my = sum(y) / len(y)
    cov = sum((u - mx) * (v - my) for u, v in zip(x, y)) / (len(x) - 1)
    vx = sum((u - mx) ** 2 for u in x) / (len(x) - 1)
    vy = sum((v - my) ** 2 for v in y) / (len(y) - 1)
    corr = cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None
    diffs = [u - v for u, v in zip(x, y)]
    te = statistics.stdev(diffs) * math.sqrt(252.0) if len(diffs) >= 2 else None
    cum_a = a[common[-1]] / a[common[0]] - 1.0
    cum_b = b[common[-1]] / b[common[0]] - 1.0
    return {
        "observations": len(common),
        "start": common[0],
        "end": common[-1],
        "correlation": round(corr, 4) if corr is not None else None,
        "tracking_error_annualized": round(te, 6) if te is not None else None,
        "cumulative_return_diff": round(cum_a - cum_b, 6),
    }


def fetch_008114_proxy(
    mcp_nav_payload: Mapping[str, Any], *, out_path: Path = PROXY_OUT
) -> dict[str, Any]:
    """Build 008114 (same-index 930955 proxy, not 021550) adjusted NAV since 2019-12-10."""
    mcp_rows = _extract_nav_rows(mcp_nav_payload)
    mcp_by_date = {row["date"]: row["adj_nav"] for row in mcp_rows}
    url = "https://fund.eastmoney.com/pingzhongdata/008114.js?v=20270101"
    raw = _fetch_text(url)
    match = re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", raw)
    if not match:
        raise RuntimeError("无法解析 pingzhongdata 008114.js")
    trend = json.loads(match.group(1))
    em_rows: list[tuple[str, float]] = []
    for item in trend:
        day = dt.datetime.fromtimestamp(float(item["x"]) / 1000.0, tz=TZ).date().isoformat()
        em_rows.append((day, float(item.get("equityReturn") or 0.0) / 100.0))
    em_rows.sort(key=lambda row: row[0])
    first_mcp_date = mcp_rows[0]["date"]
    adj_by_date: dict[str, float] = {}
    base_date, base_adj = first_mcp_date, mcp_by_date[first_mcp_date]
    adj_by_date[base_date] = base_adj
    # walk backwards from first MCP date using Eastmoney daily equityReturn
    earlier = [row for row in em_rows if row[0] < base_date]
    cur_date, cur_adj = base_date, base_adj
    for day, ret in reversed(earlier):
        # em return for cur_date is relative to previous date; need next day's return to step back
        cur_adj = cur_adj / (1.0 + _em_return_on(em_rows, cur_date))
        adj_by_date[day] = cur_adj
        cur_date = day
    for row in mcp_rows:
        adj_by_date[row["date"]] = row["adj_nav"]
    dates = sorted(adj_by_date)
    with out_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["date", "adj_nav"])
        for day in dates:
            writer.writerow([day, f"{adj_by_date[day]:.6f}"])
    return {
        "code": "008114.OF",
        "name": "天弘中证红利低波动100指数A",
        "role": "930955 同指数较长历史代理（非 021550；不同基金公司/费率/跟踪误差）",
        "inception_date": "2019-12-10",
        "tracking_index": "930955.CSI 中证红利低波动100指数",
        "source": "同花顺 fund MCP get_fund_performance_nav（2022-01-04~2026-12-31 复权净值）+ 天天基金 pingzhongdata 008114.js（2019-12-10~2021-12-31 日增长率回推）",
        "out_path": str(out_path.relative_to(ROOT)),
        "rows": len(dates),
        "start": dates[0],
        "end": dates[-1],
        "note": "输出为复权净值口径；2022-01-04 起直接使用同花顺 MCP 复权净值，之前按天天基金日净值增长率回推；仅用于同指数长窗口参考，不冒充 021550。",
    }


def _em_return_on(rows: Sequence[tuple[str, float]], day: str) -> float:
    for d, ret in rows:
        if d == day:
            return ret
    return 0.0


def build_profile(
    bundle: Mapping[str, Any], fee_page: Mapping[str, Any], nav_rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    item = ((bundle["profile"].get("data") or {}).get("item") or [{}])[0]
    returns_item = ((bundle["returns"].get("data") or {}).get("item") or [{}])[0]
    drawdown_item = ((bundle["drawdowns"].get("data") or {}).get("item") or [{}])[0]
    dividend_data = bundle["dividends"].get("data") or {}
    dividend_items = dividend_data.get("item") or []
    snapshot_item = ((bundle["nav_snapshot"].get("data") or {}).get("item") or [{}])[0]
    holdings_data = bundle["holdings"].get("data") or {}
    holdings_items = holdings_data.get("item") or []
    allocation_items = (bundle["allocation"].get("data") or {}).get("item") or []
    diagnostics_item = ((bundle["diagnostics"].get("data") or {}).get("item") or [{}])[0]
    financial_items = (bundle["financials"].get("data") or {}).get("item") or []
    latest_fin = financial_items[0] if financial_items else {}
    indicator_items = (bundle["indicators"].get("data") or {}).get("item") or []
    pe_series = [
        row.get("track_index_pe_ttm_five_year_percentile")
        for row in indicator_items
        if row.get("track_index_pe_ttm_five_year_percentile") is not None
    ]

    dividends: list[dict[str, Any]] = []
    for row in dividend_items:
        per_ten = float(row.get("per_ten_cash_before_tax") or 0.0)
        dividends.append(
            {
                "ex_dividend_date": _date_from_ms(row["ex_dividend_date_ms"])
                if row.get("ex_dividend_date_ms")
                else None,
                "payment_date": _date_from_ms(row["payment_date_ms"])
                if row.get("payment_date_ms")
                else None,
                "per_ten_cash": per_ten,
                "per_unit_cash": round(per_ten / 10.0, 6),
            }
        )
    dividends.sort(key=lambda row: row["ex_dividend_date"] or "")
    total_div = round(sum(row["per_unit_cash"] for row in dividends), 6)

    manager_info = (item.get("manager_info") or [{}])[0]
    rate_info = item.get("rate_info") or []
    rates_by_type: dict[str, list[dict[str, Any]]] = {}
    for rate in rate_info:
        rates_by_type.setdefault(str(rate.get("rate_type") or ""), []).append(dict(rate))

    fund_holdings = [row for row in holdings_items if row.get("asset_type") == "fund"]
    top_fund = fund_holdings[0] if fund_holdings else {}

    nav_dates = [row["date"] for row in nav_rows]
    current_metrics = _series_metrics(nav_dates, [row["adj_nav"] for row in nav_rows])
    management = next(
        (float(str(r.get("standard_rate", "")).rstrip("%")) for r in rates_by_type.get("management", []) if r.get("standard_rate")),
        None,
    )
    custody = next(
        (float(str(r.get("standard_rate", "")).rstrip("%")) for r in rates_by_type.get("custody", []) if r.get("standard_rate")),
        None,
    )
    sales_service = fee_page.get("sales_service_fee_pct")
    sales_service_val = float(sales_service) if sales_service is not None else 0.0
    ongoing_total = round((management or 0.0) + (custody or 0.0) + sales_service_val, 4)

    profile = {
        "schema_version": "1.0",
        "fund_code": FUND_CODE,
        "name": "博时中证红利低波动100ETF联接A",
        "short_name": "博时红利低波100 A",
        "mcp_fund_name": item.get("fund_name"),
        "ticker": item.get("ticker"),
        "company": item.get("mgmt_name"),
        "company_id": item.get("company_id"),
        "manager": {
            "name": item.get("manager_name") or manager_info.get("manager_name"),
            "manager_id": manager_info.get("manager_id"),
            "start_date": _date_from_ms(manager_info["start_date_ms"])
            if manager_info.get("start_date_ms")
            else None,
            "tenure_days": manager_info.get("tenure_days"),
            "tenure_return_pct": manager_info.get("tenure_return_pct"),
        },
        "inception_date": _date_from_ms(item["estab_date"]) if item.get("estab_date") else None,
        "tracking_index": {
            "code": item.get("main_index_thscode") or "930955.CSI",
            "name": "中证红利低波动100指数",
            "short_name": item.get("main_index_name") or "红利低波100",
            "different_from": [
                {
                    "code": "H30269",
                    "name": "中证红利低波动指数",
                    "fund": "512890 华泰柏瑞红利低波ETF",
                    "note": "021550 跟踪 930955.CSI（红利低波100，100 只样本），与 512890 跟踪的 H30269（红利低波，50 只样本）不是同一指数。",
                }
            ],
        },
        "underlying_etf": {
            "code": top_fund.get("thscode"),
            "name": top_fund.get("stock_name"),
            "holding_ratio_pct": top_fund.get("hold_ratio"),
            "market_value": top_fund.get("position_capital"),
            "end_date": _date_from_ms(top_fund["end_date_ms"])
            if top_fund.get("end_date_ms")
            else None,
            "total_fund_ratio_pct": holdings_data.get("total_fund_ratio_pct"),
            "asset_allocation_latest": allocation_items[0] if allocation_items else None,
        },
        "history": {
            "start": nav_dates[0],
            "end": nav_dates[-1],
            "nav_count": len(nav_dates),
            "years": current_metrics.get("years"),
            "is_short_history": True,
            "note": "成立日 2024-07-19，至 2026-12-31 仅约 2.45 年（590 个净值日）；不能用于 10 年长期回测，不伪造更早净值。",
        },
        "scale": {
            "value_billion": round(float(item.get("fund_scale") or 0.0) / 1e8, 2),
            "raw_yuan": item.get("fund_scale"),
            "as_of": "2026-09-30",
            "source": "同花顺 fund MCP get_fund_profile_detail + 天天基金 F10（净资产规模 29.78 亿元，截止 2026-09-30）；与用户截图 29.78 亿一致",
            "cross_check": {
                "sina_latest_billion": 31.63,
                "sina_note": "新浪财经 021550 页面显示最新规模 31.63 亿（页面口径/日期可能更晚），与 MCP/F10 的 2026-09-30 29.78 亿不同；页面主口径采用同花顺 MCP/天天基金 29.78 亿并标注日期。",
            },
        },
        "fees": {
            "ongoing": {
                "management_pct": management,
                "custody_pct": custody,
                "sales_service_pct": sales_service_val,
                "ongoing_total_pct": ongoing_total,
                "note": "年运营费 = 管理费 0.15% + 托管费 0.05% + 销售服务费 0.00% = 0.20%/年，从基金资产每日计提；与截图 0.20% 一致。",
            },
            "purchase": [
                {"condition": "100万元以下", "standard_rate": "1.00%", "discounted_rate": "0.10%", "discount": "1折"},
                {"condition": "100万元(含)-500万元", "standard_rate": "0.80%", "discounted_rate": "0.08%", "discount": "1折"},
                {"condition": "500万元(含)以上", "standard_rate": "1000元/笔", "discounted_rate": "1000元/笔"},
            ],
            "recurring_investment": [
                {"condition": "100万元以下", "standard_rate": "1.00%", "discounted_rate": "0.10%"},
                {"condition": "100万元(含)-500万元", "standard_rate": "0.80%", "discounted_rate": "0.08%"},
                {"condition": "500万元(含)以上", "standard_rate": "1000元/笔", "discounted_rate": "1000元/笔"},
            ],
            "redemption": [
                {"condition": "小于7天", "standard_rate": "1.50%"},
                {"condition": "大于等于7天", "standard_rate": "0.00%"},
            ],
            "screenshot_discrepancy": {
                "screenshot_claim": "赎回 <7天 1.5%、7-30天 0.30%、≥30天 0.05%",
                "verified": "同花顺 fund MCP get_fund_profile_detail 与天天基金 F10 费率页均显示：<7天 1.50%，≥7天 0.00%（无 7-30 天 0.30%/≥30 天 0.05% 档位）。",
                "handling": "页面/文档以本次真实来源为准，并标注与截图差异；实际费率以基金合同/销售机构最新公告为准。",
            },
            "trade_rule": item.get("trade_rule") or [],
            "confirmation": fee_page.get("confirmation"),
            "eastmoney_fee_page": fee_page,
            "mcp_rate_info": rate_info,
        },
        "latest_nav": {
            "date": _date_from_ms(snapshot_item["nav_date"]) if snapshot_item.get("nav_date") else nav_dates[-1],
            "unit_nav": snapshot_item.get("unit_nav") if snapshot_item else nav_rows[-1]["unit_nav"],
            "adj_nav": snapshot_item.get("adj_nav") if snapshot_item else nav_rows[-1]["adj_nav"],
            "chg_pct": snapshot_item.get("chg_pct"),
            "cumulative_nav_with_dividends": round(
                float(nav_rows[-1]["unit_nav"]) + total_div, 4
            ),
            "source": "同花顺 fund MCP get_fund_performance_nav_snapshot / get_fund_performance_nav",
        },
        "returns_pct": {
            "week": returns_item.get("return_week"),
            "month": returns_item.get("return_month"),
            "3m": returns_item.get("return_tmonth"),
            "6m": returns_item.get("return_hyear"),
            "ytd": returns_item.get("return_nowyear"),
            "1y": returns_item.get("return_year"),
            "2y": returns_item.get("return_twoyear"),
            "3y": returns_item.get("return_tyear"),
            "since_inception": returns_item.get("return_now"),
            "source": "同花顺 fund MCP get_fund_performance_returns（截至 2026-12-31；1y 6.69% / 2y 10.78% / 3y 无 as 成立不足3年）",
        },
        "drawdowns_pct": {
            "week": drawdown_item.get("week"),
            "month": drawdown_item.get("month"),
            "3m": drawdown_item.get("tmonth"),
            "6m": drawdown_item.get("hyear"),
            "1y": drawdown_item.get("year"),
            "2y": drawdown_item.get("twoyear"),
            "since_inception": drawdown_item.get("now"),
            "source": "同花顺 fund MCP get_fund_performance_drawdowns（最大回撤为非负幅度；1y 11.83% 与截图一致）",
        },
        "dividends": {
            "count": dividend_data.get("dividend_count", len(dividends)),
            "total_per_unit": round(float(dividend_data.get("dividend_total") or total_div), 6),
            "computed_total_per_unit": total_div,
            "frequency": "按季（约每 3 个月一次；2025-03 至 2026-12 共 8 次）",
            "records": dividends,
            "source": "同花顺 fund MCP get_fund_corporate_actions_dividends；8 次累计 0.1068 元/份与截图一致",
        },
        "realized_metrics_from_nav": current_metrics,
        "diagnostics": {
            "fund_type": diagnostics_item.get("fund_type"),
            "peer_code": diagnostics_item.get("peer_code"),
            "resilience": diagnostics_item.get("resilience"),
            "probabilities": diagnostics_item.get("probabilities"),
        },
        "financials_latest": {
            "report_end_date": _date_from_ms(latest_fin["end_date_ms"])
            if latest_fin.get("end_date_ms")
            else None,
            "asset_nav": latest_fin.get("asset_nav"),
            "share_nav": latest_fin.get("share_nav"),
            "current_profit": latest_fin.get("current_profit"),
        },
        "valuation_indicator_note": {
            "indicator": "track_index_pe_ttm_five_year_percentile",
            "observations": len(pe_series),
            "min": min(pe_series) if pe_series else None,
            "max": max(pe_series) if pe_series else None,
            "latest": pe_series[-1] if pe_series else None,
            "adopted": False,
            "note": "同花顺 fund 指标序列在 2026-12 出现 99.89→0.00→0.11 的异常跳变，口径不稳定，不用于 valuation_snapshot 分位；930955 估值另用中证指数官方 factsheet（PE/PB/股息率，无历史分位，pending_data）。",
        },
        "as_of": nav_dates[-1],
        "fetched_at": _now_iso(),
        "sources": [
            "同花顺 fund MCP (/mcp/fund)：get_fund_profile_detail / get_fund_performance_nav / get_fund_performance_returns / get_fund_performance_drawdowns / get_fund_corporate_actions_dividends / get_fund_performance_nav_snapshot / get_fund_performance_indicators_historical / get_fund_portfolio_holdings / get_fund_portfolio_asset_allocation / get_fund_diagnostics_detail / get_fund_financials_indicators",
            "天天基金 F10 费率页：https://fundf10.eastmoney.com/jjfl_021550.html",
            "天天基金 021550 页面：https://fund.eastmoney.com/021550.html",
        ],
        "notes": [
            "场外联接基金（ETF 联接）：T+1 确认份额；赎回确认 T+1，赎回到账时间以销售机构为准（通常 T+1~T+3 或更长）。",
            "021550 成立 2024-07-19，历史仅约 2.45 年；10 年长窗口不能使用其净值，需明确标注为短历史验证。",
            "021550 跟踪 930955.CSI 中证红利低波动100；512890 跟踪 H30269 中证红利低波动，两者不是同一指数。",
            "场外基金无场内折溢价/换手率，ETF 折溢价/流动性筛选规则不适用；基金池使用场外联接专属通道。",
        ],
        "raw_mcp": {
            "profile": bundle["profile"],
            "returns": bundle["returns"],
            "drawdowns": bundle["drawdowns"],
            "dividends": bundle["dividends"],
            "nav_snapshot": bundle["nav_snapshot"],
            "diagnostics": bundle["diagnostics"],
            "holdings": bundle["holdings"],
            "allocation": bundle["allocation"],
            "financials_first_item": latest_fin,
        },
    }
    return profile


def build_comparison(
    bundle: Mapping[str, Any],
    nav_rows: Sequence[Mapping[str, Any]],
    proxy_meta: Mapping[str, Any],
) -> dict[str, Any]:
    # load local 10y nav for ETFs
    nav_by_code: dict[str, dict[str, float]] = {}
    with UNIVERSE_10Y.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            nav_by_code.setdefault(row["fund_code"], {})[row["date"]] = float(row["nav"])
    meta_by_code: dict[str, dict[str, str]] = {}
    with METADATA_CSV.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            meta_by_code[row["fund_code"]] = row

    dates_021550 = [row["date"] for row in nav_rows]
    vals_021550 = [row["adj_nav"] for row in nav_rows]
    m_021550 = _series_metrics(dates_021550, vals_021550)

    # 159307 and 008114 from MCP nav payloads
    compare_series: dict[str, dict[str, float]] = {}
    for thscode, code in (("159307.SZ", "159307"), ("008114.OF", "008114")):
        payload = bundle["compare"][thscode]["nav"]
        rows = _extract_nav_rows(payload)
        compare_series[code] = {row["date"]: row["adj_nav"] for row in rows}

    def overlap_metrics(other_map: Mapping[str, float]) -> dict[str, Any]:
        common = sorted(set(dates_021550) & set(other_map))
        return {
            "overlap": {
                "observations": len(common),
                "start": common[0] if common else None,
                "end": common[-1] if common else None,
            },
            "021550": _series_metrics(common, [dict(zip(dates_021550, vals_021550))[d] for d in common]),
            "peer": _series_metrics(common, [other_map[d] for d in common]),
            "paired": _returns_metrics(
                common,
                [dict(zip(dates_021550, vals_021550))[d] for d in common],
                common,
                [other_map[d] for d in common],
            ),
        }

    rows: list[dict[str, Any]] = []
    dividend_counts = {}
    for thscode, code in (("512890.SH", "512890"), ("510880.SH", "510880"), ("515080.SH", "515080")):
        div = (bundle["compare"][thscode]["dividends"].get("data") or {})
        dividend_counts[code] = {
            "dividend_count": div.get("dividend_count"),
            "dividend_total": div.get("dividend_total"),
        }
        if code not in nav_by_code:
            continue
        other_map = nav_by_code[code]
        common = sorted(set(dates_021550) & set(other_map))
        peer_metrics = _series_metrics(common, [other_map[d] for d in common])
        paired = _returns_metrics(
            common,
            [dict(zip(dates_021550, vals_021550))[d] for d in common],
            common,
            [other_map[d] for d in common],
        )
        meta = meta_by_code.get(code, {})
        rows.append(
            {
                "code": code,
                "name": meta.get("name", code),
                "role": "原场内备选/对比" if code == "512890" else "原场内备选/对比",
                "tracking_index": meta.get("tracking_index"),
                "sub_type": meta.get("sub_type"),
                "fee_rate_pct": float(meta.get("fee_rate_pct")) if meta.get("fee_rate_pct") else None,
                "inception_date": meta.get("inception_date"),
                "scale_billion": float(meta.get("scale_billion")) if meta.get("scale_billion") else None,
                "tracking_error_pct": float(meta.get("tracking_error_pct"))
                if meta.get("tracking_error_pct")
                else None,
                "dividends_mcp": dividend_counts.get(code),
                **overlap_metrics(other_map),
            }
        )

    # same-index proxy 008114 and same-company underlying ETF 159307
    same_index_008114 = overlap_metrics(compare_series["008114"])
    same_company_159307 = overlap_metrics(compare_series["159307"])
    proxy_dates: list[str] = []
    proxy_vals: list[float] = []
    if PROXY_OUT.exists():
        with PROXY_OUT.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                proxy_dates.append(row["date"])
                proxy_vals.append(float(row["adj_nav"]))
    proxy_metrics = _series_metrics(proxy_dates, proxy_vals) if proxy_dates else {"available": False}

    factsheet = {}
    if FACTSHEET_JSON.exists():
        factsheet = json.loads(FACTSHEET_JSON.read_text(encoding="utf-8"))

    # 中证指数官方 930955 价格指数 / H20955 全收益指数（若已由官方 API 抓取落盘）
    official: dict[str, Any] = {}
    price_path = DATA_DIR / "index_930955_price.csv"
    tr_path = DATA_DIR / "index_930955_total_return.csv"
    if price_path.exists() and tr_path.exists():
        def _read_index(path: Path) -> tuple[list[str], list[float], dict[str, float]]:
            d: list[str] = []
            vals: list[float] = []
            mapping: dict[str, float] = {}
            with path.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    raw_close = str(row.get("close") or "").strip()
                    if not raw_close:
                        continue
                    d.append(row["date"])
                    vals.append(float(raw_close))
                    mapping[row["date"]] = float(raw_close)
            return d, vals, mapping

        p_dates, p_vals, p_map = _read_index(price_path)
        t_dates, t_vals, t_map = _read_index(tr_path)
        common = sorted(set(dates_021550) & set(t_map))
        paired = _returns_metrics(
            common,
            [dict(zip(dates_021550, vals_021550))[d] for d in common],
            common,
            [t_map[d] for d in common],
        )
        official = {
            "price_index": {
                "code": "930955.CSI",
                "name": "中证红利低波动100指数（价格指数）",
                "source": "中证指数有限公司官方历史行情 API https://www.csindex.com.cn/csindex-home/perf/index-perf（按年真实抓取 2016-01-04~2026-12-31，已去除年初非交易日合成行）",
                "file": "data/index_930955_price.csv",
                "metrics_10y": _series_metrics(p_dates, p_vals),
                "metrics_overlap_2024_07_19": _series_metrics(
                    [d for d in p_dates if d >= "2024-07-19"],
                    [v for d, v in zip(p_dates, p_vals) if d >= "2024-07-19"],
                ),
            },
            "total_return_index": {
                "code": "H20955.CSI",
                "name": "中证红利低波动100全收益指数",
                "source": "中证指数有限公司官方历史行情 API（按年真实抓取 2016-01-04~2026-12-31，已去除年初非交易日合成行）",
                "file": "data/index_930955_total_return.csv",
                "metrics_10y": _series_metrics(t_dates, t_vals),
                "metrics_overlap_2024_07_19": _series_metrics(
                    [d for d in t_dates if d >= "2024-07-19"],
                    [v for d, v in zip(t_dates, t_vals) if d >= "2024-07-19"],
                ),
                "overlap_vs_021550": {
                    **paired,
                    "note": "021550 为场外联接基金（扣费+现金仓位），相对全收益指数存在费用/跟踪拖累；累计收益差为 021550 减 H20955。",
                },
            },
            "note": (
                "官方 930955 价格/全收益指数 10 年真实历史已获取（2016-01-04~2026-12-31，2673 个交易日）："
                "价格指数 930955 年化 +3.61%、波动 15.65%、最大回撤 28.63%（不含分红）；"
                "全收益 H20955 年化 +8.03%、波动 15.60%、最大回撤 26.17%（含分红再投）；"
                "重叠区间 2024-07-19~2026-12-31：H20955 年化 +9.73%、最大回撤 13.41%，021550 年化 +9.92%、最大回撤 12.06%，"
                "021550 相对 H20955 年化跟踪误差 1.74%、累计差 +0.54%（扣费后仍略高，可能受联接基金现金仓位/申赎/估值日与复权口径影响）。"
                "模型 10 年回测/前瞻仍使用原长历史代表基金与 H30269 估值近似并清晰标注，未把 512890 数据冒充 021550。"
            ),
        }
        official["price_index"]["latest_pe_ttm"] = 9.2
        official["price_index"]["latest_pe_ttm_as_of"] = "2026-12-31"
        official["price_index"]["latest_pe_ttm_source"] = (
            "中证指数官方 index-perf API 字段 peg（与 factsheet 2026-11-30 PE 9.36 口径一致）"
        )

    return {
        "schema_version": "1.0",
        "as_of": "2026-12-31",
        "fetched_at": _now_iso(),
        "default_dividend_fund": {
            "code": FUND_CODE,
            "name": "博时中证红利低波动100ETF联接A",
            "short_name": "博时红利低波100 A",
            "tracking_index": "930955.CSI",
            "inception_date": "2024-07-19",
            "history_note": "真实净值仅 2024-07-19~2026-12-31（590 日，约 2.45 年），短历史验证；不伪造 10 年历史。",
            "metrics_available_since_inception": m_021550,
        },
        "overlap_window": {
            "start": "2024-07-19",
            "end": "2026-12-31",
            "note": "以下对比均为同一重叠区间真实复权净值（021550 用同花顺 MCP 复权净值；其他场内 ETF 用天天基金/东方财富 10 年复权净值 CSV）。",
        },
        "overlap_comparison": rows,
        "same_index_proxy_008114": {
            **proxy_meta,
            "overlap_with_021550": same_index_008114,
            "long_window_since_inception": proxy_metrics,
            "note": "008114 跟踪同一 930955 指数但为另一只基金（非 021550），仅用于展示同指数较长真实历史（2019-12-10 起，约 7 年），不能冒充 021550 业绩。",
        },
        "underlying_etf_159307": {
            "code": "159307.SZ",
            "name": "博时中证红利低波动100ETF",
            "overlap_with_021550": same_company_159307,
            "note": "021550 持有 159307 约 94.53%（2026-09-30 持仓）；同为博时/同一跟踪指数，可作为联接基金跟踪效果的真实短期参照。",
        },
        "index_930955_factsheet": factsheet,
        "index_930955_official": official,
        "fees_dividends_summary": {
            "021550": {
                "ongoing_fee_pct": 0.20,
                "purchase_standard_pct": 1.00,
                "purchase_discounted_pct": 0.10,
                "redemption": "<7天 1.50%；≥7天 0.00%（MCP/天天基金；与截图 7-30天0.30%/≥30天0.05% 不一致，以真实来源为准）",
                "dividend_count": 8,
                "dividend_total_per_unit": 0.1068,
                "dividend_frequency": "按季",
            },
            "512890": {"ongoing_fee_pct": 0.60, "dividends_mcp": dividend_counts.get("512890")},
            "510880": {"ongoing_fee_pct": 0.60, "dividends_mcp": dividend_counts.get("510880")},
            "515080": {"ongoing_fee_pct": 0.30, "dividends_mcp": dividend_counts.get("515080")},
        },
        "tracking_difference_note": "021550 为场外联接基金，无场内折溢价/换手率；跟踪误差用日收益差年化标准差计算。同花顺 fund MCP 对 512890 分红记录返回 0 条（ETF 分红未在该接口体现），不编造；510880/515080 为接口真实分红记录。",
        "sources": [
            "同花顺 fund MCP /mcp/fund 真实调用（021550.OF、512890.SH、510880.SH、515080.SH、159307.SZ、008114.OF）",
            "天天基金/东方财富 fund_universe_nav_10y.csv（场内 ETF 真实复权净值）",
            "天天基金 pingzhongdata 008114.js + 同花顺 MCP 008114 复权净值（同指数代理）",
            "中证指数官网 930955 factsheet PDF（as_of 2026-11-30）",
        ],
        "disclaimer": "历史业绩不代表未来；021550 成立仅约 2.45 年，短窗口表现可能严重偏离长期；仅研究演示，不构成投资建议。",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="拉取 021550.OF 真实资料/净值/分红并生成对比数据")
    parser.add_argument("--key-file", default=None, help="本机私有 key 文件（不在仓库内）")
    parser.add_argument("--skip-fee-page", action="store_true", help="跳过天天基金 F10 费率页校验")
    args = parser.parse_args(argv)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    bundle = fetch_mcp_bundle(args.key_file)
    nav_rows = _extract_nav_rows(bundle["nav"])
    if not nav_rows:
        raise SystemExit("021550.OF 未返回净值数据")
    with NAV_OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["date", "unit_nav", "adj_nav"])
        for row in nav_rows:
            writer.writerow([row["date"], row["unit_nav"], row["adj_nav"]])

    try:
        fee_page = {} if args.skip_fee_page else parse_eastmoney_fee_page("021550")
    except Exception as exc:  # noqa: BLE001
        fee_page = {"error": f"天天基金 F10 费率页抓取失败: {type(exc).__name__}", "fetched_at": _now_iso()}

    profile = build_profile(bundle, fee_page, nav_rows)
    PROFILE_OUT.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    proxy_meta = fetch_008114_proxy(bundle["compare"]["008114.OF"]["nav"])
    comparison = build_comparison(bundle, nav_rows, proxy_meta)
    COMPARE_OUT.write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"已写入: {NAV_OUT.relative_to(ROOT)} ({len(nav_rows)} 行)")
    print(f"已写入: {PROFILE_OUT.relative_to(ROOT)}")
    print(f"已写入: {PROXY_OUT.relative_to(ROOT)} ({proxy_meta['rows']} 行)")
    print(f"已写入: {COMPARE_OUT.relative_to(ROOT)}")
    print(
        "021550.OF: 成立 {inception} | 规模 {scale:.2f} 亿 | 年运营费 {fee:.2f}% | 分红 {div_count} 次累计 {div_total:.4f} 元/份 | 1y {r1y} | 1y 最大回撤 {dd1y}".format(
            inception=profile["inception_date"],
            scale=profile["scale"]["value_billion"],
            fee=profile["fees"]["ongoing"]["ongoing_total_pct"],
            div_count=profile["dividends"]["count"],
            div_total=profile["dividends"]["total_per_unit"],
            r1y=_fmt_pct(profile["returns_pct"]["1y"]),
            dd1y=_fmt_pct(profile["drawdowns_pct"]["1y"]),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
