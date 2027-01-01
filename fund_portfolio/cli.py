"""命令行接口：analyze / rebalance / report / serve。"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from typing import Any, Mapping, Sequence

from .analysis import analyze_portfolio
from .data import PortfolioValidationError, load_nav_csv, load_portfolio
from .evolution.cli import add_evolve_parser, handle_evolve_command
from .forecast import (
    add_forecast_parser,
    add_plan_parser,
    handle_forecast_command,
    handle_plan_command,
)
from .model_portfolios import add_models_parser, handle_models_command
from .rebalance import rebalance_portfolio
from .screening import add_screen_parser, handle_screen_command
from .report import write_markdown_report
from .valuation import evaluate_valuation, format_valuation_summary
from .web import serve_dashboard


def _display_width(text: str) -> int:
    width = 0
    for char in text:
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def _render_table(headers: list[str], rows: list[list[str]], right_align: set[int] | None = None) -> list[str]:
    right_align = right_align or set()
    str_rows = [[str(cell) for cell in row] for row in rows]
    widths = [
        max([_display_width(headers[i])] + [_display_width(row[i]) for row in str_rows])
        for i in range(len(headers))
    ]
    def fmt_row(cells: list[str], is_header: bool = False) -> str:
        parts = []
        for i, cell in enumerate(cells):
            if i in right_align and not is_header:
                pad = " " * max(0, widths[i] - _display_width(cell))
                parts.append(pad + cell)
            else:
                parts.append(_pad(cell, widths[i]))
        return "  ".join(parts).rstrip()

    lines = [fmt_row(headers, is_header=True)]
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in str_rows:
        lines.append(fmt_row(row))
    return lines


def _pct(value: float, digits: int = 2, signed: bool = False) -> str:
    if signed:
        return f"{value * 100:+.{digits}f}%"
    return f"{value * 100:.{digits}f}%"


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _money(value: float) -> str:
    return f"{value:,.2f}"


def format_analysis(analysis: dict[str, Any]) -> str:
    """把分析结果渲染为可读文本。"""
    meta = analysis["portfolio"]
    allocation = analysis["allocation"]
    performance = analysis["performance"]
    correlation = analysis["correlation"]
    frequency_label = "日频" if meta["frequency"] == "daily" else "周频"

    lines: list[str] = []
    lines.append(f"=== 基金组合分析：{meta['name']} ===")
    lines.append(
        f"数据区间: {meta['start_date']} ~ {meta['as_of']} | "
        f"频率: {frequency_label} (年化因子 {meta['annualization_factor']}) | "
        f"无风险利率: {_pct(meta['risk_free_rate'])}"
    )
    lines.append(f"当前总市值: {_money(allocation['total_value'])} {meta['base_currency']}")
    lines.append("")
    lines.append("[组合配置]")
    rows = []
    for row in allocation["funds"]:
        rows.append(
            [
                row["code"],
                row["name"],
                row["category"],
                _pct(row["target_weight"]),
                _pct(row["current_weight"]),
                _pct(row["weight_deviation"], signed=True),
                f"{row['latest_nav']:.4f}",
                _money(row["current_value"]),
            ]
        )
    lines.extend(
        _render_table(
            ["代码", "名称", "类别", "目标权重", "当前权重", "偏差", "最新净值", "当前市值"],
            rows,
            right_align={3, 4, 5, 6, 7},
        )
    )
    lines.append("")
    lines.append("[类别分布]")
    cat_rows = [
        [
            item["category"],
            _pct(item["target_weight"]),
            _pct(item["current_weight"]),
            _pct(item["weight_deviation"], signed=True),
            _money(item["current_value"]),
        ]
        for item in allocation["category_distribution"]
    ]
    lines.extend(
        _render_table(
            ["类别", "目标权重", "当前权重", "偏差", "当前市值"],
            cat_rows,
            right_align={1, 2, 3, 4},
        )
    )
    lines.append("")
    lines.append("[绩效]")
    port = performance["portfolio"]
    perf_rows = [
        [
            "组合",
            _pct(port["period_return"]),
            _pct(port["annualized_return"]),
            _pct(port["annualized_volatility"]),
            _pct(port["max_drawdown"]),
            _num(port["sharpe_ratio"]),
        ]
    ]
    for row in performance["funds"]:
        perf_rows.append(
            [
                f"{row['code']} {row['name']}",
                _pct(row["period_return"]),
                _pct(row["annualized_return"]),
                _pct(row["annualized_volatility"]),
                _pct(row["max_drawdown"]),
                _num(row["sharpe_ratio"]),
            ]
        )
    lines.extend(
        _render_table(
            ["对象", "区间收益", "年化收益", "年化波动", "最大回撤", "夏普比率"],
            perf_rows,
            right_align={1, 2, 3, 4, 5},
        )
    )
    lines.append("")
    lines.append("[相关性矩阵]")
    codes = correlation["codes"]
    corr_rows = []
    for i, code in enumerate(codes):
        row = [code]
        for j in range(len(codes)):
            row.append("1.00" if i == j else _num(correlation["matrix"][i][j]))
        corr_rows.append(row)
    lines.extend(
        _render_table([""] + codes, corr_rows, right_align=set(range(1, len(codes) + 1)))
    )
    lines.append("")
    lines.append("[分散度提示]")
    for hint in analysis["diversification"]["hints"]:
        lines.append(f"- {hint}")
    return "\n".join(lines)


def format_rebalance(result: dict[str, Any]) -> str:
    """把再平衡结果渲染为可读文本。"""
    summary = result["summary"]
    lines: list[str] = []
    title = "新增现金分配" if result["mode"] == "cash" else "组合再平衡"
    lines.append(f"=== {title}：{result['portfolio']['name']} ===")
    lines.append(f"当前总市值: {_money(result['total_value'])} {result['portfolio']['base_currency']}")
    if result["mode"] == "cash":
        lines.append(
            f"新增现金: {_money(result['cash_input'])}（按正缺口比例分配，只买不卖，卖出金额为 0）"
        )
    else:
        lines.append("按目标权重再平衡：卖出高配、买入低配。")
    lines.append("")
    rows = []
    action_label = {"buy": "买入", "sell": "卖出", "hold": "持有"}
    for row in result["funds"]:
        rows.append(
            [
                row["code"],
                row["name"],
                _pct(row["current_weight"]),
                _pct(row["target_weight"]),
                _money(row["current_value"]),
                _money(row["target_value"]),
                action_label[row["action"]],
                _money(row["amount"]),
            ]
        )
    lines.extend(
        _render_table(
            ["代码", "名称", "当前权重", "目标权重", "当前市值", "目标市值", "操作", "金额"],
            rows,
            right_align={2, 3, 4, 5, 7},
        )
    )
    lines.append("")
    lines.append(f"买入合计: {_money(summary['buy_total'])}")
    lines.append(f"卖出合计: {_money(summary['sell_total'])}")
    lines.append(f"净投入: {_money(summary['net_amount'])}")
    if result["mode"] == "cash":
        lines.append(
            f"现金使用: {_money(summary['cash_used'])} | 剩余现金: {_money(summary['cash_left'])}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m fund_portfolio",
        description="基金组合分析、再平衡与投研报告工具（纯 Python 标准库）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser("analyze", help="分析组合配置、绩效、相关性与分散度")
    analyze.add_argument("--portfolio", required=True, help="组合配置 JSON 路径")
    analyze.add_argument("--nav", required=True, help="净值数据 CSV 路径")
    analyze.add_argument(
        "--risk-free-rate", type=float, default=0.02, help="无风险利率（年化，小数），默认 0.02"
    )
    analyze.add_argument("--json", action="store_true", help="输出机器可读的 JSON")

    rebalance = subparsers.add_parser("rebalance", help="生成再平衡或新增现金分配建议")
    rebalance.add_argument("--portfolio", required=True, help="组合配置 JSON 路径")
    rebalance.add_argument("--nav", required=True, help="净值数据 CSV 路径")
    rebalance.add_argument("--cash", type=float, default=0.0, help="新增现金金额，默认 0")
    rebalance.add_argument("--json", action="store_true", help="输出机器可读的 JSON")

    report = subparsers.add_parser("report", help="生成 Markdown 投研报告")
    report.add_argument("--portfolio", required=True, help="组合配置 JSON 路径")
    report.add_argument("--nav", required=True, help="净值数据 CSV 路径")
    report.add_argument("--out", required=True, help="输出 Markdown 文件路径")
    report.add_argument(
        "--risk-free-rate", type=float, default=0.02, help="无风险利率（年化，小数），默认 0.02"
    )
    report.add_argument("--cash", type=float, default=0.0, help="新增现金金额，默认 0")
    report.add_argument("--json", action="store_true", help="输出机器可读的 JSON")

    serve = subparsers.add_parser("serve", help="启动本地 Web 仪表盘")
    serve.add_argument("--portfolio", required=True, help="组合配置 JSON 路径")
    serve.add_argument("--nav", required=True, help="净值数据 CSV 路径")
    serve.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    serve.add_argument("--port", type=int, default=8765, help="监听端口，默认 8765")

    add_evolve_parser(subparsers)
    add_models_parser(subparsers)
    add_screen_parser(subparsers)
    add_forecast_parser(subparsers)
    add_plan_parser(subparsers)

    valuation = subparsers.add_parser(
        "valuation",
        help="查看创业板指/科创50 估值条件状态（仅低估时配置；未触发转入货币）",
        description="查看 data/valuation_snapshot.json 与 valuation_config.json 的条件触发状态",
    )
    valuation.add_argument("--snapshot", default=None, help="估值快照 JSON 路径，默认 data/valuation_snapshot.json")
    valuation.add_argument("--config", default=None, help="估值条件配置 JSON 路径，默认 data/valuation_config.json")
    valuation.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="CODE=PERCENTILE",
        help="手动覆盖估值分位（0-1），可重复，如 --set 000922=0.80；支持 pending/none 清除",
    )
    valuation.add_argument("--source", default=None, help="手动覆盖来源（写入/临时覆盖时必须带）")
    valuation.add_argument("--as-of", dest="as_of", default=None, help="手动覆盖日期（如 2026-12-31）")
    valuation.add_argument("--pe", type=float, default=None, help="手动覆盖 PE（可选）")
    valuation.add_argument("--pb", type=float, default=None, help="手动覆盖 PB（可选）")
    valuation.add_argument("--note", default=None, help="手动覆盖备注")
    valuation.add_argument("--write", action="store_true", help="把手动覆盖写入 valuation_config.json 的 manual_overrides")
    valuation.add_argument("--json", action="store_true", help="输出机器可读 JSON")

    refresh_market = subparsers.add_parser(
        "refresh-market",
        help="刷新市场行情/净值/估值快照（provider=hithink / hithink-fund / hithink-a-share）",
        description=(
            "从同花顺 MCP 刷新真实快照：hithink-fund 用 fund 端点刷新 19 只 ETF 行情与最新净值；"
            "hithink-a-share 用 a-share 端点刷新个股估值样例；hithink（默认）同时刷新两者。"
            "API key 只从环境变量 HITHINK_FINANCE_API_KEY 读取（可选 --key-file 本机私有文件，不写入仓库）。"
        ),
    )
    refresh_market.add_argument(
        "--provider",
        default="hithink",
        choices=["hithink", "hithink-fund", "hithink-a-share"],
        help="数据源 provider：hithink=fund+a-share，hithink-fund=ETF 行情/净值，hithink-a-share=个股估值样例",
    )
    refresh_market.add_argument("--endpoint", default=None, help="全局覆盖同花顺 MCP endpoint（单端点 mock/调试用）")
    refresh_market.add_argument("--base-url", default=None, help="同花顺 MCP base URL（默认 https://fuyao.aicubes.cn/mcp，或 HITHINK_MCP_BASE_URL）")
    refresh_market.add_argument("--fund-endpoint", default=None, help="fund 端点覆盖（默认 https://fuyao.aicubes.cn/mcp/fund）")
    refresh_market.add_argument("--a-share-endpoint", default=None, help="a-share 端点覆盖（默认 https://fuyao.aicubes.cn/mcp/a-share）")
    refresh_market.add_argument("--meta-endpoint", default=None, help="meta 端点覆盖（默认 https://fuyao.aicubes.cn/mcp/meta）")
    refresh_market.add_argument("--key-file", default=None, help="本机私有 key 文件（默认不指向仓库）")
    refresh_market.add_argument("--timeout", type=float, default=30.0, help="HTTP 超时秒数，默认 30")
    refresh_market.add_argument("--retries", type=int, default=2, help="重试次数，默认 2")
    refresh_market.add_argument("--market-out", default=None, help="行情快照输出路径（默认 data/hithink_market_snapshot.json）")
    refresh_market.add_argument("--nav-out", default=None, help="净值快照输出路径（默认 data/hithink_nav_snapshot.json）")
    refresh_market.add_argument("--valuation-out", default=None, help="个股估值快照输出路径（默认 data/hithink_valuation_snapshot.json）")
    refresh_market.add_argument("--market-state", default=None, help="覆盖行情状态（休市/盘中）；默认按交易时段/已知休市日推断")
    refresh_market.add_argument("--skip-market", action="store_true", help="跳过 ETF 行情快照")
    refresh_market.add_argument("--skip-nav", action="store_true", help="跳过 ETF 净值快照")
    refresh_market.add_argument("--skip-valuation", action="store_true", help="跳过个股估值快照")
    refresh_market.add_argument("--json", action="store_true", help="输出机器可读摘要（不含 key）")

    return parser


def _format_with_overrides(snapshot: Any, config: Any, overrides: Mapping[str, Any]) -> str:
    import copy
    from .valuation import format_valuation_summary, load_valuation_config
    cfg = copy.deepcopy(dict(config)) if isinstance(config, Mapping) else copy.deepcopy(load_valuation_config(config))
    merged = dict(cfg.get("manual_overrides") or {})
    merged.update(overrides)
    cfg["manual_overrides"] = merged
    return format_valuation_summary(snapshot, cfg)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "evolve":
        return handle_evolve_command(args)
    if args.command == "models":
        return handle_models_command(args)
    if args.command == "screen":
        return handle_screen_command(args)
    if args.command == "forecast":
        return handle_forecast_command(args)
    if args.command == "plan":
        return handle_plan_command(args)
    if args.command == "refresh-market":
        from .hithink import HithinkError, refresh_snapshots, redact_secret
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
        summary: dict[str, Any] = {
            "provider": args.provider,
            "endpoint": result.get("endpoint"),
            "endpoints": result.get("endpoints"),
        }
        if market is not None:
            summary["market"] = {
                "path": args.market_out or "data/hithink_market_snapshot.json",
                "as_of": market.get("as_of"),
                "market_state": market.get("market_state"),
                "market_date": market.get("market_date"),
                "fetched_at": market.get("fetched_at"),
                "summary": market.get("summary"),
            }
        if nav is not None:
            summary["nav"] = {
                "path": args.nav_out or "data/hithink_nav_snapshot.json",
                "as_of": nav.get("as_of"),
                "fetched_at": nav.get("fetched_at"),
                "summary": nav.get("summary"),
            }
        if valuation is not None:
            summary["valuation"] = {
                "path": args.valuation_out or "data/hithink_valuation_snapshot.json",
                "as_of": valuation.get("as_of"),
                "scope": valuation.get("scope"),
                "items": len(valuation.get("items") or []),
                "index_valuation_supported": valuation.get("index_valuation_supported"),
            }
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(f"同花顺 MCP 刷新完成: {result.get('endpoint')}")
            if market is not None:
                s = market.get("summary") or {}
                print(f"  ETF 行情快照: as_of={market.get('as_of')} 状态={market.get('market_state')} 可用 {s.get('available')}/{s.get('total')}（无数据如实 N/A）")
            if nav is not None:
                ns = nav.get("summary") or {}
                print(f"  ETF 净值快照: as_of={nav.get('as_of')} 可用 {ns.get('available')}/{ns.get('total')}")
            if valuation is not None:
                print(f"  个股估值快照: as_of={valuation.get('as_of')} 个股 {len(valuation.get('items') or [])} 只；指数估值支持={valuation.get('index_valuation_supported')}（指数估值用蛋卷 API）")
        return 0
    if args.command == "valuation":
        try:
            manual_overrides: dict[str, dict[str, Any]] = {}
            for item in args.set or []:
                if "=" not in item:
                    raise ValueError(f"--set 需要 CODE=PERCENTILE 形式，当前为 {item!r}")
                code, raw_value = item.split("=", 1)
                code = code.strip()
                raw_value = raw_value.strip()
                if not code:
                    raise ValueError("--set 的指数代码不能为空")
                if raw_value.lower() in ("pending", "none", "null", ""):
                    percentile = None
                    status = "pending_data"
                else:
                    try:
                        percentile = float(raw_value)
                    except ValueError as exc:
                        raise ValueError(f"--set 分位必须是 0-1 数字或 pending: {raw_value!r}") from exc
                    if percentile < 0.0 or percentile > 1.0:
                        raise ValueError(f"--set 分位必须在 [0,1] 区间（0-1 历史分位），当前为 {percentile}")
                    status = None
                from .valuation import validate_manual_override, write_manual_override
                override = {"percentile": percentile}
                if status:
                    override["status"] = status
                if args.source:
                    override["source"] = args.source
                if args.as_of:
                    override["as_of"] = args.as_of
                if args.pe is not None:
                    override["pe"] = args.pe
                if args.pb is not None:
                    override["pb"] = args.pb
                if args.note:
                    override["note"] = args.note
                manual_overrides[code] = validate_manual_override(code, override)
                if args.write:
                    write_manual_override(
                        code,
                        percentile,
                        source=args.source,
                        as_of=args.as_of,
                        pe=args.pe,
                        pb=args.pb,
                        status=status,
                        note=args.note,
                        config_path=args.config,
                    )
            if manual_overrides:
                payload = evaluate_valuation(args.snapshot, args.config, manual_overrides=manual_overrides)
            else:
                payload = evaluate_valuation(args.snapshot, args.config)
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                if manual_overrides:
                    print(_format_with_overrides(args.snapshot, args.config, manual_overrides))
                else:
                    print(format_valuation_summary(args.snapshot, args.config))
            return 0
        except ValueError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
    try:
        portfolio = load_portfolio(args.portfolio)
        nav_data = load_nav_csv(args.nav)
        if args.command == "serve":
            serve_dashboard(portfolio, nav_data, args.host, args.port)
            return 0
        if args.command == "analyze":
            result = analyze_portfolio(portfolio, nav_data, args.risk_free_rate)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(format_analysis(result))
            return 0
        if args.command == "rebalance":
            result = rebalance_portfolio(portfolio, nav_data, args.cash)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(format_rebalance(result))
            return 0
        if args.command == "report":
            out_path = write_markdown_report(
                portfolio, nav_data, args.out, args.risk_free_rate, args.cash
            )
            if args.json:
                payload = {
                    "report_path": out_path,
                    "portfolio": portfolio.name,
                    "cash": args.cash,
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"报告已生成: {out_path}")
            return 0
    except (PortfolioValidationError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    return 1
