"""自我进化引擎：初始化、版本晋升/回滚、遗传算法与 Meta-evolution 循环。"""

from __future__ import annotations

import copy
import random
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..data import load_nav_csv, load_portfolio
from ..models import NavSeries, Portfolio
from .backtest import (
    evaluate_gene_on_splits,
    make_splits,
    parse_data_split,
    prepare_market_data,
    run_backtest,
)
from .gate import DEFAULT_GATE_CONFIG, load_lessons, merge_gate_config
from .genes import (
    DEFAULT_META_GENOME,
    META_FIELDS,
    clone_gene,
    crossover_gene,
    default_gene,
    diff_gene,
    gene_fingerprint,
    genes_equal,
    mutate_gene,
    normalize_weights,
    summarize_changes,
)
from .ledger import initialize_decisions
from .storage import (
    SCHEMA_VERSION,
    append_event,
    read_json,
    sha256_file,
    utc_now_iso,
    write_json_atomic,
)

DEFAULT_DECISION_INTERVAL = 20
DEFAULT_OUTCOME_HORIZONS = (5, 20, 60)
DEFAULT_COST_RATE = 0.001
DEFAULT_RISK_FREE_RATE = 0.02


def _version_number(version: str) -> int:
    match = re.fullmatch(r"v(\d+)", version)
    if not match:
        raise ValueError(f"非法版本号: {version}")
    return int(match.group(1))


def list_versions(root: str | Path) -> list[dict[str, Any]]:
    versions_dir = Path(root) / "versions"
    if not versions_dir.exists():
        return []
    snapshots: list[dict[str, Any]] = []
    for path in sorted(
        versions_dir.glob("v*.json"),
        key=lambda p: int(re.sub(r"\D", "", p.stem) or 0),
    ):
        data = read_json(path)
        if isinstance(data, dict):
            snapshots.append(data)
    return sorted(snapshots, key=lambda item: _version_number(str(item.get("version", "v0"))))


def next_version_id(root: str | Path) -> str:
    snapshots = list_versions(root)
    max_number = 0
    for snapshot in snapshots:
        try:
            max_number = max(max_number, _version_number(str(snapshot.get("version"))))
        except ValueError:
            continue
    return f"v{max_number + 1}"


def load_production(root: str | Path) -> dict[str, Any]:
    production = read_json(Path(root) / "production.json")
    if not isinstance(production, dict):
        raise ValueError(f"目录 {root} 尚未初始化（缺少 production.json）")
    return production


def load_version_snapshot(root: str | Path, version: str) -> dict[str, Any]:
    path = Path(root) / "versions" / f"{version}.json"
    snapshot = read_json(path)
    if not isinstance(snapshot, dict):
        raise ValueError(f"找不到版本快照: {version}")
    return snapshot


def _snapshot_metrics_from_eval(evaluation: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "train": evaluation["train"],
        "validation": evaluation["validation"],
        "holdout": evaluation["holdout"],
    }


def init_evolution(
    root: str | Path,
    portfolio_path: str | Path,
    nav_path: str | Path,
    *,
    decision_interval: int = DEFAULT_DECISION_INTERVAL,
    outcome_horizons: Sequence[int] = DEFAULT_OUTCOME_HORIZONS,
    cost_rate: float = DEFAULT_COST_RATE,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    gate_config: Mapping[str, Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """初始化进化根目录：基线基因、版本 v0、账本与多轮历史决策。"""
    root_path = Path(root)
    if root_path.exists() and any(root_path.iterdir()):
        if not force:
            raise ValueError(f"根目录已存在且非空: {root_path}（如需重建请使用 --force）")
        shutil.rmtree(root_path)
    root_path.mkdir(parents=True, exist_ok=True)
    inputs_dir = root_path / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    versions_dir = root_path / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    (root_path / "candidates").mkdir(parents=True, exist_ok=True)

    portfolio_src = Path(portfolio_path)
    nav_src = Path(nav_path)
    portfolio_copy = inputs_dir / "portfolio.json"
    nav_copy = inputs_dir / "nav.csv"
    shutil.copyfile(portfolio_src, portfolio_copy)
    shutil.copyfile(nav_src, nav_copy)
    portfolio = load_portfolio(portfolio_copy)
    nav_data = load_nav_csv(nav_copy)
    market = prepare_market_data(portfolio, nav_data)
    splits = make_splits(
        market.n_dates,
        ratios=(0.5, 0.25, 0.25),
        purge=5,
        warmup=60,
    )
    baseline_weights = normalize_weights(
        {fund.code: fund.target_weight for fund in portfolio.funds},
        market.codes,
    )
    baseline_gene = default_gene(baseline_weights, version="v0")
    baseline_gene["parent"] = None
    baseline_eval = evaluate_gene_on_splits(
        baseline_gene,
        market,
        splits,
        cost_rate=cost_rate,
        risk_free_rate=risk_free_rate,
        baseline_weights=baseline_weights,
    )
    now = utc_now_iso()
    merged_gate = merge_gate_config(gate_config or DEFAULT_GATE_CONFIG)
    meta = {
        "schema_version": SCHEMA_VERSION,
        "created_at": now,
        "portfolio_name": portfolio.name,
        "portfolio_file": "inputs/portfolio.json",
        "nav_file": "inputs/nav.csv",
        "input_digest": {
            "portfolio_sha256": sha256_file(portfolio_src),
            "nav_sha256": sha256_file(nav_src),
        },
        "data_range": {
            "start": market.dates[0].isoformat(),
            "end": market.dates[-1].isoformat(),
            "observations": market.n_dates,
            "frequency": market.frequency,
            "annualization_factor": market.periods_per_year,
        },
        "decision_interval": decision_interval,
        "outcome_horizons": list(outcome_horizons),
        "cost_rate": cost_rate,
        "risk_free_rate": risk_free_rate,
        "gate_config": merged_gate,
        "default_data_split": {"train": 0.5, "validation": 0.25, "holdout": 0.25, "purge": 5},
    }
    write_json_atomic(root_path / "meta.json", meta)

    baseline_snapshot = {
        "schema_version": SCHEMA_VERSION,
        "version": "v0",
        "parent": None,
        "created_at": now,
        "source": "baseline",
        "run_id": None,
        "generation": 0,
        "seed": None,
        "change_summary": "基线策略：静态战略配置 + 5% 再平衡带宽（动量/RSI/风险预算信号权重为 0）",
        "changes": {},
        "gene": baseline_gene,
        "metrics": _snapshot_metrics_from_eval(baseline_eval),
        "lineage": {
            "parents": [],
            "generation": 0,
            "seed": None,
            "mutation": "baseline",
            "operations": [],
        },
    }
    write_json_atomic(versions_dir / "v0.json", baseline_snapshot)

    production = {
        "schema_version": SCHEMA_VERSION,
        "version": "v0",
        "parent": None,
        "promoted_at": now,
        "source": "baseline",
        "snapshot_path": "versions/v0.json",
        "change_summary": baseline_snapshot["change_summary"],
        "gene": baseline_gene,
        "metrics": baseline_snapshot["metrics"],
        "lineage": baseline_snapshot["lineage"],
    }
    write_json_atomic(root_path / "production.json", production)
    write_json_atomic(
        root_path / "genes.json",
        {
            "schema_version": SCHEMA_VERSION,
            "production_version": "v0",
            "baseline_gene": baseline_gene,
            "active_gene": baseline_gene,
            "meta_genome": baseline_gene["meta_genome"],
        },
    )
    lessons_state = {"schema_version": SCHEMA_VERSION, "lessons": []}
    write_json_atomic(root_path / "lessons.json", lessons_state)

    for name in ("events.jsonl", "decisions.jsonl", "outcomes.jsonl"):
        (root_path / name).touch(exist_ok=True)

    append_event(
        root_path,
        "evolution_initialized",
        {
            "portfolio": portfolio.name,
            "production_version": "v0",
            "data_range": meta["data_range"],
            "decision_interval": decision_interval,
            "outcome_horizons": list(outcome_horizons),
            "inputs_digest": meta["input_digest"],
            "gate_config": merged_gate,
        },
    )
    decisions = initialize_decisions(
        root_path,
        portfolio,
        nav_data,
        baseline_gene,
        lessons_state,
        interval=decision_interval,
        horizons=outcome_horizons,
    )
    return {
        "root": str(root_path),
        "portfolio": portfolio.name,
        "version": "v0",
        "decisions_created": len(decisions),
        "data_range": meta["data_range"],
        "baseline_validation": baseline_eval["validation"]["metrics"],
        "baseline_holdout": baseline_eval["holdout"]["metrics"],
    }


def _write_production(
    root: str | Path,
    snapshot: Mapping[str, Any],
    *,
    source: str,
    reviewer: str = "system",
    note: str = "",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    root_path = Path(root)
    version = str(snapshot["version"])
    production: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "version": version,
        "parent": snapshot.get("parent"),
        "promoted_at": utc_now_iso(),
        "source": source,
        "snapshot_path": f"versions/{version}.json",
        "change_summary": snapshot.get("change_summary", ""),
        "gene": snapshot.get("gene"),
        "metrics": snapshot.get("metrics"),
        "lineage": snapshot.get("lineage"),
    }
    if reviewer:
        production["promoted_by"] = reviewer
    if note:
        production["promote_note"] = note
    if extra:
        production.update(dict(extra))
    write_json_atomic(root_path / "production.json", production)
    genes = read_json(root_path / "genes.json", {}) or {}
    baseline_gene = genes.get("baseline_gene")
    if not baseline_gene:
        try:
            baseline_gene = load_version_snapshot(root_path, "v0")["gene"]
        except ValueError:
            baseline_gene = snapshot.get("gene")
    write_json_atomic(
        root_path / "genes.json",
        {
            "schema_version": SCHEMA_VERSION,
            "production_version": version,
            "baseline_gene": baseline_gene,
            "active_gene": snapshot.get("gene"),
            "meta_genome": (snapshot.get("gene") or {}).get("meta_genome"),
        },
    )
    return production


def promote_version(
    root: str | Path,
    version_or_candidate: str,
    *,
    reviewer: str = "user",
    note: str = "",
) -> dict[str, Any]:
    """人工晋升已有版本或候选快照。"""
    root_path = Path(root)
    production = load_production(root_path)
    current_version = str(production["version"])
    identifier = version_or_candidate
    snapshot: dict[str, Any] | None = None
    candidate_id: str | None = None
    source = "manual_promote"
    version_path = root_path / "versions" / f"{identifier}.json"
    candidate_path = root_path / "candidates" / f"{identifier}.json"
    if version_path.exists():
        candidate = read_json(version_path)
        if not isinstance(candidate, dict):
            raise ValueError(f"版本快照损坏: {identifier}")
        snapshot = candidate
        target_version = identifier
    elif candidate_path.exists():
        candidate = read_json(candidate_path)
        if not isinstance(candidate, dict):
            raise ValueError(f"候选快照损坏: {identifier}")
        candidate_id = identifier
        target_version = next_version_id(root_path)
        snapshot = copy.deepcopy(candidate)
        snapshot["version"] = target_version
        snapshot["promoted_at"] = utc_now_iso()
        write_json_atomic(root_path / "versions" / f"{target_version}.json", snapshot)
    else:
        raise ValueError(f"找不到版本或候选: {identifier}")
    if target_version == current_version:
        raise ValueError(f"{target_version} 已是当前生产版本")
    production = _write_production(
        root_path,
        snapshot,
        source=source,
        reviewer=reviewer,
        note=note,
    )
    append_event(
        root_path,
        "version_promoted",
        {
            "version": target_version,
            "previous_version": current_version,
            "parent": snapshot.get("parent"),
            "source": source,
            "candidate_id": candidate_id,
            "reviewer": reviewer,
            "note": note,
            "change_summary": snapshot.get("change_summary", ""),
            "metrics": snapshot.get("metrics"),
            "lineage": snapshot.get("lineage"),
        },
    )
    if candidate_id is not None:
        try:
            candidate_path.unlink()
        except FileNotFoundError:
            pass
    return production


def rollback_version(
    root: str | Path,
    version: str,
    *,
    reason: str = "manual rollback",
    reviewer: str = "user",
) -> dict[str, Any]:
    """回滚到历史版本（不修改历史快照，仅移动 production 指针并追加事件）。"""
    root_path = Path(root)
    production = load_production(root_path)
    current_version = str(production["version"])
    snapshot = load_version_snapshot(root_path, version)
    if version == current_version:
        raise ValueError(f"{version} 已是当前生产版本，无需回滚")
    production = _write_production(
        root_path,
        snapshot,
        source="rollback",
        reviewer=reviewer,
        note=reason,
        extra={"rolled_back_from": current_version},
    )
    append_event(
        root_path,
        "version_rolled_back",
        {
            "version": version,
            "from_version": current_version,
            "reason": reason,
            "reviewer": reviewer,
        },
    )
    return production


def check_acceptance(
    candidate_eval: Mapping[str, Any],
    production_eval: Mapping[str, Any],
    *,
    tolerance: float = 1e-9,
) -> list[str]:
    """接受准则：验证集风险调整收益提升且回撤不恶化，留出集不恶化。"""
    reasons: list[str] = []
    cand_val = candidate_eval["validation"]["metrics"]
    prod_val = production_eval["validation"]["metrics"]
    cand_hold = candidate_eval["holdout"]["metrics"]
    prod_hold = production_eval["holdout"]["metrics"]

    cand_val_ra = float(cand_val.get("risk_adjusted_return", 0.0))
    prod_val_ra = float(prod_val.get("risk_adjusted_return", 0.0))
    if cand_val_ra <= prod_val_ra + tolerance:
        reasons.append(
            f"验证集风险调整收益未提升（候选 {cand_val_ra:.4f} <= 生产 {prod_val_ra:.4f}）"
        )
    cand_val_mdd = float(cand_val.get("max_drawdown", 0.0))
    prod_val_mdd = float(prod_val.get("max_drawdown", 0.0))
    if cand_val_mdd > prod_val_mdd + tolerance:
        reasons.append(
            f"验证集最大回撤恶化（候选 {cand_val_mdd:.4f} > 生产 {prod_val_mdd:.4f}）"
        )
    cand_hold_ra = float(cand_hold.get("risk_adjusted_return", 0.0))
    prod_hold_ra = float(prod_hold.get("risk_adjusted_return", 0.0))
    if cand_hold_ra < prod_hold_ra - tolerance:
        reasons.append(
            f"留出集风险调整收益恶化（候选 {cand_hold_ra:.4f} < 生产 {prod_hold_ra:.4f}）"
        )
    cand_hold_mdd = float(cand_hold.get("max_drawdown", 0.0))
    prod_hold_mdd = float(prod_hold.get("max_drawdown", 0.0))
    if cand_hold_mdd > prod_hold_mdd + tolerance:
        reasons.append(
            f"留出集最大回撤恶化（候选 {cand_hold_mdd:.4f} > 生产 {prod_hold_mdd:.4f}）"
        )
    return reasons


def _meta_mean(population: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    totals = {field: 0.0 for field in META_FIELDS}
    for individual in population:
        meta = individual["gene"].get("meta_genome", {})
        for field in META_FIELDS:
            totals[field] += float(meta.get(field, DEFAULT_META_GENOME[field]))
    size = max(1, len(population))
    return {field: round(totals[field] / size, 4) for field in META_FIELDS}


def _rank_key(individual: Mapping[str, Any]) -> tuple[Any, ...]:
    train_metrics = individual["train_result"]["metrics"]
    return (
        float(individual.get("fitness", 0.0)),
        float(train_metrics.get("annualized_return", 0.0)),
        -float(train_metrics.get("max_drawdown", 0.0)),
        -float(individual["train_result"].get("turnover", 0.0)),
        str(individual.get("gene_id", "")),
    )


def run_evolution(
    root: str | Path,
    *,
    generations: int = 20,
    population_size: int = 30,
    seed: int = 42,
    data_split: str | Sequence[float] = (0.5, 0.25, 0.25),
    purge: int = 5,
    auto_promote: bool = False,
    cost_rate: float | None = None,
    risk_free_rate: float | None = None,
) -> dict[str, Any]:
    """运行带 Meta-evolution 的遗传进化循环，按门控晋升或拒绝候选。"""
    if generations <= 0:
        raise ValueError("generations 必须为正整数")
    if population_size < 2:
        raise ValueError("population 至少为 2")
    root_path = Path(root)
    meta = read_json(root_path / "meta.json")
    if not isinstance(meta, dict):
        raise ValueError(f"目录 {root_path} 尚未初始化")
    portfolio_file = root_path / str(meta.get("portfolio_file", "inputs/portfolio.json"))
    nav_file = root_path / str(meta.get("nav_file", "inputs/nav.csv"))
    portfolio = load_portfolio(portfolio_file)
    nav_data = load_nav_csv(nav_file)
    market = prepare_market_data(portfolio, nav_data)
    ratios = parse_data_split(data_split)
    splits = make_splits(market.n_dates, ratios=ratios, purge=purge, warmup=60)
    effective_cost = float(cost_rate if cost_rate is not None else meta.get("cost_rate", DEFAULT_COST_RATE))
    effective_rf = float(
        risk_free_rate if risk_free_rate is not None else meta.get("risk_free_rate", DEFAULT_RISK_FREE_RATE)
    )
    baseline_weights = normalize_weights(
        {fund.code: fund.target_weight for fund in portfolio.funds}, market.codes
    )
    production = load_production(root_path)
    production_version = str(production["version"])
    production_gene = clone_gene(production["gene"])
    baseline_weights_v0 = baseline_weights

    rng = random.Random(seed)
    run_id = f"run_s{seed}_g{generations}_p{population_size}_{uuid.uuid4().hex[:6]}"
    started_at = utc_now_iso()

    train_bounds = splits["train"]
    validation_bounds = splits["validation"]
    holdout_bounds = splits["holdout"]
    train_cache: dict[str, dict[str, Any]] = {}
    segment_cache: dict[tuple[str, str], dict[str, Any]] = {}

    def evaluate_train(gene: Mapping[str, Any]) -> dict[str, Any]:
        fingerprint = gene_fingerprint(gene)
        if fingerprint not in train_cache:
            train_cache[fingerprint] = run_backtest(
                gene,
                market,
                train_bounds["start"],
                train_bounds["end"],
                cost_rate=effective_cost,
                risk_free_rate=effective_rf,
                baseline_weights=baseline_weights_v0,
            )
        return copy.deepcopy(train_cache[fingerprint])

    def evaluate_segment(gene: Mapping[str, Any], segment: str) -> dict[str, Any]:
        fingerprint = gene_fingerprint(gene)
        key = (fingerprint, segment)
        if key not in segment_cache:
            bounds = splits[segment]
            segment_cache[key] = run_backtest(
                gene,
                market,
                bounds["start"],
                bounds["end"],
                cost_rate=effective_cost,
                risk_free_rate=effective_rf,
                baseline_weights=baseline_weights_v0,
            )
        return copy.deepcopy(segment_cache[key])

    def evaluate_full(gene: Mapping[str, Any], train_result: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return {
            "train": copy.deepcopy(train_result) if train_result is not None else evaluate_train(gene),
            "validation": evaluate_segment(gene, "validation"),
            "holdout": evaluate_segment(gene, "holdout"),
        }

    next_gene_counter = 0

    def new_gene_id() -> str:
        nonlocal next_gene_counter
        next_gene_counter += 1
        return f"g_{next_gene_counter:05d}"

    def make_individual(
        gene: dict[str, Any], lineage: dict[str, Any], gene_id: str | None = None
    ) -> dict[str, Any]:
        gid = gene_id or new_gene_id()
        result = evaluate_train(gene)
        return {
            "gene_id": gid,
            "gene": gene,
            "lineage": lineage,
            "train_result": result,
            "fitness": float(result["metrics"]["risk_adjusted_return"]),
        }

    # 初始种群：当前生产基因 + 随机变异
    base_gene = clone_gene(production_gene)
    base_id = "g_production"
    population: list[dict[str, Any]] = [
        make_individual(
            base_gene,
            {
                "parents": [],
                "generation": 0,
                "seed": seed,
                "mutation": "initial_production",
                "operations": [],
            },
            gene_id=base_id,
        )
    ]
    while len(population) < population_size:
        child_gene, lineage = mutate_gene(
            base_gene,
            rng,
            seed=seed,
            generation=1,
            parent_ids=[base_id],
            scale_multiplier=1.0 if len(population) % 3 else 1.4,
        )
        population.append(make_individual(child_gene, lineage))

    generation_history: list[dict[str, Any]] = []
    promotions: list[dict[str, Any]] = []
    rejections: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []

    production_eval_cache: dict[str, dict[str, Any]] = {}

    def get_production_eval(version: str, gene: Mapping[str, Any]) -> dict[str, Any]:
        if version not in production_eval_cache:
            production_eval_cache[version] = evaluate_full(gene)
        return production_eval_cache[version]

    for generation in range(1, generations + 1):
        best = max(population, key=_rank_key)
        best_gene = best["gene"]
        best_fitness = float(best["fitness"])
        mean_fitness = round(
            sum(float(ind["fitness"]) for ind in population) / len(population), 6
        )
        mean_meta = _meta_mean(population)
        best_meta = copy.deepcopy(best_gene.get("meta_genome", {}))
        candidate_eval: dict[str, Any] | None = None
        promotion_info: dict[str, Any] = {"action": "none"}

        if genes_equal(best_gene, production_gene):
            reasons = ["候选与当前生产版本参数相同，无需变更"]
        else:
            cand_eval = evaluate_full(best_gene, best["train_result"])
            prod_eval = get_production_eval(production_version, production_gene)
            candidate_eval = cand_eval
            reasons = check_acceptance(cand_eval, prod_eval)
            if not reasons:
                changes = diff_gene(production_gene, best_gene)
                change_summary = summarize_changes(changes)
                if auto_promote:
                    new_version = next_version_id(root_path)
                    promoted_gene = clone_gene(best_gene)
                    promoted_gene["version"] = new_version
                    promoted_gene["parent"] = production_version
                    snapshot = {
                        "schema_version": SCHEMA_VERSION,
                        "version": new_version,
                        "parent": production_version,
                        "created_at": utc_now_iso(),
                        "source": "evolution",
                        "run_id": run_id,
                        "generation": generation,
                        "seed": seed,
                        "change_summary": change_summary,
                        "changes": changes,
                        "gene": promoted_gene,
                        "metrics": _snapshot_metrics_from_eval(cand_eval),
                        "lineage": best["lineage"],
                    }
                    write_json_atomic(
                        root_path / "versions" / f"{new_version}.json", snapshot
                    )
                    previous_version = production_version
                    production = _write_production(
                        root_path,
                        snapshot,
                        source="evolution",
                        reviewer="auto_promote",
                        note=f"run={run_id} generation={generation}",
                    )
                    production_version = new_version
                    production_gene = clone_gene(promoted_gene)
                    production_eval_cache[new_version] = copy.deepcopy(cand_eval)
                    promotion_payload = {
                        "version": new_version,
                        "previous_version": previous_version,
                        "parent": previous_version,
                        "source": "evolution",
                        "run_id": run_id,
                        "generation": generation,
                        "seed": seed,
                        "change_summary": change_summary,
                        "metrics": snapshot["metrics"],
                        "lineage": best["lineage"],
                    }
                    append_event(root_path, "version_promoted", promotion_payload)
                    promotions.append(promotion_payload)
                    promotion_info = {
                        "action": "promoted",
                        "version": new_version,
                        "previous_version": previous_version,
                        "change_summary": change_summary,
                        "reasons": [],
                    }
                else:
                    candidate_id = f"candidate_g{generation:02d}"
                    candidate_snapshot = {
                        "schema_version": SCHEMA_VERSION,
                        "candidate_id": candidate_id,
                        "proposed_version": next_version_id(root_path),
                        "parent": production_version,
                        "created_at": utc_now_iso(),
                        "source": "evolution_candidate",
                        "run_id": run_id,
                        "generation": generation,
                        "seed": seed,
                        "change_summary": change_summary,
                        "changes": changes,
                        "gene": clone_gene(best_gene),
                        "metrics": _snapshot_metrics_from_eval(cand_eval),
                        "lineage": best["lineage"],
                    }
                    write_json_atomic(
                        root_path / "candidates" / f"{candidate_id}.json",
                        candidate_snapshot,
                    )
                    rec_payload = {
                        "candidate_id": candidate_id,
                        "proposed_version": candidate_snapshot["proposed_version"],
                        "parent": production_version,
                        "run_id": run_id,
                        "generation": generation,
                        "seed": seed,
                        "change_summary": change_summary,
                        "validation": cand_eval["validation"]["metrics"],
                        "holdout": cand_eval["holdout"]["metrics"],
                    }
                    append_event(root_path, "candidate_recommended", rec_payload)
                    recommendations.append(rec_payload)
                    promotion_info = {
                        "action": "recommended",
                        "candidate_id": candidate_id,
                        "proposed_version": candidate_snapshot["proposed_version"],
                        "change_summary": change_summary,
                        "reasons": [],
                    }
            else:
                reject_payload = {
                    "run_id": run_id,
                    "generation": generation,
                    "seed": seed,
                    "candidate_gene_id": best["gene_id"],
                    "production_version": production_version,
                    "reasons": reasons,
                    "validation": cand_eval["validation"]["metrics"],
                    "holdout": cand_eval["holdout"]["metrics"],
                    "change_summary": summarize_changes(diff_gene(production_gene, best_gene)),
                }
                append_event(root_path, "candidate_rejected", reject_payload)
                rejections.append(reject_payload)
                promotion_info = {
                    "action": "rejected",
                    "reasons": reasons,
                    "candidate_gene_id": best["gene_id"],
                }

        if reasons and promotion_info.get("action") == "none":
            reject_payload = {
                "run_id": run_id,
                "generation": generation,
                "seed": seed,
                "candidate_gene_id": best["gene_id"],
                "production_version": production_version,
                "reasons": reasons,
                "validation": None,
                "holdout": None,
                "change_summary": "",
            }
            append_event(root_path, "candidate_rejected", reject_payload)
            rejections.append(reject_payload)
            promotion_info = {
                "action": "rejected",
                "reasons": reasons,
                "candidate_gene_id": best["gene_id"],
            }

        generation_payload = {
            "run_id": run_id,
            "generation": generation,
            "seed": seed,
            "population_size": population_size,
            "best_gene_id": best["gene_id"],
            "best_fitness": round(best_fitness, 6),
            "mean_fitness": mean_fitness,
            "best_train_metrics": best["train_result"]["metrics"],
            "best_train_turnover": best["train_result"].get("turnover"),
            "best_meta_genome": best_meta,
            "mean_meta_genome": mean_meta,
            "lineage": best["lineage"],
            "best_gene": best_gene,
            "promotion": promotion_info,
            "production_version_after": production_version,
        }
        append_event(root_path, "generation_completed", generation_payload)
        generation_history.append(generation_payload)

        if generation >= generations:
            break

        # 用当代最优个体携带的 meta_genome 控制下一代进化机制参数
        controller_meta = {
            **DEFAULT_META_GENOME,
            **{k: float(v) for k, v in best_meta.items() if k in DEFAULT_META_GENOME},
        }
        elitism_count = max(1, int(round(float(controller_meta["elitism"]) * population_size)))
        elitism_count = min(elitism_count, population_size - 1)
        sorted_population = sorted(population, key=_rank_key, reverse=True)
        next_population: list[dict[str, Any]] = [
            copy.deepcopy(item) for item in sorted_population[:elitism_count]
        ]
        exploration_rate = float(controller_meta["exploration_rate"])
        crossover_rate = float(controller_meta["crossover_rate"])
        tournament_size = max(
            2,
            min(
                population_size,
                int(round(1.0 + float(controller_meta["selection_pressure"]))),
            ),
        )

        def tournament_select() -> dict[str, Any]:
            contestants = rng.sample(
                population, min(tournament_size, len(population))
            )
            return max(contestants, key=_rank_key)

        while len(next_population) < population_size:
            if rng.random() < exploration_rate:
                source = base_gene if rng.random() < 0.5 else best_gene
                child_gene, child_lineage = mutate_gene(
                    source,
                    rng,
                    seed=seed,
                    generation=generation + 1,
                    parent_ids=[best["gene_id"]],
                    scale_multiplier=1.5,
                )
                next_population.append(make_individual(child_gene, child_lineage))
                continue
            parent_a = tournament_select()
            parent_b = tournament_select()
            if rng.random() < crossover_rate:
                crossed_gene, cross_lineage = crossover_gene(
                    parent_a["gene"],
                    parent_b["gene"],
                    rng,
                    seed=seed,
                    generation=generation + 1,
                    parent_ids=[parent_a["gene_id"], parent_b["gene_id"]],
                )
                child_gene, mutation_lineage = mutate_gene(
                    crossed_gene,
                    rng,
                    seed=seed,
                    generation=generation + 1,
                    parent_ids=[parent_a["gene_id"], parent_b["gene_id"]],
                )
                lineage = {
                    "parents": [parent_a["gene_id"], parent_b["gene_id"]],
                    "generation": generation + 1,
                    "seed": seed,
                    "mutation": (
                        "crossover + mutation: "
                        + "; ".join(mutation_lineage.get("operations", []))
                    ),
                    "operations": list(cross_lineage.get("operations", []))
                    + ["--mutation--"]
                    + list(mutation_lineage.get("operations", [])),
                    "crossover": cross_lineage.get("mutation"),
                }
            else:
                child_gene, lineage = mutate_gene(
                    parent_a["gene"],
                    rng,
                    seed=seed,
                    generation=generation + 1,
                    parent_ids=[parent_a["gene_id"]],
                )
            next_population.append(make_individual(child_gene, lineage))
        population = next_population

    completed_at = utc_now_iso()
    run_summary = {
        "run_id": run_id,
        "seed": seed,
        "generations": generations,
        "population_size": population_size,
        "data_split": {
            "ratios": splits["ratios"],
            "purge": purge,
            "warmup": splits["warmup"],
            "train": splits["train"],
            "validation": splits["validation"],
            "holdout": splits["holdout"],
        },
        "cost_rate": effective_cost,
        "risk_free_rate": effective_rf,
        "auto_promote": auto_promote,
        "started_at": started_at,
        "completed_at": completed_at,
        "production_version": production_version,
        "promotions": [
            {
                "version": item["version"],
                "previous_version": item["previous_version"],
                "generation": item["generation"],
                "change_summary": item["change_summary"],
            }
            for item in promotions
        ],
        "rejected_count": len(rejections),
        "recommended_count": len(recommendations),
        "recommendations": recommendations,
        "final_best_fitness": generation_history[-1]["best_fitness"] if generation_history else None,
        "initial_best_fitness": generation_history[0]["best_fitness"] if generation_history else None,
    }
    append_event(root_path, "evolution_run_completed", run_summary)
    return {
        **run_summary,
        "generation_history": generation_history,
        "rejections": rejections,
        "promotions_detail": promotions,
    }
