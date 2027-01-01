"""前瞻预测 / 情景与概率规划引擎（纯 Python 3.10 标准库）。

特点：
- 使用透明的前瞻收益 building blocks（股息率 + 盈利增长 + 估值变化 / YTM / 实际收益 + 通胀）；
- 使用历史 NAV 估计波动率与相关性，数据不足时回退到透明假设；
- 使用月度步长的 Student-t 肥尾蒙特卡洛模拟，固定 seed 可复现；
- 输出 bull/base/bear 三情景与情景加权结果，以及目标年化达标概率、亏损/回撤分布；
- 提供 ``plan`` 目标规划：反推每月定投金额或在给定定投下估算达标概率。

所有结果均为基于假设的概率推演，不是预测或承诺，不构成投资建议。
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import random
import sys
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

from .data import detect_frequency, load_nav_csv
from .model_portfolios import ModelLibraryError, get_model, load_model_library
from .models import NavSeries
from .valuation import ValuationError, evaluate_valuation

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ASSUMPTIONS_PATH = ROOT / "data" / "forward_assumptions.json"
DEFAULT_NAV_PATH_10Y = ROOT / "data" / "fund_universe_nav_10y.csv"
DEFAULT_NAV_PATH_5Y = ROOT / "data" / "fund_universe_nav.csv"
DEFAULT_NAV_PATH = DEFAULT_NAV_PATH_10Y if DEFAULT_NAV_PATH_10Y.exists() else DEFAULT_NAV_PATH_5Y
DEFAULT_METADATA_PATH = ROOT / "data" / "fund_metadata.csv"
DEFAULT_VALUATION_SNAPSHOT_PATH = ROOT / "data" / "valuation_snapshot.json"
DEFAULT_VALUATION_CONFIG_PATH = ROOT / "data" / "valuation_config.json"
VALUATION_MODES: tuple[str, ...] = ("base", "mean_reversion", "undervalued", "none")
DEFAULT_VALUATION_MODES: dict[str, dict[str, Any]] = {
    "base": {
        "label": "基准情景（仅 building blocks，不额外叠加当前分位回归）",
        "percentile_policy": "none",
    },
    "mean_reversion": {
        "label": "估值回归情景（当前真实估值分位按期限敏感度向 50% 中位回归）",
        "percentile_policy": "snapshot",
    },
    "undervalued": {
        "label": "低估情景（假设各风险资产估值分位降至 25% 低估，敏感性情景不是预测）",
        "percentile_policy": "fixed",
        "percentile_override": 0.25,
    },
}

SCENARIOS: tuple[str, ...] = ("bear", "base", "bull")
ASSET_CLASSES: tuple[str, ...] = ("equity", "bond", "cash", "gold")
CLASS_ORDER = {name: index for index, name in enumerate(ASSET_CLASSES)}
SPECIFIC_ALIASES: dict[str, tuple[str, ...]] = {
    "纳斯达克100": ("纳斯达克100", "纳指100", "纳斯达克", "纳指"),
    "标普500": ("标普500", "标普"),
    "红利低波": ("红利低波",),
    "红利": ("红利",),
    "创业板指": ("创业板", "创业板指"),
    "科创50": ("科创50", "科创板50", "科创板"),
}
ASSET_ALIASES: dict[str, str] = {
    "红利": "红利指数",
    "海外": "海外指数",
    "债券": "债券指数",
    "货币": "货币指数",
    "创业板": "创业板指",
    "创业板指": "创业板指",
    "创业板指数": "创业板指",
    "科创板": "科创50",
    "科创板指数": "科创50",
    "科创50": "科创50",
}
DISCLAIMER = (
    "以上为基于前瞻假设与历史/假设波动率的概率推演，不是对未来收益的预测或承诺，"
    "不构成投资建议；实际收益可能显著偏离，甚至为负。"
)


class ForecastError(ValueError):
    """前瞻预测参数、假设或数据不合法。"""


# ---------------------------------------------------------------------------
# 假设文件：加载、校验、覆盖
# ---------------------------------------------------------------------------


def _resolve_path(path: str | Path | None, default: Path | None = None) -> Path | None:
    if path is None:
        return default
    candidate = Path(path)
    if candidate.exists() or candidate.is_absolute():
        return candidate
    fallback = ROOT / candidate
    if fallback.exists():
        return fallback
    return candidate


def _is_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _require_number(value: Any, context: str) -> float:
    if not _is_number(value):
        raise ForecastError(f"{context} 必须是有限数字，当前为 {value!r}")
    return float(value)


def _require_text(value: Any, context: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ForecastError(f"{context} 必须是非空字符串")


def _validate_scenario_number_map(
    value: Any, context: str, *, required: bool = True
) -> None:
    if value is None:
        if required:
            raise ForecastError(f"{context} 必须是包含 bear/base/bull 的对象")
        return
    if _is_number(value):
        return
    if not isinstance(value, Mapping):
        raise ForecastError(f"{context} 必须是数字或包含 bear/base/bull 的对象")
    for scenario in SCENARIOS:
        if scenario not in value:
            raise ForecastError(f"{context} 缺少情景 {scenario}")
        _require_number(value[scenario], f"{context}.{scenario}")


def validate_forward_assumptions(data: Any) -> None:
    """校验前瞻假设 JSON 的结构与基本数值约束。"""
    if not isinstance(data, Mapping):
        raise ForecastError("前瞻假设顶层必须是 JSON 对象")
    for field in ("schema_version", "as_of", "disclaimer", "methodology"):
        _require_text(data.get(field), f"前瞻假设字段 {field}")
    weights = data.get("scenario_weights")
    if not isinstance(weights, Mapping):
        raise ForecastError("scenario_weights 必须是对象")
    if set(weights.keys()) != set(SCENARIOS):
        raise ForecastError(f"scenario_weights 必须且只能包含 {SCENARIOS}")
    total_weight = 0.0
    for scenario in SCENARIOS:
        value = _require_number(weights[scenario], f"scenario_weights.{scenario}")
        if value < 0:
            raise ForecastError(f"scenario_weights.{scenario} 不能为负")
        total_weight += value
    if abs(total_weight - 1.0) > 1e-6:
        raise ForecastError(f"scenario_weights 合计必须为 1，当前为 {total_weight:.6f}")

    default_targets = data.get("default_targets")
    if not isinstance(default_targets, list) or not default_targets:
        raise ForecastError("default_targets 必须是非空数组")
    for target in default_targets:
        num = _require_number(target, "default_targets 项")
        if num <= 0 or num >= 1:
            raise ForecastError("default_targets 每项必须在 (0, 1) 区间（小数）")
    default_years = data.get("default_years")
    if not isinstance(default_years, list) or not default_years:
        raise ForecastError("default_years 必须是非空数组")
    for year in default_years:
        if isinstance(year, bool) or not isinstance(year, int) or year <= 0:
            raise ForecastError("default_years 每项必须是正整数")
    if "default_runs" in data:
        runs = data["default_runs"]
        if isinstance(runs, bool) or not isinstance(runs, int) or runs <= 0:
            raise ForecastError("default_runs 必须是正整数")
    simulation = data.get("simulation", {})
    if simulation is not None:
        if not isinstance(simulation, Mapping):
            raise ForecastError("simulation 必须是对象")
        dof = simulation.get("degrees_of_freedom", 5)
        dof_num = _require_number(dof, "simulation.degrees_of_freedom")
        if dof_num <= 2:
            raise ForecastError("simulation.degrees_of_freedom 必须大于 2")
        steps = simulation.get("steps_per_year", 12)
        if isinstance(steps, bool) or not isinstance(steps, int) or steps <= 0:
            raise ForecastError("simulation.steps_per_year 必须是正整数")

    rules = data.get("correlation_rules", {})
    if not isinstance(rules, Mapping):
        raise ForecastError("correlation_rules 必须是对象")
    for key, value in rules.items():
        num = _require_number(value, f"correlation_rules.{key}")
        if num < -1 or num > 1:
            raise ForecastError(f"correlation_rules.{key} 必须在 [-1, 1]")
    overrides = data.get("correlation_overrides", {})
    if not isinstance(overrides, Mapping):
        raise ForecastError("correlation_overrides 必须是对象")
    for key, value in overrides.items():
        num = _require_number(value, f"correlation_overrides.{key}")
        if num < -1 or num > 1:
            raise ForecastError(f"correlation_overrides.{key} 必须在 [-1, 1]")

    assets = data.get("assets")
    if not isinstance(assets, Mapping) or not assets:
        raise ForecastError("assets 必须是非空对象")
    for key, asset in assets.items():
        if not isinstance(key, str) or not key.strip():
            raise ForecastError("assets 的键必须是非空字符串")
        context = f"assets.{key}"
        if not isinstance(asset, Mapping):
            raise ForecastError(f"{context} 必须是对象")
        _require_text(asset.get("display_name"), f"{context}.display_name")
        if asset.get("asset_class") not in ASSET_CLASSES:
            raise ForecastError(
                f"{context}.asset_class 必须是 {ASSET_CLASSES} 之一，当前为 {asset.get('asset_class')!r}"
            )
        vol = _require_number(asset.get("volatility"), f"{context}.volatility")
        if vol < 0 or vol > 2:
            raise ForecastError(f"{context}.volatility 必须在 [0, 2] 区间")
        blocks = asset.get("building_blocks")
        if not isinstance(blocks, Mapping):
            raise ForecastError(f"{context}.building_blocks 必须是对象")
        for field in ("dividend_yield", "earnings_growth", "yield_to_maturity"):
            if field not in blocks:
                raise ForecastError(f"{context}.building_blocks 缺少字段 {field}")
            value = blocks[field]
            if value is not None:
                _require_number(value, f"{context}.building_blocks.{field}")
        if "valuation_change" not in blocks:
            raise ForecastError(f"{context}.building_blocks 缺少字段 valuation_change")
        _validate_scenario_number_map(
            blocks["valuation_change"], f"{context}.building_blocks.valuation_change"
        )
        if "real_return" in blocks:
            _validate_scenario_number_map(
                blocks["real_return"],
                f"{context}.building_blocks.real_return",
                required=False,
            )
        if "inflation" in blocks:
            _validate_scenario_number_map(
                blocks["inflation"],
                f"{context}.building_blocks.inflation",
                required=False,
            )
        if "risk_discount" in blocks:
            _validate_scenario_number_map(
                blocks["risk_discount"],
                f"{context}.building_blocks.risk_discount",
                required=False,
            )
        scenarios = asset.get("scenarios")
        if not isinstance(scenarios, Mapping) or set(scenarios.keys()) != set(SCENARIOS):
            raise ForecastError(f"{context}.scenarios 必须且只能包含 bear/base/bull")
        for scenario in SCENARIOS:
            item = scenarios[scenario]
            if not isinstance(item, Mapping):
                raise ForecastError(f"{context}.scenarios.{scenario} 必须是对象")
            value = _require_number(
                item.get("expected_return"),
                f"{context}.scenarios.{scenario}.expected_return",
            )
            if value <= -1 or value >= 1:
                raise ForecastError(
                    f"{context}.scenarios.{scenario}.expected_return 必须在 (-1,1) 区间（小数）"
                )
            _require_text(
                item.get("rationale"), f"{context}.scenarios.{scenario}.rationale"
            )
        rng = asset.get("expected_return_range")
        if not isinstance(rng, Mapping):
            raise ForecastError(f"{context}.expected_return_range 必须是对象")
        low = _require_number(rng.get("min"), f"{context}.expected_return_range.min")
        high = _require_number(rng.get("max"), f"{context}.expected_return_range.max")
        if low > high:
            raise ForecastError(f"{context}.expected_return_range.min 不能大于 max")
        for field in ("source", "as_of", "notes"):
            _require_text(asset.get(field), f"{context}.{field}")
    for key, asset in assets.items():
        context = f"assets.{key}"
        adj = asset.get("valuation_adjustment")
        if adj is None:
            continue
        if not isinstance(adj, Mapping):
            raise ForecastError(f"{context}.valuation_adjustment 必须是对象")
        if not isinstance(adj.get("enabled", False), bool):
            raise ForecastError(f"{context}.valuation_adjustment.enabled 必须是布尔值")
        if "included_in_mean_reversion" in adj and not isinstance(
            adj.get("included_in_mean_reversion"), bool
        ):
            raise ForecastError(
                f"{context}.valuation_adjustment.included_in_mean_reversion 必须是布尔值"
            )
        if "informational_only" in adj and not isinstance(adj.get("informational_only"), bool):
            raise ForecastError(
                f"{context}.valuation_adjustment.informational_only 必须是布尔值"
            )
        if "index_code" in adj and adj["index_code"] is not None and not isinstance(adj["index_code"], str):
            raise ForecastError(f"{context}.valuation_adjustment.index_code 必须是字符串或 null")
        codes = adj.get("index_codes")
        if codes is not None:
            if not isinstance(codes, list) or not all(isinstance(c, str) and c.strip() for c in codes):
                raise ForecastError(f"{context}.valuation_adjustment.index_codes 必须是字符串数组")
        neutral = adj.get("neutral_percentile", 0.5)
        neutral_num = _require_number(neutral, f"{context}.valuation_adjustment.neutral_percentile")
        if neutral_num <= 0 or neutral_num >= 1:
            raise ForecastError(f"{context}.valuation_adjustment.neutral_percentile 必须在 (0,1) 区间")
        full = _require_number(
            adj.get("full_reversion_impact", 0.0),
            f"{context}.valuation_adjustment.full_reversion_impact",
        )
        if full < 0 or full > 1:
            raise ForecastError(f"{context}.valuation_adjustment.full_reversion_impact 必须在 [0,1] 区间")
        max_adj = _require_number(
            adj.get("max_annual_adjustment", 0.06),
            f"{context}.valuation_adjustment.max_annual_adjustment",
        )
        if max_adj < 0 or max_adj > 1:
            raise ForecastError(f"{context}.valuation_adjustment.max_annual_adjustment 必须在 [0,1] 区间")
        sens = adj.get("horizon_sensitivity", {})
        if not isinstance(sens, Mapping):
            raise ForecastError(f"{context}.valuation_adjustment.horizon_sensitivity 必须是对象")
        for h, value in sens.items():
            try:
                int(str(h))
            except ValueError as exc:
                raise ForecastError(
                    f"{context}.valuation_adjustment.horizon_sensitivity 键必须是整数年限: {h!r}"
                ) from exc
            num = _require_number(value, f"{context}.valuation_adjustment.horizon_sensitivity.{h}")
            if num < 0 or num > 2:
                raise ForecastError(
                    f"{context}.valuation_adjustment.horizon_sensitivity.{h} 必须在 [0,2] 区间"
                )
        assumed = adj.get("assumed_percentile")
        if assumed is not None:
            assumed_num = _require_number(assumed, f"{context}.valuation_adjustment.assumed_percentile")
            if assumed_num < 0 or assumed_num > 1:
                raise ForecastError(f"{context}.valuation_adjustment.assumed_percentile 必须在 [0,1] 区间")
        for field in ("formula", "source", "assumption_note"):
            if field in adj:
                _require_text(adj[field], f"{context}.valuation_adjustment.{field}")
    val_scenarios = data.get("valuation_scenarios")
    if val_scenarios is not None:
        if not isinstance(val_scenarios, Mapping):
            raise ForecastError("valuation_scenarios 必须是对象")
        modes = val_scenarios.get("modes", {})
        if not isinstance(modes, Mapping) or not modes:
            raise ForecastError("valuation_scenarios.modes 必须是非空对象")
        for mode, cfg in modes.items():
            if not isinstance(cfg, Mapping):
                raise ForecastError(f"valuation_scenarios.modes.{mode} 必须是对象")
            policy = cfg.get("percentile_policy")
            if policy not in ("none", "snapshot", "fixed"):
                raise ForecastError(
                    f"valuation_scenarios.modes.{mode}.percentile_policy 必须是 none/snapshot/fixed"
                )
            if policy == "fixed":
                pct = _require_number(
                    cfg.get("percentile_override"), f"valuation_scenarios.modes.{mode}.percentile_override"
                )
                if pct < 0 or pct > 1:
                    raise ForecastError(
                        f"valuation_scenarios.modes.{mode}.percentile_override 必须在 [0,1] 区间"
                    )
    if "risk_notes" in data and not isinstance(data["risk_notes"], list):
        raise ForecastError("risk_notes 必须是数组")


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """递归合并 JSON 对象（override 覆盖 base）。"""
    result: dict[str, Any] = {}
    for key, value in base.items():
        result[key] = copy.deepcopy(value)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_forward_assumptions(path: str | Path | None = None) -> dict[str, Any]:
    """读取并校验前瞻假设 JSON；支持传入部分覆盖文件（深合并到默认文件）。"""
    if path is None:
        source = DEFAULT_ASSUMPTIONS_PATH
        data = _read_json(source, "前瞻假设文件")
        validate_forward_assumptions(data)
        return data
    resolved = _resolve_path(path)
    if resolved is None or not resolved.exists():
        raise ForecastError(f"找不到前瞻假设文件: {path}")
    raw = _read_json(resolved, "前瞻假设文件")
    if not isinstance(raw, Mapping):
        raise ForecastError("前瞻假设顶层必须是 JSON 对象")
    base = _read_json(DEFAULT_ASSUMPTIONS_PATH, "默认前瞻假设文件")
    # 支持仅覆盖部分字段的文件；如果已经是完整文件则等于自身覆盖自身。
    merged = deep_merge(base, raw)
    validate_forward_assumptions(merged)
    return merged


def _read_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ForecastError(f"找不到{label}: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ForecastError(f"{label}不是合法 JSON ({path}): {exc}") from exc


def _parse_override_value(raw: str) -> Any:
    text = raw.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def apply_assumption_overrides(
    assumptions: Mapping[str, Any], overrides: Sequence[str] | None
) -> dict[str, Any]:
    """按 ``dot.path=value`` 形式覆盖假设（值按 JSON 解析，失败按字符串）。"""
    data = copy.deepcopy(dict(assumptions))
    if not overrides:
        validate_forward_assumptions(data)
        return data
    for item in overrides:
        if "=" not in item:
            raise ForecastError(f"--override 需要 PATH=VALUE 形式，当前为 {item!r}")
        path_text, value_text = item.split("=", 1)
        parts = [part.strip() for part in path_text.split(".") if part.strip()]
        if not parts:
            raise ForecastError(f"--override 路径不能为空: {item!r}")
        cursor: dict[str, Any] = data
        for part in parts[:-1]:
            existing = cursor.get(part)
            if existing is None:
                existing = {}
                cursor[part] = existing
            if not isinstance(existing, dict):
                raise ForecastError(f"--override 路径 {path_text!r} 的 {part} 不是对象")
            cursor = existing
        cursor[parts[-1]] = _parse_override_value(value_text)
    validate_forward_assumptions(data)
    return data


# ---------------------------------------------------------------------------
# 组合/类别权重与前瞻收益
# ---------------------------------------------------------------------------


def resolve_asset_key(key: str, assumptions: Mapping[str, Any]) -> str:
    assets = assumptions.get("assets", {})
    text = str(key).strip()
    if text in assets:
        return text
    alias = ASSET_ALIASES.get(text)
    if alias and alias in assets:
        return alias
    raise ForecastError(f"前瞻假设中找不到资产类别/子类: {key!r}")


def allocation_from_model(model_id: str, library: Mapping[str, Any] | None = None) -> dict[str, float]:
    """从模型库取有效子类权重（优先 effective_sub_allocation，条件卫星未触发时已转入货币）。"""
    library_data = library if library is not None else load_model_library()
    model = get_model(model_id, library_data)
    raw = (
        model.get("effective_sub_allocation")
        or model.get("sub_allocation")
        or model.get("effective_index_category_weights")
        or model.get("index_category_weights")
        or {}
    )
    return {
        str(key): float(value)
        for key, value in raw.items()
        if float(value) > 0
    }


def normalize_allocation(
    raw: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    assumptions: Mapping[str, Any],
) -> dict[str, float]:
    """把类别权重字典或组合配置（funds 列表）规范化为假设键权重（合计归一）。"""
    weights: dict[str, float] = {}
    if isinstance(raw, Mapping) and "funds" in raw and isinstance(raw.get("funds"), list):
        items: Sequence[Any] = raw["funds"]
        for index, item in enumerate(items, start=1):
            if not isinstance(item, Mapping):
                raise ForecastError(f"组合配置第 {index} 项必须是对象")
            weight = _require_number(
                item.get("target_weight"), f"组合配置第 {index} 项 target_weight"
            )
            if weight < 0:
                raise ForecastError(f"组合配置第 {index} 项 target_weight 不能为负")
            if weight == 0:
                continue
            candidate_keys = [
                item.get("asset_key"),
                item.get("sub_type"),
                item.get("category"),
            ]
            resolved = None
            for candidate in candidate_keys:
                if not isinstance(candidate, str) or not candidate.strip():
                    continue
                try:
                    resolved = resolve_asset_key(candidate, assumptions)
                    break
                except ForecastError:
                    continue
            if resolved is None:
                raise ForecastError(
                    f"组合配置第 {index} 项无法映射到前瞻假设键: "
                    f"category={item.get('category')!r}, sub_type={item.get('sub_type')!r}"
                )
            weights[resolved] = weights.get(resolved, 0.0) + float(weight)
    elif isinstance(raw, Mapping):
        for key, value in raw.items():
            weight = _require_number(value, f"权重 {key}")
            if weight < 0:
                raise ForecastError(f"权重 {key} 不能为负")
            if weight == 0:
                continue
            resolved = resolve_asset_key(str(key), assumptions)
            weights[resolved] = weights.get(resolved, 0.0) + float(weight)
    elif isinstance(raw, Sequence):
        for index, item in enumerate(raw, start=1):
            if not isinstance(item, Mapping):
                raise ForecastError(f"权重列表第 {index} 项必须是对象")
            key = item.get("asset_key") or item.get("category") or item.get("sub_type")
            if not isinstance(key, str):
                raise ForecastError(f"权重列表第 {index} 项缺少 asset_key/category")
            weight = _require_number(item.get("weight", item.get("target_weight")), f"权重第 {index} 项")
            if weight < 0:
                raise ForecastError(f"权重列表第 {index} 项不能为负")
            if weight == 0:
                continue
            resolved = resolve_asset_key(key, assumptions)
            weights[resolved] = weights.get(resolved, 0.0) + float(weight)
    else:
        raise ForecastError("组合配置必须是权重对象、权重列表或含 funds 的组合 JSON")
    total = sum(weights.values())
    if total <= 0:
        raise ForecastError("组合权重合计必须为正数")
    return {key: weight / total for key, weight in weights.items()}


def asset_scenario_returns(asset: Mapping[str, Any]) -> dict[str, float]:
    return {
        scenario: float(asset["scenarios"][scenario]["expected_return"])
        for scenario in SCENARIOS
    }


def portfolio_scenario_returns(
    allocation: Mapping[str, float], assumptions: Mapping[str, Any]
) -> dict[str, float]:
    assets = assumptions["assets"]
    result = {scenario: 0.0 for scenario in SCENARIOS}
    for key, weight in allocation.items():
        asset = assets[key]
        for scenario in SCENARIOS:
            result[scenario] += weight * float(asset["scenarios"][scenario]["expected_return"])
    return result


def _correlation_between(
    key_a: str, key_b: str, assumptions: Mapping[str, Any]
) -> float:
    if key_a == key_b:
        return 1.0
    overrides = assumptions.get("correlation_overrides", {})
    for pair in (f"{key_a}|{key_b}", f"{key_b}|{key_a}"):
        if pair in overrides:
            return float(overrides[pair])
    class_a = assumptions["assets"][key_a]["asset_class"]
    class_b = assumptions["assets"][key_b]["asset_class"]
    if CLASS_ORDER.get(class_a, 0) <= CLASS_ORDER.get(class_b, 0):
        rule_key = f"{class_a}_{class_b}"
    else:
        rule_key = f"{class_b}_{class_a}"
    rules = assumptions.get("correlation_rules", {})
    if rule_key in rules:
        return float(rules[rule_key])
    return 0.0


def compute_assumption_covariance(
    keys: Sequence[str], assumptions: Mapping[str, Any]
) -> list[list[float]]:
    assets = assumptions["assets"]
    vols = [float(assets[key]["volatility"]) for key in keys]
    matrix: list[list[float]] = []
    for i, key_i in enumerate(keys):
        row = []
        for j, key_j in enumerate(keys):
            corr = _correlation_between(key_i, key_j, assumptions)
            row.append(vols[i] * vols[j] * corr)
        matrix.append(row)
    return matrix


def _metadata_map(metadata_path: Path) -> dict[str, dict[str, str]]:
    try:
        handle = metadata_path.open("r", encoding="utf-8", newline="")
    except FileNotFoundError as exc:
        raise ForecastError(f"找不到基金元数据文件: {metadata_path}") from exc
    result: dict[str, dict[str, str]] = {}
    with handle:
        reader = csv.DictReader(handle)
        for row in reader:
            code = str(row.get("fund_code") or row.get("code") or "").strip()
            if not code:
                continue
            result[code] = {key: str(value or "").strip() for key, value in row.items()}
    return result


def _match_fund_key(meta: Mapping[str, str], keys: Sequence[str]) -> str | None:
    text = " ".join(
        str(meta.get(field) or "")
        for field in ("sub_type", "name", "tracking_index", "index_name")
    ).lower()
    for key in keys:
        aliases = SPECIFIC_ALIASES.get(key)
        if aliases and any(alias.lower() in text for alias in aliases):
            return key
    category = str(meta.get("category") or "").strip()
    if category in keys:
        return category
    # 若元数据没有 category 但提供了已知类别文本
    for key in keys:
        if key not in SPECIFIC_ALIASES and key in text:
            return key
    return None


def load_historical_asset_returns(
    nav_data: Mapping[str, NavSeries],
    keys: Sequence[str],
    *,
    metadata: Mapping[str, Mapping[str, str]] | None = None,
    fund_categories: Mapping[str, str] | None = None,
) -> tuple[dict[str, dict[date, float]], int]:
    """把基金 NAV 聚合为资产键的日/周收益率序列，返回 (returns_by_key, 年化因子)。"""
    code_to_key: dict[str, str] = {}
    if fund_categories:
        for code, raw_key in fund_categories.items():
            if str(code) not in nav_data:
                continue
            key = str(raw_key)
            if key in keys:
                code_to_key[str(code)] = key
            elif key in SPECIFIC_ALIASES or key in ASSET_ALIASES:
                # 尝试通过别名/子类匹配
                for candidate in keys:
                    aliases = SPECIFIC_ALIASES.get(candidate)
                    if aliases and any(alias.lower() in key.lower() for alias in aliases):
                        code_to_key[str(code)] = candidate
                        break
    elif metadata:
        for code in nav_data:
            meta = metadata.get(code)
            if not meta:
                continue
            # 场外联接基金（021550.OF，成立 2024-07 历史短）单独用于短窗口验证，
            # 不并入 10 年历史波动/相关性估计；10 年模型仍使用原长历史代表性基金，
            # 避免短历史/不同跟踪指数改变 10 年协方差口径（页面/文档明确标注）。
            if str(meta.get("is_otc") or "").strip().lower() in ("true", "1", "yes", "y", "t"):
                continue
            if str(meta.get("screening_channel") or "").strip() == "otc_feeder":
                continue
            key = _match_fund_key(meta, keys)
            if key:
                code_to_key[code] = key

    annualization = 252
    computed = False
    for series in nav_data.values():
        if len(series.dates) >= 2:
            try:
                _, annualization = detect_frequency(series.dates)
            except ValueError:
                annualization = 252
            computed = True
            break
    if not computed:
        return {}, 252

    aggregated: dict[str, dict[date, list[float]]] = {key: {} for key in keys}
    for code, key in code_to_key.items():
        series = nav_data[code]
        if len(series.navs) < 2:
            continue
        bucket = aggregated[key]
        for index in range(1, len(series.dates)):
            previous = series.navs[index - 1]
            current = series.navs[index]
            if previous <= 0:
                continue
            ret = current / previous - 1.0
            if not math.isfinite(ret):
                continue
            day = series.dates[index]
            entry = bucket.get(day)
            if entry is None:
                bucket[day] = [ret, 1.0]
            else:
                entry[0] += ret
                entry[1] += 1.0

    returns_by_key: dict[str, dict[date, float]] = {}
    for key, bucket in aggregated.items():
        if not bucket:
            continue
        returns_by_key[key] = {
            day: values[0] / values[1] for day, values in bucket.items() if values[1] > 0
        }
    return returns_by_key, annualization


def estimate_covariance(
    keys: Sequence[str],
    assumptions: Mapping[str, Any],
    *,
    returns_by_key: Mapping[str, Mapping[date, float]] | None = None,
    annualization: int = 252,
    min_observations: int = 40,
) -> tuple[list[list[float]], dict[str, dict[str, Any]]]:
    """估计协方差矩阵：可用历史数据处用样本协方差，不足处回退假设。"""
    n = len(keys)
    cov = [[0.0] * n for _ in range(n)]
    sources: dict[str, dict[str, Any]] = {}
    histories: dict[str, Mapping[date, float]] = {}
    if returns_by_key:
        for key in keys:
            series = returns_by_key.get(key)
            if series and len(series) >= min_observations:
                histories[key] = series
                sources[key] = {
                    "volatility_source": "historical",
                    "observations": len(series),
                }
            else:
                sources[key] = {
                    "volatility_source": "assumption",
                    "observations": len(series) if series else 0,
                }
    else:
        for key in keys:
            sources[key] = {"volatility_source": "assumption", "observations": 0}

    assumption_vols = [float(assumptions["assets"][key]["volatility"]) for key in keys]
    for i, key_i in enumerate(keys):
        for j in range(i, n):
            key_j = keys[j]
            if i == j:
                var = None
                series = histories.get(key_i)
                if series and len(series) >= min_observations:
                    values = list(series.values())
                    mean = sum(values) / len(values)
                    sample_var = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
                    var = sample_var * annualization
                    if var <= 1e-12:
                        var = None
                if var is None:
                    var = assumption_vols[i] ** 2
                cov[i][i] = var
                sources[key_i]["estimated_volatility"] = round(math.sqrt(max(var, 0.0)), 8)
            else:
                pair_cov = None
                if key_i in histories and key_j in histories:
                    common = sorted(set(histories[key_i]) & set(histories[key_j]))
                    if len(common) >= min_observations:
                        xs = [histories[key_i][day] for day in common]
                        ys = [histories[key_j][day] for day in common]
                        mean_x = sum(xs) / len(xs)
                        mean_y = sum(ys) / len(ys)
                        value = sum(
                            (x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)
                        ) / (len(xs) - 1)
                        pair_cov = value * annualization
                        sources.setdefault("_covariance_pairs", {"historical": 0, "assumption": 0})
                        sources["_covariance_pairs"]["historical"] = (
                            sources["_covariance_pairs"].get("historical", 0) + 1
                        )
                if pair_cov is None:
                    corr = _correlation_between(key_i, key_j, assumptions)
                    pair_cov = assumption_vols[i] * assumption_vols[j] * corr
                    sources.setdefault("_covariance_pairs", {"historical": 0, "assumption": 0})
                    sources["_covariance_pairs"]["assumption"] = (
                        sources["_covariance_pairs"].get("assumption", 0) + 1
                    )
                cov[i][j] = pair_cov
                cov[j][i] = pair_cov
    # 清理内部结构，确保 JSON 友好
    return cov, sources


def portfolio_volatility(
    allocation: Mapping[str, float],
    keys: Sequence[str],
    covariance: Sequence[Sequence[float]],
) -> float:
    weights = [float(allocation[key]) for key in keys]
    variance = 0.0
    for i in range(len(keys)):
        for j in range(len(keys)):
            variance += weights[i] * weights[j] * covariance[i][j]
    return math.sqrt(max(variance, 0.0))


# ---------------------------------------------------------------------------
# 蒙特卡洛模拟与统计
# ---------------------------------------------------------------------------


def _quantile(values: Sequence[float], q: float) -> float:
    if not values:
        raise ForecastError("无法对空样本计算分位数")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * q
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return float(ordered[low])
    fraction = position - low
    return float(ordered[low] + (ordered[high] - ordered[low]) * fraction)


def _weighted_quantile(
    groups: Sequence[tuple[Sequence[float], float]], q: float
) -> float:
    items: list[tuple[float, float]] = []
    total_weight = 0.0
    for values, weight in groups:
        if not values or weight <= 0:
            continue
        per_item = weight / len(values)
        for value in values:
            items.append((float(value), per_item))
        total_weight += weight
    if not items or total_weight <= 0:
        raise ForecastError("无法对空样本计算加权分位数")
    items.sort(key=lambda item: item[0])
    target = q * total_weight
    cumulative = 0.0
    for value, weight in items:
        cumulative += weight
        if cumulative >= target:
            return value
    return items[-1][0]


def _quantile_summary(values: Sequence[float], probs: Sequence[float] = (0.05, 0.25, 0.5, 0.75, 0.95)) -> dict[str, float]:
    return {
        f"p{int(round(prob * 100))}": _quantile(values, prob)
        for prob in probs
    }


def _target_key(target: float) -> str:
    return f"{target * 100:g}%"


def simulate_scenario(
    expected_return: float,
    volatility: float,
    *,
    years_list: Sequence[int],
    runs: int,
    seed: int,
    degrees_of_freedom: float = 5.0,
    steps_per_year: int = 12,
) -> dict[int, dict[str, list[float]]]:
    """模拟单情景下组合持有期累计收益与最大回撤样本。"""
    rng = random.Random(seed)
    max_year = max(years_list)
    total_steps = max_year * steps_per_year
    year_steps = sorted((year * steps_per_year, year) for year in years_list)
    results: dict[int, dict[str, list[float]]] = {
        year: {"cumulative": [], "max_drawdown": []} for year in years_list
    }
    monthly_mu = (
        (1.0 + expected_return) ** (1.0 / steps_per_year) - 1.0
        if expected_return > -0.999999
        else expected_return / steps_per_year
    )
    monthly_sigma = volatility / math.sqrt(steps_per_year)
    scale = (
        math.sqrt((degrees_of_freedom - 2.0) / degrees_of_freedom)
        if degrees_of_freedom > 2.0
        else 1.0
    )
    for _ in range(runs):
        wealth = 1.0
        peak = 1.0
        max_drawdown = 0.0
        next_checkpoint = 0
        for step in range(1, total_steps + 1):
            z = rng.gauss(0.0, 1.0)
            chi2 = rng.gammavariate(degrees_of_freedom / 2.0, 2.0)
            t_value = z / math.sqrt(chi2 / degrees_of_freedom) * scale
            monthly_return = monthly_mu + monthly_sigma * t_value
            if monthly_return < -0.95:
                monthly_return = -0.95
            wealth *= 1.0 + monthly_return
            if wealth > peak:
                peak = wealth
            drawdown = 1.0 - wealth / peak
            if drawdown > max_drawdown:
                max_drawdown = drawdown
            if next_checkpoint < len(year_steps) and step == year_steps[next_checkpoint][0]:
                year = year_steps[next_checkpoint][1]
                results[year]["cumulative"].append(wealth - 1.0)
                results[year]["max_drawdown"].append(max_drawdown)
                next_checkpoint += 1
    return results


def _annualized_from_cumulative(cumulative: Sequence[float], years: int) -> list[float]:
    annualized: list[float] = []
    for value in cumulative:
        growth = 1.0 + value
        if growth <= 0:
            annualized.append(-1.0)
        else:
            annualized.append(growth ** (1.0 / years) - 1.0)
    return annualized


def _summarize_horizon(
    cumulative: Sequence[float],
    max_drawdowns: Sequence[float],
    *,
    years: int,
    targets: Sequence[float],
    weight_groups: Sequence[tuple[Sequence[float], float]] | None = None,
    weight_mdd_groups: Sequence[tuple[Sequence[float], float]] | None = None,
    weighted_probability: bool = False,
) -> dict[str, Any]:
    if weight_groups is None:
        cum_summary = _quantile_summary(cumulative)
        mdd_summary = _quantile_summary(max_drawdowns, probs=(0.05, 0.5, 0.95))
        annualized = _annualized_from_cumulative(cumulative, years)
        ann_summary = _quantile_summary(annualized)
        target_probs = {
            _target_key(target): sum(1 for value in annualized if value >= target) / len(annualized)
            for target in targets
        }
        loss_probability = sum(1 for value in cumulative if value < 0) / len(cumulative)
    else:
        # 加权混合：分别对每个情景的样本按情景权重求加权分位数与加权概率
        annualized_groups: list[tuple[Sequence[float], float]] = []
        for values, weight in weight_groups:
            annualized_groups.append((_annualized_from_cumulative(values, years), weight))
        cum_summary = {
            f"p{int(round(prob * 100))}": _weighted_quantile(weight_groups, prob)
            for prob in (0.05, 0.25, 0.5, 0.75, 0.95)
        }
        ann_summary = {
            f"p{int(round(prob * 100))}": _weighted_quantile(annualized_groups, prob)
            for prob in (0.05, 0.25, 0.5, 0.75, 0.95)
        }
        assert weight_mdd_groups is not None
        mdd_summary = {
            f"p{int(round(prob * 100))}": _weighted_quantile(weight_mdd_groups, prob)
            for prob in (0.05, 0.5, 0.95)
        }
        total_weight = sum(weight for _, weight in weight_groups)
        target_probs = {}
        for target in targets:
            probability = 0.0
            for values, weight in weight_groups:
                annualized = _annualized_from_cumulative(values, years)
                hit = sum(1 for value in annualized if value >= target) / len(annualized)
                probability += hit * weight / total_weight
            target_probs[_target_key(target)] = probability
        loss_probability = 0.0
        for values, weight in weight_groups:
            hit = sum(1 for value in values if value < 0) / len(values)
            loss_probability += hit * weight / total_weight
    return {
        "cumulative_return": cum_summary,
        "terminal_wealth": {key: 1.0 + value for key, value in cum_summary.items()},
        "annualized_return": ann_summary,
        "target_probabilities": target_probs,
        "loss_probability": loss_probability,
        "below_principal_probability": loss_probability,
        "max_drawdown": mdd_summary,
        "worst_drawdown_p95": mdd_summary.get("p95"),
    }


def _validate_runs_and_years(
    years: Sequence[int],
    runs: int,
    seed: int,
    targets: Sequence[float],
) -> tuple[list[int], int, int, list[float]]:
    year_list: list[int] = []
    for year in years:
        if isinstance(year, bool) or not isinstance(year, int) or year <= 0:
            raise ForecastError(f"投资期限必须为正整数，当前为 {year!r}")
        if year not in year_list:
            year_list.append(year)
    if not year_list:
        raise ForecastError("至少需要一个投资期限")
    if isinstance(runs, bool) or not isinstance(runs, int) or runs <= 0:
        raise ForecastError(f"模拟次数必须为正整数，当前为 {runs!r}")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ForecastError(f"随机种子必须是整数，当前为 {seed!r}")
    target_list: list[float] = []
    for target in targets:
        value = _require_number(target, "目标年化")
        if value <= 0 or value >= 1:
            raise ForecastError(f"目标年化必须为 (0,1) 区间的小数，当前为 {target!r}")
        if not any(abs(value - existing) < 1e-9 for existing in target_list):
            target_list.append(value)
    return sorted(year_list), runs, seed, sorted(target_list)



# ---------------------------------------------------------------------------
# 估值/周期均值回归调整（透明、可配置）
# ---------------------------------------------------------------------------


def _load_valuation_evaluation(
    snapshot: str | Path | Mapping[str, Any] | None = None,
    config: str | Path | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        return evaluate_valuation(snapshot, config)
    except (ValuationError, ValueError) as exc:
        raise ForecastError(f"读取估值快照/配置失败: {exc}") from exc


def _interpolate_sensitivity(sensitivity: Mapping[str, Any], year: int) -> float:
    if str(year) in sensitivity:
        return float(sensitivity[str(year)])
    if year in sensitivity:
        return float(sensitivity[year])
    points: list[tuple[int, float]] = []
    for raw_key, value in sensitivity.items():
        try:
            points.append((int(str(raw_key)), float(value)))
        except (TypeError, ValueError):
            continue
    if not points:
        return 0.0
    points.sort()
    if year <= points[0][0]:
        return points[0][1]
    if year >= points[-1][0]:
        return points[-1][1]
    for (y1, v1), (y2, v2) in zip(points, points[1:]):
        if y1 <= year <= y2:
            if y2 == y1:
                return v2
            ratio = (year - y1) / (y2 - y1)
            return v1 + (v2 - v1) * ratio
    return points[-1][1]


def valuation_annual_adjustment(
    percentile: float,
    adjustment_cfg: Mapping[str, Any],
    year: int,
) -> float:
    """按透明公式计算某资产某持有期的年化估值回归拖累/增益。

    公式：
      deviation = clamp((percentile - neutral) / denom, -1, 1)，
      denom = (1 - neutral) 若 percentile >= neutral，否则 neutral；
      total_effect_h = -full_reversion_impact × deviation × horizon_sensitivity[h]；
      annual_adjustment_h = (1 + total_effect_h)^(1/h) - 1，截断到 ±max_annual_adjustment。
    高估（percentile > neutral）为负拖累，低估为正增益；horizon_sensitivity 默认
    {"1":0.05,"3":0.20,"5":0.45,"10":1.0} 表示期限越长均值回归越充分。
    """
    neutral = float(adjustment_cfg.get("neutral_percentile", 0.5))
    full = float(adjustment_cfg.get("full_reversion_impact", 0.0))
    if full <= 0 or year <= 0:
        return 0.0
    denom = (1.0 - neutral) if percentile >= neutral else neutral
    if denom <= 1e-12:
        return 0.0
    deviation = max(-1.0, min(1.0, (percentile - neutral) / denom))
    sensitivity = _interpolate_sensitivity(
        adjustment_cfg.get("horizon_sensitivity", {}) or {}, year
    )
    total_effect = -full * deviation * sensitivity
    if total_effect <= -0.95:
        total_effect = -0.95
    annual = (1.0 + total_effect) ** (1.0 / year) - 1.0
    cap = abs(float(adjustment_cfg.get("max_annual_adjustment", 0.06)))
    if annual > cap:
        annual = cap
    if annual < -cap:
        annual = -cap
    return annual


def _snapshot_percentile_info(
    codes: Sequence[str],
    evaluation: Mapping[str, Any],
) -> dict[str, Any] | None:
    indices = evaluation.get("indices") or {}
    available: list[dict[str, Any]] = []
    for code in codes:
        info = indices.get(code)
        if isinstance(info, Mapping) and info.get("has_data") and info.get("percentile") is not None:
            available.append(dict(info))
    if not available:
        return None
    pcts = [float(item["percentile"]) for item in available]
    avg = sum(pcts) / len(pcts)
    labels = []
    for item in available:
        labels.append(
            f"{item.get('index_name') or item.get('code')} {item.get('state_label')}({item.get('percentile'):.4f})"
        )
    as_of_values = sorted({str(item.get("as_of")) for item in available if item.get("as_of")})
    return {
        "percentile": round(avg, 6),
        "percentile_source": "snapshot",
        "status": "ok",
        "state_label": available[0].get("state_label") if len(available) == 1 else "综合",
        "as_of": as_of_values[-1] if as_of_values else evaluation.get("as_of"),
        "source": available[0].get("source") or evaluation.get("source"),
        "component_labels": labels,
    }


def _asset_percentile_for_mode(
    key: str,
    asset: Mapping[str, Any],
    *,
    mode: str,
    evaluation: Mapping[str, Any],
    mode_cfg: Mapping[str, Any],
    percentile_overrides: Mapping[str, float] | None,
) -> dict[str, Any]:
    adj_cfg = asset.get("valuation_adjustment") or {}
    enabled = bool(adj_cfg.get("enabled", False))
    included = bool(adj_cfg.get("included_in_mean_reversion", enabled))
    informational = bool(adj_cfg.get("informational_only", False)) or (
        enabled and not included
    )
    codes = list(adj_cfg.get("index_codes") or [])
    if not codes and adj_cfg.get("index_code"):
        codes = [str(adj_cfg["index_code"])]
    override_pct: float | None = None
    override_source: str | None = None
    if percentile_overrides:
        if key in percentile_overrides:
            override_pct = float(percentile_overrides[key])
            override_source = "override"
        else:
            for code in codes or []:
                if code in percentile_overrides:
                    override_pct = float(percentile_overrides[code])
                    override_source = "override"
                    break
    if override_pct is not None:
        if not math.isfinite(override_pct) or override_pct < 0 or override_pct > 1:
            raise ForecastError(f"估值分位覆盖必须在 [0,1]: {key}={override_pct}")
        return {
            "enabled": enabled,
            "included_in_mean_reversion": included,
            "informational_only": informational,
            "percentile": override_pct,
            "percentile_source": override_source,
            "status": "override",
            "state_label": "手动覆盖",
            "as_of": None,
            "source": "调用方 manual/mini override",
            "index_codes": codes,
        }
    policy = str(mode_cfg.get("percentile_policy", "snapshot"))
    if not enabled and not informational:
        return {
            "enabled": False,
            "included_in_mean_reversion": False,
            "informational_only": False,
            "percentile": None,
            "percentile_source": "not_applicable",
            "status": "not_applicable",
            "state_label": "不适用",
            "as_of": None,
            "source": str(adj_cfg.get("source") or "不适用"),
            "index_codes": [],
        }
    if not included:
        # 不纳入机械均值回归的资产（如美股 NDX/SP500）：无论估值情景模式，都只读取
        # 估值快照做信息展示与风险提示，不假设分位降至 25%，也不产生年化调整。
        snapshot = _snapshot_percentile_info(codes, evaluation)
        if snapshot is not None:
            return {
                "enabled": True,
                "included_in_mean_reversion": False,
                "informational_only": True,
                "index_codes": codes,
                **snapshot,
            }
        assumed = adj_cfg.get("assumed_percentile")
        if assumed is not None:
            return {
                "enabled": True,
                "included_in_mean_reversion": False,
                "informational_only": True,
                "percentile": float(assumed),
                "percentile_source": "assumption",
                "status": "ok",
                "state_label": "假设",
                "as_of": evaluation.get("as_of"),
                "source": str(adj_cfg.get("assumption_note") or "仅信息展示，不进入均值回归"),
                "index_codes": codes,
            }
        return {
            "enabled": True,
            "included_in_mean_reversion": False,
            "informational_only": True,
            "percentile": None,
            "percentile_source": "pending_data",
            "status": "pending_data",
            "state_label": "待数据",
            "as_of": evaluation.get("as_of"),
            "source": str(
                adj_cfg.get("assumption_note")
                or "无真实估值；仅信息展示，不进入机械均值回归"
            ),
            "index_codes": codes,
        }
    if policy == "fixed":
        pct = float(mode_cfg.get("percentile_override"))
        return {
            "enabled": True,
            "included_in_mean_reversion": True,
            "informational_only": False,
            "percentile": pct,
            "percentile_source": "hypothesis",
            "status": "ok",
            "state_label": "假设情景",
            "as_of": evaluation.get("as_of"),
            "source": str(mode_cfg.get("label") or "假设情景（非预测）"),
            "index_codes": codes,
        }
    snapshot = _snapshot_percentile_info(codes, evaluation)
    if policy == "snapshot" and snapshot is not None:
        return {
            "enabled": True,
            "included_in_mean_reversion": True,
            "informational_only": False,
            "index_codes": codes,
            **snapshot,
        }
    assumed = adj_cfg.get("assumed_percentile")
    if assumed is not None and policy in ("snapshot", "none"):
        return {
            "enabled": True,
            "included_in_mean_reversion": True,
            "informational_only": False,
            "percentile": float(assumed),
            "percentile_source": "assumption",
            "status": "ok",
            "state_label": "假设",
            "as_of": evaluation.get("as_of"),
            "source": str(adj_cfg.get("assumption_note") or "假设中性/高估条款"),
            "index_codes": codes,
        }
    return {
        "enabled": True,
        "included_in_mean_reversion": True,
        "informational_only": False,
        "percentile": None,
        "percentile_source": "pending_data",
        "status": "pending_data",
        "state_label": "待数据",
        "as_of": evaluation.get("as_of"),
        "source": str(adj_cfg.get("assumption_note") or "无真实估值，按中性不调整"),
        "index_codes": codes,
    }


def compute_portfolio_valuation_adjustments(
    allocation: Mapping[str, float],
    assumptions: Mapping[str, Any],
    years: Sequence[int],
    *,
    mode: str,
    evaluation: Mapping[str, Any],
    percentile_overrides: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    val_scenarios = assumptions.get("valuation_scenarios") or {}
    modes = val_scenarios.get("modes") or DEFAULT_VALUATION_MODES
    if mode not in modes:
        if mode in ("none", "no", "off"):
            mode = "base"
        else:
            raise ForecastError(
                f"未知估值情景模式: {mode!r}（支持 {tuple(modes.keys()) + ('none',)}）"
            )
    mode_cfg = modes.get(mode) or {}
    assets = assumptions["assets"]
    resolved_mode = "base" if mode in ("none",) else mode
    mode_cfg = modes.get(resolved_mode) or mode_cfg
    asset_details: dict[str, Any] = {}
    portfolio_by_year: dict[str, float] = {str(year): 0.0 for year in years}
    included_map: dict[str, bool] = {}
    for key in allocation:
        asset = assets[key]
        adj_cfg = dict(asset.get("valuation_adjustment") or {})
        included = bool(adj_cfg.get("included_in_mean_reversion", adj_cfg.get("enabled", False)))
        included_map[key] = included
        percentile_info = _asset_percentile_for_mode(
            key,
            asset,
            mode=resolved_mode,
            evaluation=evaluation,
            mode_cfg=mode_cfg,
            percentile_overrides=percentile_overrides,
        )
        applied = (
            bool(mode_cfg.get("percentile_policy") != "none")
            and bool(adj_cfg.get("enabled", False))
            and included
        )
        informational_only = bool(adj_cfg.get("informational_only", False)) or (
            bool(adj_cfg.get("enabled", False)) and not included
        )
        percentile = percentile_info.get("percentile")
        adjustments: dict[str, float] = {}
        stress_test: dict[str, float] = {}
        for year in years:
            if (
                applied
                and adj_cfg.get("enabled", False)
                and included
                and percentile is not None
            ):
                value = valuation_annual_adjustment(float(percentile), adj_cfg, int(year))
            else:
                value = 0.0
            adjustments[str(year)] = round(value, 8)
            portfolio_by_year[str(year)] = portfolio_by_year.get(str(year), 0.0) + float(
                allocation[key]
            ) * value
            if informational_only and percentile is not None:
                stress_test[str(year)] = round(
                    valuation_annual_adjustment(float(percentile), adj_cfg, int(year)), 8
                )
        detail = {
            "display_name": str(asset.get("display_name", key)),
            "weight": round(float(allocation[key]), 8),
            "enabled": bool(adj_cfg.get("enabled", False)),
            "included_in_mean_reversion": included,
            "informational_only": informational_only,
            "applied": applied,
            "index_codes": list(percentile_info.get("index_codes") or []),
            "percentile": percentile,
            "percentile_source": percentile_info.get("percentile_source"),
            "status": percentile_info.get("status"),
            "state_label": percentile_info.get("state_label"),
            "as_of": percentile_info.get("as_of"),
            "source": percentile_info.get("source"),
            "component_labels": list(percentile_info.get("component_labels") or []),
            "neutral_percentile": float(adj_cfg.get("neutral_percentile", 0.5)),
            "full_reversion_impact": float(adj_cfg.get("full_reversion_impact", 0.0)),
            "horizon_sensitivity": dict(adj_cfg.get("horizon_sensitivity") or {}),
            "max_annual_adjustment": float(adj_cfg.get("max_annual_adjustment", 0.0)),
            "formula": str(adj_cfg.get("formula") or ""),
            "assumption_note": str(adj_cfg.get("assumption_note") or ""),
            "not_included_reason": str(adj_cfg.get("not_included_reason") or ""),
            "adjustment_by_year": adjustments,
            "hypothetical_stress_test_by_year_if_included": stress_test,
            "recommendation": (
                "红利估值处于高估：新增资金可分批/降低追高比例，等待估值回归；不擅自改 5 套模型目标权重"
                if key in ("红利指数", "红利低波")
                and applied
                and percentile is not None
                and float(percentile) >= float(adj_cfg.get("neutral_percentile", 0.5))
                else ""
            ),
        }
        asset_details[key] = detail
    included_assets = [key for key, flag in included_map.items() if flag]
    excluded_assets = [key for key, flag in included_map.items() if not flag]
    return {
        "mode": resolved_mode,
        "label": str(mode_cfg.get("label") or resolved_mode),
        "percentile_policy": mode_cfg.get("percentile_policy"),
        "snapshot_as_of": evaluation.get("as_of"),
        "snapshot_source": evaluation.get("source"),
        "snapshot_fetched_at": evaluation.get("fetched_at"),
        "formula": (
            "总效果_h = -full_reversion_impact × clamp((percentile - neutral_percentile)/denom, -1, 1) × horizon_sensitivity[h]；"
            "年化调整_h = (1 + 总效果_h)^(1/h) - 1，并截断到 ±max_annual_adjustment；"
            "高估为负拖累、低估为正增益；仅对 included_in_mean_reversion=true 的资产（红利/创业板/科创50）应用"
        ),
        "assets": asset_details,
        "included_in_mean_reversion": included_map,
        "included_assets": included_assets,
        "excluded_assets": excluded_assets,
        "portfolio_adjustment_by_year": {
            year: round(value, 8) for year, value in portfolio_by_year.items()
        },
        "note": (
            "估值分位来自真实数据（valuation_snapshot.json，当前蛋卷基金指数估值 API）；"
            "仅红利（000015/000922/H30269）、创业板指（399006）与科创50（000688）纳入机械估值均值回归调整；"
            "美股纳斯达克100（NDX）与标普500（SP500）不纳入均值回归（included_in_mean_reversion=false）："
            "美股长期盈利增长与估值中枢可能漂移、历史分位样本窗口较短，机械均值回归会系统性偏离，"
            "因此其前瞻预期收益只用 building-block 基础假设，base/mean_reversion/undervalued 三情景下保持一致；"
            "美股 PE/分位仅作信息展示与风险提示，压力测试数值不进入主分布；"
            "无真实估值/not_applicable 的资产按中性或透明长期假设处理并明确标注；所有数字为模型推演不是预测。"
        ),
    }

def build_forecast(
    model_id: str | None = None,
    *,
    allocation: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
    assumptions: Mapping[str, Any] | None = None,
    assumptions_path: str | Path | None = None,
    overrides: Sequence[str] | None = None,
    nav_path: str | Path | None = None,
    metadata_path: str | Path | None = None,
    nav_data: Mapping[str, NavSeries] | None = None,
    metadata: Mapping[str, Mapping[str, str]] | None = None,
    fund_categories: Mapping[str, str] | None = None,
    historical: bool = True,
    years: Sequence[int] | int | None = None,
    runs: int | None = None,
    seed: int | None = None,
    targets: Sequence[float] | None = None,
    library: Mapping[str, Any] | None = None,
    min_observations: int = 40,
    valuation_mode: str | None = None,
    valuation_snapshot: str | Path | Mapping[str, Any] | None = None,
    valuation_config: str | Path | Mapping[str, Any] | None = None,
    valuation_percentile_overrides: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """构建单个模型/组合的前瞻预测结果（默认对红利/创业板/科创50叠加估值均值回归，美股不纳入）。"""
    if assumptions is None:
        assumptions_data = load_forward_assumptions(assumptions_path)
    else:
        assumptions_data = copy.deepcopy(dict(assumptions))
        validate_forward_assumptions(assumptions_data)
    if overrides:
        assumptions_data = apply_assumption_overrides(assumptions_data, overrides)

    simulation_cfg = assumptions_data.get("simulation", {})
    dof = float(simulation_cfg.get("degrees_of_freedom", 5))
    steps_per_year = int(simulation_cfg.get("steps_per_year", 12))

    if years is None:
        effective_years: Sequence[int] = assumptions_data.get("default_years", [1, 3, 5, 10])
    elif isinstance(years, int):
        effective_years = [years]
    else:
        effective_years = list(years)
    effective_runs = assumptions_data.get("default_runs", 4000) if runs is None else runs
    effective_seed = assumptions_data.get("default_seed", 42) if seed is None else seed
    requested_targets = list(targets) if targets is not None else []
    default_targets = list(assumptions_data.get("default_targets", [0.06, 0.08, 0.10]))
    all_targets = requested_targets + [
        value for value in default_targets if not any(abs(value - existing) < 1e-9 for existing in requested_targets)
    ]
    year_list, run_count, seed_value, target_list = _validate_runs_and_years(
        effective_years, effective_runs, effective_seed, all_targets
    )

    model_dict: dict[str, Any] | None = None
    if model_id is not None:
        library_data = library if library is not None else load_model_library()
        model_dict = get_model(model_id, library_data)
    if allocation is None:
        if model_id is None:
            raise ForecastError("必须提供 model_id 或 allocation 之一")
        raw_allocation = allocation_from_model(model_id, library if library is not None else load_model_library())
    else:
        raw_allocation = allocation
    normalized = normalize_allocation(raw_allocation, assumptions_data)
    requested_allocation: dict[str, float] | None = None
    if model_dict is not None:
        raw_requested = model_dict.get("sub_allocation") or model_dict.get("index_category_weights")
        if raw_requested:
            try:
                requested_allocation = normalize_allocation(raw_requested, assumptions_data)
            except ForecastError:
                requested_allocation = None
    keys = list(normalized.keys())

    # 历史 NAV 估计波动率与相关性
    returns_by_key: dict[str, dict[date, float]] = {}
    annualization = 252
    metadata_map: dict[str, Mapping[str, str]] | None = metadata
    resolved_nav_path: Path | None = None
    resolved_metadata_path: Path | None = None
    historical_used = False
    if historical:
        if nav_data is not None:
            effective_nav = nav_data
        else:
            if nav_path is not None:
                resolved_nav_path = _resolve_path(nav_path)
                if resolved_nav_path is None or not resolved_nav_path.exists():
                    raise ForecastError(f"找不到 NAV 数据文件: {nav_path}")
            else:
                resolved_nav_path = _resolve_path(None, DEFAULT_NAV_PATH)
            if resolved_nav_path is not None and resolved_nav_path.exists():
                try:
                    effective_nav = load_nav_csv(resolved_nav_path)
                except ValueError as exc:
                    raise ForecastError(f"读取 NAV 数据失败: {exc}") from exc
            else:
                effective_nav = None
        if effective_nav is not None:
            if metadata_map is None and fund_categories is None and metadata_path is not None:
                resolved_metadata_path = _resolve_path(metadata_path)
                if resolved_metadata_path is None or not resolved_metadata_path.exists():
                    raise ForecastError(f"找不到基金元数据文件: {metadata_path}")
                metadata_map = _metadata_map(resolved_metadata_path)
            elif metadata_map is None and fund_categories is None:
                resolved_metadata_path = _resolve_path(None, DEFAULT_METADATA_PATH)
                if resolved_metadata_path is not None and resolved_metadata_path.exists():
                    metadata_map = _metadata_map(resolved_metadata_path)
            if metadata_map is not None or fund_categories is not None:
                returns_by_key, annualization = load_historical_asset_returns(
                    effective_nav,
                    keys,
                    metadata=metadata_map,
                    fund_categories=fund_categories,
                )
                historical_used = bool(returns_by_key)

    covariance, covariance_sources = estimate_covariance(
        keys,
        assumptions_data,
        returns_by_key=returns_by_key,
        annualization=annualization,
        min_observations=min_observations,
    )
    historical_used = any(
        isinstance(item, Mapping) and item.get("volatility_source") == "historical"
        for key, item in covariance_sources.items()
        if not str(key).startswith("_")
    ) or int((covariance_sources.get("_covariance_pairs") or {}).get("historical", 0)) > 0
    expected_vol = portfolio_volatility(normalized, keys, covariance)
    scenario_returns = portfolio_scenario_returns(normalized, assumptions_data)
    scenario_weights = {
        scenario: float(assumptions_data["scenario_weights"][scenario])
        for scenario in SCENARIOS
    }
    weighted_return = sum(
        scenario_weights[scenario] * scenario_returns[scenario] for scenario in SCENARIOS
    )

    # 估值/周期均值回归调整（默认 mean_reversion；可按模式切换 base/undervalued）
    valuation_cfg = assumptions_data.get("valuation_scenarios") or {}
    effective_valuation_mode = (
        valuation_mode
        if valuation_mode is not None
        else str(valuation_cfg.get("default_mode") or "mean_reversion")
    )
    valuation_eval = _load_valuation_evaluation(valuation_snapshot, valuation_config)
    valuation_data = compute_portfolio_valuation_adjustments(
        normalized,
        assumptions_data,
        year_list,
        mode=effective_valuation_mode,
        evaluation=valuation_eval,
        percentile_overrides=valuation_percentile_overrides,
    )
    portfolio_adj = valuation_data["portfolio_adjustment_by_year"]

    # 三情景分别按持有期模拟（同一 seed，便于对比；各期限使用含估值回归的期望年化）
    scenario_samples: dict[str, dict[int, dict[str, list[float]]]] = {}
    scenario_summaries: dict[str, dict[str, Any]] = {}
    weighted_expected_by_horizon: dict[str, float] = {}
    for year in year_list:
        weighted_value = 0.0
        for scenario in SCENARIOS:
            raw_ret = scenario_returns[scenario]
            adj_ret = raw_ret + float(portfolio_adj.get(str(year), 0.0))
            weighted_value += scenario_weights[scenario] * adj_ret
        weighted_expected_by_horizon[str(year)] = weighted_value
    for scenario in SCENARIOS:
        scenario_samples[scenario] = {}
        scenario_horizons: dict[str, Any] = {}
        scenario_expected_by_horizon: dict[str, float] = {}
        for year in year_list:
            adj_ret = scenario_returns[scenario] + float(portfolio_adj.get(str(year), 0.0))
            scenario_expected_by_horizon[str(year)] = adj_ret
            samples = simulate_scenario(
                adj_ret,
                expected_vol,
                years_list=[year],
                runs=run_count,
                seed=seed_value,
                degrees_of_freedom=dof,
                steps_per_year=steps_per_year,
            )
            scenario_samples[scenario][year] = samples[year]
            scenario_horizons[str(year)] = _summarize_horizon(
                samples[year]["cumulative"],
                samples[year]["max_drawdown"],
                years=year,
                targets=target_list,
            )
        scenario_summaries[scenario] = {
            "expected_return": scenario_returns[scenario],
            "expected_return_by_horizon": scenario_expected_by_horizon,
            "valuation_adjusted_expected_return_by_horizon": scenario_expected_by_horizon,
            "expected_volatility": expected_vol,
            "weight": scenario_weights[scenario],
            "horizons": scenario_horizons,
        }

    horizons: dict[str, Any] = {}
    for year in year_list:
        weight_groups = [
            (scenario_samples[scenario][year]["cumulative"], scenario_weights[scenario])
            for scenario in SCENARIOS
        ]
        mdd_groups = [
            (scenario_samples[scenario][year]["max_drawdown"], scenario_weights[scenario])
            for scenario in SCENARIOS
        ]
        horizons[str(year)] = _summarize_horizon(
            [],
            [],
            years=year,
            targets=target_list,
            weight_groups=weight_groups,
            weight_mdd_groups=mdd_groups,
            weighted_probability=True,
        )

    assets = assumptions_data["assets"]
    assumptions_summary = [
        {
            "key": key,
            "weight": normalized[key],
            "display_name": str(assets[key].get("display_name", key)),
            "asset_class": assets[key].get("asset_class"),
            "volatility": float(assets[key]["volatility"]),
            "scenario_returns": asset_scenario_returns(assets[key]),
            "expected_return_range": dict(assets[key].get("expected_return_range", {})),
            "building_blocks": copy.deepcopy(dict(assets[key].get("building_blocks", {}))),
            "source": assets[key].get("source"),
            "as_of": assets[key].get("as_of"),
            "notes": assets[key].get("notes"),
            "included_in_mean_reversion": bool(
                (assets[key].get("valuation_adjustment") or {}).get(
                    "included_in_mean_reversion",
                    (assets[key].get("valuation_adjustment") or {}).get("enabled", False),
                )
            ),
            "valuation_adjustment": copy.deepcopy(dict(assets[key].get("valuation_adjustment") or {})),
            "valuation_detail": copy.deepcopy(valuation_data["assets"].get(key, {})),
        }
        for key in keys
    ]

    scenario_values = list(scenario_returns.values())
    valuation_reversion_summary = {
        "mode": effective_valuation_mode,
        "included_in_mean_reversion": copy.deepcopy(
            valuation_data.get("included_in_mean_reversion", {})
        ),
        "included_assets": list(valuation_data.get("included_assets", [])),
        "excluded_assets": list(valuation_data.get("excluded_assets", [])),
        "note": str(valuation_data.get("note") or ""),
    }
    result: dict[str, Any] = {
        "model": (
            {
                "id": model_dict["id"],
                "name": model_dict["name"],
                "target_annual_return": model_dict.get("target_annual_return"),
                "risk_level": model_dict.get("risk_level"),
            }
            if model_dict is not None
            else {"id": None, "name": "自定义组合", "target_annual_return": None, "risk_level": None}
        ),
        "allocation": normalized,
        "requested_allocation": requested_allocation,
        "valuation_conditions": list((model_dict or {}).get("valuation_conditions") or []),
        "conditional_display": list((model_dict or {}).get("conditional_display") or []),
        "valuation_meta": (model_dict or {}).get("valuation_meta"),
        "as_of": assumptions_data.get("as_of"),
        "view": assumptions_data.get("view"),
        "years": year_list,
        "runs": run_count,
        "seed": seed_value,
        "targets": target_list,
        "method": {
            "description": (
                "前瞻收益采用股息率+盈利增长+估值变化 / YTM / 实际收益+通胀的透明 building blocks；"
                "仅对红利/创业板/科创50叠加资产级估值分位均值回归调整（真实 PE/PB 综合分位按期限敏感度向 50% 中位回归，"
                "高估为负拖累、低估为正增益）；美股纳斯达克100（NDX）与标普500（SP500）不纳入机械估值均值回归"
                "（included_in_mean_reversion=false），仅用 building-block 基础假设、PE/分位仅作展示与风险提示，"
                "三情景预期收益一致；黄金无 PE 采用透明长期名义年化假设；"
                "默认使用 10 年真实 NAV（2016-01~2026-12，各基金从实际可得日起）估计波动率与相关性（不足时用假设）；"
                "月度步长的 Student-t 肥尾蒙特卡洛模拟；主分布按 bear/base/bull 情景权重混合。"
            ),
            "distribution": simulation_cfg.get("distribution", "student_t"),
            "degrees_of_freedom": dof,
            "steps_per_year": steps_per_year,
            "scenario_weighted": True,
            "historical_nav_used": historical_used,
            "historical_nav_path": str(resolved_nav_path) if resolved_nav_path else None,
            "historical_metadata_path": (
                str(resolved_metadata_path) if resolved_metadata_path else None
            ),
            "annualization_factor": annualization,
            "min_observations": min_observations,
            "historical_nav_window": (
                "10 年（data/fund_universe_nav_10y.csv，约 2016-01 至 2026-12，各基金从成立/可得日起）"
                if resolved_nav_path is not None and resolved_nav_path.name == "fund_universe_nav_10y.csv"
                else (
                    "5 年（data/fund_universe_nav.csv，2022-01 至 2026-12）"
                    if resolved_nav_path is not None
                    else "未使用历史 NAV"
                )
            ),
            "valuation_mode": effective_valuation_mode,
            "valuation_adjustment_applied": any(
                float(v) != 0.0 for v in valuation_data["portfolio_adjustment_by_year"].values()
            ),
            "valuation_included_assets": list(valuation_data.get("included_assets", [])),
            "valuation_excluded_assets": list(valuation_data.get("excluded_assets", [])),
            "valuation_included_in_mean_reversion": copy.deepcopy(
                valuation_data.get("included_in_mean_reversion", {})
            ),
            "valuation_snapshot_as_of": valuation_eval.get("as_of"),
        },
        "expected_annual_return": weighted_return,
        "expected_annual_return_by_horizon": weighted_expected_by_horizon,
        "valuation_mode": effective_valuation_mode,
        "valuation_adjustment": valuation_data,
        "valuation_reversion": valuation_reversion_summary,
        "valuation_scenarios_config": copy.deepcopy(dict(valuation_cfg)),
        "expected_annual_return_range": {
            "min": min(scenario_values),
            "max": max(scenario_values),
            "bear": scenario_returns["bear"],
            "base": scenario_returns["base"],
            "bull": scenario_returns["bull"],
        },
        "expected_volatility": expected_vol,
        "volatility_sources": covariance_sources,
        "scenario_weights": scenario_weights,
        "horizons": horizons,
        "scenarios": scenario_summaries,
        "assumptions_summary": assumptions_summary,
        "assumptions_meta": {
            "as_of": assumptions_data.get("as_of"),
            "methodology": assumptions_data.get("methodology"),
            "risk_notes": list(assumptions_data.get("risk_notes", [])),
            "scenario_definitions": dict(assumptions_data.get("scenario_definitions", {})),
            "valuation_reversion": copy.deepcopy(valuation_reversion_summary),
        },
        "disclaimer": f"{assumptions_data.get('disclaimer', '')} {DISCLAIMER}".strip(),
    }
    return result


# ---------------------------------------------------------------------------
# 目标规划 plan
# ---------------------------------------------------------------------------


def required_monthly_contribution(
    goal: float,
    years: int,
    annual_return: float,
    *,
    initial: float = 0.0,
    steps_per_year: int = 12,
) -> float:
    """给定年化收益假设，反推达到目标金额所需每月定投（月末投入）。"""
    if goal <= 0:
        raise ForecastError("目标金额必须为正数")
    if years <= 0:
        raise ForecastError("投资期限必须为正整数")
    if initial < 0:
        raise ForecastError("初始资金不能为负数")
    if annual_return <= -1:
        raise ForecastError("年化收益假设必须大于 -100%")
    n = years * steps_per_year
    monthly_rate = (1.0 + annual_return) ** (1.0 / steps_per_year) - 1.0
    if abs(monthly_rate) < 1e-12:
        annuity_factor = float(n)
    else:
        annuity_factor = ((1.0 + monthly_rate) ** n - 1.0) / monthly_rate
    future_initial = initial * (1.0 + monthly_rate) ** n
    need = max(0.0, goal - future_initial)
    if annuity_factor <= 0:
        return 0.0
    return need / annuity_factor


def _simulate_goal_scenario(
    expected_return: float,
    volatility: float,
    *,
    goal: float,
    years: int,
    monthly: float,
    initial: float,
    runs: int,
    seed: int,
    degrees_of_freedom: float = 5.0,
    steps_per_year: int = 12,
) -> tuple[float, list[float]]:
    rng = random.Random(seed)
    total_steps = years * steps_per_year
    monthly_mu = (
        (1.0 + expected_return) ** (1.0 / steps_per_year) - 1.0
        if expected_return > -0.999999
        else expected_return / steps_per_year
    )
    monthly_sigma = volatility / math.sqrt(steps_per_year)
    scale = (
        math.sqrt((degrees_of_freedom - 2.0) / degrees_of_freedom)
        if degrees_of_freedom > 2.0
        else 1.0
    )
    terminal: list[float] = []
    success = 0
    for _ in range(runs):
        wealth = initial
        for _step in range(total_steps):
            z = rng.gauss(0.0, 1.0)
            chi2 = rng.gammavariate(degrees_of_freedom / 2.0, 2.0)
            t_value = z / math.sqrt(chi2 / degrees_of_freedom) * scale
            monthly_return = monthly_mu + monthly_sigma * t_value
            if monthly_return < -0.95:
                monthly_return = -0.95
            wealth = wealth * (1.0 + monthly_return) + monthly
        terminal.append(wealth)
        if wealth >= goal - 1e-9:
            success += 1
    return success / runs, terminal


def build_plan(
    *,
    model_id: str | None = None,
    allocation: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
    goal: float,
    years: int,
    monthly: float | None = None,
    initial: float = 0.0,
    target_annual_return: float | None = None,
    assumptions: Mapping[str, Any] | None = None,
    assumptions_path: str | Path | None = None,
    overrides: Sequence[str] | None = None,
    nav_path: str | Path | None = None,
    metadata_path: str | Path | None = None,
    nav_data: Mapping[str, NavSeries] | None = None,
    metadata: Mapping[str, Mapping[str, str]] | None = None,
    fund_categories: Mapping[str, str] | None = None,
    historical: bool = True,
    runs: int | None = None,
    seed: int | None = None,
    library: Mapping[str, Any] | None = None,
    min_observations: int = 40,
) -> dict[str, Any]:
    """目标规划：反推所需月定投，并估算给定月定投下的达标概率。"""
    goal_num = _require_number(goal, "目标金额")
    if goal_num <= 0:
        raise ForecastError("目标金额必须为正数")
    if isinstance(years, bool) or not isinstance(years, int) or years <= 0:
        raise ForecastError("投资期限必须为正整数")
    initial_num = _require_number(initial, "初始资金")
    if initial_num < 0:
        raise ForecastError("初始资金不能为负数")
    if monthly is not None:
        monthly_num: float | None = _require_number(monthly, "每月定投")
        if monthly_num < 0:
            raise ForecastError("每月定投不能为负数")
    else:
        monthly_num = None
    if target_annual_return is not None:
        target_return = _require_number(target_annual_return, "目标年化收益")
        if target_return <= -1 or target_return >= 1:
            raise ForecastError("目标年化收益必须在 (-1,1) 区间（小数）")

    forecast = build_forecast(
        model_id=model_id,
        allocation=allocation,
        assumptions=assumptions,
        assumptions_path=assumptions_path,
        overrides=overrides,
        nav_path=nav_path,
        metadata_path=metadata_path,
        nav_data=nav_data,
        metadata=metadata,
        fund_categories=fund_categories,
        historical=historical,
        years=[years],
        runs=runs,
        seed=seed,
        targets=[0.06, 0.10],
        library=library,
        min_observations=min_observations,
    )
    run_count = forecast["runs"]
    seed_value = forecast["seed"]
    dof = forecast["method"]["degrees_of_freedom"]
    steps_per_year = forecast["method"]["steps_per_year"]
    scenario_returns = {
        scenario: float(forecast["scenarios"][scenario]["expected_return"])
        for scenario in SCENARIOS
    }
    scenario_weights = {scenario: float(forecast["scenario_weights"][scenario]) for scenario in SCENARIOS}
    weighted_return = float(forecast["expected_annual_return"])
    central_return = (
        float(target_annual_return) if target_annual_return is not None else weighted_return
    )
    required = {
        scenario: required_monthly_contribution(
            goal_num,
            years,
            target_annual_return if target_annual_return is not None else return_value,
            initial=initial_num,
            steps_per_year=steps_per_year,
        )
        for scenario, return_value in scenario_returns.items()
    }
    required["weighted"] = required_monthly_contribution(
        goal_num, years, central_return, initial=initial_num, steps_per_year=steps_per_year
    )
    effective_monthly = monthly_num if monthly_num is not None else required["weighted"]

    scenario_probabilities: dict[str, float] = {}
    scenario_terminal: dict[str, list[float]] = {}
    for scenario in SCENARIOS:
        probability, terminal = _simulate_goal_scenario(
            scenario_returns[scenario],
            float(forecast["expected_volatility"]),
            goal=goal_num,
            years=years,
            monthly=effective_monthly,
            initial=initial_num,
            runs=run_count,
            seed=seed_value,
            degrees_of_freedom=dof,
            steps_per_year=steps_per_year,
        )
        scenario_probabilities[scenario] = probability
        scenario_terminal[scenario] = terminal

    success_probability = sum(
        scenario_weights[scenario] * scenario_probabilities[scenario]
        for scenario in SCENARIOS
    )
    terminal_groups = [
        (scenario_terminal[scenario], scenario_weights[scenario]) for scenario in SCENARIOS
    ]
    terminal_quantiles = {
        f"p{int(round(prob * 100))}": _weighted_quantile(terminal_groups, prob)
        for prob in (0.05, 0.25, 0.5, 0.75, 0.95)
    }
    median_terminal = terminal_quantiles["p50"]
    annual_return_label = f"{central_return * 100:.2f}%"

    advice: list[str] = []
    if monthly_num is None:
        advice.append(
            f"按中枢年化假设 {annual_return_label}，在 {years} 年内达到 {goal_num:,.0f} 元，"
            f"每月约需定投 {required['weighted']:,.0f} 元（未计税费、通胀与申赎费用）。"
        )
    else:
        gap = monthly_num - required["weighted"]
        if gap >= 0:
            advice.append(
                f"当前每月定投 {monthly_num:,.0f} 元，高于中枢假设所需 {required['weighted']:,.0f} 元，"
                "继续坚持并定期再平衡。"
            )
        else:
            advice.append(
                f"当前每月定投 {monthly_num:,.0f} 元，低于中枢假设所需 {required['weighted']:,.0f} 元，"
                f"每月缺口约 {-gap:,.0f} 元；可提高定投、延长期限或降低目标金额。"
            )
    if success_probability >= 0.8:
        advice.append(
            f"在给定定投与假设下，达到目标的概率约 {success_probability * 100:.1f}%，"
            "概率较高但并非保证，仍需关注回撤与现金流。"
        )
    elif success_probability >= 0.5:
        advice.append(
            f"达到目标的概率约 {success_probability * 100:.1f}%，处于中等水平；"
            "建议保留安全边际或适当提高定投。"
        )
    else:
        advice.append(
            f"达到目标的概率约 {success_probability * 100:.1f}%，偏低；"
            "建议提高每月定投、延长期限、降低目标或选择更稳健的配置。"
        )
    advice.append(
        f"保守情景（年化 {scenario_returns['bear'] * 100:.2f}%）下所需月定投约 "
        f"{required['bear']:,.0f} 元，建议以该水平评估自身承受能力。"
    )
    warnings = [
        "收益假设具有高度不确定性，实际收益可能显著低于假设甚至为负。",
        "历史波动率/相关性在危机中可能突变，模型无法预测黑天鹅、政策突变、汇率与地缘风险。",
        "每月定投未考虑税费、申赎费用、跟踪误差与现金拖累；通胀会侵蚀未来购买力。",
        "概率推演不是预测或承诺，不构成投资建议。",
    ]
    result = {
        "model": forecast["model"],
        "allocation": forecast["allocation"],
        "goal": goal_num,
        "initial": initial_num,
        "years": years,
        "monthly": monthly_num,
        "effective_monthly": effective_monthly,
        "monthly_provided": monthly_num is not None,
        "target_annual_return_used": central_return,
        "assumption_returns": {
            "weighted": weighted_return,
            **scenario_returns,
        },
        "required_monthly": required,
        "success_probability": success_probability,
        "scenario_success_probability": scenario_probabilities,
        "projected_terminal_wealth": terminal_quantiles,
        "median_gap_to_goal": median_terminal - goal_num,
        "runs": run_count,
        "seed": seed_value,
        "advice": advice,
        "warnings": warnings,
        "disclaimer": forecast["disclaimer"],
        "as_of": forecast["as_of"],
    }
    return result


# ---------------------------------------------------------------------------
# CLI 文本格式化与 argparse
# ---------------------------------------------------------------------------


def _fmt_pct(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


def _fmt_num(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


def format_forecast(result: Mapping[str, Any]) -> str:
    model = result.get("model", {})
    lines: list[str] = []
    label = f"{model.get('id')} · {model.get('name')}" if model.get("id") else str(model.get("name"))
    lines.append(f"=== 前瞻预测 / 情景概率：{label} ===")
    lines.append(
        f"假设视角: {result.get('as_of')} | 模拟次数: {result.get('runs')} | seed: {result.get('seed')} | "
        f"方法: Student-t 肥尾蒙特卡洛（月度步长，三情景加权）"
    )
    lines.append("")
    alloc = result.get("allocation", {})
    lines.append("[配置权重]")
    for key, weight in alloc.items():
        lines.append(f"  - {key}: {_fmt_pct(weight)}")
    for cond_line in result.get("conditional_display") or []:
        lines.append(f"  条件仓位: {cond_line}")
    lines.append("")
    er = result.get("expected_annual_return_range", {})
    lines.append("[前瞻收益与波动]")
    lines.append(
        f"  预期年化（情景加权）: {_fmt_pct(result.get('expected_annual_return', 0), 2)} | "
        f"情景区间: {_fmt_pct(er.get('min', 0), 2)} ~ {_fmt_pct(er.get('max', 0), 2)}"
    )
    lines.append(
        f"  bear/base/bull: {_fmt_pct(er.get('bear', 0), 2)} / "
        f"{_fmt_pct(er.get('base', 0), 2)} / {_fmt_pct(er.get('bull', 0), 2)} | "
        f"预期波动: {_fmt_pct(result.get('expected_volatility', 0), 2)}"
    )
    hist_used = result.get("method", {}).get("historical_nav_used")
    lines.append(
        f"  历史 NAV 波动/相关性估计: {'已使用' if hist_used else '未使用（全部假设）'}"
        f"（窗口: {result.get('method', {}).get('historical_nav_window', '-')}）"
    )
    val_adj = result.get("valuation_adjustment") or {}
    lines.append(
        f"  估值均值回归调整模式: {val_adj.get('mode', '-')}（{val_adj.get('label', '-')}）"
    )
    port_adj = val_adj.get("portfolio_adjustment_by_year") or {}
    lines.append(
        "  组合估值分位年化调整: " + " | ".join(
            f"{year}年 {_fmt_pct(float(value), 2)}" for year, value in port_adj.items()
        )
    )
    for key, detail in (val_adj.get("assets") or {}).items():
        if detail.get("applied") and detail.get("percentile") is not None:
            lines.append(
                f"    - {key}: 真实/时点分位 {_fmt_pct(float(detail['percentile']), 1)}"
                f"（{detail.get('state_label')}，来源 {detail.get('percentile_source')}，as_of {detail.get('as_of')}），"
                f"10年年化调整 {_fmt_pct(float((detail.get('adjustment_by_year') or {}).get('10', 0.0)), 2)}"
            )
        elif detail.get("informational_only") and detail.get("percentile") is not None:
            lines.append(
                f"    - {key}: 当前分位 {_fmt_pct(float(detail['percentile']), 1)}"
                f"（{detail.get('state_label')}，as_of {detail.get('as_of')}）；"
                "included_in_mean_reversion=false，仅信息展示/风险提示，不进入机械均值回归与三情景"
            )
    if val_adj.get("excluded_assets"):
        lines.append(
            "  说明：美股 NDX/SP500 不纳入机械估值均值回归（included_in_mean_reversion=false），"
            "三情景下其预期收益一致；仅红利/创业板/科创50 按估值分位调整。"
        )
    lines.append("")

    targets = result.get("targets", [])
    target_labels = [_target_key(float(t)) for t in targets]
    lines.append("[持有期收益分布（年化与累计，主分布=三情景加权，含估值均值回归调整；美股不纳入）]")
    for year_text, horizon in result.get("horizons", {}).items():
        ann = horizon.get("annualized_return", {})
        cum = horizon.get("cumulative_return", {})
        lines.append(
            f"  持有 {year_text} 年: 年化 p5 {_fmt_pct(ann.get('p5', 0))} | p25 {_fmt_pct(ann.get('p25', 0))} | "
            f"中位 {_fmt_pct(ann.get('p50', 0))} | p75 {_fmt_pct(ann.get('p75', 0))} | p95 {_fmt_pct(ann.get('p95', 0))}"
        )
        lines.append(
            f"           累计 p5 {_fmt_pct(cum.get('p5', 0))} | 中位 {_fmt_pct(cum.get('p50', 0))} | "
            f"p95 {_fmt_pct(cum.get('p95', 0))}"
        )
        probs = horizon.get("target_probabilities", {})
        prob_text = " | ".join(
            f"P(年化≥{label})={_fmt_pct(probs.get(label, 0), 1)}" for label in target_labels
        )
        lines.append(
            f"           达成目标概率: {prob_text} | 亏损概率: "
            f"{_fmt_pct(horizon.get('loss_probability', 0), 1)}"
        )
        mdd = horizon.get("max_drawdown", {})
        lines.append(
            f"           最大回撤分位: p5 {_fmt_pct(mdd.get('p5', 0))} | p50 {_fmt_pct(mdd.get('p50', 0))} | "
            f"p95 {_fmt_pct(mdd.get('p95', 0))}"
        )
    lines.append("")

    primary_year = str(max(result.get("years", [1])))
    lines.append(f"[bull / base / bear 三情景（持有 {primary_year} 年）]")
    for scenario, name in (("bull", "乐观"), ("base", "基准"), ("bear", "保守")):
        item = result.get("scenarios", {}).get(scenario, {})
        horizon = item.get("horizons", {}).get(primary_year, {})
        ann = horizon.get("annualized_return", {})
        cum = horizon.get("cumulative_return", {})
        probs = horizon.get("target_probabilities", {})
        prob_text = " | ".join(
            f"P(≥{label})={_fmt_pct(probs.get(label, 0), 1)}" for label in target_labels
        )
        lines.append(
            f"  {scenario:4s}({name}) 权重 {_fmt_pct(item.get('weight', 0), 0)}: 预期年化 "
            f"{_fmt_pct(item.get('expected_return', 0), 2)} | 年化中位 {_fmt_pct(ann.get('p50', 0))} | "
            f"累计中位 {_fmt_pct(cum.get('p50', 0))} | {prob_text} | 亏损概率 "
            f"{_fmt_pct(horizon.get('loss_probability', 0), 1)}"
        )
    lines.append("")
    lines.append("[关键假设（节选）]")
    for item in result.get("assumptions_summary", []):
        rng = item.get("expected_return_range", {})
        lines.append(
            f"  - {item.get('key')} {_fmt_pct(item.get('weight', 0))}: 基准 "
            f"{_fmt_pct(item.get('scenario_returns', {}).get('base', 0), 2)}，区间 "
            f"{_fmt_pct(rng.get('min', 0), 2)}~{_fmt_pct(rng.get('max', 0), 2)}，"
            f"波动假设 {_fmt_pct(item.get('volatility', 0), 1)}；{item.get('source')}"
        )
    lines.append("")
    lines.append(
        "说明：10 年预测对估值/盈利/利率/汇率假设高度敏感，不是承诺；"
        "历史 2022–2026 红利与美股顺风窗口可能带来短窗口偏差，不能线性外推。"
    )
    lines.append(f"免责声明: {result.get('disclaimer', DISCLAIMER)}")
    return "\n".join(lines)


def format_forecast_all(payload: Mapping[str, Any]) -> str:
    results = payload.get("results", [])
    lines: list[str] = ["=== 前瞻预测对比：全部模型组合 ==="]
    if not results:
        lines.append("（无结果）")
        return "\n".join(lines)
    lines.append(
        f"假设视角: {results[0].get('as_of')} | 模拟次数: {results[0].get('runs')} | seed: {results[0].get('seed')}"
    )
    years = results[0].get("years", [1, 3, 5])
    for year in years:
        year_key = str(year)
        lines.append("")
        lines.append(
            f"[持有 {year} 年] 模型 | 预期年化(bear~bull) | 波动 | 年化中位 | 年化p5~p95 | "
            "P(≥6%) | P(≥8%) | P(≥10%) | 亏损概率 | 回撤p50/p95"
        )
        for result in results:
            model = result.get("model", {})
            horizon = result.get("horizons", {}).get(year_key, {})
            er = result.get("expected_annual_return_range", {})
            ann = horizon.get("annualized_return", {})
            probs = horizon.get("target_probabilities", {})
            mdd = horizon.get("max_drawdown", {})
            lines.append(
                f"{str(model.get('id')):>4s} {str(model.get('name'))[:10]:<10s} | "
                f"{_fmt_pct(er.get('min', 0))}~{_fmt_pct(er.get('max', 0))} | "
                f"{_fmt_pct(result.get('expected_volatility', 0))} | "
                f"{_fmt_pct(ann.get('p50', 0))} | "
                f"{_fmt_pct(ann.get('p5', 0))}~{_fmt_pct(ann.get('p95', 0))} | "
                f"{_fmt_pct(probs.get('6%', 0), 1)} | {_fmt_pct(probs.get('8%', 0), 1)} | {_fmt_pct(probs.get('10%', 0), 1)} | "
                f"{_fmt_pct(horizon.get('loss_probability', 0), 1)} | "
                f"{_fmt_pct(mdd.get('p50', 0))}/{_fmt_pct(mdd.get('p95', 0))}"
            )
    lines.append("")
    lines.append(f"免责声明: {results[0].get('disclaimer', DISCLAIMER)}")
    return "\n".join(lines)


def format_plan(result: Mapping[str, Any]) -> str:
    model = result.get("model", {})
    label = f"{model.get('id')} · {model.get('name')}" if model.get("id") else str(model.get("name"))
    lines: list[str] = [f"=== 目标规划：{label} ==="]
    lines.append(
        f"目标金额: {result.get('goal', 0):,.0f} 元 | 期限: {result.get('years')} 年 | "
        f"初始资金: {result.get('initial', 0):,.0f} 元 | 目标年化假设(中枢): "
        f"{_fmt_pct(result.get('target_annual_return_used', 0), 2)}"
    )
    if result.get("monthly_provided"):
        lines.append(f"输入每月定投: {result.get('monthly', 0):,.0f} 元")
    else:
        lines.append("未输入每月定投，以下按中枢假设反推所需月定投并计算对应概率。")
    lines.append("")
    req = result.get("required_monthly", {})
    lines.append("[所需每月定投]")
    lines.append(
        f"  中枢/加权: {req.get('weighted', 0):,.0f} 元 | 保守(bear): {req.get('bear', 0):,.0f} 元 | "
        f"基准(base): {req.get('base', 0):,.0f} 元 | 乐观(bull): {req.get('bull', 0):,.0f} 元"
    )
    lines.append(
        f"  模拟采用每月定投: {result.get('effective_monthly', 0):,.0f} 元 | "
        f"达成目标概率: {_fmt_pct(result.get('success_probability', 0), 1)}"
    )
    scenario_probs = result.get("scenario_success_probability", {})
    lines.append(
        "  分情景达标概率: "
        + " | ".join(
            f"{name} {_fmt_pct(scenario_probs.get(scenario, 0), 1)}"
            for scenario, name in (("bear", "保守"), ("base", "基准"), ("bull", "乐观"))
        )
    )
    wealth = result.get("projected_terminal_wealth", {})
    lines.append("")
    lines.append("[期末资产概率区间]")
    lines.append(
        f"  p5 {wealth.get('p5', 0):,.0f} | p25 {wealth.get('p25', 0):,.0f} | "
        f"中位 {wealth.get('p50', 0):,.0f} | p75 {wealth.get('p75', 0):,.0f} | "
        f"p95 {wealth.get('p95', 0):,.0f} 元"
    )
    lines.append(f"  中位数相对目标差额: {result.get('median_gap_to_goal', 0):,.0f} 元")
    lines.append("")
    lines.append("[建议]")
    for item in result.get("advice", []):
        lines.append(f"  - {item}")
    lines.append("")
    lines.append("[风险提示]")
    for item in result.get("warnings", []):
        lines.append(f"  - {item}")
    lines.append("")
    lines.append(f"免责声明: {result.get('disclaimer', DISCLAIMER)}")
    return "\n".join(lines)


def _add_common_forecast_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--assumptions", default=None, help="前瞻假设 JSON 路径（可与默认文件深合并）"
    )
    parser.add_argument(
        "--override",
        action="append",
        default=[],
        metavar="PATH=VALUE",
        help="覆盖假设字段，可重复，如 assets.标普500.scenarios.base.expected_return=0.065",
    )
    parser.add_argument(
        "--nav", default=None, help="用于估计历史波动率/相关性的 NAV CSV，默认 data/fund_universe_nav.csv"
    )
    parser.add_argument(
        "--metadata", default=None, help="基金元数据 CSV，默认 data/fund_metadata.csv"
    )
    parser.add_argument("--no-historical", action="store_true", help="不使用历史 NAV，全部使用假设波动率/相关性")


def _parse_rate(raw: float, name: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise ForecastError(f"{name} 必须是有限数字")
    # 兼容 10 表示 10% 的写法；0.10 按小数处理
    if value > 1.0:
        if value >= 100:
            raise ForecastError(f"{name} 过大: {raw}")
        value = value / 100.0
    return value


def add_forecast_parser(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "forecast",
        help="前瞻预测：基于透明收益假设与蒙特卡洛的情景/概率推演",
        description="前瞻预测与情景分析：预测收益区间、目标达标概率、亏损/回撤分布与三情景结果（概率推演不是预测或承诺）",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", help="模型组合 id，如 10c")
    group.add_argument("--all", action="store_true", help="比较 6a/8a/10a/10c/10d")
    parser.add_argument(
        "--years",
        nargs="+",
        type=int,
        default=None,
        help="投资期限（年），可多个，如 --years 1 3 5 10；默认 1 3 5 10",
    )
    parser.add_argument("--target", type=float, default=None, help="目标年化，小数如 0.10（也兼容 10）")
    parser.add_argument("--runs", type=int, default=None, help="模拟次数，默认 4000（seed=42）")
    parser.add_argument("--seed", type=int, default=None, help="随机种子，默认 42")
    parser.add_argument(
        "--valuation-mode",
        default=None,
        choices=["base", "mean_reversion", "undervalued", "none"],
        help="估值情景模式：base 不额外叠加、mean_reversion 用真实分位回归（默认）、undervalued 假设分位 25%",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    _add_common_forecast_args(parser)


def handle_forecast_command(args: argparse.Namespace) -> int:
    try:
        target_values = None
        if args.target is not None:
            target_values = [_parse_rate(args.target, "target")]
        common = dict(
            assumptions_path=args.assumptions,
            overrides=args.override,
            nav_path=args.nav,
            metadata_path=args.metadata,
            historical=not args.no_historical,
            years=args.years,
            runs=args.runs,
            seed=args.seed,
            targets=target_values,
            valuation_mode=getattr(args, "valuation_mode", None),
        )
        if args.all:
            library = load_model_library()
            results = []
            for model in library["models"]:
                results.append(build_forecast(model_id=str(model["id"]), library=library, **common))
            payload = {
                "as_of": results[0]["as_of"] if results else None,
                "years": results[0]["years"] if results else [],
                "runs": results[0]["runs"] if results else None,
                "seed": results[0]["seed"] if results else None,
                "results": results,
                "disclaimer": results[0]["disclaimer"] if results else DISCLAIMER,
            }
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(format_forecast_all(payload))
            return 0
        result = build_forecast(model_id=args.model, **common)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(format_forecast(result))
        return 0
    except (ForecastError, ModelLibraryError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2


def add_plan_parser(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "plan",
        help="目标规划：反推每月定投或在给定定投下估算达成目标的概率",
        description="给定目标金额/期限（可选每月定投），反推所需每月定投或估算达标概率与风险提示",
    )
    parser.add_argument("--model", required=True, help="模型组合 id，如 10c")
    parser.add_argument("--goal", type=float, required=True, help="目标金额（元），如 1000000")
    parser.add_argument("--years", type=int, required=True, help="投资期限（年），如 10")
    parser.add_argument("--monthly", type=float, default=None, help="每月定投金额（元），可选")
    parser.add_argument("--initial", type=float, default=0.0, help="初始资金（元），默认 0")
    parser.add_argument(
        "--target-return",
        type=float,
        default=None,
        help="用于反推所需月定投的年化收益假设（小数），默认使用模型情景加权预期年化",
    )
    parser.add_argument("--runs", type=int, default=None, help="模拟次数，默认 4000（seed=42）")
    parser.add_argument("--seed", type=int, default=None, help="随机种子，默认 42")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    _add_common_forecast_args(parser)


def handle_plan_command(args: argparse.Namespace) -> int:
    try:
        target_return = None
        if args.target_return is not None:
            target_return = _parse_rate(args.target_return, "target-return")
        result = build_plan(
            model_id=args.model,
            goal=args.goal,
            years=args.years,
            monthly=args.monthly,
            initial=args.initial,
            target_annual_return=target_return,
            assumptions_path=args.assumptions,
            overrides=args.override,
            nav_path=args.nav,
            metadata_path=args.metadata,
            historical=not args.no_historical,
            runs=args.runs,
            seed=args.seed,
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(format_plan(result))
        return 0
    except (ForecastError, ModelLibraryError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
