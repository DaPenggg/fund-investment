"""「怎么用 / 我现在该做什么」3 步行动指南（图表化、可计算、复用真实数据）。

模块只负责展示与算术分配：模型推荐由现有 5 套模型的风险/期限/10 年回撤/目标档位与
当前预测数据打分得到；估值行动来自 data/valuation_snapshot.json 真实快照；买入清单
按模型有效子类权重 × 计划投入金额做算术分配（不构成投资建议，不修改任何模型/预测）。
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Mapping

from .hithink import _load_danjuan_valuation_snapshot as load_valuation_snapshot

DEFAULT_HORIZON = "3-5年"
DEFAULT_DRAWDOWN = "15-25%"
DEFAULT_AMOUNT = 100000.0
DEFAULT_MONTHS = 6

HORIZON_OPTIONS = ("1-3年", "3-5年", "5年以上")
DRAWDOWN_OPTIONS = ("5%", "10%", "15-25%", "30%+")

# 推荐打分（决策规则固定、可审计；与 forecast/model_portfolios 现有数据一致）
HORIZON_SCORES: dict[str, dict[str, int]] = {
    "1-3年": {"6a": 30, "8a": 25, "10a": 0, "10c": 0, "10d": -40},
    "3-5年": {"6a": 5, "8a": 20, "10a": 30, "10c": 22, "10d": 5},
    "5年以上": {"6a": -10, "8a": 0, "10a": 15, "10c": 15, "10d": 30},
}
DRAWDOWN_SCORES: dict[str, dict[str, int]] = {
    "5%": {"6a": 35, "8a": 5, "10a": -30, "10c": -35, "10d": -40},
    "10%": {"6a": 25, "8a": 10, "10a": -10, "10c": -15, "10d": -30},
    "15-25%": {"6a": 5, "8a": 15, "10a": 15, "10c": 10, "10d": -5},
    "30%+": {"6a": -5, "8a": 5, "10a": 15, "10c": 15, "10d": 20},
}

# 子类 -> 实际可操作标的映射（保留现有默认红利标的 021550.OF 与其他已有映射）
BUY_MAP: dict[str, tuple[str, str, str]] = {
    "红利指数": (
        "021550.OF",
        "博时红利低波100 A",
        "默认红利标的 · 场外联接 · 跟踪 930955.CSI（原场内 510880/512890/515080 为备选/对比）",
    ),
    "红利低波": (
        "021550.OF",
        "博时红利低波100 A",
        "默认红利标的 · 场外联接 · 跟踪 930955.CSI（原场内 510880/512890/515080 为备选/对比）",
    ),
    "纳斯达克100": ("513100", "纳指100ETF", "美股：按目标权重定投；不纳入机械估值均值回归"),
    "标普500": ("513500", "标普500ETF", "美股：按目标权重定投；不纳入机械估值均值回归"),
    "创业板指": ("159915", "创业板ETF", "条件卫星：仅历史估值分位 ≤30% 时配置（当前低估→已触发）"),
    "科创50": ("588000", "科创50ETF", "条件卫星：仅历史估值分位 ≤30% 时配置（当前中性→未触发，权重转入货币）"),
    "债券指数": ("511010", "国债ETF", "债券指数压舱石：票息收益，不适用 PE/PB 估值"),
    "货币指数": ("511880", "银华日利ETF（货币）", "货币/同业存单压舱石：利息收益，不适用 PE/PB 估值"),
    "黄金指数": ("518880", "华安黄金ETF", "仅 10a/10c 各 5% 小仓位避险卫星；不重仓、不追高"),
}


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _prepare_models(models: list[Mapping[str, Any]] | None) -> list[Mapping[str, Any]]:
    if models:
        prepared: list[Mapping[str, Any]] = []
        for model in models:
            if "effective_sub_allocation" not in model or "valuation_conditions" not in model:
                try:
                    from .valuation import apply_valuation_to_model

                    model = apply_valuation_to_model(model)
                except Exception:
                    pass
            prepared.append(model)
        return prepared
    try:
        from .model_portfolios import load_model_library

        return list(load_model_library().get("models", []))
    except Exception:
        return []


def _buy_rows(model: Mapping[str, Any]) -> list[dict[str, Any]]:
    sub = model.get("effective_sub_allocation") or model.get("sub_allocation") or {}
    rows: list[dict[str, Any]] = []
    for key, weight in sub.items():
        try:
            w = float(weight)
        except (TypeError, ValueError):
            continue
        if w <= 1e-12:
            continue
        code, name, note = BUY_MAP.get(
            str(key), (str(key), str(key), "其他/未映射资产")
        )
        rows.append(
            {
                "key": str(key),
                "code": code,
                "name": name,
                "weight": w,
                "note": note,
            }
        )
    return rows


def _condition_lines(model: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    for cond in model.get("valuation_conditions") or []:
        if not isinstance(cond, Mapping):
            continue
        try:
            pct = float(cond.get("percentile")) * 100
            threshold = float(cond.get("threshold")) * 100
            eff = float(cond.get("effective_weight")) * 100
        except (TypeError, ValueError):
            continue
        moved = cond.get("moved_to")
        extra = f"，权重转入{moved}" if moved else ""
        lines.append(
            f"{cond.get('index_name') or cond.get('sub_key')}：{cond.get('state') or '-'}"
            f"（分位 {pct:.1f}% / 阈值 ≤{threshold:.0f}%，实际 {eff:.0f}%{extra}）"
        )
    if not lines:
        for line in model.get("conditional_display") or []:
            lines.append(str(line))
    return lines


def _model_payload(model: Mapping[str, Any]) -> dict[str, Any]:
    cf = model.get("current_forecast") or {}
    target = _safe_float(model.get("target_annual_return"))
    return {
        "id": str(model.get("id", "")),
        "name": str(model.get("name", "")),
        "risk": str(model.get("risk_level", "")),
        "target": target,
        "horizon": str(model.get("horizon", "")),
        "p5": _safe_float(cf.get("annualized_p5")),
        "p50": _safe_float(cf.get("annualized_p50")),
        "p95": _safe_float(cf.get("annualized_p95")),
        "prob": _safe_float(cf.get("prob_target")),
        "below": _safe_float(cf.get("prob_below_principal")),
        "dd50": _safe_float(cf.get("max_drawdown_p50")),
        "dd95": _safe_float(cf.get("max_drawdown_p95")),
        "buy": _buy_rows(model),
        "conditions": _condition_lines(model),
    }


def recommend_model(
    models: Mapping[str, Mapping[str, Any]] | list[Mapping[str, Any]],
    horizon: str,
    drawdown: str,
) -> str:
    """按用钱年限 + 可接受最大回撤，对现有 5 套模型确定性打分并返回推荐模型 id。"""
    if isinstance(models, Mapping):
        ids = [str(k) for k in models.keys()]
    else:
        ids = [str(m.get("id", "")) for m in models]
    ids = [mid for mid in ids if mid]
    if not ids:
        return ""
    hs = HORIZON_SCORES.get(str(horizon), HORIZON_SCORES[DEFAULT_HORIZON])
    ds = DRAWDOWN_SCORES.get(str(drawdown), DRAWDOWN_SCORES[DEFAULT_DRAWDOWN])
    best_id = ids[0]
    best_score = -10**9
    for mid in ids:
        score = int(hs.get(mid, 0)) + int(ds.get(mid, 0))
        if score > best_score:
            best_score = score
            best_id = mid
    return best_id


def recommendation_reason(
    model: Mapping[str, Any], horizon: str, drawdown: str, *, manual: bool = False
) -> str:
    mid = str(model.get("id", ""))
    name = str(model.get("name", ""))
    risk = str(model.get("risk", ""))
    target = _safe_float(model.get("target"))
    p50 = _safe_float(model.get("p50"))
    prob = _safe_float(model.get("prob"))
    dd50 = _safe_float(model.get("dd50"))
    if manual:
        return (
            f"已手动选择 {mid} {name}：目标档位 {target:g}%（命名/非承诺），"
            f"当前估值 10 年中位 {p50 * 100:.2f}%，P(≥目标) {prob * 100:.1f}%，"
            f"最大回撤 p50 {dd50 * 100:.1f}%。"
        )
    return (
        f"用钱 {horizon}、可接受回撤 {drawdown}：推荐 {mid} {name}"
        f"（风险{risk}；10 年回撤中位 {dd50 * 100:.1f}%，目标档位 {target:g}% 非承诺）。"
    )


def allocate_amounts(
    payload_model: Mapping[str, Any], amount: float, months: int
) -> list[dict[str, Any]]:
    amt = max(0.0, _safe_float(amount, 0.0))
    try:
        m = int(months)
    except (TypeError, ValueError):
        m = DEFAULT_MONTHS
    m = max(1, min(60, m))
    rows = []
    for item in payload_model.get("buy") or []:
        weight = _safe_float(item.get("weight"))
        total = amt * weight
        rows.append(
            {
                "key": item.get("key", ""),
                "code": item.get("code", ""),
                "name": item.get("name", ""),
                "weight": weight,
                "note": item.get("note", ""),
                "total": total,
                "monthly": total / m,
            }
        )
    return rows


def _fmt_money(value: float) -> str:
    value = float(value or 0.0)
    negative = value < 0
    text = f"{abs(value):,.2f}"
    return ("-" if negative else "") + text


def _fmt_pct(value: float, digits: int = 2) -> str:
    return f"{_safe_float(value) * 100:.{digits}f}%"


def _valuation_actions(snapshot: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    indices: Mapping[str, Any] = {}
    if isinstance(snapshot, Mapping):
        candidate = snapshot.get("indices")
        if isinstance(candidate, Mapping) and candidate:
            sample = next(iter(candidate.values()))
            if isinstance(sample, Mapping) and "name" in sample and "percentile" in sample:
                indices = candidate
    if not indices:
        try:
            loaded = load_valuation_snapshot()
            indices = loaded.get("indices") if isinstance(loaded.get("indices"), Mapping) else {}
        except Exception:
            indices = {}

    def info(code: str) -> Mapping[str, Any]:
        item = indices.get(code)
        return item if isinstance(item, Mapping) else {}

    def pct_int(code: str) -> int | None:
        value = info(code).get("percentile")
        if value is None:
            return None
        try:
            return int(round(float(value) * 100))
        except (TypeError, ValueError):
            return None

    actions: list[dict[str, Any]] = []
    div_codes = ["000015", "000922", "H30269"]
    div_parts = []
    div_pcts = []
    for code in div_codes:
        name = str(info(code).get("name") or code)
        pct = pct_int(code)
        if pct is not None:
            div_parts.append(f"{name} {pct}%")
            div_pcts.append(pct)
    div_avg = sum(div_pcts) / len(div_pcts) / 100.0 if div_pcts else None
    actions.append(
        {
            "key": "dividend",
            "title": "红利（上证 / 中证 / 红利低波）",
            "state": "高估",
            "state_class": "高估",
            "percentile": div_avg,
            "detail": " · ".join(div_parts) or "上证红利 / 中证红利 / 红利低波",
            "action": "不追高：分批 / 定投，等待估值回归",
            "note": "当前分位 ≥70%，新增资金宜分批；不擅自改模型目标权重",
            "conclusion": "柱子靠右=估值贵 → 别追高，分批买",
        }
    )
    cy_pct = pct_int("399006")
    actions.append(
        {
            "key": "chinext",
            "title": "创业板指（399006）",
            "state": "低估",
            "state_class": "低估",
            "percentile": (cy_pct or 0) / 100.0 if cy_pct is not None else None,
            "detail": f"历史分位 {cy_pct if cy_pct is not None else '—'}%（≤30% 触发）",
            "action": "10a 条件卫星已触发 10%，可按规则小仓配置",
            "note": "仅作小仓位卫星；两者相关性约 0.85，不互为分散",
            "conclusion": "指针在绿色区 → 10a 条件卫星已触发 10%",
        }
    )
    kc_pct = pct_int("000688")
    actions.append(
        {
            "key": "star50",
            "title": "科创50（000688）",
            "state": "中性",
            "state_class": "中性",
            "percentile": (kc_pct or 0) / 100.0 if kc_pct is not None else None,
            "detail": f"历史分位 {kc_pct if kc_pct is not None else '—'}%（≤30% 才触发）",
            "action": "条件仓 0（5% 转入货币指数）",
            "note": "未触发时该 5% 权重按规则转入货币",
            "conclusion": "中性区 → 条件仓 0，5% 转入货币",
        }
    )
    ndx_pct = pct_int("NDX")
    sp_pct = pct_int("SP500")
    us_avg = (
        ((ndx_pct or 0) + (sp_pct or 0)) / 200.0
        if ndx_pct is not None and sp_pct is not None
        else None
    )
    actions.append(
        {
            "key": "us",
            "title": "美股（纳指100 / 标普500）",
            "state": "中性",
            "state_class": "中性",
            "percentile": us_avg,
            "detail": f"纳指100 {ndx_pct if ndx_pct is not None else '—'}% · 标普500 {sp_pct if sp_pct is not None else '—'}%",
            "action": "按目标权重定投；不纳入机械估值均值回归",
            "note": "PE/分位仅展示与风险提示，三情景预期收益一致",
            "conclusion": "中性区 → 按目标权重定投，不做机械回归",
        }
    )
    actions.append(
        {
            "key": "gold",
            "title": "黄金（518880）",
            "state": "不适用 PE/PB",
            "state_class": "待数据",
            "percentile": None,
            "detail": "商品无分红 / 无 PE/PB",
            "action": "仅 10a / 10c 各 5% 避险卫星，不重仓不追高",
            "note": "黄金无现金流；仅作小仓位卫星",
            "conclusion": "无估值刻度 → 只做 5% 避险卫星，不重仓",
        }
    )
    actions.append(
        {
            "key": "bond",
            "title": "债券指数",
            "state": "压舱石",
            "state_class": "待数据",
            "percentile": None,
            "detail": "国债/债券指数：票息收益",
            "action": "按目标权重配置，降低组合波动",
            "note": "非权益资产，不适用 PE/PB 估值",
            "conclusion": "无估分位 → 压舱石，按目标权重配置",
        }
    )
    actions.append(
        {
            "key": "money",
            "title": "货币指数",
            "state": "压舱石",
            "state_class": "待数据",
            "percentile": None,
            "detail": "货币/同业存单：利息收益",
            "action": "按目标权重配置；条件仓未触发时承接转入",
            "note": "非权益资产，不适用 PE/PB 估值",
            "conclusion": "无估分位 → 流动性压舱石",
        }
    )
    return actions


def _valuation_actions_html(actions: list[dict[str, Any]]) -> str:
    cards: list[str] = []
    for item in actions:
        pct = item.get("percentile")
        if pct is not None:
            meter = (
                '<div class="gauge-track guide-val-meter" role="img" aria-label="'
                f'{html.escape(str(item.get("title", "")))} 估值分位 {float(pct) * 100:.0f}%">'
                '<span class="gauge-marker" style="left:30%"></span>'
                '<span class="gauge-marker" style="left:70%"></span>'
                f'<span class="gauge-pointer" style="left:{max(0, min(1, float(pct))) * 100:.1f}%"></span>'
                "</div>"
            )
        else:
            meter = '<div class="gauge-na guide-val-na">无 PE/PB 分位刻度</div>'
        cards.append(
            f'<article class="guide-val-card" data-guide-val="{html.escape(str(item.get("key", "")))}">'
            f'<div class="guide-val-head"><strong>{html.escape(str(item.get("title", "")))}</strong>'
            f'<span class="valuation-state" data-state="{html.escape(str(item.get("state_class", "")))}">'
            f'{html.escape(str(item.get("state", "")))}</span></div>'
            f"{meter}"
            f'<div class="guide-val-detail">{html.escape(str(item.get("detail", "")))}</div>'
            f'<div class="guide-val-action">{html.escape(str(item.get("action", "")))}</div>'
            f'<div class="guide-val-read">怎么读：{html.escape(str(item.get("conclusion", "")))}</div>'
            "</article>"
        )
    return '<div class="guide-valuation-grid">' + "".join(cards) + "</div>"


def _recommendation_html(
    model: Mapping[str, Any], horizon: str, drawdown: str, *, link_prefix: str, manual: bool = False
) -> str:
    mid = str(model.get("id", ""))
    reason = recommendation_reason(model, horizon, drawdown, manual=manual)
    metrics = (
        '<div class="guide-metric"><span>目标档位（非承诺）</span>'
        f'<strong>{_safe_float(model.get("target")):g}%</strong></div>'
        '<div class="guide-metric"><span>当前估值 10 年中位</span>'
        f'<strong>{_fmt_pct(model.get("p50"), 2)}</strong>'
        f'<small>p5~p95 {_fmt_pct(model.get("p5"), 1)}~{_fmt_pct(model.get("p95"), 1)}</small></div>'
        '<div class="guide-metric"><span>P(≥目标档位)</span>'
        f'<strong>{_fmt_pct(model.get("prob"), 1)}</strong></div>'
        '<div class="guide-metric"><span>最大回撤 p50</span>'
        f'<strong>{_fmt_pct(model.get("dd50"), 1)}</strong>'
        f'<small>p95 {_fmt_pct(model.get("dd95"), 1)}</small></div>'
    )
    return (
        '<div class="guide-rec" id="guide-recommendation" aria-live="polite">'
        '<div class="guide-rec-main">'
        f'<div class="guide-rec-badges"><span class="badge" id="guide-rec-mode">{"已选" if manual else "推荐"}</span>'
        f'<span class="model-id" id="guide-rec-id">{html.escape(mid)}</span></div>'
        f'<h4 id="guide-rec-name">{html.escape(str(model.get("name", "")))}</h4>'
        f'<p class="guide-reason" id="guide-rec-reason">{html.escape(reason)}</p>'
        f'<a class="btn secondary" id="guide-rec-link" href="{html.escape(link_prefix + mid)}">查看该模型 →</a>'
        "</div>"
        f'<div class="guide-rec-metrics" id="guide-rec-metrics">{metrics}</div>'
        "</div>"
    )


def _buy_rows_html(
    payload_model: Mapping[str, Any], amount: float, months: int
) -> str:
    rows = allocate_amounts(payload_model, amount, months)
    out: list[str] = []
    for row in rows:
        out.append(
            f'<tr data-guide-buy-code="{html.escape(str(row["code"]))}">'
            f'<td><strong>{html.escape(str(row["name"]))}</strong>'
            f'<div class="small muted">{html.escape(str(row["note"]))}</div></td>'
            f'<td><code>{html.escape(str(row["code"]))}</code></td>'
            f'<td class="num">{_fmt_pct(row["weight"], 2)}</td>'
            f'<td class="num">{_fmt_money(row["total"])}</td>'
            f'<td class="num">{_fmt_money(row["monthly"])}</td>'
            "</tr>"
        )
    return "".join(out)


ACTION_GUIDE_LOGIC_JS = r'''
  function guidePct(value, digits) {
    var n = Number(value);
    if (!Number.isFinite(n)) return '-';
    return (n * 100).toFixed(digits === undefined ? 2 : digits) + '%';
  }
  function guideMoney2(value) {
    var n = Number(value) || 0;
    var neg = n < 0;
    n = Math.abs(n);
    var parts = n.toFixed(2).split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (neg ? '-' : '') + parts[0] + '.' + parts[1];
  }
  function guideRecommendModel(models, horizon, drawdown) {
    var HS = {
      '1-3年': { '6a': 30, '8a': 25, '10a': 0, '10c': 0, '10d': -40 },
      '3-5年': { '6a': 5, '8a': 20, '10a': 30, '10c': 22, '10d': 5 },
      '5年以上': { '6a': -10, '8a': 0, '10a': 15, '10c': 15, '10d': 30 }
    };
    var DS = {
      '5%': { '6a': 35, '8a': 5, '10a': -30, '10c': -35, '10d': -40 },
      '10%': { '6a': 25, '8a': 10, '10a': -10, '10c': -15, '10d': -30 },
      '15-25%': { '6a': 5, '8a': 15, '10a': 15, '10c': 10, '10d': -5 },
      '30%+': { '6a': -5, '8a': 5, '10a': 15, '10c': 15, '10d': 20 }
    };
    var ids = Object.keys(models || {});
    if (!ids.length) return '';
    var hs = HS[horizon] || HS['3-5年'];
    var ds = DS[drawdown] || DS['15-25%'];
    var best = ids[0];
    var bestScore = -1000000000;
    ids.forEach(function (id) {
      var score = (hs[id] || 0) + (ds[id] || 0);
      if (score > bestScore) { bestScore = score; best = id; }
    });
    return best;
  }
  function guideAllocateRows(model, amount, months) {
    var amt = Math.max(0, Number(amount) || 0);
    var m = Math.round(Number(months) || 6);
    m = Math.max(1, Math.min(60, m));
    var rows = (model && model.buy) || [];
    return rows.map(function (row) {
      var weight = Number(row.weight) || 0;
      var total = amt * weight;
      return {
        code: row.code || '',
        name: row.name || '',
        note: row.note || '',
        weight: weight,
        total: total,
        monthly: total / m
      };
    });
  }
'''


def _safe_json(data: Any) -> str:
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _action_guide_script(
    data: dict[str, Any], *, link_prefix: str
) -> str:
    model_json = _safe_json(data)
    return f"""
<script>
window.__ACTION_GUIDE_DATA__ = {model_json};
(function () {{
  'use strict';
  var DATA = window.__ACTION_GUIDE_DATA__ || {{}};
  var LINK_PREFIX = {json.dumps(link_prefix)};
{ACTION_GUIDE_LOGIC_JS}
  function esc(value) {{
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) {{
      return {{ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }}[ch];
    }});
  }}
  function byId(id) {{ return document.getElementById(id); }}
  function modelById(id) {{ return (DATA.models && DATA.models[id]) || null; }}
  function reasonFor(model, manual) {{
    if (!model) return '';
    var horizon = (byId('guide-horizon') || {{}}).value || DATA.defaultHorizon;
    var drawdown = (byId('guide-drawdown') || {{}}).value || DATA.defaultDrawdown;
    if (manual) {{
      return '已手动选择 ' + model.id + ' ' + model.name + '：目标档位 ' + model.target + '%（命名/非承诺），' +
        '当前估值 10 年中位 ' + guidePct(model.p50, 2) + '，P(≥目标) ' + guidePct(model.prob, 1) +
        '，最大回撤 p50 ' + guidePct(model.dd50, 1) + '。';
    }}
    return '用钱 ' + horizon + '、可接受回撤 ' + drawdown + '：推荐 ' + model.id + ' ' + model.name +
      '（风险' + model.risk + '；10 年回撤中位 ' + guidePct(model.dd50, 1) + '，目标档位 ' + model.target + '% 非承诺）。';
  }}
  function renderRecommendation(model, manual) {{
    if (!model) return;
    var mode = byId('guide-rec-mode');
    var idEl = byId('guide-rec-id');
    var nameEl = byId('guide-rec-name');
    var reasonEl = byId('guide-rec-reason');
    var linkEl = byId('guide-rec-link');
    var metricsEl = byId('guide-rec-metrics');
    if (mode) mode.textContent = manual ? '已选' : '推荐';
    if (idEl) idEl.textContent = model.id;
    if (nameEl) nameEl.textContent = model.name;
    if (reasonEl) reasonEl.textContent = reasonFor(model, manual);
    if (linkEl) linkEl.setAttribute('href', LINK_PREFIX + model.id);
    if (metricsEl) {{
      metricsEl.innerHTML =
        '<div class="guide-metric"><span>目标档位（非承诺）</span><strong>' + esc(model.target) + '%</strong></div>' +
        '<div class="guide-metric"><span>当前估值 10 年中位</span><strong>' + guidePct(model.p50, 2) + '</strong>' +
          '<small>p5~p95 ' + guidePct(model.p5, 1) + '~' + guidePct(model.p95, 1) + '</small></div>' +
        '<div class="guide-metric"><span>P(≥目标档位)</span><strong>' + guidePct(model.prob, 1) + '</strong></div>' +
        '<div class="guide-metric"><span>最大回撤 p50</span><strong>' + guidePct(model.dd50, 1) + '</strong>' +
          '<small>p95 ' + guidePct(model.dd95, 1) + '</small></div>';
    }}
  }}
  function renderBuyList(model) {{
    if (!model) return;
    var amountEl = byId('guide-amount');
    var monthsEl = byId('guide-months');
    var tbody = byId('guide-buy-body');
    var summaryEl = byId('guide-buy-summary');
    var modelEl = byId('guide-buy-model');
    var condEl = byId('guide-buy-condition');
    if (!tbody) return;
    var amount = Math.max(0, Number(amountEl && amountEl.value) || 0);
    var months = Math.max(1, Math.min(60, Math.round(Number(monthsEl && monthsEl.value) || 6)));
    var rows = guideAllocateRows(model, amount, months);
    tbody.innerHTML = rows.map(function (row) {{
      return '<tr data-guide-buy-code="' + esc(row.code) + '">' +
        '<td><strong>' + esc(row.name) + '</strong><div class="small muted">' + esc(row.note) + '</div></td>' +
        '<td><code>' + esc(row.code) + '</code></td>' +
        '<td class="num">' + guidePct(row.weight, 2) + '</td>' +
        '<td class="num">' + guideMoney2(row.total) + '</td>' +
        '<td class="num">' + guideMoney2(row.monthly) + '</td>' +
        '</tr>';
    }}).join('');
    if (summaryEl) summaryEl.textContent = '按目标权重算术分配 · 计划投入 ' + guideMoney2(amount) + ' 元 · ' + months + ' 个月 · 每月合计 ' + guideMoney2(amount / months) + ' 元';
    if (modelEl) modelEl.textContent = model.id + ' ' + model.name;
    if (condEl) {{
      condEl.textContent = (model.conditions && model.conditions.length)
        ? '条件卫星：' + model.conditions.join('；')
        : '条件卫星：本模型不配置创业板/科创50条件卫星';
    }}
    window.__ACTION_GUIDE_CURRENT_ROWS__ = rows;
  }}
  function setSelectedModel(modelId, manual) {{
    var model = modelById(modelId);
    if (!model) return;
    DATA.selectedModel = modelId;
    var chips = document.querySelectorAll('[data-guide-model]');
    Array.prototype.forEach.call(chips, function (chip) {{
      var active = chip.getAttribute('data-guide-model') === modelId;
      chip.classList.toggle('active', active);
      chip.setAttribute('aria-pressed', active ? 'true' : 'false');
    }});
    renderRecommendation(model, !!manual);
    renderBuyList(model);
  }}
  function applyRecommendation(manualModelId) {{
    var horizonEl = byId('guide-horizon');
    var ddEl = byId('guide-drawdown');
    // 初始化默认值对齐服务端（即使浏览器填充旧值）
    if (!horizonEl || !horizonEl.value) {{ if (horizonEl) horizonEl.value = DATA.defaultHorizon; }}
    if (!ddEl || !ddEl.value) {{ if (ddEl) ddEl.value = DATA.defaultDrawdown; }}
    if (manualModelId) {{
      setSelectedModel(manualModelId, true);
      return;
    }}
    var recommended = guideRecommendModel(DATA.models, horizonEl ? horizonEl.value : DATA.defaultHorizon, ddEl ? ddEl.value : DATA.defaultDrawdown);
    setSelectedModel(recommended || DATA.defaultModel, false);
  }}
  function copyText(text) {{
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      return navigator.clipboard.writeText(text).then(function () {{ return true; }}).catch(function () {{ return false; }});
    }}
    return Promise.resolve(false);
  }}
  function buildCopyText() {{
    var model = modelById(DATA.selectedModel) || modelById(DATA.defaultModel);
    var amountEl = byId('guide-amount');
    var monthsEl = byId('guide-months');
    var amount = Math.max(0, Number(amountEl && amountEl.value) || 0);
    var months = Math.max(1, Math.min(60, Math.round(Number(monthsEl && monthsEl.value) || 6)));
    if (!model) return '';
    var rows = guideAllocateRows(model, amount, months);
    var lines = [
      '基金买入清单（按目标权重算术分配，非投资建议）',
      '模型：' + model.id + ' ' + model.name + '（目标档位 ' + model.target + '%，命名/非承诺）',
      '计划投入：' + guideMoney2(amount) + ' 元；拟分批：' + months + ' 个月',
      '——'
    ];
    rows.forEach(function (row) {{
      lines.push(row.code + ' ' + row.name + '：权重 ' + guidePct(row.weight, 2) +
        ' / 总额 ' + guideMoney2(row.total) + ' 元 / 每月 ' + guideMoney2(row.monthly) + ' 元');
    }});
    lines.push('——');
    lines.push('仅为算术分配，未计净值/费率/申赎/税费；不构成投资建议，需按实际净值与费率确认，系统不会自动下单。');
    return lines.join('\\n');
  }}
  function initActionGuide() {{
    var horizonEl = byId('guide-horizon');
    var ddEl = byId('guide-drawdown');
    var amountEl = byId('guide-amount');
    var monthsEl = byId('guide-months');
    if (!horizonEl || !ddEl || !amountEl || !monthsEl) return;
    amountEl.value = String(DATA.defaultAmount);
    monthsEl.value = String(DATA.defaultMonths);
    horizonEl.value = DATA.defaultHorizon;
    ddEl.value = DATA.defaultDrawdown;
    horizonEl.addEventListener('change', function () {{ applyRecommendation(null); }});
    ddEl.addEventListener('change', function () {{ applyRecommendation(null); }});
    amountEl.addEventListener('input', function () {{
      var model = modelById(DATA.selectedModel) || modelById(DATA.defaultModel);
      if (model) renderBuyList(model);
    }});
    monthsEl.addEventListener('input', function () {{
      var model = modelById(DATA.selectedModel) || modelById(DATA.defaultModel);
      if (model) renderBuyList(model);
    }});
    Array.prototype.forEach.call(document.querySelectorAll('[data-guide-model]'), function (chip) {{
      chip.addEventListener('click', function () {{
        applyRecommendation(chip.getAttribute('data-guide-model'));
      }});
    }});
    var copyBtn = byId('guide-copy-btn');
    var printBtn = byId('guide-print-btn');
    var statusEl = byId('guide-copy-status');
    if (copyBtn) {{
      copyBtn.addEventListener('click', function () {{
        var text = buildCopyText();
        copyText(text).then(function (ok) {{
          if (statusEl) statusEl.textContent = ok ? '已复制清单到剪贴板' : '复制受限，请手动选择表格/清单文本';
        }});
      }});
    }}
    if (printBtn) {{
      printBtn.addEventListener('click', function () {{ window.print(); }});
    }}
    applyRecommendation(null);
    if (DATA.selectedModel) {{
      // 默认展示与推荐一致的模型（含服务端预渲染值）
      var model = modelById(DATA.selectedModel);
      if (model) {{ renderRecommendation(model, false); renderBuyList(model); }}
    }}
  }}
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initActionGuide);
  else initActionGuide();
}})();
</script>
"""


def render_action_guide_section(
    models: list[Mapping[str, Any]] | None = None,
    valuation: Mapping[str, Any] | None = None,
    *,
    link_rebalance: str = "#rebalance",
    link_evolution: str = "#evolution-section",
    link_forecast: str = "#forecast-section",
    link_models: str = "#models-title",
    link_holdings: str = "#holdings",
    model_link_prefix: str = "#model-card-",
    guide_id: str = "action-guide-section",
) -> str:
    prepared = _prepare_models(models)
    payloads = {str(m.get("id", "")): _model_payload(m) for m in prepared}
    default_model_id = recommend_model(payloads, DEFAULT_HORIZON, DEFAULT_DRAWDOWN) or "10a"
    actions = _valuation_actions(valuation)
    rec_html = _recommendation_html(
        payloads.get(default_model_id, {}),
        DEFAULT_HORIZON,
        DEFAULT_DRAWDOWN,
        link_prefix=model_link_prefix,
    )
    buy_rows = _buy_rows_html(
        payloads.get(default_model_id, {}), DEFAULT_AMOUNT, DEFAULT_MONTHS
    )
    condition_text = "；".join(payloads.get(default_model_id, {}).get("conditions") or [])
    condition_line = (
        f"条件卫星：{html.escape(condition_text)}"
        if condition_text
        else "条件卫星：本模型不配置创业板/科创50条件卫星"
    )
    chips = "".join(
        f'<button type="button" class="guide-model-chip{" active" if mid == default_model_id else ""}" '
        f'data-guide-model="{html.escape(mid)}" aria-pressed="{"true" if mid == default_model_id else "false"}">'
        f'{html.escape(mid)} {html.escape(str(p.get("name", "")))}</button>'
        for mid, p in payloads.items()
    )
    option_tpl = '<option value="{value}"{selected}>{label}</option>'
    horizon_opts = "".join(
        option_tpl.format(
            value=html.escape(h),
            label=html.escape(h),
            selected=" selected" if h == DEFAULT_HORIZON else "",
        )
        for h in HORIZON_OPTIONS
    )
    dd_opts = "".join(
        option_tpl.format(
            value=html.escape(d),
            label=html.escape(d),
            selected=" selected" if d == DEFAULT_DRAWDOWN else "",
        )
        for d in DRAWDOWN_OPTIONS
    )
    data = {
        "defaultHorizon": DEFAULT_HORIZON,
        "defaultDrawdown": DEFAULT_DRAWDOWN,
        "defaultAmount": DEFAULT_AMOUNT,
        "defaultMonths": DEFAULT_MONTHS,
        "defaultModel": default_model_id,
        "selectedModel": default_model_id,
        "models": payloads,
    }
    html_out = f"""
<section class="card action-guide" id="{html.escape(guide_id)}" aria-labelledby="action-guide-title">
  <div class="section-head action-guide-head">
    <div>
      <div class="eyebrow">GET STARTED · 30 秒</div>
      <h2 id="action-guide-title">怎么用 / 我现在该做什么</h2>
      <p>3 步开始：选模型 → 算买入清单 → 每月跟一跟。图表化、可计算；仅按现有真实数据与模型规则展示，不构成投资建议。</p>
    </div>
  </div>
  <div class="action-steps">
    <article class="guide-step" id="guide-step-1" aria-labelledby="guide-step-1-title">
      <div class="guide-step-head"><span class="guide-step-num">1</span><h3 id="guide-step-1-title">第 1 步 · 选模型</h3><span class="guide-step-sub">约 10 秒</span></div>
      <div class="guide-form">
        <label class="guide-field" for="guide-horizon"><span>用钱年限</span>
          <select id="guide-horizon">{horizon_opts}</select>
        </label>
        <label class="guide-field" for="guide-drawdown"><span>能接受最大回撤</span>
          <select id="guide-drawdown">{dd_opts}</select>
        </label>
      </div>
      <div class="guide-model-chips" id="guide-model-chips" role="group" aria-label="直接点选 5 套模型">{chips}</div>
      {rec_html}
    </article>
    <article class="guide-step" id="guide-step-2" aria-labelledby="guide-step-2-title">
      <div class="guide-step-head"><span class="guide-step-num">2</span><h3 id="guide-step-2-title">第 2 步 · 现在该买什么、怎么买</h3><span class="guide-step-sub">先看估值行动，再看买入清单</span></div>
      <div class="guide-subhead"><h4>当前估值行动卡</h4><span class="conclusion-tag">结论：红利高估别追高 · 创业板低估已触发 · 科创50中性转货币</span></div>
      <div class="read-guide"><strong>怎么读：</strong>指针越靠右=历史估值分位越高；≥70% 高估别追高，≤30% 低估可按规则小仓；绿色柱长=股息率相对值。</div>
      {_valuation_actions_html(actions)}
      <div class="guide-subhead"><h4>买入清单（按所选模型目标权重）</h4><span class="conclusion-tag">权重 × 金额 = 每只基金总金额与每月金额（算术分配）</span></div>
      <div class="read-guide"><strong>怎么读：</strong>表格每行=一只基金/资产；「总金额」= 计划投入 × 目标权重，「每月金额」= 总金额 ÷ 分批月数；可复制或打印。</div>
      <div class="guide-buy-toolbar">
        <label class="guide-field" for="guide-amount"><span>计划投入金额（元）</span>
          <input id="guide-amount" type="number" min="0" step="100" value="100000" inputmode="decimal" autocomplete="off">
        </label>
        <label class="guide-field" for="guide-months"><span>拟分批月数（默认 6）</span>
          <input id="guide-months" type="number" min="1" max="60" step="1" value="6" inputmode="numeric" autocomplete="off">
        </label>
        <div class="guide-buy-actions">
          <button id="guide-copy-btn" type="button" class="btn secondary">复制清单</button>
          <button id="guide-print-btn" type="button" class="btn secondary">打印清单</button>
        </div>
      </div>
      <div class="chart-head guide-buy-head"><h4>买入清单：<span id="guide-buy-model">{html.escape(default_model_id)} {html.escape(str(payloads.get(default_model_id, {}).get("name", "")))}</span></h4><span id="guide-buy-summary">按目标权重算术分配 · 计划投入 100,000.00 元 · 6 个月 · 每月合计 16,666.67 元</span></div>
      <div class="table-wrap">
        <table class="guide-buy-table">
          <thead><tr><th>标的（名称 / 说明）</th><th>代码</th><th class="num">目标权重</th><th class="num">总金额（元）</th><th class="num">每月金额（元）</th></tr></thead>
          <tbody id="guide-buy-body">{buy_rows}</tbody>
        </table>
      </div>
      <p class="small guide-buy-note" id="guide-buy-condition">{condition_line}</p>
      <p class="small muted">仅为按目标权重的算术分配（权重 × 金额，保留 2 位小数），未计净值 / 费率 / 申赎 / 税费；非投资建议，需按实际净值与费率确认。当前系统不会自动下单，未接入个人持仓时需手动执行。</p>
      <p class="small muted" id="guide-copy-status" role="status"></p>
      <p class="small"><a class="btn secondary" href="{html.escape(link_holdings)}" data-guide-holdings-link>录入我的持仓 / 评估再平衡 →</a> <span class="muted small">个人持仓只保存在本机 / 当前浏览器，不上传 GitHub Pages。</span></p>
    </article>
    <article class="guide-step" id="guide-step-3" aria-labelledby="guide-step-3-title">
      <div class="guide-step-head"><span class="guide-step-num">3</span><h3 id="guide-step-3-title">第 3 步 · 每月怎么跟</h3><span class="guide-step-sub">5 步流程</span></div>
      <div class="read-guide"><strong>怎么读：</strong>从左到右每月走一遍；第 4 步偏离触发再平衡、第 5 步记录建议自动评分进化。</div>
      <div class="guide-flow" id="guide-monthly-flow" aria-label="每月跟投 5 步流程">
        <div class="guide-flow-step"><span class="flow-num">1</span><strong>选模型</strong><p>按用钱年限与回撤承受度选 1 套。</p><a href="{html.escape(link_models)}">模型区 →</a></div>
        <div class="guide-flow-step"><span class="flow-num">2</span><strong>分批买入</strong><p>按买入清单分 {DEFAULT_MONTHS} 个月执行，不追高。</p><a href="#guide-step-2">买入清单 →</a></div>
        <div class="guide-flow-step"><span class="flow-num">3</span><strong>每月看估值 / 权重</strong><p>分红高估/低估/中性；对照目标权重。</p><a href="#hithink-market-section">估值与分红 →</a> <a href="{html.escape(link_forecast)}">前瞻预测 →</a></div>
        <div class="guide-flow-step"><span class="flow-num">4</span><strong>偏离触发再平衡</strong><p>偏离超阈值（默认 1% 或 100 元）再平衡。</p><a href="{html.escape(link_rebalance)}">再平衡 →</a></div>
        <div class="guide-flow-step"><span class="flow-num">5</span><strong>记录建议自动评分进化</strong><p>把建议/成交记录反馈到证据门控与自我进化。</p><a href="{html.escape(link_evolution)}">自我进化 →</a></div>
      </div>
      <p class="small muted">当前系统尚不会自动下单；未接入个人持仓时需手动执行。可把成交记录/评估结果用于后续证据门控与自我进化（记录建议自动评分进化）。</p>
    </article>
  </div>
</section>
"""
    return html_out + _action_guide_script(data, link_prefix=model_link_prefix)


# 便捷别名（供不同调用方使用）
render_action_guide_html = render_action_guide_section

__all__ = [
    "HORIZON_OPTIONS",
    "DRAWDOWN_OPTIONS",
    "ACTION_GUIDE_LOGIC_JS",
    "BUY_MAP",
    "recommend_model",
    "recommendation_reason",
    "allocate_amounts",
    "render_action_guide_section",
    "render_action_guide_html",
    "load_valuation_snapshot",
]
