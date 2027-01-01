"""指数基金模型组合库：目标年化收益驱动的纯被动指数基金资产配置模板与导出。"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from .categories import CONDITIONAL_INDEX_CATEGORIES, EQUITY_INDEX_CATEGORIES, INDEX_CATEGORIES
from .data import load_nav_csv, load_portfolio
from .models import NavSeries, Portfolio
from .screening import load_fund_pool
from .valuation import CONDITIONAL_INDEX, apply_valuation_to_model

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LIBRARY_PATH = ROOT / "data" / "model_portfolios.json"
DEFAULT_SAMPLE_PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
DEFAULT_SAMPLE_NAV = ROOT / "data" / "sample_nav.csv"
CATEGORIES = INDEX_CATEGORIES
RISK_LEVELS = ("保守", "稳健", "平衡", "进取")
REQUIRED_TARGETS = (6, 8, 10)
DEFAULT_EXPORT_TARGETS = (6, 10)
TOTAL_ASSETS_DEFAULT = 100000.0
MAX_SINGLE_FUND_WEIGHT = 0.35

ALLOWED_SUB_KEYS = set(INDEX_CATEGORIES) | {"纳斯达克100", "标普500", "红利低波", "红利", "创业板指", "科创50"}
DEFAULT_DIVIDEND_FUND_CODE = "021550.OF"
DEFAULT_DIVIDEND_SUB_KEYS = ("红利指数", "红利低波", "红利")
DEFAULT_DIVIDEND_FOR = ["红利指数", "红利低波", "红利"]

# 风险等级与目标年化收益的合理映射约束（用于校验模型库）
ALLOWED_RISK_BY_TARGET: dict[int, tuple[str, ...]] = {
    6: ("保守", "稳健"),
    8: ("稳健", "平衡"),
    10: ("平衡", "进取"),
}

# 具体子类到指数类别与匹配关键词（用于基金池子类映射）
SPECIFIC_SUB_TARGETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "纳斯达克100": ("海外指数", ("纳斯达克100", "纳指100", "纳斯达克", "纳指")),
    "标普500": ("海外指数", ("标普500", "标普")),
    "红利低波": ("红利指数", ("红利低波",)),
    "红利": ("红利指数", ("红利低波", "红利")),
    "创业板指": ("创业板指数", ("创业板", "创业板指")),
    "科创50": ("科创板指数", ("科创50", "科创板50", "科创板")),
}


class ModelLibraryError(ValueError):
    """指数模型组合库或导出参数不合法。"""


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
    return _enrich_library(data)


def _enrich_library(library: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(library)
    result["models"] = [apply_valuation_to_model(model) for model in library.get("models", [])]
    return result


def _ensure_enriched(model: Mapping[str, Any]) -> dict[str, Any]:
    if "effective_sub_allocation" in model and "valuation_conditions" in model:
        return dict(model)
    return apply_valuation_to_model(model)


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
    """校验指数模型库结构、指数类别权重、风险映射与目标收益覆盖。"""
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
        "index_category_weights",
        "sub_allocation",
        "expected_annual_return",
        "expected_volatility",
        "expected_max_drawdown",
        "current_forecast",
        "horizon",
        "description",
        "fund_types",
        "risks",
    )
    forbidden_terms = ("股票型", "混合型")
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
        raw_text = json.dumps(model, ensure_ascii=False)
        for term in forbidden_terms:
            if term in raw_text:
                raise ModelLibraryError(
                    f"模型 {model_id}: 含禁用旧基金类别字眼「{term}」，模型只允许指数基金类别"
                )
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
        category_weights = model.get("index_category_weights")
        if not isinstance(category_weights, Mapping):
            raise ModelLibraryError(f"模型 {model_id}: index_category_weights 必须是对象")
        if set(category_weights.keys()) - set(INDEX_CATEGORIES):
            bad = sorted(set(category_weights.keys()) - set(INDEX_CATEGORIES))
            raise ModelLibraryError(f"模型 {model_id}: 出现非法指数类别 {bad}")
        if set(category_weights.keys()) != set(INDEX_CATEGORIES):
            missing = sorted(set(INDEX_CATEGORIES) - set(category_weights.keys()))
            raise ModelLibraryError(f"模型 {model_id}: 缺少指数类别权重 {missing}")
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
                f"模型 {model_id}: 指数类别权重合计必须为 100%，当前为 {total_weight:.6f}"
            )
        sub = model.get("sub_allocation")
        if not isinstance(sub, Mapping) or not sub:
            raise ModelLibraryError(f"模型 {model_id}: sub_allocation 必须是非空对象")
        sub_total = 0.0
        for key, value in sub.items():
            if key not in ALLOWED_SUB_KEYS:
                raise ModelLibraryError(f"模型 {model_id}: 非法子类 {key!r}")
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
        cf = model.get("current_forecast")
        if not isinstance(cf, Mapping):
            raise ModelLibraryError(f"模型 {model_id}: current_forecast 必须是对象")
        cf_fields = (
            "target_annual_return",
            "expected_annual_return",
            "annualized_p5",
            "annualized_p50",
            "annualized_p95",
            "prob_target",
            "prob_below_principal",
            "max_drawdown_p50",
            "max_drawdown_p95",
            "expected_volatility",
        )
        for field in cf_fields:
            value = cf.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ModelLibraryError(f"模型 {model_id}: current_forecast.{field} 必须是有限数字")
        if abs(float(cf["target_annual_return"]) - target_value) > 1e-9:
            raise ModelLibraryError(
                f"模型 {model_id}: current_forecast.target_annual_return 必须与 target_annual_return 一致"
            )
        if not (
            float(cf["annualized_p5"])
            <= float(cf["annualized_p50"])
            <= float(cf["annualized_p95"])
        ):
            raise ModelLibraryError(
                f"模型 {model_id}: current_forecast 年化分位必须满足 p5 <= p50 <= p95"
            )
        for field in ("prob_target", "prob_below_principal"):
            prob = float(cf[field])
            if prob < 0.0 or prob > 1.0:
                raise ModelLibraryError(f"模型 {model_id}: current_forecast.{field} 必须在 [0,1]")
        if not (
            0.0
            <= float(cf["max_drawdown_p50"])
            <= float(cf["max_drawdown_p95"])
            <= 1.0
        ):
            raise ModelLibraryError(
                f"模型 {model_id}: current_forecast 最大回撤分位必须在 [0,1] 且 p50 <= p95"
            )
        if not isinstance(cf.get("summary_text"), str) or not cf["summary_text"].strip():
            raise ModelLibraryError(f"模型 {model_id}: current_forecast.summary_text 必须是非空字符串")
        if "非承诺" not in cf["summary_text"] or "目标档位" not in cf["summary_text"]:
            raise ModelLibraryError(
                f"模型 {model_id}: current_forecast.summary_text 必须说明目标档位非承诺"
            )
        if int(cf.get("horizon_years", 0)) != 10:
            raise ModelLibraryError(f"模型 {model_id}: current_forecast.horizon_years 必须为 10")
        backtest = cf.get("backtest_10y")
        if not isinstance(backtest, Mapping):
            raise ModelLibraryError(f"模型 {model_id}: current_forecast.backtest_10y 必须是对象")
        for field in ("annualized_return", "annualized_volatility", "max_drawdown"):
            value = backtest.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ModelLibraryError(
                    f"模型 {model_id}: current_forecast.backtest_10y.{field} 必须是有限数字"
                )
        if not isinstance(model.get("horizon"), str) or not model["horizon"].strip():
            raise ModelLibraryError(f"模型 {model_id}: horizon 必须是非空字符串")
        if not isinstance(model.get("description"), str) or not model["description"].strip():
            raise ModelLibraryError(f"模型 {model_id}: description 必须是非空字符串")
        fund_types = model.get("fund_types")
        if not isinstance(fund_types, Mapping):
            raise ModelLibraryError(f"模型 {model_id}: fund_types 必须是对象")
        missing_types = sorted(set(INDEX_CATEGORIES) - set(fund_types.keys()))
        if missing_types:
            raise ModelLibraryError(f"模型 {model_id}: fund_types 缺少指数类别 {missing_types}")
        for category in INDEX_CATEGORIES:
            if not isinstance(fund_types.get(category), str) or not fund_types[category].strip():
                raise ModelLibraryError(f"模型 {model_id}: fund_types.{category} 必须是非空字符串")
        risks = model.get("risks")
        if not isinstance(risks, list) or not risks:
            raise ModelLibraryError(f"模型 {model_id}: risks 必须是非空数组")
        for risk_item in risks:
            if not isinstance(risk_item, str) or not risk_item.strip():
                raise ModelLibraryError(f"模型 {model_id}: risks 每项必须是非空字符串")
    for model in models:
        model_id = str(model.get("id", "")).strip()
        conds = model.get("conditional_satellites")
        if conds is None:
            continue
        if not isinstance(conds, list):
            raise ModelLibraryError(f"模型 {model_id}: conditional_satellites 必须是数组")
        for item in conds:
            if not isinstance(item, Mapping):
                raise ModelLibraryError(f"模型 {model_id}: conditional_satellites 每项必须是对象")
            category = item.get("category")
            if category not in CONDITIONAL_INDEX:
                raise ModelLibraryError(
                    f"模型 {model_id}: 条件卫星类别非法 {category!r}（仅支持 {tuple(CONDITIONAL_INDEX)}）"
                )
            expected_code = CONDITIONAL_INDEX[category]["index_code"]
            if item.get("valuation_index") not in (None, expected_code):
                raise ModelLibraryError(
                    f"模型 {model_id}: 条件卫星 {category} 的 valuation_index 应为 {expected_code}"
                )
            sub_key = item.get("sub_key")
            if sub_key is not None and sub_key not in ALLOWED_SUB_KEYS:
                raise ModelLibraryError(f"模型 {model_id}: 条件卫星子类非法 {sub_key!r}")
            max_weight = item.get("max_weight")
            if max_weight is not None:
                if isinstance(max_weight, bool) or not isinstance(max_weight, (int, float)):
                    raise ModelLibraryError(f"模型 {model_id}: 条件卫星 max_weight 必须是数字")
                if float(max_weight) < 0 or float(max_weight) > 1:
                    raise ModelLibraryError(f"模型 {model_id}: 条件卫星 max_weight 必须在 [0,1]")
    missing_targets = [target for target in REQUIRED_TARGETS if target not in targets_seen]
    if missing_targets:
        raise ModelLibraryError(f"模型库缺少目标年化档位: {missing_targets}")


def get_model(model_id: str, library: Mapping[str, Any] | None = None) -> dict[str, Any]:
    data = library if library is not None else load_model_library()
    for model in data["models"]:
        if str(model.get("id")) == str(model_id):
            return _ensure_enriched(model)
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
    return [_ensure_enriched(model) for model in models]


def _format_weight(value: Any) -> str:
    return f"{float(value) * 100:.2f}%"


def format_model_card(model: Mapping[str, Any]) -> str:
    model = _ensure_enriched(model)
    lines: list[str] = []
    lines.append(
        f"[{model['id']}] {model['name']} | 目标年化 {float(model['target_annual_return']):g}% | "
        f"风险 {model['risk_level']} | 建议持有 {model['horizon']}"
    )
    weights = " / ".join(
        f"{category} {_format_weight(model['index_category_weights'][category])}"
        for category in INDEX_CATEGORIES
    )
    lines.append(f"  指数类别权重（名义）: {weights}")
    effective = model.get("effective_index_category_weights") or model["index_category_weights"]
    eff_text = " / ".join(
        f"{category} {_format_weight(effective.get(category, 0))}" for category in INDEX_CATEGORIES
    )
    lines.append(f"  有效指数类别权重: {eff_text}")
    conditions = model.get("conditional_display") or []
    for line in conditions:
        lines.append(f"  条件仓位: {line}")
    if not conditions:
        lines.append("  条件仓位: 无（本模型不配置创业板/科创50条件卫星）")
    cf = model.get("current_forecast") or {}
    target = float(model["target_annual_return"])
    if cf:
        lines.append(f"  目标档位: {target:g}%（命名/目标，非承诺）")
        lines.append(
            f"  当前估值下 10 年预期: 中位 {float(cf['annualized_p50']) * 100:.2f}% | "
            f"p5~p95 {float(cf['annualized_p5']) * 100:.2f}%~{float(cf['annualized_p95']) * 100:.2f}% | "
            f"P(≥目标档位 {target:g}%) {float(cf['prob_target']) * 100:.1f}% | "
            f"10 年末低于本金 {float(cf['prob_below_principal']) * 100:.1f}%"
        )
        lines.append(
            f"  当前估值下 10 年预期波动/最大回撤: {float(cf['expected_volatility']) * 100:.1f}% / "
            f"p50 {float(cf['max_drawdown_p50']) * 100:.1f}% · p95 {float(cf['max_drawdown_p95']) * 100:.1f}%"
        )
        backtest = cf.get("backtest_10y") or {}
        if backtest:
            lines.append(
                f"  10 年真实回测（{backtest.get('start')}~{backtest.get('end')}）: "
                f"年化 {float(backtest['annualized_return']) * 100:+.2f}% | "
                f"波动 {float(backtest['annualized_volatility']) * 100:.1f}% | "
                f"最大回撤 {float(backtest['max_drawdown']) * 100:.1f}%（交叉验证）"
            )
        lines.append(f"  目标档位说明: {cf.get('summary_text', '')}")
    else:
        lines.append(
            f"  当前估值下 10 年预期: {model['expected_annual_return']} | "
            f"波动: {model['expected_volatility']} | "
            f"最大回撤: {model['expected_max_drawdown']}"
        )
    sub = " / ".join(
        f"{key} {_format_weight(value)}"
        for key, value in (model.get("effective_sub_allocation") or model["sub_allocation"]).items()
        if float(value) > 1e-12
    )
    lines.append(f"  有效子类权重: {sub}")
    lines.append(f"  说明: {model['description']}")
    types = "；".join(
        f"{category}: {model['fund_types'][category]}" for category in INDEX_CATEGORIES
    )
    lines.append(f"  指数基金类型: {types}")
    lines.append(f"  风险提示: {'；'.join(str(item) for item in model.get('risks', []))}")
    return "\n".join(lines)


def _catalog_from_portfolio(portfolio: Portfolio) -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    for fund in portfolio.funds:
        is_default = fund.code == DEFAULT_DIVIDEND_FUND_CODE
        catalog.append(
            {
                "code": fund.code,
                "name": fund.name,
                "category": fund.category,
                "default_for": list(DEFAULT_DIVIDEND_FOR) if is_default else [],
                "role": "default" if is_default else None,
            }
        )
    return catalog


def _candidate_default_keys(candidate: Mapping[str, Any]) -> set[str]:
    raw = candidate.get("default_for")
    keys: set[str] = set()
    if isinstance(raw, (list, tuple, set)):
        keys.update(str(item) for item in raw)
    elif isinstance(raw, str) and raw.strip():
        keys.update(part for part in raw.replace(";", ",").split(",") if part.strip())
    if str(candidate.get("role") or "") == "default":
        keys.update(DEFAULT_DIVIDEND_FOR)
    return keys


def _is_default_for_sub(candidate: Mapping[str, Any], sub_key: str) -> bool:
    keys = _candidate_default_keys(candidate)
    if not keys:
        return False
    if sub_key in keys:
        return True
    if sub_key in DEFAULT_DIVIDEND_SUB_KEYS:
        return any(key in keys for key in DEFAULT_DIVIDEND_SUB_KEYS)
    return False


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
        if category_weight > cap + 1e-12:
            warnings.append(
                f"类别可用基金仅 1 只，单只基金权重 {category_weight:.2%} 超过 {cap:.0%} 建议上限"
            )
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
        raw = {i: remaining * max(scores[i], 1e-12) / total_score for i in active}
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


def _matches_specific_sub(candidate: Mapping[str, Any], aliases: Sequence[str]) -> bool:
    text = (
        str(candidate.get("sub_type") or "")
        + " "
        + str(candidate.get("name") or "")
        + " "
        + str(candidate.get("tracking_index") or "")
        + " "
        + str(candidate.get("index_name") or "")
    ).lower()
    return any(alias.lower() in text for alias in aliases)


def _build_index_portfolio_from_pool(
    model: Mapping[str, Any],
    pool: Mapping[str, Any],
    *,
    nav_data: Mapping[str, NavSeries] | None = None,
    total_assets: float = TOTAL_ASSETS_DEFAULT,
    disclaimer: str = "",
    placeholder_note: str = "",
    max_single_fund_weight: float = MAX_SINGLE_FUND_WEIGHT,
    from_pool: bool = True,
) -> dict[str, Any]:
    model_id = str(model["id"])
    categories_pool = {
        category: _pool_category_candidates(pool, category)
        for category in INDEX_CATEGORIES
    }
    sub_allocation = {
        str(key): float(value)
        for key, value in (model.get("effective_sub_allocation") or model.get("sub_allocation") or {}).items()
        if float(value) > 1e-12
    }
    if not sub_allocation:
        sub_allocation = {
            str(key): float(value)
            for key, value in (model.get("effective_index_category_weights") or model.get("index_category_weights") or {}).items()
            if float(value) > 1e-12
        }

    warnings: list[str] = []
    accumulation: dict[str, dict[str, Any]] = {}
    mapping_records: list[dict[str, Any]] = []
    if not from_pool:
        warnings.append(
            "未提供基金池：按 NAV 数据中的指数基金类别映射（同类别等权），未做指数子类优选；"
            "建议使用 --pool 传入指数基金池以按指数类别/子类匹配"
        )

    def add_weight(candidate: Mapping[str, Any], weight: float) -> None:
        code = str(candidate.get("fund_code") or candidate.get("code"))
        if code not in accumulation:
            accumulation[code] = {"candidate": dict(candidate), "weight": 0.0}
        accumulation[code]["weight"] += float(weight)

    def fallback_candidates() -> list[dict[str, Any]]:
        for cat in EQUITY_INDEX_CATEGORIES:
            if categories_pool.get(cat):
                return categories_pool[cat]
        for cat in INDEX_CATEGORIES:
            if categories_pool.get(cat):
                return categories_pool[cat]
        return []

    for sub_key, sub_weight in sub_allocation.items():
        chosen: list[dict[str, Any]] = []
        fallback = False
        target_desc = sub_key
        if sub_key in INDEX_CATEGORIES:
            chosen = categories_pool.get(sub_key, [])
            target_desc = sub_key
            if not chosen:
                if sub_key == "黄金指数" and categories_pool.get("货币指数"):
                    chosen = categories_pool["货币指数"]
                    warnings.append(
                        f"基金池/NAV 数据缺少指数类别「黄金指数」，5% 避险卫星按防御回退至货币指数"
                    )
                else:
                    fallback = True
                    chosen = fallback_candidates()
                    if chosen:
                        warnings.append(
                            f"基金池/NAV 数据缺少指数类别「{sub_key}」，已按可用权益指数类别回退分配该 {sub_weight:.2%} 权重"
                        )
        elif sub_key in SPECIFIC_SUB_TARGETS:
            target_category, aliases = SPECIFIC_SUB_TARGETS[sub_key]
            maybe_category = categories_pool.get(target_category, [])
            chosen = [
                candidate
                for candidate in maybe_category
                if _matches_specific_sub(candidate, aliases)
            ]
            if not chosen and maybe_category:
                fallback = True
                chosen = maybe_category
                warnings.append(
                    f"基金池未包含子类「{sub_key}」对应基金，已按指数类别「{target_category}」回退分配"
                )
            elif not chosen:
                if sub_key in ("创业板指", "科创50") and categories_pool.get("货币指数"):
                    fallback = True
                    chosen = categories_pool["货币指数"]
                    warnings.append(
                        f"基金池/NAV 数据缺少条件卫星「{sub_key}」对应类别，按未触发处理回退至货币指数"
                    )
                else:
                    fallback = True
                    chosen = fallback_candidates()
                    if chosen:
                        warnings.append(
                            f"基金池/NAV 数据缺少指数类别「{target_category}」或子类「{sub_key}」，已按可用权益指数类别回退分配"
                        )
        else:
            # 未知子类按指数类别或权益回退
            fallback = True
            chosen = categories_pool.get(sub_key) or fallback_candidates()
            if chosen:
                warnings.append(
                    f"未识别的子类「{sub_key}」，已按可用指数类别回退分配"
                )
        if not chosen:
            raise ModelLibraryError(
                f"基金池/NAV 数据中没有可用的指数基金，无法生成模型组合 {model_id} 的子类「{sub_key}」"
            )
        # 默认首选标的：模型红利/红利低波配置优先映射到 021550.OF（如基金池/NAV 中存在），
        # 原场内 ETF（510880/512890/515080）保留在基金池作为备选/对比，不删除历史数据。
        default_chosen = [item for item in chosen if _is_default_for_sub(item, sub_key)]
        if default_chosen:
            chosen = default_chosen
        if sub_key in SPECIFIC_SUB_TARGETS:
            cap = max(max_single_fund_weight, sub_weight)
        else:
            cap = max_single_fund_weight
        weights, alloc_warnings = _allocate_category_weights(sub_weight, chosen, cap)
        warnings.extend(alloc_warnings)
        for candidate, weight in zip(chosen, weights):
            add_weight(candidate, weight)
        mapping_records.append(
            {
                "sub_key": sub_key,
                "target_weight": round(sub_weight, 8),
                "funds": [
                    str(candidate.get("fund_code") or candidate.get("code"))
                    for candidate in chosen
                ],
                "fallback": fallback,
            }
        )

    if not accumulation:
        raise ModelLibraryError(f"未能为模型组合 {model_id} 分配任何指数基金")
    codes = list(accumulation.keys())
    total_weight = sum(accumulation[code]["weight"] for code in codes)
    if total_weight <= 0:
        raise ModelLibraryError(f"模型组合 {model_id} 的目标权重合计必须大于 0")
    funds: list[dict[str, Any]] = []
    for index, code in enumerate(codes):
        candidate = accumulation[code]["candidate"]
        weight = accumulation[code]["weight"] / total_weight
        if index == len(codes) - 1:
            weight = round(1.0 - sum(f["target_weight"] for f in funds), 8)
        else:
            weight = round(weight, 8)
        latest_nav = _candidate_latest_nav(candidate, code, nav_data)
        if latest_nav is None:
            raise ModelLibraryError(
                f"指数基金 {code} 缺少最新净值（latest_nav），无法计算份额；请提供 --nav 或重新生成基金池"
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
        raise ModelLibraryError("由指数基金池生成的模型组合目标权重合计不等于 100%")
    return {
        "name": f"模型组合 {model_id} · {model['name']}",
        "base_currency": "CNY",
        "model_id": model_id,
        "target_annual_return": model["target_annual_return"],
        "risk_level": model["risk_level"],
        "description": model["description"],
        "placeholder_note": placeholder_note,
        "disclaimer": disclaimer,
        "index_category_weights": dict(model.get("index_category_weights") or {}),
        "effective_index_category_weights": dict(model.get("effective_index_category_weights") or model.get("index_category_weights") or {}),
        "sub_allocation": dict(model.get("sub_allocation") or {}),
        "effective_sub_allocation": dict(model.get("effective_sub_allocation") or model.get("sub_allocation") or {}),
        "valuation_conditions": list(model.get("valuation_conditions") or []),
        "conditional_display": list(model.get("conditional_display") or []),
        "valuation_meta": model.get("valuation_meta"),
        "pool_rule": pool.get("rule"),
        "allocation_rule": (
            "仅使用被动指数基金：按模型 index_category_weights / sub_allocation 的指数类别与子类"
            "匹配基金池，同类别/同子类内按综合得分加权（一般单一基金建议上限 35%，模型明确指定的"
            "子类权重如 10d 标普500 40% 除外）；按最新净值与总资产计算份额"
        ),
        "sub_allocation_mapping": mapping_records,
        "warnings": warnings,
        "funds": funds,
    }


def build_model_portfolio(
    model: Mapping[str, Any],
    nav_data: Mapping[str, NavSeries],
    catalog: Sequence[Mapping[str, Any]],
    *,
    total_assets: float = TOTAL_ASSETS_DEFAULT,
    disclaimer: str = "",
    placeholder_note: str = "",
) -> dict[str, Any]:
    """无基金池时按 NAV 数据中的指数类别（同类别等权）生成可分析组合。"""
    if not math.isfinite(total_assets) or total_assets <= 0:
        raise ModelLibraryError("总资产必须为正数")
    categories: dict[str, list[dict[str, Any]]] = {cat: [] for cat in INDEX_CATEGORIES}
    for item in catalog:
        code = str(item.get("code") or item.get("fund_code") or "")
        category = str(item.get("category") or "")
        if not code or category not in INDEX_CATEGORIES or code not in nav_data:
            continue
        series = nav_data[code]
        if not series.navs:
            continue
        is_default_fund = code == DEFAULT_DIVIDEND_FUND_CODE
        categories[category].append(
            {
                "fund_code": code,
                "code": code,
                "name": str(item.get("name", code)),
                "category": category,
                "sub_type": item.get("sub_type") or item.get("tracking_index") or item.get("index_name"),
                "tracking_index": item.get("tracking_index") or item.get("index_name"),
                "index_name": item.get("index_name") or item.get("tracking_index"),
                "default_for": (
                    list(DEFAULT_DIVIDEND_FOR)
                    if is_default_fund
                    else list(item.get("default_for") or [])
                ),
                "role": "default" if is_default_fund else item.get("role"),
                "metrics": {"latest_nav": float(series.navs[-1])},
                "score": 1.0,
                "status": "pass",
            }
        )
    pseudo_pool = {"categories": categories, "rule": None}
    return _build_index_portfolio_from_pool(
        model,
        pseudo_pool,
        nav_data=nav_data,
        total_assets=total_assets,
        disclaimer=disclaimer,
        placeholder_note=placeholder_note,
        from_pool=False,
    )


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
    """从指数基金池生成模型组合：按指数类别/子类匹配并评分加权。"""
    if not math.isfinite(total_assets) or total_assets <= 0:
        raise ModelLibraryError("总资产必须为正数")
    if not isinstance(pool.get("categories"), Mapping):
        raise ModelLibraryError("基金池缺少 categories 对象")
    return _build_index_portfolio_from_pool(
        model,
        pool,
        nav_data=nav_data,
        total_assets=total_assets,
        disclaimer=disclaimer,
        placeholder_note=placeholder_note,
        max_single_fund_weight=max_single_fund_weight,
        from_pool=True,
    )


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
    """导出指数模型组合 JSON；可传入已有 nav_data / catalog_portfolio / pool_data 供 Web 复用。"""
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
                    f"找不到基金类别映射文件: {catalog_file}；请提供包含指数类别信息的组合配置或基金池"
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
        help="查看纯指数基金模型组合推荐并导出为可分析/再平衡的组合配置",
        description="按目标年化收益与风险等级查看只配置被动指数基金的模型组合；支持导出",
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
        help="可选：指数基金池 JSON（由 screen --out 生成）；提供后按指数类别/子类优选基金生成组合",
    )
    parser.add_argument("--total-assets", type=float, default=TOTAL_ASSETS_DEFAULT, help="导出时总资产，默认 100000")
    parser.add_argument("--library", default=None, help="模型库 JSON 路径，默认 data/model_portfolios.json")


def handle_models_command(args: argparse.Namespace) -> int:
    try:
        library = load_model_library(args.library)
        if args.export:
            out_path = args.out or str(Path("data") / "models" / f"{args.export}.json")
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
                    print(f"指数基金池来源: {args.pool}（{portfolio_dict.get('allocation_rule', '')}）")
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
        print("=== 纯指数基金模型组合推荐 ===")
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
