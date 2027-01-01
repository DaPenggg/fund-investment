"""前瞻预测静态页 forecast.html 的视觉与结构渲染（二级页设计系统）。

本模块只负责展示层：不修改任何模型权重、预测数字或数据事实。所有数值均来自
``build_forecast_payload`` 产出的原始 payload；页面使用内联 CSS 与内联 JS，
不依赖任何外网 CDN、字体或图标库。
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from .dividend_fund import render_dividend_fund_section_html
from .forecast import DISCLAIMER
from .history_cycle import render_cycle_section_html
from .hithink import render_hithink_section_html
from .preference import CONDITIONAL_NOTE, PREFERENCE_NOTE
from .ui_theme_secondary import page_shell, page_toc

SCENARIO_LABELS = {"bull": "乐观 bull", "base": "基准 base", "bear": "保守 bear"}
VALUATION_MODE_ORDER = ("base", "mean_reversion", "undervalued")
VALUATION_MODE_LABELS = {
    "base": "基准情景（仅 building blocks，不额外叠加分位回归）",
    "mean_reversion": "估值回归情景（仅红利/创业板/科创50 按真实分位→10 年回归 50% 中位；美股不纳入）",
    "undervalued": "低估情景（仅红利/创业板/科创50 假设分位降至 25%；美股不纳入）",
}
MODE_SHORT_LABELS = {
    "base": "基准 · building blocks",
    "mean_reversion": "估值回归 · 真实分位",
    "undervalued": "低估 · 假设分位 25%",
}

TOC_ITEMS = (
    ("overview", "页面概览"),
    ("models", "模型目标与预期"),
    ("horizons", "1/3/5/10 年预测"),
    ("valuation", "估值快照与回归"),
    ("valuation-scenarios", "估值三情景"),
    ("scenarios", "市场三情景"),
    ("real-data", "真实数据结论"),
    ("cycle", "10 年周期与回测"),
    ("gold", "黄金 5% 卫星"),
    ("hithink-market-section", "指数估值与分红"),
    ("dividend-fund-section", "红利默认标的 021550.OF"),
    ("planner", "目标规划计算器"),
    ("methodology", "蒙特卡洛方法与声明"),
)


def _fmt_pct(value: Any, digits: int = 1) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    return f"{number * 100:.{digits}f}%"


def _fmt_pct_signed(value: Any, digits: int = 2) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    return f"{number * 100:+.{digits}f}%"


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _data_file(name: str) -> dict[str, Any]:
    path = Path(__file__).resolve().parent.parent / "data" / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _full_valuation_indices() -> dict[str, Any]:
    snapshot = _data_file("valuation_snapshot.json")
    indices = snapshot.get("indices")
    return indices if isinstance(indices, dict) else {}


def _sina_links() -> dict[str, Any]:
    data = _data_file("index_sina_links.json")
    links = data.get("links")
    return links if isinstance(links, dict) else {}


def _spark(heights: Sequence[int], *, label: str = "") -> str:
    bars = "".join(
        f'<i style="height:{max(10, min(100, int(h)))}%"></i>' for h in heights
    )
    aria = f' aria-label="{_esc(label)}"' if label else ' aria-hidden="true"'
    return f'<span class="spark"{aria}>{bars}</span>'


def _fold(summary: str, body: str, *, hint: str = "", css_class: str = "", open_: bool = False) -> str:
    hint_html = f'<span class="fold-hint">{_esc(hint)}</span>' if hint else ""
    open_attr = " open" if open_ else ""
    cls = "fold" + (f" {css_class}" if css_class else "")
    return (
        f'<details class="{cls}"{open_attr}><summary>{_esc(summary)}{hint_html}</summary>'
        f'<div class="fold-body">{body}</div></details>'
    )


def _gauge(percentile: Any, state: str) -> str:
    if percentile is None:
        return (
            '<div class="gauge-wrap"><div class="gauge" role="img" aria-label="分位待数据">'
            '<span class="gauge-pin" style="left:50%;opacity:.25"></span></div>'
            '<div class="gauge-labels"><span>低估 0-30%</span><span>中性 30-70%</span><span>高估 70-100%</span></div></div>'
        )
    pct = _clamp(_safe_float(percentile) * 100.0)
    return (
        '<div class="gauge-wrap"><div class="gauge" role="img" aria-label="综合分位 '
        + f'{pct:.1f}%（{_esc(state)}）">'
        + f'<span class="gauge-pin" style="left:{pct:.1f}%"></span></div>'
        + '<div class="gauge-labels"><span>低估 0</span><span>30</span><span>70</span><span>高估 100</span></div></div>'
    )


def _boxplot_row(label: str, ann: Mapping[str, Any], lo: float, hi: float) -> str:
    if not ann or ann.get("p5") is None or ann.get("p95") is None:
        return ""
    p5, p25, p50 = _safe_float(ann.get("p5")), _safe_float(ann.get("p25")), _safe_float(ann.get("p50"))
    p75, p95 = _safe_float(ann.get("p75")), _safe_float(ann.get("p95"))
    span = max(hi - lo, 1e-9)

    def pos(v: float) -> float:
        return _clamp((v - lo) / span * 100.0)

    zero = (
        f'<span class="box-zero" style="left:{pos(0.0):.1f}%"></span>'
        if lo < 0 < hi
        else ""
    )
    return (
        '<div class="boxplot-row">'
        f'<span class="prob-label">{_esc(label)}</span>'
        '<div class="boxplot-track" role="img" aria-label="'
        + _esc(f"{label} p5 {_fmt_pct(p5, 1)} p50 {_fmt_pct(p50, 1)} p95 {_fmt_pct(p95, 1)}")
        + '">'
        + zero
        + f'<span class="box-whisker" style="left:{pos(p5):.1f}%;width:{max(pos(p95) - pos(p5), 1.5):.1f}%"></span>'
        + f'<span class="box-box" style="left:{pos(p25):.1f}%;width:{max(pos(p75) - pos(p25), 1.5):.1f}%"></span>'
        + f'<span class="box-median" style="left:{pos(p50):.1f}%"></span>'
        + "</div>"
        + f'<span class="boxplot-values">{_fmt_pct(p5, 1)} ~ {_fmt_pct(p95, 1)} · 中位 {_fmt_pct(p50, 1)}</span>'
        + "</div>"
    )


def _prob_row(label: str, value: Any, cls: str = "", digits: int = 1) -> str:
    try:
        number = _safe_float(value, float("nan"))
    except Exception:  # pragma: no cover
        number = float("nan")
    width = 0.0 if number != number else _clamp(number * 100.0)
    text = _fmt_pct(value, digits) if number == number else "-"
    return (
        '<div class="prob-row">'
        f'<span class="prob-label">{_esc(label)}</span>'
        f'<div class="prob-track" role="img" aria-label="{_esc(label)} {_esc(text)}">'
        f'<div class="prob-fill {cls}" style="width:{width:.1f}%"></div></div>'
        f'<span class="prob-value">{_esc(text)}</span>'
        "</div>"
    )


def _range_row(
    label: str,
    p5: Any,
    p95: Any,
    p50: Any,
    lo: float,
    hi: float,
) -> str:
    if p5 is None or p95 is None:
        return ""
    p5f, p95f = _safe_float(p5), _safe_float(p95)
    p50f = _safe_float(p50, (p5f + p95f) / 2)
    span = max(hi - lo, 1e-9)

    def pos(value: float) -> float:
        return _clamp((value - lo) / span * 100.0)

    left, right, mid = pos(min(p5f, p95f)), pos(max(p5f, p95f)), pos(p50f)
    zero = ""
    if lo < 0 < hi:
        zero = f'<span class="range-zero" style="left:{pos(0.0):.1f}%" aria-hidden="true"></span>'
    values = f"{_fmt_pct(p5f, 1)} ~ {_fmt_pct(p95f, 1)} · 中位 {_fmt_pct(p50f, 1)}"
    return (
        '<div class="range-row">'
        f'<span class="prob-label">{_esc(label)}</span>'
        f'<div class="range-track" role="img" aria-label="{_esc(label)} {_esc(values)}">'
        f"{zero}"
        f'<span class="range-fill" style="left:{left:.1f}%;width:{max(right - left, 1.5):.1f}%"></span>'
        f'<span class="range-marker" style="left:{mid:.1f}%"></span>'
        "</div>"
        f'<span class="range-values">{_esc(values)}</span>'
        "</div>"
    )


def _bar_item(
    name: str,
    sub: str,
    long_value: Any,
    short_value: Any,
    max_abs: float,
    *,
    long_label: str = "长周期",
    short_label: str = "2022–2026",
) -> str:
    if long_value is None and short_value is None:
        return ""
    lv = _safe_float(long_value) if long_value is not None else None
    sv = _safe_float(short_value) if short_value is not None else None
    scale = max(max_abs, 1e-9)

    def fill(value: float | None, alt: bool = False) -> str:
        if value is None:
            return '<div class="bar-track"></div>'
        width = _clamp(abs(value) / scale * 100.0, 1.5, 100.0)
        cls = "alt " if alt else ""
        if value >= 0:
            cls += "pos"
        else:
            cls += "neg"
        return (
            '<div class="bar-track">'
            f'<div class="bar-fill {cls.strip()}" style="width:{width:.1f}%"></div>'
            "</div>"
        )

    def text(value: float | None) -> str:
        return _fmt_pct_signed(value, 2) if value is not None else "—"

    return (
        '<div class="bar-item">'
        f'<div class="bar-name">{_esc(name)}<small>{_esc(sub)}</small></div>'
        '<div class="bar-pair">'
        f"{fill(lv)}{fill(sv, True)}"
        "</div>"
        f'<div class="bar-values"><span title="{_esc(long_label)}">{_esc(text(lv))}</span>'
        f'<span title="{_esc(short_label)}" class="muted">{_esc(text(sv))}</span></div>'
        "</div>"
    )


def _render_hero(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    valuation = payload.get("valuation") or {}
    view = payload.get("view") or "2027-01-01"
    runs = payload.get("runs")
    seed = payload.get("seed")
    badges = [
        f"<span class=\"badge\">视角 <strong>{_esc(view)}</strong></span>",
        "<span class=\"badge\">1 / 3 / 5 / 10 年 · 5 套纯指数模型</span>",
        f"<span class=\"badge\">Student-t 蒙特卡洛 <strong>{_esc(runs)}</strong> 次 · seed <strong>{_esc(seed)}</strong></span>",
        f"<span class=\"badge\">估值快照 <strong>{_esc(valuation.get('as_of') or '-')}</strong></span>",
    ]
    return f"""
<header class="site-hero forecast-hero" id="top">
  <div class="hero-title-row">
    <div>
      <div class="eyebrow">Forward-Looking · Scenario &amp; Probability</div>
      <h1>前瞻预测 / 情景与概率（1/3/5/10 年）</h1>
      <p class="hero-sub"><strong>关键结论：</strong>目标档位只是命名而非承诺，当前估值下 10 年预期更可能落在中位附近；红利高估拖累、美股不纳入均值回归，概率推演不构成投资建议。</p>
    </div>
    <div class="hero-actions">
      <a class="btn" href="#planner">目标规划计算器 →</a>
      <a class="btn ghost" href="dashboard.html">返回仪表盘 →</a>
    </div>
  </div>
  <div class="hero-meta">{''.join(badges)}</div>
  {_fold(
      "查看说明：方法口径、美股不纳入均值回归与假设敏感性",
      '<p>2027-01-01 前瞻视角 · 透明收益 building blocks + 估值分位均值回归（仅红利/创业板/科创50；美股不纳入）+ 10 年真实 NAV 波动/相关性（不足用假设）+ Student-t 肥尾蒙特卡洛 · 模拟 '
      + _esc(runs) + ' 次，seed=' + _esc(seed) + '。</p>'
      '<p><strong>美股不纳入均值回归：</strong>纳斯达克100（NDX）与标普500（SP500）仅用 building-block 基础假设（股息/盈利增长/估值变化情景/风险折价），不做估值分位均值回归加减项（included_in_mean_reversion=false），base / mean_reversion / undervalued 三情景下美股预期收益保持一致；PE/分位仅作信息展示与风险提示。原因：美股长期盈利增长与估值中枢可能漂移、历史分位样本窗口较短，机械均值回归会系统性偏离。</p>'
      '<p><strong>10 年预测对假设高度敏感，不是承诺。</strong> 概率推演基于假设，不是对未来收益的预测或承诺，不构成投资建议；历史 NAV 表现与前瞻假设分开表述，不混淆。实际收益可能大幅偏离甚至为负。历史 2022–2026 是红利/美股/黄金相对顺风的窗口，不能把短窗口高收益线性外推到 10 年。</p>',
      hint="方法与免责声明",
  )}
</header>
"""


def _render_overview_kpis(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    valuation = payload.get("valuation") or {}
    cycle = payload.get("cycle_analysis") or {}
    real_ref = payload.get("real_data_reference") or {}
    high_codes = valuation.get("high_valuation_dividend_codes") or []
    high_text = " / ".join(str(code) for code in high_codes) if high_codes else "未能核实"
    data_assets = ((cycle.get("data") or {}).get("assets") if isinstance(cycle, Mapping) else None)
    cycle_range = ""
    if isinstance(cycle, Mapping):
        start = (cycle.get("data") or {}).get("start") or (cycle.get("data") or {}).get("start_date")
        end = (cycle.get("data") or {}).get("end") or (cycle.get("data") or {}).get("end_date")
        if start or end:
            cycle_range = f"{start or '-'} ~ {end or '-'}"
    return f"""
<section class="stats" id="overview" aria-label="前瞻预测页面概览">
  <div class="stat"><span>覆盖模型</span><strong>{len(results)} 套</strong><span>6a / 8a / 10a / 10c / 10d · 纯指数基金</span>{_spark([45, 55, 65, 78, 90, 100])}</div>
  <div class="stat"><span>预测期限</span><strong>1 / 3 / 5 / 10 年</strong><span>年化 p5 / 中位 p50 / p95 / 终值分布</span>{_spark([30, 50, 70, 100])}</div>
  <div class="stat"><span>模拟规模</span><strong>{_esc(payload.get("runs"))} 次</strong><span>seed={_esc(payload.get("seed"))} · Student-t · 月度步长</span>{_spark([40, 60, 55, 72, 85, 96])}</div>
  <div class="stat"><span>估值三情景模拟</span><strong>{_esc(payload.get("valuation_scenario_runs"))} 次</strong><span>基准 / 估值回归 / 低估 · seed={_esc(payload.get("seed"))}</span>{_spark([55, 70, 90])}</div>
  <div class="stat"><span>红利高估核实</span><strong>{_esc(high_text)}</strong><span>综合分位 ≥ 70% · 10 年预测已计入估值回归拖累</span>{_spark([82, 76, 73])}</div>
  <div class="stat"><span>10 年周期/回测</span><strong>{_esc(cycle_range or "2016-01 ~ 2026-12")}</strong><span>真实复权净值 · 历史不代表未来</span>{_spark([35, 50, 62, 75, 88, 80])}</div>
</section>
"""


def _alloc_bar(result: Mapping[str, Any]) -> str:
    alloc = result.get("allocation") or {}
    if not isinstance(alloc, Mapping):
        return ""
    items = [(str(k), _safe_float(v)) for k, v in alloc.items() if _safe_float(v) > 1e-9]
    if not items:
        return ""
    total = sum(v for _, v in items) or 1.0
    segs: list[str] = []
    legend: list[str] = []
    for idx, (name, weight) in enumerate(items):
        pct = weight / total * 100.0
        cls = f"c{idx % 6}"
        segs.append(
            f'<span class="alloc-seg {cls}" style="width:{pct:.1f}%" title="{_esc(name)} {_fmt_pct(weight, 1)}"></span>'
        )
        legend.append(
            f'<span><i class="{cls}"></i>{_esc(name)} {_fmt_pct(weight, 0)}</span>'
        )
    return (
        '<div class="alloc-block">'
        f'<div class="alloc-bar" role="img" aria-label="模型配置权重">{"".join(segs)}</div>'
        f'<div class="alloc-legend">{"".join(legend)}</div>'
        "</div>"
    )


def _summary_text_for(result: Mapping[str, Any], horizon: Mapping[str, Any], target: float) -> str:
    model = result.get("model", {})
    cf = model.get("current_forecast") or {}
    if cf.get("summary_text"):
        return str(cf["summary_text"])
    ann = horizon.get("annualized_return", {})
    probs = horizon.get("target_probabilities", {})
    prob_target = probs.get(f"{target:g}%")
    return (
        f"目标档位 {target:g}% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 "
        f"{_fmt_pct(ann.get('p50'), 1)} 附近（p5~p95 {_fmt_pct(ann.get('p5'), 1)}~{_fmt_pct(ann.get('p95'), 1)}，"
        f"P(≥目标档位) {_fmt_pct(prob_target, 1)}）；仅顺风/低估情景下才接近目标。"
    )


def _render_model_cards(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    if not results:
        return ""
    cycle = payload.get("cycle_analysis") or {}
    backtests = cycle.get("model_backtests") or {} if isinstance(cycle, Mapping) else {}
    p5s: list[float] = [0.0]
    p95s: list[float] = [0.0]
    for result in results:
        ann = ((result.get("horizons") or {}).get("10") or {}).get("annualized_return", {})
        if ann.get("p5") is not None:
            p5s.append(_safe_float(ann.get("p5")))
        if ann.get("p95") is not None:
            p95s.append(_safe_float(ann.get("p95")))
    lo = min(p5s) - 0.02
    hi = max(p95s) + 0.02
    cards: list[str] = []
    for result in results:
        model = result.get("model", {})
        mid = str(model.get("id"))
        target = _safe_float(model.get("target_annual_return"))
        horizon = (result.get("horizons") or {}).get("10", {})
        ann = horizon.get("annualized_return", {})
        probs = horizon.get("target_probabilities", {})
        prob_key = f"{target:g}%"
        prob_target = probs.get(prob_key)
        below = horizon.get("below_principal_probability", horizon.get("loss_probability"))
        mdd = horizon.get("max_drawdown", {})
        cf = model.get("current_forecast") or {}
        bt = (backtests.get(mid) or {}).get("long") or cf.get("backtest_10y") or {}
        bt_ret = bt.get("annualized_return")
        bt_vol = bt.get("annualized_volatility")
        bt_mdd = bt.get("max_drawdown")
        bt_ret_text = f"{float(bt_ret) * 100:+.2f}%" if bt_ret is not None else "-"
        bt_risk_text = (
            f"{_fmt_pct(bt_vol, 1)} / -{_fmt_pct(bt_mdd, 1)}"
            if bt_vol is not None and bt_mdd is not None
            else "-"
        )
        summary_text = _summary_text_for(result, horizon, target)
        cond_lines = result.get("conditional_display") or []
        cond_html = "".join(
            f'<div class="model-meta">{_esc(line)}</div>' for line in cond_lines
        )
        tiers = (
            f'<span class="model-badge">目标档位 {target:g}%</span>'
            f'<span class="model-badge neutral">{_esc(model.get("risk_level"))}</span>'
        )
        prob_bars = "".join(
            [
                _prob_row("P(年化≥6%)", probs.get("6%"), "pos"),
                _prob_row("P(年化≥8%)", probs.get("8%"), "info"),
                _prob_row("P(年化≥10%)", probs.get("10%"), "warn"),
                _prob_row("10 年末低于本金", below, "neg"),
            ]
        )
        cards.append(
            f"""
<article class="model-card" aria-label="{_esc(mid)} {_esc(model.get('name'))}">
  <div class="model-card-head">
    <div>
      <div class="model-id">{_esc(mid)}</div>
      <div class="model-name">{_esc(model.get("name"))}</div>
      <div class="model-meta">{_esc(model.get("target_tier_label") or f"目标档位 {target:g}%（命名/目标，非承诺）")}</div>
    </div>
    <div style="display:flex;flex-wrap:wrap;gap:5px;justify-content:flex-end">{tiers}</div>
  </div>
  {_alloc_bar(result)}
  <div class="model-kpis">
    <div class="model-kpi"><span>当前估值 10 年中位</span><strong>{_fmt_pct(ann.get('p50'), 2)}</strong><small>p5~p95 {_fmt_pct(ann.get('p5'), 2)} ~ {_fmt_pct(ann.get('p95'), 2)}</small></div>
    <div class="model-kpi"><span>P(≥目标档位 {target:g}%)</span><strong>{_fmt_pct(prob_target, 1)}</strong><small>低于本金 {_fmt_pct(below, 1)}</small></div>
    <div class="model-kpi"><span>10 年真实回测年化</span><strong>{_esc(bt_ret_text)}</strong><small>波动 / 最大回撤 {_esc(bt_risk_text)}</small></div>
    <div class="model-kpi"><span>最大回撤 p50 / p95</span><strong>{_fmt_pct(mdd.get('p50'), 1)}</strong><small>p95 {_fmt_pct(mdd.get('p95'), 1)}</small></div>
  </div>
  <div class="chart-block">
    {_range_row("10 年年化区间", ann.get("p5"), ann.get("p95"), ann.get("p50"), lo, hi)}
    {prob_bars}
  </div>
  <p class="model-summary">{_esc(summary_text)}</p>
  {cond_html}
</article>"""
        )
    detail_note = (
        '<div class="note"><strong>目标档位 ≠ 承诺收益：</strong>模型名中的 6%/8%/10% 只是目标档位/命名；'
        '当前估值下 10 年预期更可能落在下表「当前估值 10 年中位」附近，只有顺风/低估情景下才接近目标档位。'
        '同时列出 10 年真实回测（各基金从实际成立/可得日起，历史不代表未来）作为交叉验证；'
        '当前前瞻含估值均值回归（仅红利/创业板/科创50；美股 NDX/SP500 不纳入），4000 次 seed=42。</div>'
    )
    detail_table = (
        '<div class="table-wrap"><table><thead><tr>'
        '<th>模型</th><th>目标档位（命名/非承诺）</th><th class="num">当前估值 10 年中位</th>'
        '<th class="num">10 年 p5~p95</th><th class="num">P(≥目标档位)</th>'
        '<th class="num">10 年末低于本金概率</th><th class="num">10 年真实回测年化</th>'
        '<th class="num">回测波动 / 最大回撤</th><th>目标档位说明</th>'
        '</tr></thead><tbody>'
        + "".join(_model_summary_rows(results, backtests))
        + "</tbody></table></div>"
    )
    return f"""
<section class="subsection" id="models" aria-labelledby="models-title">
  <div class="section-head">
    <div>
      <h2 id="models-title">模型目标档位 vs 当前估值下 10 年预期（目标档位是命名/目标，非承诺）</h2>
      <p>每张卡片：模型权重堆叠条 + 10 年 p5~p95 区间条 + 达标/低于本金概率条；目标档位是命名而非承诺。</p>
    </div>
  </div>
  <div class="model-grid">{''.join(cards)}</div>
  {_fold("查看说明：模型目标档位 vs 当前估值下 10 年预期明细表", detail_note + detail_table, hint="明细表 · 全量数字")}
</section>
"""


def _model_summary_rows(
    results: Sequence[Mapping[str, Any]], backtests: Mapping[str, Any]
) -> list[str]:
    rows: list[str] = []
    for result in results:
        model = result.get("model", {})
        mid = str(model.get("id"))
        target = float(model.get("target_annual_return") or 0)
        horizon = (result.get("horizons") or {}).get("10", {})
        ann = horizon.get("annualized_return", {})
        probs = horizon.get("target_probabilities", {})
        prob_key = f"{target:g}%"
        prob_target = probs.get(prob_key)
        below = horizon.get("below_principal_probability", horizon.get("loss_probability"))
        cf = model.get("current_forecast") or {}
        bt = (backtests.get(mid) or {}).get("long") or cf.get("backtest_10y") or {}
        summary_text = _summary_text_for(result, horizon, target)
        bt_ret = bt.get("annualized_return")
        bt_vol = bt.get("annualized_volatility")
        bt_mdd = bt.get("max_drawdown")
        bt_text = f"{float(bt_ret) * 100:+.2f}%" if bt_ret is not None else "-"
        bt_risk = (
            f"{_fmt_pct(bt_vol, 1)} / -{_fmt_pct(bt_mdd, 1)}"
            if bt_vol is not None and bt_mdd is not None
            else "-"
        )
        rows.append(
            "<tr>"
            f"<td><strong>{_esc(mid)}</strong> {_esc(model.get('name'))}</td>"
            f"<td>{target:g}%（命名/目标，非承诺）</td>"
            f"<td class=\"num\"><strong>{_fmt_pct(ann.get('p50'), 2)}</strong></td>"
            f"<td class=\"num\">{_fmt_pct(ann.get('p5'), 2)} ~ {_fmt_pct(ann.get('p95'), 2)}</td>"
            f"<td class=\"num\"><strong>{_fmt_pct(prob_target, 1)}</strong></td>"
            f"<td class=\"num\">{_fmt_pct(below, 1)}</td>"
            f"<td class=\"num\">{bt_text}</td>"
            f"<td class=\"num\">{bt_risk}</td>"
            f"<td class=\"small\">{_esc(summary_text)}</td>"
            "</tr>"
        )
    return rows


def _merged_valuation_entries(valuation: Mapping[str, Any] | None) -> list[tuple[str, dict[str, Any]]]:
    full = _full_valuation_indices()
    valuation = valuation or {}
    base = valuation.get("indices") if isinstance(valuation.get("indices"), Mapping) else {}
    order: list[str] = []
    for code in list(base.keys()) + list(full.keys()):
        if code not in order:
            order.append(code)
    entries: list[tuple[str, dict[str, Any]]] = []
    for code in order:
        f = full.get(code) if isinstance(full.get(code), Mapping) else {}
        v = base.get(code) if isinstance(base.get(code), Mapping) else {}
        merged: dict[str, Any] = dict(f)
        for key, val in v.items():
            if val is not None or key not in merged:
                merged[key] = val
        # 兼容完整快照的 state/name 字段
        merged.setdefault("index_name", merged.get("name") or code)
        if not merged.get("state_label"):
            merged["state_label"] = merged.get("state") or (
                "待数据" if merged.get("percentile") is None else "中性"
            )
        if not merged.get("label"):
            state = str(merged.get("state_label") or "")
            pct = merged.get("percentile")
            merged["label"] = f"{state}（分位 {_fmt_pct(pct, 0)}）" if pct is not None and state else (state or "-")
        entries.append((str(code), merged))
    return entries


def _render_valuation_cards(valuation: Mapping[str, Any] | None) -> str:
    entries = _merged_valuation_entries(valuation)
    if not entries:
        return ""
    links = _sina_links()
    cards: list[str] = []
    dividend_rows: list[tuple[str, float]] = []
    for code, info in entries:
        percentile = info.get("percentile")
        state = str(info.get("state_label") or "")
        kind = str(info.get("kind") or "")
        if percentile is None:
            state_attr = "not_applicable" if kind == "gold" else "pending_data"
            pct_text = "N/A"
        else:
            state_attr = state if state in ("高估", "低估", "中性") else "中性"
            pct_text = _fmt_pct(percentile, 1)
        dividend_yield = info.get("dividend_yield")
        if dividend_yield is not None:
            try:
                dy = float(dividend_yield)
                dividend_rows.append((str(info.get("index_name") or code), dy))
                dy_text = f"股息率 {dy * 100:.2f}%"
            except (TypeError, ValueError):
                dy_text = "股息率 N/A"
        elif kind == "gold":
            dy_text = "无股息（商品无分红）"
        elif kind in ("bond", "cash"):
            dy_text = "不适用股息口径"
        else:
            dy_text = "股息率 N/A"
        link_info = links.get(code) if isinstance(links.get(code), Mapping) else {}
        url = str(link_info.get("url") or "")
        link_html = (
            f'<a class="sina-link" href="{_esc(url)}" target="_blank" rel="noopener">新浪财经 ↗</a>'
            if url
            else '<span class="muted small">暂无行情链接</span>'
        )
        label = str(info.get("label") or state or "-")
        pe = info.get("pe")
        pb = info.get("pb")
        cards.append(
            f"""
<article class="valuation-card" data-code="{_esc(code)}">
  <div class="valuation-card-head">
    <div><strong>{_esc(info.get('index_name'))}</strong><small>{_esc(code)} · {_esc(kind or '资产')}</small></div>
    <span class="valuation-state" data-state="{_esc(state_attr)}">{_esc(label)}</span>
  </div>
  {_gauge(percentile, state)}
  <div class="valuation-meta">综合分位 <strong>{_esc(pct_text)}</strong> · PE {_esc(pe if pe is not None else 'N/A')} · PB {_esc(pb if pb is not None else 'N/A')}</div>
  <div class="valuation-meta">{_esc(dy_text)} · {link_html}</div>
</article>"""
        )
    # 股息率柱状图（仅展示有股息率数据的指数）
    bars = ""
    if dividend_rows:
        max_dy = max(dy for _, dy in dividend_rows)
        max_dy = max_dy if max_dy > 0 else 1.0
        cols: list[str] = []
        for name, dy in dividend_rows:
            height = max(4.0, _clamp(dy / max_dy * 100.0, 0, 100))
            cols.append(
                '<div class="dividend-col">'
                f'<span class="dv-value">{dy * 100:.2f}%</span>'
                f'<span class="dv-bar" style="height:{height:.1f}%"></span>'
                f'<span class="dv-label">{_esc(name)}</span>'
                "</div>"
            )
        bars = (
            '<div class="chart-block" style="margin-top:14px">'
            '<h4 style="margin:0 0 4px;font-size:13px">股息率柱状（%）</h4>'
            f'<div class="dividend-bars" role="img" aria-label="指数股息率柱状图">{"".join(cols)}</div>'
            '</div>'
        )
    return f"""
<div class="chart-panel" id="valuation-chart">
  <h3>指数估值分位刻度与股息率</h3>
  <p class="chart-sub">指针 = PE/PB 综合历史分位；绿色=低估（≤30%）、灰色=中性、红色=高估（≥70%）。点击「新浪财经 ↗」跳转行情页；历史分位不代表未来，不构成投资建议。</p>
  <div class="valuation-grid">{"".join(cards)}</div>
  {bars}
</div>"""


render_valuation_dividend_charts = _render_valuation_cards


def _render_valuation_snapshot(valuation: Mapping[str, Any]) -> str:
    indices = valuation.get("indices") or {}
    if not indices:
        return ""
    parts: list[str] = [
        '<section class="subsection" id="valuation">',
        '<div class="section-head"><div><h2>真实估值快照与均值回归说明（来源/日期/原始值）</h2>'
        '<p>分位横条 = PE/PB 综合历史分位（0 低估 / 1 高估）；股息率柱状见下方；长期说明与来源折叠在「查看说明」。</p></div></div>',
    ]
    if valuation.get("dividend_high_valuation_confirmed"):
        codes = "、".join(valuation.get("high_valuation_dividend_codes") or [])
        summary_line = (
            f'<div class="note"><strong>真实数据核实：红利当前处于高估（{_esc(codes)}</strong>）。'
            ' 关键结论：红利等待回落/分批，新增资金降低追高比例；创业板指低估触发 10%，科创50 未触发；美股仅展示不纳入均值回归。</div>'
        )
    else:
        summary_line = (
            '<div class="note"><strong>红利高估未能用真实估值数据核实（或数据 pending_data）</strong>：'
            '按用户提示作为可配置情景处理，不编造估值。</div>'
        )
    detail_parts: list[str] = []
    if valuation.get("dividend_high_valuation_confirmed"):
        codes = "、".join(valuation.get("high_valuation_dividend_codes") or [])
        detail_parts.append(
            '<div class="note"><strong>真实数据核实：红利当前处于高估（{}</strong>）。'
            ' 用户提示「现在红利高估」得到真实历史估值分位支持；页面提示：红利估值分位较高，'
            '新增资金可分批/降低红利追高比例，等待估值回归；不擅自改 5 套模型目标权重。'
            ' 历史估值分位不代表未来，高估可能持续，均值回归时点不确定。</div>'.format(_esc(codes))
        )
    detail_parts.append(
        '<p class="muted small">分位口径：' + _esc(valuation.get("percentile_convention") or "percentile 为 0-1 历史估值分位（0=低估，1=高估）")
        + "。数据源：" + _esc(valuation.get("source") or "-")
        + "；快照日期 " + _esc(valuation.get("as_of") or "-") + "；抓取时间 " + _esc(valuation.get("fetched_at") or "-") + "。</p>"
    )
    detail_parts.append(
        '<div class="table-wrap"><table><thead><tr>'
        "<th>指数</th><th>类别</th><th class=\"num\">PE</th><th class=\"num\">PB</th>"
        "<th class=\"num\">PE 分位</th><th class=\"num\">PB 分位</th><th class=\"num\">综合分位(0-1)</th>"
        "<th>估值状态</th><th>as_of</th><th>来源/备注</th>"
        "</tr></thead><tbody>"
    )
    for code, info in indices.items():
        pct = info.get("percentile")
        detail_parts.append(
            "<tr>"
            f"<td><strong>{_esc(info.get('index_name'))}</strong> <span class=\"muted small\">{_esc(code)}</span></td>"
            f"<td>{_esc('条件卫星' if info.get('conditional') else (info.get('kind') or '-'))}</td>"
            f"<td class=\"num\">{_esc(info.get('pe') if info.get('pe') is not None else 'N/A')}</td>"
            f"<td class=\"num\">{_esc(info.get('pb') if info.get('pb') is not None else 'N/A')}</td>"
            f"<td class=\"num\">{_fmt_pct(info.get('pe_percentile'), 1) if info.get('pe_percentile') is not None else 'N/A'}</td>"
            f"<td class=\"num\">{_fmt_pct(info.get('pb_percentile'), 1) if info.get('pb_percentile') is not None else 'N/A'}</td>"
            f"<td class=\"num\">{_fmt_pct(pct, 1) if pct is not None else 'N/A'}</td>"
            f"<td>{_esc(info.get('label'))}</td>"
            f"<td>{_esc(info.get('as_of') or '-')}</td>"
            f"<td class=\"small\">{_esc(info.get('source') or '-')}</td>"
            "</tr>"
        )
    detail_parts.append("</tbody></table></div>")
    us_items = [info for info in indices.values() if str(info.get("kind") or "").lower() == "us"]
    if us_items:
        us_text = "；".join(
            f"{info.get('index_name')}（{info.get('code')}）PE {info.get('pe') if info.get('pe') is not None else 'N/A'}、"
            f"综合分位 {_fmt_pct(info.get('percentile'), 1)}（{info.get('label') or info.get('state') or '中性'}）"
            for info in us_items
        )
        detail_parts.append(
            '<div class="note"><strong>美股估值信息（仅展示与风险提示，美股不纳入均值回归）：</strong>'
            + _esc(us_text)
            + '。美股长期盈利增长与估值中枢可能漂移、历史分位样本窗口较短，机械估值均值回归会系统性偏离，'
            '因此 <code>included_in_mean_reversion=false</code>：前瞻预期收益只用 building-block 基础假设，'
            'base / mean_reversion / undervalued 三情景下美股预期收益一致，PE/分位仅提示不进入主分布；'
            '若当前 PE/分位偏高，仅提示关注估值与集中度风险，不做机械回归加减项。</div>'
        )
    detail_parts.append(
        '<p class="muted small">条件卫星规则保持不变：创业板指（399006）/科创50（000688）历史估值分位 ≤ 30% 时配置，'
        '未触发/高估/pending 时权重转入货币指数。当前真实数据：'
        + _esc("；".join(
            f"{info.get('index_name')} {info.get('label')}（分位 {_fmt_pct(info.get('percentile'), 1)}）"
            for info in indices.values() if info.get("conditional")
        ))
        + '。</p>'
    )
    parts.append(summary_line)
    parts.append(_render_valuation_cards(valuation))
    parts.append(_fold("查看说明：真实估值快照完整表格、来源日期与条件卫星规则", "".join(detail_parts), hint="表格 · 来源/日期"))
    parts.append("</section>")
    return "\n".join(parts)


def _render_valuation_adjustment(first_result: Mapping[str, Any]) -> str:
    val_adj = first_result.get("valuation_adjustment") or {}
    assets = val_adj.get("assets") or {}
    if not assets:
        return ""
    bars: list[str] = []
    values: list[float] = []
    for key, detail in assets.items():
        if not isinstance(detail, Mapping):
            continue
        adj10 = (detail.get("adjustment_by_year") or {}).get("10")
        if adj10 is not None:
            values.append(abs(_safe_float(adj10)))
    max_abs = max(values + [0.01])
    for key, detail in assets.items():
        if not isinstance(detail, Mapping):
            continue
        adj10 = (detail.get("adjustment_by_year") or {}).get("10")
        included = bool(detail.get("included_in_mean_reversion", False))
        sub = "纳入均值回归" if included else ("仅展示，不纳入" if detail.get("informational_only") else "不适用")
        width = _clamp(abs(_safe_float(adj10)) / max_abs * 100.0, 1.5, 100.0) if adj10 is not None else 0.0
        cls = "pos" if _safe_float(adj10) >= 0 else "neg"
        bars.append(
            '<div class="bar-item">'
            f'<div class="bar-name">{_esc(key)}<small>{_esc(sub)}</small></div>'
            '<div class="bar-pair"><div class="bar-track">'
            f'<div class="bar-fill {cls}" style="width:{width:.1f}%"></div></div></div>'
            f'<div class="bar-values">{_fmt_pct_signed(adj10, 2) if adj10 is not None else "—"}</div>'
            "</div>"
        )
    parts = [
        '<section class="subsection" id="valuation-adjustment">',
        '<div class="section-head"><div><h2>估值均值回归调整（仅红利/创业板/科创50；美股不纳入）</h2>'
        '<p>10 年年化调整（高估拖累为负、低估增益为正）；美股 NDX/SP500 三情景一致，不做机械回归。</p></div></div>',
        '<div class="chart-panel"><h3>逐资产 10 年年化估值调整</h3>'
        '<p class="chart-sub">公式与逐期限调整见「查看说明」；透明公式，可配置于 data/forward_assumptions.json。</p>'
        f'<div class="bar-chart">{"".join(bars)}</div></div>',
    ]
    detail_parts: list[str] = []
    detail_parts.append(
        '<div class="note"><strong>公式：</strong>' + _esc(val_adj.get("formula") or "")
        + '<br><strong>说明：</strong>' + _esc(val_adj.get("note") or "")
        + '<br><strong>美股不纳入均值回归：</strong>纳斯达克100（NDX）与标普500（SP500）标记 '
          '<code>included_in_mean_reversion=false</code>，当前 PE/分位仅作信息展示与风险提示，'
          '不按估值分位做均值回归加减项，base / mean_reversion / undervalued 三情景下美股预期收益一致；'
          '表中「假设纳入压力测试」仅供参考，不进入主分布。'
        + '<br>10 年预测对假设高度敏感，不是承诺；估值回归时点与幅度不确定，高估可能长期持续。</div>'
    )
    detail_parts.append(
        '<div class="table-wrap"><table><thead><tr>'
        "<th>资产</th><th class=\"num\">权重</th><th>纳入均值回归</th><th class=\"num\">当前分位</th><th>分位来源/状态</th>"
        "<th>as_of</th><th class=\"num\">1 年调整</th><th class=\"num\">3 年</th><th class=\"num\">5 年</th>"
        "<th class=\"num\">10 年调整</th><th>假设/备注</th>"
        "</tr></thead><tbody>"
    )
    for key, detail in assets.items():
        adj = detail.get("adjustment_by_year") or {}
        pct = detail.get("percentile")
        included = bool(detail.get("included_in_mean_reversion", False))
        if not included:
            include_label = "否（仅展示）" if detail.get("informational_only") else "不适用"
        else:
            include_label = "是"
        stress = detail.get("hypothetical_stress_test_by_year_if_included") or {}
        note_text = detail.get("assumption_note") or ""
        if detail.get("informational_only") and detail.get("not_included_reason"):
            note_text = str(detail.get("not_included_reason")) + (
                f" 非默认压力测试提示：若强行按当前分位纳入，10 年年化 {_fmt_pct_signed(stress.get('10'), 2)}（不进入主分布）。"
                if stress.get("10") is not None else ""
            )
        detail_parts.append(
            "<tr>"
            f"<td><strong>{_esc(key)}</strong><div class=\"muted small\">{_esc(detail.get('display_name'))}</div></td>"
            f"<td class=\"num\">{_fmt_pct(detail.get('weight'), 0)}</td>"
            f"<td class=\"small\">{_esc(include_label)}<div class=\"muted\">included_in_mean_reversion={str(included).lower()}</div></td>"
            f"<td class=\"num\">{_fmt_pct(pct, 1) if pct is not None else 'N/A'}</td>"
            f"<td class=\"small\">{_esc(detail.get('state_label'))} / {_esc(detail.get('percentile_source'))}<div class=\"muted\">{_esc(detail.get('source'))}</div></td>"
            f"<td class=\"small\">{_esc(detail.get('as_of') or '-')}</td>"
            f"<td class=\"num\">{_fmt_pct_signed(adj.get('1'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct_signed(adj.get('3'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct_signed(adj.get('5'), 2)}</td>"
            f"<td class=\"num\"><strong>{_fmt_pct_signed(adj.get('10'), 2)}</strong></td>"
            f"<td class=\"small\">{_esc(note_text)}</td>"
            "</tr>"
        )
    detail_parts.append("</tbody></table></div>")
    parts.append(_fold("查看说明：估值均值回归公式、逐资产 1/3/5/10 年调整与压力测试", "".join(detail_parts), hint="公式 · 明细表"))
    parts.append("</section>")
    return "\n".join(parts)


def _render_valuation_scenarios(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    scenarios = payload.get("valuation_scenarios") or {}
    modes = scenarios.get("modes") or {}
    year = scenarios.get("year", 10)
    if not modes:
        return ""
    parts = [
        '<section class="subsection" id="valuation-scenarios">',
        '<div class="section-head"><div>'
        f'<h2>估值三情景敏感性：5 套模型持有 {_esc(year)} 年 P(≥6%/8%/10%) 影响（基准 vs 估值回归 vs 低估）</h2>'
        '<p>下图每列一个估值情景：仅红利/创业板/科创50 按分位调整；美股不纳入均值回归（三情景预期收益一致）。</p>'
        '</div></div>',
        '<div class="note">基准 = 仅 building blocks；估值回归 = 按真实分位回归 50% 中位；低估 = 假设分位降至 25%（敏感性情景，不是预测）。'
        f' 模拟 {_esc(scenarios.get("runs"))} 次，seed={_esc(scenarios.get("seed"))}。</div>',
    ]
    mode_cards: list[str] = []
    for mode in VALUATION_MODE_ORDER:
        info = modes.get(mode) or {}
        rows = info.get("rows") or []
        row_lines: list[str] = []
        for row in rows:
            ann = row.get("annualized_return") or {}
            probs = row.get("target_probabilities") or {}
            row_lines.append(
                '<div class="mode-model">'
                f'<span><strong>{_esc(row.get("model_id"))}</strong> <span class="muted small">{_esc(row.get("model_name"))}</span></span>'
                f'<span><strong>{_fmt_pct(ann.get("p50"), 1)}</strong> '
                f'<span class="muted small">P≥8% {_fmt_pct(probs.get("8%"), 1)}</span></span>'
                "</div>"
            )
        mode_cards.append(
            f'<div class="mode-card {_esc(mode)}">'
            f'<h4>{_esc(MODE_SHORT_LABELS.get(mode, VALUATION_MODE_LABELS.get(mode, info.get("label") or mode)))}</h4>'
            + "".join(row_lines)
            + "</div>"
        )
    parts.append('<div class="mode-grid">' + "".join(mode_cards) + "</div>")
    detail_parts: list[str] = []
    detail_parts.append(
        '<div class="note">基准 = 仅 building blocks；估值回归 = 仅红利/创业板/科创50 按当前真实分位与期限敏感度回归 50% 中位'
        '（红利高估拖累、创业板/科创50 按真实分位、黄金无 PE 不调整）；'
        '低估 = 仅假设红利/创业板/科创50 分位降至 25% 的敏感性情景（不是预测）；'
        '<strong>美股不纳入均值回归</strong>：纳斯达克100/标普500（included_in_mean_reversion=false）在三种估值情景下预期收益一致，'
        '仅展示 PE/分位与风险提示。'
        f' 模拟 {_esc(scenarios.get("runs"))} 次，seed={_esc(scenarios.get("seed"))}。</div>'
    )
    detail_parts.append(
        '<div class="table-wrap"><table><thead><tr>'
        "<th>模型</th><th>估值情景</th><th class=\"num\">10 年预期年化</th><th class=\"num\">年化中位</th>"
        "<th class=\"num\">年化 p5~p95</th><th class=\"num\">P(≥6%)</th><th class=\"num\">P(≥8%)</th>"
        "<th class=\"num\">P(≥10%)</th><th class=\"num\">10 年末低于本金概率</th><th class=\"num\">组合估值调整</th>"
        "</tr></thead><tbody>"
    )
    for mode in VALUATION_MODE_ORDER:
        info = modes.get(mode) or {}
        for row in info.get("rows") or []:
            ann = row.get("annualized_return") or {}
            probs = row.get("target_probabilities") or {}
            detail_parts.append(
                "<tr>"
                f"<td><strong>{_esc(row.get('model_id'))}</strong> {_esc(row.get('model_name'))}</td>"
                f"<td>{_esc(VALUATION_MODE_LABELS.get(mode, info.get('label') or mode))}</td>"
                f"<td class=\"num\">{_fmt_pct(row.get('expected_return_by_horizon'), 2)}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p50'), 1)}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p5'), 1)} ~ {_fmt_pct(ann.get('p95'), 1)}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('6%'), 1)}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('8%'), 1)}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('10%'), 1)}</td>"
                f"<td class=\"num\">{_fmt_pct(row.get('below_principal_probability'), 1)}</td>"
                f"<td class=\"num\">{_fmt_pct_signed(row.get('portfolio_adjustment'), 2)}</td>"
                "</tr>"
            )
    detail_parts.append("</tbody></table></div>")
    detail_parts.append(f'<p class="muted small">{_esc(scenarios.get("notes"))}</p>')
    parts.append(_fold("查看说明：估值三情景完整表格与情景定义", "".join(detail_parts), hint="表格 · 全部概率"))
    parts.append("</section>")
    return "\n".join(parts)


def _render_conditional_note(payload: Mapping[str, Any]) -> str:
    parts = [
        f'<p class="muted small">{_esc(payload.get("preference_note") or PREFERENCE_NOTE)}</p>'
    ]
    valuation = payload.get("valuation") or {}
    if isinstance(valuation, Mapping) and valuation.get("indices"):
        parts.append(
            '<div class="note"><strong>条件卫星状态：</strong>'
            + _esc(payload.get("conditional_note") or CONDITIONAL_NOTE)
            + '<ul>'
        )
        for code, info in valuation["indices"].items():
            if not info.get("conditional"):
                continue
            percentile = info.get("percentile")
            pct_text = _fmt_pct(percentile, 0) if percentile is not None else "待数据/未知"
            parts.append(
                "<li>"
                + _esc(info.get("index_name"))
                + f"（{_esc(code)}）：{_esc(info.get('label'))}；历史估值分位 {pct_text}，"
                + f"阈值 ≤{_fmt_pct(info.get('threshold'), 0)}；未触发时转入{_esc(info.get('fallback_category') or '货币指数')}"
                + f"（as_of {_esc(info.get('as_of') or '-')}）"
                + "</li>"
            )
        parts.append("</ul></div>")
    return "\n".join(parts)


def _render_horizons(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    years = list(payload.get("years", [1, 3, 5, 10]))
    horizon_years = [year for year in years if str(year) in (results[0].get("horizons") or {})]
    if not horizon_years:
        horizon_years = [max(years) if years else 10]
    parts = [
        '<section class="subsection" id="horizons">',
        '<div class="section-head"><div><h2>1 / 3 / 5 / 10 年预测对比（含 6%/8%/10% 达标概率与期末终值）</h2>'
        '<p>箱线图：须线 p5~p95、箱体 p25~p75、竖线中位 p50；完整概率/终值/回撤表折叠在「查看说明」。</p></div></div>',
        '<div class="tabs">'
        + "".join(f'<a href="#horizon-{year}">{year} 年</a>' for year in horizon_years)
        + '<a href="#models">模型概览</a><a href="#valuation-scenarios">估值三情景</a></div>',
    ]
    for year in horizon_years:
        year_key = str(year)
        anns = [
            ((result.get("horizons") or {}).get(year_key) or {}).get("annualized_return", {})
            for result in results
        ]
        p5s = [_safe_float(a.get("p5")) for a in anns if a.get("p5") is not None]
        p95s = [_safe_float(a.get("p95")) for a in anns if a.get("p95") is not None]
        lo = (min(p5s + [0.0]) if p5s else -0.1) - 0.02
        hi = (max(p95s + [0.0]) if p95s else 0.1) + 0.02
        box_rows: list[str] = []
        rows: list[str] = []
        for result in results:
            model = result.get("model", {})
            horizon = (result.get("horizons") or {}).get(year_key, {})
            ann = horizon.get("annualized_return", {})
            cum = horizon.get("cumulative_return", {})
            probs = horizon.get("target_probabilities", {})
            mdd = horizon.get("max_drawdown", {})
            er = result.get("expected_annual_return_range", {})
            terminal_median = (horizon.get("terminal_wealth") or {}).get("p50")
            if terminal_median is None and cum.get("p50") is not None:
                terminal_median = 1.0 + float(cum.get("p50"))
            adj_er = (result.get("expected_annual_return_by_horizon") or {}).get(year_key)
            box_rows.append(
                _boxplot_row(
                    f"{model.get('id')} · {model.get('name')}",
                    ann,
                    lo,
                    hi,
                )
            )
            rows.append(
                "<tr>"
                f"<td><strong>{_esc(model.get('id'))}</strong> {_esc(model.get('name'))}"
                f"<div class=\"muted small\">目标档位 {_esc(model.get('target_annual_return'))}%（命名/目标，非承诺） · "
                f"{_esc(model.get('risk_level'))}"
                + "".join(
                    f"<div class=\"muted small\">{_esc(line)}</div>"
                    for line in result.get("conditional_display", [])
                )
                + "</div></td>"
                f"<td>{_fmt_pct(er.get('min'))} ~ {_fmt_pct(er.get('max'))}</td>"
                f"<td class=\"num\">{_fmt_pct(adj_er, 2)}</td>"
                f"<td class=\"num\">{_fmt_pct(result.get('expected_volatility'))}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p5'))}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p50'))}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p95'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('6%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('8%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('10%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(horizon.get('below_principal_probability', horizon.get('loss_probability')))}</td>"
                f"<td class=\"num\">{('%.3f' % float(terminal_median)) if terminal_median is not None else '-'}</td>"
                f"<td class=\"num\">{_fmt_pct(mdd.get('p50'))} / {_fmt_pct(mdd.get('p95'))}</td>"
                "</tr>"
            )
        table = (
            '<div class="table-wrap"><table><thead><tr>'
            "<th>模型</th><th>预期年化（bear~bull，building blocks）</th><th class=\"num\">含估值调整预期年化</th>"
            "<th class=\"num\">预期波动</th><th class=\"num\">年化 p5</th><th class=\"num\">年化中位 p50</th>"
            "<th class=\"num\">年化 p95</th><th class=\"num\">P(年化≥6%)</th><th class=\"num\">P(年化≥8%)</th>"
            "<th class=\"num\">P(年化≥10%)</th><th class=\"num\">亏损概率</th><th class=\"num\">期末终值中位（本金=1）</th>"
            "<th class=\"num\">最大回撤 p50/p95</th>"
            "</tr></thead><tbody>"
            + "".join(rows)
            + "</tbody></table></div>"
        )
        parts.append(
            f'<h3 class="subsection-title" id="horizon-{year}">持有 {year} 年预测对比（含 6%/8%/10% 达标概率与期末终值）</h3>'
            '<div class="chart-panel">'
            f'<h4>{year} 年年化分布箱线图（5 套模型，p5 / p25 / p50 / p75 / p95）</h4>'
            '<p class="chart-sub">同一坐标轴；归零线代表 0% 年化；右侧为 p5~p95 与中位数字。</p>'
            f'{"".join(box_rows)}</div>'
            + _fold(
                f"查看说明：持有 {year} 年完整预测明细表（概率 / 终值 / 最大回撤）",
                table,
                hint=f"表格 · {year} 年全量数字",
            )
        )
    parts.append("</section>")
    return "\n".join(parts)


def _render_market_scenarios(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    years = list(payload.get("years", [1, 3, 5, 10]))
    horizon_years = [year for year in years if str(year) in (results[0].get("horizons") or {})]
    primary_year = max(horizon_years) if horizon_years else 10
    parts = [
        '<section class="subsection" id="scenarios">',
        '<div class="section-head"><div>'
        f'<h2>三情景结果（bull / base / bear，持有 {primary_year} 年，含估值调整；仅红利/创业板/科创50，美股不纳入）</h2>'
        '<p>乐观 / 基准 / 保守三情景分别使用对应 building blocks 收益假设，并叠加估值均值回归调整（美股不纳入）；权重为情景混合权重。</p>'
        '</div></div>',
    ]
    # 每个模型三情景卡片
    for result in results:
        model = result.get("model", {})
        cards: list[str] = []
        for scenario in ("bull", "base", "bear"):
            item = result.get("scenarios", {}).get(scenario, {})
            horizon = (item.get("horizons") or {}).get(str(primary_year), {})
            ann = horizon.get("annualized_return", {})
            cum = horizon.get("cumulative_return", {})
            probs = horizon.get("target_probabilities", {})
            mdd = horizon.get("max_drawdown", {})
            adj_sc = (item.get("valuation_adjusted_expected_return_by_horizon") or {}).get(str(primary_year))
            cards.append(
                f'<div class="scenario-card {_esc(scenario)}">'
                f'<h4>{_esc(SCENARIO_LABELS.get(scenario, scenario))}<span class="muted small">权重 {_fmt_pct(item.get("weight"), 0)}</span></h4>'
                f'<p class="scenario-sub">building block 预期年化 {_fmt_pct(item.get("expected_return"), 2)} · 含估值调整 {_fmt_pct(adj_sc, 2)}</p>'
                f'<div class="scenario-main">{_fmt_pct(ann.get("p50"))} <small>年化中位</small></div>'
                '<div class="scenario-rows">'
                f'<div class="scenario-row"><span>累计中位</span><strong>{_fmt_pct(cum.get("p50"))}</strong></div>'
                f'<div class="scenario-row"><span>P(≥6%) / P(≥8%) / P(≥10%)</span><strong>{_fmt_pct(probs.get("6%"))} / {_fmt_pct(probs.get("8%"))} / {_fmt_pct(probs.get("10%"))}</strong></div>'
                f'<div class="scenario-row"><span>最大回撤 p50</span><strong>{_fmt_pct(mdd.get("p50"))}</strong></div>'
                "</div></div>"
            )
        parts.append(
            f'<div class="chart-panel"><h3>{_esc(model.get("id"))} · {_esc(model.get("name"))}</h3>'
            '<p class="chart-sub">三情景数值卡片（完整逐项明细见下表）</p>'
            f'<div class="scenario-grid">{"".join(cards)}</div></div>'
        )
    table_parts = [
        '<div class="table-wrap"><table><thead><tr>'
        "<th>模型</th><th>情景</th><th class=\"num\">权重</th><th class=\"num\">building block 预期年化</th>"
        "<th class=\"num\">含估值调整预期年化</th><th class=\"num\">年化中位</th><th class=\"num\">累计中位</th>"
        "<th class=\"num\">P(≥6%)</th><th class=\"num\">P(≥8%)</th><th class=\"num\">P(≥10%)</th>"
        "<th class=\"num\">最大回撤 p50</th></tr></thead><tbody>"
    ]
    for result in results:
        model = result.get("model", {})
        for scenario in ("bull", "base", "bear"):
            item = result.get("scenarios", {}).get(scenario, {})
            horizon = (item.get("horizons") or {}).get(str(primary_year), {})
            ann = horizon.get("annualized_return", {})
            cum = horizon.get("cumulative_return", {})
            probs = horizon.get("target_probabilities", {})
            mdd = horizon.get("max_drawdown", {})
            adj_sc = (item.get("valuation_adjusted_expected_return_by_horizon") or {}).get(str(primary_year))
            table_parts.append(
                "<tr>"
                f"<td><strong>{_esc(model.get('id'))}</strong></td>"
                f"<td>{_esc(SCENARIO_LABELS.get(scenario, scenario))}</td>"
                f"<td class=\"num\">{_fmt_pct(item.get('weight'), 0)}</td>"
                f"<td class=\"num\">{_fmt_pct(item.get('expected_return'), 2)}</td>"
                f"<td class=\"num\">{_fmt_pct(adj_sc, 2)}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p50'))}</td>"
                f"<td class=\"num\">{_fmt_pct(cum.get('p50'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('6%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('8%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('10%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(mdd.get('p50'))}</td>"
                "</tr>"
            )
    table_parts.append("</tbody></table></div>")
    parts.append(_fold("查看说明：三情景完整逐项表格（权重 / 预期年化 / 达标概率 / 回撤）", "".join(table_parts), hint="表格 · 全部数字"))
    parts.append("</section>")
    return "\n".join(parts)


def _first_pct_value(text: Any) -> float | None:
    match = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", str(text or ""))
    if not match:
        return None
    try:
        return float(match.group(1)) / 100.0
    except ValueError:
        return None


def _render_real_data(payload: Mapping[str, Any]) -> str:
    real_ref = payload.get("real_data_reference") or {}
    if not real_ref:
        return ""
    rows: list[str] = []
    bars: list[str] = []
    values: list[float] = []
    parsed_rows: list[tuple[str, float | None]] = []
    for row in real_ref.get("rows", []):
        ann = _first_pct_value(row.get("annualized_return"))
        parsed_rows.append((str(row.get("asset") or ""), ann))
        if ann is not None:
            values.append(abs(ann))
    max_abs = max(values + [0.05])
    for row, (asset, ann) in zip(real_ref.get("rows", []), parsed_rows):
        rows.append(
            "<tr>"
            f"<td><strong>{_esc(row.get('asset'))}</strong></td>"
            f"<td class=\"num\">{_esc(row.get('annualized_return'))}</td>"
            f"<td class=\"num\">{_esc(row.get('annualized_volatility'))}</td>"
            f"<td class=\"num\">{_esc(row.get('max_drawdown'))}</td>"
            f"<td class=\"num\">{_esc(row.get('return_2026'))}</td>"
            f"<td class=\"num\">{_esc(row.get('sharpe'))}</td>"
            "</tr>"
        )
        if ann is not None:
            short = asset.split("（")[0]
            width = _clamp(abs(ann) / max_abs * 100.0, 1.5, 100.0)
            cls = "pos" if ann >= 0 else "neg"
            bars.append(
                '<div class="bar-item">'
                f'<div class="bar-name">{_esc(short)}<small>2026 {_esc(row.get("return_2026"))}</small></div>'
                '<div class="bar-pair"><div class="bar-track">'
                f'<div class="bar-fill {cls}" style="width:{width:.1f}%"></div></div></div>'
                f'<div class="bar-values">{_fmt_pct_signed(ann, 1)}</div>'
                "</div>"
            )
    table_html = (
        '<div class="table-wrap"><table><thead><tr>'
        '<th>标的</th><th class="num">年化收益</th><th class="num">年化波动</th>'
        '<th class="num">最大回撤</th><th class="num">2026 年</th><th class="num">夏普</th>'
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )
    detail = (
        f'<div class="note">{_esc(real_ref.get("conclusion"))}</div>'
        f'<p class="muted small">{_esc(real_ref.get("note"))}</p>'
        + table_html
    )
    return f"""
<section class="subsection" id="real-data">
  <div class="section-head"><div><h2>真实数据结论与风险提示（历史不代表未来）</h2>
  <p>真实指数基金复权净值（天天基金/东方财富，截至 2026-12-31）；历史业绩不代表未来，不构成投资建议。</p></div></div>
  <div class="note"><strong>关键结论：</strong>科创板/创业板是「高波动、高回撤、长期从高点买入可能亏钱」的高 Beta 资产，只能作为严格低估才买的小仓位卫星；红利+美股（+债券/货币压舱石）是数据支持的核心。</div>
  <div class="chart-panel"><h3>真实数据年化收益（截至 2026-12-31）</h3>
  <p class="chart-sub">横向条 = 年化收益，绿色正收益、红色负收益；2026 年收益与波动/回撤/夏普见折叠明细表。</p>
  <div class="bar-chart">{''.join(bars)}</div></div>
  {_fold("查看说明：完整真实数据结论、风险提示与数据表", detail, hint="表格 · 真实数据")}
</section>
"""


def _render_gold_heatmap(cycle: Mapping[str, Any]) -> str:
    assets = cycle.get("assets") or {}
    gold = cycle.get("gold") or {}
    corr10 = gold.get("correlations_10y") or {}
    corr5 = gold.get("correlations_2022_2026") or {}
    names = {
        code: (info.get("name") if isinstance(info, Mapping) else code)
        for code, info in assets.items()
    }
    peers = ["510880", "515080", "512890", "159915", "588000", "513100", "513500", "511010", "511880"]
    cells: list[str] = []
    for peer in peers:
        c10 = corr10.get(peer)
        c5 = corr5.get(peer)
        if c10 is None and c5 is None:
            continue
        base = c10 if c10 is not None else c5
        try:
            value = float(base)
            strength = int(min(abs(value), 1.0) * 65)
            color = (
                f"color-mix(in srgb, var(--negative) {strength}%, var(--surface))"
                if value >= 0
                else f"color-mix(in srgb, var(--positive) {strength}%, var(--surface))"
            )
        except (TypeError, ValueError):
            color = "var(--surface-2)"
        label = str(names.get(peer, peer)).replace("（", "<br>").split("<br>")[0]
        c5_text = f"{float(c5):.2f}" if c5 is not None else "—"
        c10_text = f"{float(c10):.2f}" if c10 is not None else "—"
        cells.append(
            f'<div class="heat-cell" style="background:{color}">'
            f'<span class="h-label">{_esc(label)}</span>'
            f"<strong>{c10_text}</strong>"
            f'<span class="h-label">5y {c5_text}</span>'
            "</div>"
        )
    if not cells:
        return ""
    return (
        '<div class="chart-panel"><h3>黄金 518880 与资产相关性热力图</h3>'
        '<p class="chart-sub">大数字 = 2016–2026 日收益相关性，小字 = 2022–2026；红色越高正相关，绿色越负相关（分散效果）。</p>'
        f'<div class="heatmap">{"".join(cells)}</div>'
        '<div class="heat-legend"><span>负相关（更分散）</span><span class="heat-scale"></span><span>正相关</span></div></div>'
    )


def _render_annual_returns_chart(cycle: Mapping[str, Any]) -> str:
    assets = cycle.get("assets") or {}
    years_set: set[str] = set()
    for info in assets.values():
        if isinstance(info, Mapping) and info.get("available"):
            years_set.update(str(y) for y in (info.get("annual_returns") or {}).keys())
    if not years_set:
        return ""
    try:
        year = max(years_set, key=lambda y: int(y))
    except ValueError:
        year = sorted(years_set)[-1]
    rows: list[tuple[str, float]] = []
    for code, info in assets.items():
        if not isinstance(info, Mapping) or not info.get("available"):
            continue
        ret = (info.get("annual_returns") or {}).get(year)
        if ret is None:
            continue
        rows.append((str(info.get("name") or code), _safe_float(ret)))
    if not rows:
        return ""
    max_abs = max([abs(v) for _, v in rows] + [0.05])
    cols: list[str] = []
    for name, ret in rows:
        frac = min(abs(ret) / max_abs, 1.0)
        height = 8 + frac * 82
        cls_attr = ' class="year-col neg"' if ret < 0 else ' class="year-col"'
        short = name.replace("（", " ").split(" ")[0]
        cols.append(
            f'<div{cls_attr}>'
            f'<span class="yc-val">{_fmt_pct_signed(ret, 1)}</span>'
            f'<span class="yc-bar" style="height:{height:.0f}px"></span>'
            f'<span class="yc-label">{_esc(short)}<br>{_esc(name.split("（")[1].rstrip("）") if "（" in name else "")}</span>'
            "</div>"
        )
    return (
        f'<div class="chart-panel"><h3>{_esc(year)} 年度收益柱状（真实复权净值）</h3>'
        '<p class="chart-sub">红色 = 负收益，主色 = 正收益；各基金按实际可得年份统计；历史不代表未来。</p>'
        f'<div class="year-columns" role="img" aria-label="{_esc(year)} 年度收益柱状图">{"".join(cols)}</div></div>'
    )


def render_cycle_preview_charts(cycle: Mapping[str, Any]) -> str:
    """10 年周期/真实回测的可复用图表区（供 forecast / research 页面使用）。"""
    if not isinstance(cycle, Mapping):
        return ""
    assets = cycle.get("assets") or {}
    model_bt = cycle.get("model_backtests") or {}
    bars: list[str] = []
    values: list[float] = []
    for code, info in assets.items():
        if not isinstance(info, Mapping) or not info.get("available"):
            continue
        full = info.get("full") or {}
        short = info.get("short_2022_2026") or {}
        lv, sv = full.get("annualized_return"), short.get("annualized_return")
        if lv is not None:
            values.append(_safe_float(lv))
        if sv is not None:
            values.append(_safe_float(sv))
    max_abs = max([abs(v) for v in values] + [0.05])
    for code, info in assets.items():
        if not isinstance(info, Mapping) or not info.get("available"):
            continue
        full = info.get("full") or {}
        short = info.get("short_2022_2026") or {}
        bars.append(
            _bar_item(
                str(info.get("name") or code),
                f"{code} · {info.get('group') or ''}",
                full.get("annualized_return"),
                short.get("annualized_return"),
                max_abs,
                long_label="长周期（2016 起/成立以来）年化",
                short_label="2022–2026 年化",
            )
        )
    model_bars: list[str] = []
    values_m: list[float] = []
    for mid, info in model_bt.items():
        if not isinstance(info, Mapping) or not info.get("available"):
            continue
        long = info.get("long") or {}
        short = info.get("short") or {}
        if long.get("annualized_return") is not None:
            values_m.append(_safe_float(long.get("annualized_return")))
        if short.get("annualized_return") is not None:
            values_m.append(_safe_float(short.get("annualized_return")))
    max_abs_m = max([abs(v) for v in values_m] + [0.05])
    for mid, info in model_bt.items():
        if not isinstance(info, Mapping) or not info.get("available"):
            continue
        long = info.get("long") or {}
        short = info.get("short") or {}
        model_bars.append(
            _bar_item(
                str(mid),
                str(info.get("name") or ""),
                long.get("annualized_return"),
                short.get("annualized_return"),
                max_abs_m,
                long_label="长窗口年化",
                short_label="2022–2026 短窗口年化",
            )
        )
    chart = ""
    if bars or model_bars:
        chart = (
            '<div class="chart-panel" id="cycle-chart"><h3>10 年周期柱状速览：长周期 vs 2022–2026 短窗口</h3>'
            '<p class="chart-sub">主色条 = 长周期年化，浅色条 = 2022–2026 短窗口年化；短窗口顺风不能线性外推到 10 年。</p>'
            '<div class="chart-grid">'
            f'<div class="chart-block"><h4>单指数真实年化</h4><div class="bar-chart">{"".join(bars)}</div></div>'
            f'<div class="chart-block"><h4>5 套模型真实回测年化</h4><div class="bar-chart">{"".join(model_bars)}</div></div>'
            '</div><div class="chart-legend"><span class="legend-item"><i class="legend-dot swatch"></i>长周期年化</span>'
            '<span class="legend-item"><i class="legend-dot swatch alt"></i>2022–2026 短窗口年化</span></div></div>'
        )
    return chart + _render_annual_returns_chart(cycle) + _render_gold_heatmap(cycle)


def _render_cycle_section(payload: Mapping[str, Any]) -> str:
    cycle = payload.get("cycle_analysis")
    if not isinstance(cycle, Mapping):
        return ""
    charts = render_cycle_preview_charts(cycle)
    full_detail = render_cycle_section_html(cycle)
    return f"""
<section class="subsection" id="cycle">
  <div class="section-head"><div><h2>10 年周期与真实回测</h2>
  <p>2016-01 ~ 2026-12 真实复权净值；各基金从实际成立/可得日起；历史不代表未来，不构成投资建议。</p></div></div>
  {charts}
  {_fold("查看说明：10 年周期完整数据表（单指数 / 周期分段 / 模型长短窗口回测 / 黄金相关性）", full_detail, hint="完整表格 · 可查数据")}
</section>
"""


def _render_gold_section(payload: Mapping[str, Any]) -> str:
    cycle = payload.get("cycle_analysis") or {}
    gold = (cycle.get("gold") or {}) if isinstance(cycle, Mapping) else {}
    full_g = gold.get("full") or {}
    short_g = gold.get("short_2022_2026") or {}
    assets = (cycle.get("assets") or {}) if isinstance(cycle, Mapping) else {}
    real_gold = assets.get("518880") or {}
    full_real = real_gold.get("full") or {}
    short_real = real_gold.get("short_2022_2026") or {}
    if full_real:
        full_g = full_real
    if short_real:
        short_g = short_real
    metrics = []
    if full_g:
        metrics.append(
            f'<div class="stat"><span>黄金 518880 长周期年化</span><strong>{_fmt_pct_signed(full_g.get("annualized_return"), 1)}</strong><span>最大回撤 {_fmt_pct_signed(full_g.get("max_drawdown") and -abs(full_g["max_drawdown"]), 1)}</span></div>'
        )
    if short_g:
        metrics.append(
            f'<div class="stat"><span>黄金 2022–2026 年化</span><strong>{_fmt_pct_signed(short_g.get("annualized_return"), 1)}</strong><span>最大回撤 {_fmt_pct_signed(short_g.get("max_drawdown") and -abs(short_g["max_drawdown"]), 1)}</span></div>'
        )
    metrics.append(
        '<div class="stat"><span>配置上限</span><strong>5%</strong><span>仅 10a / 10c 各 5% 小仓位避险卫星</span></div>'
    )
    detail = (
        '<div class="note"><strong>黄金（518880）真实指标与相关性：</strong>黄金无股息/利息、无 PE 估值，不编造估值；'
        f'2022–2026 真实年化 {_fmt_pct_signed(short_g.get("annualized_return"), 1)}、年化波动 {_fmt_pct(short_g.get("annualized_volatility"), 1)}、'
        f'最大回撤 {_fmt_pct_signed(short_g.get("max_drawdown") and -abs(short_g["max_drawdown"]), 1)}；'
        f'长周期（{_esc(full_g.get("start") or "2016-01")}~{_esc(full_g.get("end") or "2026-12")}）年化 {_fmt_pct_signed(full_g.get("annualized_return"), 1)}。'
        '黄金无 PE/PB 不参与估值均值回归，base/mean_reversion/undervalued 三情景下预期收益一致；不重仓、不追高。'
        '详见下方「10 年周期视角」中的黄金相关性与真实指标表。</div>'
    )
    return f"""
<section class="subsection" id="gold">
  <div class="section-head"><div><h2>黄金 5% 卫星仓位（518880）</h2>
  <p>黄金无股息/利息、无 PE/PB，不参与估值分位回归；仅用长期名义年化假设与真实波动/相关性，不重仓、不追高。</p></div></div>
  <div class="stats">{''.join(metrics)}</div>
  {_fold("查看说明：黄金真实指标与相关性说明", detail, hint="指标 · 相关性")}
</section>
"""


def _render_assumptions(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    if not results:
        return ""
    first = results[0]
    rows: list[str] = []
    for item in first.get("assumptions_summary", []):
        sr = item.get("scenario_returns", {})
        rng = item.get("expected_return_range", {})
        blocks = item.get("building_blocks", {})
        included = bool(item.get("included_in_mean_reversion", False))
        adj_cfg = item.get("valuation_adjustment") or {}
        if included:
            mr_label = "纳入（included_in_mean_reversion=true）"
        elif adj_cfg.get("informational_only"):
            mr_label = "不纳入，仅展示（included_in_mean_reversion=false）"
        else:
            mr_label = "不适用（included_in_mean_reversion=false）"
        rows.append(
            "<tr>"
            f"<td><strong>{_esc(item.get('key'))}</strong><div class=\"muted small\">{_esc(item.get('display_name'))}</div></td>"
            f"<td class=\"num\">{_fmt_pct(sr.get('base'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct(rng.get('min'), 2)} ~ {_fmt_pct(rng.get('max'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct(item.get('volatility'))}</td>"
            f"<td class=\"small\">{_esc(mr_label)}</td>"
            f"<td class=\"small\">{_esc(json.dumps(blocks, ensure_ascii=False))}</td>"
            f"<td class=\"small\">{_esc(item.get('source'))}<div class=\"muted\">{_esc(item.get('notes'))}</div></td>"
            "</tr>"
        )
    detail = f"""
<div class="section-head"><div><h2>前瞻收益假设与来源（2027-01-01，含黄金假设与估值调整说明）</h2>
<p>透明 building blocks：股息率 + 盈利增长 + 估值变化 + 风险折价 / YTM + 利率变化 / 货币市场收益率；黄金使用长期名义年化假设。</p></div></div>
<div class="table-wrap"><table><thead><tr>
  <th>资产类别/子类</th><th class="num">基准年化</th><th class="num">情景区间</th>
  <th class="num">假设波动</th><th>估值均值回归</th><th>building blocks</th><th>来源/说明</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
"""
    return f'<section class="subsection" id="assumptions">{_fold("查看说明：前瞻收益假设与来源（building blocks / 黄金假设 / 估值调整）", detail, hint="假设细则 · 来源")}</section>'


def _render_methodology(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    first = results[0] if results else {}
    method = first.get("method") or {}
    risk_notes = payload.get("risk_notes") or []
    methodology = payload.get("methodology") or ""
    disclaimer = payload.get("disclaimer") or DISCLAIMER
    method_items = [
        ("分布", "Student-t 肥尾（df={}）".format(method.get("degrees_of_freedom", "-"))),
        ("步长", "月度步长 · 每年 {} 步".format(method.get("steps_per_year", "-"))),
        ("模拟次数 / seed", "{} 次 / seed={}".format(payload.get("runs"), payload.get("seed"))),
        ("情景混合", "按 bear/base/bull 情景权重加权" if method.get("scenario_weighted") else "未加权"),
        ("历史窗口", str(method.get("historical_nav_window") or "10 年真实 NAV")),
        ("估值模式", str(method.get("valuation_mode") or "mean_reversion")),
    ]
    method_html = "".join(
        f'<div class="method-item"><span>{_esc(k)}</span><strong>{_esc(v)}</strong></div>'
        for k, v in method_items
    )
    risk_html = "".join(f"<li>{_esc(note)}</li>" for note in risk_notes)
    description = method.get("description") or ""
    detail = f"""
<div class="chart-panel">
  <h3>方法参数</h3>
  <div class="method-grid">{method_html}</div>
  <p class="small muted">{_esc(description)}</p>
  {f'<div class="note"><strong>透明方法论：</strong>{_esc(methodology)}</div>' if methodology else ""}
</div>
<div class="chart-panel">
  <h3>风险提示（{len(risk_notes)} 条）</h3>
  <ul class="risk-list">{risk_html}</ul>
</div>
"""
    return f"""
<section class="subsection" id="methodology">
  <div class="section-head"><div><h2>蒙特卡洛方法与免责声明</h2>
  <p>Student-t 肥尾蒙特卡洛 · 月度步长 · 概率推演不是预测或承诺；方法与风险提示折叠在下方。</p></div></div>
  {_fold("查看说明：蒙特卡洛方法参数、完整方法论与风险提示（" + str(len(risk_notes)) + " 条）", detail, hint="方法 · 风险 · 免责声明")}
  <p class="disclaimer">{_esc(disclaimer)}</p>
</section>
"""


def _planner_models_payload(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    years = list(payload.get("years", [1, 3, 5, 10]))
    planner_models: list[dict[str, Any]] = []
    for result in results:
        model = result.get("model", {})
        target = _safe_float(model.get("target_annual_return"))
        rates: dict[str, dict[str, float | None]] = {}
        for year in years:
            yk = str(year)
            central = (result.get("expected_annual_return_by_horizon") or {}).get(yk)
            if central is None:
                central = result.get("expected_annual_return")
            scenarios_rates: dict[str, float | None] = {}
            for scenario in ("bull", "base", "bear"):
                item = result.get("scenarios", {}).get(scenario, {})
                r = (item.get("valuation_adjusted_expected_return_by_horizon") or {}).get(yk)
                if r is None:
                    r = (item.get("expected_return_by_horizon") or {}).get(yk)
                if r is None:
                    r = item.get("expected_return")
                scenarios_rates[scenario] = r
            rates[yk] = {"central": central, **scenarios_rates}
        probs: dict[str, dict[str, Any]] = {}
        for year in years:
            horizon = (result.get("horizons") or {}).get(str(year), {})
            target_probs = horizon.get("target_probabilities") or {}
            probs[str(year)] = {
                "target_prob": target_probs.get(f"{target:g}%"),
                "target_probs": target_probs,
                "below_principal": horizon.get("below_principal_probability", horizon.get("loss_probability")),
            }
        planner_models.append(
            {
                "id": str(model.get("id")),
                "name": str(model.get("name")),
                "target": target,
                "rates": rates,
                "probs": probs,
            }
        )
    return planner_models


def _required_monthly(goal: float, initial: float, years: int, annual: float | None) -> float | None:
    if annual is None:
        return None
    if goal <= 0 or years <= 0:
        return None
    rate = annual
    if rate <= -1:
        return None
    n = years * 12
    monthly_rate = (1.0 + rate) ** (1.0 / 12.0) - 1.0
    future_initial = initial * (1.0 + monthly_rate) ** n
    need = max(0.0, goal - future_initial)
    if abs(monthly_rate) < 1e-12:
        return need / n
    factor = ((1.0 + monthly_rate) ** n - 1.0) / monthly_rate
    if factor <= 0:
        return 0.0
    return need / factor


def _fmt_money(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:,.2f}"


def _render_planner(payload: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    if not results:
        return ""
    planner_models = _planner_models_payload(payload, results)
    first = planner_models[0]
    default_years = 10 if "10" in (first.get("rates") or {}) else max(int(y) for y in (first.get("rates") or {"1": {}}))
    default_goal = 1000000.0
    default_initial = 0.0
    rate_info = (first.get("rates") or {}).get(str(default_years), {})
    result_cards: list[str] = []
    for key, label in (("central", "中枢（含估值调整）"), ("bull", "乐观 bull"), ("base", "基准 base"), ("bear", "保守 bear")):
        monthly = _required_monthly(default_goal, default_initial, default_years, rate_info.get(key))
        result_cards.append(
            f'<div class="planner-result"><span>{_esc(label)} · 年化 {_fmt_pct(rate_info.get(key), 2)}</span>'
            f'<strong>{_esc(_fmt_money(monthly))} 元/月</strong>'
            f'<small>目标 {_fmt_money(default_goal)} 元 · {default_years} 年 · 初始 {_fmt_money(default_initial)} 元</small></div>'
        )
    model_options = "".join(
        f'<option value="{_esc(m["id"])}">{_esc(m["id"])} · {_esc(m["name"])}（目标档位 {m["target"]:g}%）</option>'
        for m in planner_models
    )
    year_options = "".join(
        f'<option value="{year}"{" selected" if int(year) == default_years else ""}>{year} 年</option>'
        for year in payload.get("years", [1, 3, 5, 10])
    )
    default_ctx = first.get("probs", {}).get(str(default_years), {})
    data_json = json.dumps(planner_models, ensure_ascii=False).replace("</", "<\\/")
    script = f"""
<script>
(function () {{
  'use strict';
  var DATA = {data_json};
  var byId = function (id) {{ return document.getElementById(id); }};
  var modelEl = byId('planner-model');
  var goalEl = byId('planner-goal');
  var yearsEl = byId('planner-years');
  var initialEl = byId('planner-initial');
  var monthlyEl = byId('planner-monthly');
  var formEl = byId('planner-form');
  var outputEl = byId('planner-results');
  var contextEl = byId('planner-context');
  if (!modelEl || !goalEl || !yearsEl || !outputEl) return;
  function num(el, fallback) {{
    var v = Number(el && el.value);
    return Number.isFinite(v) ? v : fallback;
  }}
  function pct(v, digits) {{
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return '-';
    return (Number(v) * 100).toFixed(digits === undefined ? 2 : digits) + '%';
  }}
  function money(v) {{
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—';
    return Number(v).toLocaleString('zh-CN', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
  }}
  function monthlyRate(annual) {{
    return Math.pow(1 + annual, 1 / 12) - 1;
  }}
  function requiredMonthly(goal, initial, years, annual) {{
    if (annual === null || annual === undefined || !Number.isFinite(Number(annual))) return null;
    if (!(goal > 0) || !(years > 0) || Number(annual) <= -1) return null;
    var n = Math.round(years * 12), r = monthlyRate(Number(annual));
    var fvInitial = initial * Math.pow(1 + r, n);
    var need = Math.max(0, goal - fvInitial);
    if (Math.abs(r) < 1e-12) return need / n;
    var factor = (Math.pow(1 + r, n) - 1) / r;
    return factor > 0 ? need / factor : 0;
  }}
  function futureValue(initial, monthly, years, annual) {{
    if (annual === null || annual === undefined || !Number.isFinite(Number(annual))) return null;
    if (!(years > 0) || Number(annual) <= -1) return null;
    var n = Math.round(years * 12), r = monthlyRate(Number(annual));
    if (Math.abs(r) < 1e-12) return initial + monthly * n;
    return initial * Math.pow(1 + r, n) + monthly * ((Math.pow(1 + r, n) - 1) / r);
  }}
  function findModel(id) {{
    for (var i = 0; i < DATA.length; i++) if (DATA[i].id === id) return DATA[i];
    return DATA[0];
  }}
  function render() {{
    var model = findModel(modelEl.value);
    var goal = num(goalEl, 1000000);
    var initial = Math.max(0, num(initialEl, 0));
    var years = Math.max(1, Math.round(num(yearsEl, 10)));
    var yearKey = String(years);
    var rates = (model.rates && (model.rates[yearKey] || model.rates[String(Object.keys(model.rates)[0])])) || {{}};
    var manual = monthlyEl && monthlyEl.value !== '' ? Number(monthlyEl.value) : null;
    var hasManual = manual !== null && Number.isFinite(manual) && manual >= 0;
    var items = [
      ['central', '中枢（含估值调整）'],
      ['bull', '乐观 bull'],
      ['base', '基准 base'],
      ['bear', '保守 bear']
    ];
    var html = '';
    items.forEach(function (pair) {{
      var key = pair[0], label = pair[1];
      var annual = rates[key];
      var monthly = requiredMonthly(goal, initial, years, annual);
      var projected = hasManual ? futureValue(initial, manual, years, annual) : null;
      html += '<div class="planner-result"><span>' + label + ' · 年化 ' + pct(annual, 2) + '</span>';
      if (hasManual) {{
        html += '<strong>' + money(projected) + ' 元</strong><small>按每月定投 ' + money(manual) + ' 元估算的期末资产（' + years + ' 年）</small>';
      }} else {{
        html += '<strong>' + money(monthly) + ' 元/月</strong><small>目标 ' + money(goal) + ' 元 · ' + years + ' 年 · 初始 ' + money(initial) + ' 元</small>';
      }}
      html += '</div>';
    }});
    outputEl.innerHTML = html;
    if (contextEl) {{
      var p = (model.probs && model.probs[yearKey]) || {{}};
      var targetText = model.target + '%';
      var targetProb = p.target_prob;
      var below = p.below_principal;
      contextEl.textContent = model.id + ' · ' + model.name + '：' + years + ' 年 P(≥目标档位 ' + targetText + ') ' + pct(targetProb, 1) + '，10 年/该期限低于本金概率 ' + pct(below, 1) + '。';
    }}
  }}
  if (formEl) formEl.addEventListener('submit', function (ev) {{ ev.preventDefault(); render(); }});
  [modelEl, goalEl, yearsEl, initialEl, monthlyEl].forEach(function (el) {{
    if (el) el.addEventListener('change', render);
  }});
  var resetBtn = byId('planner-reset');
  if (resetBtn) resetBtn.addEventListener('click', function () {{
    if (monthlyEl) monthlyEl.value = '';
    render();
  }});
  render();
}})();
</script>"""
    return f"""
<section class="subsection" id="planner">
  <div class="section-head"><div><h2>目标规划计算器（本地估算，不构成承诺）</h2>
  <p>基于与前瞻预测相同的年化假设做数学反推：每月定投 = (目标 - 初始资金×(1+r)^n) / 年金因子，r 为月度收益率、n 为月数。不含税费、申赎与跟踪误差；仅研究演示，不代表未来收益。</p></div></div>
  <div class="planner-card">
    <form id="planner-form" class="planner-form" novalidate>
      <label class="field"><span>模型</span><select id="planner-model" name="model">{model_options}</select></label>
      <label class="field"><span>目标金额（元）</span><input id="planner-goal" name="goal" type="number" min="1" step="10000" value="1000000" inputmode="decimal"></label>
      <label class="field"><span>投资年限</span><select id="planner-years" name="years">{year_options}</select></label>
      <label class="field"><span>初始资金（元）</span><input id="planner-initial" name="initial" type="number" min="0" step="10000" value="0" inputmode="decimal"></label>
      <label class="field"><span>每月定投（留空=反推；填写=估算终值）</span><input id="planner-monthly" name="monthly" type="number" min="0" step="100" placeholder="留空则反推月定投" inputmode="decimal"></label>
    </form>
    <div class="planner-actions">
      <button class="btn" id="planner-submit" type="button" onclick="document.getElementById('planner-form').dispatchEvent(new Event('submit', {{cancelable:true,bubbles:true}}))">计算</button>
      <button class="btn ghost" id="planner-reset" type="button">清空月定投</button>
      <span class="muted small">年化假设取自所选模型该期限的「含估值调整预期年化」与 bull/base/bear 情景区间。</span>
    </div>
    <div class="planner-results" id="planner-results">{''.join(result_cards)}</div>
    <p class="planner-note" id="planner-context">{_esc(first.get("id"))} · {_esc(first.get("name"))}：{default_years} 年 P(≥目标档位 {first.get("target"):g}%) {_fmt_pct(default_ctx.get("target_prob"), 1)}，该期限低于本金概率 {_fmt_pct(default_ctx.get("below_principal"), 1)}。</p>
    <p class="planner-note">说明：计算器只做目标金额/月定投的确定性数学换算（与 forecast.py 中 required_monthly_contribution 同口径），不改变也不替代前瞻预测的蒙特卡洛概率分布；结果仅用于研究学习，不构成投资建议。</p>
  </div>
</section>
{script}
"""


def _inject_forecast_read_guides(body: str) -> str:
    """在主要图表/区块顶部加一行「怎么读」+ 结论标签（保留全部折叠明细）。"""
    guides = {
        "forecast": ("先看关键结论与页面概览 KPI，再按 1/3/5/10 年区间与概率条读图。", "结论：目标档位是命名非承诺，概率推演非预测"),
        "models": ("每张模型卡片先看堆叠权重，再看 10 年区间条（p5~p95）、中位与 P(≥目标)。", "结论：目标档位非承诺，中位更接近现实预期"),
        "horizons": ("区间条越宽=不确定性越大；竖线=中位，目标线=目标档位；概率条看达标概率。", "结论：期限越长区间越宽"),
        "valuation": ("指针越靠右=历史估值分位越高；≥70% 高估别追高，≤30% 低估可按规则小仓。", "结论：红利高估 · 创业板低估 · 科创50 中性"),
        "valuation-adjustment": ("柱/值为估值分位向 50% 中位回归带来的年化拖累或增益；美股不纳入。", "结论：高估拖累、低估增益，美股仅展示"),
        "valuation-scenarios": ("同一模型在基准/估值回归/低估三情景下的 10 年概率对比；低估是假设非预测。", "结论：三情景只改变红利/创业板/科创50"),
        "scenarios": ("bull/base/bear 三情景看区间与中位；权重不同，不是预测或承诺。", "结论：三情景预期收益差异来自假设"),
        "real-data": ("柱高=年化收益，热力图越红越同步；历史不代表未来。", "结论：红利+美股+债券/货币是数据支持核心"),
        "cycle": ("对比长周期（2016 起）与 2022–2026 短窗口，避免把短窗口高收益线性外推。", "结论：看长周期与短窗口差异"),
        "gold": ("黄金仅 10a/10c 各 5% 避险卫星；看真实波动/回撤，不重仓不追高。", "结论：5% 小仓位卫星，不重仓"),
        "planner": ("输入目标金额/年限/初始资金；留空月定投可反推每月需投入，按假设估算非承诺。", "结论：估算受假设影响，非收益承诺"),
        "methodology": ("方法参数与风险提示折叠在下方；概率推演不是预测或承诺。", "结论：方法透明、假设可审计"),
    }
    for anchor, (text, conclusion) in guides.items():
        guide = (
            f'<div class="read-guide"><strong>怎么读：</strong>{html.escape(text)}'
            f'<span class="conclusion-tag">{html.escape(conclusion)}</span></div>'
        )
        pattern = re.compile(r'(<section[^>]*\bid="' + re.escape(anchor) + r'"[^>]*>)', re.S)
        body = pattern.sub(lambda m: m.group(1) + guide, body, count=1)
    return body


def render_forecast_page(payload: Mapping[str, Any]) -> str:
    """渲染独立静态页面 forecast.html（新设计系统，保留全部原有数据与锚点）。"""
    results = list(payload.get("models", []))
    if not results:
        body = """
<main class="site-wrap" id="main-content">
  <section class="card" id="forecast"><h2>前瞻预测</h2><p class="muted">暂无预测数据。</p></section>
</main>"""
        return page_shell(
            title="前瞻预测 / 情景与概率（1/3/5/10 年）· 基金投资研究",
            body_html=body,
            active="forecast.html",
            description="前瞻预测 1/3/5/10 年情景与概率（暂无预测数据）。",
        )
    valuation = payload.get("valuation") or {}
    hithink_section = render_hithink_section_html(
        payload.get("hithink_market") if isinstance(payload.get("hithink_market"), Mapping) else None,
        payload.get("hithink_valuation") if isinstance(payload.get("hithink_valuation"), Mapping) else None,
        payload.get("data_sources") if isinstance(payload.get("data_sources"), Mapping) else None,
        nav_snapshot=payload.get("hithink_nav") if isinstance(payload.get("hithink_nav"), Mapping) else None,
    )
    dividend_section = render_dividend_fund_section_html()
    first = results[0]
    hithink_fold = _fold(
        "查看说明：指数估值与分红完整明细表（含新浪行情链接、数据源与免责声明）",
        hithink_section,
        hint="完整表格 · 可查数据",
    )
    dividend_fold = _fold(
        "查看说明：021550.OF 红利默认标的完整资料（费率 / 分红 / 短历史对比 / 930955 说明）",
        dividend_section,
        hint="完整资料 · 可查数据",
    )
    body = f"""
<main class="site-wrap" id="main-content">
  {_render_hero(payload, results)}
  {page_toc(list(TOC_ITEMS))}
  {_render_overview_kpis(payload, results)}
  <section class="card" id="forecast">
    <div class="section-head">
      <div>
        <h2>前瞻预测 / 情景与概率（1 / 3 / 5 / 10 年）</h2>
        <p>关键结论：目标档位只是命名而非承诺；红利高估计入拖累、创业板低估触发 10%、科创50 未触发；美股仅展示不纳入均值回归。模拟 {_esc(payload.get("runs"))} 次，seed={_esc(payload.get("seed"))}。</p>
      </div>
    </div>
    {_fold("查看说明：用户偏好、条件卫星规则与当前状态", _render_conditional_note(payload), hint="偏好 · 条件卫星")}
  </section>
  {_render_model_cards(payload, results)}
  {_render_horizons(payload, results)}
  {_render_valuation_snapshot(valuation)}
  {_render_valuation_adjustment(first)}
  {_render_valuation_scenarios(payload, results)}
  {_render_market_scenarios(payload, results)}
  {_render_real_data(payload)}
  {_render_cycle_section(payload)}
  {_render_gold_section(payload)}
  {_render_planner(payload, results)}
  {hithink_fold}
  {dividend_fold}
  {_render_assumptions(payload, results)}
  {_render_methodology(payload, results)}
</main>"""
    body = _inject_forecast_read_guides(body)
    return page_shell(
        title="前瞻预测 / 情景与概率（1/3/5/10 年）· 基金投资研究",
        body_html=body,
        active="forecast.html",
        description="2027-01-01 前瞻预测：1/3/5/10 年模型目标档位与概率分布、估值均值回归三情景、10 年周期与真实回测、黄金 5% 卫星、021550.OF 红利标的、目标规划计算器与蒙特卡洛方法说明。",
    )
