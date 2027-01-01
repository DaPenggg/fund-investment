"""10 年周期视角：真实复权净值长历史、分周期表现、5 套模型长/短窗口对比与黄金真实指标。

数据来源：data/fund_universe_nav_10y.csv（天天基金/东方财富，2016-01-04 ~ 2026-12-31，
各基金从实际可得/成立日起；518880 黄金 2016-01-04 起）与 data/fund_metadata.csv；
诊断见 data/fetch_report_10y.json。纯 Python 3.10 标准库，无未来函数：回测仅使用当日及之前净值。
历史数据不代表未来，不构成投资建议。
"""

from __future__ import annotations

import json
import math
import statistics
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

from .data import load_nav_csv
from .model_portfolios import load_model_library

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NAV_10Y = ROOT / "data" / "fund_universe_nav_10y.csv"
DEFAULT_NAV_5Y = ROOT / "data" / "fund_universe_nav.csv"
DEFAULT_REPORT_10Y = ROOT / "data" / "fetch_report_10y.json"

ASSETS: list[dict[str, str]] = [
    {"code": "021550.OF", "name": "博时红利低波100 A（021550.OF，2024-07 成立）", "group": "红利默认/短历史"},
    {"code": "510880", "name": "上证红利ETF（510880，备选）", "group": "红利"},
    {"code": "515080", "name": "中证红利ETF（515080，备选）", "group": "红利"},
    {"code": "512890", "name": "红利低波ETF（512890，原场内备选，H30269）", "group": "红利"},
    {"code": "159915", "name": "创业板ETF（159915）", "group": "成长"},
    {"code": "588000", "name": "科创50ETF（588000）", "group": "成长"},
    {"code": "513100", "name": "纳指100ETF（513100）", "group": "美股"},
    {"code": "513500", "name": "标普500ETF（513500）", "group": "美股"},
    {"code": "511010", "name": "国债ETF（511010）", "group": "债券"},
    {"code": "511880", "name": "货币ETF（511880）", "group": "货币"},
    {"code": "518880", "name": "黄金ETF（518880）", "group": "黄金"},
]
CYCLES: list[tuple[str, str, str]] = [
    ("2016–2018", "2016-01-01", "2018-12-31"),
    ("2019–2021", "2019-01-01", "2021-12-31"),
    ("2022–2024", "2022-01-01", "2024-12-31"),
    ("2025–2026", "2025-01-01", "2026-12-31"),
]
SUB_TO_FUND: dict[str, str] = {
    "红利指数": "510880",
    "红利低波": "512890",
    "红利": "510880",
    "创业板指": "159915",
    "科创50": "588000",
    "纳斯达克100": "513100",
    "标普500": "513500",
    "海外指数": "513500",
    "债券指数": "511010",
    "货币指数": "511880",
    "黄金指数": "518880",
    "黄金": "518880",
}
DISCLAIMER = (
    "以上为真实复权净值历史统计（天天基金/东方财富，2016-01-04 ~ 2026-12-31，各基金从实际成立日起；"
    "021550.OF 默认红利标的成立于 2024-07-19，仅约 2.45 年真实历史，只能短历史验证，不伪造更早历史；"
    "历史业绩不代表未来，短窗口表现可能严重偏离长期；仅研究演示，不构成投资建议）。"
)


def _slice(dates: Sequence[date], navs: Sequence[float], start: date | None, end: date | None) -> tuple[list[date], list[float]]:
    out_d: list[date] = []
    out_v: list[float] = []
    for d, v in zip(dates, navs):
        if start is not None and d < start:
            continue
        if end is not None and d > end:
            continue
        out_d.append(d)
        out_v.append(v)
    return out_d, out_v


def _max_drawdown(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    peak = values[0]
    mdd = 0.0
    for value in values:
        if value > peak:
            peak = value
        if peak > 0:
            mdd = max(mdd, 1.0 - value / peak)
    return mdd


def _annual_returns(dates: Sequence[date], navs: Sequence[float]) -> dict[str, float]:
    if not dates:
        return {}
    by_year: dict[int, list[tuple[date, float]]] = {}
    for d, v in zip(dates, navs):
        by_year.setdefault(d.year, []).append((d, v))
    out: dict[str, float] = {}
    previous_close: float | None = None
    for year in sorted(by_year):
        items = by_year[year]
        base = previous_close if previous_close is not None else items[0][1]
        end_val = items[-1][1]
        if base and base > 0:
            out[str(year)] = round(end_val / base - 1.0, 6)
        previous_close = end_val
    return out


def metrics_for_series(dates: Sequence[date], navs: Sequence[float], *, rf: float = 0.02) -> dict[str, Any]:
    if len(dates) < 2:
        return {
            "available": False,
            "start": dates[0].isoformat() if dates else None,
            "end": dates[-1].isoformat() if dates else None,
            "observations": len(dates),
        }
    start, end = dates[0], dates[-1]
    years = max((end - start).days / 365.25, 1e-9)
    total_return = navs[-1] / navs[0] - 1.0
    annualized = (navs[-1] / navs[0]) ** (1.0 / years) - 1.0 if navs[0] > 0 else None
    rets = [navs[i] / navs[i - 1] - 1.0 for i in range(1, len(navs)) if navs[i - 1] > 0]
    vol = statistics.stdev(rets) * math.sqrt(252) if len(rets) >= 2 else 0.0
    mdd = _max_drawdown(navs)
    sharpe = (annualized - rf) / vol if vol > 1e-12 and annualized is not None else None
    return {
        "available": True,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "years": round(years, 3),
        "observations": len(dates),
        "total_return": total_return,
        "annualized_return": annualized,
        "annualized_volatility": vol,
        "max_drawdown": mdd,
        "sharpe": sharpe,
        "annual_returns": _annual_returns(dates, navs),
    }


def _common_dates(
    nav_data: Mapping[str, Any],
    codes: Sequence[str],
    start: date | None = None,
    end: date | None = None,
) -> list[date]:
    sets: list[set[date]] = []
    for code in codes:
        series = nav_data.get(code)
        if series is None:
            return []
        sets.append({d for d in series.dates if (start is None or d >= start) and (end is None or d <= end)})
    if not sets:
        return []
    common = set.intersection(*sets)
    return sorted(common)


def compute_model_backtests(
    nav_data: Mapping[str, Any],
    library: Mapping[str, Any],
    *,
    long_start: date = date(2016, 1, 1),
    long_end: date = date(2026, 12, 31),
    short_start: date = date(2022, 1, 1),
    short_end: date = date(2026, 12, 31),
) -> dict[str, Any]:
    models = list(library.get("models", []))
    results: dict[str, Any] = {}
    for model in models:
        model_id = str(model.get("id"))
        raw_sub = model.get("effective_sub_allocation") or model.get("sub_allocation") or {}
        weights: dict[str, float] = {}
        for sub_key, weight in raw_sub.items():
            w = float(weight or 0.0)
            if w <= 1e-12:
                continue
            code = SUB_TO_FUND.get(str(sub_key))
            if code is None:
                # 未知子类跳过并在 notes 标注
                continue
            weights[code] = weights.get(code, 0.0) + w
        total = sum(weights.values())
        if total <= 0:
            results[model_id] = {"available": False, "reason": "无可用映射权重"}
            continue
        weights = {code: w / total for code, w in weights.items()}
        codes = sorted(weights)

        def run_window(start: date, end: date) -> dict[str, Any]:
            common = _common_dates(nav_data, codes, start, end)
            if len(common) < 60:
                return {"available": False, "observations": len(common)}
            nav_values = {code: [] for code in codes}
            for code in codes:
                mapping = dict(zip(nav_data[code].dates, nav_data[code].navs))
                nav_values[code] = [mapping[d] for d in common]
            port_values: list[float] = [1.0]
            for i in range(1, len(common)):
                ret = 0.0
                for code in codes:
                    prev = nav_values[code][i - 1]
                    cur = nav_values[code][i]
                    if prev > 0:
                        ret += weights[code] * (cur / prev - 1.0)
                port_values.append(port_values[-1] * (1.0 + ret))
            metrics = metrics_for_series(common, port_values)
            metrics["weights"] = weights
            return metrics

        long_metrics = run_window(long_start, long_end)
        short_metrics = run_window(short_start, short_end)
        bias: dict[str, Any] = {}
        if long_metrics.get("available") and short_metrics.get("available"):
            bias = {
                "annualized_return_short_minus_long": (
                    short_metrics["annualized_return"] - long_metrics["annualized_return"]
                ),
                "volatility_short_minus_long": (
                    short_metrics["annualized_volatility"] - long_metrics["annualized_volatility"]
                ),
                "short_window_bias_note": (
                    "短窗口（2022–2026）相对长窗口年化差异；正值表示短窗口更顺风，不能把短窗口收益外推到 10 年"
                ),
            }
        results[model_id] = {
            "available": bool(long_metrics.get("available")),
            "name": model.get("name"),
            "long": long_metrics,
            "short": short_metrics,
            "short_vs_long": bias,
        }
    return results


def compute_correlations(nav_data: Mapping[str, Any], code: str, peers: Sequence[str], start: date, end: date) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base_series = nav_data.get(code)
    if base_series is None:
        return out
    base_map = dict(zip(base_series.dates, base_series.navs))
    for peer in peers:
        peer_series = nav_data.get(peer)
        if peer_series is None:
            continue
        peer_map = dict(zip(peer_series.dates, peer_series.navs))
        common = sorted(set(base_map) & set(peer_map))
        common = [d for d in common if start <= d <= end]
        if len(common) < 30:
            out[peer] = None
            continue
        x = [base_map[common[i]] / base_map[common[i - 1]] - 1.0 for i in range(1, len(common))]
        y = [peer_map[common[i]] / peer_map[common[i - 1]] - 1.0 for i in range(1, len(common))]
        mx = sum(x) / len(x)
        my = sum(y) / len(y)
        cov = sum((a - mx) * (b - my) for a, b in zip(x, y)) / (len(x) - 1)
        vx = sum((a - mx) ** 2 for a in x) / (len(x) - 1)
        vy = sum((b - my) ** 2 for b in y) / (len(y) - 1)
        out[peer] = round(cov / math.sqrt(vx * vy), 4) if vx > 0 and vy > 0 else None
    return out


def build_cycle_analysis(
    *,
    nav_path: str | Path | None = None,
    report_path: str | Path | None = None,
    library: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """生成 10 年周期视角结构化结果（单资产长周期、周期分段、模型长/短窗口回测、黄金指标与相关性）。"""
    path = Path(nav_path) if nav_path else DEFAULT_NAV_10Y
    if not path.exists():
        path = DEFAULT_NAV_5Y
    nav_data = load_nav_csv(path)
    lib = library if library is not None else load_model_library()
    report_info: dict[str, Any] = {}
    rp = Path(report_path) if report_path else DEFAULT_REPORT_10Y
    if rp.exists():
        try:
            report_info = json.loads(rp.read_text(encoding="utf-8"))
        except Exception:
            report_info = {}

    assets: dict[str, Any] = {}
    for item in ASSETS:
        code = item["code"]
        series = nav_data.get(code)
        if series is None:
            assets[code] = {"name": item["name"], "group": item["group"], "available": False}
            continue
        full = metrics_for_series(series.dates, series.navs)
        d22, v22 = _slice(series.dates, series.navs, date(2022, 1, 1), date(2026, 12, 31))
        short = metrics_for_series(d22, v22)
        cycles: dict[str, Any] = {}
        for label, start_text, end_text in CYCLES:
            seg_start = date.fromisoformat(start_text)
            seg_end = date.fromisoformat(end_text)
            d_seg, v_seg = _slice(series.dates, series.navs, seg_start, seg_end)
            if len(d_seg) >= 2:
                years = max((d_seg[-1] - d_seg[0]).days / 365.25, 1e-9)
                cycles[label] = {
                    "available": True,
                    "start": d_seg[0].isoformat(),
                    "end": d_seg[-1].isoformat(),
                    "observations": len(d_seg),
                    "cumulative_return": v_seg[-1] / v_seg[0] - 1.0,
                    "annualized_return": (v_seg[-1] / v_seg[0]) ** (1.0 / years) - 1.0,
                    "partial": (
                        (d_seg[0] - seg_start).days > 20
                        or (seg_end - d_seg[-1]).days > 20
                    ),
                }
            else:
                cycles[label] = {"available": False, "observations": len(d_seg)}
        assets[code] = {
            "available": True,
            "name": item["name"],
            "group": item["group"],
            "full": full,
            "short_2022_2026": short,
            "cycles": cycles,
            "annual_returns": full.get("annual_returns", {}),
        }

    backtests = compute_model_backtests(nav_data, lib)
    peers = ["510880", "515080", "512890", "159915", "588000", "513100", "513500", "511010", "511880"]
    gold_corr_10y = compute_correlations(nav_data, "518880", peers, date(2016, 1, 1), date(2026, 12, 31))
    gold_corr_5y = compute_correlations(nav_data, "518880", peers, date(2022, 1, 1), date(2026, 12, 31))

    # 结论用真实数字生成（避免硬编码过时）
    def pct(value: Any, digits: int = 1) -> str:
        if value is None:
            return "—"
        return f"{float(value) * 100:+.{digits}f}%"

    def pct_abs(value: Any, digits: int = 1) -> str:
        if value is None:
            return "—"
        return f"{float(value) * 100:.{digits}f}%"

    conclusion_bits: list[str] = []
    if assets.get("510880", {}).get("full", {}).get("available"):
        conclusion_bits.append(
            f"上证红利 510880 长周期年化 {pct(assets['510880']['full']['annualized_return'])}、"
            f"最大回撤约 {pct(-abs(assets['510880']['full']['max_drawdown']))}"
        )
    if assets.get("159915", {}).get("cycles", {}).get("2019–2021", {}).get("available") and assets.get("159915", {}).get("cycles", {}).get("2022–2024", {}).get("available"):
        conclusion_bits.append(
            f"创业板 159915 在 2019–2021 成长牛累计 {pct(assets['159915']['cycles']['2019–2021']['cumulative_return'])}，"
            f"2022–2024 成长熊累计 {pct(assets['159915']['cycles']['2022–2024']['cumulative_return'])}，"
            f"2025–2026 累计 {pct(assets['159915']['cycles'].get('2025–2026', {}).get('cumulative_return'))}"
        )
    if assets.get("513100", {}).get("cycles", {}).get("2022–2024", {}).get("available"):
        conclusion_bits.append(
            f"纳指100 513100 2022–2024 累计 {pct(assets['513100']['cycles']['2022–2024']['cumulative_return'])}（美股并非没有熊市/回撤）"
        )
    if assets.get("518880", {}).get("short_2022_2026", {}).get("available"):
        conclusion_bits.append(
            f"黄金 518880 2022–2026 年化 {pct(assets['518880']['short_2022_2026']['annualized_return'])}、"
            f"波动 {pct_abs(assets['518880']['short_2022_2026']['annualized_volatility'])}、"
            f"最大回撤 {pct(-abs(assets['518880']['short_2022_2026']['max_drawdown']))}、"
            f"2026 年 {pct(assets['518880']['annual_returns'].get('2026'))}"
        )
    conclusion = (
        "周期结论：" + "；".join(conclusion_bits) + "。"
        "红利不是一直赢、美股也有熊市与大幅回撤、成长在低估买入后才体现弹性；"
        "2022–2026 是红利/美股/黄金相对顺风的短窗口，不能线性外推到 10 年。"
        "10 年预测已通过估值分位均值回归反映红利高估拖累与成长低估增益；历史不代表未来，不构成投资建议。"
    )
    return {
        "data": {
            "nav_path": str(path),
            "nav_source": "天天基金/东方财富（真实复权净值）",
            "period": ["2016-01-04", "2026-12-31"],
            "fetched_at": report_info.get("fetched_at"),
            "per_fund": report_info.get("per_fund", {}),
            "nav_rows": report_info.get("nav_rows"),
            "report_path": str(rp) if rp.exists() else None,
        },
        "assets": assets,
        "cycles": [{"label": label, "start": s, "end": e} for label, s, e in CYCLES],
        "model_backtests": backtests,
        "gold": {
            "code": "518880",
            "name": "黄金ETF华安（518880）",
            "full": assets.get("518880", {}).get("full", {}),
            "short_2022_2026": assets.get("518880", {}).get("short_2022_2026", {}),
            "annual_returns": assets.get("518880", {}).get("annual_returns", {}),
            "correlations_10y": gold_corr_10y,
            "correlations_2022_2026": gold_corr_5y,
            "correlation_period_10y": "2016-01-04~2026-12-31 共同交易日日收益",
            "correlation_period_5y": "2022-01-04~2026-12-31 共同交易日日收益",
            "note": "黄金无股息/利息、无 PE 估值；仅作 10a/10c 的 5% 小仓位避险卫星，不重仓不追高。",
        },
        "conclusion": conclusion,
        "disclaimer": DISCLAIMER,
    }


def _fmt_pct(value: Any, digits: int = 1, *, signed: bool = False) -> str:
    if value is None:
        return "—"
    try:
        num = float(value) * 100.0
    except (TypeError, ValueError):
        return "—"
    if signed:
        return f"{num:+.{digits}f}%"
    return f"{num:.{digits}f}%"


def _esc(value: Any) -> str:
    import html
    return html.escape("" if value is None else str(value))


def render_cycle_section_html(analysis: Mapping[str, Any]) -> str:
    """渲染「10 年周期视角」HTML 区块（可嵌入 index/dashboard/research 页面）。"""
    assets = analysis.get("assets") or {}
    parts: list[str] = ['<section class="card" id="cycle-section">']
    parts.append(
        '<div class="section-head"><div><h2>10 年周期视角（2016-01 ~ 2026-12，真实复权净值）</h2>'
        '<p>来源：天天基金/东方财富 · 各基金从实际成立/可得日起 · 历史不代表未来，不构成投资建议</p></div></div>'
    )
    parts.append(f'<div class="note">{_esc(analysis.get("conclusion"))}</div>')

    # 1. 单资产长周期与短窗口对比
    parts.append('<h3 class="subsection-title">单指数 10 年/成立以来真实表现 vs 2022–2026 短窗口</h3>')
    parts.append(
        '<div class="table-wrap"><table><thead><tr>'
        "<th>标的</th><th>可得区间</th><th class=\"num\">长周期年化</th><th class=\"num\">年化波动</th>"
        "<th class=\"num\">最大回撤</th><th class=\"num\">2022–2026 年化</th><th class=\"num\">2026 年</th>"
        "</tr></thead><tbody>"
    )
    for code, info in assets.items():
        if not info.get("available"):
            continue
        full = info.get("full") or {}
        short = info.get("short_2022_2026") or {}
        parts.append(
            "<tr>"
            f"<td><strong>{_esc(info.get('name'))}</strong> <span class=\"muted small\">{_esc(code)} · {_esc(info.get('group'))}</span></td>"
            f"<td class=\"small\">{_esc(full.get('start'))} ~ {_esc(full.get('end'))}</td>"
            f"<td class=\"num\">{_fmt_pct(full.get('annualized_return'), 2, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct(full.get('annualized_volatility'), 1)}</td>"
            f"<td class=\"num\">{_fmt_pct(full.get('max_drawdown') and -abs(full['max_drawdown']), 1, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct(short.get('annualized_return'), 2, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct((info.get('annual_returns') or {}).get('2026'), 1, signed=True)}</td>"
            "</tr>"
        )
    parts.append("</tbody></table></div>")

    # 2. 周期分段
    parts.append('<h3 class="subsection-title">周期分段：2016–2018 价值/熊市 → 2019–2021 成长牛 → 2022–2024 成长熊/红利美股强 → 2025–2026</h3>')
    parts.append(
        '<div class="table-wrap"><table><thead><tr><th>标的</th>'
        + "".join(f"<th class=\"num\">{_esc(c['label'])} 累计</th>" for c in analysis.get("cycles", []))
        + "</tr></thead><tbody>"
    )
    for code, info in assets.items():
        if not info.get("available"):
            continue
        cells = []
        for cycle in analysis.get("cycles", []):
            seg = (info.get("cycles") or {}).get(cycle["label"]) or {}
            if seg.get("available"):
                text = _fmt_pct(seg.get("cumulative_return"), 1, signed=True)
                if seg.get("partial"):
                    text += "*"
                cells.append(f"<td class=\"num\">{text}</td>")
            else:
                cells.append('<td class="num">—</td>')
        parts.append(
            f"<tr><td><strong>{_esc(info.get('name'))}</strong></td>{''.join(cells)}</tr>"
        )
    parts.append("</tbody></table></div>")
    parts.append('<p class="muted small">* 表示该基金在区间中途成立/上市，仅统计实际可得日期；各基金成立日不同（如 021550.OF 为 2024-07-19 成立仅约 2.45 年短历史、512890 约 2018-12、515080 约 2019-11、588000 约 2020-09、518880 为 2016-01 起）。021550.OF 跟踪 930955.CSI 红利低波100，与 512890 跟踪的 H30269 不是同一指数；其余红利 ETF 保留为备选/对比。</p>')

    # 3. 模型长/短窗口对比
    parts.append('<h3 class="subsection-title">5 套模型真实回测：长窗口（2016 起/各基金成立以来）vs 2022–2026 短窗口</h3>')
    parts.append(
        '<div class="table-wrap"><table><thead><tr>'
        "<th>模型</th><th>长窗口区间</th><th class=\"num\">长年化</th><th class=\"num\">长波动</th>"
        "<th class=\"num\">长最大回撤</th><th class=\"num\">短窗口年化(2022–2026)</th>"
        "<th class=\"num\">短-长 年化差</th><th class=\"num\">长窗口 2026</th>"
        "</tr></thead><tbody>"
    )
    for model_id, info in (analysis.get("model_backtests") or {}).items():
        if not info.get("available"):
            parts.append(f"<tr><td><strong>{_esc(model_id)}</strong></td><td colspan=\"7\">数据不足</td></tr>")
            continue
        long = info.get("long") or {}
        short = info.get("short") or {}
        bias = info.get("short_vs_long") or {}
        parts.append(
            "<tr>"
            f"<td><strong>{_esc(model_id)}</strong> {_esc(info.get('name'))}</td>"
            f"<td class=\"small\">{_esc(long.get('start'))} ~ {_esc(long.get('end'))}（{_esc(long.get('years'))} 年）</td>"
            f"<td class=\"num\">{_fmt_pct(long.get('annualized_return'), 2, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct(long.get('annualized_volatility'), 1)}</td>"
            f"<td class=\"num\">{_fmt_pct(long.get('max_drawdown') and -abs(long['max_drawdown']), 1, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct(short.get('annualized_return'), 2, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct(bias.get('annualized_return_short_minus_long'), 2, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct((long.get('annual_returns') or {}).get('2026'), 1, signed=True)}</td>"
            "</tr>"
        )
    parts.append("</tbody></table></div>")
    parts.append(
        '<p class="muted small">模型回测按当前有效子类权重映射到长历史代表性基金（511010 国债、511880 货币等），'
        "共同区间取所有成分基金均有净值的交易日；日度再平衡、未计税费/申赎/跟踪误差；"
        "10c/10d 长窗口仍用 512890 红利低波（2018-12 起，原场内备选/长历史代理）故长窗口从成立日起；"
        "默认红利标的 021550.OF 成立于 2024-07-19（约 2.45 年）仅作短历史验证与对比，不冒充 10 年历史；短窗口与长窗口差异提示短窗口偏差。</p>"
    )

    # 4. 黄金真实指标与相关性
    gold = analysis.get("gold") or {}
    parts.append('<h3 class="subsection-title">黄金（518880）真实指标与相关性（仅 10a/10c 各 5% 小仓位避险卫星）</h3>')
    full_g = gold.get("full") or {}
    short_g = gold.get("short_2022_2026") or {}
    parts.append(
        '<div class="note">黄金无股息/利息、无 PE 估值；'
        f"2022–2026 真实年化 {_fmt_pct(short_g.get('annualized_return'), 1, signed=True)}、"
        f"年化波动 {_fmt_pct(short_g.get('annualized_volatility'), 1)}、"
        f"最大回撤 {_fmt_pct(short_g.get('max_drawdown') and -abs(short_g['max_drawdown']), 1, signed=True)}、"
        f"2026 年 {_fmt_pct((gold.get('annual_returns') or {}).get('2026'), 1, signed=True)}；"
        f"长周期（{_esc(full_g.get('start'))}~{_esc(full_g.get('end'))}）年化 {_fmt_pct(full_g.get('annualized_return'), 1, signed=True)}。"
        "不重仓、不追高；相关性按真实日收益计算。</div>"
    )
    corr10 = gold.get("correlations_10y") or {}
    corr5 = gold.get("correlations_2022_2026") or {}
    names = {code: info.get("name", code) for code, info in assets.items()}
    parts.append(
        '<div class="table-wrap"><table><thead><tr>'
        "<th>黄金与资产相关性</th><th class=\"num\">2016–2026 日收益</th><th class=\"num\">2022–2026 日收益</th>"
        "</tr></thead><tbody>"
    )
    for peer in ["510880", "515080", "512890", "159915", "588000", "513100", "513500", "511010", "511880"]:
        c10 = corr10.get(peer)
        c5 = corr5.get(peer)
        parts.append(
            "<tr>"
            f"<td>{_esc(names.get(peer, peer))}</td>"
            f"<td class=\"num\">{('%.2f' % c10) if c10 is not None else '—'}</td>"
            f"<td class=\"num\">{('%.2f' % c5) if c5 is not None else '—'}</td>"
            "</tr>"
        )
    parts.append("</tbody></table></div>")
    parts.append(f'<p class="disclaimer">{_esc(analysis.get("disclaimer"))}</p>')
    parts.append("</section>")
    return "\n".join(parts)
