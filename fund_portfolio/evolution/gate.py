"""经验隔离区（lessons）与证据门控、人工审批。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .genes import normalize_weights
from .storage import (
    SCHEMA_VERSION,
    append_event,
    read_json,
    utc_now_iso,
    write_json_atomic,
)

DEFAULT_GATE_CONFIG: dict[str, Any] = {
    "min_signals": 20,
    "min_regimes": 2,
    "min_risk_adjusted_improvement": 0.0,
    "require_max_drawdown_not_worse": True,
    "require_out_of_sample": True,
}

LESSON_STATUSES = ("quarantined", "approved", "rejected")


def merge_gate_config(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    merged = dict(DEFAULT_GATE_CONFIG)
    if config:
        for key, value in config.items():
            if key in merged:
                merged[key] = value
    return merged


def evaluate_gate(
    lesson: Mapping[str, Any], config: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """评估 lesson 是否通过证据门控，返回通过状态与未通过原因列表。"""
    effective = merge_gate_config(config)
    evidence = lesson.get("evidence") or {}
    failures: list[str] = []
    checks: dict[str, bool] = {}

    signals = int(evidence.get("independent_signals", 0) or 0)
    min_signals = int(effective["min_signals"])
    checks["min_signals"] = signals >= min_signals
    if not checks["min_signals"]:
        failures.append(f"独立信号数 {signals} < 最小要求 {min_signals}")

    regimes = evidence.get("regimes_covered") or []
    unique_regimes = sorted({str(item) for item in regimes if str(item)})
    min_regimes = int(effective["min_regimes"])
    checks["min_regimes"] = len(unique_regimes) >= min_regimes
    if not checks["min_regimes"]:
        failures.append(f"覆盖市场状态数 {len(unique_regimes)} < 最小要求 {min_regimes}")

    improvement = float(evidence.get("post_cost_risk_adjusted_improvement", 0.0) or 0.0)
    min_improvement = float(effective["min_risk_adjusted_improvement"])
    checks["risk_adjusted_improvement"] = improvement > min_improvement
    if not checks["risk_adjusted_improvement"]:
        failures.append(
            f"扣费后风险调整收益提升 {improvement:.4f} 未大于阈值 {min_improvement:.4f}"
        )

    if effective["require_max_drawdown_not_worse"]:
        worsened = bool(evidence.get("max_drawdown_worsened", True))
        checks["max_drawdown_not_worse"] = not worsened
        if not checks["max_drawdown_not_worse"]:
            failures.append("最大回撤恶化（max_drawdown_worsened=true）")
    else:
        checks["max_drawdown_not_worse"] = True

    if effective["require_out_of_sample"]:
        oos_confirmed = bool(evidence.get("out_of_sample_confirmed", False))
        checks["out_of_sample_confirmed"] = oos_confirmed
        if not checks["out_of_sample_confirmed"]:
            failures.append("缺少样本外确认（out_of_sample_confirmed=false）")
    else:
        checks["out_of_sample_confirmed"] = True

    return {
        "passed": len(failures) == 0,
        "failures": failures,
        "checks": checks,
        "config": effective,
        "evaluated_at": utc_now_iso(),
    }


def load_lessons(root: str | Path) -> dict[str, Any]:
    path = Path(root) / "lessons.json"
    state = read_json(path)
    if not isinstance(state, dict) or not isinstance(state.get("lessons"), list):
        state = {"schema_version": SCHEMA_VERSION, "lessons": []}
    return state


def save_lessons(root: str | Path, state: Mapping[str, Any]) -> None:
    write_json_atomic(Path(root) / "lessons.json", state)


def find_lesson(state: Mapping[str, Any], lesson_id: str) -> dict[str, Any]:
    for lesson in state.get("lessons", []):
        if lesson.get("id") == lesson_id:
            return lesson
    raise ValueError(f"找不到 lesson: {lesson_id}")


def list_lessons(root: str | Path) -> list[dict[str, Any]]:
    return list(load_lessons(root).get("lessons", []))


def load_gate_config(root: str | Path) -> dict[str, Any]:
    meta = read_json(Path(root) / "meta.json", {}) or {}
    return merge_gate_config(meta.get("gate_config"))


def active_lessons(state: Mapping[str, Any]) -> list[dict[str, Any]]:
    """只返回 approved lesson；quarantined/rejected 永远不能进入策略约束。"""
    return [
        lesson
        for lesson in state.get("lessons", [])
        if lesson.get("status") == "approved"
    ]


def approve_lesson(
    root: str | Path,
    lesson_id: str,
    reviewer: str = "user",
    note: str = "",
) -> dict[str, Any]:
    """人工批准 lesson：必须先通过证据门控，并追加审计事件。"""
    state = load_lessons(root)
    lesson = find_lesson(state, lesson_id)
    if lesson.get("status") != "quarantined":
        raise ValueError(
            f"lesson {lesson_id} 当前状态为 {lesson.get('status')}，只能批准 quarantined 状态的候选"
        )
    gate_result = evaluate_gate(lesson, load_gate_config(root))
    if not gate_result["passed"]:
        raise ValueError(
            "门控未通过，不能批准: " + "；".join(gate_result["failures"])
        )
    lesson["status"] = "approved"
    lesson["gate"] = gate_result
    lesson["reviewed_at"] = utc_now_iso()
    lesson["reviewed_by"] = reviewer
    lesson["review_note"] = note
    save_lessons(root, state)
    append_event(
        root,
        "lesson_approved",
        {
            "lesson_id": lesson_id,
            "reviewer": reviewer,
            "note": note,
            "evidence": lesson.get("evidence", {}),
            "rule": lesson.get("rule", {}),
        },
    )
    return lesson


def reject_lesson(
    root: str | Path,
    lesson_id: str,
    reviewer: str = "user",
    note: str = "",
) -> dict[str, Any]:
    state = load_lessons(root)
    lesson = find_lesson(state, lesson_id)
    if lesson.get("status") == "rejected":
        raise ValueError(f"lesson {lesson_id} 已被拒绝")
    previous_status = lesson.get("status")
    lesson["status"] = "rejected"
    lesson["gate"] = evaluate_gate(lesson, load_gate_config(root))
    lesson["reviewed_at"] = utc_now_iso()
    lesson["reviewed_by"] = reviewer
    lesson["review_note"] = note
    save_lessons(root, state)
    append_event(
        root,
        "lesson_rejected",
        {
            "lesson_id": lesson_id,
            "previous_status": previous_status,
            "reviewer": reviewer,
            "note": note,
        },
    )
    return lesson


def apply_lessons_to_weights(
    base_weights: Mapping[str, float],
    current_weights: Mapping[str, float],
    regime_label: str,
    lessons_state: Mapping[str, Any],
) -> dict[str, Any]:
    """把已批准 lesson 应用到目标权重；结构上过滤掉非 approved lesson。"""
    keys = list(base_weights.keys())
    weights = normalize_weights(base_weights, keys)
    current = normalize_weights(current_weights, keys)
    equal = normalize_weights({code: 1.0 for code in keys}, keys)
    applied: list[str] = []
    actions: list[str] = []
    confidence_delta = 0.0

    for lesson in active_lessons(lessons_state):
        rule = lesson.get("rule") or {}
        if rule.get("type") != "regime_blend":
            continue
        regimes = rule.get("regimes") or []
        if regimes and regime_label not in regimes:
            continue
        blend_fraction = max(0.0, min(1.0, float(rule.get("blend_fraction", 0.5))))
        blend_to = rule.get("blend_to", "equal_weight")
        if blend_to == "equal_weight":
            target = equal
        elif blend_to == "hold":
            target = current
        elif isinstance(blend_to, dict):
            target = normalize_weights(blend_to, keys)
        else:
            continue
        combined = {
            code: (1.0 - blend_fraction) * weights[code] + blend_fraction * target[code]
            for code in keys
        }
        weights = normalize_weights(combined, keys)
        applied.append(str(lesson.get("id")))
        actions.append(str(rule.get("action", "lesson_rule")))
        confidence_delta += float(rule.get("confidence_delta", 0.0))

    return {
        "weights": weights,
        "applied_lessons": applied,
        "actions": actions,
        "confidence_delta": confidence_delta,
    }
