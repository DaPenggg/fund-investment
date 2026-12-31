"""前瞻预测静态页/JSON 生成（用于 GitHub Pages 同步展示）。

独立运行：
    python3 scripts/build_forecast_page.py --out-dir site_dist

生成 ``forecast.html`` 与 ``forecast.json``；同时提供 ``render_forecast_section_html``
方便静态站点构建脚本把「预测/情景」板块内嵌到现有页面中。
所有结果均基于 ``data/forward_assumptions.json`` 与本地 NAV 数据（真实数据接入后自动复用），
视角固定为 2027-01-01，概率推演不是预测或承诺，不构成投资建议。
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .forecast import DISCLAIMER, build_forecast, load_forward_assumptions
from .model_portfolios import load_model_library
from .preference import (
    CONDITIONAL_NOTE,
    PREFERENCE_NOTE,
    REAL_DATA_CONCLUSION,
    REAL_DATA_NOTE,
    REAL_DATA_ROWS,
)
from .valuation import evaluate_valuation

SCENARIO_LABELS = {"bull": "乐观 bull", "base": "基准 base", "bear": "保守 bear"}


def _fmt_pct(value: Any, digits: int = 1) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    return f"{number * 100:.{digits}f}%"


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def build_forecast_payload(
    *,
    years: Sequence[int] = (1, 3, 5),
    runs: int = 2000,
    seed: int = 42,
    assumptions_path: str | Path | None = None,
    nav_path: str | Path | None = None,
    metadata_path: str | Path | None = None,
    model_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """生成所有模型组合的前瞻预测静态数据。"""
    assumptions = load_forward_assumptions(assumptions_path)
    library = load_model_library()
    wanted = set(model_ids) if model_ids else None
    models = [
        model
        for model in library.get("models", [])
        if wanted is None or str(model.get("id")) in wanted
    ]
    results = [
        build_forecast(
            model_id=str(model["id"]),
            library=library,
            assumptions=assumptions,
            years=list(years),
            runs=runs,
            seed=seed,
            nav_path=nav_path,
            metadata_path=metadata_path,
        )
        for model in models
    ]
    return {
        "view": assumptions.get("as_of", "2027-01-01"),
        "assumptions_as_of": assumptions.get("as_of"),
        "years": list(years),
        "runs": runs,
        "seed": seed,
        "models": results,
        "valuation": evaluate_valuation(),
        "preference_note": PREFERENCE_NOTE,
        "conditional_note": CONDITIONAL_NOTE,
        "real_data_reference": {
            "note": REAL_DATA_NOTE,
            "conclusion": REAL_DATA_CONCLUSION,
            "rows": list(REAL_DATA_ROWS),
        },
        "risk_notes": list(assumptions.get("risk_notes", [])),
        "methodology": assumptions.get("methodology"),
        "disclaimer": f"{assumptions.get('disclaimer', '')} {DISCLAIMER}".strip(),
    }


def render_forecast_section_html(payload: Mapping[str, Any]) -> str:
    """渲染可内嵌的「前瞻预测 / 情景与概率」HTML 板块（不含外部依赖）。"""
    results = list(payload.get("models", []))
    years = list(payload.get("years", [5]))
    if not results:
        return '<section class="card"><h2>前瞻预测</h2><p class="muted">暂无预测数据。</p></section>'
    horizon_years = [year for year in years if year in results[0].get("horizons", {})]
    if not horizon_years:
        horizon_years = [5]
    primary_year = max(horizon_years)
    parts: list[str] = []
    parts.append('<section class="card" id="forecast">')
    parts.append(
        '<div class="section-head"><div><h2>前瞻预测 / 情景与概率</h2>'
        f'<p>2027-01-01 前瞻视角 · 透明收益 building blocks + 历史波动/相关性（不足用假设）+ Student-t 肥尾蒙特卡洛 · '
        f'模拟 {int(payload.get("runs", 0))} 次，seed={_esc(payload.get("seed"))}</p></div></div>'
    )
    parts.append(
        '<div class="note">概率推演基于假设，不是对未来收益的预测或承诺，不构成投资建议；'
        "历史 NAV 表现与前瞻假设分开表述，不混淆。实际收益可能大幅偏离甚至为负。</div>"
    )
    parts.append(f'<p class="muted small">{_esc(payload.get("preference_note") or PREFERENCE_NOTE)}</p>')
    valuation = payload.get("valuation") or {}
    if isinstance(valuation, Mapping) and valuation.get("indices"):
        parts.append(
            '<div class="note"><strong>条件卫星状态：</strong>'
            + _esc(payload.get("conditional_note") or CONDITIONAL_NOTE)
            + '<ul>'
        )
        for code, info in valuation["indices"].items():
            percentile = info.get("percentile")
            pct_text = _fmt_pct(percentile, 0) if percentile is not None else "待接入/未知"
            parts.append(
                "<li>"
                + _esc(info.get("index_name"))
                + f"（{_esc(code)}）：{_esc(info.get('label'))}；历史估值分位 {pct_text}，"
                + f"阈值 ≤{_fmt_pct(info.get('threshold'), 0)}；未触发时转入{_esc(info.get('fallback_category') or '货币指数')}"
                + "</li>"
            )
        parts.append("</ul></div>")
    for year in horizon_years:
        year_key = str(year)
        parts.append(f'<h3 class="subsection-title">持有 {year} 年预测对比（含 6%/10% 目标达标概率）</h3>')
        parts.append(
            '<div class="table-wrap"><table><thead><tr>'
            "<th>模型</th><th>预期年化（bear~bull）</th><th class=\"num\">预期波动</th>"
            "<th class=\"num\">年化 p5</th><th class=\"num\">年化中位 p50</th><th class=\"num\">年化 p95</th>"
            "<th class=\"num\">P(年化≥6%)</th><th class=\"num\">P(年化≥10%)</th>"
            "<th class=\"num\">亏损概率</th><th class=\"num\">最大回撤 p50/p95</th>"
            "</tr></thead><tbody>"
        )
        for result in results:
            model = result.get("model", {})
            horizon = result.get("horizons", {}).get(year_key, {})
            ann = horizon.get("annualized_return", {})
            probs = horizon.get("target_probabilities", {})
            mdd = horizon.get("max_drawdown", {})
            er = result.get("expected_annual_return_range", {})
            parts.append(
                "<tr>"
                f"<td><strong>{_esc(model.get('id'))}</strong> {_esc(model.get('name'))}"
                f"<div class=\"muted small\">目标年化 {_esc(model.get('target_annual_return'))}% · "
                f"{_esc(model.get('risk_level'))}"
                + "".join(
                    f"<div class=\"muted small\">{_esc(line)}</div>"
                    for line in result.get("conditional_display", [])
                )
                + "</div></td>"
                f"<td>{_fmt_pct(er.get('min'))} ~ {_fmt_pct(er.get('max'))}</td>"
                f"<td class=\"num\">{_fmt_pct(result.get('expected_volatility'))}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p5'))}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p50'))}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p95'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('6%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('10%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(horizon.get('loss_probability'))}</td>"
                f"<td class=\"num\">{_fmt_pct(mdd.get('p50'))} / {_fmt_pct(mdd.get('p95'))}</td>"
                "</tr>"
            )
        parts.append("</tbody></table></div>")
    parts.append(
        f'<h3 class="subsection-title">三情景结果（bull / base / bear，持有 {primary_year} 年）</h3>'
    )
    parts.append('<div class="table-wrap"><table><thead><tr>'
                 "<th>模型</th><th>情景</th><th class=\"num\">权重</th><th class=\"num\">预期年化</th>"
                 "<th class=\"num\">年化中位</th><th class=\"num\">累计中位</th>"
                 "<th class=\"num\">P(≥6%)</th><th class=\"num\">P(≥10%)</th>"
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
            parts.append(
                "<tr>"
                f"<td><strong>{_esc(model.get('id'))}</strong></td>"
                f"<td>{_esc(SCENARIO_LABELS.get(scenario, scenario))}</td>"
                f"<td class=\"num\">{_fmt_pct(item.get('weight'), 0)}</td>"
                f"<td class=\"num\">{_fmt_pct(item.get('expected_return'), 2)}</td>"
                f"<td class=\"num\">{_fmt_pct(ann.get('p50'))}</td>"
                f"<td class=\"num\">{_fmt_pct(cum.get('p50'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('6%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(probs.get('10%'))}</td>"
                f"<td class=\"num\">{_fmt_pct(mdd.get('p50'))}</td>"
                "</tr>"
            )
    parts.append("</tbody></table></div>")

    real_ref = payload.get("real_data_reference") or {}
    if real_ref:
        parts.append('<h3 class="subsection-title">真实数据结论与风险提示（历史不代表未来）</h3>')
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
    parts.append('<h3 class="subsection-title">前瞻收益假设与来源（2027-01-01）</h3>')
    first = results[0]
    parts.append('<div class="table-wrap"><table><thead><tr>'
                 "<th>资产类别/子类</th><th class=\"num\">基准年化</th><th class=\"num\">情景区间</th>"
                 "<th class=\"num\">假设波动</th><th>building blocks</th><th>来源/说明</th>"
                 "</tr></thead><tbody>")
    for item in first.get("assumptions_summary", []):
        sr = item.get("scenario_returns", {})
        rng = item.get("expected_return_range", {})
        blocks = item.get("building_blocks", {})
        parts.append(
            "<tr>"
            f"<td><strong>{_esc(item.get('key'))}</strong><div class=\"muted small\">{_esc(item.get('display_name'))}</div></td>"
            f"<td class=\"num\">{_fmt_pct(sr.get('base'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct(rng.get('min'), 2)} ~ {_fmt_pct(rng.get('max'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct(item.get('volatility'))}</td>"
            f"<td class=\"small\">{_esc(json.dumps(blocks, ensure_ascii=False))}</td>"
            f"<td class=\"small\">{_esc(item.get('source'))}<div class=\"muted\">{_esc(item.get('notes'))}</div></td>"
            "</tr>"
        )
    parts.append("</tbody></table></div>")
    parts.append(f'<p class="disclaimer">{_esc(payload.get("disclaimer") or DISCLAIMER)}</p>')
    parts.append("</section>")
    return "\n".join(parts)


def render_forecast_page(payload: Mapping[str, Any]) -> str:
    """渲染独立静态页面 forecast.html。"""
    section = render_forecast_section_html(payload)
    body = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>前瞻预测 / 情景与概率 · 基金投资研究</title>
<style>
:root {{
  --bg:#f4f6fb; --surface:#ffffff; --surface-2:#f8fafc; --border:#e2e8f0;
  --text:#0f172a; --muted:#64748b; --accent:#4f46e5; --warn:#b45309; --warn-bg:rgba(217,119,6,.12);
  --shadow:0 1px 2px rgba(15,23,42,.04),0 10px 28px rgba(15,23,42,.06);
}}
@media (prefers-color-scheme: dark) {{
  :root {{ --bg:#080e1a; --surface:#101a2e; --surface-2:#0d1627; --border:#1f2d47;
    --text:#e6edf7; --muted:#94a3b8; --accent:#818cf8; --warn:#fbbf24; --warn-bg:rgba(251,191,36,.12);
    --shadow:0 1px 2px rgba(0,0,0,.25),0 12px 30px rgba(0,0,0,.28); }}
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif; line-height:1.65; font-size:14px;
  background:radial-gradient(1100px 500px at 8% -10%,rgba(99,102,241,.10),transparent 60%),var(--bg); }}
.wrap {{ max-width:1240px; margin:0 auto; padding:20px 18px 52px; }}
.nav {{ display:flex; flex-wrap:wrap; gap:8px 14px; align-items:center; margin-bottom:16px; font-size:13px; }}
.nav a {{ color:var(--muted); text-decoration:none; padding:5px 10px; border-radius:999px; }}
.nav a.active,.nav a:hover {{ background:var(--surface); color:var(--text); box-shadow:var(--shadow); }}
.card {{ background:var(--surface); border:1px solid var(--border); border-radius:18px; box-shadow:var(--shadow); padding:20px 22px; }}
h2 {{ margin:0; font-size:20px; }}
h3.subsection-title {{ margin:20px 0 8px; font-size:15px; }}
.section-head p {{ margin:4px 0 1px; color:var(--muted); font-size:12px; }}
.note {{ border-radius:12px; padding:10px 14px; margin:12px 0 16px; background:var(--warn-bg); color:var(--warn); font-size:12.5px; }}
.table-wrap {{ overflow-x:auto; border:1px solid var(--border); border-radius:12px; background:var(--surface); }}
table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
th,td {{ padding:8px 10px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }}
th {{ background:var(--surface-2); color:var(--muted); font-weight:600; white-space:nowrap; }}
tr:last-child td {{ border-bottom:none; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
.muted {{ color:var(--muted); }}
.small {{ font-size:11.5px; }}
.disclaimer {{ color:var(--muted); font-size:11.5px; margin-top:16px; border-top:1px dashed var(--border); padding-top:10px; }}
</style>
</head>
<body>
<div class="wrap">
  <nav class="nav">
    <a href="index.html">首页</a>
    <a href="dashboard.html">静态仪表盘</a>
    <a href="forecast.html" class="active">前瞻预测 / 情景</a>
    <a href="research.html">调研报告</a>
  </nav>
  {section}
</div>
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
    parser.add_argument("--years", nargs="+", type=int, default=[1, 3, 5], help="期限（年）")
    parser.add_argument("--runs", type=int, default=2000, help="模拟次数")
    parser.add_argument("--seed", type=int, default=42, help="随机种子")
    parser.add_argument("--assumptions", default=None, help="前瞻假设文件")
    parser.add_argument("--nav", default=None, help="NAV CSV")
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
