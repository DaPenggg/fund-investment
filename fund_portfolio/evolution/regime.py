"""确定性市场状态（regime）识别：均线趋势 + 滚动波动率分位数。"""

from __future__ import annotations

import math
from typing import Sequence


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _sample_std(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
    return math.sqrt(variance)


def _rolling_volatility(
    returns: Sequence[float], end_index: int, window: int, periods_per_year: int
) -> float | None:
    """计算截至 end_index（含）最近 window 个日收益率的年化波动。"""
    start = end_index - window + 1
    if start < 0 or end_index >= len(returns):
        return None
    slice_ = returns[start : end_index + 1]
    if len(slice_) < 2:
        return None
    return _sample_std(slice_) * math.sqrt(periods_per_year)


def classify_regime(
    portfolio_navs: Sequence[float],
    index: int | None = None,
    periods_per_year: int = 252,
    short_window: int = 20,
    long_window: int = 60,
    vol_window: int = 20,
) -> dict[str, object]:
    """基于组合净值历史识别市场状态。

    只使用 index（含）之前的净值，绝不读取未来数据。
    标签示例：bull_lowvol / bull_highvol / bear_highvol / bear_lowvol /
    sideways_lowvol / sideways_highvol。
    """
    if not portfolio_navs:
        raise ValueError("识别市场状态需要至少 1 个净值点")
    idx = len(portfolio_navs) - 1 if index is None else index
    if idx < 0 or idx >= len(portfolio_navs):
        raise ValueError("index 超出净值序列范围")
    history = list(portfolio_navs[: idx + 1])
    if len(history) < 2:
        return {
            "label": "sideways_lowvol",
            "trend": "sideways",
            "vol_bucket": "low",
            "vol_percentile": 0.5,
            "volatility": 0.0,
            "ma_short": history[-1],
            "ma_long": history[-1],
            "last_nav": history[-1],
            "as_of_index": idx,
            "observations": len(history),
        }

    short_len = min(short_window, len(history))
    long_len = min(long_window, len(history))
    ma_short = _mean(history[-short_len:])
    ma_long = _mean(history[-long_len:])
    last_nav = history[-1]

    if ma_long <= 0:
        trend = "sideways"
    elif ma_short > ma_long * 1.001 and last_nav > ma_short:
        trend = "up"
    elif ma_short < ma_long * 0.999 and last_nav < ma_short:
        trend = "down"
    else:
        trend = "sideways"

    returns = [history[i] / history[i - 1] - 1.0 for i in range(1, len(history))]
    current_vol = _rolling_volatility(returns, len(returns) - 1, vol_window, periods_per_year)
    if current_vol is None:
        current_vol = _sample_std(returns[-vol_window:]) * math.sqrt(periods_per_year) if len(returns) >= 2 else 0.0

    rolling_vols: list[float] = []
    # end_index in returns corresponds to history index end_index + 1
    for end in range(vol_window - 1, len(returns)):
        vol = _rolling_volatility(returns, end, vol_window, periods_per_year)
        if vol is not None:
            rolling_vols.append(vol)
    if not rolling_vols:
        percentile = 0.5
    elif max(rolling_vols) <= 1e-12:
        percentile = 0.0
    elif max(rolling_vols) - min(rolling_vols) <= 1e-12:
        percentile = 0.5
    else:
        less_or_equal = sum(1 for v in rolling_vols if v <= current_vol + 1e-12)
        percentile = less_or_equal / len(rolling_vols)

    if percentile >= 0.65:
        vol_bucket = "high"
    elif percentile <= 0.35:
        vol_bucket = "low"
    else:
        vol_bucket = "mid"

    if trend == "up":
        label = "bull_highvol" if vol_bucket == "high" else "bull_lowvol"
    elif trend == "down":
        label = "bear_highvol" if vol_bucket == "high" else "bear_lowvol"
    else:
        label = "sideways_highvol" if vol_bucket == "high" else "sideways_lowvol"

    return {
        "label": label,
        "trend": trend,
        "vol_bucket": vol_bucket,
        "vol_percentile": round(percentile, 6),
        "volatility": round(current_vol, 6),
        "ma_short": round(ma_short, 6),
        "ma_long": round(ma_long, 6),
        "last_nav": round(last_nav, 6),
        "as_of_index": idx,
        "observations": len(history),
    }
