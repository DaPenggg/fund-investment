"""策略基因回测器：无前视信号、交易成本、换手率与数据切分。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Sequence

from ..data import align_nav_series, detect_frequency
from ..metrics import compute_performance
from ..models import NavSeries, Portfolio
from .genes import normalize_weights


@dataclass
class MarketData:
    """对齐后的市场数据（已按共同交易日升序排列）。"""

    codes: list[str]
    dates: list[date]
    navs: dict[str, list[float]]
    returns: dict[str, list[float]]
    periods_per_year: int
    frequency: str

    @property
    def n_dates(self) -> int:
        return len(self.dates)


def prepare_market_data(portfolio: Portfolio, nav_data: Mapping[str, NavSeries]) -> MarketData:
    codes = [fund.code for fund in portfolio.funds]
    dates, aligned = align_nav_series(dict(nav_data), codes)
    frequency, annualization = detect_frequency(dates)
    returns: dict[str, list[float]] = {}
    for code in codes:
        series = aligned[code]
        series_returns = [0.0]
        for index in range(1, len(series)):
            series_returns.append(series[index] / series[index - 1] - 1.0)
        returns[code] = series_returns
    return MarketData(
        codes=codes,
        dates=dates,
        navs=aligned,
        returns=returns,
        periods_per_year=annualization,
        frequency=frequency,
    )


def _sample_std(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


def compute_rsi(
    navs: Sequence[float], index: int, window: int
) -> float | None:
    """简单 RSI（近 window 个价格变动平均涨跌比），只使用 index 及之前数据。"""
    if window <= 0 or index < window or index >= len(navs):
        return None
    changes = [navs[i] - navs[i - 1] for i in range(index - window + 1, index + 1)]
    gains = [change for change in changes if change > 0]
    losses = [-change for change in changes if change < 0]
    avg_gain = sum(gains) / window
    avg_loss = sum(losses) / window
    if avg_gain == 0 and avg_loss == 0:
        return 50.0
    if avg_loss == 0:
        return 100.0
    if avg_gain == 0:
        return 0.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def compute_desired_weights(
    gene: Mapping[str, Any], market: MarketData, index: int
) -> dict[str, float]:
    """计算 T 日收盘可见信息得到的目标权重（T+1 生效）。

    - 战略权重来自 gene["target_weights"]（各基金权重之和为 1）；
    - 可选动量/RSI 特征按权重轻微倾斜（0 表示不使用）；
    - 可选风险预算：波动高于 risk_budget 时按 risk_aversion 向低波防御基金倾斜；
    - 所有计算只使用 market 中 index（含）之前的数据。
    """
    codes = market.codes
    weights = normalize_weights(gene.get("target_weights", {}), codes)

    momentum_weight = float(gene.get("momentum_weight", 0.0))
    momentum_lookback = int(gene.get("momentum_lookback", 60))
    if abs(momentum_weight) > 1e-12 and index >= momentum_lookback:
        momentums = {
            code: market.navs[code][index] / market.navs[code][index - momentum_lookback] - 1.0
            for code in codes
        }
        scale = sum(abs(value) for value in momentums.values()) / len(codes) + 1e-12
        adjusted = {}
        for code in codes:
            signal = math.tanh(momentums[code] / scale)
            factor = max(0.1, min(2.0, 1.0 + momentum_weight * signal))
            adjusted[code] = weights[code] * factor
        weights = normalize_weights(adjusted, codes)

    rsi_weight = float(gene.get("rsi_weight", 0.0))
    rsi_window = int(gene.get("rsi_window", 14))
    rsi_overbought = float(gene.get("rsi_overbought", 70.0))
    rsi_oversold = float(gene.get("rsi_oversold", 30.0))
    if abs(rsi_weight) > 1e-12 and index >= rsi_window:
        adjusted = {}
        for code in codes:
            rsi_value = compute_rsi(market.navs[code], index, rsi_window)
            signal = 0.0
            if rsi_value is not None:
                if rsi_value < rsi_oversold:
                    signal = 1.0
                elif rsi_value > rsi_overbought:
                    signal = -1.0
            factor = max(0.1, min(2.0, 1.0 + rsi_weight * signal))
            adjusted[code] = weights[code] * factor
        weights = normalize_weights(adjusted, codes)

    risk_aversion = float(gene.get("risk_aversion", 0.0))
    risk_budget = float(gene.get("risk_budget", 0.15))
    if risk_aversion > 1e-12 and index >= 2 and risk_budget > 0:
        lookback = min(20, index)
        portfolio_returns: list[float] = []
        for k in range(index - lookback + 1, index + 1):
            day_return = sum(weights[code] * market.returns[code][k] for code in codes)
            portfolio_returns.append(day_return)
        realized_vol = _sample_std(portfolio_returns) * math.sqrt(market.periods_per_year)
        if realized_vol > risk_budget:
            excess = realized_vol / risk_budget - 1.0
            shift = max(0.0, min(0.85, risk_aversion * excess))
            defensive_vols: dict[str, float] = {}
            for code in codes:
                series = market.returns[code][index - lookback + 1 : index + 1]
                defensive_vols[code] = _sample_std(series) * math.sqrt(market.periods_per_year)
            defensive = min(codes, key=lambda c: (defensive_vols[c], codes.index(c)))
            shifted = {code: weights[code] * (1.0 - shift) for code in codes}
            shifted[defensive] += shift
            weights = normalize_weights(shifted, codes)

    return weights


def metrics_from_navs(
    navs: Sequence[float],
    periods_per_year: int,
    risk_free_rate: float = 0.02,
    digits: int = 6,
) -> dict[str, Any]:
    perf = compute_performance(navs, periods_per_year, risk_free_rate)
    result = perf.to_dict()
    plain: dict[str, Any] = {}
    for key, value in result.items():
        if isinstance(value, float):
            plain[key] = round(value, digits)
        else:
            plain[key] = value
    sharpe = plain.get("sharpe_ratio")
    # 统一定义风险调整收益为夏普比率；波动为 0 时退化为 0，保证比较可进行
    plain["risk_adjusted_return"] = round(float(sharpe), digits) if sharpe is not None else 0.0
    plain["observations"] = len(navs)
    return plain


def run_backtest(
    gene: Mapping[str, Any],
    market: MarketData,
    start_index: int,
    end_index: int,
    *,
    cost_rate: float = 0.001,
    risk_free_rate: float = 0.02,
    baseline_weights: Mapping[str, float] | None = None,
    baseline_rebalance_period: int = 20,
    include_curve: bool = False,
) -> dict[str, Any]:
    """在 [start_index, end_index] 区间回测策略基因。

    时间口径：T 日收盘计算信号并调仓（成本计入 T 日收盘净值），
    T+1 个交易日按新权重的日收益率计算收益；初始权重为基线战略权重。
    基准：静态配置（baseline_weights）+ 每 20 个交易日定期再平衡，同等成本。
    """
    if start_index < 0 or end_index >= market.n_dates or end_index <= start_index:
        raise ValueError("回测起止索引非法（需要 0 <= start < end < 数据长度）")
    if baseline_rebalance_period <= 0:
        raise ValueError("baseline_rebalance_period 必须为正整数")
    codes = market.codes
    base_weights = normalize_weights(
        baseline_weights if baseline_weights is not None else gene.get("target_weights", {}),
        codes,
    )
    strategy_weights = dict(base_weights)
    benchmark_weights = dict(base_weights)
    strategy_nav = [1.0]
    benchmark_nav = [1.0]
    strategy_turnover = 0.0
    benchmark_turnover = 0.0
    strategy_cost = 0.0
    benchmark_cost = 0.0
    strategy_trades = 0
    benchmark_trades = 0
    threshold = float(gene.get("rebalance_threshold", 0.05))

    for t in range(start_index, end_index + 1):
        if t > start_index:
            strategy_return = sum(
                strategy_weights[code] * market.returns[code][t] for code in codes
            )
            benchmark_return = sum(
                benchmark_weights[code] * market.returns[code][t] for code in codes
            )
            strategy_nav.append(strategy_nav[-1] * (1.0 + strategy_return))
            benchmark_nav.append(benchmark_nav[-1] * (1.0 + benchmark_return))
            # 未调仓时持仓权重随净值涨跌自然漂移
            strategy_denom = 1.0 + strategy_return
            benchmark_denom = 1.0 + benchmark_return
            if abs(strategy_denom) > 1e-15:
                strategy_weights = {
                    code: strategy_weights[code]
                    * (1.0 + market.returns[code][t])
                    / strategy_denom
                    for code in codes
                }
            if abs(benchmark_denom) > 1e-15:
                benchmark_weights = {
                    code: benchmark_weights[code]
                    * (1.0 + market.returns[code][t])
                    / benchmark_denom
                    for code in codes
                }

        if t >= end_index:
            break

        # 策略调仓：T 日收盘使用 <=T 的数据生成信号，T+1 生效
        desired = compute_desired_weights(gene, market, t)
        drift = max(abs(strategy_weights[code] - desired[code]) for code in codes)
        if drift > 1e-12 and drift >= threshold - 1e-12:
            deltas = {code: desired[code] - strategy_weights[code] for code in codes}
            turnover = 0.5 * sum(abs(value) for value in deltas.values())
            cost = sum(abs(value) for value in deltas.values()) * cost_rate
            strategy_turnover += turnover
            strategy_cost += cost
            strategy_trades += 1
            strategy_nav[-1] *= 1.0 - cost
            strategy_weights = desired

        # 基准定期再平衡：静态战略权重 + 每 baseline_rebalance_period 个交易日
        if (t - start_index + 1) % baseline_rebalance_period == 0:
            deltas = {
                code: base_weights[code] - benchmark_weights[code] for code in codes
            }
            drift = max(abs(value) for value in deltas.values())
            if drift > 1e-12:
                turnover = 0.5 * sum(abs(value) for value in deltas.values())
                cost = sum(abs(value) for value in deltas.values()) * cost_rate
                benchmark_turnover += turnover
                benchmark_cost += cost
                benchmark_trades += 1
                benchmark_nav[-1] *= 1.0 - cost
                benchmark_weights = dict(base_weights)

    years = (end_index - start_index) / float(market.periods_per_year)
    strategy_metrics = metrics_from_navs(strategy_nav, market.periods_per_year, risk_free_rate)
    benchmark_metrics = metrics_from_navs(benchmark_nav, market.periods_per_year, risk_free_rate)
    strategy_ann_turnover = strategy_turnover / years if years > 0 else 0.0
    benchmark_ann_turnover = benchmark_turnover / years if years > 0 else 0.0
    excess_sharpe: float | None
    if strategy_metrics["sharpe_ratio"] is None or benchmark_metrics["sharpe_ratio"] is None:
        excess_sharpe = None
    else:
        excess_sharpe = round(
            float(strategy_metrics["sharpe_ratio"]) - float(benchmark_metrics["sharpe_ratio"]), 6
        )

    result: dict[str, Any] = {
        "start_date": market.dates[start_index].isoformat(),
        "end_date": market.dates[end_index].isoformat(),
        "days": end_index - start_index,
        "metrics": strategy_metrics,
        "turnover": round(strategy_ann_turnover, 6),
        "total_turnover": round(strategy_turnover, 6),
        "trades": strategy_trades,
        "trading_cost": round(strategy_cost, 6),
        "baseline": {
            "metrics": benchmark_metrics,
            "turnover": round(benchmark_ann_turnover, 6),
            "total_turnover": round(benchmark_turnover, 6),
            "trades": benchmark_trades,
            "trading_cost": round(benchmark_cost, 6),
        },
        "excess_return": round(
            float(strategy_metrics["annualized_return"])
            - float(benchmark_metrics["annualized_return"]),
            6,
        ),
        "excess_sharpe": excess_sharpe,
        "excess_max_drawdown": round(
            float(strategy_metrics["max_drawdown"])
            - float(benchmark_metrics["max_drawdown"]),
            6,
        ),
        "fitness": strategy_metrics["risk_adjusted_return"],
    }
    if include_curve:
        result["nav_curve"] = {
            "dates": [
                market.dates[index].isoformat()
                for index in range(start_index, end_index + 1)
            ],
            "strategy": [round(value, 6) for value in strategy_nav],
            "baseline": [round(value, 6) for value in benchmark_nav],
        }
    return result


def parse_data_split(value: str | Sequence[float]) -> tuple[float, float, float]:
    """解析训练/验证/留出比例，支持 '0.5,0.25,0.25'、'0.5/0.25/0.25' 或 '50/25/25'。"""
    if isinstance(value, str):
        parts = [part for part in value.replace("/", ",").split(",") if part.strip()]
        if len(parts) != 3:
            raise ValueError("--data-split 需要三个比例，例如 0.5,0.25,0.25")
        try:
            numbers = [float(part.strip()) for part in parts]
        except ValueError as exc:
            raise ValueError(f"数据切分比例非法: {value}") from exc
    else:
        numbers = [float(item) for item in value]
        if len(numbers) != 3:
            raise ValueError("数据切分需要三个比例")
    if all(item > 1.0 for item in numbers) and abs(sum(numbers) - 100.0) <= 1e-6:
        numbers = [item / 100.0 for item in numbers]
    total = sum(numbers)
    if not all(item > 0 for item in numbers) or abs(total - 1.0) > 1e-6:
        raise ValueError("数据切分比例必须为正且合计为 1（或 100%）")
    return (numbers[0], numbers[1], numbers[2])


def make_splits(
    n_dates: int,
    ratios: tuple[float, float, float] = (0.5, 0.25, 0.25),
    purge: int = 5,
    warmup: int = 60,
) -> dict[str, Any]:
    """按时间顺序切分 train / validation / holdout，并在边界留出 purge 间隔。"""
    if n_dates < 20:
        raise ValueError("净值数据点过少，无法进行 train/validation/holdout 切分")
    if purge < 0:
        raise ValueError("purge 不能为负数")
    train_ratio, val_ratio, holdout_ratio = ratios
    if abs(train_ratio + val_ratio + holdout_ratio - 1.0) > 1e-6:
        raise ValueError("切分比例合计必须为 1")
    train_end = int(n_dates * train_ratio) - 1
    val_start = train_end + 1 + purge
    val_end = int(n_dates * (train_ratio + val_ratio)) - 1
    holdout_start = val_end + 1 + purge
    holdout_end = n_dates - 1
    if train_end < 2 or val_end < val_start + 2 or holdout_end < holdout_start + 2:
        raise ValueError("净值数据或 purge 设置导致某个评估区间过短")
    effective_warmup = min(max(0, warmup), max(0, n_dates // 5))
    train_start = min(effective_warmup, max(0, train_end - 2))
    return {
        "ratios": {"train": train_ratio, "validation": val_ratio, "holdout": holdout_ratio},
        "purge": purge,
        "warmup": effective_warmup,
        "train": {"start": train_start, "end": train_end},
        "validation": {"start": val_start, "end": val_end},
        "holdout": {"start": holdout_start, "end": holdout_end},
    }


def evaluate_gene_on_splits(
    gene: Mapping[str, Any],
    market: MarketData,
    splits: Mapping[str, Any],
    *,
    cost_rate: float = 0.001,
    risk_free_rate: float = 0.02,
    baseline_weights: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """在 train / validation / holdout 三个区间分别回测基因。"""
    result: dict[str, Any] = {}
    for segment in ("train", "validation", "holdout"):
        bounds = splits[segment]
        result[segment] = run_backtest(
            gene,
            market,
            bounds["start"],
            bounds["end"],
            cost_rate=cost_rate,
            risk_free_rate=risk_free_rate,
            baseline_weights=baseline_weights,
        )
    return result
