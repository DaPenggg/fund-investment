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

from fund_portfolio.action_guide import render_action_guide_section
from fund_portfolio.categories import INDEX_CATEGORIES
from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.dividend_fund import render_dividend_fund_section_html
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
from fund_portfolio.integration_sections import render_index_tools_section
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
from fund_portfolio.site_ui import (
    DESIGN_TOKENS_CSS,
    FAVICON_LINK,
    SITE_BASE_CSS,
    THEME_EARLY_SCRIPT,
    prob_bars_html,
    range_chart_html,
    THEME_TOGGLE_SCRIPT,
    page_toc,
    site_footer,
    site_nav as shared_site_nav,
)
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.valuation import evaluate_valuation
from fund_portfolio.web import build_dashboard_data

DATA_AS_OF_NOTE = (
    "真实数据来源：天天基金/东方财富（10 年复权净值与元数据，截至 2026-12-31/30）"
    " + 蛋卷基金公开 API（指数 PE/PB/历史分位，截至 2026-12-31/30）"
    " + 同花顺 MCP（hithink-finance-fund：19 只 ETF 行情/最新净值与真实资料/净值/分红/区间收益/回撤；"
    "hithink-finance-a-share：A 股个股估值样例；hithink-finance-meta：代码消歧；a-share 端点不支持指数估值分位，指数估值仍用蛋卷）；"
    "仅研究演示，不构成投资建议；历史业绩不代表未来。"
)

SITE_PAGE_CSS = """
/* 首页与文档页专用微调 */
.section-block { margin-top: 28px; }
.section-block > .section-title:first-child { margin-top: 0; }
.index-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
.hero-meta {
  display: flex; flex-wrap: wrap; gap: 8px 18px; margin-top: 14px;
  color: var(--muted); font-size: 12px;
}
.hero-meta span { display: inline-flex; align-items: center; gap: 6px; }
.hero-meta i { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); display: inline-block; }
.rsi-overview { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 14px 0; }
.rsi-tile { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; min-width: 0; }
.rsi-tile span { display: block; color: var(--muted); font-size: 11.5px; }
.rsi-tile strong { display: block; font-size: 18px; font-variant-numeric: tabular-nums; margin: 2px 0; }
.rsi-tile small { color: var(--muted); font-size: 11px; line-height: 1.5; display: block; }
.doc-lead { color: var(--muted); font-size: 13px; margin: 0 0 12px; }
.note code { background: color-mix(in srgb, var(--warn) 12%, var(--surface)); color: inherit; }
.doc .table-wrap + .table-wrap { margin-top: 12px; }
.overview-model-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin: 12px 0 14px; }
.overview-model { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 13px 14px; min-width: 0; }
.overview-model h4 { font-size: 13.5px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 4px; }
.overview-model-meta { color: var(--muted); font-size: 11.5px; margin-bottom: 8px; }
.overview-stack { display: flex; height: 12px; border-radius: 6px; overflow: hidden; background: var(--surface-3); margin: 8px 0 6px; }
.overview-stack i { display: block; height: 100%; min-width: 0; }
.overview-cats { display: flex; flex-wrap: wrap; gap: 4px 10px; color: var(--muted); font-size: 10.5px; margin-bottom: 8px; }
.overview-cats span { display: inline-flex; align-items: center; gap: 4px; }
.overview-cats b { display: inline-block; width: 8px; height: 8px; border-radius: 2px; }
.overview-model .range-row { grid-template-columns: 58px minmax(0, 1fr) 54px; gap: 6px; }
.overview-model .range-axis { grid-template-columns: 58px minmax(0, 1fr) 54px; gap: 6px; }
.overview-model .range-label, .overview-model .prob-label { font-size: 10.5px; }
.overview-model .prob-row { grid-template-columns: 72px minmax(0, 1fr) 42px; gap: 6px; }
.overview-model .range-value, .overview-model .prob-value { font-size: 11px; }
.overview-model .chart-legend { display: none; }
.pref-short { margin: 0 0 10px; color: var(--text-2); font-size: 13px; }
@media (max-width: 720px) {
  .stats { grid-template-columns: 1fr 1fr; }
  .site-hero .hero-actions .btn { width: 100%; }
  .feature-grid { grid-template-columns: 1fr; }
}
"""
SITE_CSS = DESIGN_TOKENS_CSS + SITE_BASE_CSS + SITE_PAGE_CSS
SITE_NAV_CSS = ""


def site_nav(active: str) -> str:
    return shared_site_nav(active)


def _html_page(title: str, body: str, active: str, *, extra_css: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0d6e68">
<meta name="color-scheme" content="light dark">
<title>{html.escape(title)}</title>
{FAVICON_LINK}
{THEME_EARLY_SCRIPT}
<style>{SITE_CSS}{extra_css}</style>
</head>
<body class="site-body">
<a class="skip-link" href="#main-content">跳到主要内容</a>
{site_nav(active)}
<div id="main-content">
{body}
</div>
{site_footer("基金投资研究 · GitHub Pages 静态站点 · 纯 Python 标准库离线构建")}
{THEME_TOGGLE_SCRIPT}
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


def _heading_slug(text: str) -> str:
    plain = re.sub(r"[`*_\[\]()#]", "", text).strip()
    slug = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", plain).strip("-").lower()
    return slug[:80]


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
            raw_heading = heading.group(2).strip()
            heading_id = _heading_slug(raw_heading)
            if level in (2, 3) and heading_id:
                out.append(
                    f'<h{level} id="{html.escape(heading_id)}">'
                    f"{_inline_markdown(raw_heading)}</h{level}>"
                )
            else:
                out.append(f"<h{level}>{_inline_markdown(raw_heading)}</h{level}>")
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


_MODEL_CAT_COLORS = ["#b45309", "#be185d", "#7c3aed", "#0369a1", "#0d6e68", "#64748b"]


def _render_models_overview_html(models: list[dict[str, Any]]) -> str:
    cards: list[str] = []
    for model in models:
        weights = model.get("effective_index_category_weights") or model.get("index_category_weights", {}) or {}
        segments = []
        cat_items = []
        for idx, cat in enumerate(INDEX_CATEGORIES):
            try:
                weight = max(0.0, min(1.0, float(weights.get(cat, 0) or 0)))
            except (TypeError, ValueError):
                weight = 0.0
            if weight <= 1e-12:
                continue
            color = _MODEL_CAT_COLORS[idx % len(_MODEL_CAT_COLORS)]
            segments.append(
                f'<i style="width:{weight * 100:.2f}%;background:{color}" title="{html.escape(cat)} {_format_pct(weight)}"></i>'
            )
            cat_items.append(
                f'<span><b style="background:{color}"></b>{html.escape(cat)} {_format_pct(weight)}</span>'
            )
        cf = model.get("current_forecast") or {}
        target = model.get("target_annual_return")
        try:
            target_num = float(target)
            if abs(target_num) > 1:
                target_num = target_num / 100.0
        except (TypeError, ValueError):
            target_num = None
        viz = ""
        try:
            p5 = float(cf.get("annualized_p5"))
            p50 = float(cf.get("annualized_p50"))
            p95 = float(cf.get("annualized_p95"))
            refs = [p5, p50, p95, 0.0]
            if target_num is not None:
                refs.append(target_num)
            span = max(refs) - min(refs) or 0.05
            lo = min(refs) - span * 0.08
            hi = max(refs) + span * 0.08
            ticks = [f"{v * 100:.1f}%" for v in (lo, lo + (hi - lo) / 2, hi)]
            viz += range_chart_html(
                [{
                    "label": "10年区间",
                    "p5": p5,
                    "p50": p50,
                    "p95": p95,
                    "target": target_num,
                    "value_text": _format_pct(p50),
                }],
                lo=lo,
                hi=hi,
                aria_label=f"{model.get('id')} 10 年年化区间",
                ticks=ticks,
                legend=False,
            )
            prob = float(cf.get("prob_target"))
            viz += prob_bars_html(
                [{
                    "label": "P(≥目标)",
                    "value": prob,
                    "text": f"{prob * 100:.1f}%" if prob is not None else "-",
                    "tone": "positive" if prob >= 0.5 else "",
                }],
                aria_label=f"{model.get('id')} 达标概率",
                legend=False,
            )
            viz += '<div class="chart-legend" style="display:flex"><span><i class="legend-swatch band"></i>p5~p95</span><span><i class="legend-swatch median"></i>中位</span><span><i class="legend-swatch target"></i>目标档位</span></div>'
        except (TypeError, ValueError):
            viz = f'<p class="overview-model-meta">当前估值 10 年预期：{html.escape(str(model.get("expected_annual_return", "-")))}</p>'
        cards.append(
            f'<article class="overview-model" id="model-card-{html.escape(str(model.get("id", "")))}">'
            f'<h4>{html.escape(str(model.get("id", "")))} {html.escape(str(model.get("name", "")))}'
            f'<span class="badge">{html.escape(str(model.get("risk_level", "")))}</span></h4>'
            f'<div class="overview-model-meta">目标档位 {html.escape(str(target))}%（命名/非承诺） · 建议持有 {html.escape(str(model.get("horizon", "-")))}</div>'
            f'<div class="overview-stack" role="img" aria-label="{html.escape(str(model.get("id", "")))} 类别权重堆叠图">{"".join(segments)}</div>'
            f'<div class="overview-cats">{"".join(cat_items)}</div>'
            f'{viz}'
            '</article>'
        )
    return '<div class="overview-model-grid">' + "".join(cards) + "</div>"


def build_index_html(bundle: dict[str, Any]) -> str:
    library = bundle["library"]
    screen_result = bundle["screen_result"]
    fund_pool = bundle["fund_pool"]
    base = bundle["base_data"]
    meta = base["portfolio"]
    total_value = base["allocation"]["total_value"]
    models = library.get("models", [])
    models_overview = _render_models_overview_html(models)
    action_guide_html = render_action_guide_section(
        models,
        (bundle.get("static_data") or {}).get("hithink_valuation") if isinstance(bundle.get("static_data"), dict) else None,
        link_rebalance="dashboard.html#rebalance",
        link_evolution="dashboard.html#evolution-section",
        link_forecast="forecast.html",
        link_models="#models-section",
        link_holdings="dashboard.html#holdings",
        model_link_prefix="#model-card-",
    )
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
    valuation_source = re.sub(
        r"另新增\s*930955.*?不混用。",
        "",
        str(valuation_meta.get("source") or "-"),
    )
    valuation_convention = re.sub(
        r"另新增\s*930955.*?不混用。",
        "",
        str(valuation_meta.get("percentile_convention") or ""),
    )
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
        if str(code) != "930955"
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
        cycle_section = render_cycle_section_html(
            bundle.get("cycle_analysis") or {}, exclude_codes=("021550.OF",)
        )
    except Exception:
        cycle_section = ""
    hithink_section = render_hithink_section_html(
        (bundle.get("static_data") or {}).get("hithink_market"),
        (bundle.get("static_data") or {}).get("hithink_valuation"),
        (bundle.get("static_data") or {}).get("data_sources"),
        nav_snapshot=(bundle.get("static_data") or {}).get("hithink_nav"),
        exclude_codes=("930955",),
    )
    try:
        tools_section = render_index_tools_section()
    except Exception as exc:  # 新模块摘要失败不拖垮整站
        tools_section = f'<div class="note">新模块入口暂不可用（{html.escape(type(exc).__name__)}）</div>'
    body = f"""
<main class="site-wrap" id="index-main">
  <section class="site-hero">
    <div class="eyebrow">Index Fund Research Terminal</div>
    <h1>纯指数基金组合研究 · 自我进化（RSI）</h1>
    <p>本地优先、纯 Python 3.10 标准库、离线可复现的指数基金资产配置、指数基金池筛选与可审计自我进化研究工具。</p>
    <div class="badge-row">
      <span class="badge">数据截至 2026-12-31（2027 视角）</span>
      <span class="badge">仅被动指数基金 / ETF / 指数联接 / QDII 指数 / 债券指数 / 货币指数</span>
      <span class="badge">真实指数基金数据 · 天天基金/东方财富</span>
      <span class="badge">离线可渲染 · 无外网 CDN 依赖</span>
    </div>
    <div class="hero-meta">
      <span><i></i>5 套纯指数模型组合</span>
      <span><i></i>1/3/5/10 年前瞻预测与三情景</span>
      <span><i></i>自我进化（RSI）证据门控</span>
    </div>
    <div class="hero-actions">
      <a class="btn" href="dashboard.html">进入仪表盘 →</a>
      <a class="btn ghost" href="dashboard.html#evolution-section">查看自我进化面板 →</a>
      <a class="btn ghost" href="forecast.html">打开前瞻预测 →</a>
      <a class="btn ghost" href="#action-guide-section">3 步开始：我现在该做什么 →</a>
      <a class="btn ghost" href="dashboard.html#holdings">我的持仓（本机 / 浏览器私有）→</a>
      <a class="btn ghost" href="#tools-section">新模块入口（质量 / 复盘 / 导入 / 穿透 / 规则）→</a>
    </div>
  </section>

  {action_guide_html}
  {tools_section}

  <div class="feature-grid">
    <article class="feature-card">
      <h3><span class="feature-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><path d="M4 19V9m5 10V5m5 14v-7m5 7V8" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg></span>纯指数基金仪表盘</h3>
      <p>内联真实指数基金数据的静态交互页：3 步行动指南 + 我的持仓录入/评估/再平衡建议 + 底部 Tab 切换总览、趋势、持仓、相关性、再平衡与更多研究（预测/筛选/进化）。</p>
      <a class="btn" href="dashboard.html">打开静态仪表盘 →</a>
    </article>
    <article class="feature-card">
      <h3><span class="feature-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><path d="M3 17l5-6 4 3 6-8 3 3" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/><path d="M3 21h18" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" opacity=".5"/></svg></span>前瞻预测 / 情景与概率（1/3/5/10 年）</h3>
      <p>2027-01-01 前瞻视角：透明收益 building blocks + 真实估值分位均值回归（仅红利/创业板/科创50；美股不纳入）、10 年真实 NAV 协方差、Student-t 肥尾蒙特卡洛与 bull/base/bear 三情景、6%/8%/10% 达标概率、10 年终值分布与估值三情景敏感性。</p>
      <a class="btn" href="forecast.html">打开前瞻预测 →</a>
    </article>
    <article class="feature-card">
      <h3><span class="feature-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><path d="M7 3h10a2 2 0 0 1 2 2v14l-7-4-7 4V5a2 2 0 0 1 2-2Z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"/></svg></span>自我进化（RSI）面板</h3>
      <p>直接查看 evolution_demo/ 的真实产物：适应度曲线、版本演进、被拒候选、Meta-evolution 与 lessons 证据门控。</p>
      <a class="btn" href="dashboard.html#evolution-section">查看自我进化面板 →</a>
    </article>
    <article class="feature-card">
      <h3><span class="feature-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 0 4 22V5.5Z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"/><path d="M8 7h8M8 11h6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg></span>RSI 自我进化调研</h3>
      <p>Recursive Self-Improvement 文献与项目调研：EvoStock、ATLAS、Evolver、ARSI 等，以及基金组合场景的升级方案。</p>
      <a class="btn ghost" href="rsi-research.html">阅读 RSI 调研 →</a>
    </article>
    <article class="feature-card">
      <h3><span class="feature-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><path d="M5 4h11l3 3v13H5z" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"/><path d="M8 11h8M8 15h6M8 7h4" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg></span>竞品与项目调研</h3>
      <p>GitHub 上基金组合、基金筛选、资产配置与再平衡相关项目的调研与差异化分析。</p>
      <a class="btn ghost" href="research.html">阅读调研报告 →</a>
    </article>
    <article class="feature-card">
      <h3><span class="feature-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><path d="M9 19c-4 1.5-4-2.5-6-3m12 6v-3.5a3 3 0 0 0-.9-2.3c3-.3 6.1-1.5 6.1-6.5a4.8 4.8 0 0 0-1.3-3.3 4.4 4.4 0 0 0-.1-3.3s-1.1-.3-3.5 1.3a12 12 0 0 0-6.4 0C6.5 2.6 5.4 2.9 5.4 2.9a4.4 4.4 0 0 0-.1 3.3A4.8 4.8 0 0 0 4 9.5c0 5 3.1 6.2 6.1 6.5a3 3 0 0 0-.9 2.3V22" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg></span>GitHub 仓库</h3>
      <p>源码、CLI、单元测试、设计文档与演示账本；全部使用 Python 标准库，无需安装第三方依赖。</p>
      <a class="btn ghost" href="https://github.com/DaPenggg/fund-investment" target="_blank" rel="noopener">访问 GitHub ↗</a>
    </article>
  </div>
  {page_toc([("action-guide-section", "3 步开始"), ("tools-section", "新工具入口"), ("models-section", "模型组合"), ("preference-section", "偏好与估值"), ("hithink-market-section", "指数估值与分红"), ("cycle-section", "10 年周期"), ("pool-section", "指数基金池"), ("evolution-summary", "RSI 摘要"), ("local-run", "本地运行")])}


  <div class="stats">
    <div class="stat"><span>示例组合</span><strong>{html.escape(str(meta.get("name", "-")))}</strong><span>截至 {html.escape(str(meta.get("as_of", "-")))}</span></div>
    <div class="stat"><span>示例组合当前总市值</span><strong>{float(total_value):,.2f} CNY</strong></div>
    <div class="stat"><span>纯指数模型组合</span><strong>{len(models)} 套</strong><span>6% / 8% / 10%</span></div>
    <div class="stat"><span>指数基金池</span><strong>{len(bundle["screen_result"].get("pass", []))} 通过 / {len(rejected)} 被拒</strong><span>共 {len(bundle["screen_result"].get("pass", [])) + len(rejected)} 只真实指数基金</span></div>
    <div class="stat"><span>RSI 当前生产版本</span><strong>{html.escape(str(rsi_version))}</strong><span>{html.escape(str(rsi_events_count))} 条审计事件 · {html.escape(str(evo_run.get("generations", "-")))} 代进化</span></div>
  </div>

  <div class="note"><strong>数据说明：</strong>真实数据来自天天基金/东方财富、蛋卷基金指数估值 API 与同花顺 MCP，截至 2026-12-31（2027 视角）；仅研究演示，不构成投资建议。完整来源与免责声明见下方折叠说明。</div>
  <details class="more-details"><summary>查看完整数据来源与免责声明</summary><div class="note">数据说明与免责声明：{html.escape(DATA_AS_OF_NOTE)} 页面为静态演示，实时交互（再平衡刷新、筛选切换、报告下载）请在本地运行 <code>python3 -m fund_portfolio serve</code>。</div></details>

  <h2 class="section-title" id="models-section">纯指数基金模型组合（6% / 8% / 10%）</h2>
  <div class="read-guide"><strong>怎么读：</strong>堆叠条=类别权重；区间条=10 年 p5~p95、竖线=中位、橙线=目标档位；下方进度条=P(≥目标)。<span class="conclusion-tag">结论：目标档位是命名非承诺，中位更接近现实预期</span></div>
  {models_overview}
  <details class="more-details">
    <summary>查看 5 套模型完整数据表（目标档位 / 10 年预期 / 回测 / 权重 / 条件仓位）</summary>
    <div class="table-wrap">
      <table>
        <thead><tr><th>ID</th><th>名称</th><th>风险</th><th>目标档位（命名/非承诺）</th><th>当前估值下 10 年预期（中位，p5~p95）</th><th>P(≥目标档位) / 10 年末低于本金</th><th>10 年真实回测（年化 / 波动 / 最大回撤）</th><th>目标档位说明</th><th>建议持有</th><th>有效类别权重</th><th>有效子类参考</th><th>条件仓位状态</th></tr></thead>
        <tbody>{''.join(models_rows)}</tbody>
      </table>
    </div>
  </details>
  <details class="more-details">
    <summary>查看模型口径与免责声明</summary>
    <p class="doc-footer">全部模型只使用被动指数基金/ETF/指数联接/QDII 指数/债券指数/货币或同业存单指数，不配置主动管理型基金。模型名中的 6%/8%/10% 只是<b>目标档位/命名而非承诺</b>；当前估值下 10 年预期由 10 年前瞻预测（4000 次，seed=42；仅红利/创业板/科创50 纳入估值均值回归，美股不纳入）与 10 年真实回测自动生成/校验，历史回测不代表未来，不构成投资建议。</p>
  </details>

  <h2 class="section-title" id="preference-section">用户偏好、条件卫星、真实估值与黄金 5% 避险卫星</h2>
  <div class="card">
    <div class="read-guide"><strong>怎么读：</strong>柱长=年化收益绝对值；短窗口历史不代表未来，黄金仅 10a/10c 各 5% 避险卫星。<span class="conclusion-tag">结论：红利+美股+债券/货币是数据支持核心</span></div>
    <p class="pref-short"><strong>核心结论：</strong>红利当前整体高估（上证红利 84.3% / 中证红利 76.2% / 红利低波 H30269 72.7% 分位）；创业板指 9.1% 低估已触发条件卫星 10%，科创50 43.6% 中性未触发（5% 转入货币）；黄金 518880 仅 10a/10c 各 5% 避险卫星。</p>
    <details class="more-details">
      <summary>查看用户偏好范围、条件卫星规则与数据源状态</summary>
      <p>{html.escape(PREFERENCE_NOTE)}</p>
      <p>{html.escape(CONDITIONAL_NOTE)}</p>
      <p class="doc-footer">当前指数估值快照：{html.escape(str(valuation_meta.get("as_of") or "-"))} · {html.escape(valuation_source)}<br>{html.escape(valuation_convention)}<br>数据源状态：同花顺 MCP（hithink-finance-fund ETF 行情/净值 + hithink-finance-a-share 个股估值样例 + hithink-finance-meta 代码消歧）+ 蛋卷 API（指数估值分位）+ 天天基金（历史净值）；指数估值来自蛋卷API，同花顺 a-share 端点仅个股估值样例，不用于指数分位。</p>
      <div class="note">真实估值数据核实：上证红利 000015 综合分位 84.3%、中证红利 000922 76.2%、红利低波 H30269 72.7%，均处于高估区间（≥70%）；10 年预测已计入估值均值回归拖累，新增资金可分批/降低红利追高比例，等待回归（不擅自改 5 套模型目标权重）。创业板指 399006 综合分位 9.1% 低估→条件卫星已触发 10%；科创50 000688 综合分位 43.6% 中性→未触发 5% 转入货币。美股 NDX 46.7%、SP500 52.3%（中性）仅作信息展示与风险提示，不纳入机械估值均值回归（included_in_mean_reversion=false），base/mean_reversion/undervalued 三情景下美股预期收益一致。黄金 518880 无 PE/PB，仅作 10a/10c 各 5% 小仓位避险卫星，不编造估值。</div>
    </details>
    <details class="more-details">
      <summary>查看指数估值快照明细表（PE/PB/分位/阈值）</summary>
      <div class="table-wrap">
        <table>
          <thead><tr><th>指数</th><th>状态</th><th class="num">PE</th><th class="num">PB</th><th class="num">综合分位</th><th class="num">阈值</th><th>fallback/说明</th><th>as_of</th></tr></thead>
          <tbody>{valuation_rows}</tbody>
        </table>
      </div>
    </details>
    <h3 style="margin-top:18px">真实数据回测结论（历史不代表未来）</h3>
    <details class="more-details">
      <summary>查看真实数据回测结论与指标表（历史不代表未来）</summary>
      <p>{html.escape(REAL_DATA_CONCLUSION)}</p>
      <p class="doc-footer">{html.escape(REAL_DATA_NOTE)}</p>
      <div class="table-wrap">
        <table>
          <thead><tr><th>标的</th><th class="num">年化收益</th><th class="num">年化波动</th><th class="num">最大回撤</th><th class="num">2026 年</th><th class="num">夏普</th></tr></thead>
          <tbody>{real_rows}</tbody>
        </table>
      </div>
    </details>
  </div>

  {hithink_section}

  <h2 class="section-title">10 年周期视角（2016-01 ~ 2026-12 真实复权净值）</h2>
  <div class="read-guide"><strong>怎么读：</strong>表内对比单指数/模型的长窗口（2016 起）与 2022–2026 短窗口，短窗口顺风不代表未来。<span class="conclusion-tag">结论：看长周期与短窗口差异，避免线性外推</span></div>
  {cycle_section}

  <div class="read-guide"><strong>怎么读：</strong>按指数类别看通过/被拒数量；被拒原因（成立不足/规模/费率/跟踪误差等）见折叠明细。<span class="conclusion-tag">结论：只筛选被动指数基金，不做主动基金</span></div>
  <h2 class="section-title" id="pool-section">指数基金池（{html.escape(str(bundle["fund_pool"].get("rule", "index_strict")))}，截至 {html.escape(str(bundle["fund_pool"].get("as_of", "-")))}）</h2>
  <details class="more-details">
    <summary>查看指数基金池明细表（{len(screen_result.get("pass", []))} 通过 / {len(rejected)} 被拒）</summary>
    <div class="table-wrap">
      <table>
        <thead><tr><th>指数类别</th><th>通过基金（真实数据）</th><th class="num">通过数</th><th class="num">被拒数</th></tr></thead>
        <tbody>{''.join(pool_rows)}</tbody>
      </table>
    </div>
  </details>
  <p class="doc-footer">指数基金池只筛选被动指数基金；被拒原因（成立不足、规模、费率、跟踪误差、折溢价等）可在静态仪表盘的「选基 / 指数基金池」区块查看。真实数据来源：天天基金/东方财富 · 截至 2026-12-31 · 仅研究演示，不构成投资建议；历史业绩不代表未来。</p>

  <h2 class="section-title" id="evolution-summary">自我进化（RSI）真实产物摘要</h2>
  <div class="read-guide"><strong>怎么读：</strong>先看 KPI（版本/账本/教训/留出夏普），再看如实说明与证据门控；回测/模拟推演不代表未来收益。<span class="conclusion-tag">结论：证据门控拒绝不合格候选</span></div>
  <div class="card">
    <p>以下数据来自仓库 <code>evolution_demo/</code>（真实数据 2022-01-04 ~ 2026-12-31，天天基金/东方财富；回测/模拟推演，不代表未来收益，不构成投资建议）：</p>
    <div class="stats">
      <div class="stat"><span>生产版本</span><strong>{html.escape(str(rsi_version))}</strong><span>父版本 {html.escape(str(evo_overview.get("parent_version", "-")))} · {html.escape(str(evo_overview.get("source", "-")))}</span></div>
      <div class="stat"><span>事件账本</span><strong>{html.escape(str(rsi_events_count))} 条</strong><span>哈希链校验 {"通过" if evo_overview.get("hash_chain_valid") else "未通过"} · 决策 {html.escape(str(rsi_decisions))} / outcomes {html.escape(str(rsi_outcomes))}</span></div>
      <div class="stat"><span>进化代数</span><strong>{html.escape(str(evo_run.get("generations", "-")))} 代</strong><span>seed={html.escape(str(evo_run.get("seed", "-")))} · population={html.escape(str(evo_run.get("population", "-")))}</span></div>
      <div class="stat"><span>经验门控</span><strong>approved {html.escape(str(evo_lessons.get("approved_count", 0)))} / quarantined {html.escape(str(evo_lessons.get("quarantined_count", 0)))}</strong><span>共 {html.escape(str(evo_lessons.get("total", 0)))} 条 lesson 候选</span></div>
      <div class="stat"><span>留出集夏普</span><strong>{html.escape(str(current_holdout.get("sharpe", "-")))}</strong><span>验证集夏普 {html.escape(str(current_validation.get("sharpe", "-")))} · 被拒候选 {html.escape(str(rsi_rejected))} 条</span></div>
    </div>
    <details class="more-details">
      <summary>查看变更摘要与如实说明（证据门控）</summary>
      <p>变更摘要：<code>{html.escape(str(evo_overview.get("change_summary", "-")))}</code>。如实说明：本次真实数据运行生产版本为 {html.escape(str(rsi_version))}，gates 对被拒候选保持拒绝；当前验证集夏普 {html.escape(str(current_validation.get("sharpe", "-")))}、留出集夏普 {html.escape(str(current_holdout.get("sharpe", "-")))}。回测/模拟推演不代表未来收益，不构成投资建议，这也正是证据门控与不夸大预测的体现。</p>
    </details>
    <p><a class="btn" href="dashboard.html#evolution-section">打开仪表盘自我进化面板 →</a> <a class="btn ghost" href="https://github.com/DaPenggg/fund-investment/blob/main/evolution_demo/evolution_report.md" target="_blank" rel="noopener">查看完整进化报告 ↗</a></p>
  </div>

  <h2 class="section-title" id="local-run">本地运行</h2>
  <div class="card">
    <p>本地交互服务与静态站点构建：</p>
    <pre><code>python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765
python3 scripts/build_pages.py --out site_dist
python3 -m unittest discover -s tests -v
python3 scripts/run_refresh_jobs.py --group quick --json
python3 -m fund_portfolio.data_quality --write --fail-on error
python3 -m fund_portfolio.lookthrough refresh
python3 -m fund_portfolio.rebalance_rules --demo</code></pre>
    <p>隐私边界：个人持仓只保存在本机私有文件或当前浏览器 localStorage，不上传、不进入仓库或静态页。真实数据来自天天基金/东方财富，截至 2026-12-31；仅研究演示，不构成投资建议；历史业绩不代表未来。</p>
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
    toc_items: list[tuple[str, str]] = []
    for line in markdown_text.splitlines():
        m = re.match(r"^##\s+(.*)$", line.strip())
        if m:
            label = re.sub(r"[`*_]", "", m.group(1)).strip()
            anchor = _heading_slug(m.group(1))
            if anchor:
                toc_items.append((anchor, label))
    toc_html = page_toc(toc_items[:10])
    body = f"""
<main class="site-wrap" id="doc-main">
  <div class="note">数据说明与免责声明：{html.escape(DATA_AS_OF_NOTE)}</div>
  {note_html}
  {toc_html}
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
        cycle_section_dashboard = render_cycle_section_html(
            cycle_analysis, exclude_codes=("021550.OF",)
        )
    except Exception:
        cycle_section = ""
        cycle_section_dashboard = ""

    dashboard_html = render_dashboard_html(
        bundle["static_data"],
        static_mode=True,
        model_dashboards=bundle["model_dashboards"],
    )
    # 为静态仪表盘注入统一站点导航（样式已在仪表盘内联设计系统）
    dashboard_html = dashboard_html.replace(
        '<div class="page" id="main-content">',
        site_nav("dashboard.html") + '\n<div class="page" id="main-content">',
        1,
    )
    if cycle_section_dashboard:
        dashboard_html = dashboard_html.replace(
            '<section class="card" id="evolution-section"',
            cycle_section_dashboard.replace('<section class="card" id="cycle-section">', '<section class="card" id="cycle-section">')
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
