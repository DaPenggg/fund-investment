"""策略基因（Gene）定义、变异、交叉、元基因组（meta_genome）与版本差异。"""

from __future__ import annotations

import copy
import math
import random
from typing import Any, Mapping, Sequence

from ..data import PortfolioValidationError
from .storage import canonical_json

DEFAULT_META_GENOME: dict[str, float] = {
    # 进化机制本身的参数：随种群一起继承、变异与选择（meta-evolution）
    "mutation_scale": 0.15,
    "crossover_rate": 0.70,
    "selection_pressure": 1.5,
    "elitism": 0.10,
    "exploration_rate": 0.15,
}

STRATEGY_MUTATION_FIELDS = [
    "rebalance_threshold",
    "momentum_lookback",
    "momentum_weight",
    "rsi_window",
    "rsi_overbought",
    "rsi_oversold",
    "rsi_weight",
    "risk_budget",
    "risk_aversion",
    "target_weights",
]

META_FIELDS = list(DEFAULT_META_GENOME.keys())
GENE_METADATA_KEYS = {"version", "parent", "created_at", "description", "schema_version"}


def normalize_weights(weights: Mapping[str, float], codes: Sequence[str] | None = None) -> dict[str, float]:
    """归一化权重到非负且和为 1，缺失代码补 0。"""
    keys = list(codes) if codes is not None else list(weights.keys())
    if not keys:
        raise PortfolioValidationError("权重至少需要一只基金")
    values: dict[str, float] = {}
    for code in keys:
        raw = weights.get(code, 0.0)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = 0.0
        if not math.isfinite(value) or value < 0:
            value = 0.0
        values[code] = value
    total = sum(values.values())
    if total <= 0:
        equal = 1.0 / len(keys)
        return {code: round(equal, 8) for code in keys}
    normalized = [values[code] / total for code in keys]
    rounded = [round(value, 8) for value in normalized]
    residual = round(1.0 - sum(rounded), 8)
    if rounded:
        max_index = max(range(len(rounded)), key=lambda i: rounded[i])
        rounded[max_index] = round(rounded[max_index] + residual, 8)
    return {code: rounded[index] for index, code in enumerate(keys)}


def default_gene(target_weights: Mapping[str, float], version: str = "v0") -> dict[str, Any]:
    """创建基线策略基因：静态战略配置 + 带宽再平衡，信号权重默认 0。"""
    weights = normalize_weights(target_weights)
    return {
        "schema_version": "1.0",
        "version": version,
        "parent": None,
        "target_weights": weights,
        "rebalance_threshold": 0.05,
        "momentum_lookback": 60,
        "momentum_weight": 0.0,
        "rsi_window": 14,
        "rsi_overbought": 70.0,
        "rsi_oversold": 30.0,
        "rsi_weight": 0.0,
        "risk_budget": 0.15,
        "risk_aversion": 0.0,
        "meta_genome": dict(DEFAULT_META_GENOME),
    }


def clone_gene(gene: Mapping[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(dict(gene))


def gene_parameters(gene: Mapping[str, Any]) -> dict[str, Any]:
    """去掉版本元数据后的纯参数，用于指纹与比较。"""
    return {key: copy.deepcopy(value) for key, value in gene.items() if key not in GENE_METADATA_KEYS}


def gene_fingerprint(gene: Mapping[str, Any]) -> str:
    return canonical_json(gene_parameters(gene))


def genes_equal(gene_a: Mapping[str, Any], gene_b: Mapping[str, Any]) -> bool:
    return gene_fingerprint(gene_a) == gene_fingerprint(gene_b)


def validate_gene(gene: Mapping[str, Any]) -> None:
    """基础结构校验，便于测试与外部 JSON 读入。"""
    required = [
        "target_weights",
        "rebalance_threshold",
        "momentum_lookback",
        "momentum_weight",
        "rsi_window",
        "rsi_overbought",
        "rsi_oversold",
        "rsi_weight",
        "risk_budget",
        "risk_aversion",
        "meta_genome",
    ]
    for key in required:
        if key not in gene:
            raise ValueError(f"基因缺少字段: {key}")
    if not isinstance(gene["target_weights"], dict) or not gene["target_weights"]:
        raise ValueError("target_weights 必须是非空对象")
    weights = gene["target_weights"]
    total = sum(float(v) for v in weights.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"target_weights 合计必须为 1.0，当前 {total}")
    if any(float(v) < -1e-12 for v in weights.values()):
        raise ValueError("target_weights 不能为负")
    if not isinstance(gene["meta_genome"], dict):
        raise ValueError("meta_genome 必须是对象")
    for key in META_FIELDS:
        if key not in gene["meta_genome"]:
            raise ValueError(f"meta_genome 缺少字段: {key}")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _mutate_meta(
    child: dict[str, Any],
    rng: random.Random,
    scale_factor: float,
    ops: list[str],
) -> None:
    meta = child["meta_genome"]
    # 每次变异以 0.65 概率至少改动一个 meta 参数；幅度受当前 mutation_scale 调节
    if rng.random() >= 0.65:
        return
    count = 1 if rng.random() < 0.7 else 2
    for _ in range(count):
        field = rng.choice(META_FIELDS)
        old = float(meta[field])
        if field == "mutation_scale":
            new = _clamp(old * math.exp(rng.gauss(0.0, 0.22 * scale_factor)), 0.02, 0.60)
        elif field == "crossover_rate":
            new = _clamp(old + rng.gauss(0.0, 0.06 * scale_factor), 0.10, 1.0)
        elif field == "selection_pressure":
            new = _clamp(old + rng.gauss(0.0, 0.20 * scale_factor), 0.50, 3.0)
        elif field == "elitism":
            new = _clamp(old + rng.gauss(0.0, 0.03 * scale_factor), 0.0, 0.30)
        else:  # exploration_rate
            new = _clamp(old + rng.gauss(0.0, 0.04 * scale_factor), 0.0, 0.50)
        new = round(new, 4)
        if abs(new - old) > 1e-12:
            meta[field] = new
            ops.append(f"meta.{field}: {old} -> {new}")


def mutate_gene(
    gene: Mapping[str, Any],
    rng: random.Random,
    *,
    seed: int | None = None,
    generation: int = 0,
    parent_ids: Sequence[str] | None = None,
    scale_multiplier: float = 1.0,
    operation_note: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """对基因做确定性随机变异，返回 (子代基因, 谱系 lineage)。"""
    child = clone_gene(gene)
    meta = child.get("meta_genome", {})
    mutation_scale = float(meta.get("mutation_scale", DEFAULT_META_GENOME["mutation_scale"]))
    scale_factor = max(0.05, mutation_scale / DEFAULT_META_GENOME["mutation_scale"]) * scale_multiplier

    ops: list[str] = []
    n_ops = 1 if rng.random() < 0.65 else 2
    for _ in range(n_ops):
        field = rng.choice(STRATEGY_MUTATION_FIELDS)
        if field == "rebalance_threshold":
            old = float(child[field])
            new = _clamp(old + rng.gauss(0.0, 0.035 * scale_factor), 0.01, 0.25)
            child[field] = round(new, 4)
            ops.append(f"{field}: {old} -> {child[field]}")
        elif field == "momentum_lookback":
            old = int(child[field])
            expr = rng.gauss(0.0, 15.0 * scale_factor)
            new = int(_clamp(round(old + expr), 10, 120))
            if new == old:
                new = old + (1 if old < 120 else -1)
            child[field] = new
            ops.append(f"{field}: {old} -> {new}")
        elif field == "momentum_weight":
            old = float(child[field])
            new = _clamp(old + rng.gauss(0.0, 0.14 * scale_factor), -0.8, 0.8)
            child[field] = round(new, 4)
            ops.append(f"{field}: {old} -> {child[field]}")
        elif field == "rsi_window":
            old = int(child[field])
            step = max(1, int(round(rng.gauss(0.0, 4.0 * scale_factor))))
            if rng.random() < 0.5:
                step = -step
            new = int(_clamp(old + step, 5, 30))
            if new == old:
                new = old + (1 if old < 30 else -1)
            child[field] = new
            ops.append(f"{field}: {old} -> {new}")
        elif field == "rsi_overbought":
            old = float(child[field])
            new = _clamp(old + rng.gauss(0.0, 5.0 * scale_factor), 55.0, 90.0)
            child[field] = round(new, 2)
            ops.append(f"{field}: {old} -> {child[field]}")
        elif field == "rsi_oversold":
            old = float(child[field])
            new = _clamp(old + rng.gauss(0.0, 5.0 * scale_factor), 10.0, 45.0)
            child[field] = round(new, 2)
            ops.append(f"{field}: {old} -> {child[field]}")
        elif field == "rsi_weight":
            old = float(child[field])
            new = _clamp(old + rng.gauss(0.0, 0.14 * scale_factor), -0.8, 0.8)
            child[field] = round(new, 4)
            ops.append(f"{field}: {old} -> {child[field]}")
        elif field == "risk_budget":
            old = float(child[field])
            new = _clamp(old + rng.gauss(0.0, 0.03 * scale_factor), 0.03, 0.40)
            child[field] = round(new, 4)
            ops.append(f"{field}: {old} -> {child[field]}")
        elif field == "risk_aversion":
            old = float(child[field])
            new = _clamp(old + rng.gauss(0.0, 0.10 * scale_factor), 0.0, 0.8)
            child[field] = round(new, 4)
            ops.append(f"{field}: {old} -> {child[field]}")
        else:  # target_weights：在两个基金之间转移少量权重后归一化
            weights = dict(child["target_weights"])
            codes = list(weights.keys())
            if len(codes) >= 2:
                donor, receiver = rng.sample(codes, 2)
                old_donor = float(weights[donor])
                amount = rng.uniform(0.01, 0.07) * scale_factor
                amount = min(amount, max(0.0, old_donor))
                weights[donor] = max(0.0, old_donor - amount)
                weights[receiver] = float(weights[receiver]) + amount
                weights = normalize_weights(weights, codes)
                # 限制单只权重 <= 0.8
                capped = {code: min(0.8, max(0.0, value)) for code, value in weights.items()}
                child["target_weights"] = normalize_weights(capped, codes)
                ops.append(
                    f"target_weights: {donor} -{amount:.4f}, {receiver} +{amount:.4f}"
                )

    # 保持 RSI 阈值顺序有效
    if float(child["rsi_overbought"]) < float(child["rsi_oversold"]) + 5.0:
        child["rsi_overbought"] = round(min(90.0, float(child["rsi_oversold"]) + 5.0), 2)
        ops.append("rsi_overbought clipped to oversold + 5")

    _mutate_meta(child, rng, scale_factor, ops)

    if not ops:
        # 极小概率所有采样都未改变时，强制调整再平衡带宽
        child["rebalance_threshold"] = round(
            _clamp(float(child["rebalance_threshold"]) + 0.005, 0.01, 0.25), 4
        )
        ops.append("rebalance_threshold forced +0.005")

    last_op = operation_note or "; ".join(ops)
    lineage = {
        "parents": list(parent_ids or []),
        "generation": generation,
        "seed": seed,
        "mutation": last_op,
        "operations": ops,
    }
    return child, lineage


def crossover_gene(
    parent_a: Mapping[str, Any],
    parent_b: Mapping[str, Any],
    rng: random.Random,
    *,
    seed: int | None = None,
    generation: int = 0,
    parent_ids: Sequence[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """均匀/混合交叉两个父代基因，返回子代与谱系。"""
    a = clone_gene(parent_a)
    b = clone_gene(parent_b)
    child = clone_gene(a)
    ops: list[str] = []
    scalar_fields = [
        "rebalance_threshold",
        "momentum_lookback",
        "momentum_weight",
        "rsi_window",
        "rsi_overbought",
        "rsi_oversold",
        "rsi_weight",
        "risk_budget",
        "risk_aversion",
    ]
    for field in scalar_fields:
        if rng.random() < 0.5:
            child[field] = a[field] if rng.random() < 0.5 else b[field]
            ops.append(f"{field} from {'A' if child[field] == a[field] else 'B'}")
        else:
            # 插值混合
            if isinstance(a[field], int) and isinstance(b[field], int):
                value = int(round((a[field] + b[field]) / 2))
            else:
                alpha = rng.uniform(0.25, 0.75)
                value = float(a[field]) * alpha + float(b[field]) * (1.0 - alpha)
                value = round(value, 2 if field in ("rsi_overbought", "rsi_oversold") else 4)
            child[field] = value
            ops.append(f"{field} blended")

    codes = list(a["target_weights"].keys())
    alpha = rng.uniform(0.25, 0.75)
    blended_weights = {}
    for code in codes:
        blended_weights[code] = (
            float(a["target_weights"].get(code, 0.0)) * alpha
            + float(b["target_weights"].get(code, 0.0)) * (1.0 - alpha)
        )
    child["target_weights"] = normalize_weights(blended_weights, codes)
    ops.append(f"target_weights blended alpha={alpha:.3f}")

    meta_a = a.get("meta_genome", {})
    meta_b = b.get("meta_genome", {})
    child_meta = {}
    for field in META_FIELDS:
        if rng.random() < 0.5:
            child_meta[field] = meta_a.get(field, DEFAULT_META_GENOME[field])
            ops.append(f"meta.{field} from A")
        else:
            child_meta[field] = meta_b.get(field, DEFAULT_META_GENOME[field])
            ops.append(f"meta.{field} from B")
    child["meta_genome"] = child_meta

    # 交叉后轻微约束
    child["rsi_overbought"] = float(child["rsi_overbought"])
    child["rsi_oversold"] = float(child["rsi_oversold"])
    if child["rsi_overbought"] < child["rsi_oversold"] + 5.0:
        child["rsi_overbought"] = min(90.0, child["rsi_oversold"] + 5.0)
    child["rebalance_threshold"] = _clamp(float(child["rebalance_threshold"]), 0.01, 0.25)
    child["momentum_lookback"] = int(_clamp(int(child["momentum_lookback"]), 10, 120))
    child["rsi_window"] = int(_clamp(int(child["rsi_window"]), 5, 30))
    lineage = {
        "parents": list(parent_ids or []),
        "generation": generation,
        "seed": seed,
        "mutation": "crossover(" + "; ".join(ops[:4]) + ("; ..." if len(ops) > 4 else "") + ")",
        "operations": ops,
    }
    return child, lineage


def diff_gene(old_gene: Mapping[str, Any], new_gene: Mapping[str, Any]) -> dict[str, Any]:
    """生成可读的版本变更点。"""
    changes: dict[str, Any] = {}
    scalar_fields = [
        "rebalance_threshold",
        "momentum_lookback",
        "momentum_weight",
        "rsi_window",
        "rsi_overbought",
        "rsi_oversold",
        "rsi_weight",
        "risk_budget",
        "risk_aversion",
    ]
    for field in scalar_fields:
        old_val = old_gene.get(field)
        new_val = new_gene.get(field)
        if old_val != new_val:
            changes[field] = {"old": old_val, "new": new_val}
    old_weights = old_gene.get("target_weights", {})
    new_weights = new_gene.get("target_weights", {})
    weight_changes = {}
    for code in sorted(set(old_weights) | set(new_weights)):
        old_val = float(old_weights.get(code, 0.0))
        new_val = float(new_weights.get(code, 0.0))
        if abs(old_val - new_val) > 1e-9:
            weight_changes[code] = {"old": round(old_val, 6), "new": round(new_val, 6)}
    if weight_changes:
        changes["target_weights"] = weight_changes
    old_meta = old_gene.get("meta_genome", {})
    new_meta = new_gene.get("meta_genome", {})
    meta_changes = {}
    for field in META_FIELDS:
        old_val = old_meta.get(field)
        new_val = new_meta.get(field)
        if old_val != new_val:
            meta_changes[field] = {"old": old_val, "new": new_val}
    if meta_changes:
        changes["meta_genome"] = meta_changes
    return changes


def summarize_changes(changes: Mapping[str, Any], limit: int = 4) -> str:
    if not changes:
        return "无参数变化"
    parts: list[str] = []
    for field, value in changes.items():
        if field == "target_weights" and isinstance(value, dict):
            for code, pair in list(value.items())[:2]:
                parts.append(f"weights.{code} {pair['old']}→{pair['new']}")
        elif field == "meta_genome" and isinstance(value, dict):
            for meta_field, pair in list(value.items())[:2]:
                parts.append(f"meta.{meta_field} {pair['old']}→{pair['new']}")
        elif isinstance(value, dict) and "old" in value and "new" in value:
            parts.append(f"{field} {value['old']}→{value['new']}")
    if len(parts) > limit:
        parts = parts[:limit] + [f"…共 {len(parts)} 项"]
    return "; ".join(parts)
