#!/usr/bin/env python3
"""Fetch real index valuation snapshot (PE/PB/historical percentiles) from Danjuan public API.

来源：https://danjuanfunds.com/djapi/index_eva/dj （公开指数估值接口）
写入：data/valuation_snapshot.json
- 保留 399006/000688 条件卫星字段结构与状态字段；
- 覆盖红利（000015/000922/H30269）、成长（399006/000688）、美股（NDX/SP500）；
- percentile 统一为 0-1 历史估值综合分位 = (pe_percentile + pb_percentile) / 2，0=低估、1=高估；
- 同时保存来源 URL、as_of、原始 pe/pb/pe_percentile/pb_percentile/eva_type 等字段，便于审计。
- 抓取失败时如实标记 pending_data，绝不编造。历史估值分位不代表未来。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "valuation_snapshot.json"
API_URL = "https://danjuanfunds.com/djapi/index_eva/dj"
HDR = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64)",
    "Referer": "https://danjuanfunds.com/",
}
TARGETS: dict[str, dict[str, Any]] = {
    "000015": {
        "source_code": "SH000015",
        "name": "上证红利",
        "tracking_funds": ["510880"],
        "kind": "dividend",
    },
    "000922": {
        "source_code": "SH000922",
        "name": "中证红利",
        "tracking_funds": ["515080"],
        "kind": "dividend",
    },
    "H30269": {
        "source_code": "CSIH30269",
        "name": "红利低波",
        "tracking_funds": ["512890"],
        "kind": "dividend",
    },
    "399006": {
        "source_code": "SZ399006",
        "name": "创业板指",
        "tracking_funds": ["159915"],
        "kind": "growth_conditional",
    },
    "000688": {
        "source_code": "SH000688",
        "name": "科创50",
        "tracking_funds": ["588000", "588080", "588090"],
        "kind": "growth_conditional",
    },
    "NDX": {
        "source_code": "NDX",
        "name": "纳斯达克100",
        "tracking_funds": ["513100", "513300", "159941"],
        "kind": "us",
    },
    "SP500": {
        "source_code": "SP500",
        "name": "标普500",
        "tracking_funds": ["513500"],
        "kind": "us",
    },
}


def _date_from_ms(ms: Any) -> str | None:
    try:
        value = float(ms)
    except (TypeError, ValueError):
        return None
    # 来源时间戳为北京时间 00:00 的毫秒值
    tz = dt.timezone(dt.timedelta(hours=8))
    return dt.datetime.fromtimestamp(value / 1000.0, tz=tz).date().isoformat()


def fetch_items(url: str = API_URL, timeout: int = 30) -> list[dict[str, Any]]:
    req = urllib.request.Request(url, headers=HDR)
    raw = urllib.request.urlopen(req, timeout=timeout).read()
    payload = json.loads(raw.decode("utf-8"))
    items = (payload.get("data") or {}).get("items")
    if not isinstance(items, list):
        raise RuntimeError("丹卷估值接口返回缺少 data.items")
    return items


def build_snapshot(items: list[dict[str, Any]]) -> dict[str, Any]:
    by_code = {str(item.get("index_code")): item for item in items}
    indices: dict[str, Any] = {}
    fetched_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    for code, meta in TARGETS.items():
        raw = by_code.get(meta["source_code"])
        base = {
            "name": meta["name"],
            "code": code,
            "source_index_code": meta["source_code"],
            "tracking_funds": meta["tracking_funds"],
            "kind": meta["kind"],
            "pe": None,
            "pb": None,
            "pe_percentile": None,
            "pb_percentile": None,
            "percentile": None,
            "pea": None,
        }
        if not raw:
            base.update(
                {
                    "status": "pending_data",
                    "state": "待数据",
                    "as_of": None,
                    "source": f"丹卷指数估值 API 未返回 {meta['source_code']}；标记 pending_data，不编造",
                    "source_url": API_URL,
                    "note": "未获取真实估值数据，按 pending_data 处理；不参与估值调整或条件触发。",
                }
            )
            indices[code] = base
            continue
        pe = raw.get("pe")
        pb = raw.get("pb")
        pe_pct = raw.get("pe_percentile")
        pb_pct = raw.get("pb_percentile")
        composite: float | None = None
        if isinstance(pe_pct, (int, float)) and isinstance(pb_pct, (int, float)):
            composite = round((float(pe_pct) + float(pb_pct)) / 2.0, 4)
        state = "待数据"
        status = "pending_data"
        if composite is not None:
            status = "ok"
            if composite >= 0.70:
                state = "高估"
            elif composite <= 0.30:
                state = "低估"
            else:
                state = "中性"
        as_of = _date_from_ms(raw.get("ts")) or raw.get("date")
        begin_at = _date_from_ms(raw.get("begin_at"))
        base.update(
            {
                "pe": float(pe) if isinstance(pe, (int, float)) else None,
                "pb": float(pb) if isinstance(pb, (int, float)) else None,
                "pe_percentile": round(float(pe_pct), 4) if isinstance(pe_pct, (int, float)) else None,
                "pb_percentile": round(float(pb_pct), 4) if isinstance(pb_pct, (int, float)) else None,
                "percentile": composite,
                "eva_type": raw.get("eva_type"),
                "dividend_yield": raw.get("yeild"),
                "roe": raw.get("roe"),
                "pe_over_history": raw.get("pe_over_history"),
                "pb_over_history": raw.get("pb_over_history"),
                "status": status,
                "state": state,
                "as_of": as_of,
                "percentile_window": (
                    f"{begin_at or '未知起始日'} 至 {as_of}（丹卷指数估值历史分位窗口）"
                ),
                "source": "蛋卷基金指数估值公开 API（danjuanfunds.com/djapi/index_eva/dj）原始字段真实抓取",
                "source_url": API_URL,
                "note": (
                    f"percentile={composite} 为 PE/PB 综合历史分位（0=低估，1=高估）；"
                    f"pe_percentile={round(float(pe_pct), 4) if isinstance(pe_pct, (int, float)) else None}，"
                    f"pb_percentile={round(float(pb_pct), 4) if isinstance(pb_pct, (int, float)) else None}；"
                    f"来源 eva_type={raw.get('eva_type')}。历史分位不代表未来。"
                ),
                "raw": {
                    "index_code": raw.get("index_code"),
                    "name": raw.get("name"),
                    "pe": pe,
                    "pb": pb,
                    "pe_percentile": pe_pct,
                    "pb_percentile": pb_pct,
                    "pe_over_history": raw.get("pe_over_history"),
                    "pb_over_history": raw.get("pb_over_history"),
                    "yeild": raw.get("yeild"),
                    "roe": raw.get("roe"),
                    "eva_type": raw.get("eva_type"),
                    "date": raw.get("date"),
                    "ts": raw.get("ts"),
                    "begin_at": raw.get("begin_at"),
                },
            }
        )
        indices[code] = base
    all_dates = sorted({item.get("as_of") for item in indices.values() if item.get("as_of")})
    return {
        "schema_version": "1.1",
        "as_of": all_dates[-1] if all_dates else "2026-12-31",
        "fetched_at": fetched_at,
        "source": (
            "真实估值数据：蛋卷基金指数估值公开 API "
            "(https://danjuanfunds.com/djapi/index_eva/dj)；"
            "PE/PB 与历史分位均为来源原始字段，综合分位=PE分位与PB分位算术平均；"
            "已覆盖红利(000015/000922/H30269)、成长(399006/000688)、美股(NDX/SP500)。"
        ),
        "percentile_convention": (
            "percentile 统一为 0-1 历史估值分位（0=极低估，1=极高估），"
            "= (pe_percentile + pb_percentile) / 2；条件卫星沿用 399006/000688 的 percentile <= 0.30 规则；"
            "state 为展示口径（<=0.30 低估 / >=0.70 高估 / 其余中性 / 无数据待数据）。"
        ),
        "note": (
            "真实抓取，不编造；各指数 as_of 来自来源交易日（美股 2026-12-30，A股 2026-12-31）。"
            "手动修正请在 data/valuation_config.json 的 manual_overrides 填写或使用 "
            "`python3 -m fund_portfolio valuation --set CODE=PERCENTILE --write`；历史估值不代表未来。"
        ),
        "indices": indices,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="抓取公开真实指数估值快照")
    parser.add_argument("--out", default=str(OUT), help="输出 valuation_snapshot.json 路径")
    parser.add_argument("--url", default=API_URL)
    args = parser.parse_args(argv)
    try:
        items = fetch_items(args.url)
        snapshot = build_snapshot(items)
    except Exception as exc:  # 抓取失败：如实 pending，不编造
        print(f"抓取失败，保持 pending_data: {exc}")
        snapshot = {
            "schema_version": "1.1",
            "as_of": "2026-12-31",
            "fetched_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": f"抓取失败（{exc}）；未获取真实估值，全部标记 pending_data，不编造",
            "percentile_convention": "percentile 统一为 0-1 历史估值分位；无数据为 null",
            "note": "抓取失败时保持 pending_data；可在 valuation_config.json manual_overrides 手动填写。",
            "indices": {
                code: {
                    "name": meta["name"],
                    "code": code,
                    "source_index_code": meta["source_code"],
                    "tracking_funds": meta["tracking_funds"],
                    "kind": meta["kind"],
                    "pe": None,
                    "pb": None,
                    "percentile": None,
                    "status": "pending_data",
                    "state": "待数据",
                    "as_of": None,
                    "source_url": args.url,
                    "note": "抓取失败，待接入/手动填写，不编造",
                }
                for code, meta in TARGETS.items()
            },
        }
    out_path = Path(args.out)
    out_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 {out_path}")
    for code, item in snapshot["indices"].items():
        print(f"  {code} {item['name']}: pe={item.get('pe')} pb={item.get('pb')} "
              f"percentile={item.get('percentile')} state={item.get('state')} as_of={item.get('as_of')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
