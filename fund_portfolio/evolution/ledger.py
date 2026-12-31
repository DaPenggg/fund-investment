"""决策账本、前瞻评分与 lesson 候选归纳（无前视）。"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..analysis import current_holdings
from ..data import (
    align_nav_series,
    detect_frequency,
    load_nav_csv,
    load_portfolio,
)
from ..metrics import portfolio_nav_from_returns, returns_from_navs
from ..models import NavSeries, Portfolio
from .backtest import metrics_from_navs, prepare_market_data
from .gate import (
    active_lessons,
    apply_lessons_to_weights,
    evaluate_gate,
    load_lessons,
    merge_gate_config,
    save_lessons,
)
from .genes import normalize_weights
from .regime import classify_regime
from .storage import (
    SCHEMA_VERSION,
    append_event,
    append_jsonl,
    canonical_json,
    read_json,
    read_jsonl,
    sha256_text,
    utc_now_iso,
)


def filter_nav_data(
    nav_data: Mapping[str, NavSeries], as_of: date
) -> dict[str, NavSeries]:
    """仅保留 <= as_of 的净值点（防止未来数据进入决策）。"""
    filtered: dict[str, NavSeries] = {}
    for code, series in nav_data.items():
        pairs = [
            (day, nav)
            for day, nav in zip(series.dates, series.navs)
            if day <= as_of
        ]
        if pairs:
            filtered[code] = NavSeries(
                code=code,
                dates=[pair[0] for pair in pairs],
                navs=[pair[1] for pair in pairs],
            )
    return filtered


def make_decision(
    portfolio: Portfolio,
    nav_data: Mapping[str, NavSeries],
    gene: Mapping[str, Any],
    lessons_state: Mapping[str, Any],
    as_of: str | date,
    decision_id: str | None = None,
) -> dict[str, Any]:
    """在 as_of 截断数据后构造一条决策记录（严格无前视）。"""
    cutoff = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of
    filtered = filter_nav_data(nav_data, cutoff)
    codes = [fund.code for fund in portfolio.funds]
    missing = [code for code in codes if code not in filtered]
    if missing:
        raise ValueError(f"截至 {cutoff.isoformat()} 缺少基金净值数据: {missing}")
    dates, aligned = align_nav_series(filtered, codes)
    effective_as_of = dates[-1]
    frequency, periods_per_year = detect_frequency(dates)

    holdings, total_value = current_holdings(portfolio, filtered)
    current_weights = {row["code"]: row["current_weight"] for row in holdings}
    current_weights = normalize_weights(current_weights, codes)

    strategy_base = normalize_weights(gene.get("target_weights", {}), codes)
    returns_by_fund = {code: returns_from_navs(aligned[code]) for code in codes}
    portfolio_nav = portfolio_nav_from_returns(returns_by_fund, strategy_base)
    regime_detail = classify_regime(
        portfolio_nav, len(portfolio_nav) - 1, periods_per_year=periods_per_year
    )
    regime_label = str(regime_detail["label"])

    lesson_effect = apply_lessons_to_weights(
        strategy_base, current_weights, regime_label, lessons_state
    )
    approved_ids = [str(item.get("id")) for item in active_lessons(lessons_state)]
    applied_ids = list(lesson_effect["applied_lessons"])

    actions = ["rebalance_to_target"]
    if applied_ids:
        actions.extend(lesson_effect["actions"] or ["lesson_rule"])
    trend_bonus = 0.08 if regime_detail["trend"] != "sideways" else 0.0
    confidence = round(
        max(0.05, min(0.95, 0.65 + trend_bonus + float(lesson_effect["confidence_delta"]))),
        4,
    )
    condition = (
        f"regime={regime_label}; trend={regime_detail['trend']}; "
        f"vol_percentile={float(regime_detail['vol_percentile']):.2f}; "
        f"rule_version={gene.get('version', 'unversioned')}"
    )

    snapshot_funds = []
    for row in holdings:
        code = row["code"]
        snapshot_funds.append(
            {
                "code": code,
                "name": row["name"],
                "category": row["category"],
                "target_weight": row["target_weight"],
                "strategy_weight": round(strategy_base[code], 8),
                "current_weight": round(row["current_weight"], 8),
                "current_value": round(row["current_value"], 2),
                "latest_nav": round(row["latest_nav"], 6),
            }
        )

    equal_weights = normalize_weights({code: 1.0 for code in codes}, codes)
    data_digest = sha256_text(
        canonical_json(
            {
                "dates": [day.isoformat() for day in dates],
                "navs": {code: aligned[code] for code in codes},
            }
        )
    )

    if decision_id is None:
        decision_id = f"dec_{effective_as_of.strftime('%Y%m%d')}"

    return {
        "schema_version": SCHEMA_VERSION,
        "id": decision_id,
        "as_of": effective_as_of.isoformat(),
        "requested_as_of": cutoff.isoformat(),
        "data_cutoff": effective_as_of.isoformat(),
        "history_observations": len(dates),
        "data_frequency": frequency,
        "periods_per_year": periods_per_year,
        "data_digest": data_digest,
        "snapshot": {
            "total_value": round(total_value, 2),
            "funds": snapshot_funds,
        },
        "regime": regime_label,
        "regime_detail": regime_detail,
        "judgment": {
            "condition": condition,
            "action": "+".join(actions),
            "confidence": confidence,
            "target_weights": lesson_effect["weights"],
            "base_target_weights": strategy_base,
            "applied_lessons": applied_ids,
        },
        "baselines": {
            "hold": {
                "description": "持有当前持仓不动",
                "weights": current_weights,
            },
            "equal_weight": {
                "description": "各基金等权",
                "weights": equal_weights,
            },
        },
        "rule_version": str(gene.get("version", "unversioned")),
        "approved_lessons": approved_ids,
        "applied_lessons": applied_ids,
    }


def select_decision_indices(
    n_dates: int, interval: int, max_horizon: int, warmup: int = 60
) -> list[int]:
    if interval <= 0:
        raise ValueError("decision interval 必须为正整数")
    start = min(warmup, max(1, n_dates // 5))
    end = n_dates - 1 - max_horizon
    if end < start:
        end = n_dates - 1
    indices: list[int] = []
    index = start
    while index <= end:
        indices.append(index)
        index += interval
    return indices


def initialize_decisions(
    root: str | Path,
    portfolio: Portfolio,
    nav_data: Mapping[str, NavSeries],
    gene: Mapping[str, Any],
    lessons_state: Mapping[str, Any],
    interval: int = 20,
    horizons: Sequence[int] = (5, 20, 60),
) -> list[dict[str, Any]]:
    """按固定交易间隔生成多轮历史决策并追加写入 decisions.jsonl。"""
    root_path = Path(root)
    codes = [fund.code for fund in portfolio.funds]
    dates, _ = align_nav_series(dict(nav_data), codes)
    max_horizon = max(horizons) if horizons else 0
    indices = select_decision_indices(len(dates), interval, max_horizon)
    decisions: list[dict[str, Any]] = []
    for index in indices:
        decision_id = f"dec_{index:04d}"
        decision = make_decision(
            portfolio,
            nav_data,
            gene,
            lessons_state,
            dates[index],
            decision_id=decision_id,
        )
        append_jsonl(root_path / "decisions.jsonl", decision)
        append_event(
            root_path,
            "decision_recorded",
            {
                "decision_id": decision["id"],
                "as_of": decision["as_of"],
                "regime": decision["regime"],
                "rule_version": decision["rule_version"],
                "action": decision["judgment"]["action"],
                "confidence": decision["judgment"]["confidence"],
                "approved_lessons": decision["approved_lessons"],
                "applied_lessons": decision["applied_lessons"],
                "data_cutoff": decision["data_cutoff"],
            },
        )
        decisions.append(decision)
    return decisions


def load_decisions(root: str | Path) -> list[dict[str, Any]]:
    return read_jsonl(Path(root) / "decisions.jsonl")


def load_outcomes(root: str | Path) -> list[dict[str, Any]]:
    return read_jsonl(Path(root) / "outcomes.jsonl")


def load_root_inputs(
    root: str | Path,
) -> tuple[dict[str, Any], Portfolio, dict[str, NavSeries]]:
    root_path = Path(root)
    meta = read_json(root_path / "meta.json")
    if not isinstance(meta, dict):
        raise ValueError(f"目录 {root_path} 未初始化（缺少 meta.json）")
    portfolio_file = root_path / str(meta.get("portfolio_file", "inputs/portfolio.json"))
    nav_file = root_path / str(meta.get("nav_file", "inputs/nav.csv"))
    if not portfolio_file.exists():
        raise ValueError(f"找不到组合输入文件: {portfolio_file}")
    if not nav_file.exists():
        raise ValueError(f"找不到净值输入文件: {nav_file}")
    return meta, load_portfolio(portfolio_file), load_nav_csv(nav_file)


def _weighted_window_nav(
    market_returns: Mapping[str, list[float]],
    codes: Sequence[str],
    weights: Mapping[str, float],
    start_index: int,
    end_index: int,
) -> list[float]:
    normalized = normalize_weights(weights, codes)
    returns_slice = {
        code: market_returns[code][start_index + 1 : end_index + 1] for code in codes
    }
    return portfolio_nav_from_returns(returns_slice, normalized, initial_nav=1.0)


def score_decisions(
    root: str | Path,
    *,
    portfolio: Portfolio | None = None,
    nav_data: Mapping[str, NavSeries] | None = None,
    horizons: Sequence[int] | None = None,
    risk_free_rate: float | None = None,
    derive_lessons: bool = True,
) -> dict[str, Any]:
    """在固定前瞻窗口评分决策（只使用 as_of 之后的数据计算收益）。"""
    root_path = Path(root)
    meta, loaded_portfolio, loaded_nav = load_root_inputs(root_path)
    portfolio = portfolio or loaded_portfolio
    nav_data = nav_data or loaded_nav
    meta_horizons = [int(h) for h in meta.get("outcome_horizons", [5, 20, 60])]
    horizon_list = [int(h) for h in (horizons or meta_horizons)]
    rf = float(risk_free_rate if risk_free_rate is not None else meta.get("risk_free_rate", 0.02))
    market = prepare_market_data(portfolio, dict(nav_data))
    date_to_index = {day.isoformat(): idx for idx, day in enumerate(market.dates)}
    decisions = load_decisions(root_path)
    existing = read_jsonl(root_path / "outcomes.jsonl")
    existing_keys = {(item.get("decision_id"), item.get("horizon")) for item in existing}

    scored = 0
    unavailable = 0
    skipped = 0
    for decision in decisions:
        decision_as_of = decision.get("as_of")
        if decision_as_of not in date_to_index:
            raise ValueError(
                f"决策 {decision.get('id')} 的 as_of={decision_as_of} 不在净值共同交易日中"
            )
        start_index = date_to_index[decision_as_of]
        for horizon in horizon_list:
            key = (decision.get("id"), horizon)
            if key in existing_keys:
                skipped += 1
                continue
            end_index = start_index + horizon
            outcome_id = f"out_{decision.get('id')}_{horizon}"
            if end_index >= market.n_dates:
                record = {
                    "schema_version": SCHEMA_VERSION,
                    "id": outcome_id,
                    "decision_id": decision.get("id"),
                    "as_of": decision_as_of,
                    "horizon": horizon,
                    "available": False,
                    "reason": "insufficient_future_data",
                    "evaluation_date": None,
                }
                append_jsonl(root_path / "outcomes.jsonl", record)
                append_event(
                    root_path,
                    "outcome_scored",
                    {
                        "outcome_id": outcome_id,
                        "decision_id": decision.get("id"),
                        "horizon": horizon,
                        "available": False,
                        "reason": "insufficient_future_data",
                    },
                )
                unavailable += 1
                existing_keys.add(key)
                continue

            codes = market.codes
            actual_weights = decision.get("judgment", {}).get("target_weights", {})
            hold_weights = (
                decision.get("baselines", {}).get("hold", {}).get("weights", {})
            )
            equal_weights = (
                decision.get("baselines", {}).get("equal_weight", {}).get("weights", {})
            )
            actual_nav = _weighted_window_nav(
                market.returns, codes, actual_weights, start_index, end_index
            )
            hold_nav = _weighted_window_nav(
                market.returns, codes, hold_weights, start_index, end_index
            )
            equal_nav = _weighted_window_nav(
                market.returns, codes, equal_weights, start_index, end_index
            )
            actual_metrics = metrics_from_navs(actual_nav, market.periods_per_year, rf)
            hold_metrics = metrics_from_navs(hold_nav, market.periods_per_year, rf)
            equal_metrics = metrics_from_navs(equal_nav, market.periods_per_year, rf)

            relative = {
                "actual_vs_hold_return": round(
                    float(actual_metrics["period_return"])
                    - float(hold_metrics["period_return"]),
                    6,
                ),
                "actual_vs_equal_weight_return": round(
                    float(actual_metrics["period_return"])
                    - float(equal_metrics["period_return"]),
                    6,
                ),
                "actual_vs_hold_risk_adjusted": round(
                    float(actual_metrics["risk_adjusted_return"])
                    - float(hold_metrics["risk_adjusted_return"]),
                    6,
                ),
                "actual_vs_equal_weight_risk_adjusted": round(
                    float(actual_metrics["risk_adjusted_return"])
                    - float(equal_metrics["risk_adjusted_return"]),
                    6,
                ),
                "beat_hold": bool(
                    actual_metrics["period_return"] > hold_metrics["period_return"]
                ),
                "beat_equal_weight": bool(
                    actual_metrics["period_return"] > equal_metrics["period_return"]
                ),
                "beat_hold_risk_adjusted": bool(
                    actual_metrics["risk_adjusted_return"]
                    > hold_metrics["risk_adjusted_return"]
                ),
                "beat_equal_weight_risk_adjusted": bool(
                    actual_metrics["risk_adjusted_return"]
                    > equal_metrics["risk_adjusted_return"]
                ),
            }
            record = {
                "schema_version": SCHEMA_VERSION,
                "id": outcome_id,
                "decision_id": decision.get("id"),
                "as_of": decision_as_of,
                "horizon": horizon,
                "available": True,
                "start_date": decision_as_of,
                "end_date": market.dates[end_index].isoformat(),
                "evaluation_date": market.dates[end_index].isoformat(),
                "actual": actual_metrics,
                "hold": hold_metrics,
                "equal_weight": equal_metrics,
                "relative": relative,
                "evaluation_basis": (
                    "仅使用 as_of 之后的前瞻窗口计算收益："
                    "as_of 收盘至 as_of+horizon 交易日收盘"
                ),
            }
            append_jsonl(root_path / "outcomes.jsonl", record)
            append_event(
                root_path,
                "outcome_scored",
                {
                    "outcome_id": outcome_id,
                    "decision_id": decision.get("id"),
                    "horizon": horizon,
                    "available": True,
                    "as_of": decision_as_of,
                    "end_date": record["end_date"],
                    "beat_hold": relative["beat_hold"],
                    "beat_equal_weight": relative["beat_equal_weight"],
                },
            )
            scored += 1
            existing_keys.add(key)

    created_lessons: list[str] = []
    if derive_lessons:
        created_lessons = generate_lessons(root_path)
    return {
        "scored": scored,
        "unavailable": unavailable,
        "skipped": skipped,
        "lessons_created": created_lessons,
        "outcomes_total": len(read_jsonl(root_path / "outcomes.jsonl")),
    }


def _safe_id_part(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in text)


def _compute_lesson_evidence(
    decision_items: Sequence[tuple[dict[str, Any], dict[str, Any]]],
    baseline: str,
    horizon: int,
    meta: Mapping[str, Any],
) -> dict[str, Any]:
    """从决策-结果配对归纳证据（扣费后风险调整收益、回撤、OOS）。"""
    cost_rate = float(meta.get("cost_rate", 0.001))
    ordered = sorted(decision_items, key=lambda pair: pair[0].get("as_of", ""))

    def stats(pairs: Sequence[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, float]:
        improvements: list[float] = []
        mdd_deltas: list[float] = []
        turnovers: list[float] = []
        for decision, outcome in pairs:
            actual = outcome.get("actual", {})
            base = outcome.get(baseline, {})
            improvements.append(
                float(base.get("risk_adjusted_return", 0.0))
                - float(actual.get("risk_adjusted_return", 0.0))
            )
            mdd_deltas.append(
                float(base.get("max_drawdown", 0.0))
                - float(actual.get("max_drawdown", 0.0))
            )
            actual_weights = decision.get("judgment", {}).get("target_weights", {})
            base_weights = (
                decision.get("baselines", {}).get(baseline, {}).get("weights", {})
            )
            keys = sorted(set(actual_weights) | set(base_weights))
            turnover = 0.5 * sum(
                abs(float(actual_weights.get(k, 0.0)) - float(base_weights.get(k, 0.0)))
                for k in keys
            )
            turnovers.append(turnover)
        count = len(pairs) or 1
        avg_gross = sum(improvements) / count
        avg_mdd_delta = sum(mdd_deltas) / count
        avg_turnover = sum(turnovers) / count
        # 一次切换成本 = 交易名义 * 单边费率 ≈ 2 * 单边换手 * 费率
        cost_drag = 2.0 * avg_turnover * cost_rate
        return {
            "gross": avg_gross,
            "cost_drag": cost_drag,
            "post_cost": avg_gross - cost_drag,
            "mdd_delta": avg_mdd_delta,
            "avg_turnover": avg_turnover,
        }

    full = stats(ordered)
    split = int(len(ordered) * 0.7)
    if split == 0 and len(ordered) > 1:
        split = len(ordered) - 1
    in_sample = ordered[:split]
    oos = ordered[split:]
    oos_stats = stats(oos) if oos else {
        "gross": 0.0,
        "cost_drag": 0.0,
        "post_cost": 0.0,
        "mdd_delta": 0.0,
        "avg_turnover": 0.0,
    }
    regimes = sorted({str(decision.get("regime")) for decision, _ in ordered})
    oos_confirmed = bool(
        len(oos) >= 3
        and oos_stats["post_cost"] > 0.0
        and oos_stats["mdd_delta"] <= 1e-9
    )
    return {
        "independent_signals": len(ordered),
        "regimes_covered": regimes,
        "gross_risk_adjusted_improvement": round(full["gross"], 6),
        "estimated_cost_drag": round(full["cost_drag"], 6),
        "post_cost_risk_adjusted_improvement": round(full["post_cost"], 6),
        "max_drawdown_worsened": bool(full["mdd_delta"] > 1e-9),
        "max_drawdown_delta": round(full["mdd_delta"], 6),
        "average_rebalance_turnover": round(full["avg_turnover"], 6),
        "out_of_sample_confirmed": oos_confirmed,
        "out_of_sample_signals": len(oos),
        "out_of_sample_improvement": round(oos_stats["post_cost"], 6),
        "out_of_sample_max_drawdown_delta": round(oos_stats["mdd_delta"], 6),
        "in_sample_signals": len(in_sample),
        "horizon": horizon,
        "baseline": baseline,
        "cost_rate": cost_rate,
        "risk_adjusted_metric": "sharpe_ratio (computed from annualized return and volatility)",
    }


def generate_lessons(root: str | Path) -> list[str]:
    """从已评分 outcomes 归纳 quarantined lesson 候选并执行门控（不自动批准）。"""
    root_path = Path(root)
    meta = read_json(root_path / "meta.json", {}) or {}
    decisions = load_decisions(root_path)
    outcomes = load_outcomes(root_path)
    if not decisions or not outcomes:
        return []
    horizons = [int(h) for h in meta.get("outcome_horizons", [5, 20, 60])]
    preferred_horizon = 20 if 20 in horizons else max(horizons)
    available = [
        item
        for item in outcomes
        if item.get("available") and int(item.get("horizon", 0)) == preferred_horizon
    ]
    if not available:
        return []
    decision_map = {decision.get("id"): decision for decision in decisions}
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for outcome in available:
        decision = decision_map.get(outcome.get("decision_id"))
        if decision:
            pairs.append((decision, outcome))
    if not pairs:
        return []

    state = load_lessons(root_path)
    existing_ids = {lesson.get("id") for lesson in state.get("lessons", [])}
    gate_config = merge_gate_config(meta.get("gate_config"))
    created: list[str] = []

    groups: list[tuple[str, list[tuple[dict[str, Any], dict[str, Any]]], list[str]]] = []
    regimes = sorted({str(decision.get("regime")) for decision, _ in pairs})
    # 跨状态聚合候选（最有可能通过 min_regimes 门控）
    groups.append(("all", pairs, []))
    # 单状态候选：用于展示跨状态不足等拒绝原因
    for regime in regimes:
        subset = [
            (decision, outcome)
            for decision, outcome in pairs
            if decision.get("regime") == regime
        ]
        if len(subset) >= 3:
            groups.append((regime, subset, [regime]))

    baseline_labels = {"equal_weight": "等权基准", "hold": "持有不动基准"}
    for baseline in ("equal_weight", "hold"):
        for scope_name, subset, rule_regimes in groups:
            lesson_id = f"lesson_{baseline}_{_safe_id_part(scope_name)}"
            if lesson_id in existing_ids:
                continue
            evidence = _compute_lesson_evidence(subset, baseline, preferred_horizon, meta)
            scope_desc = "全部市场状态" if scope_name == "all" else f"市场状态 {scope_name}"
            lesson: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "id": lesson_id,
                "created_at": utc_now_iso(),
                "status": "quarantined",
                "title": f"在{scope_desc}下向{baseline_labels[baseline]}靠拢可提升风险调整收益",
                "description": (
                    f"基于 {evidence['independent_signals']} 个独立决策信号（{preferred_horizon} 日前瞻）归纳："
                    f"当前规则在{scope_desc}下的风险调整收益低于{baseline_labels[baseline]}时，"
                    f"建议按 {int(0.5 * 100)}% 比例向该基准倾斜。"
                ),
                "scope": {
                    "baseline": baseline,
                    "regimes": list(evidence["regimes_covered"]),
                    "horizon": preferred_horizon,
                    "sample_size": evidence["independent_signals"],
                },
                "rule": {
                    "type": "regime_blend",
                    "regimes": rule_regimes,
                    "blend_to": baseline,
                    "blend_fraction": 0.5,
                    "action": f"blend_to_{baseline}",
                    "confidence_delta": -0.1,
                },
                "evidence": evidence,
                "reviewed_at": None,
                "reviewed_by": None,
                "review_note": "",
            }
            lesson["gate"] = evaluate_gate(lesson, gate_config)
            state.setdefault("lessons", []).append(lesson)
            existing_ids.add(lesson_id)
            created.append(lesson_id)
            append_event(
                root_path,
                "lesson_candidate_created",
                {
                    "lesson_id": lesson_id,
                    "title": lesson["title"],
                    "scope": lesson["scope"],
                    "gate_passed": lesson["gate"]["passed"],
                    "failures": lesson["gate"]["failures"],
                },
            )
    if created:
        save_lessons(root_path, state)
    return created
