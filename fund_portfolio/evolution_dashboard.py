"""自我进化（RSI）面板数据汇总：读取 evolution 根目录产物，供 Web / 静态站点展示。

数据全部来自 evolution 根目录中的真实产物（events.jsonl / versions / lessons.json 等），
不编造指标；哈希链会重新计算校验。
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Mapping

from .evolution.storage import read_json, read_jsonl, verify_event_chain

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EVOLUTION_ROOT = ROOT / "evolution_demo"

DISCLAIMER = "回测/模拟推演，不代表未来收益，不构成投资建议。"
DATA_SOURCE_NOTE = (
    "真实数据来自天天基金/东方财富，截至 2026-12-31；"
    "回测/模拟推演，不代表未来收益，不构成投资建议。"
)
META_KEYS = (
    "mutation_scale",
    "crossover_rate",
    "selection_pressure",
    "elitism",
    "exploration_rate",
)
META_DESCRIPTION = (
    "进化机制自身的参数（变异强度 mutation_scale、交叉率 crossover_rate、选择压力 "
    "selection_pressure、精英保留 elitism、探索率 exploration_rate）也编码进种群一起变异与选择，"
    "即“递归/机制层自进化”。"
)
LESSON_NOTICE = (
    "隔离区（quarantined）候选不能约束决策；必须通过证据门控并经人工批准（evolve approve）后，"
    "才会进入后续决策的 approved lessons 集合。"
)


def _resolve_root(root: str | Path | None) -> Path:
    if root is None or str(root).strip() == "":
        candidate = DEFAULT_EVOLUTION_ROOT
    else:
        raw = Path(str(root)).expanduser()
        if raw.is_absolute():
            candidate = raw
        else:
            cwd_candidate = Path.cwd() / raw
            root_candidate = ROOT / raw
            candidate = cwd_candidate if cwd_candidate.exists() else root_candidate
    if not candidate.exists() or not candidate.is_dir():
        raise ValueError(f"找不到自我进化根目录: {candidate}")
    if not (candidate / "events.jsonl").exists():
        raise ValueError(f"自我进化根目录缺少 events.jsonl: {candidate}")
    return candidate.resolve()


def _display_root(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _split_summary(version_data: Mapping[str, Any], split: str) -> dict[str, Any]:
    block = ((version_data.get("metrics") or {}).get(split) or {})
    if not isinstance(block, Mapping):
        block = {}
    metrics = block.get("metrics") if isinstance(block.get("metrics"), Mapping) else {}
    return {
        "sharpe": metrics.get("sharpe_ratio"),
        "risk_adjusted_return": metrics.get("risk_adjusted_return"),
        "max_drawdown": metrics.get("max_drawdown"),
        "annualized_return": metrics.get("annualized_return"),
        "period_return": metrics.get("period_return"),
        "annualized_volatility": metrics.get("annualized_volatility"),
        "observations": metrics.get("observations"),
        "days": block.get("days"),
        "start_date": block.get("start_date"),
        "end_date": block.get("end_date"),
        "fitness": block.get("fitness"),
        "turnover": block.get("turnover"),
        "trades": block.get("trades"),
        "trading_cost": block.get("trading_cost"),
    }


def _version_sort_key(path: Path) -> tuple[int, str]:
    match = re.search(r"(\d+)", path.stem)
    return (int(match.group(1)) if match else 10**9, path.name)


def _safe_meta_genome(value: Any) -> dict[str, float | None]:
    if not isinstance(value, Mapping):
        value = {}
    result: dict[str, float | None] = {}
    for key in META_KEYS:
        raw = value.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(float(raw)):
            result[key] = float(raw)
        else:
            result[key] = None
    return result


def _has_meta_values(meta: Mapping[str, Any]) -> bool:
    return any(meta.get(key) is not None for key in META_KEYS)


def build_evolution_summary(root: str | Path | None = None) -> dict[str, Any]:
    """读取并汇总 evolution 根目录，返回可 JSON 序列化的结构化数据。"""
    root_path = _resolve_root(root)
    events = read_jsonl(root_path / "events.jsonl")
    chain = verify_event_chain(events)
    meta = read_json(root_path / "meta.json", {}) or {}
    production = read_json(root_path / "production.json", {}) or {}
    lessons_raw = (read_json(root_path / "lessons.json", {}) or {}).get("lessons") or []
    if not isinstance(lessons_raw, list):
        lessons_raw = []

    event_counts: dict[str, int] = {}
    generation_events: list[tuple[dict[str, Any], dict[str, Any]]] = []
    rejected_candidates: list[dict[str, Any]] = []
    run_events: list[dict[str, Any]] = []
    promoted_events: list[dict[str, Any]] = []

    for event in events:
        event_type = str(event.get("type") or "")
        event_counts[event_type] = event_counts.get(event_type, 0) + 1
        payload = event.get("payload") if isinstance(event.get("payload"), Mapping) else {}
        if event_type == "generation_completed":
            generation_events.append((dict(event), dict(payload)))
        elif event_type == "candidate_rejected":
            rejected_candidates.append(dict(payload))
        elif event_type == "evolution_run_completed":
            run_events.append(dict(payload))
        elif event_type == "version_promoted":
            promoted_events.append(dict(payload))

    production_version = production.get("version")
    if not production_version:
        for event in reversed(events):
            if event.get("type") in ("version_promoted", "evolution_initialized"):
                payload = event.get("payload") or {}
                production_version = (
                    payload.get("version")
                    or payload.get("production_version_after")
                    or payload.get("production_version")
                )
                if production_version:
                    break

    # 版本演进
    versions_dir = root_path / "versions"
    version_files: list[Path] = []
    if versions_dir.exists():
        version_files = sorted(versions_dir.glob("*.json"), key=_version_sort_key)
    versions: list[dict[str, Any]] = []
    seen_version_ids: set[str] = set()
    for version_file in version_files:
        data = read_json(version_file, {}) or {}
        if not isinstance(data, Mapping):
            continue
        version_id = str(data.get("version") or version_file.stem)
        if version_id in seen_version_ids:
            continue
        seen_version_ids.add(version_id)
        gene = data.get("gene") if isinstance(data.get("gene"), Mapping) else {}
        versions.append(
            {
                "version": version_id,
                "parent": data.get("parent"),
                "source": data.get("source"),
                "created_at": data.get("created_at"),
                "run_id": data.get("run_id"),
                "generation": data.get("generation"),
                "seed": data.get("seed"),
                "change_summary": data.get("change_summary", ""),
                "changes": data.get("changes") or {},
                "is_current": version_id == str(production_version or ""),
                "promoted_at": production.get("promoted_at") if version_id == str(production_version or "") else None,
                "metrics": {
                    split: _split_summary(data, split)
                    for split in ("train", "validation", "holdout")
                },
                "gene_summary": {
                    "rsi_window": gene.get("rsi_window"),
                    "rsi_weight": gene.get("rsi_weight"),
                    "rebalance_threshold": gene.get("rebalance_threshold"),
                    "meta_genome": _safe_meta_genome(gene.get("meta_genome")),
                },
            }
        )

    current_version_entry = next(
        (item for item in versions if item["version"] == str(production_version or "")),
        None,
    )
    parent_version = production.get("parent")
    if parent_version is None and current_version_entry is not None:
        parent_version = current_version_entry.get("parent")
    promoted_at = production.get("promoted_at")
    if promoted_at is None and current_version_entry is not None:
        promoted_at = current_version_entry.get("created_at")
    source = production.get("source")
    if source is None and current_version_entry is not None:
        source = current_version_entry.get("source")
    change_summary = production.get("change_summary")
    if change_summary is None and current_version_entry is not None:
        change_summary = current_version_entry.get("change_summary", "")

    # 逐代进化指标
    generations: list[dict[str, Any]] = []
    for event, payload in generation_events:
        best_gene = payload.get("best_gene") if isinstance(payload.get("best_gene"), Mapping) else {}
        raw_meta = best_gene.get("meta_genome")
        if not isinstance(raw_meta, Mapping):
            raw_meta = payload.get("best_meta_genome") or payload.get("mean_meta_genome")
        generations.append(
            {
                "generation": payload.get("generation"),
                "best_fitness": payload.get("best_fitness"),
                "mean_fitness": payload.get("mean_fitness"),
                "best_gene_id": payload.get("best_gene_id"),
                "meta_genome": _safe_meta_genome(raw_meta),
                "mean_meta_genome": _safe_meta_genome(payload.get("mean_meta_genome")),
                "production_version_after": payload.get("production_version_after"),
                "promotion": payload.get("promotion"),
                "best_train_metrics": payload.get("best_train_metrics") or {},
                "best_train_turnover": payload.get("best_train_turnover"),
                "run_id": payload.get("run_id"),
                "seed": payload.get("seed"),
                "timestamp": event.get("timestamp"),
            }
        )
    generations.sort(
        key=lambda item: (
            int(item["generation"]) if isinstance(item.get("generation"), int) else 10**9
        )
    )

    # 本次 run 信息
    run_payload = run_events[-1] if run_events else {}
    if not run_payload:
        first_gen = generations[0] if generations else {}
        last_gen = generations[-1] if generations else {}
        run_payload = {
            "run_id": first_gen.get("run_id"),
            "seed": first_gen.get("seed"),
            "generations": len(generations),
            "population_size": (first_gen.get("promotion") or {}).get("population_size")
            if isinstance(first_gen.get("promotion"), Mapping)
            else None,
            "initial_best_fitness": first_gen.get("best_fitness"),
            "final_best_fitness": last_gen.get("best_fitness"),
        }
    data_split = run_payload.get("data_split") if isinstance(run_payload.get("data_split"), Mapping) else {}
    split_ratios = data_split.get("ratios") if isinstance(data_split.get("ratios"), Mapping) else {}
    run = {
        "run_id": run_payload.get("run_id"),
        "seed": run_payload.get("seed"),
        "generations": run_payload.get("generations", len(generations)),
        "population": run_payload.get("population_size"),
        "population_size": run_payload.get("population_size"),
        "auto_promote": run_payload.get("auto_promote"),
        "initial_best_fitness": run_payload.get("initial_best_fitness"),
        "final_best_fitness": run_payload.get("final_best_fitness"),
        "cost_rate": run_payload.get("cost_rate", meta.get("cost_rate")),
        "risk_free_rate": run_payload.get("risk_free_rate", meta.get("risk_free_rate")),
        "data_split": {
            "ratios": dict(split_ratios),
            "purge": data_split.get("purge"),
            "train": data_split.get("train"),
            "validation": data_split.get("validation"),
            "holdout": data_split.get("holdout"),
            "warmup": data_split.get("warmup"),
        },
        "rejected_count": run_payload.get(
            "rejected_count", event_counts.get("candidate_rejected", 0)
        ),
        "recommended_count": run_payload.get("recommended_count", 0),
        "promotions": run_payload.get("promotions") or [],
        "started_at": run_payload.get("started_at"),
        "completed_at": run_payload.get("completed_at"),
        "production_version": run_payload.get("production_version") or production_version,
    }
    if run["generations"] is None:
        run["generations"] = len(generations)
    if run["seed"] is None and meta.get("seed") is not None:
        run["seed"] = meta.get("seed")
    if run["population_size"] is None and meta.get("population_size") is not None:
        run["population_size"] = meta.get("population_size")
        run["population"] = meta.get("population_size")

    # 经验隔离区与证据门控
    approved_lessons: list[dict[str, Any]] = []
    quarantined_lessons: list[dict[str, Any]] = []
    rejected_lessons: list[dict[str, Any]] = []
    for item in lessons_raw:
        if not isinstance(item, Mapping):
            continue
        lesson = dict(item)
        gate = lesson.get("gate") if isinstance(lesson.get("gate"), Mapping) else {}
        lesson["failure_reasons"] = list(gate.get("failures") or [])
        status = str(lesson.get("status") or "quarantined")
        if status == "approved":
            approved_lessons.append(lesson)
        elif status == "rejected":
            rejected_lessons.append(lesson)
        else:
            quarantined_lessons.append(lesson)
    lessons = {
        "total": len(lessons_raw),
        "approved_count": len(approved_lessons),
        "quarantined_count": len(quarantined_lessons),
        "rejected_count": len(rejected_lessons),
        "approved": approved_lessons,
        "quarantined": quarantined_lessons,
        "rejected": rejected_lessons,
        "gate_config": meta.get("gate_config") or {},
        "notice": LESSON_NOTICE,
    }

    # Meta-evolution 序列
    meta_series: list[dict[str, Any]] = []
    for gen in generations:
        item: dict[str, Any] = {"generation": gen.get("generation")}
        for key in META_KEYS:
            item[key] = (gen.get("meta_genome") or {}).get(key)
        meta_series.append(item)
    initial_meta = _safe_meta_genome(generations[0].get("meta_genome")) if generations else {}
    final_meta = _safe_meta_genome(generations[-1].get("meta_genome")) if generations else {}
    meta_evolution = {
        "description": META_DESCRIPTION,
        "keys": list(META_KEYS),
        "initial": initial_meta,
        "final": final_meta,
        "series": meta_series,
    }

    data_range = meta.get("data_range") if isinstance(meta.get("data_range"), Mapping) else {}
    if not data_range and current_version_entry is not None:
        train = current_version_entry.get("metrics", {}).get("train", {})
        holdout = current_version_entry.get("metrics", {}).get("holdout", {})
        data_range = {
            "start": train.get("start_date"),
            "end": holdout.get("end_date"),
        }

    rejected_list: list[dict[str, Any]] = []
    for payload in rejected_candidates:
        item = dict(payload)
        item["reasons"] = list(payload.get("reasons") or [])
        rejected_list.append(item)

    overview = {
        "production_version": str(production_version) if production_version else None,
        "parent_version": parent_version,
        "promoted_at": promoted_at,
        "source": source,
        "change_summary": change_summary or "",
        "events": len(events),
        "events_count": len(events),
        "hash_chain_valid": bool(chain.get("valid")),
        "hash_chain": chain,
        "decisions": event_counts.get("decision_recorded", 0),
        "outcomes": event_counts.get("outcome_scored", 0),
        "lessons": len(lessons_raw),
        "lessons_total": len(lessons_raw),
        "lessons_approved": len(approved_lessons),
        "lessons_quarantined": len(quarantined_lessons),
        "lessons_rejected": len(rejected_lessons),
        "candidates_rejected": len(rejected_list),
        "promotions": len(promoted_events) or len(run.get("promotions") or []),
        "event_counts": event_counts,
        "data_range": dict(data_range),
        "data_source": DATA_SOURCE_NOTE,
        "disclaimer": DISCLAIMER,
    }

    commands = [
        "python3 -m fund_portfolio evolve status --root evolution_demo --json",
        "python3 -m fund_portfolio evolve review --root evolution_demo",
        "python3 -m fund_portfolio evolve approve <lesson_id> --root evolution_demo --reviewer user",
        "python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote",
        "python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md",
    ]
    links = [
        {
            "label": "RSI 架构文档 docs/rsi-architecture.md",
            "href": "https://github.com/DaPenggg/fund-investment/blob/main/docs/rsi-architecture.md",
        },
        {
            "label": "自我进化报告 evolution_report.md",
            "href": "https://github.com/DaPenggg/fund-investment/blob/main/evolution_demo/evolution_report.md",
        },
        {
            "label": "RSI 调研 docs/rsi-research.md",
            "href": "https://github.com/DaPenggg/fund-investment/blob/main/docs/rsi-research.md",
        },
    ]

    return {
        "root": _display_root(root_path),
        "overview": overview,
        "run": run,
        "generations": generations,
        "versions": versions,
        "rejected_candidates": rejected_list,
        "lessons": lessons,
        "meta_evolution": meta_evolution,
        "commands": commands,
        "links": links,
        "data_note": DATA_SOURCE_NOTE,
        "disclaimer": DISCLAIMER,
    }


def build_evolution_json(root: str | Path | None = None) -> str:
    return json.dumps(build_evolution_summary(root), ensure_ascii=False, indent=2)
