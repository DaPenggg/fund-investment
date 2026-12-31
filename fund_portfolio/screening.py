"""基金筛选 / 基金池引擎：4433 排名、硬性门槛、综合打分与相关性去重。"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence
from unicodedata import east_asian_width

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
DEFAULT_RULES = ("4433", "4433_strict", "all")
CATEGORIES = ("股票型", "混合型", "债券型", "货币型")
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
    "manager_tenure_years",
    "manager_fund_count",
)
SYNTHETIC_DISCLAIMER = (
    "本基金池数据为确定性合成示例数据（非真实基金净值），仅用于演示与测试筛选方法，"
    "不构成任何投资建议或基金推荐。"
)


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {key: (dict(value) if isinstance(value, dict) else value) for key, value in base.items()}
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


def load_fund_metadata(path: str | Path) -> list[dict[str, Any]]:
    """读取基金元数据 CSV，解析数字/布尔/日期字段，缺失值存为 None。"""
    file_path = Path(path)
    try:
        handle = file_path.open("r", encoding="utf-8", newline="")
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
            if category not in CATEGORIES:
                raise ValueError(
                    f"基金元数据第 {line_no} 行 category 非法: {category!r}（需为 {CATEGORIES}）"
                )
            context = f"基金元数据第 {line_no} 行 ({code})"
            inception_text = str(row.get("inception_date", "")).strip()
            inception: date | None = None
            if inception_text:
                try:
                    inception = date.fromisoformat(inception_text)
                except ValueError as exc:
                    raise ValueError(f"{context}: inception_date 非法: {inception_text!r}") from exc
            record: dict[str, Any] = {
                "fund_code": code,
                "code": code,
                "name": str(row.get("name", "")).strip() or code,
                "category": category,
                "sub_type": str(row.get("sub_type", "")).strip(),
                "is_index": _parse_bool(row.get("is_index")),
                "tracking_index": str(row.get("tracking_index", "") or "").strip() or None,
                "inception_date": inception.isoformat() if inception else None,
                "scale_billion": _parse_float(row.get("scale_billion"), "scale_billion", context),
                "fee_rate_pct": _parse_float(row.get("fee_rate_pct"), "fee_rate_pct", context),
                "manager_name": str(row.get("manager_name", "") or "").strip() or None,
                "manager_tenure_years": _parse_float(row.get("manager_tenure_years"), "manager_tenure_years", context),
                "manager_fund_count": _parse_float(row.get("manager_fund_count"), "manager_fund_count", context),
                "company": str(row.get("company", "") or "").strip() or None,
                "tracking_error_pct": _parse_float(row.get("tracking_error_pct"), "tracking_error_pct", context),
                "institutional_holding_pct": _parse_float(
                    row.get("institutional_holding_pct"), "institutional_holding_pct", context
                ),
                "turnover_pct": _parse_float(row.get("turnover_pct"), "turnover_pct", context),
            }
            if "premium_discount_pct" in fields:
                record["premium_discount_pct"] = _parse_float(
                    row.get("premium_discount_pct"), "premium_discount_pct", context
                )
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
    """计算单只基金的全套业绩/风险指标与各窗口收益。"""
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
            if prior_index is not None:
                base_nav = navs[prior_index]
            else:
                base_nav = navs[0]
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


def _median(values: Sequence[float]) -> float | None:
    clean = sorted(float(value) for value in values if value is not None and math.isfinite(float(value)))
    if not clean:
        return None
    n = len(clean)
    middle = n // 2
    if n % 2:
        return clean[middle]
    return (clean[middle - 1] + clean[middle]) / 2.0


def max_fee_for(candidate: Mapping[str, Any], config: Mapping[str, Any]) -> float:
    category = candidate["category"]
    if category == "债券型":
        return float(config["bond"]["max_fee_pct"])
    if category == "货币型":
        return float(config["money"]["max_fee_pct"])
    if bool(candidate.get("is_index")):
        return float(config["fees_max_pct"]["指数基金"])
    return float(config["fees_max_pct"][category])


def evaluate_hard_filters(
    candidate: Mapping[str, Any],
    category_medians: Mapping[str, Mapping[str, float | None]],
    config: Mapping[str, Any],
    as_of_date: date,
) -> list[str]:
    """执行硬性门槛，返回不通过原因列表（空列表表示通过）。"""
    reasons: list[str] = []
    category = str(candidate["category"])
    metrics = candidate["metrics"]
    code = candidate.get("fund_code") or candidate.get("code")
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
            min_years = float(config["min_inception_years"])
            if age_years < min_years:
                reasons.append(f"成立时间不足 {min_years:g} 年（当前 {age_years:.2f} 年）")

    history_days = int(metrics.get("history_days") or 0)
    min_history = int(config["min_history_days"])
    if history_days <= 0:
        reasons.append("缺少净值数据")
    elif history_days < min_history:
        reasons.append(f"历史净值数据不足（{history_days} < {min_history} 个交易日）")

    scale = candidate.get("scale_billion")
    if scale is None:
        reasons.append("缺少规模数据")
    else:
        scale_value = float(scale)
        if category == "货币型":
            money_cfg = config["money"]
            low = float(money_cfg["min_scale_billion"])
            high = float(money_cfg["max_scale_billion"])
        else:
            low = float(config["scale_billion"]["min"])
            high = float(config["scale_billion"]["max"])
        if scale_value < low:
            reasons.append(f"规模 {scale_value:.2f} 亿低于下限 {low:g} 亿")
        elif scale_value > high:
            reasons.append(f"规模 {scale_value:.2f} 亿超过上限 {high:g} 亿")

    fee = candidate.get("fee_rate_pct")
    if fee is None:
        reasons.append("缺少费率数据")
    else:
        fee_value = float(fee)
        fee_max = max_fee_for(candidate, config)
        if fee_value > fee_max:
            reasons.append(f"费率 {fee_value:.2f}% 高于上限 {fee_max:g}%")

    if bool(candidate.get("is_index")):
        index_cfg = config["index"]
        te = candidate.get("tracking_error_pct")
        if te is None:
            reasons.append("指数基金缺少跟踪误差数据")
        else:
            te_value = float(te)
            max_te = float(index_cfg["max_tracking_error_pct"])
            if te_value > max_te:
                reasons.append(f"跟踪误差 {te_value:.2f}% 超过上限 {max_te:g}%")
        if bool(index_cfg.get("require_tracking_index")) and not candidate.get("tracking_index"):
            reasons.append("指数基金缺少跟踪指数信息")
        premium = candidate.get("premium_discount_pct")
        if premium is not None:
            max_premium = float(index_cfg.get("max_abs_premium_discount_pct", 0.5))
            if abs(float(premium)) > max_premium:
                reasons.append(f"折溢价 {float(premium):.2f}% 超出 ±{max_premium:g}% 约束")

    active_cfg = config["active"]
    is_active_equity = (category == "股票型" and not bool(candidate.get("is_index"))) or category == "混合型"
    if is_active_equity:
        tenure = candidate.get("manager_tenure_years")
        if tenure is None:
            reasons.append("缺少基金经理任职年限")
        else:
            min_tenure = float(active_cfg["min_manager_tenure_years"])
            if float(tenure) < min_tenure:
                reasons.append(f"基金经理任职年限 {float(tenure):.2f} 年不足 {min_tenure:g} 年")
        fund_count = candidate.get("manager_fund_count")
        if fund_count is None:
            reasons.append("缺少基金经理在管基金数")
        else:
            max_count = float(active_cfg["max_manager_fund_count"])
            if float(fund_count) > max_count:
                reasons.append(f"基金经理在管基金数 {int(fund_count)} 只超过上限 {int(max_count)} 只")
        median_metrics = category_medians.get(category, {})
        # 最大回撤：不差于同类中位数，或不差于绝对阈值（越小越好）
        mdd = metrics.get("max_drawdown")
        mdd_threshold = active_cfg.get("max_drawdown_threshold", {}).get(category)
        mdd_median = median_metrics.get("max_drawdown")
        if mdd is None:
            reasons.append("缺少最大回撤指标")
        elif mdd_threshold is not None:
            cap = max(
                float(mdd_median) if mdd_median is not None else -float("inf"),
                float(mdd_threshold),
            )
            if float(mdd) > cap + 1e-12:
                median_text = f"{float(mdd_median):.2%}" if mdd_median is not None else "-"
                reasons.append(
                    f"最大回撤 {float(mdd):.2%} 差于同类中位数 {median_text} 且超过阈值 {float(mdd_threshold):.2%}"
                )
        # 夏普：不差于同类中位数，或不差于绝对阈值（越大越好）
        sharpe_value = metrics.get("sharpe")
        sharpe_threshold = active_cfg.get("min_sharpe_threshold", {}).get(category)
        sharpe_median = median_metrics.get("sharpe")
        if sharpe_value is None:
            reasons.append("缺少夏普比率指标")
        elif sharpe_threshold is not None:
            floor = min(
                float(sharpe_median) if sharpe_median is not None else float("inf"),
                float(sharpe_threshold),
            )
            if float(sharpe_value) < floor - 1e-12:
                median_text = f"{float(sharpe_median):.2f}" if sharpe_median is not None else "-"
                reasons.append(
                    f"夏普比率 {float(sharpe_value):.2f} 差于同类中位数 {median_text} 且低于阈值 {float(sharpe_threshold):g}"
                )

    if category == "债券型":
        bond_cfg = config["bond"]
        sub_type = str(candidate.get("sub_type") or "")
        preferred = list(bond_cfg.get("preferred_sub_types") or [])
        if bool(bond_cfg.get("require_preferred_sub_type")) and preferred and sub_type not in preferred:
            reasons.append(f"债券子类型 {sub_type or '-'} 不在偏好列表 {preferred}")
        mdd = metrics.get("max_drawdown")
        if mdd is None:
            reasons.append("缺少最大回撤指标")
        elif float(mdd) > float(bond_cfg["max_drawdown_max"]):
            reasons.append(
                f"最大回撤 {float(mdd):.2%} 超过债券阈值 {float(bond_cfg['max_drawdown_max']):.2%}"
            )
        institutional = candidate.get("institutional_holding_pct")
        if institutional is None:
            reasons.append("缺少机构持有比例")
        elif float(institutional) > float(bond_cfg["max_institutional_holding_pct"]):
            reasons.append(
                f"机构持有比例 {float(institutional):.2f}% 超过上限 "
                f"{float(bond_cfg['max_institutional_holding_pct']):g}%"
            )
        fee_value = candidate.get("fee_rate_pct")
        if fee_value is not None and float(fee_value) > float(bond_cfg["max_fee_pct"]):
            # 与通用费率原因去重
            reason = f"费率 {float(fee_value):.2f}% 高于上限 {float(bond_cfg['max_fee_pct']):g}%"
            if not any("费率" in item for item in reasons):
                reasons.append(reason)

    if category == "货币型":
        money_cfg = config["money"]
        mdd = metrics.get("max_drawdown")
        if mdd is None:
            reasons.append("缺少最大回撤指标")
        elif float(mdd) > float(money_cfg["max_drawdown_max"]):
            reasons.append(
                f"最大回撤 {float(mdd):.4%} 超过货币基金阈值 {float(money_cfg['max_drawdown_max']):.4%}"
            )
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
    """按同类基金收益排名检查 4433 法则（1y/2y/3y/5y/YTD 前 1/4，6m/3m 前 1/3）。"""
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
                "fraction": (
                    float(ranking_cfg["quarter_fraction"])
                    if window in quarter_windows
                    else float(ranking_cfg["third_fraction"])
                ),
                "passed": passed,
            }
        )
        if not passed:
            fraction_text = "1/4" if window in quarter_windows else "1/3"
            reasons.append(
                f"4433 排名不满足: {window} 收益 {float(value):.2%} 排名 {rank}/{count}，"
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


def evaluate_4433_strict(candidate: Mapping[str, Any], config: Mapping[str, Any]) -> tuple[bool, list[str]]:
    strict_cfg = config["ranking"]["strict"]
    reasons: list[str] = []
    tenure = candidate.get("manager_tenure_years")
    min_tenure = float(strict_cfg["min_manager_tenure_years"])
    if tenure is None:
        reasons.append("4433 严选: 缺少基金经理任职年限")
    elif float(tenure) < min_tenure:
        reasons.append(f"4433 严选: 基金经理任职年限 {float(tenure):.2f} 年不足 {min_tenure:g} 年")
    scale = candidate.get("scale_billion")
    low = float(strict_cfg["min_scale_billion"])
    high = float(strict_cfg["max_scale_billion"])
    if scale is None:
        reasons.append("4433 严选: 缺少规模数据")
    else:
        if float(scale) < low:
            reasons.append(f"4433 严选: 规模 {float(scale):.2f} 亿低于 {low:g} 亿")
        elif float(scale) > high:
            reasons.append(f"4433 严选: 规模 {float(scale):.2f} 亿超过 {high:g} 亿")
    return (len(reasons) == 0, reasons)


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


def _component_values(candidate: Mapping[str, Any]) -> dict[str, float | None]:
    metrics = candidate["metrics"]
    returns = metrics.get("returns") or {}
    return {
        "sharpe": metrics.get("sharpe"),
        "calmar": metrics.get("calmar"),
        "return_1y": returns.get("1y"),
        "max_drawdown": metrics.get("max_drawdown"),
        "stability": metrics.get("stability"),
        "fee_rate_pct": candidate.get("fee_rate_pct"),
        "manager_tenure_years": candidate.get("manager_tenure_years"),
        "scale_billion": candidate.get("scale_billion"),
        "tracking_error_pct": candidate.get("tracking_error_pct"),
    }


def compute_composite_scores(
    candidates: Sequence[dict[str, Any]], config: Mapping[str, Any]
) -> None:
    """为候选基金计算确定性综合得分（0-100，按同类百分位加权），原地写入 score。"""
    weights = {key: float(value) for key, value in config["score_weights"].items()}
    lower_is_better = {"max_drawdown", "fee_rate_pct", "tracking_error_pct"}
    by_category: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        by_category.setdefault(str(candidate["category"]), []).append(candidate)
    for category, group in by_category.items():
        component_values = {id(item): _component_values(item) for item in group}
        peer_values: dict[str, list[float]] = {}
        for component in weights:
            peer_values[component] = [
                float(values[component])
                for values in component_values.values()
                if values.get(component) is not None and math.isfinite(float(values[component]))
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
            if category == "债券型":
                bond_cfg = config["bond"]
                if str(candidate.get("sub_type")) in set(bond_cfg.get("preferred_sub_types") or []):
                    score += float(bond_cfg.get("preferred_sub_type_bonus", 0.0))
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
    """组合层去重：同类别内相关性超过阈值时保留得分高者。"""
    corr_cfg = config["correlation"]
    threshold = float(corr_cfg["threshold"])
    window_days = int(corr_cfg["window_days"])
    removed: list[dict[str, Any]] = []
    hints: list[str] = []
    if not bool(corr_cfg.get("enabled", True)):
        return list(candidates), removed, hints
    return_maps = {
        code: _returns_by_date(series) for code, series in nav_data.items() if len(series.navs) >= 2
    }
    selected: list[dict[str, Any]] = []
    by_category: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        by_category.setdefault(str(candidate["category"]), []).append(candidate)
    for category in CATEGORIES:
        group = by_category.get(category, [])
        group_sorted = sorted(group, key=lambda item: (-float(item.get("score", 0.0)), str(item.get("fund_code"))))
        chosen: list[dict[str, Any]] = []
        for candidate in group_sorted:
            code = str(candidate.get("fund_code") or candidate.get("code"))
            conflict: tuple[str, float] | None = None
            for existing in chosen:
                existing_code = str(existing.get("fund_code") or existing.get("code"))
                if code not in return_maps or existing_code not in return_maps:
                    continue
                corr = pairwise_correlation(return_maps[code], return_maps[existing_code], window_days)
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
    # 排序按类别与得分输出
    selected.sort(key=lambda item: (CATEGORIES.index(str(item["category"])), -float(item.get("score", 0.0)), str(item.get("fund_code"))))
    return selected, removed, hints


def screen_funds(
    nav_data: Mapping[str, NavSeries],
    metadata: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any] | None = None,
    rule: str = "4433",
    category: str | None = None,
    top_n: int | None = None,
) -> dict[str, Any]:
    """执行完整基金筛选，返回按类别分组的通过/拒绝结果、指标与相关性矩阵。"""
    if rule not in DEFAULT_RULES:
        raise ValueError(f"未知筛选规则: {rule}（支持 {DEFAULT_RULES}）")
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"未知基金类别: {category}（支持 {CATEGORIES}）")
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
    nav_by_code = {code: series for code, series in nav_data.items()}
    for meta in selected_metadata:
        code = str(meta.get("fund_code") or meta.get("code"))
        series = nav_by_code.get(code)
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
        candidates.append(candidate)

    # 按类别计算中位数（先计算硬性门槛）
    medians: dict[str, dict[str, float | None]] = {}
    for cat in CATEGORIES:
        group = [item for item in candidates if item["category"] == cat]
        medians[cat] = {
            "max_drawdown": _median(
                [item["metrics"].get("max_drawdown") for item in group if item["metrics"].get("max_drawdown") is not None]
            ),
            "sharpe": _median(
                [item["metrics"].get("sharpe") for item in group if item["metrics"].get("sharpe") is not None]
            ),
        }

    # 硬性门槛
    for candidate in candidates:
        cat = candidate["category"]
        reasons = evaluate_hard_filters(candidate, medians, effective, as_of_date)
        if not reasons:
            candidate["pass_reasons"].append("硬性门槛通过")
        else:
            candidate["reasons"].extend(reasons)

    # 相对排名只在通过硬性门槛的同类别候选池内进行（先硬门槛后相对排名）
    returns_by_category: dict[str, dict[str, dict[str, float | None]]] = {}
    for cat in CATEGORIES:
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
        cat = candidate["category"]
        if candidate["reasons"]:
            continue
        if rule in ("4433", "4433_strict"):
            ranking = evaluate_4433_ranking(
                str(candidate["fund_code"]), returns_by_category[cat], effective
            )
            candidate["ranking"] = ranking
            if ranking["notes"]:
                candidate["ranking_notes"] = ranking["notes"]
            if ranking["reasons"]:
                candidate["reasons"].extend(ranking["reasons"])
            else:
                candidate["pass_reasons"].append("4433 排名通过")
        if rule == "4433_strict" and not candidate["reasons"]:
            strict_ok, strict_reasons = evaluate_4433_strict(candidate, effective)
            if not strict_ok:
                candidate["reasons"].extend(strict_reasons)
            else:
                candidate["pass_reasons"].append("4433 严选通过")
    for candidate in candidates:
        candidate["status"] = "pass" if not candidate["reasons"] else "reject"

    # 综合打分（对全部候选计算，便于对比与审计）
    compute_composite_scores(candidates, effective)

    passed = [item for item in candidates if item["status"] == "pass"]
    selected, removed, dedup_hints = deduplicate_by_correlation(passed, nav_data, effective)
    removed_codes = {item["fund_code"] for item in removed}
    final_passed = [item for item in selected if item["fund_code"] not in removed_codes]
    rejected = [item for item in candidates if item["status"] == "reject"]
    rejected.sort(key=lambda item: (CATEGORIES.index(str(item["category"])), str(item["fund_code"])))

    # 输出按类别分组
    categories_result: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for cat in CATEGORIES:
        if category is not None and cat != category:
            continue
        cat_selected = [
            item
            for item in final_passed
            if item["category"] == cat
        ]
        cat_selected.sort(key=lambda item: (-float(item["score"]), str(item["fund_code"])))
        cat_rejected = [item for item in rejected if item["category"] == cat]
        categories_result[cat] = {"selected": cat_selected, "rejected": cat_rejected}

    codes = [str(item.get("fund_code") or item.get("code")) for item in selected_metadata]
    corr = compute_correlation_matrix(
        nav_data,
        codes,
        int(effective["correlation"]["window_days"]),
    )
    hints = list(dedup_hints)
    if not final_passed:
        hints.append("当前规则下没有基金通过筛选，请放宽配置或检查输入数据。")
    return {
        "schema_version": "1.0",
        "rule": rule,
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
        "disclaimer": SYNTHETIC_DISCLAIMER,
    }


def build_fund_pool(
    result: Mapping[str, Any], *, top_n: int | None = None
) -> dict[str, Any]:
    """把筛选结果转换为 fund_pool.json 结构（按类别分组、含指标与配置）。"""
    categories: dict[str, list[dict[str, Any]]] = {}
    for cat, group in result.get("categories", {}).items():
        selected = sorted(
            group.get("selected", []),
            key=lambda item: (-float(item.get("score", 0.0)), str(item.get("fund_code"))),
        )
        if top_n is not None and top_n > 0:
            selected = selected[:top_n]
        categories[cat] = selected
    return {
        "schema_version": "1.0",
        "rule": result.get("rule"),
        "as_of": result.get("as_of"),
        "allocator_hint": "同类别多只基金按 score 得分加权分配，单一基金权重上限 35%；类别内基金不足时退化为等权并给出提示",
        "config": result.get("config"),
        "categories": categories,
        "dedup": result.get("dedup"),
        "hints": result.get("hints"),
        "disclaimer": result.get("disclaimer", SYNTHETIC_DISCLAIMER),
    }


def write_fund_pool(result: Mapping[str, Any], out_path: str | Path, *, top_n: int | None = None) -> str:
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
    rule: str = "4433",
    nav_path: str | None = None,
    metadata_path: str | None = None,
    config_path: str | None = None,
) -> dict[str, Any]:
    """读取默认合成基金池数据执行筛选（供 Web / 演示使用，带缓存）。"""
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


def _render_table(headers: list[str], rows: list[list[str]], right_align: set[int] | None = None) -> list[str]:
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
        _num_text(item.get("manager_tenure_years"), 2),
        _num_text(item.get("tracking_error_pct"), 2),
        _num_text(item.get("fee_rate_pct"), 2),
    ]


def format_screening_text(result: Mapping[str, Any], *, top_n: int = 5, show_rejected: bool = False) -> str:
    lines: list[str] = []
    lines.append(
        f"=== 基金筛选 / 基金池（规则: {result.get('rule')}，截至 {result.get('as_of')}）==="
    )
    categories = result.get("categories", {})
    headers = [
        "代码",
        "名称",
        "子类型",
        "得分",
        "近1年",
        "最大回撤",
        "夏普",
        "Calmar",
        "规模(亿)",
        "经理年限",
        "跟踪误差%",
        "费率%",
    ]
    for cat in CATEGORIES:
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
            lines.append("  无通过筛选的基金")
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
    lines.append(f"免责声明: {result.get('disclaimer', SYNTHETIC_DISCLAIMER)}")
    return "\n".join(lines)


def add_screen_parser(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "screen",
        help="基金筛选 / 基金池：4433 排名、硬性门槛与相关性去重",
        description="对基金池按类别执行硬性门槛、4433/4433 严选排名、综合打分与相关性去重",
    )
    parser.add_argument("--nav", default=str(DEFAULT_NAV_PATH), help="基金池净值 CSV 路径")
    parser.add_argument("--meta", default=str(DEFAULT_METADATA_PATH), help="基金元数据 CSV 路径")
    parser.add_argument("--category", default=None, help="只筛选指定类别：股票型/混合型/债券型/货币型")
    parser.add_argument(
        "--rule",
        default="4433",
        choices=list(DEFAULT_RULES),
        help="筛选规则：4433 / 4433_strict / all（仅硬性门槛），默认 4433",
    )
    parser.add_argument("--top", type=int, default=5, help="每个类别展示前 N 只，默认 5")
    parser.add_argument("--show-rejected", action="store_true", help="展示被拒基金及原因")
    parser.add_argument("--out", default=None, help="导出基金池 JSON 路径，如 data/fund_pool.json")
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
            print(format_screening_text(result, top_n=args.top, show_rejected=args.show_rejected))
            if args.out:
                print(f"基金池已导出: {args.out}")
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
