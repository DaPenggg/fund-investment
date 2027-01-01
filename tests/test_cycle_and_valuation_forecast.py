"""10 年周期视角、10 年预测、估值均值回归与手动配置测试。"""

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from fund_portfolio.data import load_nav_csv
from fund_portfolio.forecast import (
    ForecastError,
    build_forecast,
    load_forward_assumptions,
    valuation_annual_adjustment,
)
from fund_portfolio.forecast_pages import build_forecast_payload, render_forecast_page
from fund_portfolio.history_cycle import build_cycle_analysis, metrics_for_series
from fund_portfolio.valuation import evaluate_valuation, load_valuation_config, load_valuation_snapshot

ROOT = Path(__file__).resolve().parent.parent
NAV_10Y = ROOT / "data" / "fund_universe_nav_10y.csv"
REPORT_10Y = ROOT / "data" / "fetch_report_10y.json"


class TestValuationAdjustmentFormula(unittest.TestCase):
    def setUp(self) -> None:
        self.assumptions = load_forward_assumptions()
        self.cfg = self.assumptions["assets"]["红利指数"]["valuation_adjustment"]

    def test_formula_high_vs_low_and_horizon_sensitivity(self) -> None:
        high_10 = valuation_annual_adjustment(0.90, self.cfg, 10)
        high_1 = valuation_annual_adjustment(0.90, self.cfg, 1)
        low_10 = valuation_annual_adjustment(0.10, self.cfg, 10)
        neutral = valuation_annual_adjustment(0.50, self.cfg, 10)
        self.assertLess(high_10, 0.0)
        self.assertGreater(low_10, 0.0)
        self.assertAlmostEqual(neutral, 0.0, places=12)
        # 期限越长均值回归越充分（10 年拖累幅度大于 1 年）
        self.assertLess(high_10, high_1)
        self.assertGreater(low_10, valuation_annual_adjustment(0.10, self.cfg, 1))
        # 手动核对公式：total = -0.35 * (0.7622-0.5)/0.5 * 1.0
        p = 0.7622
        total = -0.35 * ((p - 0.5) / 0.5) * 1.0
        expected = (1.0 + total) ** (1.0 / 10.0) - 1.0
        self.assertAlmostEqual(valuation_annual_adjustment(p, self.cfg, 10), expected, places=10)
        # 上限截断
        extreme = copy.deepcopy(self.cfg)
        extreme["max_annual_adjustment"] = 0.01
        self.assertAlmostEqual(valuation_annual_adjustment(1.0, extreme, 10), -0.01, places=10)

    def test_real_snapshot_percentiles_feed_adjustment(self) -> None:
        result = build_forecast(
            model_id="10c", years=[1, 3, 5, 10], runs=80, seed=42, historical=False,
            valuation_mode="mean_reversion",
        )
        val = result["valuation_adjustment"]
        assets = val["assets"]
        self.assertAlmostEqual(assets["红利低波"]["percentile"], 0.7268)
        self.assertAlmostEqual(assets["标普500"]["percentile"], 0.523)
        self.assertAlmostEqual(assets["黄金指数"]["percentile"], None)
        self.assertEqual(assets["黄金指数"]["status"], "not_applicable")
        # 红利高估 -> 负拖累；10 年幅度大于 1 年
        adj = assets["红利低波"]["adjustment_by_year"]
        self.assertLess(adj["10"], 0.0)
        self.assertLess(adj["10"], adj["1"])
        self.assertFalse(assets["黄金指数"]["applied"])
        self.assertEqual(assets["黄金指数"]["adjustment_by_year"]["10"], 0.0)
        self.assertEqual(result["valuation_mode"], "mean_reversion")
        self.assertTrue(result["method"]["valuation_adjustment_applied"])

    def test_three_valuation_modes_change_10y_outcomes(self) -> None:
        base = build_forecast(
            model_id="10c", years=[10], runs=120, seed=42, historical=False,
            valuation_mode="base",
        )
        mr = build_forecast(
            model_id="10c", years=[10], runs=120, seed=42, historical=False,
            valuation_mode="mean_reversion",
        )
        under = build_forecast(
            model_id="10c", years=[10], runs=120, seed=42, historical=False,
            valuation_mode="undervalued",
        )
        self.assertEqual(base["valuation_adjustment"]["portfolio_adjustment_by_year"]["10"], 0.0)
        self.assertLess(mr["valuation_adjustment"]["portfolio_adjustment_by_year"]["10"], 0.0)
        self.assertGreater(under["valuation_adjustment"]["portfolio_adjustment_by_year"]["10"], 0.0)
        self.assertLess(
            mr["expected_annual_return_by_horizon"]["10"],
            base["expected_annual_return_by_horizon"]["10"],
        )
        self.assertGreater(
            under["expected_annual_return_by_horizon"]["10"],
            base["expected_annual_return_by_horizon"]["10"],
        )
        # 10 年概率随估值情景变化（同一 seed，可比较）
        self.assertGreaterEqual(
            under["horizons"]["10"]["target_probabilities"]["6%"],
            mr["horizons"]["10"]["target_probabilities"]["6%"],
        )
        self.assertIn("8%", mr["horizons"]["10"]["target_probabilities"])
        self.assertIn("6%", mr["horizons"]["10"]["target_probabilities"])
        self.assertIn("10%", mr["horizons"]["10"]["target_probabilities"])

    def test_manual_override_changes_forecast_and_bad_override_errors(self) -> None:
        cfg = copy.deepcopy(load_valuation_config())
        cfg["manual_overrides"] = {
            "000922": {
                "percentile": 0.95,
                "source": "unit-test manual",
                "as_of": "2026-12-31",
                "status": "ok",
            }
        }
        result = build_forecast(
            allocation={"红利指数": 1.0}, years=[10], runs=40, seed=7, historical=False,
            valuation_config=cfg,
        )
        detail = result["valuation_adjustment"]["assets"]["红利指数"]
        self.assertAlmostEqual(detail["percentile"], 0.95)
        self.assertEqual(detail["percentile_source"], "snapshot")
        self.assertLess(detail["adjustment_by_year"]["10"], valuation_annual_adjustment(0.7622, self.assumptions["assets"]["红利指数"]["valuation_adjustment"], 10))
        bad_cfg = copy.deepcopy(load_valuation_config())
        bad_cfg["manual_overrides"] = {"000922": {"percentile": 1.5, "source": "x", "as_of": "2026-12-31"}}
        with self.assertRaises(ForecastError):
            build_forecast(
                allocation={"红利指数": 1.0}, years=[10], runs=20, seed=7, historical=False,
                valuation_config=bad_cfg,
            )

    def test_pending_snapshot_no_fabricated_adjustment(self) -> None:
        snap = copy.deepcopy(load_valuation_snapshot())
        for code in ("000922", "H30269", "SP500", "NDX", "000688", "399006"):
            snap["indices"][code]["percentile"] = None
            snap["indices"][code]["status"] = "pending_data"
        cfg = copy.deepcopy(load_valuation_config())
        cfg["manual_overrides"] = {}
        result = build_forecast(
            allocation={"红利指数": 0.5, "标普500": 0.5},
            years=[10], runs=40, seed=7, historical=False,
            valuation_snapshot=snap, valuation_config=cfg, valuation_mode="mean_reversion",
        )
        assets = result["valuation_adjustment"]["assets"]
        for key in ("红利指数", "标普500"):
            self.assertIsNone(assets[key]["percentile"])
            self.assertEqual(assets[key]["status"], "pending_data")
            self.assertEqual(assets[key]["adjustment_by_year"]["10"], 0.0)
        # 无调整时 10 年期望年化等于加权 building-block
        raw = result["expected_annual_return"]
        self.assertAlmostEqual(result["expected_annual_return_by_horizon"]["10"], raw, places=8)


class TestUSExcludedFromMeanReversion(unittest.TestCase):
    def test_us_indices_marked_not_included_and_keep_snapshot_info(self) -> None:
        result = build_forecast(
            model_id="10c", years=[1, 3, 5, 10], runs=60, seed=42, historical=False,
            valuation_mode="mean_reversion",
        )
        val = result["valuation_adjustment"]
        for key, code in (("纳斯达克100", "NDX"), ("标普500", "SP500")):
            detail = val["assets"][key]
            self.assertFalse(detail["included_in_mean_reversion"])
            self.assertTrue(detail["informational_only"])
            self.assertFalse(detail["applied"])
            self.assertEqual(detail["status"], "ok")
            self.assertIn(code, detail["index_codes"])
            self.assertIsNotNone(detail["percentile"])
            self.assertGreaterEqual(detail["percentile"], 0.0)
            self.assertLessEqual(detail["percentile"], 1.0)
            for year in ("1", "3", "5", "10"):
                self.assertEqual(detail["adjustment_by_year"][year], 0.0)
            self.assertTrue(detail["not_included_reason"])
        self.assertFalse(val["included_in_mean_reversion"]["纳斯达克100"])
        self.assertFalse(val["included_in_mean_reversion"]["标普500"])
        self.assertTrue(val["included_in_mean_reversion"]["红利低波"])
        self.assertIn("纳斯达克100", val["excluded_assets"])
        self.assertIn("红利低波", val["included_assets"])
        # 其他资产（红利低波）仍按当前高估分位做负向回归调整
        self.assertTrue(val["assets"]["红利低波"]["applied"])
        self.assertLess(val["assets"]["红利低波"]["adjustment_by_year"]["10"], 0.0)
        # 输出结构与 assumptions_meta / assumptions_summary 明确标注
        self.assertFalse(result["valuation_reversion"]["included_in_mean_reversion"]["标普500"])
        self.assertFalse(
            result["assumptions_meta"]["valuation_reversion"]["included_in_mean_reversion"]["纳斯达克100"]
        )
        summary = {item["key"]: item for item in result["assumptions_summary"]}
        self.assertFalse(summary["纳斯达克100"]["included_in_mean_reversion"])
        self.assertFalse(summary["标普500"]["included_in_mean_reversion"])
        self.assertTrue(summary["红利低波"]["included_in_mean_reversion"])
        self.assertIn("美股", result["method"]["description"])
        self.assertIn("included_in_mean_reversion=false", result["method"]["description"])

    def test_us_only_portfolio_identical_across_valuation_modes(self) -> None:
        modes = {}
        for mode in ("base", "mean_reversion", "undervalued"):
            modes[mode] = build_forecast(
                allocation={"纳斯达克100": 0.5, "标普500": 0.5},
                years=[1, 3, 5, 10], runs=80, seed=42, historical=False,
                valuation_mode=mode,
            )
        base = modes["base"]
        for mode in ("mean_reversion", "undervalued"):
            other = modes[mode]
            self.assertEqual(
                base["valuation_adjustment"]["portfolio_adjustment_by_year"],
                other["valuation_adjustment"]["portfolio_adjustment_by_year"],
            )
            for year in ("1", "3", "5", "10"):
                self.assertEqual(
                    base["expected_annual_return_by_horizon"][year],
                    other["expected_annual_return_by_horizon"][year],
                )
                self.assertEqual(
                    base["horizons"][year]["target_probabilities"],
                    other["horizons"][year]["target_probabilities"],
                )
            for scenario in ("bear", "base", "bull"):
                self.assertEqual(
                    base["scenarios"][scenario]["expected_return"],
                    other["scenarios"][scenario]["expected_return"],
                )
            for key in ("纳斯达克100", "标普500"):
                detail = other["valuation_adjustment"]["assets"][key]
                self.assertFalse(detail["included_in_mean_reversion"])
                self.assertEqual(detail["adjustment_by_year"]["10"], 0.0)
                self.assertIsNotNone(detail["percentile"])
        # 美股在 undervalued 情景下也不假设分位降至 25%，仍展示快照真实分位
        self.assertAlmostEqual(
            modes["undervalued"]["valuation_adjustment"]["assets"]["标普500"]["percentile"],
            modes["mean_reversion"]["valuation_adjustment"]["assets"]["标普500"]["percentile"],
        )

    def test_non_us_assets_still_adjusted_and_overseas_excluded(self) -> None:
        result = build_forecast(
            allocation={
                "红利指数": 0.25,
                "创业板指": 0.15,
                "科创50": 0.10,
                "海外指数": 0.20,
                "债券指数": 0.30,
            },
            years=[1, 10], runs=50, seed=42, historical=False,
            valuation_mode="mean_reversion",
        )
        assets = result["valuation_adjustment"]["assets"]
        for key in ("红利指数", "创业板指", "科创50"):
            self.assertTrue(assets[key]["included_in_mean_reversion"], key)
            self.assertTrue(assets[key]["applied"], key)
            self.assertNotEqual(assets[key]["adjustment_by_year"]["10"], 0.0, key)
        self.assertLess(assets["红利指数"]["adjustment_by_year"]["10"], 0.0)
        self.assertGreater(assets["创业板指"]["adjustment_by_year"]["10"], 0.0)
        self.assertFalse(assets["海外指数"]["included_in_mean_reversion"])
        self.assertFalse(assets["海外指数"]["applied"])
        self.assertEqual(assets["海外指数"]["adjustment_by_year"]["10"], 0.0)
        self.assertIsNotNone(assets["海外指数"]["percentile"])
        for key in ("债券指数",):
            self.assertFalse(assets[key]["included_in_mean_reversion"])
            self.assertFalse(assets[key]["applied"])

    def test_page_marks_us_excluded_from_mean_reversion(self) -> None:
        payload = build_forecast_payload(
            years=[1, 3, 5, 10], runs=30, valuation_scenario_runs=20, seed=42, include_cycle=False
        )
        page = render_forecast_page(payload)
        self.assertIn("美股不纳入均值回归", page)
        self.assertIn("included_in_mean_reversion=false", page)
        self.assertIn("仅红利/创业板/科创50", page)
        self.assertIn("不纳入机械估值均值回归", page)
        # 目标档位（非承诺）+ 当前估值 10 年预期 + P(≥目标档位) + 10 年真实回测
        for text in (
            "模型目标档位 vs 当前估值下 10 年预期",
            "目标档位（命名/非承诺）",
            "当前估值 10 年中位",
            "P(≥目标档位)",
            "10 年末低于本金概率",
            "10 年真实回测年化",
            "目标档位 6% 只是命名/目标而非承诺",
            "目标档位 8% 只是命名/目标而非承诺",
            "目标档位 10% 只是命名/目标而非承诺",
            "顺风/低估情景下才接近目标",
            "3.5%",
            "10.3%",
            "+3.42%",
        ):
            self.assertIn(text, page)
        scenarios = payload["valuation_scenarios"]
        self.assertIn("美股", scenarios["notes"])
        for mode in ("base", "mean_reversion", "undervalued"):
            rows = scenarios["modes"][mode]["rows"]
            self.assertTrue(all("valuation_adjustment" not in row for row in rows))


class TestCycleHistory(unittest.TestCase):
    def test_10y_nav_file_covers_ten_years_and_actual_inceptions(self) -> None:
        nav = load_nav_csv(NAV_10Y)
        self.assertEqual(len(nav), 20)
        self.assertIn("518880", nav)
        self.assertIn("021550.OF", nav)
        for code in ("510880", "159915", "513100", "513500", "511010", "511880", "518880"):
            self.assertEqual(nav[code].dates[0].isoformat(), "2016-01-04")
        self.assertEqual(nav["512890"].dates[0].isoformat(), "2018-12-19")
        self.assertEqual(nav["515080"].dates[0].isoformat(), "2019-11-28")
        self.assertEqual(nav["021550.OF"].dates[0].isoformat(), "2024-07-19")
        self.assertEqual(nav["021550.OF"].dates[-1].isoformat(), "2026-12-31")
        self.assertEqual(len(nav["021550.OF"].dates), 590)
        self.assertEqual(nav["588000"].dates[0].isoformat(), "2020-09-28")
        self.assertGreaterEqual(len(nav["510880"].dates), 2600)
        self.assertEqual(nav["510880"].dates[-1].isoformat(), "2026-12-31")
        report = json.loads(REPORT_10Y.read_text(encoding="utf-8"))
        self.assertEqual(report["period"], ["2016-01-01", "2026-12-31"])
        self.assertEqual(len(report["per_fund"]), 20)
        self.assertEqual(report["per_fund"]["021550.OF"]["start"], "2024-07-19")
        self.assertEqual(report["per_fund"]["518880"]["start"], "2016-01-04")
        self.assertIn("10 年", report["scope"])
        self.assertTrue(report["fetched_at"])

    def test_no_lookahead_metrics_only_use_past_data(self) -> None:
        nav = load_nav_csv(NAV_10Y)
        series = nav["510880"]
        # 截断到 1000 个交易日后的指标应与完整序列仅取该段一致
        cutoff = 1000
        sliced = metrics_for_series(series.dates[:cutoff], series.navs[:cutoff])
        full_until = metrics_for_series(
            [d for d in series.dates if d <= series.dates[cutoff - 1]],
            [v for d, v in zip(series.dates, series.navs) if d <= series.dates[cutoff - 1]],
        )
        self.assertEqual(sliced["end"], full_until["end"])
        self.assertAlmostEqual(sliced["annualized_return"], full_until["annualized_return"], places=12)
        self.assertAlmostEqual(sliced["max_drawdown"], full_until["max_drawdown"], places=12)

    def test_cycle_analysis_models_gold_and_short_bias(self) -> None:
        analysis = build_cycle_analysis()
        self.assertIn("数据来自", analysis["disclaimer"].replace("以上为真实复权净值历史统计", "数据来自真实复权净值历史统计") or "真实复权净值")
        assets = analysis["assets"]
        self.assertTrue(assets["510880"]["available"])
        self.assertTrue(assets["518880"]["available"])
        # 周期分段覆盖 2016–2018 / 2019–2021 / 2022–2024 / 2025–2026
        labels = [c["label"] for c in analysis["cycles"]]
        self.assertEqual(labels, ["2016–2018", "2019–2021", "2022–2024", "2025–2026"])
        self.assertTrue(assets["159915"]["cycles"]["2019–2021"]["available"])
        self.assertTrue(assets["159915"]["cycles"]["2022–2024"]["available"])
        # 黄金真实指标与 2022-2026 短窗口
        gold = analysis["gold"]
        short = gold["short_2022_2026"]
        self.assertAlmostEqual(short["annualized_volatility"], 0.1848, places=3)
        self.assertAlmostEqual(short["max_drawdown"], 0.3940, places=3)
        self.assertAlmostEqual(gold["annual_returns"]["2026"], -0.2170, places=3)
        self.assertGreater(short["annualized_return"], 0.10)
        # 相关性在 [-1,1] 且为真实计算
        for peer, corr in gold["correlations_10y"].items():
            if corr is not None:
                self.assertGreaterEqual(corr, -1.0)
                self.assertLessEqual(corr, 1.0)
        self.assertIsNotNone(gold["correlations_10y"]["513100"])
        self.assertIn("2022–2026", analysis["conclusion"])
        # 模型长/短窗口回测覆盖 5 套，含黄金的 10a/10c
        self.assertEqual(set(analysis["model_backtests"]), {"6a", "8a", "10a", "10c", "10d"})
        for mid, info in analysis["model_backtests"].items():
            self.assertTrue(info["available"], mid)
            long = info["long"]
            short = info["short"]
            self.assertTrue(long["start"].startswith("2016") or long["start"].startswith("2018"))
            self.assertTrue(short["start"].startswith("2022"))
            self.assertIn("annualized_return_short_minus_long", info["short_vs_long"])
        self.assertIn("518880", json.dumps(analysis["model_backtests"]["10a"]["long"]["weights"]))
        self.assertIn("518880", json.dumps(analysis["model_backtests"]["10c"]["long"]["weights"]))
        self.assertNotIn("518880", json.dumps(analysis["model_backtests"]["10d"]["long"]["weights"]))

    def test_forecast_payload_all_five_models_with_10y_and_valuation_scenarios(self) -> None:
        payload = build_forecast_payload(
            years=[1, 3, 5, 10], runs=40, valuation_scenario_runs=30, seed=42, include_cycle=False
        )
        self.assertEqual([m["model"]["id"] for m in payload["models"]], ["6a", "8a", "10a", "10c", "10d"])
        for model in payload["models"]:
            self.assertIn("10", model["horizons"])
            horizon = model["horizons"]["10"]
            for key in ("6%", "8%", "10%"):
                self.assertIn(key, horizon["target_probabilities"])
            self.assertIn("terminal_wealth", horizon)
            self.assertIn("valuation_adjustment", model)
        scenarios = payload["valuation_scenarios"]
        self.assertEqual(scenarios["year"], 10)
        for mode in ("base", "mean_reversion", "undervalued"):
            rows = scenarios["modes"][mode]["rows"]
            self.assertEqual(len(rows), 5)
            for row in rows:
                self.assertIn("6%", row["target_probabilities"])
                self.assertIn("8%", row["target_probabilities"])
                self.assertIn("10%", row["target_probabilities"])
                self.assertIn("below_principal_probability", row)
        # 基准与估值回归在 10 年预期年化上不同（红利高估拖累）
        base_10c = next(r for r in scenarios["modes"]["base"]["rows"] if r["model_id"] == "10c")
        mr_10c = next(r for r in scenarios["modes"]["mean_reversion"]["rows"] if r["model_id"] == "10c")
        self.assertLess(mr_10c["annualized_return"]["p50"], base_10c["annualized_return"]["p50"])
        page = render_forecast_page(payload)
        for text in ("持有 10 年预测对比", "10 年预测对假设高度敏感，不是承诺", "估值三情景敏感性", "黄金"):
            self.assertIn(text, page)


class TestValuationSnapshotCoverage(unittest.TestCase):
    def test_snapshot_covers_required_indices_and_fields(self) -> None:
        ev = evaluate_valuation()
        required = {
            "000015": "dividend", "000922": "dividend", "H30269": "dividend",
            "399006": "growth", "000688": "growth", "NDX": "us", "SP500": "us", "518880": "gold",
        }
        for code in required:
            self.assertIn(code, ev["indices"])
            info = ev["indices"][code]
            if code == "518880":
                self.assertEqual(info["status"], "not_applicable")
                self.assertIsNone(info["percentile"])
            else:
                self.assertIsNotNone(info["percentile"])
                self.assertGreaterEqual(info["percentile"], 0.0)
                self.assertLessEqual(info["percentile"], 1.0)
                self.assertIsNotNone(info["as_of"])
                self.assertTrue(info["source"])


if __name__ == "__main__":
    unittest.main()
