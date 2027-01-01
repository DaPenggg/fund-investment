"""前瞻预测静态页/JSON 生成（用于 GitHub Pages 同步展示）。

独立运行：
    python3 scripts/build_forecast_page.py --out-dir site_dist

生成 ``forecast.html`` 与 ``forecast.json``；同时提供 ``render_forecast_section_html``
方便静态站点构建脚本把「预测/情景」板块内嵌到现有页面中。
所有结果均基于 ``data/forward_assumptions.json``、``data/valuation_snapshot.json`` 与本地
真实 NAV 数据（默认 10 年 data/fund_universe_nav_10y.csv，不足处回退 5 年/假设），
视角固定为 2027-01-01，概率推演不是预测或承诺，不构成投资建议。
"""

from __future__ import annotations

import argparse
import copy
import html
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .forecast import DISCLAIMER, build_forecast, load_forward_assumptions
from .dividend_fund import build_dividend_fund_payload, render_dividend_fund_section_html
from .history_cycle import build_cycle_analysis, render_cycle_section_html
from .hithink import (
    build_data_sources,
    load_market_snapshot,
    load_nav_snapshot,
    load_valuation_snapshot,
    render_hithink_section_html,
)
from .model_portfolios import load_model_library
from .preference import (
    CONDITIONAL_NOTE,
    PREFERENCE_NOTE,
    REAL_DATA_CONCLUSION,
    REAL_DATA_NOTE,
    REAL_DATA_ROWS,
)
from .site_ui import (
    DESIGN_TOKENS_CSS,
    FAVICON_LINK,
    SITE_BASE_CSS,
    prob_bars_html,
    range_chart_html,
    THEME_EARLY_SCRIPT,
    THEME_TOGGLE_SCRIPT,
    page_toc,
    site_footer,
    site_nav,
)
from .valuation import evaluate_valuation

SCENARIO_LABELS = {"bull": "乐观 bull", "base": "基准 base", "bear": "保守 bear"}
VALUATION_MODE_ORDER = ("base", "mean_reversion", "undervalued")
VALUATION_MODE_LABELS = {
    "base": "基准情景（仅 building blocks，不额外叠加分位回归）",
    "mean_reversion": "估值回归情景（仅红利/创业板/科创50 按真实分位→10 年回归 50% 中位；美股不纳入）",
    "undervalued": "低估情景（仅红利/创业板/科创50 假设分位降至 25%；美股不纳入）",
}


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


def _horizon_scenario_payload(result: Mapping[str, Any], mode: str, year: int) -> dict[str, Any]:
    horizon = (result.get("horizons") or {}).get(str(year), {})
    ann = horizon.get("annualized_return", {})
    cum = horizon.get("cumulative_return", {})
    probs = horizon.get("target_probabilities", {})
    mdd = horizon.get("max_drawdown", {})
    model = result.get("model", {})
    return {
        "model_id": model.get("id"),
        "model_name": model.get("name"),
        "mode": mode,
        "year": year,
        "expected_return_by_horizon": (result.get("expected_annual_return_by_horizon") or {}).get(str(year)),
        "annualized_return": dict(ann),
        "cumulative_return": dict(cum),
        "target_probabilities": dict(probs),
        "loss_probability": horizon.get("loss_probability"),
        "below_principal_probability": horizon.get("below_principal_probability", horizon.get("loss_probability")),
        "max_drawdown": dict(mdd),
        "portfolio_adjustment": ((result.get("valuation_adjustment") or {}).get("portfolio_adjustment_by_year") or {}).get(str(year)),
    }


def build_forecast_payload(
    *,
    years: Sequence[int] = (1, 3, 5, 10),
    runs: int = 4000,
    seed: int = 42,
    assumptions_path: str | Path | None = None,
    nav_path: str | Path | None = None,
    metadata_path: str | Path | None = None,
    model_ids: Sequence[str] | None = None,
    valuation_scenario_runs: int | None = None,
    include_cycle: bool = True,
    cycle_analysis: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """生成所有模型组合的前瞻预测静态数据（含 10 年、估值三情景与周期视角）。"""
    assumptions = load_forward_assumptions(assumptions_path)
    library = load_model_library()
    wanted = set(model_ids) if model_ids else None
    models = [
        model
        for model in library.get("models", [])
        if wanted is None or str(model.get("id")) in wanted
    ]
    years_list = [int(y) for y in years]
    results = [
        build_forecast(
            model_id=str(model["id"]),
            library=library,
            assumptions=assumptions,
            years=years_list,
            runs=runs,
            seed=seed,
            nav_path=nav_path,
            metadata_path=metadata_path,
            valuation_mode="mean_reversion",
        )
        for model in models
    ]
    library_models = {str(model.get("id")): model for model in library.get("models", [])}
    for result in results:
        mid = str((result.get("model") or {}).get("id"))
        lib_model = library_models.get(mid)
        if lib_model is not None:
            result["model"]["target_tier_label"] = (
                f"目标档位 {float(lib_model.get('target_annual_return', 0)):g}%（命名/目标，非承诺）"
            )
            if lib_model.get("current_forecast"):
                result["model"]["current_forecast"] = copy.deepcopy(lib_model["current_forecast"])
    valuation = evaluate_valuation()
    scen_runs = int(valuation_scenario_runs or max(1200, min(2000, runs // 2)))
    sensitivity_year = 10 if 10 in years_list else max(years_list)
    by_mode: dict[str, list[dict[str, Any]]] = {}
    # base: 不额外叠加分位回归（building blocks）；mean_reversion: 复用主结果；undervalued: 假设 25%
    base_results = [
        build_forecast(
            model_id=str(model["id"]),
            library=library,
            assumptions=assumptions,
            years=[sensitivity_year],
            runs=scen_runs,
            seed=seed,
            nav_path=nav_path,
            metadata_path=metadata_path,
            valuation_mode="base",
        )
        for model in models
    ]
    undervalued_results = [
        build_forecast(
            model_id=str(model["id"]),
            library=library,
            assumptions=assumptions,
            years=[sensitivity_year],
            runs=scen_runs,
            seed=seed,
            nav_path=nav_path,
            metadata_path=metadata_path,
            valuation_mode="undervalued",
        )
        for model in models
    ]
    by_mode["base"] = [
        _horizon_scenario_payload(result, "base", sensitivity_year) for result in base_results
    ]
    by_mode["mean_reversion"] = [
        _horizon_scenario_payload(result, "mean_reversion", sensitivity_year)
        for result in results
        if str(sensitivity_year) in (result.get("horizons") or {})
    ]
    by_mode["undervalued"] = [
        _horizon_scenario_payload(result, "undervalued", sensitivity_year)
        for result in undervalued_results
    ]
    valuation_scenarios = {
        "year": sensitivity_year,
        "runs": scen_runs,
        "seed": seed,
        "modes": {
            mode: {
                "label": VALUATION_MODE_LABELS.get(mode, mode),
                "rows": by_mode.get(mode, []),
            }
            for mode in VALUATION_MODE_ORDER
        },
        "notes": (
            "基准情景为 building-block 原始情景；估值回归情景仅对红利（000015/000922/H30269）、创业板指（399006）与科创50（000688）"
            "使用 valuation_snapshot.json 真实 PE/PB 综合分位（蛋卷基金指数估值 API，截至 2026-12-31/12-30）按期限敏感度向 50% 中位回归；"
            "低估情景仅假设上述纳入均值回归的风险资产分位降至 25%，为敏感性假设而非预测；"
            "美股纳斯达克100（NDX）与标普500（SP500）不纳入机械估值均值回归（included_in_mean_reversion=false），"
            "base/mean_reversion/undervalued 三情景下美股预期收益保持一致，PE/分位仅作信息展示与风险提示；"
            "黄金无 PE/PB，不参与估值分位回归，仅用长期名义年化假设。"
        ),
    }
    cycle_data = cycle_analysis
    if cycle_data is None and include_cycle:
        try:
            cycle_data = build_cycle_analysis(library=library)
        except Exception:
            cycle_data = None
    return {
        "view": assumptions.get("as_of", "2027-01-01"),
        "assumptions_as_of": assumptions.get("as_of"),
        "years": years_list,
        "runs": runs,
        "seed": seed,
        "valuation_scenario_runs": scen_runs,
        "models": results,
        "valuation": valuation,
        "valuation_scenarios": valuation_scenarios,
        "cycle_analysis": cycle_data,
        "preference_note": PREFERENCE_NOTE,
        "conditional_note": CONDITIONAL_NOTE,
        "dividend_fund": build_dividend_fund_payload(),
        "real_data_reference": {
            "note": REAL_DATA_NOTE,
            "conclusion": REAL_DATA_CONCLUSION,
            "rows": list(REAL_DATA_ROWS),
        },
        "risk_notes": list(assumptions.get("risk_notes", [])),
        "methodology": assumptions.get("methodology"),
        "hithink_market": load_market_snapshot(),
        "hithink_nav": load_nav_snapshot(),
        "hithink_valuation": load_valuation_snapshot(),
        "data_sources": build_data_sources(),
        "disclaimer": f"{assumptions.get('disclaimer', '')} {DISCLAIMER}".strip(),
    }


def _render_valuation_snapshot_html(valuation: Mapping[str, Any]) -> str:
    indices = valuation.get("indices") or {}
    if not indices:
        return ""
    parts = ['<h3 class="subsection-title" id="valuation-snapshot">真实估值快照与红利高估核实（来源/日期/原始值）</h3>']
    if valuation.get("dividend_high_valuation_confirmed"):
        codes = "、".join(valuation.get("high_valuation_dividend_codes") or [])
        parts.append(
            '<div class="note"><strong>真实数据核实：红利当前处于高估（{}</strong>）。'
            ' 用户提示「现在红利高估」得到真实历史估值分位支持；页面提示：红利估值分位较高，'
            '新增资金可分批/降低红利追高比例，等待估值回归；不擅自改 5 套模型目标权重。'
            ' 历史估值分位不代表未来，高估可能持续，均值回归时点不确定。</div>'.format(_esc(codes))
        )
    else:
        parts.append(
            '<div class="note"><strong>红利高估未能用真实估值数据核实（或数据 pending_data）</strong>：'
            '按用户提示作为可配置情景处理，不编造估值；可在 data/valuation_config.json 的 manual_overrides 手动填写。</div>'
        )
    parts.append(
        '<p class="muted small">分位口径：' + _esc(valuation.get("percentile_convention") or "percentile 为 0-1 历史估值分位（0=低估，1=高估）")
        + "。数据源：" + _esc(valuation.get("source") or "-")
        + "；快照日期 " + _esc(valuation.get("as_of") or "-") + "；抓取时间 " + _esc(valuation.get("fetched_at") or "-") + "。</p>"
    )
    parts.append(
        '<div class="table-wrap"><table><thead><tr>'
        "<th>指数</th><th>类别</th><th class=\"num\">PE</th><th class=\"num\">PB</th>"
        "<th class=\"num\">PE 分位</th><th class=\"num\">PB 分位</th><th class=\"num\">综合分位(0-1)</th>"
        "<th>估值状态</th><th>as_of</th><th>来源/备注</th>"
        "</tr></thead><tbody>"
    )
    for code, info in indices.items():
        pct = info.get("percentile")
        parts.append(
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
    parts.append("</tbody></table></div>")
    us_items = [
        info for info in indices.values() if str(info.get("kind") or "").lower() == "us"
    ]
    if us_items:
        us_text = "；".join(
            f"{info.get('index_name')}（{info.get('code')}）PE {info.get('pe') if info.get('pe') is not None else 'N/A'}、"
            f"综合分位 {_fmt_pct(info.get('percentile'), 1)}（{info.get('label') or info.get('state') or '中性'}）"
            for info in us_items
        )
        parts.append(
            '<div class="note"><strong>美股估值信息（仅展示与风险提示，美股不纳入均值回归）：</strong>'
            + _esc(us_text)
            + '。美股长期盈利增长与估值中枢可能漂移、历史分位样本窗口较短，机械估值均值回归会系统性偏离，'
            '因此 <code>included_in_mean_reversion=false</code>：前瞻预期收益只用 building-block 基础假设，'
            'base / mean_reversion / undervalued 三情景下美股预期收益一致，PE/分位仅提示不进入主分布；'
            '若当前 PE/分位偏高，仅提示关注估值与集中度风险，不做机械回归加减项。</div>'
        )
    parts.append(
        '<p class="muted small">条件卫星规则保持不变：创业板指（399006）/科创50（000688）历史估值分位 ≤ 30% 时配置，'
        '未触发/高估/pending 时权重转入货币指数。当前真实数据：'
        + _esc("；".join(
            f"{info.get('index_name')} {info.get('label')}（分位 {_fmt_pct(info.get('percentile'), 1)}）"
            for info in indices.values() if info.get("conditional")
        ))
        + '。</p>'
    )
    return "\n".join(parts)


def _render_valuation_adjustment_html(first_result: Mapping[str, Any]) -> str:
    val_adj = first_result.get("valuation_adjustment") or {}
    assets = val_adj.get("assets") or {}
    parts = ['<h3 class="subsection-title" id="valuation-adjustment">估值均值回归调整（仅红利/创业板/科创50；美股不纳入；透明公式，可配置于 data/forward_assumptions.json）</h3>']
    parts.append(
        '<div class="note"><strong>公式：</strong>' + _esc(val_adj.get("formula") or "")
        + '<br><strong>说明：</strong>' + _esc(val_adj.get("note") or "")
        + '<br><strong>美股不纳入均值回归：</strong>纳斯达克100（NDX）与标普500（SP500）标记 '
          '<code>included_in_mean_reversion=false</code>，当前 PE/分位仅作信息展示与风险提示，'
          '不按估值分位做均值回归加减项，base / mean_reversion / undervalued 三情景下美股预期收益一致；'
          '表中「假设纳入压力测试」仅供参考，不进入主分布。'
        + '<br>10 年预测对假设高度敏感，不是承诺；估值回归时点与幅度不确定，高估可能长期持续。</div>'
    )
    parts.append(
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
        parts.append(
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
    parts.append("</tbody></table></div>")
    return "\n".join(parts)


def _render_valuation_scenarios_html(payload: Mapping[str, Any]) -> str:
    scenarios = payload.get("valuation_scenarios") or {}
    modes = scenarios.get("modes") or {}
    year = scenarios.get("year", 10)
    if not modes:
        return ""
    parts = [
        f'<h3 class="subsection-title" id="valuation-scenarios">估值三情景敏感性：5 套模型持有 {year} 年 P(≥6%/8%/10%) 影响（基准 vs 估值回归 vs 低估）</h3>'
    ]
    parts.append(
        '<div class="note">基准 = 仅 building blocks；估值回归 = 仅红利/创业板/科创50 按当前真实分位与期限敏感度回归 50% 中位'
        '（红利高估拖累、创业板/科创50 按真实分位、黄金无 PE 不调整）；'
        '低估 = 仅假设红利/创业板/科创50 分位降至 25% 的敏感性情景（不是预测）；'
        '<strong>美股不纳入均值回归</strong>：纳斯达克100/标普500（included_in_mean_reversion=false）在三种估值情景下预期收益一致，'
        '仅展示 PE/分位与风险提示。'
        f' 模拟 {_esc(scenarios.get("runs"))} 次，seed={_esc(scenarios.get("seed"))}。</div>'
    )
    parts.append(
        '<details class="more-details"><summary>查看估值三情景敏感性完整数据表</summary>'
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
            parts.append(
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
    parts.append("</tbody></table></div></details>")
    parts.append(f'<p class="muted small">{_esc(scenarios.get("notes"))}</p>')
    return "\n".join(parts)


def _render_model_target_summary_html(payload: Mapping[str, Any]) -> str:
    results = list(payload.get("models", []))
    if not results:
        return ""
    cycle = payload.get("cycle_analysis") or {}
    backtests = cycle.get("model_backtests") or {}
    parts = [
        '<h3 class="subsection-title">模型目标档位 vs 当前估值下 10 年预期（目标档位是命名/目标，非承诺）</h3>'
    ]
    parts.append(
        '<div class="note"><strong>目标档位 ≠ 承诺收益：</strong>模型名中的 6%/8%/10% 只是目标档位/命名；'
        '当前估值下 10 年预期更可能落在下表「当前估值 10 年中位」附近，只有顺风/低估情景下才接近目标档位。'
        '同时列出 10 年真实回测（各基金从实际成立/可得日起，历史不代表未来）作为交叉验证；'
        '当前前瞻含估值均值回归（仅红利/创业板/科创50；美股 NDX/SP500 不纳入），4000 次 seed=42。</div>'
    )
    parts.append(
        '<details class="more-details"><summary>查看完整模型目标档位 / 10 年预期 / 回测数据表</summary>'
        '<div class="table-wrap"><table><thead><tr>'
        '<th>模型</th><th>目标档位（命名/非承诺）</th><th class="num">当前估值 10 年中位</th>'
        '<th class="num">10 年 p5~p95</th><th class="num">P(≥目标档位)</th>'
        '<th class="num">10 年末低于本金概率</th><th class="num">10 年真实回测年化</th>'
        '<th class="num">回测波动 / 最大回撤</th><th>目标档位说明</th>'
        '</tr></thead><tbody>'
    )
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
        if cf.get("summary_text"):
            summary_text = str(cf["summary_text"])
        else:
            summary_text = (
                f"目标档位 {target:g}% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 "
                f"{_fmt_pct(ann.get('p50'), 1)} 附近（p5~p95 {_fmt_pct(ann.get('p5'), 1)}~{_fmt_pct(ann.get('p95'), 1)}，"
                f"P(≥目标档位) {_fmt_pct(prob_target, 1)}）；仅顺风/低估情景下才接近目标。"
            )
        bt_ret = bt.get("annualized_return")
        bt_vol = bt.get("annualized_volatility")
        bt_mdd = bt.get("max_drawdown")
        bt_text = "-"
        if bt_ret is not None:
            bt_text = f"{float(bt_ret) * 100:+.2f}%"
        bt_risk = "-"
        if bt_vol is not None and bt_mdd is not None:
            bt_risk = f"{_fmt_pct(bt_vol, 1)} / -{_fmt_pct(bt_mdd, 1)}"
        parts.append(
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
    parts.append("</tbody></table></div></details>")
    return "\n".join(parts)


def _render_mc_range_chart_html(payload: Mapping[str, Any]) -> str:
    """各模型最长期限蒙特卡洛年化 p5~p95 区间与中位（CSS 区间条，移动端自适应）。"""
    results = list(payload.get("models", []))
    if not results:
        return ""
    years = [int(y) for y in payload.get("years", [1, 3, 5, 10])]
    preferred = 10 if 10 in years else max(years) if years else 10
    raw_rows: list[tuple[str, str, float, float, float, float | None]] = []
    for result in results:
        model = result.get("model", {})
        horizons = result.get("horizons") or {}
        year_key = str(preferred) if str(preferred) in horizons else (str(max(int(k) for k in horizons)) if horizons else "")
        ann = ((horizons.get(year_key) or {}).get("annualized_return") or {})
        try:
            p5 = float(ann.get("p5"))
            p50 = float(ann.get("p50"))
            p95 = float(ann.get("p95"))
        except (TypeError, ValueError):
            continue
        try:
            target = float(model.get("target_annual_return"))
            if abs(target) > 1:
                target = target / 100.0
        except (TypeError, ValueError):
            target = None
        raw_rows.append((str(model.get("id", "")), str(model.get("name", "")), p5, p50, p95, target))
    if not raw_rows:
        return ""
    refs = [0.0]
    for _mid, _name, p5, _p50, p95, target in raw_rows:
        refs.extend([p5, p95])
        if target is not None:
            refs.append(target)
    span = max(refs) - min(refs)
    if span <= 0:
        span = 0.05
    lo = min(refs) - span * 0.08
    hi = max(refs) + span * 0.08
    rows = []
    for mid, name, p5, p50, p95, target in raw_rows:
        rows.append({
            "label": f"{mid} {name}",
            "p5": p5,
            "p50": p50,
            "p95": p95,
            "target": target,
            "value_text": _fmt_pct(p50, 1),
            "title": f"{mid} {name}：p5 {_fmt_pct(p5, 1)} / 中位 {_fmt_pct(p50, 2)} / p95 {_fmt_pct(p95, 1)}" + (f" / 目标档位 {target:g}%" if target is not None else ""),
        })
    ticks = [f"{v * 100:.1f}%" for v in [lo, lo + (hi - lo) / 2, hi]]
    return (
        '<h3 class="subsection-title" id="mc-range-chart">10 年蒙特卡洛年化区间（p5~p95，中位 p50；肥尾模拟，非承诺）</h3>'
        '<div class="chart-card">'
        + range_chart_html(rows, lo=lo, hi=hi, aria_label=f"各模型持有 {preferred} 年年化收益蒙特卡洛区间图", ticks=ticks, legend=False)
        + '<div class="chart-legend mc-legend">'
        '<span><i class="legend-swatch band"></i>p5~p95 区间</span>'
        '<span><i class="legend-swatch median"></i>年化中位 p50</span>'
        '<span><i class="legend-swatch target"></i>目标档位（命名/非承诺）</span>'
        f'<span>期限：持有 {preferred} 年 · 模拟 {int(payload.get("runs", 0) or 0)} 次 · seed={_esc(payload.get("seed"))}</span>'
        '</div></div>'
    )


def _render_probability_bars_html(payload: Mapping[str, Any]) -> str:
    """10 年 P(年化≥6% / 8% / 10%) 达标概率条（每个模型一张小卡片）。"""
    results = list(payload.get("models", []))
    if not results:
        return ""
    years = [int(y) for y in payload.get("years", [1, 3, 5, 10])]
    preferred = 10 if 10 in years else max(years) if years else 10
    cards: list[str] = []
    for result in results:
        model = result.get("model", {})
        horizon = (result.get("horizons") or {}).get(str(preferred)) or {}
        probs = horizon.get("target_probabilities") or {}
        rows = []
        for key in ("6%", "8%", "10%"):
            try:
                value = float(probs.get(key))
            except (TypeError, ValueError):
                value = 0.0
            rows.append({
                "label": f"P(年化≥{key})",
                "value": value,
                "text": _fmt_pct(value, 1),
                "tone": "positive" if value >= 0.5 else "",
            })
        cards.append(
            '<div class="chart-card"><div class="chart-head"><h4>'
            f'{_esc(model.get("id"))} {_esc(model.get("name"))}</h4>'
            f'<span>持有 {preferred} 年 · 目标档位 {_esc(model.get("target_annual_return"))}%</span></div>'
            + prob_bars_html(rows, aria_label=f"{model.get('id')} 达标概率条", legend=False)
            + "</div>"
        )
    return (
        '<h3 class="subsection-title" id="probability-bars">10 年达标概率条（P(年化≥6% / 8% / 10%)）</h3>'
        '<div class="horizon-chart-grid">' + "".join(cards) + "</div>"
    )


def _horizon_domain(results: list[Mapping[str, Any]], years: list[int]) -> tuple[float, float]:
    refs = [0.0]
    for result in results:
        target = (result.get("model") or {}).get("target_annual_return")
        try:
            tv = float(target)
            if abs(tv) > 1:
                tv = tv / 100.0
            refs.append(tv)
        except (TypeError, ValueError):
            pass
        for year in years:
            ann = ((result.get("horizons") or {}).get(str(year)) or {}).get("annualized_return") or {}
            for key in ("p5", "p95"):
                try:
                    refs.append(float(ann.get(key)))
                except (TypeError, ValueError):
                    pass
    span = max(refs) - min(refs)
    if span <= 0:
        span = 0.05
    return min(refs) - span * 0.08, max(refs) + span * 0.08


def _render_scenario_chart_html(payload: Mapping[str, Any], primary_year: int) -> str:
    """三情景（bull/base/bear）年化收益区间对比图（每个模型一张小卡）。"""
    results = list(payload.get("models", []))
    if not results:
        return ""
    raw: dict[str, list[dict]] = {}
    refs = [0.0]
    for result in results:
        model = result.get("model", {})
        mid = str(model.get("id", ""))
        rows = []
        for scenario in ("bull", "base", "bear"):
            item = (result.get("scenarios") or {}).get(scenario, {})
            horizon = (item.get("horizons") or {}).get(str(primary_year), {})
            ann = horizon.get("annualized_return") or {}
            try:
                p5 = float(ann.get("p5"))
                p50 = float(ann.get("p50"))
                p95 = float(ann.get("p95"))
            except (TypeError, ValueError):
                continue
            rows.append({"scenario": scenario, "p5": p5, "p50": p50, "p95": p95})
            refs.extend([p5, p95])
        raw[mid] = rows
    if not any(raw.values()):
        return ""
    span = max(refs) - min(refs)
    if span <= 0:
        span = 0.05
    lo = min(refs) - span * 0.08
    hi = max(refs) + span * 0.08
    ticks = [f"{v * 100:.1f}%" for v in [lo, lo + (hi - lo) / 2, hi]]
    cards: list[str] = []
    names = {"bull": "乐观 bull", "base": "基准 base", "bear": "保守 bear"}
    for result in results:
        model = result.get("model", {})
        mid = str(model.get("id", ""))
        rows = [
            {
                "label": names.get(item["scenario"], item["scenario"]),
                "p5": item["p5"],
                "p50": item["p50"],
                "p95": item["p95"],
                "value_text": _fmt_pct(item["p50"], 1),
            }
            for item in raw.get(mid, [])
        ]
        if not rows:
            continue
        cards.append(
            '<div class="chart-card"><div class="chart-head"><h4>'
            f'{_esc(mid)} {_esc(model.get("name"))}</h4>'
            f'<span>持有 {primary_year} 年 · 三情景</span></div>'
            + range_chart_html(rows, lo=lo, hi=hi, aria_label=f"{mid} 三情景年化区间", ticks=ticks, legend=False)
            + "</div>"
        )
    return (
        f'<h3 class="subsection-title" id="scenario-chart">三情景对比（bull / base / bear，持有 {primary_year} 年；年化 p5~p95，中位）</h3>'
        '<div class="horizon-chart-grid">' + "".join(cards) + "</div>"
    )


def render_forecast_section_html(payload: Mapping[str, Any]) -> str:
    """渲染可内嵌的「前瞻预测 / 情景与概率」HTML 板块（不含外部依赖）。"""
    results = list(payload.get("models", []))
    years = list(payload.get("years", [1, 3, 5, 10]))
    if not results:
        return '<section class="card"><h2>前瞻预测</h2><p class="muted">暂无预测数据。</p></section>'
    horizon_years = [year for year in years if str(year) in results[0].get("horizons", {})]
    if not horizon_years:
        horizon_years = [max(years) if years else 10]
    primary_year = max(horizon_years)
    parts: list[str] = []
    parts.append('<section class="card" id="forecast">')
    parts.append(
        '<div class="section-head"><div><h2>前瞻预测 / 情景与概率（1 / 3 / 5 / 10 年）</h2>'
        f'<p>2027-01-01 前瞻视角 · 透明收益 building blocks + 估值分位均值回归（仅红利/创业板/科创50；美股不纳入）+ 10 年真实 NAV 波动/相关性（不足用假设）+ Student-t 肥尾蒙特卡洛 · '
        f'模拟 {int(payload.get("runs", 0))} 次，seed={_esc(payload.get("seed"))}</p></div></div>'
    )
    parts.append(
        '<details class="more-details"><summary>查看假设、风险与美股不纳入均值回归说明</summary>'
        '<div class="note"><strong>美股不纳入均值回归：</strong>纳斯达克100（NDX）与标普500（SP500）仅用 building-block 基础假设'
        '（股息/盈利增长/估值变化情景/风险折价），不做估值分位均值回归加减项（included_in_mean_reversion=false），'
        'base / mean_reversion / undervalued 三情景下美股预期收益保持一致；PE/分位仅作信息展示与风险提示。'
        '原因：美股长期盈利增长与估值中枢可能漂移、历史分位样本窗口较短，机械均值回归会系统性偏离。</div>'
        '<div class="note"><strong>10 年预测对假设高度敏感，不是承诺。</strong> 概率推演基于假设，不是对未来收益的预测或承诺，'
        "不构成投资建议；历史 NAV 表现与前瞻假设分开表述，不混淆。实际收益可能大幅偏离甚至为负。"
        ' 历史 2022–2026 是红利/美股/黄金相对顺风的窗口，不能把短窗口高收益线性外推到 10 年。</div>'
        '</details>'
    )
    parts.append(_render_mc_range_chart_html(payload))
    parts.append(_render_probability_bars_html(payload))
    parts.append(_render_model_target_summary_html(payload))
    parts.append('<details class="more-details"><summary>查看用户偏好范围说明</summary>'
                 f'<p class="muted small">{_esc(payload.get("preference_note") or PREFERENCE_NOTE)}</p></details>')
    valuation = payload.get("valuation") or {}
    if isinstance(valuation, Mapping) and valuation.get("indices"):
        parts.append(
            '<details class="more-details"><summary>查看条件卫星状态与触发规则</summary>'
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
        parts.append("</ul></div></details>")
    # 年份 tab（锚点）与各期限表格
    parts.append('<div class="tabs">' + "".join(
        f'<a href="#horizon-{year}">{year} 年</a>' for year in horizon_years
    ) + '</div>')
    h_lo, h_hi = _horizon_domain(results, horizon_years)
    h_ticks = [f"{v * 100:.1f}%" for v in [h_lo, h_lo + (h_hi - h_lo) / 2, h_hi]]
    for year in horizon_years:
        year_key = str(year)
        parts.append(
            f'<h3 class="subsection-title" id="horizon-{year}">持有 {year} 年预测对比（含 6%/8%/10% 达标概率与期末终值）</h3>'
        )
        h_rows = []
        for result in results:
            model = result.get("model", {})
            ann = ((result.get("horizons") or {}).get(year_key) or {}).get("annualized_return") or {}
            try:
                p5 = float(ann.get("p5"))
                p50 = float(ann.get("p50"))
                p95 = float(ann.get("p95"))
            except (TypeError, ValueError):
                continue
            try:
                target = float(model.get("target_annual_return"))
                if abs(target) > 1:
                    target = target / 100.0
            except (TypeError, ValueError):
                target = None
            h_rows.append({
                "label": f"{model.get('id')} {model.get('name')}",
                "p5": p5,
                "p50": p50,
                "p95": p95,
                "target": target,
                "value_text": _fmt_pct(p50, 1),
            })
        parts.append(
            '<div class="chart-card"><div class="chart-head">'
            f'<h4>持有 {year} 年年化收益区间（p5~p95 + 中位 + 目标档位）</h4>'
            '<span>区间越宽表示不确定性越大</span></div>'
            + range_chart_html(h_rows, lo=h_lo, hi=h_hi, aria_label=f"持有 {year} 年年化区间图", ticks=h_ticks, legend=False)
            + '<div class="chart-legend"><span><i class="legend-swatch band"></i>p5~p95</span>'
              '<span><i class="legend-swatch median"></i>中位 p50</span>'
              '<span><i class="legend-swatch target"></i>目标档位</span></div></div>'
        )
        parts.append(
            f'<details class="more-details"><summary>查看持有 {year} 年完整预测数据表（含 6%/8%/10% 达标概率与期末终值）</summary>'
            '<div class="table-wrap"><table><thead><tr>'
            "<th>模型</th><th>预期年化（bear~bull，building blocks）</th><th class=\"num\">含估值调整预期年化</th>"
            "<th class=\"num\">预期波动</th><th class=\"num\">年化 p5</th><th class=\"num\">年化中位 p50</th>"
            "<th class=\"num\">年化 p95</th><th class=\"num\">P(年化≥6%)</th><th class=\"num\">P(年化≥8%)</th>"
            "<th class=\"num\">P(年化≥10%)</th><th class=\"num\">亏损概率</th><th class=\"num\">期末终值中位（本金=1）</th>"
            "<th class=\"num\">最大回撤 p50/p95</th>"
            "</tr></thead><tbody>"
        )
        for result in results:
            model = result.get("model", {})
            horizon = result.get("horizons", {}).get(year_key, {})
            ann = horizon.get("annualized_return", {})
            cum = horizon.get("cumulative_return", {})
            probs = horizon.get("target_probabilities", {})
            mdd = horizon.get("max_drawdown", {})
            er = result.get("expected_annual_return_range", {})
            terminal_median = horizon.get("terminal_wealth", {}).get("p50")
            if terminal_median is None and cum.get("p50") is not None:
                terminal_median = 1.0 + float(cum.get("p50"))
            adj_er = (result.get("expected_annual_return_by_horizon") or {}).get(year_key)
            parts.append(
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
        parts.append("</tbody></table></div></details>")
    parts.append(_render_valuation_snapshot_html(valuation))
    if results:
        parts.append(_render_valuation_adjustment_html(results[0]))
    if payload.get("valuation_scenarios"):
        parts.append(_render_valuation_scenarios_html(payload))
    parts.append(_render_scenario_chart_html(payload, primary_year))
    parts.append(
        f'<h3 class="subsection-title" id="three-scenarios">三情景结果（bull / base / bear，持有 {primary_year} 年，含估值调整；仅红利/创业板/科创50，美股不纳入）</h3>'
    )
    parts.append('<details class="more-details"><summary>查看三情景完整数据表（bull / base / bear）</summary>'
                 '<div class="table-wrap"><table><thead><tr>'
                 "<th>模型</th><th>情景</th><th class=\"num\">权重</th><th class=\"num\">building block 预期年化</th>"
                 "<th class=\"num\">含估值调整预期年化</th><th class=\"num\">年化中位</th><th class=\"num\">累计中位</th>"
                 "<th class=\"num\">P(≥6%)</th><th class=\"num\">P(≥8%)</th><th class=\"num\">P(≥10%)</th>"
                 "<th class=\"num\">最大回撤 p50</th></tr></thead><tbody>")
    for result in results:
        model = result.get("model", {})
        for scenario in ("bull", "base", "bear"):
            item = result.get("scenarios", {}).get(scenario, {})
            horizon = item.get("horizons", {}).get(str(primary_year), {})
            ann = horizon.get("annualized_return", {})
            cum = horizon.get("cumulative_return", {})
            probs = horizon.get("target_probabilities", {})
            mdd = horizon.get("max_drawdown", {})
            adj_sc = (item.get("valuation_adjusted_expected_return_by_horizon") or {}).get(str(primary_year))
            parts.append(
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
    parts.append("</tbody></table></div></details>")

    real_ref = payload.get("real_data_reference") or {}
    if real_ref:
        parts.append('<h3 class="subsection-title" id="real-data">真实数据结论与风险提示（历史不代表未来）</h3>')
        parts.append(f'<div class="note">{_esc(real_ref.get("conclusion"))}</div>')
        parts.append(f'<p class="muted small">{_esc(real_ref.get("note"))}</p>')
        parts.append(
            '<div class="table-wrap"><table><thead><tr>'
            "<th>标的</th><th class=\"num\">年化收益</th><th class=\"num\">年化波动</th>"
            "<th class=\"num\">最大回撤</th><th class=\"num\">2026 年</th><th class=\"num\">夏普</th>"
            "</tr></thead><tbody>"
        )
        for row in real_ref.get("rows", []):
            parts.append(
                "<tr>"
                f"<td><strong>{_esc(row.get('asset'))}</strong></td>"
                f"<td class=\"num\">{_esc(row.get('annualized_return'))}</td>"
                f"<td class=\"num\">{_esc(row.get('annualized_volatility'))}</td>"
                f"<td class=\"num\">{_esc(row.get('max_drawdown'))}</td>"
                f"<td class=\"num\">{_esc(row.get('return_2026'))}</td>"
                f"<td class=\"num\">{_esc(row.get('sharpe'))}</td>"
                "</tr>"
            )
        parts.append("</tbody></table></div>")
    cycle = payload.get("cycle_analysis")
    if isinstance(cycle, Mapping):
        parts.append('<h3 class="subsection-title">10 年周期视角与短窗口偏差</h3>')
        parts.append(render_cycle_section_html(cycle))
    parts.append('<h3 class="subsection-title" id="assumptions">前瞻收益假设与来源（2027-01-01，含黄金假设与估值调整说明）</h3>')
    first = results[0]
    parts.append('<details class="more-details"><summary>查看完整前瞻假设与来源表</summary>'
                 '<div class="table-wrap"><table><thead><tr>'
                 "<th>资产类别/子类</th><th class=\"num\">基准年化</th><th class=\"num\">情景区间</th>"
                 "<th class=\"num\">假设波动</th><th>估值均值回归</th><th>building blocks</th><th>来源/说明</th>"
                 "</tr></thead><tbody>")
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
        parts.append(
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
    parts.append("</tbody></table></div></details>")
    parts.append(f'<p class="disclaimer">{_esc(payload.get("disclaimer") or DISCLAIMER)}</p>')
    parts.append("</section>")
    return "\n".join(parts)


def render_forecast_page(payload: Mapping[str, Any]) -> str:
    """渲染独立静态页面 forecast.html（统一设计系统、主题切换与站内导航）。"""
    section = render_forecast_section_html(payload)
    hithink_section = render_hithink_section_html(
        payload.get("hithink_market") if isinstance(payload.get("hithink_market"), Mapping) else None,
        payload.get("hithink_valuation") if isinstance(payload.get("hithink_valuation"), Mapping) else None,
        payload.get("data_sources") if isinstance(payload.get("data_sources"), Mapping) else None,
        nav_snapshot=payload.get("hithink_nav") if isinstance(payload.get("hithink_nav"), Mapping) else None,
    )
    dividend_section = render_dividend_fund_section_html()
    years = [int(y) for y in payload.get("years", [1, 3, 5, 10])]
    toc_items = [("forecast", "预测总览"), ("mc-range-chart", "蒙特卡洛区间"), ("probability-bars", "达标概率")]
    toc_items += [(f"horizon-{year}", f"{year} 年预测") for year in years]
    toc_items += [
        ("valuation-snapshot", "真实估值快照"),
        ("valuation-adjustment", "均值回归调整"),
        ("valuation-scenarios", "估值三情景"),
        ("scenario-chart", "三情景图"),
        ("three-scenarios", "牛/基准/熊"),
        ("real-data", "真实数据结论"),
        ("assumptions", "假设与来源"),
        ("hithink-market-section", "指数估值与分红"),
        ("dividend-fund-section", "红利默认标的"),
    ]
    extra_css = """
.mc-chart { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px 8px; overflow-x: auto; -webkit-overflow-scrolling: touch; scrollbar-width: thin; }
.mc-chart svg { display: block; width: 100%; min-width: 640px; height: auto; }
.mc-grid { stroke: var(--grid); stroke-width: 1; }
.mc-track { stroke: var(--surface-3); stroke-width: 3; stroke-linecap: round; }
.mc-range { stroke: var(--accent); stroke-width: 2; stroke-linecap: round; opacity: 0.7; }
.mc-zero { stroke: var(--border-strong); stroke-width: 1; stroke-dasharray: 4 4; }
.mc-label { fill: var(--text); font-size: 12px; font-weight: 600; font-family: var(--font-sans); }
.mc-value { fill: var(--accent); font-size: 12px; font-weight: 700; font-variant-numeric: tabular-nums; font-family: var(--font-sans); }
.mc-median { fill: var(--accent); stroke: var(--surface); stroke-width: 2; }
.mc-legend { display: flex; flex-wrap: wrap; gap: 6px 16px; color: var(--muted); font-size: 11.5px; padding: 6px 4px 2px; }
.mc-legend span { display: inline-flex; align-items: center; gap: 6px; }
.mc-swatch { display: inline-block; }
.mc-swatch.band { width: 18px; height: 8px; border-radius: 4px; background: var(--accent-soft); border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent); }
.mc-swatch.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--accent); }
#forecast .note + .note { margin-top: -4px; }
#forecast > .table-wrap { margin-top: 10px; }
.forecast-page .wrap { padding-top: 18px; }
@media (max-width: 720px) {
  .mc-chart { padding: 8px 8px 6px; }
  .mc-chart svg { min-width: 600px; }
}
"""
    body = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0d6e68">
<meta name="color-scheme" content="light dark">
<title>前瞻预测 / 情景与概率（1/3/5/10 年）· 基金投资研究</title>
{FAVICON_LINK}
{THEME_EARLY_SCRIPT}
<style>{DESIGN_TOKENS_CSS}{SITE_BASE_CSS}{extra_css}</style>
</head>
<body class="site-body forecast-page">
<a class="skip-link" href="#main-content">跳到主要内容</a>
{site_nav("forecast.html")}
<div id="main-content">
<main class="wrap">
  {page_toc(toc_items)}
  {section}
  {hithink_section}
  {dividend_section}
</main>
</div>
{site_footer("基金投资研究 · 前瞻预测静态页 · 2027-01-01 视角")}
{THEME_TOGGLE_SCRIPT}
</body>
</html>
"""
    return body


def write_forecast_pages(
    out_dir: str | Path,
    *,
    payload: Mapping[str, Any] | None = None,
    **payload_kwargs: Any,
) -> tuple[Path, Path]:
    """写出 forecast.html 与 forecast.json，返回两个路径。"""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    data = dict(payload) if payload is not None else build_forecast_payload(**payload_kwargs)
    html_path = directory / "forecast.html"
    json_path = directory / "forecast.json"
    html_path.write_text(render_forecast_page(data), encoding="utf-8")
    json_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return html_path, json_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成前瞻预测静态页 forecast.html / forecast.json")
    parser.add_argument("--out-dir", default="site_dist", help="输出目录，默认 site_dist")
    parser.add_argument("--years", nargs="+", type=int, default=[1, 3, 5, 10], help="期限（年），默认 1 3 5 10")
    parser.add_argument("--runs", type=int, default=4000, help="模拟次数，默认 4000")
    parser.add_argument("--seed", type=int, default=42, help="随机种子")
    parser.add_argument("--assumptions", default=None, help="前瞻假设文件")
    parser.add_argument("--nav", default=None, help="NAV CSV（默认 10 年数据）")
    parser.add_argument("--metadata", default=None, help="元数据 CSV")
    args = parser.parse_args(argv)
    payload = build_forecast_payload(
        years=args.years,
        runs=args.runs,
        seed=args.seed,
        assumptions_path=args.assumptions,
        nav_path=args.nav,
        metadata_path=args.metadata,
    )
    html_path, json_path = write_forecast_pages(args.out_dir, payload=payload)
    print(f"已生成: {html_path} 与 {json_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
