"""构建 GitHub Pages 静态站点（纯标准库，从仓库当前数据重新生成）。

生成文件：
- index.html          项目首页/导航（偏好范围、5 套模型、条件卫星、真实数据结论、RSI、调研）
- dashboard.html      内联真实数据的静态交互仪表盘（无需后端，底部 Tab 切换总览/趋势/持仓/相关性/再平衡/更多，含条件仓位/预测/筛选/RSI）
- forecast.html/json  2027-01-01 前瞻预测/情景/目标规划静态页与数据
- research.html       docs/research.md 转 HTML
- rsi-research.html   docs/rsi-research.md 转 HTML
- .nojekyll

用法:
    python3 scripts/build_pages.py --out site_dist
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fund_portfolio.categories import INDEX_CATEGORIES
from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.dividend_fund import (
    build_dividend_fund_payload,
    render_dividend_fund_section_html,
)
from fund_portfolio.evolution_dashboard import build_evolution_summary
from fund_portfolio.forecast_pages import build_forecast_payload, render_forecast_section_html, write_forecast_pages
from fund_portfolio.history_cycle import build_cycle_analysis, render_cycle_section_html
from fund_portfolio.hithink import (
    build_data_sources,
    load_market_snapshot,
    load_nav_snapshot,
    load_valuation_snapshot,
    render_hithink_section_html,
)
from fund_portfolio.model_portfolios import export_model_portfolio, load_model_library
from fund_portfolio.models import Fund, Portfolio
from fund_portfolio.page_research import (
    render_research_page,
    render_rsi_research_page,
)
from fund_portfolio.screening import (
    build_fund_pool,
    load_fund_pool,
    run_default_screening,
)
from fund_portfolio.preference import (
    CONDITIONAL_NOTE,
    PREFERENCE_NOTE,
    REAL_DATA_CONCLUSION,
    REAL_DATA_NOTE,
    REAL_DATA_ROWS,
)
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.valuation import evaluate_valuation
from fund_portfolio.web import build_dashboard_data

DATA_AS_OF_NOTE = (
    "真实数据来源：天天基金/东方财富（10 年复权净值与元数据，截至 2026-12-31/30；021550.OF 费率页）"
    " + 蛋卷基金公开 API（指数 PE/PB/历史分位，截至 2026-12-31/30；930955 无覆盖标 pending_data）"
    " + 中证指数官方 930955 factsheet（PE/PB/股息率 as_of 2026-11-30，历史分位 pending）"
    " + 同花顺 MCP（hithink-finance-fund：19 只 ETF 行情/最新净值 + 021550.OF 真实资料/净值/分红/区间收益/回撤；"
    "hithink-finance-a-share：A 股个股估值样例；hithink-finance-meta：代码消歧；a-share 端点不支持指数估值分位，指数估值仍用蛋卷）；"
    "021550.OF 成立 2024-07-19 历史仅约 2.45 年，仅短历史验证，不伪造 10 年历史；仅研究演示，不构成投资建议；历史业绩不代表未来。"
)

SITE_CSS = """
:root {
  --bg: #f4f6fb; --surface: #ffffff; --surface-2: #f8fafc; --border: #e2e8f0;
  --text: #0f172a; --muted: #64748b; --accent: #4f46e5; --accent-2: #0d9488;
  --warn-bg: rgba(217,119,6,.12); --warn: #b45309;
  --shadow: 0 1px 2px rgba(15,23,42,.04), 0 10px 28px rgba(15,23,42,.06);
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #080e1a; --surface: #101a2e; --surface-2: #0d1627; --border: #1f2d47;
    --text: #e6edf7; --muted: #94a3b8; --accent: #818cf8; --accent-2: #2dd4bf;
    --warn-bg: rgba(251,191,36,.12); --warn: #fbbf24;
    --shadow: 0 1px 2px rgba(0,0,0,.25), 0 12px 30px rgba(0,0,0,.28);
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; color: var(--text);
  background: radial-gradient(1100px 500px at 8% -10%, rgba(99,102,241,.10), transparent 60%), var(--bg);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  line-height: 1.7; font-size: 15px;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.site-nav {
  max-width: 1180px; margin: 0 auto; padding: 14px 20px 0;
  display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center;
  font-size: 13px;
}
.site-nav .brand { font-weight: 700; color: var(--text); margin-right: 8px; }
.site-nav a { padding: 5px 10px; border-radius: 999px; color: var(--muted); }
.site-nav a.active, .site-nav a:hover { background: var(--surface); color: var(--text); text-decoration: none; box-shadow: var(--shadow); }
.site-wrap { max-width: 1180px; margin: 0 auto; padding: 22px 20px 56px; }
.site-hero { background: var(--surface); border: 1px solid var(--border); border-radius: 18px; padding: 28px; box-shadow: var(--shadow); }
.site-hero h1 { margin: 0 0 8px; font-size: 28px; letter-spacing: -.02em; }
.site-hero p { margin: 6px 0; color: var(--muted); }
.badge-row { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0; }
.badge { display: inline-flex; align-items: center; gap: 6px; background: var(--surface-2); border: 1px solid var(--border); border-radius: 999px; padding: 4px 10px; font-size: 12px; color: var(--muted); }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; margin-top: 18px; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow); }
.card h2, .card h3 { margin-top: 0; }
.card p { color: var(--muted); font-size: 13px; margin: 6px 0 12px; }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 18px 0; }
.stat { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; box-shadow: var(--shadow); }
.stat span { color: var(--muted); font-size: 12px; display: block; }
.stat strong { font-size: 20px; font-variant-numeric: tabular-nums; }
.btn { display: inline-flex; align-items: center; gap: 6px; background: var(--accent); color: #fff; border-radius: 10px; padding: 8px 13px; font-size: 13px; font-weight: 600; }
.btn:hover { text-decoration: none; filter: brightness(1.05); }
.btn.ghost { background: var(--surface-2); color: var(--text); border: 1px solid var(--border); }
.hero-actions { display: flex; flex-wrap: wrap; gap: 10px; margin: 16px 0 4px; }
.hero-actions .btn { padding: 10px 16px; font-size: 14px; }
.table-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: 12px; margin-top: 12px; background: var(--surface); }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 9px 12px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
th { background: var(--surface-2); color: var(--muted); font-weight: 600; white-space: nowrap; }
tr:last-child td { border-bottom: none; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.section-title { margin: 26px 0 8px; font-size: 18px; }
.note { border-radius: 12px; padding: 12px 16px; background: var(--warn-bg); color: var(--warn); font-size: 13px; margin: 16px 0; }
.doc {
  background: var(--surface); border: 1px solid var(--border); border-radius: 18px;
  padding: 28px 34px; box-shadow: var(--shadow);
}
.doc h1 { font-size: 28px; margin: 0 0 14px; }
.doc h2 { font-size: 22px; margin: 28px 0 10px; padding-bottom: 6px; border-bottom: 1px solid var(--border); }
.doc h3 { font-size: 17px; margin: 22px 0 8px; }
.doc p { margin: 9px 0; }
.doc ul, .doc ol { padding-left: 22px; }
.doc li { margin: 5px 0; }
.doc code { background: var(--surface-2); border: 1px solid var(--border); border-radius: 5px; padding: 1px 5px; font-size: 13px; }
.doc pre { background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; overflow-x: auto; }
.doc pre code { border: none; padding: 0; background: transparent; }
.doc blockquote { margin: 12px 0; padding: 8px 14px; border-left: 3px solid var(--accent); background: var(--surface-2); color: var(--muted); border-radius: 0 8px 8px 0; }
.doc table { margin: 12px 0; border: 1px solid var(--border); border-radius: 10px; }
.doc a { word-break: break-word; }
.doc-footer { color: var(--muted); font-size: 12px; margin-top: 18px; }
.hithink-section .hithink-table { min-width: 760px; }
.hithink-section .sina-link { font-weight: 600; white-space: nowrap; }
.hithink-section .hithink-table td.wrap { white-space: normal; min-width: 170px; font-size: 11.5px; color: var(--muted); }
.hithink-note { line-height: 1.65; }
.hithink-details { margin-top: 12px; }
.hithink-details summary { cursor: pointer; color: var(--muted); font-size: 12px; }
.hithink-disclaimer { white-space: normal; line-height: 1.6; }
.dividend-fund-section .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 12px 0; }
.dividend-fund-section .stat { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; }
.dividend-fund-section .stat span { display: block; color: var(--muted); font-size: 11.5px; }
.dividend-fund-section .stat strong { font-size: 16px; font-variant-numeric: tabular-nums; }
.dividend-fund-section .grid-two { display: grid; grid-template-columns: 1fr 1.18fr; gap: 16px; }
.dividend-fund-section .subsection-title { margin: 16px 0 8px; font-size: 15px; }
@media (max-width: 640px) {
  .site-hero { padding: 20px; }
  .site-hero h1 { font-size: 22px; }
  .doc { padding: 20px 16px; }
  .site-wrap { padding: 16px 12px 40px; }
}
"""

SITE_NAV_CSS = """
.site-nav {
  max-width: 1320px; margin: 0 auto; padding: 12px 20px 0;
  display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center;
  font-size: 13px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
.site-nav .brand { font-weight: 700; color: var(--text); margin-right: 8px; }
.site-nav a { padding: 5px 10px; border-radius: 999px; color: var(--muted); text-decoration: none; }
.site-nav a.active, .site-nav a:hover { background: var(--surface); color: var(--text); box-shadow: var(--shadow); }
@media (max-width: 680px) { .site-nav { padding: 10px 12px 0; } }
"""


def site_nav(active: str) -> str:
    links = [
        ("index.html", "首页"),
        ("dashboard.html", "仪表盘"),
        ("forecast.html", "前瞻预测"),
        ("research.html", "调研报告"),
        ("rsi-research.html", "RSI 调研"),
    ]
    items = ['<a class="brand" href="index.html">基金投资研究</a>']
    for href, label in links:
        cls = ' class="active"' if href == active else ""
        items.append(f'<a{cls} href="{href}">{label}</a>')
    items.append(
        '<a href="https://github.com/DaPenggg/fund-investment" target="_blank" rel="noopener">GitHub ↗</a>'
    )
    return '<nav class="site-nav" aria-label="站点导航">' + "".join(items) + "</nav>"


def _html_page(title: str, body: str, active: str, *, extra_css: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>{SITE_CSS}{extra_css}</style>
</head>
<body>
{site_nav(active)}
{body}
</body>
</html>
"""


def _inline_markdown(text: str) -> str:
    placeholders: list[str] = []

    def stash(rendered: str) -> str:
        placeholders.append(rendered)
        return f"\x00{len(placeholders) - 1}\x00"

    text = re.sub(
        r"`([^`]+)`",
        lambda m: stash("<code>" + html.escape(m.group(1), quote=False) + "</code>"),
        text,
    )
    escaped = html.escape(text, quote=False)

    def link_repl(match: re.Match[str]) -> str:
        label = match.group(1)
        url = html.unescape(match.group(2))
        return (
            f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">'
            f"{label}</a>"
        )

    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link_repl, escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    for idx, rendered in enumerate(placeholders):
        escaped = escaped.replace(f"\x00{idx}\x00", rendered)
    return escaped


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def markdown_to_html(markdown_text: str) -> str:
    """把项目 docs Markdown 转为语义化 HTML（标准库实现，支持标题/表格/列表/链接/代码）。"""
    lines = markdown_text.splitlines()
    out: list[str] = []
    i = 0

    def is_table_separator(line: str) -> bool:
        return bool(re.match(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$", line))

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        fence = re.match(r"^```(\w+)?\s*$", stripped)
        if fence:
            lang = fence.group(1) or ""
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            cls = f' class="language-{html.escape(lang)}"' if lang else ""
            out.append(
                f"<pre><code{cls}>"
                + html.escape("\n".join(code_lines), quote=False)
                + "</code></pre>"
            )
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline_markdown(heading.group(2).strip())}</h{level}>")
            i += 1
            continue

        if stripped in ("---", "***", "___"):
            out.append("<hr>")
            i += 1
            continue

        if "|" in line and i + 1 < len(lines) and is_table_separator(lines[i + 1]):
            headers = _split_table_row(line)
            sep_cells = _split_table_row(lines[i + 1])
            alignments: list[str] = []
            for cell in sep_cells:
                if cell.startswith(":") and cell.endswith(":"):
                    alignments.append("center")
                elif cell.endswith(":"):
                    alignments.append("right")
                else:
                    alignments.append("left")
            i += 2
            rows: list[list[str]] = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_split_table_row(lines[i]))
                i += 1
            out.append('<div class="table-wrap"><table><thead><tr>')
            for idx, header in enumerate(headers):
                align = alignments[idx] if idx < len(alignments) else "left"
                cls = ' class="num"' if align == "right" else ""
                out.append(f"<th{cls}>{_inline_markdown(header)}</th>")
            out.append("</tr></thead><tbody>")
            for row in rows:
                out.append("<tr>")
                for idx, cell in enumerate(row):
                    align = alignments[idx] if idx < len(alignments) else "left"
                    cls = ' class="num"' if align == "right" else ""
                    out.append(f"<td{cls}>{_inline_markdown(cell)}</td>")
                out.append("</tr>")
            out.append("</tbody></table></div>")
            continue

        list_match = re.match(r"^(\s*)([-*+])\s+(.*)$", line)
        ordered_match = re.match(r"^(\s*)(\d+)\.\s+(.*)$", line)
        if list_match or ordered_match:
            ordered = ordered_match is not None
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>")
            while i < len(lines):
                if ordered:
                    match = re.match(r"^\s*\d+\.\s+(.*)$", lines[i])
                else:
                    match = re.match(r"^\s*[-*+]\s+(.*)$", lines[i])
                if not match:
                    break
                out.append(f"<li>{_inline_markdown(match.group(1))}</li>")
                i += 1
            out.append(f"</{tag}>")
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]).strip())
                i += 1
            out.append(
                "<blockquote><p>" + " ".join(_inline_markdown(item) for item in quote_lines) + "</p></blockquote>"
            )
            continue

        paragraph_lines = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (
                not nxt
                or re.match(r"^#{1,6}\s", nxt)
                or nxt.startswith("```")
                or nxt.startswith(">")
                or re.match(r"^\s*[-*+]\s+", lines[i])
                or re.match(r"^\s*\d+\.\s+", lines[i])
                or ("|" in lines[i] and i + 1 < len(lines) and is_table_separator(lines[i + 1]))
            ):
                break
            paragraph_lines.append(nxt)
            i += 1
        out.append("<p>" + _inline_markdown(" ".join(paragraph_lines)) + "</p>")
    return "\n".join(out)


def _portfolio_from_exported(data: dict[str, Any]) -> Portfolio:
    funds: list[Fund] = []
    for item in data.get("funds", []):
        shares = item.get("shares")
        amount = item.get("amount")
        funds.append(
            Fund(
                code=str(item["code"]),
                name=str(item.get("name", item["code"])),
                category=str(item.get("category", "")),
                target_weight=float(item["target_weight"]),
                shares=float(shares) if shares is not None else None,
                amount=float(amount) if amount is not None else None,
            )
        )
    return Portfolio(
        name=str(data.get("name", "模型组合")),
        funds=funds,
        base_currency=str(data.get("base_currency", "CNY")),
    )


def build_site_data() -> dict[str, Any]:
    portfolio = load_portfolio(ROOT / "data" / "sample_portfolio.json")
    sample_nav = load_nav_csv(ROOT / "data" / "sample_nav.csv")
    universe_nav = load_nav_csv(ROOT / "data" / "fund_universe_nav.csv")
    library = load_model_library(ROOT / "data" / "model_portfolios.json")
    fund_pool = load_fund_pool(ROOT / "data" / "fund_pool.json")
    screen_result = run_default_screening(rule=str(fund_pool.get("rule") or "index_strict"))
    base_data = build_dashboard_data(portfolio, sample_nav, 0.02, 0.0)
    try:
        evolution = build_evolution_summary(ROOT / "evolution_demo")
    except Exception as exc:  # 静态构建不应因进化产物缺失/损坏而整体失败
        evolution = {"error": str(exc)}

    static_data = dict(base_data)
    static_data["model_portfolios"] = {
        "models": library.get("models", []),
        "disclaimer": library.get("disclaimer", ""),
        "placeholder_note": library.get("placeholder_note", ""),
    }
    static_data["screening"] = screen_result
    static_data["evolution"] = evolution
    static_data["valuation"] = evaluate_valuation()
    static_data["hithink_market"] = load_market_snapshot()
    static_data["hithink_nav"] = load_nav_snapshot()
    static_data["hithink_valuation"] = load_valuation_snapshot()
    static_data["data_sources"] = build_data_sources()
    static_data["preference_note"] = PREFERENCE_NOTE
    static_data["conditional_note"] = CONDITIONAL_NOTE
    static_data["dividend_fund"] = build_dividend_fund_payload()
    try:
        cycle_analysis = build_cycle_analysis(library=library, nav_path=ROOT / "data" / "fund_universe_nav_10y.csv")
    except Exception as exc:
        cycle_analysis = {"error": str(exc)}

    model_dashboards: dict[str, Any] = {}
    for model in library.get("models", []):
        model_id = str(model["id"])
        for suffix, pool_data in (("sample", None), ("pool", fund_pool)):
            key = f"{model_id}:{suffix}"
            try:
                exported = export_model_portfolio(
                    model_id,
                    nav_data=None if pool_data is not None else sample_nav,
                    catalog_portfolio=None if pool_data is not None else portfolio,
                    pool_data=pool_data,
                    library=library,
                )
                model_portfolio = _portfolio_from_exported(exported)
                dashboard = build_dashboard_data(
                    model_portfolio,
                    universe_nav if pool_data is not None else sample_nav,
                    0.02,
                    0.0,
                )
                dashboard["model"] = {
                    "id": model_id,
                    "name": model.get("name", model_id),
                    "target_annual_return": model.get("target_annual_return"),
                    "risk_level": model.get("risk_level"),
                    "used_pool": pool_data is not None,
                    "exported_portfolio": exported,
                }
                model_dashboards[key] = dashboard
            except Exception as exc:  # 保证单模型失败不拖垮静态构建
                model_dashboards[key] = {"error": str(exc)}
    return {
        "portfolio": portfolio,
        "sample_nav": sample_nav,
        "universe_nav": universe_nav,
        "library": library,
        "fund_pool": fund_pool,
        "screen_result": screen_result,
        "base_data": base_data,
        "static_data": static_data,
        "model_dashboards": model_dashboards,
        "evolution": evolution,
        "cycle_analysis": cycle_analysis,
    }


def _format_pct(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value) * 100:.2f}%"
    except (TypeError, ValueError):
        return "-"


def build_index_html(bundle: dict[str, Any]) -> str:
    library = bundle["library"]
    screen_result = bundle["screen_result"]
    fund_pool = bundle["fund_pool"]
    base = bundle["base_data"]
    meta = base["portfolio"]
    total_value = base["allocation"]["total_value"]
    models = library.get("models", [])
    pass_funds = screen_result.get("pass", [])
    rejected = screen_result.get("rejected", [])
    # RSI 摘要（来自 evolution_demo 真实产物的结构化汇总）
    evolution = bundle.get("evolution") or {}
    evo_overview = evolution.get("overview") or {}
    evo_run = evolution.get("run") or {}
    evo_lessons = evolution.get("lessons") or {}
    evo_versions = evolution.get("versions") or []
    rsi_version = evo_overview.get("production_version") or "-"
    rsi_events_count = evo_overview.get("events", 0)
    rsi_decisions = evo_overview.get("decisions", 0)
    rsi_outcomes = evo_overview.get("outcomes", 0)
    rsi_rejected = evo_overview.get("candidates_rejected", 0)
    current_evo_version = next((v for v in evo_versions if v.get("is_current")), {})
    current_holdout = ((current_evo_version.get("metrics") or {}).get("holdout") or {})
    current_validation = ((current_evo_version.get("metrics") or {}).get("validation") or {})
    models_rows = []
    for model in models:
        weights = model.get("effective_index_category_weights") or model.get("index_category_weights", {})
        cat_items = [f"{cat} {_format_pct(weights.get(cat, 0))}" for cat in INDEX_CATEGORIES if float(weights.get(cat, 0) or 0) > 0]
        cond_lines = model.get("conditional_display") or []
        cond_text = "；".join(cond_lines) if cond_lines else "无（不配置创业板/科创50条件卫星）"
        sub = model.get("effective_sub_allocation") or model.get("sub_allocation") or {}
        cf = model.get("current_forecast") or {}
        bt = cf.get("backtest_10y") or {}
        target = model.get("target_annual_return")
        target_cell = f"目标档位 {float(target):g}%（命名/目标，非承诺）"
        if cf:
            forecast_cell = (
                f"中位 {_format_pct(cf.get('annualized_p50'))}，"
                f"p5~p95 {_format_pct(cf.get('annualized_p5'))}~{_format_pct(cf.get('annualized_p95'))}"
            )
            prob_cell = (
                f"P(≥{float(target):g}%) {_format_pct(cf.get('prob_target'))}<br>"
                f"10 年末低于本金 {_format_pct(cf.get('prob_below_principal'))}"
            )
            backtest_cell = (
                f"年化 {_format_pct(bt.get('annualized_return'))}，"
                f"波动 {_format_pct(bt.get('annualized_volatility'))}，"
                f"最大回撤 {_format_pct(bt.get('max_drawdown'))}"
                + (f"<br><span class=\"muted\">{html.escape(str(bt.get('start')))}~{html.escape(str(bt.get('end')))}</span>" if bt.get('start') else "")
            )
            summary_cell = str(cf.get("summary_text") or "")
        else:
            forecast_cell = str(model.get("expected_annual_return"))
            prob_cell = "-"
            backtest_cell = "-"
            summary_cell = "目标档位只是命名/目标而非承诺。"
        models_rows.append(
            "<tr>"
            f"<td><strong>{html.escape(str(model.get('id')))}</strong></td>"
            f"<td>{html.escape(str(model.get('name')))}</td>"
            f"<td>{html.escape(str(model.get('risk_level')))}</td>"
            f"<td>{html.escape(target_cell)}</td>"
            f"<td>{html.escape(forecast_cell)}</td>"
            f"<td>{html.escape(prob_cell)}</td>"
            f"<td>{html.escape(backtest_cell)}</td>"
            f"<td class=\"small\">{html.escape(summary_cell)}</td>"
            f"<td>{html.escape(str(model.get('horizon')))}</td>"
            f"<td>{html.escape(' / '.join(cat_items))}</td>"
            f"<td>{html.escape(' / '.join(f'{k} {_format_pct(v)}' for k, v in sub.items() if float(v) > 1e-12))}</td>"
            f"<td>{html.escape(cond_text)}</td>"
            "</tr>"
        )
    pool_rows = []
    for category in INDEX_CATEGORIES:
        group = screen_result.get("categories", {}).get(category, {})
        selected = group.get("selected", [])
        rejected_group = group.get("rejected", [])
        selected_text = "、".join(
            f"{item.get('fund_code')} {item.get('name')}" for item in selected
        ) or "无"
        pool_rows.append(
            "<tr>"
            f"<td>{html.escape(category)}</td>"
            f"<td>{html.escape(selected_text)}</td>"
            f"<td class=\"num\">{len(selected)}</td>"
            f"<td class=\"num\">{len(rejected_group)}</td>"
            "</tr>"
        )
    valuation_meta = evaluate_valuation()
    valuation_rows = "".join(
        "<tr>"
        f"<td>{html.escape(str(info.get('index_name')))}（{html.escape(str(code))}）</td>"
        f"<td>{html.escape(str(info.get('label')))}</td>"
        f"<td class=\"num\">{html.escape(str(info.get('pe')) if info.get('pe') is not None else 'N/A')}</td>"
        f"<td class=\"num\">{html.escape(str(info.get('pb')) if info.get('pb') is not None else 'N/A')}</td>"
        f"<td class=\"num\">{html.escape(_format_pct(info.get('percentile')) if info.get('percentile') is not None else 'N/A')}</td>"
        f"<td class=\"num\">{html.escape(_format_pct(info.get('threshold')))}</td>"
        f"<td>{html.escape(str(info.get('fallback_category') or '不适用/仅展示'))}</td>"
        f"<td class=\"small\">{html.escape(str(info.get('as_of') or '-'))}</td>"
        "</tr>"
        for code, info in (valuation_meta.get("indices") or {}).items()
    )
    real_rows = "".join(
        "<tr>"
        f"<td><strong>{html.escape(str(row.get('asset')))}</strong></td>"
        f"<td class=\"num\">{html.escape(str(row.get('annualized_return')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('annualized_volatility')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('max_drawdown')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('return_2026')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('sharpe')))}</td>"
        "</tr>"
        for row in REAL_DATA_ROWS
    )
    try:
        cycle_section = render_cycle_section_html(bundle.get("cycle_analysis") or {})
    except Exception:
        cycle_section = ""
    dividend_section = render_dividend_fund_section_html()
    hithink_section = render_hithink_section_html(
        (bundle.get("static_data") or {}).get("hithink_market"),
        (bundle.get("static_data") or {}).get("hithink_valuation"),
        (bundle.get("static_data") or {}).get("data_sources"),
        nav_snapshot=(bundle.get("static_data") or {}).get("hithink_nav"),
    )
    body = f"""
<main class="site-wrap">
  <section class="site-hero">
    <h1>纯指数基金组合研究 · 自我进化（RSI）</h1>
    <p>本地优先、纯 Python 3.10 标准库、离线可复现的指数基金资产配置、指数基金池筛选与可审计自我进化研究工具。</p>
    <div class="badge-row">
      <span class="badge">数据截至 2026-12-31（2027 视角）</span>
      <span class="badge">仅被动指数基金 / ETF / 指数联接 / QDII 指数 / 债券指数 / 货币指数</span>
      <span class="badge">真实指数基金数据 · 天天基金/东方财富</span>
    </div>
    <div class="hero-actions">
      <a class="btn" href="dashboard.html">进入仪表盘 →</a>
      <a class="btn ghost" href="dashboard.html#evolution-section">查看自我进化面板 →</a>
      <a class="btn ghost" href="forecast.html">打开前瞻预测 →</a>
    </div>
    <div class="cards">
      <div class="card">
        <h3>📊 纯指数基金仪表盘</h3>
        <p>内联真实指数基金数据的静态交互页：底部 Tab 切换总览、趋势、持仓、相关性、再平衡与更多研究（预测/筛选/进化）；包含组合配置、5 套指数模型与净值走势。</p>
        <a class="btn" href="dashboard.html">打开静态仪表盘 →</a>
      </div>
      <div class="card">
        <h3>🔮 前瞻预测 / 情景与概率（1/3/5/10 年）</h3>
        <p>2027-01-01 前瞻视角：透明收益 building blocks + 真实估值分位均值回归（仅红利/创业板/科创50；美股不纳入）、10 年真实 NAV 协方差、Student-t 肥尾蒙特卡洛与 bull/base/bear 三情景、6%/8%/10% 达标概率、10 年终值分布与估值三情景敏感性。</p>
        <a class="btn" href="forecast.html">打开前瞻预测 →</a>
      </div>
      <div class="card">
        <h3>🧬 自我进化（RSI）面板</h3>
        <p>直接查看 evolution_demo/ 的真实产物：适应度曲线、版本演进、被拒候选、Meta-evolution 与 lessons 证据门控。</p>
        <a class="btn" href="dashboard.html#evolution-section">查看自我进化面板 →</a>
      </div>
      <div class="card">
        <h3>📚 RSI 自我进化调研</h3>
        <p>Recursive Self-Improvement 文献与项目调研：EvoStock、ATLAS、Evolver、ARSI 等，以及基金组合场景的升级方案。</p>
        <a class="btn ghost" href="rsi-research.html">阅读 RSI 调研 →</a>
      </div>
      <div class="card">
        <h3>📚 竞品与项目调研</h3>
        <p>GitHub 上基金组合、基金筛选、资产配置与再平衡相关项目的调研与差异化分析。</p>
        <a class="btn ghost" href="research.html">阅读调研报告 →</a>
      </div>
      <div class="card">
        <h3>💻 GitHub 仓库</h3>
        <p>源码、CLI、单元测试、设计文档与演示账本；全部使用 Python 标准库，无需安装第三方依赖。</p>
        <a class="btn ghost" href="https://github.com/DaPenggg/fund-investment" target="_blank" rel="noopener">访问 GitHub ↗</a>
      </div>
    </div>
  </section>

  <div class="stats">
    <div class="stat"><span>示例组合</span><strong>{html.escape(str(meta.get("name", "-")))}</strong><span>截至 {html.escape(str(meta.get("as_of", "-")))}</span></div>
    <div class="stat"><span>示例组合当前总市值</span><strong>{float(total_value):,.2f} CNY</strong></div>
    <div class="stat"><span>纯指数模型组合</span><strong>{len(models)} 套</strong><span>6% / 8% / 10%</span></div>
    <div class="stat"><span>指数基金池</span><strong>{len(bundle["screen_result"].get("pass", []))} 通过 / {len(rejected)} 被拒</strong><span>共 {len(bundle["screen_result"].get("pass", [])) + len(rejected)} 只真实指数基金</span></div>
    <div class="stat"><span>RSI 当前生产版本</span><strong>{html.escape(str(rsi_version))}</strong><span>{html.escape(str(rsi_events_count))} 条审计事件 · {html.escape(str(evo_run.get("generations", "-")))} 代进化</span></div>
  </div>

  <div class="note">数据说明与免责声明：{html.escape(DATA_AS_OF_NOTE)} 页面为静态演示，实时交互（再平衡刷新、筛选切换、报告下载）请在本地运行 <code>python3 -m fund_portfolio serve</code>。</div>

  <h2 class="section-title">纯指数基金模型组合（6% / 8% / 10%）</h2>
  <div class="table-wrap">
    <table>
      <thead><tr><th>ID</th><th>名称</th><th>风险</th><th>目标档位（命名/非承诺）</th><th>当前估值下 10 年预期（中位，p5~p95）</th><th>P(≥目标档位) / 10 年末低于本金</th><th>10 年真实回测（年化 / 波动 / 最大回撤）</th><th>目标档位说明</th><th>建议持有</th><th>有效类别权重</th><th>有效子类参考</th><th>条件仓位状态</th></tr></thead>
      <tbody>{''.join(models_rows)}</tbody>
    </table>
  </div>
  <p class="doc-footer">全部模型只使用被动指数基金/ETF/指数联接/QDII 指数/债券指数/货币或同业存单指数，不配置主动管理型基金。模型名中的 6%/8%/10% 只是<b>目标档位/命名而非承诺</b>；当前估值下 10 年预期由 10 年前瞻预测（4000 次，seed=42；仅红利/创业板/科创50 纳入估值均值回归，美股不纳入）与 10 年真实回测自动生成/校验，历史回测不代表未来，不构成投资建议。</p>

  <h2 class="section-title">用户偏好、条件卫星、真实估值与黄金 5% 避险卫星</h2>
  <div class="card">
    <p>{html.escape(PREFERENCE_NOTE)}</p>
    <p>{html.escape(CONDITIONAL_NOTE)}</p>
    <p class="doc-footer">当前指数估值快照：{html.escape(str(valuation_meta.get("as_of") or "-"))} · {html.escape(str(valuation_meta.get("source") or "-"))}<br>{html.escape(str(valuation_meta.get("percentile_convention") or ""))}<br>数据源状态：同花顺 MCP（hithink-finance-fund ETF 行情/净值 + hithink-finance-a-share 个股估值样例 + hithink-finance-meta 代码消歧）+ 蛋卷 API（指数估值分位）+ 天天基金（历史净值）；指数估值来自蛋卷API，同花顺 a-share 端点仅个股估值样例，不用于指数分位。</p>
    <div class="note">真实估值数据核实：上证红利 000015 综合分位 84.3%、中证红利 000922 76.2%、红利低波 H30269 72.7%，均处于高估区间（≥70%）；10 年预测已计入估值均值回归拖累，新增资金可分批/降低红利追高比例，等待回归（不擅自改 5 套模型目标权重）。红利默认标的 021550.OF 跟踪的 <strong>930955.CSI 红利低波100</strong> 与 H30269 不是同一指数：其 PE 9.36 / PB 0.79 / 股息率 4.90%（中证指数官方 factsheet，as_of 2026-11-30），历史分位 pending_data（蛋卷无覆盖、不编造），<strong>不把 H30269 的 72.7% 分位当成 930955 的</strong>。创业板指 399006 综合分位 9.1% 低估→条件卫星已触发 10%；科创50 000688 综合分位 43.6% 中性→未触发 5% 转入货币。美股 NDX 46.7%、SP500 52.3%（中性）仅作信息展示与风险提示，不纳入机械估值均值回归（included_in_mean_reversion=false），base/mean_reversion/undervalued 三情景下美股预期收益一致。黄金 518880 无 PE/PB，仅作 10a/10c 各 5% 小仓位避险卫星，不编造估值。</div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>指数</th><th>状态</th><th class="num">PE</th><th class="num">PB</th><th class="num">综合分位</th><th class="num">阈值</th><th>fallback/说明</th><th>as_of</th></tr></thead>
        <tbody>{valuation_rows}</tbody>
      </table>
    </div>
    <h3 style="margin-top:18px">真实数据回测结论（历史不代表未来）</h3>
    <p>{html.escape(REAL_DATA_CONCLUSION)}</p>
    <p class="doc-footer">{html.escape(REAL_DATA_NOTE)}</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>标的</th><th class="num">年化收益</th><th class="num">年化波动</th><th class="num">最大回撤</th><th class="num">2026 年</th><th class="num">夏普</th></tr></thead>
        <tbody>{real_rows}</tbody>
      </table>
    </div>
  </div>

  {hithink_section}
  {dividend_section}

  <h2 class="section-title">10 年周期视角（2016-01 ~ 2026-12 真实复权净值）</h2>
  {cycle_section}

  <h2 class="section-title">指数基金池（{html.escape(str(bundle["fund_pool"].get("rule", "index_strict")))}，截至 {html.escape(str(bundle["fund_pool"].get("as_of", "-")))}）</h2>
  <div class="table-wrap">
    <table>
      <thead><tr><th>指数类别</th><th>通过基金（真实数据）</th><th class="num">通过数</th><th class="num">被拒数</th></tr></thead>
      <tbody>{''.join(pool_rows)}</tbody>
    </table>
  </div>
  <p class="doc-footer">指数基金池只筛选被动指数基金；被拒原因（成立不足、规模、费率、跟踪误差、折溢价等）可在静态仪表盘的「选基 / 指数基金池」区块查看。真实数据来源：天天基金/东方财富 · 截至 2026-12-31 · 仅研究演示，不构成投资建议；历史业绩不代表未来。</p>

  <h2 class="section-title">自我进化（RSI）真实产物摘要</h2>
  <div class="card">
    <p>以下数据来自仓库 <code>evolution_demo/</code>（真实数据 2022-01-04 ~ 2026-12-31，天天基金/东方财富；回测/模拟推演，不代表未来收益，不构成投资建议）：</p>
    <div class="stats">
      <div class="stat"><span>生产版本</span><strong>{html.escape(str(rsi_version))}</strong><span>父版本 {html.escape(str(evo_overview.get("parent_version", "-")))} · {html.escape(str(evo_overview.get("source", "-")))}</span></div>
      <div class="stat"><span>事件账本</span><strong>{html.escape(str(rsi_events_count))} 条</strong><span>哈希链校验 {"通过" if evo_overview.get("hash_chain_valid") else "未通过"} · 决策 {html.escape(str(rsi_decisions))} / outcomes {html.escape(str(rsi_outcomes))}</span></div>
      <div class="stat"><span>进化代数</span><strong>{html.escape(str(evo_run.get("generations", "-")))} 代</strong><span>seed={html.escape(str(evo_run.get("seed", "-")))} · population={html.escape(str(evo_run.get("population", "-")))}</span></div>
      <div class="stat"><span>经验门控</span><strong>approved {html.escape(str(evo_lessons.get("approved_count", 0)))} / quarantined {html.escape(str(evo_lessons.get("quarantined_count", 0)))}</strong><span>共 {html.escape(str(evo_lessons.get("total", 0)))} 条 lesson 候选</span></div>
      <div class="stat"><span>留出集夏普</span><strong>{html.escape(str(current_holdout.get("sharpe", "-")))}</strong><span>验证集夏普 {html.escape(str(current_validation.get("sharpe", "-")))} · 被拒候选 {html.escape(str(rsi_rejected))} 条</span></div>
    </div>
    <p>变更摘要：<code>{html.escape(str(evo_overview.get("change_summary", "-")))}</code>。如实说明：本次真实数据运行生产版本为 {html.escape(str(rsi_version))}，gates 对被拒候选保持拒绝；当前验证集夏普 {html.escape(str(current_validation.get("sharpe", "-")))}、留出集夏普 {html.escape(str(current_holdout.get("sharpe", "-")))}。回测/模拟推演不代表未来收益，不构成投资建议，这也正是证据门控与不夸大预测的体现。</p>
    <p><a class="btn" href="dashboard.html#evolution-section">打开仪表盘自我进化面板 →</a> <a class="btn ghost" href="https://github.com/DaPenggg/fund-investment/blob/main/evolution_demo/evolution_report.md" target="_blank" rel="noopener">查看完整进化报告 ↗</a></p>
  </div>

  <h2 class="section-title">本地运行</h2>
  <div class="card">
    <p>本地交互服务与静态站点构建：</p>
    <pre><code>python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765
python3 scripts/build_pages.py --out site_dist
python3 -m unittest discover -s tests -v</code></pre>
    <p>真实数据来自天天基金/东方财富，截至 2026-12-31；仅研究演示，不构成投资建议；历史业绩不代表未来。</p>
  </div>
</main>
"""
    return _html_page("基金投资研究 · 纯指数基金组合与 RSI 自我进化", body, "index.html")


def build_doc_page(markdown_path: Path, title: str, active: str, extra_note: str = "", extra_html: str = "") -> str:
    markdown_text = markdown_path.read_text(encoding="utf-8")
    body_html = markdown_to_html(markdown_text)
    note_html = f'<div class="note">{html.escape(extra_note)}</div>' if extra_note else ""
    valuation_meta = evaluate_valuation()
    valuation_rows = "".join(
        "<tr>"
        f"<td>{html.escape(str(info.get('index_name')))}（{html.escape(str(code))}）</td>"
        f"<td>{html.escape(str(info.get('label')))}</td>"
        f"<td class=\"num\">{html.escape(_format_pct(info.get('percentile')) if info.get('percentile') is not None else 'N/A')}</td>"
        f"<td class=\"num\">{html.escape(_format_pct(info.get('threshold')))}</td>"
        f"<td>{html.escape(str(info.get('fallback_category') or '货币指数'))}</td>"
        "</tr>"
        for code, info in (valuation_meta.get("indices") or {}).items()
    )
    real_rows = "".join(
        "<tr>"
        f"<td><strong>{html.escape(str(row.get('asset')))}</strong></td>"
        f"<td class=\"num\">{html.escape(str(row.get('annualized_return')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('annualized_volatility')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('max_drawdown')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('return_2026')))}</td>"
        f"<td class=\"num\">{html.escape(str(row.get('sharpe')))}</td>"
        "</tr>"
        for row in REAL_DATA_ROWS
    )
    body = f"""
<main class="site-wrap">
  <div class="note">数据说明与免责声明：{html.escape(DATA_AS_OF_NOTE)}</div>
  {note_html}
  <article class="doc">{body_html}</article>
  {extra_html}
  <p class="doc-footer">来源：{html.escape(str(markdown_path.relative_to(ROOT)))} · 静态站点由 scripts/build_pages.py 从仓库文档生成；仅用于研究学习，不构成投资建议。</p>
</main>
"""
    return _html_page(title, body, active)


def build_static_site(out_dir: Path) -> dict[str, Any]:
    out_path = out_dir.resolve()
    if out_path.exists():
        if out_path == ROOT or out_path == Path("/"):
            raise ValueError(f"拒绝清空危险输出目录: {out_path}")
        shutil.rmtree(out_path)
    out_path.mkdir(parents=True, exist_ok=True)
    bundle = build_site_data()
    cycle_analysis = bundle.get("cycle_analysis") or {}
    try:
        cycle_section = render_cycle_section_html(cycle_analysis)
    except Exception:
        cycle_section = ""

    dashboard_html = render_dashboard_html(
        bundle["static_data"],
        static_mode=True,
        model_dashboards=bundle["model_dashboards"],
    )
    # 为静态仪表盘注入统一站点导航
    dashboard_html = dashboard_html.replace(
        "</head>", f"<style>{SITE_NAV_CSS}</style>\n</head>", 1
    )
    dashboard_html = dashboard_html.replace(
        '<div class="page">', site_nav("dashboard.html") + '\n<div class="page">', 1
    )
    if cycle_section:
        dashboard_html = dashboard_html.replace(
            '<section class="card" id="evolution-section"',
            cycle_section.replace('<section class="card" id="cycle-section">', '<section class="card" id="cycle-section">')
            + '\n  <section class="card" id="evolution-section"',
            1,
        )
    (out_path / "dashboard.html").write_text(dashboard_html, encoding="utf-8")
    (out_path / "index.html").write_text(build_index_html(bundle), encoding="utf-8")
    forecast_payload = build_forecast_payload(
        years=[1, 3, 5, 10], runs=4000, seed=42, cycle_analysis=cycle_analysis
    )
    forecast_html, forecast_json = write_forecast_pages(out_path, payload=forecast_payload)
    doc_hithink_section = render_hithink_section_html(
        bundle["static_data"].get("hithink_market"),
        bundle["static_data"].get("hithink_valuation"),
        bundle["static_data"].get("data_sources"),
        nav_snapshot=bundle["static_data"].get("hithink_nav"),
    )
    (out_path / "research.html").write_text(
        render_research_page(
            markdown_text=(ROOT / "docs" / "research.md").read_text(encoding="utf-8"),
            data_note=DATA_AS_OF_NOTE,
            cycle_section=cycle_section,
            cycle_analysis=bundle.get("cycle_analysis") if isinstance(bundle.get("cycle_analysis"), dict) else None,
            hithink_section=doc_hithink_section,
            dividend_section=render_dividend_fund_section_html(),
            forecast_note="前瞻预测 1/3/5/10 年、估值均值回归三情景（仅红利/创业板/科创50；美股不纳入均值回归）与 10 年周期数据见 forecast.html；模型与估值规则见 docs/fund-selection.md、docs/forward-looking.md。",
        ),
        encoding="utf-8",
    )
    (out_path / "rsi-research.html").write_text(
        render_rsi_research_page(
            markdown_text=(ROOT / "docs" / "rsi-research.md").read_text(encoding="utf-8"),
            architecture_markdown=(ROOT / "docs" / "rsi-architecture.md").read_text(encoding="utf-8"),
            data_note=DATA_AS_OF_NOTE,
            hithink_section=doc_hithink_section,
            extra_note="本页为 RSI（Recursive Self-Improvement）调研文档，非技术指标 RSI；示例数据与实现详见仓库 evolution/evolution_demo。",
            evolution=bundle.get("evolution") if isinstance(bundle.get("evolution"), dict) else {},
        ),
        encoding="utf-8",
    )
    (out_path / ".nojekyll").write_text("", encoding="utf-8")
    files = {
        name: (out_path / name).stat().st_size
        for name in (
            "index.html", "dashboard.html", "forecast.html", "forecast.json",
            "research.html", "rsi-research.html", ".nojekyll",
        )
    }
    return {
        "out_dir": str(out_path),
        "files": files,
        "data_as_of": bundle["base_data"]["portfolio"].get("as_of"),
        "models": len(bundle["library"].get("models", [])),
        "screening_pass": len(bundle["screen_result"].get("pass", [])),
        "screening_rejected": len(bundle["screen_result"].get("rejected", [])),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建基金投资研究 GitHub Pages 静态站点")
    parser.add_argument(
        "--out",
        default="site_dist",
        help="输出目录，默认 site_dist（可用 absolute 或相对仓库路径）",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    summary = build_static_site(out_dir)
    print(f"静态站点已构建: {summary['out_dir']}")
    print(
        f"数据截至: {summary['data_as_of']} | 模型: {summary['models']} 套 | "
        f"指数基金池通过/被拒: {summary['screening_pass']}/{summary['screening_rejected']}"
    )
    for name, size in summary["files"].items():
        print(f"  - {name}: {size:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
