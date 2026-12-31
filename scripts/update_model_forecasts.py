#!/usr/bin/env python3
"""从当前前瞻预测与 10 年真实回测同步模型库的预期字段。

用途：
- 读取 ``data/model_portfolios.json``；
- 对 5 套模型运行 10 年前瞻预测（默认 4000 次，seed=42，mean_reversion：
  仅红利/创业板/科创50 纳入估值均值回归，美股 NDX/SP500 不纳入）；
- 读取 ``fund_portfolio.history_cycle.build_cycle_analysis`` 的 10 年真实回测；
- 将当前估值下 10 年预期（中位/p5~p95/P(≥目标档位)/低于本金/回撤）、
  10 年真实回测与说明写入每个模型的 ``current_forecast``，并同步旧的
  expected_* 文案字段，避免页面出现与 forecast 不一致的过时静态区间。

用法:
    python3 scripts/update_model_forecasts.py            # 更新 data/model_portfolios.json
    python3 scripts/update_model_forecasts.py --check    # 只校验是否已同步（不写文件）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fund_portfolio.forecast import build_forecast
from fund_portfolio.history_cycle import build_cycle_analysis
from fund_portfolio.model_portfolios import (
    DEFAULT_LIBRARY_PATH,
    validate_model_library,
)


def _pct(value: Any, digits: int = 1) -> str:
    return f"{float(value) * 100:.{digits}f}%"


def _summary_text(
    target: float,
    p50: float,
    p5: float,
    p95: float,
    prob_target: float,
) -> str:
    return (
        f"目标档位 {target:g}% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 "
        f"{_pct(p50, 1)} 附近（p5~p95 {_pct(p5, 1)}~{_pct(p95, 1)}，"
        f"P(≥目标档位) {_pct(prob_target, 1)}）；仅顺风/低估情景下才接近目标。"
    )


def build_current_forecast(
    model: Mapping[str, Any],
    result: Mapping[str, Any],
    backtest: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """从 build_forecast 结果与 10 年真实回测构造 current_forecast 字段。"""
    target = float(model["target_annual_return"])
    horizon = result["horizons"]["10"]
    ann = horizon["annualized_return"]
    probs = horizon["target_probabilities"]
    mdd = horizon["max_drawdown"]
    prob_key = f"{target:g}%"
    if prob_key not in probs:
        raise ValueError(f"模型 {model.get('id')} 的目标档位 {prob_key} 缺失于预测概率")
    prob_target = float(probs[prob_key])
    p5 = float(ann["p5"])
    p50 = float(ann["p50"])
    p95 = float(ann["p95"])
    mdd_p50 = float(mdd["p50"])
    mdd_p95 = float(mdd["p95"])
    below = float(
        horizon.get("below_principal_probability", horizon.get("loss_probability", 0.0))
    )
    expected_annual = float(result["expected_annual_return_by_horizon"]["10"])
    volatility = float(result["expected_volatility"])
    backtest_payload: dict[str, Any] = {}
    if backtest:
        backtest_payload = {
            "start": backtest.get("start"),
            "end": backtest.get("end"),
            "annualized_return": round(float(backtest["annualized_return"]), 8),
            "annualized_volatility": round(float(backtest["annualized_volatility"]), 8),
            "max_drawdown": round(float(backtest["max_drawdown"]), 8),
        }
    return {
        "as_of": result.get("as_of", "2027-01-01"),
        "horizon_years": 10,
        "runs": int(result.get("runs", 4000)),
        "seed": int(result.get("seed", 42)),
        "scenario": str(result.get("valuation_mode", "mean_reversion")),
        "scenario_label": (
            "当前估值均值回归（仅红利/创业板/科创50；美股 NDX/SP500 不纳入）"
        ),
        "target_annual_return": target,
        "expected_annual_return": round(expected_annual, 8),
        "annualized_p5": round(p5, 8),
        "annualized_p50": round(p50, 8),
        "annualized_p95": round(p95, 8),
        "prob_target": round(prob_target, 8),
        "prob_target_label": f"P(≥目标档位 {target:g}%)",
        "prob_below_principal": round(below, 8),
        "max_drawdown_p50": round(mdd_p50, 8),
        "max_drawdown_p95": round(mdd_p95, 8),
        "expected_volatility": round(volatility, 8),
        "backtest_10y": backtest_payload,
        "summary_text": _summary_text(target, p50, p5, p95, prob_target),
        "note": (
            "目标档位（模型名中的 6%/8%/10%）是命名/目标而非承诺；"
            "current_forecast 由 scripts/update_model_forecasts.py 从 10 年前瞻预测"
            "（含真实估值均值回归；美股不纳入）与 10 年真实回测自动生成，"
            "与 forecast.html / forecast.json 口径一致。"
        ),
    }


def update_model_library(
    library: Mapping[str, Any],
    *,
    runs: int = 4000,
    seed: int = 42,
    cycle_analysis: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """返回更新后的模型库副本与各模型 forcecast 摘要（便于测试/校验）。"""
    data = json.loads(json.dumps(library, ensure_ascii=False))
    cycle = cycle_analysis if cycle_analysis is not None else build_cycle_analysis()
    backtests = (cycle or {}).get("model_backtests") or {}
    records: dict[str, dict[str, Any]] = {}
    for model in data.get("models", []):
        model_id = str(model["id"])
        result = build_forecast(
            model_id=model_id,
            library=data,
            years=[10],
            runs=runs,
            seed=seed,
            valuation_mode="mean_reversion",
        )
        backtest_info = (backtests.get(model_id) or {}).get("long") or {}
        current = build_current_forecast(model, result, backtest_info)
        records[model_id] = current
        model["current_forecast"] = current
        model["expected_annual_return"] = (
            f"{_pct(current['annualized_p50'], 2)}（当前估值 10 年中位，非承诺）"
        )
        model["expected_annual_return_range"] = {
            "min": round(current["annualized_p5"] * 100, 2),
            "max": round(current["annualized_p95"] * 100, 2),
        }
        model["expected_volatility"] = _pct(current["expected_volatility"], 2)
        model["expected_max_drawdown"] = (
            f"中位 {_pct(current['max_drawdown_p50'], 2)} / p95 {_pct(current['max_drawdown_p95'], 2)}"
        )
        model.pop("expected_volatility_range", None)
        model.pop("expected_max_drawdown_range", None)
    data["forecast_basis"] = {
        "as_of": "2027-01-01",
        "horizon_years": 10,
        "runs": runs,
        "seed": seed,
        "scenario": "mean_reversion",
        "scenario_label": "当前估值均值回归（仅红利/创业板/科创50；美股 NDX/SP500 不纳入）",
        "backtest_window": "10 年真实复权净值（各基金从实际成立/可得日起）",
        "generator": "scripts/update_model_forecasts.py",
        "note": (
            "模型名中的 6%/8%/10% 为目标档位/命名而非承诺；"
            "current_forecast / expected_* 字段由脚本从当前 10 年前瞻预测与 10 年真实回测生成，"
            "不得手工改写成与 forecast 不一致的静态区间。"
        ),
    }
    return data, records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="从 10 年前瞻预测与 10 年真实回测同步 data/model_portfolios.json"
    )
    parser.add_argument("--library", default=str(DEFAULT_LIBRARY_PATH), help="模型库 JSON 路径")
    parser.add_argument("--runs", type=int, default=4000, help="模拟次数，默认 4000")
    parser.add_argument("--seed", type=int, default=42, help="随机种子，默认 42")
    parser.add_argument("--check", action="store_true", help="只校验，不写入文件")
    args = parser.parse_args(argv)

    path = Path(args.library)
    if not path.is_absolute():
        candidate = Path.cwd() / path
        path = candidate if candidate.exists() else (ROOT / path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    updated, records = update_model_library(raw, runs=args.runs, seed=args.seed)
    validate_model_library(updated)
    if args.check:
        existing = {
            str(model["id"]): model.get("current_forecast")
            for model in raw.get("models", [])
        }
        mismatches = [
            mid for mid, record in records.items() if existing.get(mid) != record
        ]
        if mismatches:
            print(f"模型前瞻字段未同步: {mismatches}")
            return 1
        print("模型前瞻字段已与当前 forecast/10 年回测同步")
        return 0
    path.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for mid, record in records.items():
        print(
            f"{mid}: 目标档位 {record['target_annual_return']:g}% | "
            f"10年中位 {_pct(record['annualized_p50'], 2)} | "
            f"p5~p95 {_pct(record['annualized_p5'], 2)}~{_pct(record['annualized_p95'], 2)} | "
            f"P(≥目标) {_pct(record['prob_target'], 1)} | "
            f"低于本金 {_pct(record['prob_below_principal'], 1)}"
        )
    print(f"已更新: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
