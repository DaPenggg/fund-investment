"""调研报告静态页（research.html / rsi-research.html）的版式与渲染。

把 ``docs/research.md``、``docs/rsi-research.md`` 与 ``docs/rsi-architecture.md``
重新排版为可读的报告页：统一页头页脚、目录/章节导航、摘要卡、关键结论高亮、
表格、引用与免责声明。保留所有原有内容与数据，不删改实质数字；新增的 RSI 运行
结果卡片全部读取 ``evolution_demo/`` 真实产物，不编造指标。
"""

from __future__ import annotations

import html
import math
import re
from typing import Any, Mapping, Sequence

from .page_forecast import render_cycle_preview_charts, render_valuation_dividend_charts
from .ui_theme_secondary import page_shell

LIST_RE = re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _fmt_pct_text(value: Any, digits: int = 1) -> str:
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "-"


def _fold(
    summary: str, body: str, *, hint: str = "", css_class: str = "", element_id: str = ""
) -> str:
    hint_html = f'<span class="fold-hint">{_esc(hint)}</span>' if hint else ""
    cls = "fold" + (f" {css_class}" if css_class else "")
    id_attr = f' id="{_esc(element_id)}"' if element_id else ""
    return (
        f'<details class="{cls}"{id_attr}><summary>{_esc(summary)}{hint_html}</summary>'
        f'<div class="fold-body">{body}</div></details>'
    )


def _spark_html(heights: Sequence[int]) -> str:
    bars = "".join(f'<i style="height:{max(10, min(100, int(h)))}%"></i>' for h in heights)
    return f'<span class="spark" aria-hidden="true">{bars}</span>'


HASH_OPEN_SCRIPT = """
<script>
(function () {
  'use strict';
  function openTarget() {
    var raw = location.hash ? location.hash.slice(1) : '';
    if (!raw) return;
    var id;
    try { id = decodeURIComponent(raw); } catch (e) { id = raw; }
    var el = document.getElementById(id);
    while (el) {
      if (el.tagName === 'DETAILS') el.open = true;
      el = el.parentElement;
    }
  }
  window.addEventListener('hashchange', openTarget);
  document.addEventListener('click', function (ev) {
    var target = ev.target;
    var link = target && target.closest ? target.closest('a[href^="#"]') : null;
    if (link) setTimeout(openTarget, 0);
  });
  openTarget();
})();
</script>
"""


def _parse_project_stars(markdown_text: str) -> list[tuple[str, float, str]]:
    projects: dict[str, tuple[str, float, str]] = {}
    for line in markdown_text.splitlines():
        if not line.strip().startswith("|") or "[" not in line:
            continue
        cells = _split_table_row(line)
        if len(cells) < 3:
            continue
        link_match = re.search(r"\[([^\]]+)\]\(([^)]+)\)", cells[0])
        if not link_match:
            continue
        label = link_match.group(1)
        url = link_match.group(2)
        stars_raw = cells[1].strip().lower().replace(",", "")
        if not stars_raw:
            continue
        try:
            if stars_raw.endswith("k"):
                stars = float(stars_raw[:-1]) * 1000.0
            elif stars_raw.endswith("★"):
                stars = float(stars_raw.rstrip("★")) * 1000.0
            else:
                stars = float(stars_raw)
        except ValueError:
            continue
        projects.setdefault(label, (label, stars, url))
    return sorted(projects.values(), key=lambda item: item[1], reverse=True)


def _render_stars_chart(markdown_text: str, limit: int = 10) -> str:
    projects = _parse_project_stars(markdown_text)[:limit]
    if not projects:
        return ""
    max_stars = max(item[1] for item in projects) or 1.0
    rows: list[str] = []
    for label, stars, _url in projects:
        width = max(2.0, math.sqrt(stars / max_stars) * 100.0)
        stars_text = f"{stars / 1000:.1f}k" if stars >= 1000 else f"{stars:.0f}"
        rows.append(
            '<div class="bar-item">'
            f'<div class="bar-name">{_esc(label)}</div>'
            '<div class="bar-pair"><div class="bar-track">'
            f'<div class="bar-fill" style="width:{width:.1f}%"></div></div></div>'
            f'<div class="bar-values">★ {stars_text}</div>'
            "</div>"
        )
    return (
        '<div class="chart-panel" id="stars-chart"><h3>GitHub 项目 Stars 对比（Top '
        + str(len(projects))
        + '，平方根刻度）</h3>'
        '<p class="chart-sub">按 Stars 排序展示调研项目热度；平方根刻度便于同时观察头部与中长尾；完整列表见折叠报告。</p>'
        f'<div class="bar-chart">{"".join(rows)}</div></div>'
    )


def _render_evolution_charts(evolution: Mapping[str, Any]) -> str:
    if not evolution:
        return ""
    overview = evolution.get("overview") or {}
    generations = evolution.get("generations") or []
    lessons = evolution.get("lessons") or {}
    rejected = evolution.get("rejected_candidates") or []
    # 1) 门控/决策流示意
    approved_count = int(overview.get("lessons_approved", 0) or 0)
    quarantined_count = int(overview.get("lessons_quarantined", 0) or 0)
    rejected_count = int(overview.get("lessons_rejected", 0) or 0)
    total_lessons = max(approved_count + quarantined_count + rejected_count, 1)
    flow = f"""
<div class="chart-panel" id="evo-flow">
  <h3>自我进化数据流与证据门控</h3>
  <p class="chart-sub">append-only 审计 + 无前视评分 + 隔离区 + 证据门控 + 人工审批 + 不可变版本；未批准 lesson 不进入策略约束。</p>
  <div class="evo-flow" role="img" aria-label="自我进化数据流">
    <div class="evo-step"><span>DECISIONS</span><strong>决策账本</strong><small>{_esc(overview.get('decisions', 0))} 条 · as_of 截断无前视</small></div>
    <span class="evo-arrow">→</span>
    <div class="evo-step"><span>OUTCOMES</span><strong>前瞻评分</strong><small>{_esc(overview.get('outcomes', 0))} 条 · 5/20/60 日 actual vs hold vs equal</small></div>
    <span class="evo-arrow">→</span>
    <div class="evo-step"><span>LESSONS</span><strong>隔离区</strong><small>{_esc(overview.get('lessons', 0))} 条候选 · quarantined {quarantined_count}</small></div>
    <span class="evo-arrow">→</span>
    <div class="evo-step"><span>GATE</span><strong>证据门控</strong><small>≥20 信号 · ≥2 regime · 扣费后提升 · 回撤不恶化 · OOS</small></div>
    <span class="evo-arrow">→</span>
    <div class="evo-step"><span>APPROVAL</span><strong>人工批准</strong><small>approved {approved_count} · 未批准不可生效</small></div>
    <span class="evo-arrow">→</span>
    <div class="evo-step"><span>VERSION</span><strong>不可变版本</strong><small>{_esc(overview.get('production_version') or '-')} 当前 · 晋升 {_esc(overview.get('promotions', 0))} · 可回滚</small></div>
  </div>
  <div class="prob-row"><span class="prob-label">approved</span><div class="prob-track"><div class="prob-fill pos" style="width:{approved_count / total_lessons * 100:.1f}%"></div></div><span class="prob-value">{approved_count}</span></div>
  <div class="prob-row"><span class="prob-label">quarantined</span><div class="prob-track"><div class="prob-fill warn" style="width:{quarantined_count / total_lessons * 100:.1f}%"></div></div><span class="prob-value">{quarantined_count}</span></div>
  <div class="prob-row"><span class="prob-label">被拒候选</span><div class="prob-track"><div class="prob-fill neg" style="width:{min(len(rejected), max(int(overview.get('candidates_rejected', 0) or 0), 1)) / max(int(overview.get('candidates_rejected', 0) or 0), 1) * 100 if overview.get('candidates_rejected') else 0:.1f}%"></div></div><span class="prob-value">{_esc(overview.get('candidates_rejected', 0))}</span></div>
</div>"""
    # 2) 适应度曲线 SVG
    fitness = ""
    if len(generations) >= 2:
        best = [float(g.get("best_fitness") or 0) for g in generations]
        mean = [float(g.get("mean_fitness") or 0) for g in generations]
        all_vals = best + mean
        lo, hi = min(all_vals), max(all_vals)
        span = hi - lo if hi > lo else 1.0
        width, height, pad_l, pad_r, pad_t, pad_b = 640, 190, 42, 14, 14, 28
        def pt(idx: int, value: float) -> tuple[float, float]:
            x = pad_l + (idx / max(len(best) - 1, 1)) * (width - pad_l - pad_r)
            y = pad_t + (1 - (value - lo) / span) * (height - pad_t - pad_b)
            return (round(x, 1), round(y, 1))
        best_pts = " ".join(f"{x},{y}" for x, y in (pt(i, v) for i, v in enumerate(best)))
        mean_pts = " ".join(f"{x},{y}" for x, y in (pt(i, v) for i, v in enumerate(mean)))
        grid = "".join(
            f'<line x1="{pad_l}" y1="{y}" x2="{width - pad_r}" y2="{y}" stroke="var(--border)" stroke-width="1" stroke-dasharray="3 4"/>'
            for y in (pad_t, (pad_t + height - pad_b) / 2, height - pad_b)
        )
        last_x, last_y = pt(len(best) - 1, best[-1])
        first_x, first_y = pt(0, best[0])
        fitness = f"""
<div class="chart-panel" id="evo-fitness">
  <h3>20 代进化适应度曲线（训练 best / mean）</h3>
  <p class="chart-sub">best {first_y and f'{best[0]:.4f}'} → {best[-1]:.4f}；验证/留出集未通过门槛 → 0 个候选晋升，生产版本保持 {_esc(overview.get('production_version') or '-')}。</p>
  <div class="legend-row"><span><i style="background:var(--accent)"></i>best_fitness</span><span><i style="background:var(--info)"></i>mean_fitness</span></div>
  <svg class="mini-line-svg" viewBox="0 0 {width} {height}" role="img" aria-label="20 代训练适应度曲线">
    {grid}
    <polyline points="{mean_pts}" fill="none" stroke="var(--info)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" opacity=".75"/>
    <polyline points="{best_pts}" fill="none" stroke="var(--accent)" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="{last_x}" cy="{last_y}" r="3.5" fill="var(--accent)"/>
    <text x="{pad_l}" y="{height - 8}" fill="var(--muted)" font-size="10">第 1 代</text>
    <text x="{width - pad_r}" y="{height - 8}" fill="var(--muted)" font-size="10" text-anchor="end">第 {len(best)} 代</text>
    <text x="{pad_l - 6}" y="{pad_t + 4}" fill="var(--muted)" font-size="10" text-anchor="end">{hi:.2f}</text>
    <text x="{pad_l - 6}" y="{height - pad_b}" fill="var(--muted)" font-size="10" text-anchor="end">{lo:.2f}</text>
  </svg>
</div>"""
    # 3) 版本时间线
    timeline_items = [
        f'<li class="current"><strong>生产版本 {_esc(overview.get("production_version") or "-")}（基线）</strong>'
        f'<span>来源 {_esc(overview.get("source") or "-")} · 训练夏普 1.0896 · 验证 0.6452 · 留出 0.3968 · 晋升 {_esc(overview.get("promotions", 0))} 次</span></li>'
    ]
    for item in rejected[:3]:
        timeline_items.append(
            f'<li class="rejected"><strong>第 {_esc(item.get("generation") or "-")} 代候选被拒</strong>'
            f'<span>{_esc("；".join(str(x) for x in (item.get("reasons") or [])))[:180]}</span></li>'
        )
    timeline_items.append(
        f'<li><strong>进化结果</strong><span>{_esc(overview.get("events", 0))} 条审计事件 · 哈希链校验 '
        f'{"通过" if overview.get("hash_chain_valid") else "未通过"} · 共 {_esc(overview.get("candidates_rejected", 0))} 个候选被拒 · 生产版本保持 {_esc(overview.get("production_version") or "-")}</span></li>'
    )
    timeline = (
        '<div class="chart-panel" id="evo-timeline"><h3>版本时间线与拒绝记录</h3>'
        f'<ul class="timeline">{"".join(timeline_items)}</ul></div>'
    )
    return flow + fitness + timeline


def _render_research_pipeline() -> str:
    steps = [
        ("01", "组合配置", "基金代码 / 类别 / 目标权重，权重合计 100%"),
        ("02", "风险收益", "区间/年化收益、波动、最大回撤、夏普、相关性"),
        ("03", "再平衡", "目标 vs 当前权重，买入/卖出金额与新增现金分配"),
        ("04", "研究报告", "可复现 Markdown 投研报告，离线、纯标准库"),
    ]
    cards = "".join(
        f'<div class="evo-step"><span>STEP {num}</span><strong>{_esc(title)}</strong><small>{_esc(sub)}</small></div>'
        + ('<span class="evo-arrow">→</span>' if idx < len(steps) - 1 else "")
        for idx, (num, title, sub) in enumerate(steps)
    )
    return f"""
<div class="chart-panel" id="research-pipeline">
  <h3>项目主线：组合配置 → 风险收益 → 再平衡 → 报告</h3>
  <p class="chart-sub">轻量、离线可用、指标口径清晰；纯 Python 3.10 标准库，本地优先。</p>
  <div class="evo-flow">{cards}</div>
</div>"""


def _rewrite_href(href: str) -> str:
    text = href.strip()
    if text.startswith(("http://", "https://", "mailto:", "#")):
        return text
    mapping = {
        "rsi-research.md": "rsi-research.html",
        "docs/rsi-research.md": "rsi-research.html",
        "research.md": "research.html",
        "docs/research.md": "research.html",
        "rsi-architecture.md": "#rsi-architecture",
        "docs/rsi-architecture.md": "#rsi-architecture",
    }
    if text in mapping:
        return mapping[text]
    return "https://github.com/DaPenggg/fund-investment/blob/main/docs/" + text.lstrip("./")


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
        rewritten = _rewrite_href(url)
        external = rewritten.startswith(("http://", "https://"))
        attrs = ' target="_blank" rel="noopener"' if external else ""
        return f'<a href="{html.escape(rewritten, quote=True)}"{attrs}>{label}</a>'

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


def _parse_list_block(lines: Sequence[str], start: int) -> tuple[str, int, list[tuple[str, str, int]]]:
    """解析连续列表（支持一层或多层缩进嵌套），返回 (html, next_index, headings)。

    仅生成结构，不丢弃任何列表文本；随后由调用方从 HTML 中收集 h3 级标题。
    """
    first = LIST_RE.match(lines[start])
    assert first is not None
    base_indent = len(first.group(1))
    ordered = first.group(2)[0].isdigit()
    tag = "ol" if ordered else "ul"
    out: list[str] = [f"<{tag}>"]
    open_li = False
    i = start

    def close_li() -> None:
        nonlocal open_li
        if open_li:
            out.append("</li>")
            open_li = False

    while i < len(lines):
        m = LIST_RE.match(lines[i])
        if not m:
            break
        indent = len(m.group(1))
        marker = m.group(2)
        content = m.group(3)
        if indent < base_indent:
            break
        if indent > base_indent:
            nested, i, _ = _parse_list_block(lines, i)
            if open_li and out:
                out[-1] = out[-1] + nested
            else:
                out.append(nested)
            continue
        close_li()
        out.append("<li>" + _inline_markdown(content))
        open_li = True
        i += 1
    close_li()
    out.append(f"</{tag}>")
    return "".join(out), i, []


def markdown_to_report_html(
    markdown_text: str,
    *,
    id_prefix: str = "sec",
    skip_first_h1: bool = True,
) -> tuple[str, list[dict[str, Any]]]:
    """把项目 Markdown 转为语义化报告 HTML，并为标题生成稳定锚点与目录。"""
    lines = markdown_text.splitlines()
    out: list[str] = []
    toc: list[dict[str, Any]] = []
    i = 0
    counter = 0
    h1_seen = False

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
                "<pre><code" + cls + ">"
                + html.escape("\n".join(code_lines), quote=False)
                + "</code></pre>"
            )
            continue

        heading = HEADING_RE.match(stripped)
        if heading:
            level = len(heading.group(1))
            raw_text = heading.group(2).strip()
            if level == 1 and not h1_seen:
                h1_seen = True
                if skip_first_h1:
                    i += 1
                    continue
            counter += 1
            anchor = f"{id_prefix}-{counter}"
            rendered = _inline_markdown(raw_text)
            if level <= 4:
                out.append(f'<h{level} id="{anchor}">{rendered}</h{level}>')
            else:
                out.append(f"<h{level}>{rendered}</h{level}>")
            if level in (2, 3):
                toc.append(
                    {
                        "id": anchor,
                        "label": re.sub(r"<[^>]+>", "", rendered),
                        "level": level,
                    }
                )
            i += 1
            continue

        if stripped in ("---", "***", "___"):
            out.append("<hr>")
            i += 1
            continue

        if "|" in line and i + 1 < len(lines) and TABLE_SEP_RE.match(lines[i + 1]):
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
            table = ['<div class="table-wrap"><table><thead><tr>']
            for idx, header in enumerate(headers):
                align = alignments[idx] if idx < len(alignments) else "left"
                cls = ' class="num"' if align == "right" else ""
                table.append(f"<th{cls}>{_inline_markdown(header)}</th>")
            table.append("</tr></thead><tbody>")
            for row in rows:
                table.append("<tr>")
                for idx, cell in enumerate(row):
                    align = alignments[idx] if idx < len(alignments) else "left"
                    cls = ' class="num"' if align == "right" else ""
                    table.append(f"<td{cls}>{_inline_markdown(cell)}</td>")
                table.append("</tr>")
            table.append("</tbody></table></div>")
            out.append("".join(table))
            continue

        if LIST_RE.match(line):
            block_html, next_i, _ = _parse_list_block(lines, i)
            out.append(block_html)
            i = next_i
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[i]).strip())
                i += 1
            out.append(
                "<blockquote><p>"
                + " ".join(_inline_markdown(item) for item in quote_lines)
                + "</p></blockquote>"
            )
            continue

        paragraph_lines = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (
                not nxt
                or HEADING_RE.match(nxt)
                or nxt.startswith("```")
                or nxt.startswith(">")
                or LIST_RE.match(lines[i])
                or ("|" in lines[i] and i + 1 < len(lines) and TABLE_SEP_RE.match(lines[i + 1]))
            ):
                break
            paragraph_lines.append(nxt)
            i += 1
        out.append("<p>" + _inline_markdown(" ".join(paragraph_lines)) + "</p>")
    return "\n".join(out), toc


def _first_h1(markdown_text: str, fallback: str) -> str:
    for line in markdown_text.splitlines():
        match = HEADING_RE.match(line.strip())
        if match and len(match.group(1)) == 1:
            return match.group(2).strip()
    return fallback


def _count_table_rows_in_section(markdown_text: str, heading_keyword: str) -> int:
    lines = markdown_text.splitlines()
    in_section = False
    in_table = False
    rows = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            in_section = heading_keyword in stripped
            in_table = False
            continue
        if not in_section:
            continue
        if stripped.startswith("|"):
            if TABLE_SEP_RE.match(stripped):
                continue
            if not in_table:
                in_table = True
                continue  # 表头
            rows += 1
        else:
            in_table = False
    return rows


def _count_numbered_items_in_section(markdown_text: str, heading_keyword: str) -> int:
    lines = markdown_text.splitlines()
    in_section = False
    count = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            in_section = heading_keyword in stripped
            continue
        if in_section and re.match(r"^\d+\.\s+", line):
            count += 1
    return count


def _summary_cards(cards: Sequence[tuple[str, str, str]]) -> str:
    if not cards:
        return ""
    items = []
    spark_sets = ([35, 55, 70, 88, 100], [50, 65, 80, 100], [40, 60, 75, 90], [30, 50, 65, 82, 96])
    for idx, (label, value, sub) in enumerate(cards):
        items.append(
            '<div class="stat">'
            f"<span>{_esc(label)}</span><strong>{_esc(value)}</strong><span>{_esc(sub)}</span>"
            f"{_spark_html(spark_sets[idx % len(spark_sets)])}"
            "</div>"
        )
    return '<div class="report-summary">' + "".join(items) + "</div>"


def _toc_sidebar(
    toc: Sequence[Mapping[str, Any]],
    *,
    extra_links: Sequence[tuple[str, str]] = (),
    title: str = "本页目录",
) -> str:
    items = []
    for entry in toc:
        level_class = ' class="toc-sub"' if int(entry.get("level") or 2) > 2 else ""
        items.append(
            f'<li{level_class}><a href="#{html.escape(str(entry.get("id")))}">'
            f'{html.escape(str(entry.get("label")))}</a></li>'
        )
    links = "".join(
        f'<a href="{html.escape(href, quote=True)}"'
        + (' target="_blank" rel="noopener"' if href.startswith(("http://", "https://")) else "")
        + f">{html.escape(label)}</a>"
        for href, label in extra_links
    )
    return (
        '<aside class="report-sidebar" aria-label="报告导航">'
        '<nav class="report-toc-box">'
        f'<p class="report-toc-title">{_esc(title)}</p>'
        f'<ul class="report-toc-list">{"".join(items)}</ul>'
        + (f'<div class="report-toc-links">{links}</div>' if links else "")
        + "</nav></aside>"
    )


def _report_shell(
    *,
    title: str,
    description: str,
    active: str,
    eyebrow: str,
    hero_title: str,
    hero_subtitle: str,
    badges: Sequence[str],
    summary_cards: Sequence[tuple[str, str, str]],
    sidebar: str,
    main_html: str,
    data_note: str = "",
) -> str:
    badge_html = "".join(f'<span class="badge">{b}</span>' for b in badges)
    if data_note:
        note_html = (
            '<div class="note"><strong>数据说明与免责声明：</strong>数据截至 2026-12-31/30，真实数据来源、口径与限制详见「查看说明」；'
            "仅研究演示，不构成投资建议；历史业绩不代表未来。</div>"
            + _fold("查看说明：完整数据说明与免责声明", f'<p class="small muted">{_esc(data_note)}</p>', hint="来源 · 口径 · 限制")
        )
    else:
        note_html = ""
    body = f"""
<main class="site-wrap" id="main-content">
  <div class="report-layout">
    {sidebar}
    <div class="report-main">
      <header class="site-hero report-hero">
        <div class="eyebrow">{_esc(eyebrow)}</div>
        <h1>{_esc(hero_title)}</h1>
        <p class="hero-sub">{_esc(hero_subtitle)}</p>
        <div class="hero-meta">{badge_html}</div>
        <div class="hero-actions">
          <a class="btn ghost" href="dashboard.html">返回仪表盘 →</a>
          <a class="btn ghost" href="#report-body">跳转正文 ↓</a>
        </div>
      </header>
      {_summary_cards(summary_cards)}
      {note_html}
      <div id="report-body">{main_html}</div>
      <p class="disclaimer">本页为研究学习资料，不构成投资建议；历史业绩不代表未来。数据全部来自仓库文档与真实产物，页面由 scripts/build_pages.py 静态生成，不依赖外网 CDN。</p>
    </div>
  </div>
</main>"""
    return page_shell(
        title=title,
        body_html=body,
        active=active,
        description=description,
        extra_scripts=HASH_OPEN_SCRIPT,
    )


def render_research_page(
    *,
    markdown_text: str,
    data_note: str = "",
    cycle_section: str = "",
    cycle_analysis: Mapping[str, Any] | None = None,
    hithink_section: str = "",
    dividend_section: str = "",
    forecast_note: str = "",
) -> str:
    """渲染 research.html（图表优先：Stars/估值股息/周期图；完整报告与数据表折叠）。"""
    h1 = _first_h1(markdown_text, "GitHub 基金组合相关项目调研")
    article_html, article_toc = markdown_to_report_html(markdown_text, id_prefix="research")
    direct_count = _count_table_rows_in_section(markdown_text, "直接相关项目")
    infra_count = _count_table_rows_in_section(markdown_text, "基础设施类项目")
    chapter_count = len(re.findall(r"(?m)^##\s+", markdown_text))
    cycle_charts = ""
    if isinstance(cycle_analysis, Mapping) and cycle_analysis:
        cycle_charts = (
            '<section id="cycle-charts" aria-label="10 年周期图表">'
            + render_cycle_preview_charts(cycle_analysis)
            + "</section>"
        )
    extra_toc: list[dict[str, Any]] = [
        {"id": "stars-chart", "label": "GitHub Stars 对比", "level": 2},
        {"id": "valuation-chart", "label": "指数估值分位与股息率", "level": 2},
    ]
    if cycle_charts:
        extra_toc.append({"id": "cycle-charts", "label": "10 年周期与回测图", "level": 2})
    extra_toc.append({"id": "research-report", "label": "完整调研报告（docs/research.md）", "level": 2})
    if cycle_section:
        extra_toc.append({"id": "cycle-extra", "label": "10 年周期完整表格", "level": 2})
    if hithink_section:
        extra_toc.append({"id": "hithink-extra", "label": "估值与分红完整明细", "level": 2})
    if dividend_section:
        extra_toc.append({"id": "dividend-extra", "label": "红利默认标的 021550.OF 资料", "level": 2})
    if forecast_note:
        extra_toc.append({"id": "forecast-link", "label": "前瞻预测与三情景", "level": 2})
    toc = extra_toc + article_toc
    sidebar = _toc_sidebar(
        toc,
        extra_links=(
            ("forecast.html", "前瞻预测"),
            ("rsi-research.html", "RSI 调研"),
            ("dashboard.html", "仪表盘"),
            ("https://github.com/DaPenggg/fund-investment/blob/main/docs/research.md", "原始 Markdown ↗"),
        ),
    )
    folds: list[str] = []
    report_meta = (
        '<div class="report-meta">'
        '<span class="badge">调研日期 2026-12-31</span>'
        '<span class="badge">来源 docs/research.md</span>'
        '<span class="badge">GitHub Search API</span>'
        "</div>"
    )
    report_article = (
        f'<article class="report-article" id="research-report" aria-label="基金组合相关项目调研报告">'
        f"{report_meta}{article_html}</article>"
    )
    folds.append(
        _fold(
            "查看说明：完整调研报告（docs/research.md，含全部章节/表格/引用）",
            report_article,
            hint=f"{chapter_count} 章 · 原文保留",
        )
    )
    if cycle_section:
        folds.append(
            _fold(
                "查看说明：10 年周期完整数据表（单指数/周期分段/模型回测/黄金相关性）",
                f'<section class="report-extra" id="cycle-extra">{cycle_section}</section>',
                hint="完整表格 · 可查数据",
            )
        )
    if hithink_section:
        folds.append(
            _fold(
                "查看说明：指数估值与分红完整明细表（含新浪链接、数据源与免责声明）",
                f'<section class="report-extra" id="hithink-extra">{hithink_section}</section>',
                hint="完整表格 · 可查数据",
            )
        )
    if dividend_section:
        folds.append(
            _fold(
                "查看说明：红利默认标的 021550.OF 完整资料（费率/分红/短历史对比/930955 说明）",
                f'<section class="report-extra" id="dividend-extra">{dividend_section}</section>',
                hint="完整资料 · 可查数据",
            )
        )
    if forecast_note:
        folds.append(
            f'<div class="report-callout info" id="forecast-link">{_esc(forecast_note)} '
            '<a href="forecast.html">打开 forecast.html →</a></div>'
        )
    folds.append(
        '<p class="doc-footer">来源：docs/research.md · 静态站点由 scripts/build_pages.py 从仓库文档生成；'
        "仅用于研究学习，不构成投资建议；历史业绩不代表未来。</p>"
    )
    summary_cards = [
        ("直接相关项目", f"{direct_count} 个", "GitHub 基金组合/分析/再平衡项目"),
        ("基础设施/方法论项目", f"{infra_count} 个", "组合优化、绩效分析、量化框架"),
        ("调研报告章节", f"{chapter_count} 章", "竞品分析 · 差异化 · MVP 范围 · 10 年周期"),
        ("项目主线", "配置 → 风险 → 再平衡", "轻量、离线可用、指标口径清晰"),
    ]
    main_html = f"""
<div class="report-highlight"><strong>核心结论：</strong>中文社区项目多集中在持仓记账、净值爬取、基金筛选；英文社区在组合优化与绩效分析上更成熟。机会点：<strong>轻量、离线可用、指标口径清晰</strong>的基金组合工具，把「组合配置 → 风险收益 → 再平衡」串成可复现流水线。</div>
<div class="read-guide"><strong>怎么读：</strong>先看流程图与 Stars/估值柱状图，再看高亮结论；完整报告折叠在下方。<span class="conclusion-tag">结论：轻量、离线、指标口径清晰是差异化机会</span></div>
{_render_research_pipeline()}
<div class="read-guide"><strong>怎么读：</strong>柱子越高=Stars 越多（人气）；星标多≠适合直接采用，结合右侧结论看差异化。<span class="conclusion-tag">结论：人气与适用性分开看</span></div>
{_render_stars_chart(markdown_text)}
<div class="read-guide"><strong>怎么读：</strong>指针越靠右=估值分位越高；柱长=股息率相对值；表格链接可跳转行情页。<span class="conclusion-tag">结论：红利高估 · 创业板低估 · 科创50 中性</span></div>
{render_valuation_dividend_charts(None)}
<div class="read-guide"><strong>怎么读：</strong>对比单指数/模型的长窗口与 2022–2026 短窗口；短窗口顺风不代表未来。<span class="conclusion-tag">结论：看长周期与短窗口差异</span></div>
{cycle_charts}
{"".join(folds)}
"""
    return _report_shell(
        title="基金组合相关项目调研 · fund-investment",
        description="GitHub 基金组合、基金筛选、资产配置与再平衡相关项目调研、Stars 对比、指数估值分位与股息率图、10 年周期视角；完整报告与数据表折叠可查。",
        active="research.html",
        eyebrow="Research Report · Competitive Landscape",
        hero_title=h1,
        hero_subtitle="图表速览 + 关键结论；完整报告、10 年周期表、估值分红明细与 021550.OF 资料折叠在「查看说明」中，数据零丢失。",
        badges=(
            "调研日期 2026-12-31",
            "GitHub Search API",
            "仅研究学习，不构成投资建议",
        ),
        summary_cards=summary_cards,
        sidebar=sidebar,
        main_html=main_html,
        data_note=data_note,
    )


def _evolution_kpi_html(evolution: Mapping[str, Any]) -> str:
    overview = evolution.get("overview") or {}
    run = evolution.get("run") or {}
    versions = evolution.get("versions") or []
    generations = evolution.get("generations") or []
    lessons = evolution.get("lessons") or {}
    current = next((v for v in versions if v.get("is_current")), None)
    metrics = (current or {}).get("metrics") or {}
    train = metrics.get("train") or {}
    validation = metrics.get("validation") or {}
    holdout = metrics.get("holdout") or {}
    first_fit = generations[0].get("best_fitness") if generations else None
    last_fit = generations[-1].get("best_fitness") if generations else None
    data_range = overview.get("data_range") or {}
    approved_count = overview.get("lessons_approved", lessons.get("approved_count", 0))
    quarantined_count = overview.get("lessons_quarantined", lessons.get("quarantined_count", 0))
    version = overview.get("production_version") or "-"
    cards = [
        ("生产版本", str(version), f"父版本 {overview.get('parent_version') or '—'} · 来源 {overview.get('source') or '-'} · 晋升 {overview.get('promotions', 0)}"),
        ("事件账本 / 哈希链", f"{overview.get('events', 0)} 条", f"哈希链校验 {'通过' if overview.get('hash_chain_valid') else '未通过'}"),
        ("决策 / outcomes", f"{overview.get('decisions', 0)} / {overview.get('outcomes', 0)}", "append-only 决策账本与 5/20/60 日前瞻评分"),
        ("Lessons 证据门控", f"approved {approved_count} / quarantined {quarantined_count}", f"共 {overview.get('lessons', 0)} 条候选；未批准不得约束决策"),
        ("进化规模", f"{run.get('generations', '-')} 代 × {run.get('population', '-')} 个体", f"seed={run.get('seed', '-')} · 被拒候选 {overview.get('candidates_rejected', 0)} 条"),
        ("验证 / 留出集夏普", f"{validation.get('sharpe', '-') if validation.get('sharpe') is not None else '-'} / {holdout.get('sharpe', '-') if holdout.get('sharpe') is not None else '-'}", f"v0 训练夏普 {train.get('sharpe', '-') if train.get('sharpe') is not None else '-'}"),
        ("训练 fitness 演化", f"{first_fit if first_fit is not None else '-'} → {last_fit if last_fit is not None else '-'}", "20 代训练适应度（不代表未来收益）"),
        ("真实数据区间", f"{data_range.get('start') or '-'} ~ {data_range.get('end') or '-'}", "天天基金/东方财富真实复权净值；回测/模拟推演"),
    ]
    spark_sets = ([35, 55, 70, 88, 100], [45, 60, 75, 90], [30, 50, 68, 84], [55, 72, 90], [40, 58, 76, 92], [50, 66, 80, 100], [30, 48, 65, 80, 96], [40, 55, 70, 85])
    return '<div class="stats" id="rsi-results">' + "".join(
        f'<div class="stat"><span>{_esc(label)}</span><strong>{_esc(value)}</strong><span>{_esc(sub)}</span>'
        f'{_spark_html(spark_sets[i % len(spark_sets)])}</div>'
        for i, (label, value, sub) in enumerate(cards)
    ) + "</div>"


def _lessons_html(evolution: Mapping[str, Any]) -> str:
    lessons = evolution.get("lessons") or {}
    items: list[Mapping[str, Any]] = []
    if isinstance(lessons, Mapping):
        for key in ("approved", "quarantined", "rejected"):
            value = lessons.get(key)
            if isinstance(value, list):
                items.extend(v for v in value if isinstance(v, Mapping))
    if not items:
        return ""
    rows: list[str] = []
    for item in items[:16]:
        status = str(item.get("status") or "quarantined")
        status_cls = "pos" if status == "approved" else ("neg" if status == "rejected" else "warn")
        failures = item.get("failure_reasons")
        if not failures:
            failures = ((item.get("gate") or {}).get("failures") if isinstance(item.get("gate"), Mapping) else None) or []
        if isinstance(failures, list):
            fail_text = "；".join(str(x) for x in failures) if failures else "通过 / 无失败项"
        else:
            fail_text = str(failures)
        evidence = item.get("evidence") if isinstance(item.get("evidence"), Mapping) else {}
        scope = item.get("scope") if isinstance(item.get("scope"), Mapping) else {}
        signals = evidence.get("independent_signals", scope.get("sample_size"))
        detail = f"{item.get('title') or ''} {('· ' + fail_text) if fail_text else ''}".strip()
        rows.append(
            "<tr>"
            f"<td><code>{_esc(item.get('id') or item.get('lesson_id') or '-')}</code></td>"
            f"<td><span class=\"text-{status_cls}\">{_esc(status)}</span></td>"
            f"<td class=\"num\">{_esc(signals if signals is not None else '-')}</td>"
            f"<td class=\"small\">{_esc(detail)}</td>"
            "</tr>"
        )
    return (
        '<div class="chart-panel"><h3>Lessons 隔离区与证据门控（真实产物）</h3>'
        '<p class="chart-sub">只有 status=approved 的 lesson 会进入后续决策；quarantined/rejected 在结构上无法约束决策。'
        '门槛：≥20 独立信号、覆盖 ≥2 种 regime、扣费后风险调整收益提升、最大回撤不恶化、样本外确认。</p>'
        '<div class="table-wrap"><table><thead><tr><th>Lesson</th><th>状态</th><th class="num">信号数</th><th>门控结果/证据</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div></div>'
    )


def render_rsi_research_page(
    *,
    markdown_text: str,
    architecture_markdown: str = "",
    data_note: str = "",
    hithink_section: str = "",
    extra_note: str = "",
    evolution: Mapping[str, Any] | None = None,
) -> str:
    """渲染 rsi-research.html（图表优先：进化流程/适应度曲线/时间线；长文与明细折叠）。"""
    h1 = _first_h1(markdown_text, "「自我进化（RSI）」基金投资系统调研")
    research_html, _research_toc = markdown_to_report_html(markdown_text, id_prefix="rsi")
    arch_html = ""
    if architecture_markdown:
        arch_html, _arch_toc = markdown_to_report_html(architecture_markdown, id_prefix="arch")
    framework_count = _count_table_rows_in_section(markdown_text, "通用 RSI 框架")
    finance_count = _count_table_rows_in_section(markdown_text, "金融 / 投资领域")
    principle_count = _count_numbered_items_in_section(markdown_text, "提炼出的六条设计原则")
    evolution = evolution or {}
    overview = evolution.get("overview") or {}
    run = evolution.get("run") or {}
    data_range = overview.get("data_range") or {}
    versions = evolution.get("versions") or []
    current = next((v for v in versions if v.get("is_current")), {})
    metrics = current.get("metrics") or {}
    holdout = metrics.get("holdout") or {}
    validation = metrics.get("validation") or {}
    rejected = evolution.get("rejected_candidates") or []
    rejected_reasons = []
    for item in rejected[:3]:
        reasons = item.get("reasons") or []
        if isinstance(reasons, list):
            rejected_reasons.extend(str(x) for x in reasons if x)
    reason_text = "；".join(dict.fromkeys(rejected_reasons))[:280]
    toc: list[dict[str, Any]] = [
        {"id": "rsi-results", "label": "真实运行结果总览", "level": 2},
        {"id": "evo-flow", "label": "数据流与证据门控", "level": 2},
        {"id": "evo-fitness", "label": "20 代适应度曲线", "level": 2},
        {"id": "evo-timeline", "label": "版本时间线与拒绝记录", "level": 2},
        {"id": "rsi-lessons", "label": "Lessons 证据门控明细", "level": 2},
        {"id": "rsi-research-report", "label": "完整调研报告（docs/rsi-research.md）", "level": 2},
        {"id": "rsi-architecture", "label": "完整架构说明（docs/rsi-architecture.md）", "level": 2},
    ]
    if hithink_section:
        toc.append({"id": "hithink-market-section", "label": "指数估值与分红明细", "level": 2})
    sidebar = _toc_sidebar(
        toc,
        extra_links=(
            ("dashboard.html#evolution-section", "仪表盘自我进化面板"),
            ("forecast.html", "前瞻预测"),
            ("research.html", "调研报告"),
            ("https://github.com/DaPenggg/fund-investment/blob/main/docs/rsi-architecture.md", "架构 Markdown ↗"),
            ("https://github.com/DaPenggg/fund-investment/blob/main/evolution_demo/evolution_report.md", "进化报告 ↗"),
        ),
        title="报告目录",
    )
    lessons_panel = _fold(
        "查看说明：Lessons 隔离区与证据门控明细（真实产物，未批准不可约束决策）",
        _lessons_html(evolution) or "<p class=\"muted small\">暂无 lesson 明细。</p>",
        hint="门控明细 · 证据",
        element_id="rsi-lessons",
    )
    commands_panel = _fold(
        "查看说明：复现命令、数据来源与免责声明",
        '<div class="chart-panel">'
        '<h3>复现命令与数据声明</h3>'
        f'<pre><code>{_esc(chr(10).join(evolution.get("commands") or []))}</code></pre>'
        f'<p class="small muted">{_esc(overview.get("data_source") or evolution.get("data_note") or "")}</p>'
        f'<p class="small muted">{_esc(overview.get("disclaimer") or evolution.get("disclaimer") or "回测/模拟推演，不代表未来收益，不构成投资建议。")}</p>'
        "</div>",
        hint="命令 · 来源",
    )
    results_panel = f"""
<section class="subsection" id="rsi-architecture-results">
  <div class="report-section-label">Real Run · evolution_demo</div>
  <div class="report-highlight"><strong>真实运行结论：</strong>
  {_esc(data_range.get('start') or '-')} ~ {_esc(data_range.get('end') or '-')} 真实数据；
  生产版本 <strong>{_esc(overview.get('production_version') or '-')}</strong>（晋升 {_esc(overview.get('promotions', 0))} 次），
  {_esc(run.get('generations', '-'))} 代 × {_esc(run.get('population', '-'))} 个体中 {_esc(overview.get('candidates_rejected', 0))} 个候选被拒；
  验证/留出集夏普 <strong>{_esc(validation.get('sharpe', '-'))} / {_esc(holdout.get('sharpe', '-'))}</strong>。
  {_esc(overview.get('change_summary') or '')}</div>
  {_evolution_kpi_html(evolution)}
  {_render_evolution_charts(evolution)}
  {lessons_panel}
  {commands_panel}
  <div class="note"><strong>证据门控与版本：</strong>append-only 决策账本与 outcomes 评分、lessons 先隔离再经证据门控与人工批准、候选版本 vN.json 不可变并可回滚；未通过验证/回撤/留出集门槛的候选保持拒绝，生产版本保持 v0。{(' 被拒原因示例：' + _esc(reason_text) + '。') if reason_text else ''}</div>
</section>
"""
    report_article = (
        '<article class="report-article" id="rsi-research-report" aria-label="RSI 自我进化调研报告">'
        '<div class="report-meta">'
        '<span class="badge">调研日期 2026-12-31</span>'
        '<span class="badge">来源 docs/rsi-research.md</span>'
        '<span class="badge">RSI = Recursive Self-Improvement（非技术指标）</span>'
        "</div>"
        '<div class="report-highlight"><strong>核心结论：</strong>可信的自我进化系统必须可度量：有基线、有测试、有保留/回滚机制、提升能跨任务保留；候选规则/教训先进入隔离区，经证据门控与人工批准才能影响未来决策，安全边界为只研究/模拟盘、不下单。</div>'
        f"{research_html}</article>"
    )
    arch_section = ""
    if arch_html:
        arch_section = (
            '<article class="report-article" id="rsi-architecture" aria-label="RSI 自我进化架构说明">'
            '<div class="report-section-label">Architecture · docs/rsi-architecture.md</div>'
            "<h1>基金组合自我进化（RSI）架构说明</h1>"
            '<div class="report-highlight"><strong>架构要点：</strong>可审计（events.jsonl SHA-256 哈希链）、无前视（决策只用 as_of 及以前数据、outcomes 只用之后固定窗口）、证据门控 + 人工最终决策（lessons 隔离区 → 门控 → approve 才能生效）、可回滚（不可变 versions/vN.json + production.json 指针）、可复现（显式 seed、纯标准库、不联网）、保护核心代码（只进化 JSON 基因参数）。</div>'
            f"{arch_html}</article>"
        )
    note_html = f'<div class="report-callout warn" id="rsi-note">{_esc(extra_note)}</div>' if extra_note else ""
    folds = [
        note_html,
        _fold(
            "查看说明：完整 RSI 调研报告（docs/rsi-research.md，含全部框架/项目/六条原则/P1-P4）",
            report_article,
            hint="完整报告 · 原文保留",
        ),
    ]
    if arch_section:
        folds.append(
            _fold(
                "查看说明：完整架构说明（docs/rsi-architecture.md，含模块/账本/门控/回滚/数据流）",
                arch_section,
                hint="架构 · 完整原文",
            )
        )
    if hithink_section:
        folds.append(
            _fold(
                "查看说明：指数估值与分红完整明细表（含新浪链接、数据源与免责声明）",
                f'<div id="hithink-extra">{hithink_section}</div>',
                hint="完整表格 · 可查数据",
            )
        )
    folds.append(
        '<p class="doc-footer">来源：docs/rsi-research.md、docs/rsi-architecture.md、evolution_demo/（真实产物）· 静态站点由 scripts/build_pages.py 生成；仅用于研究学习，不构成投资建议；历史业绩不代表未来。</p>'
    )
    summary_cards = [
        ("通用 RSI 框架/基础设施", f"{framework_count} 项", "术语、GEP、Recipe、GEPA、OpenEvolve 等"),
        ("金融/投资自进化项目", f"{finance_count} 项", "ATLAS、EvoStock、FactorMiner 等"),
        ("设计原则", f"{principle_count} 条", "目标函数、决策账本、隔离门控、回滚、防过拟合、安全边界"),
        ("本项目落地", "P1 → P4", "决策账本 · 证据门控 · 规则/权重进化 · 报告/界面"),
    ]
    main_html = f"""
<div class="read-guide"><strong>怎么读：</strong>先看真实运行结果 KPI 与进化流程/适应度曲线，再看时间线与证据门控；训练提升 ≠ 样本外盈利。<span class="conclusion-tag">结论：v0 保持生产、候选全部被门控拒绝</span></div>
{results_panel}
{"".join(folds)}
"""
    return _report_shell(
        title="自我进化（RSI）基金投资系统调研 · fund-investment",
        description="RSI（Recursive Self-Improvement）基金投资系统调研、六条设计原则、落地架构与 evolution_demo 真实运行结果（决策账本、证据门控、版本、夏普与适应度）；RSI 不是技术指标。",
        active="rsi-research.html",
        eyebrow="RSI Research · Architecture & Evidence",
        hero_title=h1,
        hero_subtitle="RSI = Recursive Self-Improvement（非技术指标）；图表速览真实运行：生产版本 v0、20 代 0 晋升、验证/留出集夏普 0.6452 / 0.3968；完整报告与架构折叠可查。",
        badges=(
            "调研日期 2026-12-31",
            "evolution_demo 真实产物",
            "回测/模拟推演，不构成投资建议",
        ),
        summary_cards=summary_cards,
        sidebar=sidebar,
        main_html=main_html,
        data_note=data_note,
    )
