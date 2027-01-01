#!/usr/bin/env python3
"""刷新同花顺 MCP 真实 ETF 行情/净值与个股估值样例快照。

用法：
    export HITHINK_FINANCE_API_KEY='<本机 key>'      # 本机环境变量，不写入仓库
    python3 scripts/refresh_hithink.py --provider hithink-fund
    python3 scripts/refresh_hithink.py --provider hithink
    python3 scripts/refresh_hithink.py --key-file ~/.config/opencode/opencode.json

生成：
- data/hithink_market_snapshot.json      19 只 ETF 真实行情（fund 端点 get_fund_market_snapshot）
- data/hithink_nav_snapshot.json         19 只 ETF 最新净值（fund 端点 get_fund_performance_nav_snapshot）
- data/hithink_valuation_snapshot.json   A 股个股估值样例 + 指数不支持探测记录（a-share 端点）
不会打印/写入 API key、请求头或完整鉴权信息。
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
    DEFAULT_A_SHARE_ENDPOINT,
    DEFAULT_BASE_URL,
    DEFAULT_FUND_ENDPOINT,
    DEFAULT_MARKET_OUT,
    DEFAULT_META_ENDPOINT,
    DEFAULT_NAV_OUT,
    DEFAULT_VALUATION_OUT,
    ENV_KEY_NAME,
    HithinkError,
    redact_secret,
    refresh_snapshots,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="同花顺 MCP ETF 行情/净值/个股估值快照刷新")
    parser.add_argument(
        "--provider",
        default="hithink",
        choices=["hithink", "hithink-fund", "hithink-a-share"],
        help="hithink=fund+a-share（默认），hithink-fund=ETF 行情/净值，hithink-a-share=个股估值",
    )
    parser.add_argument("--endpoint", default=None, help="全局覆盖 MCP endpoint（调试/mock）")
    parser.add_argument("--base-url", default=None, help=f"同花顺 MCP base URL，默认 {DEFAULT_BASE_URL}")
    parser.add_argument("--fund-endpoint", default=None, help=f"fund 端点，默认 {DEFAULT_FUND_ENDPOINT}")
    parser.add_argument("--a-share-endpoint", default=None, help=f"a-share 端点，默认 {DEFAULT_A_SHARE_ENDPOINT}")
    parser.add_argument("--meta-endpoint", default=None, help=f"meta 端点，默认 {DEFAULT_META_ENDPOINT}")
    parser.add_argument("--key-file", default=None, help="本机私有 key 文件（仓库外；推荐用环境变量 HITHINK_FINANCE_API_KEY）")
    parser.add_argument("--timeout", type=float, default=30.0, help="单次 HTTP 超时秒数，默认 30")
    parser.add_argument("--retries", type=int, default=2, help="网络/5xx 重试次数，默认 2")
    parser.add_argument("--market-out", default=str(DEFAULT_MARKET_OUT), help="ETF 行情快照输出路径")
    parser.add_argument("--nav-out", default=str(DEFAULT_NAV_OUT), help="ETF 净值快照输出路径")
    parser.add_argument("--valuation-out", default=str(DEFAULT_VALUATION_OUT), help="个股估值快照输出路径")
    parser.add_argument("--market-state", default=None, help="覆盖行情状态（休市/盘中）")
    parser.add_argument("--skip-market", action="store_true", help="跳过 ETF 行情快照")
    parser.add_argument("--skip-nav", action="store_true", help="跳过 ETF 净值快照")
    parser.add_argument("--skip-valuation", action="store_true", help="跳过个股估值快照")
    parser.add_argument("--json", action="store_true", help="输出机器可读摘要（不含 key）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.provider == "hithink-fund":
        include_market = not args.skip_market
        include_nav = not args.skip_nav
        include_valuation = False
    elif args.provider == "hithink-a-share":
        include_market = False
        include_nav = False
        include_valuation = not args.skip_valuation
    else:
        include_market = not args.skip_market
        include_nav = not args.skip_nav
        include_valuation = not args.skip_valuation
    try:
        result = refresh_snapshots(
            key_file=args.key_file,
            endpoint=args.endpoint,
            base_url=args.base_url,
            fund_endpoint=args.fund_endpoint,
            a_share_endpoint=args.a_share_endpoint,
            meta_endpoint=args.meta_endpoint,
            timeout=args.timeout,
            retries=args.retries,
            market_out=args.market_out,
            nav_out=args.nav_out,
            valuation_out=args.valuation_out,
            include_market=include_market,
            include_nav=include_nav,
            include_valuation=include_valuation,
            market_state=args.market_state,
        )
    except HithinkError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"错误: {redact_secret(exc)}", file=sys.stderr)
        return 1
    market = result.get("market")
    nav = result.get("nav")
    valuation = result.get("valuation")
    summary: dict[str, object] = {
        "provider": args.provider,
        "endpoint": result.get("endpoint"),
        "endpoints": result.get("endpoints"),
    }
    if market is not None:
        summary["market"] = {
            "path": str(args.market_out),
            "as_of": market.get("as_of"),
            "market_state": market.get("market_state"),
            "market_date": market.get("market_date"),
            "fetched_at": market.get("fetched_at"),
            "summary": market.get("summary"),
            "items": len(market.get("items") or []),
        }
    if nav is not None:
        summary["nav"] = {
            "path": str(args.nav_out),
            "as_of": nav.get("as_of"),
            "fetched_at": nav.get("fetched_at"),
            "summary": nav.get("summary"),
            "items": len(nav.get("items") or []),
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
            print(f"  ETF 行情快照 {args.market_out}: as_of={market.get('as_of')} 状态={market.get('market_state')} 可用 {s.get('available')}/{s.get('total')}（无数据如实 N/A）")
            for item in market.get("items") or []:
                if item.get("status") == "ok":
                    print(f"    {item.get('thscode')} {item.get('name')} last={item.get('last_price')} chg={item.get('price_change_ratio_pct')}%")
            missing = sum(1 for item in market.get("items") or [] if item.get("status") != "ok")
            if missing:
                print(f"    其中 {missing} 只无数据，已如实标记 N/A，不编造")
        if nav is not None:
            ns = nav.get("summary") or {}
            print(f"  ETF 净值快照 {args.nav_out}: as_of={nav.get('as_of')} 可用 {ns.get('available')}/{ns.get('total')}")
        if valuation is not None:
            print(f"  个股估值快照 {args.valuation_out}: as_of={valuation.get('as_of')} 个股 {len(valuation.get('items') or [])} 只")
            print(f"    指数估值支持: {valuation.get('index_valuation_supported')}（a-share 端点不支持指数 PE/PB/分位，指数估值用蛋卷 API）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
