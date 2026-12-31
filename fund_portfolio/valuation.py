"""估值条件与条件卫星仓位（创业板指 / 科创50 仅在低估时配置）。

数据来源要求真实：``data/valuation_snapshot.json`` 中 PE/PB/历史分位由未来接入的
同花顺 MCP / 天天基金等真实估值数据填充；未接入时 percentile 为 null、status 为
pending_data，按未触发处理，禁止编造估值数字。

规则：
- percentile <= buy_percentile_threshold（默认 0.30）视为低估 -> 触发；
- percentile > 阈值或数据缺失/status=pending_data -> 未触发；
- 未触发的条件卫星权重转入货币指数（等待低估机会），effective 权重合计仍为 100%。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SNAPSHOT_PATH = ROOT / "data" / "valuation_snapshot.json"
DEFAULT_CONFIG_PATH = ROOT / "data" / "valuation_config.json"

CONDITIONAL_INDEX: dict[str, dict[str, str]] = {
    "创业板指数": {
        "index_code": "399006",
        "index_name": "创业板指",
        "sub_key": "创业板指",
    },
    "科创板指数": {
        "index_code": "000688",
        "index_name": "科创50",
        "sub_key": "科创50",
    },
}
VALUATION_INDEX_CATEGORY: dict[str, str] = {
    "399006": "创业板指数",
    "000688": "科创板指数",
    "创业板指": "创业板指数",
    "科创50": "科创板指数",
}


class ValuationError(ValueError):
    """估值快照或配置不合法。"""


def _resolve_path(path: str | Path | None, default: Path) -> Path:
    if path is None:
        return default
    candidate = Path(path)
    if candidate.exists() or candidate.is_absolute():
        return candidate
    fallback = ROOT / candidate
    return fallback if fallback.exists() else candidate


def load_valuation_snapshot(path: str | Path | None = None) -> dict[str, Any]:
    file_path = _resolve_path(path, DEFAULT_SNAPSHOT_PATH)
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValuationError(f"找不到估值快照文件: {file_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValuationError(f"估值快照不是合法 JSON ({file_path}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValuationError("估值快照顶层必须是对象")
    indices = data.get("indices")
    if not isinstance(indices, dict):
        raise ValuationError("估值快照缺少 indices 对象")
    return data


def load_valuation_config(path: str | Path | None = None) -> dict[str, Any]:
    file_path = _resolve_path(path, DEFAULT_CONFIG_PATH)
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValuationError(f"找不到估值条件配置: {file_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValuationError(f"估值条件配置不是合法 JSON ({file_path}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValuationError("估值条件配置顶层必须是对象")
    threshold = data.get("buy_percentile_threshold", 0.30)
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(float(threshold))
        or float(threshold) < 0
        or float(threshold) > 1
    ):
        raise ValuationError("buy_percentile_threshold 必须在 [0, 1] 区间")
    return data


def _format_state(triggered: bool, has_data: bool) -> str:
    if not has_data:
        return "待估值数据→未触发"
    return "低估→已触发" if triggered else "未低估→未触发"


def evaluate_valuation(
    snapshot: str | Path | Mapping[str, Any] | None = None,
    config: str | Path | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """评估估值快照，返回每个指数的触发状态与条件说明。"""
    snap = (
        load_valuation_snapshot(snapshot)
        if not isinstance(snapshot, Mapping)
        else dict(snapshot)
    )
    cfg = (
        load_valuation_config(config)
        if not isinstance(config, Mapping)
        else dict(config)
    )
    threshold = float(cfg.get("buy_percentile_threshold", 0.30))
    fallback = str(cfg.get("fallback_category", "货币指数"))
    indices = snap.get("indices") if isinstance(snap.get("indices"), Mapping) else {}
    results: dict[str, dict[str, Any]] = {}
    conditions: dict[str, dict[str, Any]] = {}
    for category, mapping in CONDITIONAL_INDEX.items():
        code = mapping["index_code"]
        raw_item = indices.get(code) if isinstance(indices, Mapping) else None
        item = raw_item if isinstance(raw_item, Mapping) else {}
        raw_percentile = item.get("percentile")
        percentile: float | None = None
        if (
            isinstance(raw_percentile, (int, float))
            and not isinstance(raw_percentile, bool)
            and math.isfinite(float(raw_percentile))
            and 0.0 <= float(raw_percentile) <= 1.0
        ):
            percentile = float(raw_percentile)
        raw_status = item.get("status")
        has_data = percentile is not None and raw_status != "pending_data"
        triggered = bool(has_data and percentile is not None and percentile <= threshold)
        if not has_data:
            status = "pending_data"
        else:
            status = "triggered" if triggered else "not_triggered"
        info = {
            "category": category,
            "index_code": code,
            "index_name": str(item.get("name") or mapping["index_name"]),
            "pe": item.get("pe"),
            "pb": item.get("pb"),
            "percentile": percentile,
            "threshold": threshold,
            "status": status,
            "raw_status": raw_status,
            "triggered": triggered,
            "has_data": has_data,
            "label": _format_state(triggered, has_data),
            "fallback_category": fallback,
            "note": str(item.get("note") or ""),
        }
        results[code] = info
        conditions[category] = info
    return {
        "as_of": snap.get("as_of"),
        "source": snap.get("source"),
        "threshold": threshold,
        "fallback_category": fallback,
        "indices": results,
        "conditions": conditions,
    }


def _fmt_pct(value: float) -> str:
    pct = float(value) * 100.0
    if abs(pct - round(pct)) < 1e-9:
        return f"{int(round(pct))}%"
    return f"{pct:.2f}%"


def _conditional_entries(model: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = model.get("conditional_satellites")
    entries: list[dict[str, Any]] = []
    if isinstance(raw, list) and raw:
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            category = str(item.get("category") or "")
            if category not in CONDITIONAL_INDEX:
                continue
            default = CONDITIONAL_INDEX[category]
            entries.append(
                {
                    "category": category,
                    "sub_key": str(item.get("sub_key") or default["sub_key"]),
                    "index_code": str(item.get("valuation_index") or item.get("index_code") or default["index_code"]),
                    "index_name": str(item.get("label") or default["index_name"]),
                }
            )
        return entries
    # 未显式声明时，根据权重中出现的条件类别/子类自动推断
    category_weights = model.get("index_category_weights") or {}
    sub_weights = model.get("sub_allocation") or {}
    for category, default in CONDITIONAL_INDEX.items():
        has_weight = float(category_weights.get(category, 0) or 0) > 0 or float(
            sub_weights.get(default["sub_key"], 0) or 0
        ) > 0 or float(sub_weights.get(category, 0) or 0) > 0
        if has_weight:
            entries.append(
                {
                    "category": category,
                    "sub_key": default["sub_key"],
                    "index_code": default["index_code"],
                    "index_name": default["index_name"],
                }
            )
    return entries


def apply_valuation_to_model(
    model: Mapping[str, Any],
    snapshot: str | Path | Mapping[str, Any] | None = None,
    config: str | Path | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """返回带有效权重、条件状态与中文展示说明的模型副本（不修改原始对象）。"""
    evaluation = evaluate_valuation(snapshot, config)
    threshold = evaluation["threshold"]
    fallback = evaluation["fallback_category"]
    conditions_by_cat = evaluation["conditions"]

    result = dict(model)
    raw_cat = model.get("index_category_weights") or {}
    raw_sub = model.get("sub_allocation") or {}
    effective_cat = {str(k): float(v) for k, v in raw_cat.items()}
    effective_sub = {str(k): float(v) for k, v in raw_sub.items()}
    entries = _conditional_entries(model)
    conditions_out: list[dict[str, Any]] = []
    display_lines: list[str] = []

    for entry in entries:
        category = entry["category"]
        sub_key = entry["sub_key"]
        info = conditions_by_cat.get(category) or evaluation["indices"].get(entry["index_code"])
        if info is None:
            continue
        triggered = bool(info["triggered"])
        requested_cat = float(effective_cat.get(category, 0.0) or 0.0)
        applied_cat = requested_cat if triggered else 0.0
        moved_cat = requested_cat - applied_cat
        if moved_cat > 1e-12:
            effective_cat[category] = 0.0
            effective_cat[fallback] = float(effective_cat.get(fallback, 0.0)) + moved_cat
        else:
            effective_cat[category] = applied_cat
        # 子类权重：支持子类键（创业板指/科创50）或类别键
        requested_sub = 0.0
        used_sub_key = sub_key
        if sub_key in effective_sub:
            requested_sub = float(effective_sub.get(sub_key, 0.0) or 0.0)
            used_sub_key = sub_key
        elif category in effective_sub:
            requested_sub = float(effective_sub.get(category, 0.0) or 0.0)
            used_sub_key = category
        focused = effective_sub if used_sub_key in effective_sub else None
        applied_sub = requested_sub if triggered else 0.0
        moved_sub = requested_sub - applied_sub
        if focused is not None and (triggered or moved_sub > 1e-12):
            if triggered:
                focused[used_sub_key] = applied_sub
            else:
                focused[category if used_sub_key == category else used_sub_key] = 0.0
                focused[fallback] = float(focused.get(fallback, 0.0)) + moved_sub
        display_weight = requested_cat if requested_cat > 1e-12 else requested_sub
        applied_weight = applied_cat if requested_cat > 1e-12 else applied_sub
        condition = {
            "category": category,
            "sub_key": sub_key,
            "index_code": info["index_code"],
            "index_name": info["index_name"],
            "percentile": info["percentile"],
            "threshold": threshold,
            "triggered": triggered,
            "status": info["status"],
            "state": info["label"],
            "requested_weight": display_weight,
            "effective_weight": applied_weight,
            "moved_to": fallback if (display_weight - applied_weight) > 1e-12 else None,
            "note": info.get("note", ""),
        }
        conditions_out.append(condition)
        display_lines.append(
            f"{info['index_name']}（仅低估时）目标 {_fmt_pct(display_weight)}"
            f"（当前状态：{info['label']}，实际 {_fmt_pct(applied_weight)}"
            f"{'，转入货币' if condition['moved_to'] else ''}；阈值：历史分位≤{_fmt_pct(threshold)}）"
        )

    result["effective_index_category_weights"] = effective_cat
    result["effective_sub_allocation"] = effective_sub
    result["valuation_conditions"] = conditions_out
    result["conditional_display"] = display_lines
    result["valuation_meta"] = {
        "as_of": evaluation.get("as_of"),
        "source": evaluation.get("source"),
        "threshold": threshold,
        "fallback_category": fallback,
        "rule": "历史估值分位（PE/PB）≤ 阈值视为低估并触发；未触发/未知/高估时权重转为 0 并转入货币指数",
    }
    return result


def format_valuation_summary(
    snapshot: str | Path | Mapping[str, Any] | None = None,
    config: str | Path | Mapping[str, Any] | None = None,
) -> str:
    evaluation = evaluate_valuation(snapshot, config)
    lines = [
        "=== 估值条件状态（创业板指 / 科创50 仅低估时配置） ===",
        f"快照日期: {evaluation.get('as_of') or '-'} | 低估阈值: 历史分位 <= {_fmt_pct(evaluation['threshold'])} | "
        f"未触发 fallback: {evaluation['fallback_category']}",
        f"数据源: {evaluation.get('source') or '-'}",
        "",
    ]
    for code, info in evaluation["indices"].items():
        percentile = info.get("percentile")
        pct_text = _fmt_pct(percentile) if percentile is not None else "N/A"
        lines.append(
            f"- {info['index_name']} ({code}, {info['category']}): 状态={info['label']} | "
            f"percentile={pct_text} | threshold={_fmt_pct(info['threshold'])} | "
            f"triggered={'是' if info['triggered'] else '否'}"
        )
        if info.get("note"):
            lines.append(f"  说明: {info['note']}")
    lines.append("")
    lines.append(
        "更新方式：编辑 data/valuation_snapshot.json 中对应指数的 pe/pb/percentile/status"
        "（percentile 为 0-1 历史分位，数据来自同花顺 MCP/天天基金等真实估值源），"
        "当 percentile <= 阈值时条件卫星自动生效；未获取时保持 percentile=null、status=pending_data。"
    )
    return "\n".join(lines)
