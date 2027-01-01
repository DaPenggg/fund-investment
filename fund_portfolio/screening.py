"""指数基金筛选 / 基金池引擎：被动指数基金硬门槛、同类相对排名、综合打分与相关性去重。"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence
from unicodedata import east_asian_width

from .categories import (
    EQUITY_INDEX_CATEGORIES,
    INDEX_CATEGORIES,
    QDII_INDEX_CATEGORIES,
)
from .data import load_nav_csv
from .metrics import (
    annualized_return,
    annualized_volatility,
    max_drawdown,
    pearson_correlation,
    returns_from_navs,
    sharpe_ratio,
)
from .models import NavSeries

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "data" / "screening_config.json"
DEFAULT_NAV_PATH = ROOT / "data" / "fund_universe_nav.csv"
DEFAULT_METADATA_PATH = ROOT / "data" / "fund_metadata.csv"
DEFAULT_RULES = ("index", "index_strict", "4433", "4433_strict", "all")
DEFAULT_RULE = "index_strict"
CATEGORIES = INDEX_CATEGORIES
WINDOW_ORDER = ("3m", "6m", "1y", "2y", "3y", "5y", "ytd")
REQUIRED_METADATA_FIELDS = (
    "fund_code",
    "name",
    "category",
    "sub_type",
    "is_index",
    "inception_date",
    "scale_billion",
    "fee_rate_pct",
)
DATA_DISCLAIMER = (
    "真实数据来源：天天基金/东方财富（指数基金复权净值与元数据；跟踪误差辅助使用腾讯行情/基准指数），"
    "截至 2026-12-31；仅用于研究演示，不构成投资建议；历史业绩不代表未来。"
)
# 保留兼容别名
SYNTHETIC_DISCLAIMER = DATA_DISCLAIMER


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        key: (dict(value) if isinstance(value, dict) else value)
        for key, value in base.items()
    }
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_screening_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.exists() and not config_path.is_absolute():
        fallback = ROOT / config_path
        if fallback.exists():
            config_path = fallback
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"找不到筛选配置文件: {config_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"筛选配置不是合法 JSON ({config_path}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("筛选配置顶层必须是对象")
    return data


def resolve_config(config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    base = load_screening_config()
    if config is None:
        return base
    return _deep_merge(base, config)


def _parse_float(value: str | None, field: str, context: str) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError(f"{context}: 字段 {field} 不是数字: {text!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{context}: 字段 {field} 不是有限数字: {text!r}")
    return number


def _parse_bool(value: str | None) -> bool:
    return str(value or "").strip().lower() in ("true", "1", "yes", "y", "t")


def _is_otc_candidate(candidate: Mapping[str, Any]) -> bool:
    """场外联接/场外指数基金：单独通道，不套用场内 ETF 折溢价/流动性/相关性去重规则。"""
    return bool(candidate.get("is_otc")) or str(
        candidate.get("screening_channel") or ""
    ) == "otc_feeder"


def _is_default_candidate(candidate: Mapping[str, Any]) -> bool:
    """默认红利首选标的（如 021550.OF）：default_for 非空或 role=default。"""
    defaults = candidate.get("default_for")
    return bool(defaults) or str(candidate.get("role") or "") == "default"


def load_fund_metadata(path: str | Path) -> list[dict[str, Any]]:
    """读取指数基金元数据 CSV，解析数字/布尔/日期字段；仅允许指数类别。"""
    file_path = Path(path)
    try:
        handle = file_path.open("r", encoding="utf-8-sig", newline="")
    except FileNotFoundError as exc:
        raise ValueError(f"找不到基金元数据文件: {file_path}") from exc
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    with handle:
        reader = csv.DictReader(handle)
        fields = set(reader.fieldnames or [])
        missing = [field for field in REQUIRED_METADATA_FIELDS if field not in fields]
        if missing:
            raise ValueError(f"基金元数据 CSV 缺少字段: {missing}")
        for line_no, row in enumerate(reader, start=2):
            code = str(row.get("fund_code", "")).strip()
            if not code:
                raise ValueError(f"基金元数据第 {line_no} 行 fund_code 为空")
            if code in seen:
                raise ValueError(f"基金元数据第 {line_no} 行 fund_code 重复: {code}")
            seen.add(code)
            category = str(row.get("category", "")).strip()
            if category not in INDEX_CATEGORIES:
                raise ValueError(
                    f"基金元数据第 {line_no} 行 category 非法: {category!r}"
                    f"（仅允许指数类别 {INDEX_CATEGORIES}）"
                )
            context = f"基金元数据第 {line_no} 行 ({code})"
            inception_text = str(row.get("inception_date", "")).strip()
            inception: date | None = None
            if inception_text:
                try:
                    inception = date.fromisoformat(inception_text)
                except ValueError as exc:
                    raise ValueError(
                        f"{context}: inception_date 非法: {inception_text!r}"
                    ) from exc
            tracking_index = str(row.get("tracking_index", "") or "").strip() or None
            index_name = str(row.get("index_name", "") or "").strip() or tracking_index
            record: dict[str, Any] = {
                "fund_code": code,
                "code": code,
                "name": str(row.get("name", "")).strip() or code,
                "category": category,
                "sub_type": str(row.get("sub_type", "")).strip(),
                "is_index": _parse_bool(row.get("is_index")),
                "tracking_index": tracking_index,
                "index_name": index_name,
                "inception_date": inception.isoformat() if inception else None,
                "scale_billion": _parse_float(row.get("scale_billion"), "scale_billion", context),
                "fee_rate_pct": _parse_float(row.get("fee_rate_pct"), "fee_rate_pct", context),
                "manager_name": str(row.get("manager_name", "") or "").strip() or None,
                "manager_tenure_years": _parse_float(
                    row.get("manager_tenure_years"), "manager_tenure_years", context
                ),
                "manager_fund_count": _parse_float(
                    row.get("manager_fund_count"), "manager_fund_count", context
                ),
                "company": str(row.get("company", "") or "").strip() or None,
                "tracking_error_pct": _parse_float(
                    row.get("tracking_error_pct"), "tracking_error_pct", context
                ),
                "institutional_holding_pct": _parse_float(
                    row.get("institutional_holding_pct"), "institutional_holding_pct", context
                ),
                "turnover_pct": _parse_float(row.get("turnover_pct"), "turnover_pct", context),
                "premium_discount_pct": _parse_float(
                    row.get("premium_discount_pct"), "premium_discount_pct", context
                ),
            }
            if "liquidity_million" in fields:
                record["liquidity_million"] = _parse_float(
                    row.get("liquidity_million"), "liquidity_million", context
                )
            # 可选字段：场外联接基金专属通道 / 默认标的标记 / 场外费率
            record["fund_type"] = str(row.get("fund_type", "") or "").strip() or None
            for pct_field in ("management_fee_pct", "custody_fee_pct", "sales_service_fee_pct"):
                if pct_field in fields:
                    record[pct_field] = _parse_float(row.get(pct_field), pct_field, context)
            if "tracking_index_code" in fields:
                record["tracking_index_code"] = (
                    str(row.get("tracking_index_code", "") or "").strip() or None
                )
            if "is_otc" in fields:
                record["is_otc"] = _parse_bool(row.get("is_otc"))
            if "screening_channel" in fields:
                record["screening_channel"] = (
                    str(row.get("screening_channel", "") or "").strip() or None
                )
            if "role" in fields:
                record["role"] = str(row.get("role", "") or "").strip() or None
            if "default_for" in fields:
                raw_default = str(row.get("default_for", "") or "").strip()
                defaults = [
                    item.strip()
                    for item in re.split(r"[;,|/、\s]+", raw_default)
                    if item.strip()
                ]
                record["default_for"] = defaults
            records.append(record)
    return records


def _round_or_none(value: float | None, digits: int = 6) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def compute_fund_metrics(
    nav_series: NavSeries,
    *,
    as_of: date | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """计算单只指数基金的业绩/风险指标、各窗口收益与波动/回撤等。"""
    effective = resolve_config(config) if config is not None else load_screening_config()
    risk_free_rate = float(effective.get("risk_free_rate", 0.02))
    windows_days = effective["ranking"]["windows_days"]
    pairs = [
        (day, nav)
        for day, nav in zip(nav_series.dates, nav_series.navs)
        if as_of is None or day <= as_of
    ]
    if len(pairs) < 2:
        return {
            "history_days": len(pairs),
            "latest_nav": pairs[-1][1] if pairs else None,
            "as_of": pairs[-1][0].isoformat() if pairs else None,
            "returns": {window: None for window in WINDOW_ORDER},
            "annualized_return": None,
            "annualized_volatility": None,
            "max_drawdown": None,
            "sharpe": None,
            "calmar": None,
            "stability": None,
        }
    dates = [pair[0] for pair in pairs]
    navs = [pair[1] for pair in pairs]
    latest_date = dates[-1]
    latest_nav = navs[-1]
    returns = returns_from_navs(navs)
    n_navs = len(navs)

    window_returns: dict[str, float | None] = {}
    for window in WINDOW_ORDER:
        if window == "ytd":
            prior_index = None
            for i, day in enumerate(dates):
                if day.year < latest_date.year:
                    prior_index = i
                else:
                    break
            base_nav = navs[prior_index] if prior_index is not None else navs[0]
            window_returns[window] = _round_or_none(latest_nav / base_nav - 1.0)
        else:
            days = int(windows_days[window])
            if n_navs - 1 >= days:
                start_nav = navs[n_navs - 1 - days]
                window_returns[window] = _round_or_none(latest_nav / start_nav - 1.0)
            else:
                window_returns[window] = None

    try:
        ann_return = annualized_return(navs, 252)
    except ValueError:
        ann_return = None
    ann_vol = annualized_volatility(returns, 252)
    mdd = max_drawdown(navs)
    sharpe = (
        sharpe_ratio(ann_return, ann_vol, risk_free_rate)
        if ann_return is not None and ann_vol > 0
        else None
    )
    calmar = (ann_return / mdd) if ann_return is not None and mdd > 1e-12 else None
    stability = sum(1 for value in returns if value > 0) / len(returns) if returns else 0.0
    return {
        "history_days": n_navs,
        "latest_nav": latest_nav,
        "as_of": latest_date.isoformat(),
        "returns": window_returns,
        "annualized_return": _round_or_none(ann_return),
        "annualized_volatility": _round_or_none(ann_vol),
        "max_drawdown": _round_or_none(mdd),
        "sharpe": _round_or_none(sharpe),
        "calmar": _round_or_none(calmar),
        "stability": _round_or_none(stability),
    }


def _strict_cfg(config: Mapping[str, Any]) -> Mapping[str, Any]:
    return (config.get("ranking") or {}).get("strict") or {}


def _scale_limits(category: str, config: Mapping[str, Any], strict: bool) -> tuple[float, float]:
    if strict:
        strict_cfg = _strict_cfg(config)
        low = float(strict_cfg.get("min_scale_billion", config["scale_billion"]["min"]))
        high = float(strict_cfg.get("max_scale_billion", config["scale_billion"]["max"]))
        if category == "货币指数":
            low = max(low, float(strict_cfg.get("scale_money_min", 20.0)))
        return low, high
    base_cfg = config["scale_billion"]
    override = (base_cfg.get("by_category") or {}).get(category) or {}
    low = float(override.get("min", base_cfg["min"]))
    high = float(override.get("max", base_cfg["max"]))
    return low, high


def max_fee_for(category: str, config: Mapping[str, Any], strict: bool = False) -> float:
    if strict:
        strict_fees = _strict_cfg(config).get("fee_max_pct") or {}
        if category in strict_fees:
            return float(strict_fees[category])
    fees = config.get("fees_max_pct") or {}
    return float(fees.get(category, 0.8))


def tracking_error_limit(
    category: str, config: Mapping[str, Any], strict: bool = False
) -> float | None:
    te_cfg = config.get("tracking_error") or {}
    key = "strict_max_pct" if strict else "max_pct"
    limits = te_cfg.get(key) or te_cfg.get("max_pct") or {}
    value = limits.get(category)
    if value is None:
        return None
    return float(value)


def premium_sane_limit(config: Mapping[str, Any]) -> float:
    return float((config.get("premium_discount") or {}).get("sane_limit_pct", 10.0))


def premium_discount_limit(config: Mapping[str, Any], strict: bool = False) -> float:
    cfg = config.get("premium_discount") or {}
    if strict:
        return float(cfg.get("strict_max_abs_pct", cfg.get("max_abs_pct", 6.0)))
    return float(cfg.get("max_abs_pct", 6.0))


def evaluate_hard_filters(
    candidate: Mapping[str, Any],
    config: Mapping[str, Any],
    as_of_date: date,
    *,
    strict: bool = False,
) -> list[str]:
    """执行指数基金硬性门槛，返回不通过原因列表（空列表表示通过）。"""
    reasons: list[str] = []
    category = str(candidate.get("category") or "")
    metrics = candidate.get("metrics") or {}

    if not bool(candidate.get("is_index")):
        reasons.append("非指数基金：仅筛选被动指数基金/ETF/联接/QDII指数/债券指数/货币或同业存单指数")
    if category not in INDEX_CATEGORIES:
        reasons.append(f"指数类别非法: {category}（需为 {INDEX_CATEGORIES} 之一）")

    otc_feeder = bool(candidate.get("is_otc")) or candidate.get("screening_channel") == "otc_feeder"
    min_inception = float(
        _strict_cfg(config).get("min_inception_years", config["min_inception_years"])
        if strict
        else config["min_inception_years"]
    )
    inception_raw = candidate.get("inception_date")
    if not inception_raw:
        reasons.append("缺少成立日期")
    else:
        try:
            inception = date.fromisoformat(str(inception_raw))
        except ValueError:
            reasons.append(f"成立日期非法: {inception_raw}")
        else:
            age_years = (as_of_date - inception).days / 365.25
            # 场外联接基金单独通道：不套用 ETF 3 年成立门槛（021550 成立于 2024-07-19）
            if not otc_feeder and age_years < min_inception:
                reasons.append(f"成立时间不足 {min_inception:g} 年（当前 {age_years:.2f} 年）")

    history_days = int(metrics.get("history_days") or 0)
    min_history = int(
        _strict_cfg(config).get("min_history_days", config["min_history_days"])
        if strict
        else config["min_history_days"]
    )
    if history_days <= 0:
        reasons.append("缺少净值数据")
    elif not otc_feeder and history_days < min_history:
        reasons.append(f"历史净值数据不足（{history_days} < {min_history} 个交易日）")

    scale = candidate.get("scale_billion")
    if scale is None:
        reasons.append("缺少规模数据")
    else:
        low, high = _scale_limits(category, config, strict)
        scale_value = float(scale)
        if scale_value < low:
            reasons.append(f"规模 {scale_value:.2f} 亿低于下限 {low:g} 亿")
        elif scale_value > high:
            reasons.append(f"规模 {scale_value:.2f} 亿超过上限 {high:g} 亿")

    fee = candidate.get("fee_rate_pct")
    if fee is None:
        reasons.append("缺少费率数据")
    else:
        fee_max = max_fee_for(category, config, strict)
        if float(fee) > fee_max:
            reasons.append(f"费率 {float(fee):.2f}% 高于上限 {fee_max:g}%")

    te = candidate.get("tracking_error_pct")
    te_limit = tracking_error_limit(category, config, strict)
    if te is not None and te_limit is not None:
        te_value = float(te)
        if te_value > te_limit:
            qdii_note = "（QDII 放宽）" if category in QDII_INDEX_CATEGORIES else ""
            reasons.append(
                f"跟踪误差 {te_value:.2f}% 超过上限 {te_limit:g}%{qdii_note}"
            )
    # 跟踪误差缺失（如海外/债券/货币/部分红利）时标注 N/A，不因空值误杀

    premium = candidate.get("premium_discount_pct")
    if premium is not None and not otc_feeder:
        abs_premium = abs(float(premium))
        sane_limit = premium_sane_limit(config)
        if abs_premium <= sane_limit:
            premium_max = premium_discount_limit(config, strict)
            if abs_premium > premium_max:
                reasons.append(
                    f"折溢价 {float(premium):.2f}% 超出 ±{premium_max:g}% 约束"
                )
        # 超过 sane_limit 的折溢价视为价格/复权净值口径异常，不参与硬门槛

    turnover = candidate.get("turnover_pct")
    min_turnover = (config.get("liquidity") or {}).get("min_turnover_pct")
    if min_turnover is not None and turnover is not None and float(turnover) < float(min_turnover):
        reasons.append(f"流动性/换手率 {float(turnover):.2f}% 低于下限 {float(min_turnover):g}%")

    return reasons


def quantile_cutoff(peer_count: int, fraction: float) -> int:
    """返回前 fraction 分位对应的最大名次（1-based，至少 1）。"""
    if peer_count <= 0:
        return 0
    return max(1, int(math.ceil(peer_count * float(fraction) - 1e-12)))


def evaluate_4433_ranking(
    code: str,
    returns_by_fund: Mapping[str, Mapping[str, float | None]],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """可选的指数同类相对排名（4433 窗口）：1y/2y/3y/5y/YTD 前 1/4，6m/3m 前 1/3。"""
    ranking_cfg = config["ranking"]
    quarter_windows = list(ranking_cfg["quarter_windows"])
    third_windows = list(ranking_cfg["third_windows"])
    windows = quarter_windows + [w for w in third_windows if w not in quarter_windows]
    details: list[dict[str, Any]] = []
    reasons: list[str] = []
    notes: list[str] = []
    evaluated = 0
    for window in windows:
        value = (returns_by_fund.get(code) or {}).get(window)
        if value is None:
            note = f"缺少 {window} 收益数据，已跳过该窗口排名"
            notes.append(note)
            details.append(
                {
                    "window": window,
                    "value": None,
                    "rank": None,
                    "peer_count": None,
                    "cutoff": None,
                    "passed": None,
                    "note": note,
                }
            )
            continue
        peer_values = [
            float(fund_returns[window])
            for fund_returns in returns_by_fund.values()
            if fund_returns.get(window) is not None
        ]
        count = len(peer_values)
        if count <= 1:
            rank = 1
            cutoff = 1
            passed = True
            fraction = (
                float(ranking_cfg["quarter_fraction"])
                if window in quarter_windows
                else float(ranking_cfg["third_fraction"])
            )
        else:
            rank = 1 + sum(
                1 for peer_value in peer_values if peer_value > float(value) + 1e-12
            )
            fraction = (
                float(ranking_cfg["quarter_fraction"])
                if window in quarter_windows
                else float(ranking_cfg["third_fraction"])
            )
            cutoff = quantile_cutoff(count, fraction)
            passed = rank <= cutoff
        evaluated += 1
        details.append(
            {
                "window": window,
                "value": round(float(value), 6),
                "rank": rank,
                "peer_count": count,
                "cutoff": cutoff,
                "fraction": fraction,
                "passed": passed,
            }
        )
        if not passed:
            fraction_text = "1/4" if window in quarter_windows else "1/3"
            reasons.append(
                f"同类排名不满足: {window} 收益 {float(value):.2%} 排名 {rank}/{count}，"
                f"需在前 {fraction_text}（名次 <= {cutoff}）"
            )
    if evaluated == 0:
        reasons.append("无可用排名窗口（历史净值数据不足）")
    return {
        "passed": len(reasons) == 0,
        "windows": details,
        "reasons": reasons,
        "notes": notes,
        "evaluated_windows": evaluated,
    }


evaluate_index_ranking = evaluate_4433_ranking


def _percentile_score(value: float, peers: Sequence[float], higher_is_better: bool) -> float:
    clean = [float(item) for item in peers if item is not None and math.isfinite(float(item))]
    if len(clean) <= 1:
        return 50.0
    if higher_is_better:
        better = sum(1 for item in clean if item < float(value) - 1e-12)
    else:
        better = sum(1 for item in clean if item > float(value) + 1e-12)
    equal = sum(1 for item in clean if abs(item - float(value)) <= 1e-12)
    return (better + 0.5 * (equal - 1)) / (len(clean) - 1) * 100.0


def _component_values(
    candidate: Mapping[str, Any], config: Mapping[str, Any] | None = None
) -> dict[str, float | None]:
    metrics = candidate["metrics"]
    returns = metrics.get("returns") or {}
    premium = candidate.get("premium_discount_pct")
    premium_value: float | None = None
    if premium is not None and abs(float(premium)) <= premium_sane_limit(config or {}):
        premium_value = abs(float(premium))
    return {
        "sharpe": metrics.get("sharpe"),
        "calmar": metrics.get("calmar"),
        "return_1y": returns.get("1y"),
        "max_drawdown": metrics.get("max_drawdown"),
        "stability": metrics.get("stability"),
        "tracking_error_pct": candidate.get("tracking_error_pct"),
        "fee_rate_pct": candidate.get("fee_rate_pct"),
        "premium_discount_pct": premium_value,
        "scale_billion": candidate.get("scale_billion"),
        "turnover_pct": candidate.get("turnover_pct"),
    }


def compute_composite_scores(
    candidates: Sequence[dict[str, Any]], config: Mapping[str, Any]
) -> None:
    """为指数基金候选计算确定性综合得分（0-100，按同类指数类别百分位加权）。"""
    weights = {key: float(value) for key, value in config["score_weights"].items()}
    lower_is_better = {
        "max_drawdown",
        "fee_rate_pct",
        "tracking_error_pct",
        "premium_discount_pct",
    }
    by_category: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        by_category.setdefault(str(candidate["category"]), []).append(candidate)
    for _category, group in by_category.items():
        component_values = {id(item): _component_values(item, config) for item in group}
        peer_values: dict[str, list[float]] = {}
        for component in weights:
            peer_values[component] = [
                float(values[component])
                for values in component_values.values()
                if values.get(component) is not None
                and math.isfinite(float(values[component]))
            ]
        for candidate in group:
            values = component_values[id(candidate)]
            total_weight = 0.0
            weighted = 0.0
            components: dict[str, float] = {}
            for component, weight in weights.items():
                value = values.get(component)
                if value is None or not math.isfinite(float(value)):
                    continue
                if not peer_values.get(component):
                    continue
                component_score = _percentile_score(
                    float(value),
                    peer_values[component],
                    higher_is_better=component not in lower_is_better,
                )
                components[component] = round(component_score, 4)
                weighted += weight * component_score
                total_weight += weight
            score = weighted / total_weight if total_weight > 0 else 0.0
            candidate["score"] = round(max(0.0, min(100.0, score)), 2)
            candidate["score_components"] = components


def _returns_by_date(nav_series: NavSeries) -> dict[date, float]:
    mapping: dict[date, float] = {}
    for index in range(1, len(nav_series.dates)):
        if nav_series.navs[index - 1] > 0:
            mapping[nav_series.dates[index]] = (
                nav_series.navs[index] / nav_series.navs[index - 1] - 1.0
            )
    return mapping


def pairwise_correlation(
    returns_map_a: Mapping[date, float],
    returns_map_b: Mapping[date, float],
    window_days: int = 252,
) -> float | None:
    common = sorted(set(returns_map_a) & set(returns_map_b))[-window_days:]
    if len(common) < 3:
        return None
    series_a = [returns_map_a[day] for day in common]
    series_b = [returns_map_b[day] for day in common]
    corr = pearson_correlation(series_a, series_b)
    return _round_or_none(corr, 6)


def compute_correlation_matrix(
    nav_data: Mapping[str, NavSeries],
    codes: Sequence[str],
    window_days: int = 252,
) -> dict[str, Any]:
    return_maps: dict[str, dict[date, float]] = {}
    for code in codes:
        if code in nav_data:
            return_maps[code] = _returns_by_date(nav_data[code])
    matrix: list[list[float | None]] = []
    for code_i in codes:
        row: list[float | None] = []
        for code_j in codes:
            if code_i == code_j:
                row.append(1.0 if code_i in return_maps else None)
            elif code_i in return_maps and code_j in return_maps:
                row.append(
                    pairwise_correlation(return_maps[code_i], return_maps[code_j], window_days)
                )
            else:
                row.append(None)
        matrix.append(row)
    return {"codes": list(codes), "matrix": matrix, "window_days": window_days}


def deduplicate_by_correlation(
    candidates: Sequence[dict[str, Any]],
    nav_data: Mapping[str, NavSeries],
    config: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """同类指数基金内相关性 > 阈值时保留综合得分高者。"""
    corr_cfg = config["correlation"]
    threshold = float(corr_cfg["threshold"])
    window_days = int(corr_cfg["window_days"])
    removed: list[dict[str, Any]] = []
    hints: list[str] = []
    if not bool(corr_cfg.get("enabled", True)):
        return list(candidates), removed, hints
    return_maps = {
        code: _returns_by_date(series)
        for code, series in nav_data.items()
        if len(series.navs) >= 2
    }
    selected: list[dict[str, Any]] = []
    by_category: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        by_category.setdefault(str(candidate["category"]), []).append(candidate)
    for category in INDEX_CATEGORIES:
        group = by_category.get(category, [])
        group_sorted = sorted(
            group,
            key=lambda item: (
                0 if _is_default_candidate(item) else 1,
                -float(item.get("score", 0.0)),
                str(item.get("fund_code")),
            ),
        )
        chosen: list[dict[str, Any]] = []
        for candidate in group_sorted:
            code = str(candidate.get("fund_code") or candidate.get("code"))
            if _is_otc_candidate(candidate):
                # 场外联接基金单独通道：不参与场内 ETF 相关性去重，保留作为默认/对比标的
                chosen.append(candidate)
                continue
            conflict: tuple[str, float] | None = None
            for existing in chosen:
                if _is_otc_candidate(existing):
                    continue
                existing_code = str(existing.get("fund_code") or existing.get("code"))
                if code not in return_maps or existing_code not in return_maps:
                    continue
                corr = pairwise_correlation(
                    return_maps[code], return_maps[existing_code], window_days
                )
                if corr is not None and corr > threshold:
                    conflict = (existing_code, corr)
                    break
            if conflict is not None:
                existing_code, corr = conflict
                reason = (
                    f"组合层相关性去重: 与已选基金 {existing_code} 相关系数 {corr:.2f} "
                    f"> 阈值 {threshold:g}，保留得分更高者"
                )
                candidate.setdefault("reasons", []).append(reason)
                candidate["status"] = "reject"
                removed.append(
                    {
                        "fund_code": code,
                        "name": candidate.get("name"),
                        "category": category,
                        "score": candidate.get("score"),
                        "conflict_with": existing_code,
                        "correlation": corr,
                        "reason": reason,
                    }
                )
                hints.append(
                    f"{category}: {code} 与 {existing_code} 相关性 {corr:.2f} 超过 {threshold:g}，已去重并保留 {existing_code}"
                )
            else:
                chosen.append(candidate)
        selected.extend(chosen)
    selected.sort(
        key=lambda item: (
            INDEX_CATEGORIES.index(str(item["category"])),
            0 if _is_default_candidate(item) else 1,
            -float(item.get("score", 0.0)),
            str(item.get("fund_code")),
        )
    )
    return selected, removed, hints


def screen_funds(
    nav_data: Mapping[str, NavSeries],
    metadata: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any] | None = None,
    rule: str = DEFAULT_RULE,
    category: str | None = None,
    top_n: int | None = None,
) -> dict[str, Any]:
    """执行指数基金筛选，返回按指数类别分组的通过/拒绝结果、指标与相关性矩阵。"""
    if rule not in DEFAULT_RULES:
        raise ValueError(f"未知筛选规则: {rule}（支持 {DEFAULT_RULES}）")
    if category is not None and category not in INDEX_CATEGORIES:
        raise ValueError(f"未知指数类别: {category}（支持 {INDEX_CATEGORIES}）")
    effective = resolve_config(config)
    as_of_raw = effective.get("as_of")
    if as_of_raw:
        try:
            as_of_date = date.fromisoformat(str(as_of_raw))
        except ValueError as exc:
            raise ValueError(f"筛选配置 as_of 非法: {as_of_raw!r}") from exc
    else:
        latest_dates = [series.dates[-1] for series in nav_data.values() if series.dates]
        as_of_date = max(latest_dates) if latest_dates else date.today()

    selected_metadata = [
        dict(item)
        for item in metadata
        if category is None or str(item.get("category")) == category
    ]
    candidates: list[dict[str, Any]] = []
    for meta in selected_metadata:
        code = str(meta.get("fund_code") or meta.get("code"))
        series = nav_data.get(code)
        if series is not None:
            metrics = compute_fund_metrics(series, as_of=as_of_date, config=effective)
        else:
            metrics = compute_fund_metrics(
                NavSeries(code=code, dates=[], navs=[]), as_of=as_of_date, config=effective
            )
        candidate = dict(meta)
        candidate["fund_code"] = code
        candidate["code"] = code
        candidate["category"] = str(meta["category"])
        candidate["metrics"] = metrics
        candidate["reasons"] = []
        candidate["pass_reasons"] = []
        candidate["ranking"] = None
        candidate["status"] = "pass"
        candidate["score"] = 0.0
        if _is_otc_candidate(candidate):
            candidate["screening_channel"] = "otc_feeder"
            candidate["etf_rules_applicable"] = False
            candidate["channel_note"] = (
                "场外联接基金专属通道：不套用 ETF 3 年成立/750 日历史门槛与场内折溢价、换手率规则；"
                "保留被动指数、规模、费率校验；历史仅约 2.5 年，指标与得分仅按可得短窗口参考，不冒充 10 年历史。"
            )
            candidate["score_scope_note"] = "场外联接基金得分仅按可得短窗口指标参考，非 ETF 同口径长期排名。"
        if candidate.get("tracking_error_pct") is None:
            candidate["tracking_error_note"] = "N/A（数据源暂无跟踪误差）"
        premium_value = candidate.get("premium_discount_pct")
        if premium_value is not None and abs(float(premium_value)) > premium_sane_limit(effective):
            candidate["premium_data_note"] = (
                "折溢价数值异常（疑似价格/复权净值口径差异），筛选与打分已忽略"
            )
        candidates.append(candidate)

    use_strict = rule in ("index_strict", "4433_strict")
    for candidate in candidates:
        reasons = evaluate_hard_filters(
            candidate, effective, as_of_date, strict=use_strict
        )
        if not reasons:
            candidate["pass_reasons"].append("指数硬性门槛通过")
            if use_strict and not _is_otc_candidate(candidate):
                candidate["pass_reasons"].append("指数严选门槛通过")
            if _is_otc_candidate(candidate):
                candidate["pass_reasons"].append(
                    "场外联接基金专属通道（2024-07-19 成立，历史约 2.5 年；不套用 ETF 3 年/750 日门槛）"
                )
        else:
            candidate["reasons"].extend(reasons)

    if rule in ("4433", "4433_strict"):
        returns_by_category: dict[str, dict[str, dict[str, float | None]]] = {}
        for cat in INDEX_CATEGORIES:
            eligible = [
                item
                for item in candidates
                if item["category"] == cat and not item["reasons"]
            ]
            returns_by_category[cat] = {
                str(item["fund_code"]): dict(item["metrics"].get("returns") or {})
                for item in eligible
            }
        for candidate in candidates:
            if candidate["reasons"]:
                continue
            cat = candidate["category"]
            ranking = evaluate_4433_ranking(
                str(candidate["fund_code"]), returns_by_category[cat], effective
            )
            candidate["ranking"] = ranking
            if ranking["notes"]:
                candidate["ranking_notes"] = ranking["notes"]
            if ranking["reasons"]:
                candidate["reasons"].extend(ranking["reasons"])
            else:
                candidate["pass_reasons"].append("同类指数相对排名通过")

    for candidate in candidates:
        candidate["status"] = "pass" if not candidate["reasons"] else "reject"

    compute_composite_scores(candidates, effective)

    passed = [item for item in candidates if item["status"] == "pass"]
    selected, removed, dedup_hints = deduplicate_by_correlation(
        passed, nav_data, effective
    )
    removed_codes = {item["fund_code"] for item in removed}
    final_passed = [item for item in selected if item["fund_code"] not in removed_codes]
    rejected = [item for item in candidates if item["status"] == "reject"]
    rejected.sort(
        key=lambda item: (
            INDEX_CATEGORIES.index(str(item["category"])),
            str(item["fund_code"]),
        )
    )

    categories_result: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for cat in INDEX_CATEGORIES:
        if category is not None and cat != category:
            continue
        cat_selected = [item for item in final_passed if item["category"] == cat]
        cat_selected.sort(
            key=lambda item: (
                0 if _is_default_candidate(item) else 1,
                -float(item.get("score", 0.0)),
                str(item.get("fund_code")),
            )
        )
        cat_rejected = [item for item in rejected if item["category"] == cat]
        categories_result[cat] = {"selected": cat_selected, "rejected": cat_rejected}

    codes = [str(item.get("fund_code") or item.get("code")) for item in selected_metadata]
    corr = compute_correlation_matrix(
        nav_data, codes, int(effective["correlation"]["window_days"])
    )
    hints = list(dedup_hints)
    if not final_passed:
        hints.append("当前规则下没有指数基金通过筛选，请放宽配置或检查输入数据。")
    return {
        "schema_version": "1.1",
        "rule": rule,
        "scope": "index_only",
        "rule_scope": "index_only",
        "data_source": "天天基金/东方财富（复权净值）；跟踪误差辅助：腾讯行情/基准指数",
        "as_of": as_of_date.isoformat(),
        "category_filter": category,
        "config": effective,
        "categories": categories_result,
        "pass": final_passed,
        "rejected": rejected,
        "correlation": corr,
        "dedup": {
            "enabled": bool(effective["correlation"].get("enabled", True)),
            "threshold": float(effective["correlation"]["threshold"]),
            "window_days": int(effective["correlation"]["window_days"]),
            "removed": removed,
            "hints": dedup_hints,
        },
        "hints": hints,
        "disclaimer": DATA_DISCLAIMER,
    }


def build_fund_pool(
    result: Mapping[str, Any], *, top_n: int | None = None
) -> dict[str, Any]:
    """把筛选结果转换为 fund_pool.json 结构（按指数类别分组、含指标与配置）。"""
    categories: dict[str, list[dict[str, Any]]] = {}
    for cat, group in result.get("categories", {}).items():
        selected = sorted(
            group.get("selected", []),
            key=lambda item: (
                0 if _is_default_candidate(item) else 1,
                -float(item.get("score", 0.0)),
                str(item.get("fund_code")),
            ),
        )
        if top_n is not None and top_n > 0:
            selected = selected[:top_n]
        categories[cat] = selected
    return {
        "schema_version": "1.2",
        "scope": "index_only",
        "data_source": result.get(
            "data_source", "天天基金/东方财富（复权净值）；跟踪误差辅助：腾讯行情/基准指数"
        ),
        "rule": result.get("rule"),
        "as_of": result.get("as_of"),
        "allocator_hint": "指数类别内多只基金按 score 得分加权分配；单一基金建议上限 35%（模型明确指定子类权重如 10d 标普500 40% 除外）",
        "config": result.get("config"),
        "categories": categories,
        "dedup": result.get("dedup"),
        "hints": result.get("hints"),
        "disclaimer": result.get("disclaimer", DATA_DISCLAIMER),
    }


def write_fund_pool(
    result: Mapping[str, Any], out_path: str | Path, *, top_n: int | None = None
) -> str:
    pool = build_fund_pool(result, top_n=top_n)
    path = Path(out_path)
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pool, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(path)


def load_fund_pool(path: str | Path) -> dict[str, Any]:
    file_path = Path(path)
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"找不到基金池文件: {file_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"基金池文件不是合法 JSON ({file_path}): {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("categories"), dict):
        raise ValueError("基金池文件缺少 categories 对象")
    return data


@lru_cache(maxsize=8)
def run_default_screening(
    category: str | None = None,
    rule: str = DEFAULT_RULE,
    nav_path: str | None = None,
    metadata_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """读取默认真实指数基金数据执行筛选（供 Web / 演示使用）。"""
    nav_file = Path(nav_path) if nav_path else DEFAULT_NAV_PATH
    meta_file = Path(metadata_path) if metadata_path else DEFAULT_METADATA_PATH
    config = load_screening_config(config_path) if config_path else load_screening_config()
    nav_data = load_nav_csv(nav_file)
    metadata = load_fund_metadata(meta_file)
    return screen_funds(nav_data, metadata, config=config, rule=rule, category=category)


def _display_width(text: str) -> int:
    return sum(2 if east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def _render_table(
    headers: list[str], rows: list[list[str]], right_align: set[int] | None = None
) -> list[str]:
    right_align = right_align or set()
    widths = [
        max([_display_width(headers[i])] + [_display_width(row[i]) for row in rows])
        for i in range(len(headers))
    ]

    def fmt_row(cells: list[str], is_header: bool = False) -> str:
        parts = []
        for i, cell in enumerate(cells):
            if i in right_align and not is_header:
                parts.append(" " * max(0, widths[i] - _display_width(cell)) + cell)
            else:
                parts.append(_pad(cell, widths[i]))
        return "  ".join(parts).rstrip()

    lines = [fmt_row(headers, is_header=True)]
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in rows:
        lines.append(fmt_row(row))
    return lines


def _pct_text(value: Any, digits: int = 2) -> str:
    if value is None:
        return "-"
    return f"{float(value) * 100:.{digits}f}%"


def _num_text(value: Any, digits: int = 2) -> str:
    if value is None:
        return "-"
    return f"{float(value):.{digits}f}"


def _candidate_summary_row(item: Mapping[str, Any]) -> list[str]:
    metrics = item.get("metrics") or {}
    returns = metrics.get("returns") or {}
    return [
        str(item.get("fund_code")),
        str(item.get("name")),
        str(item.get("sub_type") or "-"),
        _num_text(item.get("score"), 2),
        _pct_text(returns.get("1y")),
        _pct_text(metrics.get("max_drawdown")),
        _num_text(metrics.get("sharpe"), 2),
        _num_text(metrics.get("calmar"), 2),
        _num_text(item.get("scale_billion"), 2),
        _num_text(item.get("tracking_error_pct"), 2),
        _num_text(item.get("premium_discount_pct"), 2),
        _num_text(item.get("fee_rate_pct"), 2),
    ]


def format_screening_text(
    result: Mapping[str, Any], *, top_n: int = 5, show_rejected: bool = False
) -> str:
    lines: list[str] = []
    lines.append(
        f"=== 指数基金筛选 / 基金池（真实数据，规则: {result.get('rule')}，仅被动指数基金，截至 {result.get('as_of')}）==="
    )
    categories = result.get("categories", {})
    headers = [
        "代码",
        "名称",
        "子类",
        "得分",
        "近1年",
        "最大回撤",
        "夏普",
        "Calmar",
        "规模(亿)",
        "跟踪误差%",
        "折溢价%",
        "费率%",
    ]
    for cat in INDEX_CATEGORIES:
        if cat not in categories:
            continue
        group = categories[cat]
        selected = group.get("selected", [])
        rejected = group.get("rejected", [])
        lines.append("")
        lines.append(f"【{cat}】通过 {len(selected)} 只 / 被拒 {len(rejected)} 只")
        if selected:
            display = selected[:top_n] if top_n and top_n > 0 else selected
            rows = [_candidate_summary_row(item) for item in display]
            lines.extend(_render_table(headers, rows, right_align={3, 4, 5, 6, 7, 8, 9, 10, 11}))
            for item in display:
                if item.get("pass_reasons"):
                    lines.append(
                        f"  - {item['fund_code']} 通过原因: {'；'.join(item['pass_reasons'])}"
                    )
        else:
            lines.append("  无通过筛选的指数基金")
        if show_rejected and rejected:
            lines.append("  被拒基金及原因:")
            for item in rejected:
                lines.append(
                    f"  - {item['fund_code']} {item['name']} [{item.get('sub_type') or '-'}] "
                    f"得分 {_num_text(item.get('score'), 2)}: {'；'.join(item.get('reasons') or [])}"
                )
        elif rejected and not show_rejected:
            lines.append(f"  （另有 {len(rejected)} 只被拒，使用 --show-rejected 查看原因）")
    hints = result.get("hints") or []
    if hints:
        lines.append("")
        lines.append("提示:")
        for hint in hints:
            lines.append(f"- {hint}")
    lines.append("")
    lines.append(f"数据来源与免责声明: {result.get('disclaimer', DATA_DISCLAIMER)}")
    return "\n".join(lines)


def add_screen_parser(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "screen",
        help="指数基金筛选 / 基金池：被动指数基金硬门槛、相对排名与相关性去重",
        description="仅筛选被动指数基金/ETF/联接/QDII 指数/债券指数/货币或同业存单指数",
    )
    parser.add_argument("--nav", default=str(DEFAULT_NAV_PATH), help="指数基金净值 CSV 路径")
    parser.add_argument("--meta", default=str(DEFAULT_METADATA_PATH), help="指数基金元数据 CSV 路径")
    parser.add_argument(
        "--category",
        default=None,
        help="只筛选指定指数类别：红利指数/创业板指数/科创板指数/海外指数/债券指数/货币指数",
    )
    parser.add_argument(
        "--rule",
        default=DEFAULT_RULE,
        choices=list(DEFAULT_RULES),
        help="筛选规则：index / index_strict（默认）/ 4433 / 4433_strict / all",
    )
    parser.add_argument("--top", type=int, default=5, help="每个类别展示前 N 只，默认 5")
    parser.add_argument("--show-rejected", action="store_true", help="展示被拒基金及原因")
    parser.add_argument("--out", default=None, help="导出指数基金池 JSON 路径，如 data/fund_pool.json")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    parser.add_argument("--config", default=None, help="筛选配置 JSON 路径，默认 data/screening_config.json")


def handle_screen_command(args: argparse.Namespace) -> int:
    try:
        config = load_screening_config(args.config) if args.config else load_screening_config()
        nav_data = load_nav_csv(args.nav)
        metadata = load_fund_metadata(args.meta)
        result = screen_funds(
            nav_data,
            metadata,
            config=config,
            rule=args.rule,
            category=args.category,
            top_n=args.top,
        )
        if args.out:
            written = write_fund_pool(result, args.out, top_n=args.top)
            result["pool_out"] = written
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(
                format_screening_text(
                    result, top_n=args.top, show_rejected=args.show_rejected
                )
            )
            if args.out:
                print(f"指数基金池已导出: {args.out}")
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
