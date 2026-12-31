"""进化子系统的 JSON/JSONL 持久化与哈希链事件账本。"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "1.0"
GENESIS_HASH = "0" * 64


def utc_now_iso() -> str:
    """当前 UTC 时间（ISO 8601，秒级）。"""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def canonical_json(data: Any) -> str:
    """稳定序列化，用于哈希与确定性比较。"""
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: str | Path, default: Any = None) -> Any:
    file_path = Path(path)
    if not file_path.exists():
        return default
    return json.loads(file_path.read_text(encoding="utf-8"))


def write_json_atomic(path: str | Path, data: Any) -> None:
    """原子写入 JSON（先写临时文件再 rename）。"""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = file_path.with_name(file_path.name + ".tmp")
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, file_path)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    file_path = Path(path)
    if not file_path.exists():
        return []
    records: list[dict[str, Any]] = []
    with file_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def append_jsonl(path: str | Path, record: dict[str, Any]) -> None:
    """仅追加写入一行 JSON，不修改已有内容。"""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("a", encoding="utf-8") as handle:
        handle.write(canonical_json(record) + "\n")
        handle.flush()


# ---------------------------------------------------------------------------
# 哈希链事件账本
# ---------------------------------------------------------------------------

def _event_hash(event: dict[str, Any]) -> str:
    body = {key: value for key, value in event.items() if key != "hash"}
    return sha256_text(canonical_json(body))


def append_event(
    root: str | Path,
    event_type: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """向 events.jsonl 追加带哈希链的事件。"""
    root_path = Path(root)
    events_path = root_path / "events.jsonl"
    events = read_jsonl(events_path)
    prev_hash = events[-1]["hash"] if events else GENESIS_HASH
    event: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "seq": len(events) + 1,
        "timestamp": utc_now_iso(),
        "type": event_type,
        "payload": payload,
        "prev_hash": prev_hash,
    }
    event["hash"] = _event_hash(event)
    append_jsonl(events_path, event)
    return event


def verify_event_chain(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """校验事件流序号、prev_hash 与内容哈希。"""
    errors: list[str] = []
    event_list = list(events)
    prev_hash = GENESIS_HASH
    for index, event in enumerate(event_list):
        expected_seq = index + 1
        if event.get("seq") != expected_seq:
            errors.append(f"seq 不连续: 第 {index + 1} 条期望 {expected_seq}，实际 {event.get('seq')}")
        if event.get("prev_hash") != prev_hash:
            errors.append(f"prev_hash 不匹配: seq={event.get('seq')}")
        actual_hash = event.get("hash")
        computed_hash = _event_hash(event)
        if actual_hash != computed_hash:
            errors.append(f"hash 不匹配: seq={event.get('seq')}")
        if not isinstance(actual_hash, str):
            errors.append(f"缺少 hash: seq={event.get('seq')}")
            actual_hash = computed_hash
        prev_hash = actual_hash
    return {"valid": len(errors) == 0, "count": len(event_list), "errors": errors}


def verify_ledger(root: str | Path) -> dict[str, Any]:
    return verify_event_chain(read_jsonl(Path(root) / "events.jsonl"))


def replay_events(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """从 append-only 事件流重放关键状态，用于审计与校验。"""
    state: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "production_version": None,
        "decisions": [],
        "outcomes": [],
        "lessons_status": {},
        "approved_lessons": [],
        "versions": [],
        "promotions": [],
        "rollbacks": [],
        "rejected_candidates": [],
        "recommended_candidates": [],
        "runs": [],
        "generations": {},
        "initialized": False,
    }
    for event in events:
        event_type = event.get("type")
        payload = event.get("payload") or {}
        if event_type == "evolution_initialized":
            state["initialized"] = True
            state["production_version"] = payload.get("production_version")
            baseline_version = payload.get("production_version")
            if baseline_version and baseline_version not in state["versions"]:
                state["versions"].append(baseline_version)
        elif event_type == "decision_recorded":
            decision_id = payload.get("decision_id")
            if decision_id and decision_id not in state["decisions"]:
                state["decisions"].append(decision_id)
        elif event_type == "outcome_scored":
            outcome_id = payload.get("outcome_id")
            if outcome_id:
                state["outcomes"].append(outcome_id)
        elif event_type == "lesson_candidate_created":
            lesson_id = payload.get("lesson_id")
            if lesson_id:
                state["lessons_status"].setdefault(lesson_id, "quarantined")
        elif event_type == "lesson_approved":
            lesson_id = payload.get("lesson_id")
            if lesson_id:
                state["lessons_status"][lesson_id] = "approved"
                if lesson_id not in state["approved_lessons"]:
                    state["approved_lessons"].append(lesson_id)
        elif event_type == "lesson_rejected":
            lesson_id = payload.get("lesson_id")
            if lesson_id:
                state["lessons_status"][lesson_id] = "rejected"
                if lesson_id in state["approved_lessons"]:
                    state["approved_lessons"].remove(lesson_id)
        elif event_type == "version_promoted":
            version = payload.get("version")
            if version:
                state["production_version"] = version
                if version not in state["versions"]:
                    state["versions"].append(version)
                state["promotions"].append(payload)
        elif event_type == "version_rolled_back":
            version = payload.get("version")
            if version:
                state["production_version"] = version
                state["rollbacks"].append(payload)
        elif event_type == "candidate_rejected":
            state["rejected_candidates"].append(payload)
        elif event_type == "candidate_recommended":
            state["recommended_candidates"].append(payload)
        elif event_type == "generation_completed":
            run_id = payload.get("run_id")
            generation = payload.get("generation")
            if run_id is not None and generation is not None:
                state["generations"].setdefault(run_id, []).append(generation)
        elif event_type == "evolution_run_completed":
            state["runs"].append(payload)
    return state
