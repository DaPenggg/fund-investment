"""估值快照、条件卫星仓位与估值/周期状态（纯 Python 3.10 标准库）。

数据来源要求真实：``data/valuation_snapshot.json`` 中的 PE/PB/历史估值分位来自公开真实来源
（当前：蛋卷基金指数估值 API ``https://danjuanfunds.com/djapi/index_eva/dj``，
抓取脚本 ``scripts/fetch_valuation.py``）；未获取/抓取失败时 percentile 为 null、
status 为 pending_data，按未触发处理，禁止编造估值数字。

约定：
- ``percentile`` 统一为 0-1 历史估值分位（0=极低估，1=极高估）；
  当前快照综合分位 = (pe_percentile + pb_percentile) / 2（metric=pe_pb_percentile）。
- 低估阈值默认 0.30，高估展示阈值默认 0.70（可在 valuation_config.json 配置）。
- 条件卫星（创业板指 399006 / 科创50 000688）：percentile <= 低估阈值 视为低估并触发；
  percentile > 阈值或数据缺失/status=pending_data 未触发；未触发权重转入货币指数。
- 红利（000015/000922/H30269）与美股（NDX/SP500）用于 10 年周期/估值均值回归调整与页面展示，
  不改变 5 套模型的目标权重。
- 手动修正：``data/valuation_config.json`` 的 ``manual_overrides``（0-1 校验 + 必须带 source/as_of），
  或 CLI ``python3 -m fund_portfolio valuation --set CODE=PERCENTILE --source ... --as-of ... --write``。
"""

from __future__ import annotations

import copy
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
# 展示/估值调整关注的非条件指数（真实数据覆盖范围）
MONITORED_INDEX_NAMES: dict[str, str] = {
    "000015": "上证红利",
    "000922": "中证红利",
    "H30269": "红利低波",
    "930955": "红利低波100",
    "NDX": "纳斯达克100",
    "SP500": "标普500",
    "518880": "黄金（518880）",
}
DIVIDEND_INDEX_CODES: tuple[str, ...] = ("000015", "000922", "H30269", "930955")
US_INDEX_CODES: tuple[str, ...] = ("NDX", "SP500")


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


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _validate_percentile(value: Any, context: str, *, allow_none: bool = True) -> float | None:
    if value is None:
        if allow_none:
            return None
        raise ValuationError(f"{context} 不能为空")
    if not _is_finite_number(value):
        raise ValuationError(f"{context} 必须是数字或 null，当前为 {value!r}")
    num = float(value)
    if num < 0.0 or num > 1.0:
        raise ValuationError(f"{context} 必须在 [0, 1] 区间（0-1 历史分位），当前为 {num}")
    return num


def validate_manual_override(code: str, override: Any) -> dict[str, Any]:
    """校验单条手动覆盖配置：percentile 0-1、必须带 source/as_of（若填写分位）。"""
    if not isinstance(override, Mapping):
        raise ValuationError(f"manual_overrides.{code} 必须是对象")
    result = dict(override)
    percentile = _validate_percentile(result.get("percentile"), f"manual_overrides.{code}.percentile")
    status = result.get("status")
    if status is not None and not isinstance(status, str):
        raise ValuationError(f"manual_overrides.{code}.status 必须是字符串")
    if status is None:
        status = "ok" if percentile is not None else "pending_data"
    if status not in ("ok", "pending_data"):
        raise ValuationError(
            f"manual_overrides.{code}.status 必须是 ok 或 pending_data，当前为 {status!r}"
        )
    if percentile is not None and status != "pending_data":
        for field in ("source", "as_of"):
            if not isinstance(result.get(field), str) or not result[field].strip():
                raise ValuationError(
                    f"manual_overrides.{code} 填写 percentile 时必须提供 {field}（来源/日期）"
                )
    result["percentile"] = percentile
    result["status"] = status
    for field in ("pe", "pb"):
        if result.get(field) is not None and not _is_finite_number(result[field]):
            raise ValuationError(f"manual_overrides.{code}.{field} 必须是有限数字或 null")
    return result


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
    if not _is_finite_number(threshold) or float(threshold) < 0 or float(threshold) > 1:
        raise ValuationError("buy_percentile_threshold 必须在 [0, 1] 区间")
    high = data.get("high_percentile_threshold", 0.70)
    if not _is_finite_number(high) or float(high) <= float(threshold) or float(high) > 1:
        raise ValuationError("high_percentile_threshold 必须在 (buy_percentile_threshold, 1] 区间")
    overrides = data.get("manual_overrides", {})
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, Mapping):
        raise ValuationError("manual_overrides 必须是对象（code -> override）")
    for code, override in overrides.items():
        validate_manual_override(str(code), override)
    return data


def build_manual_override(
    percentile: float | None,
    *,
    source: str | None = None,
    as_of: str | None = None,
    pe: float | None = None,
    pb: float | None = None,
    status: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """构造并校验一条手动覆盖记录。"""
    item: dict[str, Any] = {"percentile": percentile}
    if source is not None:
        item["source"] = source
    if as_of is not None:
        item["as_of"] = as_of
    if pe is not None:
        item["pe"] = pe
    if pb is not None:
        item["pb"] = pb
    if status is not None:
        item["status"] = status
    if note is not None:
        item["note"] = note
    return validate_manual_override("manual", item)


def _merge_manual_overrides(
    snapshot: Mapping[str, Any], config: Mapping[str, Any]
) -> dict[str, Any]:
    merged = copy.deepcopy(dict(snapshot))
    indices = merged.get("indices")
    if not isinstance(indices, dict):
        indices = {}
        merged["indices"] = indices
    overrides = config.get("manual_overrides") or {}
    for raw_code, raw_override in overrides.items():
        code = str(raw_code)
        override = validate_manual_override(code, raw_override)
        existing = indices.get(code)
        item = copy.deepcopy(dict(existing)) if isinstance(existing, Mapping) else {}
        item.setdefault("code", code)
        if "name" not in item:
            item["name"] = MONITORED_INDEX_NAMES.get(code, code)
        item.update(
            {
                "pe": override.get("pe", item.get("pe")),
                "pb": override.get("pb", item.get("pb")),
                "percentile": override.get("percentile"),
                "status": override.get("status"),
                "state": "待数据",
                "as_of": override.get("as_of"),
                "source": override.get("source") or "manual_overrides（手动配置）",
                "note": override.get("note") or "来自 valuation_config.json manual_overrides 手动填写；请核对来源与日期",
                "manual_override": True,
            }
        )
        if override.get("pe_percentile") is not None:
            item["pe_percentile"] = override["pe_percentile"]
        if override.get("pb_percentile") is not None:
            item["pb_percentile"] = override["pb_percentile"]
        indices[code] = item
    merged["manual_overrides_applied"] = sorted(str(k) for k in overrides.keys())
    return merged


def _fmt_pct(value: Any) -> str:
    if value is None:
        return "N/A"
    pct = float(value) * 100.0
    if abs(pct - round(pct)) < 1e-9:
        return f"{int(round(pct))}%"
    return f"{pct:.2f}%"


def _state_label(percentile: float | None, threshold: float, high: float, has_data: bool) -> str:
    if not has_data or percentile is None:
        return "待数据"
    if percentile <= threshold:
        return "低估"
    if percentile >= high:
        return "高估"
    return "中性"


def _format_state(triggered: bool, has_data: bool) -> str:
    if not has_data:
        return "待估值数据→未触发"
    return "低估→已触发" if triggered else "未低估→未触发"


def evaluate_valuation(
    snapshot: str | Path | Mapping[str, Any] | None = None,
    config: str | Path | Mapping[str, Any] | None = None,
    manual_overrides: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """评估估值快照，返回所有指数估值状态与条件触发说明。

    ``manual_overrides`` 可临时覆盖（不写文件）；同时自动应用 config 中的 manual_overrides。
    """
    snap_raw = (
        load_valuation_snapshot(snapshot)
        if not isinstance(snapshot, Mapping)
        else copy.deepcopy(dict(snapshot))
    )
    cfg_base = (
        load_valuation_config(config)
        if not isinstance(config, Mapping)
        else copy.deepcopy(dict(config))
    )
    if manual_overrides:
        merged_overrides = dict(cfg_base.get("manual_overrides") or {})
        merged_overrides.update({str(k): dict(v) for k, v in manual_overrides.items()})
        cfg_base["manual_overrides"] = merged_overrides
    cfg = cfg_base
    threshold = float(cfg.get("buy_percentile_threshold", 0.30))
    high_threshold = float(cfg.get("high_percentile_threshold", 0.70))
    fallback = str(cfg.get("fallback_category", "货币指数"))
    snap = _merge_manual_overrides(snap_raw, cfg)
    indices = snap.get("indices") if isinstance(snap.get("indices"), Mapping) else {}

    results: dict[str, dict[str, Any]] = {}
    conditions: dict[str, dict[str, Any]] = {}
    conditional_codes = {mapping["index_code"]: category for category, mapping in CONDITIONAL_INDEX.items()}
    # 保证条件指数即使快照缺失也会出现（pending_data）
    codes: list[str] = list(indices.keys())
    for code in CONDITIONAL_INDEX.values():
        if code["index_code"] not in codes:
            codes.append(code["index_code"])
    for code in codes:
        raw_item = indices.get(code) if isinstance(indices, Mapping) else None
        item = raw_item if isinstance(raw_item, Mapping) else {}
        raw_percentile = item.get("percentile")
        percentile: float | None = None
        if _is_finite_number(raw_percentile):
            candidate = float(raw_percentile)
            if 0.0 <= candidate <= 1.0:
                percentile = candidate
        raw_status = item.get("status")
        has_data = percentile is not None and raw_status not in ("pending_data", "not_applicable")
        is_conditional = code in conditional_codes
        state_label = _state_label(percentile, threshold, high_threshold, has_data)
        if raw_status == "not_applicable" and not is_conditional:
            triggered = False
            status = "not_applicable"
            state_label = "不适用"
            label = "不适用PE/PB（无盈利，按周期另行跟踪）"
            category = None
            index_name = str(item.get("name") or MONITORED_INDEX_NAMES.get(code, code))
            info = {
                "code": code, "index_code": code, "name": index_name, "index_name": index_name,
                "category": category, "conditional": False, "kind": item.get("kind"),
                "tracking_funds": list(item.get("tracking_funds") or []),
                "pe": item.get("pe"), "pb": item.get("pb"),
                "pe_percentile": item.get("pe_percentile"), "pb_percentile": item.get("pb_percentile"),
                "percentile": percentile, "threshold": threshold, "high_threshold": high_threshold,
                "status": status, "raw_status": raw_status, "state_label": state_label,
                "triggered": False, "has_data": False, "label": label,
                "fallback_category": None, "as_of": item.get("as_of"),
                "source": item.get("source"), "source_url": item.get("source_url"),
                "percentile_window": item.get("percentile_window"),
                "manual_override": bool(item.get("manual_override")),
                "note": str(item.get("note") or ""),
            }
            results[code] = info
            continue
        if is_conditional:
            triggered = bool(has_data and percentile is not None and percentile <= threshold)
            if not has_data:
                status = "pending_data"
            else:
                status = "triggered" if triggered else "not_triggered"
            label = _format_state(triggered, has_data)
            category = conditional_codes[code]
            index_name = str(
                item.get("name")
                or CONDITIONAL_INDEX.get(category, {}).get("index_name")
                or MONITORED_INDEX_NAMES.get(code, code)
            )
        else:
            triggered = False
            if not has_data:
                status = "pending_data"
                label = "待估值数据"
            else:
                status = {"低估": "low", "中性": "neutral", "高估": "high"}[state_label]
                label = f"{state_label}（分位 {_fmt_pct(percentile)}）"
            category = None
            index_name = str(item.get("name") or MONITORED_INDEX_NAMES.get(code, code))
        info = {
            "code": code,
            "index_code": code,
            "name": index_name,
            "index_name": index_name,
            "category": category,
            "conditional": is_conditional,
            "kind": item.get("kind"),
            "tracking_funds": list(item.get("tracking_funds") or []),
            "pe": item.get("pe"),
            "pb": item.get("pb"),
            "pe_percentile": item.get("pe_percentile"),
            "pb_percentile": item.get("pb_percentile"),
            "percentile": percentile,
            "threshold": threshold,
            "high_threshold": high_threshold,
            "status": status,
            "raw_status": raw_status,
            "state_label": state_label,
            "triggered": triggered,
            "has_data": has_data,
            "label": label,
            "fallback_category": fallback if is_conditional else None,
            "as_of": item.get("as_of"),
            "source": item.get("source"),
            "source_url": item.get("source_url"),
            "percentile_window": item.get("percentile_window"),
            "manual_override": bool(item.get("manual_override")),
            "note": str(item.get("note") or ""),
        }
        results[code] = info
        if is_conditional and category is not None:
            conditions[category] = info

    dividend_indices = {
        code: results.get(code) for code in DIVIDEND_INDEX_CODES if code in results
    }
    high_dividend = [
        code
        for code, info in dividend_indices.items()
        if info and info.get("has_data") and info.get("state_label") == "高估"
    ]
    return {
        "as_of": snap.get("as_of"),
        "fetched_at": snap.get("fetched_at"),
        "source": snap.get("source"),
        "percentile_convention": snap.get("percentile_convention"),
        "threshold": threshold,
        "high_threshold": high_threshold,
        "low_threshold": threshold,
        "fallback_category": fallback,
        "indices": results,
        "conditions": conditions,
        "dividend_indices": dividend_indices,
        "high_valuation_dividend_codes": high_dividend,
        "dividend_high_valuation_confirmed": bool(high_dividend),
        "manual_overrides_applied": list(snap.get("manual_overrides_applied") or []),
    }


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
            "as_of": info.get("as_of"),
            "source": info.get("source"),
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
        "high_threshold": evaluation.get("high_threshold"),
        "fallback_category": fallback,
        "rule": "历史估值分位（PE/PB 综合，0-1）≤ 阈值视为低估并触发；未触发/未知/高估时权重转为 0 并转入货币指数",
    }
    return result


def format_valuation_summary(
    snapshot: str | Path | Mapping[str, Any] | None = None,
    config: str | Path | Mapping[str, Any] | None = None,
) -> str:
    evaluation = evaluate_valuation(snapshot, config)
    lines = [
        "=== 估值快照与条件状态（创业板指 / 科创50 仅低估时配置；红利/美股用于 10 年估值均值回归） ===",
        f"快照日期: {evaluation.get('as_of') or '-'} | 抓取时间: {evaluation.get('fetched_at') or '-'}",
        f"低估阈值: 历史分位 <= {_fmt_pct(evaluation['threshold'])} | 高估展示阈值: >= {_fmt_pct(evaluation['high_threshold'])} | "
        f"未触发 fallback: {evaluation['fallback_category']}",
        f"分位口径: {evaluation.get('percentile_convention') or '0-1 历史估值分位（0=低估，1=高估）'}",
        f"数据源: {evaluation.get('source') or '-'}",
        "",
        "[条件卫星：创业板指 / 科创50]",
    ]
    for code, info in evaluation["conditions"].items():
        percentile = info.get("percentile")
        pct_text = _fmt_pct(percentile) if percentile is not None else "N/A"
        lines.append(
            f"- {info['index_name']} ({code}, {info['category']}): 状态={info['label']} | "
            f"percentile={pct_text} | threshold={_fmt_pct(info['threshold'])} | "
            f"triggered={'是' if info['triggered'] else '否'} | as_of={info.get('as_of') or '-'}"
        )
        if info.get("pe") is not None or info.get("pb") is not None:
            lines.append(
                f"  PE={info.get('pe')} | PB={info.get('pb')} | PE分位={_fmt_pct(info.get('pe_percentile'))} | "
                f"PB分位={_fmt_pct(info.get('pb_percentile'))}"
            )
        if info.get("note"):
            lines.append(f"  说明: {info['note']}")
    lines.append("")
    lines.append("[红利 / 美股估值状态（真实数据或 pending_data）]")
    for code, info in evaluation["indices"].items():
        if info.get("conditional"):
            continue
        percentile = info.get("percentile")
        pct_text = _fmt_pct(percentile) if percentile is not None else "N/A"
        lines.append(
            f"- {info['index_name']} ({code}): {info['label']} | percentile={pct_text} | "
            f"PE={info.get('pe')} | PB={info.get('pb')} | as_of={info.get('as_of') or '-'} | "
            f"source={info.get('source') or '-'}"
        )
    lines.append("")
    if evaluation.get("dividend_high_valuation_confirmed"):
        codes = "、".join(evaluation.get("high_valuation_dividend_codes") or [])
        lines.append(
            f"结论：真实估值数据分位显示红利指数处于高估（{codes}，综合分位 >= "
            f"{_fmt_pct(evaluation['high_threshold'])}）；10 年预测已通过可配置估值均值回归规则计入拖累，"
            "页面提示新增资金避免追高、可分批等待回归；历史估值不代表未来。"
        )
    elif evaluation.get("dividend_indices"):
        lines.append(
            "结论：红利指数真实估值数据未确认高估或为 pending_data；未获取时按假设情景处理，不编造。"
        )
    lines.append("")
    lines.append(
        "更新方式：自动抓取 `python3 scripts/fetch_valuation.py`；手动填写/修正可编辑 "
        "data/valuation_config.json 的 manual_overrides（percentile 0-1 + source/as_of），或运行 "
        "`python3 -m fund_portfolio valuation --set 000015=0.95 --source manual --as-of 2026-12-31 --write`；"
        "percentile <= 阈值时条件卫星自动生效；未获取时保持 percentile=null、status=pending_data。"
    )
    return "\n".join(lines)


def write_manual_override(
    code: str,
    percentile: float | None,
    *,
    source: str | None = None,
    as_of: str | None = None,
    pe: float | None = None,
    pb: float | None = None,
    status: str | None = None,
    note: str | None = None,
    config_path: str | Path | None = None,
) -> dict[str, Any]:
    """把一条手动覆盖写入 valuation_config.json 的 manual_overrides，并返回配置。"""
    override = validate_manual_override(
        code,
        build_manual_override(percentile, source=source, as_of=as_of, pe=pe, pb=pb, status=status, note=note),
    )
    path = _resolve_path(config_path, DEFAULT_CONFIG_PATH)
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValuationError(f"找不到估值条件配置: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValuationError(f"估值条件配置不是合法 JSON ({path}): {exc}") from exc
    overrides = config.get("manual_overrides")
    if not isinstance(overrides, dict):
        overrides = {}
    overrides[str(code)] = override
    config["manual_overrides"] = overrides
    load_valuation_config(path)  # 写入前先按旧文件校验；写入后再校验结构
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    load_valuation_config(path)
    return config
