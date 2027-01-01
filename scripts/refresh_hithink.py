#!/usr/bin/env python3
"""刷新同花顺 MCP 真实行情/个股估值快照。

用法：
    export HITHINK_FINANCE_API_KEY=...        # 本机环境变量，不写入仓库
    python3 scripts/refresh_hithink.py
    python3 scripts/refresh_hithink.py --key-file /path/to/private.json --endpoint https://fuyao.aicubes.cn/mcp/a-share

生成：
- data/hithink_market_snapshot.json      19 只基金最新行情（无数据如实 N/A）
- data/hithink_valuation_snapshot.json   A 股个股估值样例 + 指数不支持探测记录
不会打印/写入 API key、请求头或完整 endpoints 鉴权信息。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fund_portfolio.hithink import (
    DEFAULT_ENDPOINT,
    DEFAULT_MARKET_OUT,
    DEFAULT_VALUATION_OUT,
    ENV_KEY_NAME,
    HithinkError,
    refresh_snapshots,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="同花顺 MCP 行情/个股估值快照刷新")
    parser.add_argument("--endpoint", default=None, help=f"同花顺 MCP endpoint，默认 {DEFAULT_ENDPOINT}（可用 {ENV_KEY_NAME} 同级的 HITHINK_MCP_URL 覆盖）")
    parser.add_argument("--key-file", default=None, help="本机私有 key 文件（默认不指向仓库；推荐用环境变量 HITHINK_FINANCE_API_KEY）")
    parser.add_argument("--timeout", type=float, default=30.0, help="单次 HTTP 超时秒数，默认 30")
    parser.add_argument("--retries", type=int, default=2, help="网络/5xx 重试次数，默认 2")
    parser.add_argument("--market-out", default=str(DEFAULT_MARKET_OUT), help="行情快照输出路径")
    parser.add_argument("--valuation-out", default=str(DEFAULT_VALUATION_OUT), help="个股估值快照输出路径")
    parser.add_argument("--skip-market", action="store_true", help="跳过行情快照")
    parser.add_argument("--skip-valuation", action="store_true", help="跳过个股估值快照")
    parser.add_argument("--json", action="store_true", help="输出机器可读摘要（不含 key）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = refresh_snapshots(
            key_file=args.key_file,
            endpoint=args.endpoint,
            timeout=args.timeout,
            retries=args.retries,
            market_out=args.market_out,
            valuation_out=args.valuation_out,
            include_valuation=not args.skip_valuation,
            market=not args.skip_market,
        )
    except HithinkError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        from fund_portfolio.hithink import redact_secret
        print(f"错误: {redact_secret(exc)}", file=sys.stderr)
        return 1
    market = result.get("market")
    valuation = result.get("valuation")
    summary: dict[str, object] = {"endpoint": result.get("endpoint")}
    if market is not None:
        summary["market"] = {
            "path": str(args.market_out),
            "as_of": market.get("as_of"),
            "fetched_at": market.get("fetched_at"),
            "summary": market.get("summary"),
            "items": len(market.get("items") or []),
        }
    if valuation is not None:
        summary["valuation"] = {
            "path": str(args.valuation_out),
            "as_of": valuation.get("as_of"),
            "fetched_at": valuation.get("fetched_at"),
            "scope": valuation.get("scope"),
            "items": len(valuation.get("items") or []),
            "index_valuation_supported": valuation.get("index_valuation_supported"),
        }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"同花顺 MCP 刷新完成：{result.get('endpoint')}")
        if market is not None:
            s = market.get("summary") or {}
            print(f"  行情快照 {args.market_out}: as_of={market.get('as_of')} 可用 {s.get('available')}/{s.get('total')}（无数据如实 N/A）")
            for item in market.get("items") or []:
                if item.get("status") == "ok":
                    print(f"    {item.get('thscode')} {item.get('name')} last={item.get('last_price')} chg={item.get('price_change_ratio_pct')}%")
            missing = sum(1 for item in market.get("items") or [] if item.get("status") != "ok")
            if missing:
                print(f"    其中 {missing} 只无数据（如 ETF 代码返回 Target not found），已如实标记 N/A，不编造")
        if valuation is not None:
            print(f"  个股估值快照 {args.valuation_out}: as_of={valuation.get('as_of')} 个股 {len(valuation.get('items') or [])} 只")
            print(f"    指数估值支持: {valuation.get('index_valuation_supported')}（不支持指数 PE/PB/分位，指数估值用蛋卷 API）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
