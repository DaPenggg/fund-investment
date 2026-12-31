"""模型组合库：目标年化收益驱动的资产配置模板与导出。"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from .data import load_nav_csv, load_portfolio
from .models import NavSeries, Portfolio
from .screening import load_fund_pool

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LIBRARY_PATH = ROOT / "data" / "model_portfolios.json"
DEFAULT_SAMPLE_PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
DEFAULT_SAMPLE_NAV = ROOT / "data" / "sample_nav.csv"
CATEGORIES = ("股票型", "混合型", "债券型", "货币型")
RISK_LEVELS = ("保守", "稳健", "平衡", "进取")
REQUIRED_TARGETS = (6, 8, 10)
DEFAULT_EXPORT_TARGETS = (6, 10)
TOTAL_ASSETS_DEFAULT = 100000.0
MAX_SINGLE_FUND_WEIGHT = 0.35

# 风险等级与目标年化收益的合理映射约束（用于校验模型库）
ALLOWED_RISK_BY_TARGET: dict[int, tuple[str, ...]] = {
    6: ("保守", "稳健"),
    8: ("稳健", "平衡"),
    10: ("平衡", "进取"),
}


class ModelLibraryError(ValueError):
    """模型组合库或导出参数不合法。"""


def _resolve_path(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.exists():
        return candidate
    if not candidate.is_absolute():
        fallback = ROOT / candidate
        if fallback.exists():
            return fallback
    return candidate


def load_model_library(path: str | Path | None = None) -> dict[str, Any]:
    """读取并校验模型组合库 JSON。"""
    library_path = _resolve_path(path) if path is not None else DEFAULT_LIBRARY_PATH
    try:
        data = json.loads(library_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ModelLibraryError(f"找不到模型组合库文件: {library_path}") from exc
    except json.JSONDecodeError as exc:
        raise ModelLibraryError(f"模型组合库不是合法 JSON ({library_path}): {exc}") from exc
    validate_model_library(data)
    return data


def _check_range(model_id: str, model: Mapping[str, Any], field: str, range_field: str) -> None:
    value = model.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ModelLibraryError(f"模型 {model_id}: {field} 必须是非空字符串")
    range_value = model.get(range_field)
    if range_value is not None:
        if not isinstance(range_value, dict) or "min" not in range_value or "max" not in range_value:
            raise ModelLibraryError(f"模型 {model_id}: {range_field} 必须包含 min/max")
        low = float(range_value["min"])
        high = float(range_value["max"])
        if not (math.isfinite(low) and math.isfinite(high)) or low > high:
            raise ModelLibraryError(f"模型 {model_id}: {range_field} 区间非法")


def validate_model_library(library: Mapping[str, Any]) -> None:
    """校验模型库结构、类别权重、风险映射与目标收益覆盖。"""
    if not isinstance(library, Mapping):
        raise ModelLibraryError("模型组合库顶层必须是对象")
    if not isinstance(library.get("disclaimer"), str) or not library["disclaimer"].strip():
        raise ModelLibraryError("模型组合库必须包含非空 disclaimer")
    if not isinstance(library.get("placeholder_note"), str):
        raise ModelLibraryError("模型组合库必须包含 placeholder_note")
    models = library.get("models")
    if not isinstance(models, list) or not models:
        raise ModelLibraryError("模型组合库 models 必须是非空数组")
    seen_ids: set[str] = set()
    targets_seen: set[int] = set()
    required_fields = (
        "id",
        "name",
        "target_annual_return",
        "risk_level",
        "category_weights",
        "sub_allocation",
        "expected_annual_return",
        "expected_volatility",
        "expected_max_drawdown",
        "horizon",
        "description",
        "fund_type_hints",
    )
    for index, model in enumerate(models):
        if not isinstance(model, Mapping):
            raise ModelLibraryError(f"第 {index + 1} 个模型必须是对象")
        for field in required_fields:
            if field not in model:
                raise ModelLibraryError(f"第 {index + 1} 个模型缺少字段 {field}")
        model_id = str(model.get("id", "")).strip()
        if not model_id:
            raise ModelLibraryError(f"第 {index + 1} 个模型 id 不能为空")
        if model_id in seen_ids:
            raise ModelLibraryError(f"模型 id 重复: {model_id}")
        seen_ids.add(model_id)
        if not isinstance(model.get("name"), str) or not model["name"].strip():
            raise ModelLibraryError(f"模型 {model_id}: name 必须是非空字符串")
        target = model.get("target_annual_return")
        if isinstance(target, bool) or not isinstance(target, (int, float)):
            raise ModelLibraryError(f"模型 {model_id}: target_annual_return 必须是数字")
        target_value = float(target)
        if target_value <= 0 or not math.isfinite(target_value):
            raise ModelLibraryError(f"模型 {model_id}: target_annual_return 必须为正数")
        if int(target_value) in REQUIRED_TARGETS and abs(target_value - int(target_value)) < 1e-9:
            targets_seen.add(int(target_value))
        risk = model.get("risk_level")
        if risk not in RISK_LEVELS:
            raise ModelLibraryError(
                f"模型 {model_id}: risk_level 必须是 {RISK_LEVELS} 之一，当前为 {risk!r}"
            )
        int_target = int(round(target_value))
        if int_target in ALLOWED_RISK_BY_TARGET and risk not in ALLOWED_RISK_BY_TARGET[int_target]:
            raise ModelLibraryError(
                f"模型 {model_id}: 目标年化 {target_value}% 的风险等级 {risk} 不合理"
            )
        category_weights = model.get("category_weights")
        if not isinstance(category_weights, Mapping):
            raise ModelLibraryError(f"模型 {model_id}: category_weights 必须是对象")
        if set(category_weights.keys()) - set(CATEGORIES):
            bad = sorted(set(category_weights.keys()) - set(CATEGORIES))
            raise ModelLibraryError(f"模型 {model_id}: 出现非法基金类别 {bad}")
        if not set(category_weights.keys()) == set(CATEGORIES):
            missing = sorted(set(CATEGORIES) - set(category_weights.keys()))
            raise ModelLibraryError(f"模型 {model_id}: 缺少类别权重 {missing}")
        total_weight = 0.0
        for category, weight in category_weights.items():
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise ModelLibraryError(f"模型 {model_id}: {category} 权重必须是数字")
            value = float(weight)
            if not math.isfinite(value) or value < 0 or value > 1:
                raise ModelLibraryError(f"模型 {model_id}: {category} 权重必须在 [0,1]")
            total_weight += value
        if abs(total_weight - 1.0) > 1e-6:
            raise ModelLibraryError(
                f"模型 {model_id}: 类别权重合计必须为 100%，当前为 {total_weight:.6f}"
            )
        sub = model.get("sub_allocation")
        if not isinstance(sub, Mapping) or not sub:
            raise ModelLibraryError(f"模型 {model_id}: sub_allocation 必须是非空对象")
        sub_total = 0.0
        for key, value in sub.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ModelLibraryError(f"模型 {model_id}: 子类 {key} 权重必须是数字")
            num = float(value)
            if not math.isfinite(num) or num < 0 or num > 1:
                raise ModelLibraryError(f"模型 {model_id}: 子类 {key} 权重必须在 [0,1]")
            sub_total += num
        if abs(sub_total - 1.0) > 1e-6:
            raise ModelLibraryError(
                f"模型 {model_id}: 子类参考占比合计必须为 100%，当前为 {sub_total:.6f}"
            )
        _check_range(model_id, model, "expected_annual_return", "expected_annual_return_range")
        _check_range(model_id, model, "expected_volatility", "expected_volatility_range")
        _check_range(model_id, model, "expected_max_drawdown", "expected_max_drawdown_range")
        if not isinstance(model.get("horizon"), str) or not model["horizon"].strip():
            raise ModelLibraryError(f"模型 {model_id}: horizon 必须是非空字符串")
        if not isinstance(model.get("description"), str) or not model["description"].strip():
            raise ModelLibraryError(f"模型 {model_id}: description 必须是非空字符串")
        hints = model.get("fund_type_hints")
        if not isinstance(hints, Mapping) or not hints:
            raise ModelLibraryError(f"模型 {model_id}: fund_type_hints 必须是非空对象")
        for category in CATEGORIES:
            if not isinstance(hints.get(category), str) or not hints[category].strip():
                raise ModelLibraryError(f"模型 {model_id}: 缺少 {category} 的基金类型建议")
    missing_targets = [target for target in REQUIRED_TARGETS if target not in targets_seen]
    if missing_targets:
        raise ModelLibraryError(f"模型库缺少目标年化档位: {missing_targets}")


def get_model(model_id: str, library: Mapping[str, Any] | None = None) -> dict[str, Any]:
    data = library if library is not None else load_model_library()
    for model in data["models"]:
        if str(model.get("id")) == str(model_id):
            return dict(model)
    raise ModelLibraryError(f"找不到模型组合: {model_id}")


def filter_models(
    library: Mapping[str, Any],
    *,
    target: float | None = None,
    risk: str | None = None,
    default_targets: Sequence[int] | None = None,
    include_all: bool = True,
) -> list[dict[str, Any]]:
    """按目标收益/风险等级筛选模型。"""
    models = list(library.get("models", []))
    if target is not None:
        models = [
            model
            for model in models
            if abs(float(model["target_annual_return"]) - float(target)) < 1e-9
        ]
    elif risk is None and not include_all and default_targets is not None:
        allowed = {float(item) for item in default_targets}
        models = [
            model
            for model in models
            if float(model["target_annual_return"]) in allowed
        ]
    if risk is not None:
        models = [model for model in models if model.get("risk_level") == risk]
    return models


def _format_weight(value: Any) -> str:
    return f"{float(value) * 100:.2f}%"


def format_model_card(model: Mapping[str, Any]) -> str:
    lines: list[str] = []
    lines.append(
        f"[{model['id']}] {model['name']} | 目标年化 {float(model['target_annual_return']):g}% | "
        f"风险 {model['risk_level']} | 建议持有 {model['horizon']}"
    )
    weights = " / ".join(
        f"{category} {_format_weight(model['category_weights'][category])}"
        for category in CATEGORIES
    )
    lines.append(f"  类别权重: {weights}")
    lines.append(
        f"  预期年化: {model['expected_annual_return']} | "
        f"预期波动: {model['expected_volatility']} | "
        f"预期最大回撤: {model['expected_max_drawdown']}"
    )
    sub = " / ".join(
        f"{key} {_format_weight(value)}" for key, value in model["sub_allocation"].items()
    )
    lines.append(f"  子类参考: {sub}")
    lines.append(f"  说明: {model['description']}")
    hints = "；".join(
        f"{category}: {model['fund_type_hints'][category]}" for category in CATEGORIES
    )
    lines.append(f"  基金类型提示: {hints}")
    return "\n".join(lines)


def _catalog_from_portfolio(portfolio: Portfolio) -> list[dict[str, str]]:
    return [
        {"code": fund.code, "name": fund.name, "category": fund.category}
        for fund in portfolio.funds
    ]


def build_model_portfolio(
    model: Mapping[str, Any],
    nav_data: Mapping[str, NavSeries],
    catalog: Sequence[Mapping[str, Any]],
    *,
    total_assets: float = TOTAL_ASSETS_DEFAULT,
    disclaimer: str = "",
    placeholder_note: str = "",
) -> dict[str, Any]:
    """按类别将模型权重要求映射到基金池（同类别等权），生成可被 analyze 使用的组合配置。"""
    if not math.isfinite(total_assets) or total_assets <= 0:
        raise ModelLibraryError("总资产必须为正数")
    model_id = str(model["id"])
    category_weights = {str(key): float(value) for key, value in model["category_weights"].items()}
    funds: list[dict[str, Any]] = []
    missing_categories: list[str] = []
    for category in CATEGORIES:
        category_weight = category_weights.get(category, 0.0)
        if category_weight <= 1e-12:
            continue
        candidates = []
        seen_codes: set[str] = set()
        for item in catalog:
            code = str(item.get("code", ""))
            if str(item.get("category", "")) != category:
                continue
            if code in seen_codes or code not in nav_data:
                continue
            series = nav_data[code]
            if not series.navs:
                continue
            seen_codes.add(code)
            candidates.append(
                {
                    "code": code,
                    "name": str(item.get("name", code)),
                    "category": category,
                    "latest_nav": float(series.navs[-1]),
                }
            )
        if not candidates:
            missing_categories.append(category)
            continue
        per_weight = category_weight / len(candidates)
        for candidate in candidates:
            target_weight = round(per_weight, 8)
            shares = round(total_assets * target_weight / candidate["latest_nav"], 6)
            funds.append(
                {
                    "code": candidate["code"],
                    "name": candidate["name"],
                    "category": category,
                    "target_weight": target_weight,
                    "shares": shares,
                }
            )
    if missing_categories:
        raise ModelLibraryError(
            f"NAV 数据缺少类别 {'、'.join(missing_categories)} 的可用基金，无法生成模型组合 {model_id}；"
            "请检查 NAV 基金池或提供包含这些类别的元数据/基金池"
        )
    # 修正浮点舍入误差，确保 target_weight 合计精确为 1.0
    if funds:
        total = sum(float(item["target_weight"]) for item in funds)
        residual = round(1.0 - total, 8)
        if abs(residual) > 1e-10:
            funds[-1]["target_weight"] = round(
                float(funds[-1]["target_weight"]) + residual, 8
            )
    if abs(sum(float(item["target_weight"]) for item in funds) - 1.0) > 1e-6:
        raise ModelLibraryError("生成的模型组合目标权重合计不等于 100%")
    warnings: list[str] = []
    if any(
        str(key) in SUB_ALLOCATION_ALIASES
        for key in (model.get("sub_allocation") or {})
    ):
        warnings.append(
            "未提供基金池：按类别等权映射，未区分纳斯达克100/标普500/红利低波等子类；"
            "建议使用 --pool 传入基金池以按 sub_allocation 子类匹配"
        )
        for item in funds:
            if float(item["target_weight"]) > MAX_SINGLE_FUND_WEIGHT + 1e-9:
                warnings.append(
                    f"{item['code']} 目标权重 {float(item['target_weight']):.2%} 超过 "
                    f"{MAX_SINGLE_FUND_WEIGHT:.0%} 单一基金建议上限（同类别可用基金不足）"
                )
    return {
        "name": f"模型组合 {model_id} · {model['name']}",
        "base_currency": "CNY",
        "model_id": model_id,
        "target_annual_return": model["target_annual_return"],
        "risk_level": model["risk_level"],
        "description": model["description"],
        "placeholder_note": placeholder_note,
        "disclaimer": disclaimer,
        "sub_allocation": dict(model.get("sub_allocation") or {}),
        "allocation_rule": "同一类别内等权分配；每只基金目标权重 = 类别权重 / 该类别基金数；按最新净值与总资产计算份额",
        "warnings": warnings,
        "funds": funds,
    }


def _allocate_category_weights(
    category_weight: float,
    candidates: Sequence[Mapping[str, Any]],
    cap: float = MAX_SINGLE_FUND_WEIGHT,
) -> tuple[list[float], list[str]]:
    """类别内按综合得分加权分配，并尽量满足单一基金 <= cap 的上限。"""
    count = len(candidates)
    warnings: list[str] = []
    if count == 0:
        return [], warnings
    scores = []
    for item in candidates:
        try:
            score = max(0.0, float(item.get("score", 0.0)))
        except (TypeError, ValueError):
            score = 0.0
        scores.append(score)
    if count == 1:
        return [category_weight], warnings
    if category_weight > count * cap + 1e-12:
        equal = category_weight / count
        if equal > cap + 1e-12:
            warnings.append(
                f"类别可用基金仅 {count} 只，单只基金权重 {equal:.2%} 无法压到 {cap:.0%} 以下"
            )
        return [equal] * count, warnings
    if sum(scores) <= 0:
        scores = [1.0] * count
    weights = [0.0] * count
    remaining = category_weight
    active = set(range(count))
    while active:
        total_score = sum(max(scores[i], 1e-12) for i in active)
        raw = {
            i: remaining * max(scores[i], 1e-12) / total_score for i in active
        }
        over = [i for i in active if raw[i] > cap + 1e-12]
        if not over:
            for i in active:
                weights[i] = raw[i]
            break
        for i in over:
            weights[i] = cap
            remaining -= cap
            active.remove(i)
        if remaining <= 1e-12:
            break
    total = sum(weights)
    if total > 0:
        weights = [value * category_weight / total for value in weights]
    return weights, warnings


SUB_ALLOCATION_ALIASES: dict[str, tuple[str, ...]] = {
    "纳斯达克100": ("纳斯达克100", "纳指100", "纳斯达克", "纳指"),
    "标普500": ("标普500", "标普"),
    "红利低波": ("红利低波", "红利"),
}
SUB_ALLOCATION_CATEGORY_BUCKETS: dict[str, str] = {
    "债券": "债券型",
    "纯债": "债券型",
    "中短债": "债券型",
    "货币": "货币型",
}


def _pool_category_candidates(
    pool: Mapping[str, Any], category: str
) -> list[dict[str, Any]]:
    pool_categories = pool.get("categories")
    if not isinstance(pool_categories, Mapping):
        return []
    raw_candidates = pool_categories.get(category) or []
    if isinstance(raw_candidates, Mapping):
        raw_candidates = raw_candidates.get("selected", [])
    candidates: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    for item in raw_candidates:
        if not isinstance(item, Mapping):
            continue
        if item.get("status") and item.get("status") != "pass":
            continue
        code = str(item.get("fund_code") or item.get("code") or "")
        if not code or code in seen_codes:
            continue
        seen_codes.add(code)
        candidates.append(dict(item))
    return candidates


def _candidate_latest_nav(
    candidate: Mapping[str, Any],
    code: str,
    nav_data: Mapping[str, NavSeries] | None,
) -> float | None:
    metrics = candidate.get("metrics") or {}
    latest_nav = candidate.get("latest_nav")
    if latest_nav is None:
        latest_nav = metrics.get("latest_nav")
    if latest_nav is None and nav_data is not None and code in nav_data:
        latest_nav = nav_data[code].navs[-1]
    if latest_nav is None or float(latest_nav) <= 0:
        return None
    return float(latest_nav)


def _matches_sub_allocation(candidate: Mapping[str, Any], sub_key: str) -> bool:
    aliases = SUB_ALLOCATION_ALIASES.get(sub_key)
    if not aliases:
        return False
    text = (
        str(candidate.get("sub_type") or "")
        + " "
        + str(candidate.get("name") or "")
        + " "
        + str(candidate.get("tracking_index") or "")
    ).lower()
    return any(alias.lower() in text for alias in aliases)


def _build_sub_allocation_portfolio_from_pool(
    model: Mapping[str, Any],
    pool: Mapping[str, Any],
    *,
    nav_data: Mapping[str, NavSeries] | None = None,
    total_assets: float = TOTAL_ASSETS_DEFAULT,
    disclaimer: str = "",
    placeholder_note: str = "",
    max_single_fund_weight: float = MAX_SINGLE_FUND_WEIGHT,
) -> dict[str, Any]:
    """支持带明确子类目标（纳指100/标普500/红利低波等）的模型从基金池生成组合。"""
    model_id = str(model["id"])
    sub_allocation = {
        str(key): float(value) for key, value in (model.get("sub_allocation") or {}).items()
    }
    stock_candidates = _pool_category_candidates(pool, "股票型")
    bond_candidates = _pool_category_candidates(pool, "债券型")
    money_candidates = _pool_category_candidates(pool, "货币型")
    bucket_candidates = {
        "债券型": bond_candidates,
        "货币型": money_candidates,
    }
    warnings: list[str] = []
    accumulation: dict[str, dict[str, Any]] = {}
    mapping_records: list[dict[str, Any]] = []
    unmatched_stock_weight = 0.0
    unmatched_stock_keys: list[str] = []

    def add_weight(candidate: Mapping[str, Any], weight: float) -> None:
        code = str(candidate.get("fund_code") or candidate.get("code"))
        if code not in accumulation:
            accumulation[code] = {"candidate": dict(candidate), "weight": 0.0}
        accumulation[code]["weight"] += float(weight)

    for sub_key, sub_weight in sub_allocation.items():
        if sub_weight <= 1e-12:
            continue
        if sub_key in SUB_ALLOCATION_CATEGORY_BUCKETS:
            category = SUB_ALLOCATION_CATEGORY_BUCKETS[sub_key]
            candidates = bucket_candidates.get(category, [])
            if not candidates:
                raise ModelLibraryError(
                    f"基金池缺少类别「{category}」的通过基金，无法生成模型组合 {model_id} 的子类「{sub_key}」"
                )
            weights, bucket_warnings = _allocate_category_weights(
                sub_weight,
                candidates,
                max(max_single_fund_weight, sub_weight),
            )
            warnings.extend(bucket_warnings)
            for candidate, weight in zip(candidates, weights):
                add_weight(candidate, weight)
            mapping_records.append(
                {
                    "sub_key": sub_key,
                    "target_weight": sub_weight,
                    "funds": [
                        str(c.get("fund_code") or c.get("code")) for c in candidates
                    ],
                    "fallback": False,
                }
            )
            continue

        if sub_key in SUB_ALLOCATION_ALIASES:
            matched = [
                candidate
                for candidate in stock_candidates
                if _matches_sub_allocation(candidate, sub_key)
            ]
            if matched:
                weights, matched_warnings = _allocate_category_weights(
                    sub_weight,
                    matched,
                    max(max_single_fund_weight, sub_weight),
                )
                warnings.extend(matched_warnings)
                for candidate, weight in zip(matched, weights):
                    add_weight(candidate, weight)
                mapping_records.append(
                    {
                        "sub_key": sub_key,
                        "target_weight": sub_weight,
                        "funds": [
                            str(c.get("fund_code") or c.get("code")) for c in matched
                        ],
                        "fallback": False,
                    }
                )
            else:
                unmatched_stock_weight += sub_weight
                unmatched_stock_keys.append(sub_key)
                mapping_records.append(
                    {
                        "sub_key": sub_key,
                        "target_weight": sub_weight,
                        "funds": [],
                        "fallback": True,
                    }
                )
            continue

        # 其他未知子类保守回退到股票型类别池
        unmatched_stock_weight += sub_weight
        unmatched_stock_keys.append(sub_key)
        mapping_records.append(
            {
                "sub_key": sub_key,
                "target_weight": sub_weight,
                "funds": [],
                "fallback": True,
            }
        )

    if unmatched_stock_weight > 1e-12:
        if not stock_candidates:
            raise ModelLibraryError(
                f"基金池缺少股票型通过基金，无法生成模型组合 {model_id} 的未匹配子类 {unmatched_stock_keys}"
            )
        weights, stock_warnings = _allocate_category_weights(
            unmatched_stock_weight, stock_candidates, max_single_fund_weight
        )
        warnings.extend(stock_warnings)
        for candidate, weight in zip(stock_candidates, weights):
            add_weight(candidate, weight)
        for key in unmatched_stock_keys:
            stock_codes = ", ".join(
                str(c.get("fund_code") or c.get("code")) for c in stock_candidates
            )
            warnings.append(
                f"基金池未包含子类「{key}」对应基金，已按股票型类别回退分配到 {stock_codes}"
            )
            for record in mapping_records:
                if record["sub_key"] == key and record["fallback"]:
                    record["funds"] = [
                        str(c.get("fund_code") or c.get("code")) for c in stock_candidates
                    ]

    if not accumulation:
        raise ModelLibraryError(f"基金池未能为模型组合 {model_id} 分配任何基金")

    ordered_codes = list(accumulation.keys())
    total_weight = sum(accumulation[code]["weight"] for code in ordered_codes)
    if total_weight <= 0:
        raise ModelLibraryError(f"模型组合 {model_id} 的目标权重合计必须大于 0")
    funds: list[dict[str, Any]] = []
    for index, code in enumerate(ordered_codes):
        candidate = accumulation[code]["candidate"]
        weight = accumulation[code]["weight"] / total_weight
        if index == len(ordered_codes) - 1:
            weight = round(1.0 - sum(f["target_weight"] for f in funds), 8)
        else:
            weight = round(weight, 8)
        latest_nav = _candidate_latest_nav(candidate, code, nav_data)
        if latest_nav is None:
            raise ModelLibraryError(
                f"基金池中的 {code} 缺少最新净值（latest_nav），无法计算份额；请提供 --nav 或重新生成基金池"
            )
        shares = round(total_assets * weight / latest_nav, 6)
        funds.append(
            {
                "code": code,
                "name": str(candidate.get("name", code)),
                "category": str(candidate.get("category") or ""),
                "sub_type": candidate.get("sub_type"),
                "score": candidate.get("score"),
                "target_weight": weight,
                "shares": shares,
            }
        )
    if abs(sum(float(item["target_weight"]) for item in funds) - 1.0) > 1e-6:
        raise ModelLibraryError("由基金池生成的模型组合目标权重合计不等于 100%")
    return {
        "name": f"模型组合 {model_id} · {model['name']}",
        "base_currency": "CNY",
        "model_id": model_id,
        "target_annual_return": model["target_annual_return"],
        "risk_level": model["risk_level"],
        "description": model["description"],
        "placeholder_note": placeholder_note,
        "disclaimer": disclaimer,
        "pool_rule": pool.get("rule"),
        "allocation_rule": (
            "按模型 sub_allocation 子类目标匹配基金池（纳指100/标普500/红利低波等），"
            "未匹配子类按类别回退；同子类多只基金按综合得分加权；按最新净值与总资产计算份额"
        ),
        "sub_allocation_mapping": mapping_records,
        "warnings": warnings,
        "funds": funds,
    }


def build_model_portfolio_from_pool(
    model: Mapping[str, Any],
    pool: Mapping[str, Any],
    *,
    nav_data: Mapping[str, NavSeries] | None = None,
    total_assets: float = TOTAL_ASSETS_DEFAULT,
    disclaimer: str = "",
    placeholder_note: str = "",
    max_single_fund_weight: float = MAX_SINGLE_FUND_WEIGHT,
) -> dict[str, Any]:
    """从筛选后的基金池生成模型组合：类别内按综合得分加权，单一基金上限 35%。"""
    if not math.isfinite(total_assets) or total_assets <= 0:
        raise ModelLibraryError("总资产必须为正数")
    model_id = str(model["id"])
    category_weights = {str(key): float(value) for key, value in model["category_weights"].items()}
    pool_categories = pool.get("categories")
    if not isinstance(pool_categories, Mapping):
        raise ModelLibraryError("基金池缺少 categories 对象")
    if any(
        str(key) in SUB_ALLOCATION_ALIASES for key in (model.get("sub_allocation") or {})
    ):
        return _build_sub_allocation_portfolio_from_pool(
            model,
            pool,
            nav_data=nav_data,
            total_assets=total_assets,
            disclaimer=disclaimer,
            placeholder_note=placeholder_note,
            max_single_fund_weight=max_single_fund_weight,
        )
    funds: list[dict[str, Any]] = []
    warnings: list[str] = []
    missing_categories: list[str] = []
    for category in CATEGORIES:
        category_weight = category_weights.get(category, 0.0)
        if category_weight <= 1e-12:
            continue
        raw_candidates = pool_categories.get(category) or []
        candidates: list[dict[str, Any]] = []
        seen_codes: set[str] = set()
        if isinstance(raw_candidates, Mapping):
            raw_candidates = raw_candidates.get("selected", [])
        for item in raw_candidates:
            if not isinstance(item, Mapping):
                continue
            if item.get("status") and item.get("status") != "pass":
                continue
            code = str(item.get("fund_code") or item.get("code") or "")
            if not code or code in seen_codes:
                continue
            seen_codes.add(code)
            candidates.append(dict(item))
        if not candidates:
            missing_categories.append(category)
            continue
        weights, category_warnings = _allocate_category_weights(
            category_weight, candidates, max_single_fund_weight
        )
        warnings.extend(category_warnings)
        for candidate, weight in zip(candidates, weights):
            code = str(candidate.get("fund_code") or candidate.get("code"))
            metrics = candidate.get("metrics") or {}
            latest_nav = candidate.get("latest_nav")
            if latest_nav is None:
                latest_nav = metrics.get("latest_nav")
            if latest_nav is None and nav_data is not None and code in nav_data:
                latest_nav = nav_data[code].navs[-1]
            if latest_nav is None or float(latest_nav) <= 0:
                raise ModelLibraryError(
                    f"基金池中的 {code} 缺少最新净值（latest_nav），无法计算份额；请提供 --nav 或重新生成基金池"
                )
            if weight > max_single_fund_weight + 1e-9:
                warnings.append(
                    f"类别「{category}」中的 {code} 目标权重 {weight:.2%} 超过 {max_single_fund_weight:.0%} 上限"
                )
            shares = round(total_assets * weight / float(latest_nav), 6)
            funds.append(
                {
                    "code": code,
                    "name": str(candidate.get("name", code)),
                    "category": category,
                    "sub_type": candidate.get("sub_type"),
                    "score": candidate.get("score"),
                    "target_weight": round(weight, 8),
                    "shares": shares,
                }
            )
    if missing_categories:
        raise ModelLibraryError(
            f"基金池缺少类别 {'、'.join(missing_categories)} 的通过基金，无法生成模型组合 {model_id}；"
            "请先运行 screen 生成包含四类基金的基金池"
        )
    if funds:
        total = sum(float(item["target_weight"]) for item in funds)
        residual = round(1.0 - total, 8)
        if abs(residual) > 1e-10:
            funds[-1]["target_weight"] = round(float(funds[-1]["target_weight"]) + residual, 8)
    if abs(sum(float(item["target_weight"]) for item in funds) - 1.0) > 1e-6:
        raise ModelLibraryError("由基金池生成的模型组合目标权重合计不等于 100%")
    return {
        "name": f"模型组合 {model_id} · {model['name']}",
        "base_currency": "CNY",
        "model_id": model_id,
        "target_annual_return": model["target_annual_return"],
        "risk_level": model["risk_level"],
        "description": model["description"],
        "placeholder_note": placeholder_note,
        "disclaimer": disclaimer,
        "pool_rule": pool.get("rule"),
        "allocation_rule": (
            "从基金池各类别通过筛选中按综合得分加权分配，单一基金权重上限 "
            f"{max_single_fund_weight:.0%}；按最新净值与总资产计算份额"
        ),
        "warnings": warnings,
        "funds": funds,
    }


def export_model_portfolio(
    model_id: str,
    *,
    nav_path: str | Path | None = None,
    nav_data: Mapping[str, NavSeries] | None = None,
    catalog_portfolio: Portfolio | None = None,
    catalog_path: str | Path | None = None,
    pool_data: Mapping[str, Any] | None = None,
    out_path: str | Path | None = None,
    total_assets: float = TOTAL_ASSETS_DEFAULT,
    library: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """导出模型组合 JSON；可传入已有 nav_data / catalog_portfolio / pool_data 供 Web 复用。"""
    library_data = library if library is not None else load_model_library()
    model = get_model(model_id, library_data)
    if pool_data is not None:
        portfolio_dict = build_model_portfolio_from_pool(
            model,
            pool_data,
            nav_data=nav_data,
            total_assets=total_assets,
            disclaimer=str(library_data.get("disclaimer", "")),
            placeholder_note=str(library_data.get("placeholder_note", "")),
        )
    else:
        if nav_data is None:
            source = Path(nav_path) if nav_path is not None else _resolve_path("data/sample_nav.csv")
            if not source.exists():
                raise ModelLibraryError(f"找不到 NAV 数据文件: {nav_path}")
            nav_data = load_nav_csv(source)
        if catalog_portfolio is None:
            catalog_file = (
                _resolve_path(catalog_path)
                if catalog_path is not None
                else _resolve_path("data/sample_portfolio.json")
            )
            if catalog_file.exists():
                catalog_portfolio = load_portfolio(catalog_file)
            else:
                raise ModelLibraryError(
                    f"找不到基金类别映射文件: {catalog_file}；请提供包含类别信息的组合配置或基金池"
                )
        portfolio_dict = build_model_portfolio(
            model,
            nav_data,
            _catalog_from_portfolio(catalog_portfolio),
            total_assets=total_assets,
            disclaimer=str(library_data.get("disclaimer", "")),
            placeholder_note=str(library_data.get("placeholder_note", "")),
        )
    if out_path is not None:
        path = Path(out_path)
        if path.parent and str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(portfolio_dict, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return portfolio_dict


def add_models_parser(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "models",
        help="查看模型组合推荐并导出为可分析/再平衡的组合配置",
        description="按目标年化收益与风险等级查看模型组合；支持导出为 portfolio JSON",
    )
    parser.add_argument("--target", type=float, default=None, help="按目标年化收益筛选，如 6 / 8 / 10")
    parser.add_argument("--risk", default=None, help="按风险等级筛选：保守/稳健/平衡/进取")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    parser.add_argument(
        "--all", action="store_true", help="显示全部模型（默认展示 6%% 与 10%%，8%% 需显式查看）"
    )
    parser.add_argument("--export", default=None, metavar="MODEL_ID", help="导出指定模型 id，如 6a")
    parser.add_argument("--out", default=None, help="导出文件路径，默认 data/models/<model_id>.json")
    parser.add_argument("--nav", default=None, help="导出时使用的 NAV CSV，默认 data/sample_nav.csv")
    parser.add_argument(
        "--pool",
        default=None,
        help="可选：基金池 JSON（由 screen --out 生成）；提供后按基金池各类别优选基金生成组合",
    )
    parser.add_argument("--total-assets", type=float, default=TOTAL_ASSETS_DEFAULT, help="导出时总资产，默认 100000")
    parser.add_argument("--library", default=None, help="模型库 JSON 路径，默认 data/model_portfolios.json")


def handle_models_command(args: argparse.Namespace) -> int:
    try:
        library = load_model_library(args.library)
        if args.export:
            out_path = args.out or str(Path("data") / "models" / f"{args.export}.json")
            pool_data = None
            if args.pool:
                pool_data = load_fund_pool(args.pool)
                portfolio_dict = export_model_portfolio(
                    args.export,
                    pool_data=pool_data,
                    out_path=out_path,
                    total_assets=args.total_assets,
                    library=library,
                )
            else:
                portfolio_dict = export_model_portfolio(
                    args.export,
                    nav_path=args.nav or str(_resolve_path("data/sample_nav.csv")),
                    out_path=out_path,
                    total_assets=args.total_assets,
                    library=library,
                )
            if args.json:
                print(json.dumps(portfolio_dict, ensure_ascii=False, indent=2))
            else:
                print(f"已导出模型组合 {args.export} -> {out_path}")
                if args.pool:
                    print(f"基金池来源: {args.pool}（{portfolio_dict.get('allocation_rule', '')}）")
                print(
                    f"组合名称: {portfolio_dict['name']} | 基金数: {len(portfolio_dict['funds'])} | "
                    f"目标权重合计: {sum(f['target_weight'] for f in portfolio_dict['funds']) * 100:.2f}%"
                )
                for fund in portfolio_dict["funds"]:
                    score_text = (
                        f" | 得分 {float(fund['score']):.2f}"
                        if fund.get("score") is not None
                        else ""
                    )
                    print(
                        f"  {fund['code']} {fund['name']} ({fund['category']}) "
                        f"目标权重 {fund['target_weight'] * 100:.2f}% | 份额 {fund['shares']:.4f}{score_text}"
                    )
                for warning in portfolio_dict.get("warnings") or []:
                    print(f"提示: {warning}")
                print(f"免责声明: {library['disclaimer']}")
            return 0

        include_all = bool(args.all)
        models = filter_models(
            library,
            target=args.target,
            risk=args.risk,
            default_targets=DEFAULT_EXPORT_TARGETS,
            include_all=include_all,
        )
        if args.json:
            payload = {
                "filters": {"target": args.target, "risk": args.risk, "all": include_all},
                "count": len(models),
                "models": models,
                "disclaimer": library["disclaimer"],
                "placeholder_note": library.get("placeholder_note", ""),
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        if not models:
            print(
                "未找到匹配的模型组合，请尝试 --target 6/8/10 或 --risk 保守/稳健/平衡/进取。"
            )
            return 0
        print("=== 模型组合推荐 ===")
        if args.target is None and args.risk is None and not include_all:
            print("默认展示目标年化 6% 与 10% 模型；8% 平衡档可用 `--target 8` 查看，`--all` 查看全部。")
        for model in models:
            print("")
            print(format_model_card(model))
        print("")
        print(f"免责声明: {library['disclaimer']}")
        print(f"占位说明: {library.get('placeholder_note', '')}")
        print("导出示例: python3 -m fund_portfolio models --export 6a --out data/models/6a.json")
        return 0
    except (ModelLibraryError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
