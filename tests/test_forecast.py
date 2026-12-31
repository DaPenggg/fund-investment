"""前瞻预测、目标规划、CLI、Web 与静态页面测试。"""

from __future__ import annotations

import copy
import json
import math
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.forecast import (
    ForecastError,
    apply_assumption_overrides,
    build_forecast,
    build_plan,
    compute_assumption_covariance,
    estimate_covariance,
    load_forward_assumptions,
    normalize_allocation,
    portfolio_volatility,
    required_monthly_contribution,
    validate_forward_assumptions,
    valuation_annual_adjustment,
)
from fund_portfolio.forecast_pages import (
    build_forecast_payload,
    render_forecast_page,
    write_forecast_pages,
)
from fund_portfolio.web import create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "fund_portfolio", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )


def _write_small_market_data(directory: Path, days: int) -> tuple[Path, Path]:
    """写入两只合成基金的短 NAV 与元数据，用于测试历史/回退分支。"""
    nav_path = directory / f"nav_{days}.csv"
    meta_path = directory / f"meta_{days}.csv"
    lines = ["date,fund_code,nav"]
    start_year = 2025
    for index in range(days):
        month = 1 + index // 28
        day = 1 + index % 28
        date_text = f"{start_year}-{month:02d}-{day:02d}"
        lines.append(f"{date_text},A0001,{1.0 + 0.002 * index + 0.01 * math.sin(index / 3):.6f}")
        lines.append(f"{date_text},B0002,{1.0 + 0.0005 * index + 0.004 * math.cos(index / 5):.6f}")
    nav_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta_path.write_text(
        "fund_code,name,category,sub_type\n"
        "A0001,测试红利,红利指数,上证红利\n"
        "B0002,测试债券,债券指数,国债\n",
        encoding="utf-8",
    )
    return nav_path, meta_path


class TestForwardAssumptions(unittest.TestCase):
    def setUp(self) -> None:
        self.assumptions = load_forward_assumptions()

    def test_default_assumptions_structure_and_examples(self) -> None:
        validate_forward_assumptions(self.assumptions)
        self.assertEqual(self.assumptions["as_of"], "2027-01-01")
        assets = self.assumptions["assets"]
        for key in (
            "红利指数",
            "红利低波",
            "创业板指",
            "科创50",
            "标普500",
            "纳斯达克100",
            "海外指数",
            "债券指数",
            "货币指数",
            "黄金指数",
        ):
            self.assertIn(key, assets)
        self.assertNotIn("A股宽基指数", assets)
        # 默认期限/模拟次数/目标补齐 10 年与 8%
        self.assertEqual(self.assumptions["default_years"], [1, 3, 5, 10])
        self.assertGreaterEqual(self.assumptions["default_runs"], 4000)
        self.assertEqual(self.assumptions["default_targets"], [0.06, 0.08, 0.10])
        self.assertEqual(self.assumptions["default_seed"], 42)
        for key, asset in assets.items():
            adj = asset.get("valuation_adjustment")
            self.assertIsInstance(adj, dict, f"{key} 缺少 valuation_adjustment")
            self.assertIn("horizon_sensitivity", adj)
            self.assertIn("formula", adj)
            self.assertIn("source", adj)
        self.assertFalse(assets["黄金指数"]["valuation_adjustment"]["enabled"])
        self.assertEqual(assets["黄金指数"]["asset_class"], "gold")
        self.assertAlmostEqual(assets["黄金指数"]["scenarios"]["base"]["expected_return"], 0.025)
        self.assertIn("valuation_scenarios", self.assumptions)
        self.assertIn("mean_reversion", self.assumptions["valuation_scenarios"]["modes"])
        for key, asset in assets.items():
            blocks = asset["building_blocks"]
            for field in (
                "dividend_yield",
                "earnings_growth",
                "valuation_change",
                "yield_to_maturity",
            ):
                self.assertIn(field, blocks, f"{key} 缺少 building block {field}")
            self.assertIn("scenarios", asset)
            for scenario in ("bear", "base", "bull"):
                self.assertIn(scenario, asset["scenarios"])
                self.assertIn("expected_return", asset["scenarios"][scenario])
                self.assertIn("rationale", asset["scenarios"][scenario])
            self.assertTrue(asset["source"])
            self.assertTrue(asset["notes"])
            self.assertEqual(asset["as_of"], "2027-01-01")
        # 示例基准区间与基准点（小数）
        assets_expect = {
            "红利指数": (0.065, 0.090, 0.075),
            "红利低波": (0.067, 0.085, 0.076),
            "创业板指": (0.037, 0.088, 0.055),
            "科创50": (0.040, 0.091, 0.058),
            "标普500": (0.050, 0.075, 0.058),
            "纳斯达克100": (0.060, 0.090, 0.071),
            "债券指数": (0.025, 0.035, 0.030),
            "货币指数": (0.015, 0.020, 0.0175),
            "黄金指数": (0.015, 0.035, 0.025),
        }
        for key, (low, high, base) in assets_expect.items():
            rng = assets[key]["expected_return_range"]
            self.assertAlmostEqual(rng["min"], low, places=6)
            self.assertAlmostEqual(rng["max"], high, places=6)
            self.assertAlmostEqual(assets[key]["scenarios"]["base"]["expected_return"], base, places=6)
        # 情景权重合计 1
        self.assertAlmostEqual(sum(self.assumptions["scenario_weights"].values()), 1.0)
        # 债券填了 YTM，股票指数未填 YTM；条件成长资产含高波动来源说明
        self.assertIsNone(assets["红利指数"]["building_blocks"]["yield_to_maturity"])
        self.assertAlmostEqual(assets["债券指数"]["building_blocks"]["yield_to_maturity"], 0.03)
        self.assertIsNone(assets["创业板指"]["building_blocks"]["yield_to_maturity"])
        self.assertIn("历史", assets["创业板指"]["notes"])
        self.assertIn("0.85", assets["科创50"]["notes"])
        self.assertAlmostEqual(assets["创业板指"]["volatility"], 0.32)
        self.assertAlmostEqual(assets["科创50"]["volatility"], 0.34)

    def test_validation_rejects_bad_assumptions(self) -> None:
        bad = copy.deepcopy(self.assumptions)
        bad["scenario_weights"]["base"] = 0.9
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        bad["assets"]["红利指数"]["volatility"] = -0.1
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        bad["assets"]["红利指数"]["asset_class"] = "crypto"
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        del bad["assets"]["红利指数"]["building_blocks"]["dividend_yield"]
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        bad["assets"]["标普500"]["expected_return_range"] = {"min": 0.08, "max": 0.05}
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        del bad["assets"]["债券指数"]["scenarios"]["bear"]
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        bad["assets"]["红利指数"]["valuation_adjustment"]["horizon_sensitivity"]["10"] = -1
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        bad["assets"]["红利指数"]["valuation_adjustment"]["neutral_percentile"] = 1.2
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

        bad = copy.deepcopy(self.assumptions)
        bad["assets"]["标普500"]["valuation_adjustment"]["included_in_mean_reversion"] = "no"
        with self.assertRaises(ForecastError):
            validate_forward_assumptions(bad)

    def test_file_and_cli_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            override_path = Path(tmp) / "override.json"
            override_path.write_text(
                json.dumps(
                    {
                        "assets": {
                            "标普500": {
                                "scenarios": {"base": {"expected_return": 0.065}}
                            }
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            loaded = load_forward_assumptions(override_path)
            self.assertAlmostEqual(
                loaded["assets"]["标普500"]["scenarios"]["base"]["expected_return"], 0.065
            )
            # 其他字段仍来自默认文件（深合并）
            self.assertAlmostEqual(
                loaded["assets"]["标普500"]["scenarios"]["bear"]["expected_return"], 0.050
            )
            self.assertIn("红利指数", loaded["assets"])
            self.assertIn("创业板指", loaded["assets"])
            self.assertNotIn("A股宽基指数", loaded["assets"])

        overridden = apply_assumption_overrides(
            self.assumptions,
            ["assets.纳斯达克100.scenarios.base.expected_return=0.075"],
        )
        self.assertAlmostEqual(
            overridden["assets"]["纳斯达克100"]["scenarios"]["base"]["expected_return"], 0.075
        )
        self.assertAlmostEqual(
            self.assumptions["assets"]["纳斯达克100"]["scenarios"]["base"]["expected_return"],
            0.071,
        )
        with self.assertRaises(ForecastError):
            apply_assumption_overrides(self.assumptions, ["bad-without-equals"])


class TestForecastEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.assumptions = load_forward_assumptions()

    def test_normalize_allocation_from_weights_and_portfolio(self) -> None:
        weights = normalize_allocation({"标普500": 0.6, "债券指数": 0.4}, self.assumptions)
        self.assertAlmostEqual(weights["标普500"], 0.6)
        self.assertAlmostEqual(weights["债券指数"], 0.4)
        portfolio = load_portfolio(PORTFOLIO)
        raw = {
            "funds": [
                {
                    "category": fund.category,
                    "target_weight": fund.target_weight,
                }
                for fund in portfolio.funds
            ]
        }
        normalized = normalize_allocation(raw, self.assumptions)
        self.assertAlmostEqual(sum(normalized.values()), 1.0)
        self.assertIn("红利指数", normalized)
        self.assertIn("海外指数", normalized)
        self.assertIn("债券指数", normalized)
        self.assertIn("货币指数", normalized)
        # 未归一权重自动归一
        normalized2 = normalize_allocation({"标普500": 2, "债券指数": 1}, self.assumptions)
        self.assertAlmostEqual(normalized2["标普500"], 2 / 3)
        with self.assertRaises(ForecastError):
            normalize_allocation({"不存在": 1}, self.assumptions)

    def test_forecast_outputs_and_determinism(self) -> None:
        years = [1, 3, 5, 10]
        first = build_forecast(model_id="10c", years=years, runs=180, seed=123)
        second = build_forecast(model_id="10c", years=years, runs=180, seed=123)
        self.assertEqual(
            json.dumps(first, ensure_ascii=False, sort_keys=True),
            json.dumps(second, ensure_ascii=False, sort_keys=True),
        )
        other_seed = build_forecast(model_id="10c", years=years, runs=180, seed=124)
        self.assertNotEqual(
            first["horizons"]["5"]["annualized_return"]["p50"],
            other_seed["horizons"]["5"]["annualized_return"]["p50"],
        )
        self.assertEqual(first["model"]["id"], "10c")
        self.assertEqual(first["years"], [1, 3, 5, 10])
        self.assertAlmostEqual(sum(first["allocation"].values()), 1.0)
        self.assertIn("bear", first["scenarios"])
        self.assertIn("base", first["scenarios"])
        self.assertIn("bull", first["scenarios"])
        self.assertIn("不构成投资建议", first["disclaimer"])
        self.assertIn("不是对未来收益的预测", first["disclaimer"])
        range_info = first["expected_annual_return_range"]
        self.assertLessEqual(range_info["min"], range_info["max"])
        self.assertGreater(first["expected_volatility"], 0)
        for year in ("1", "3", "5", "10"):
            horizon = first["horizons"][year]
            for metric in ("cumulative_return", "annualized_return"):
                values = horizon[metric]
                ordered = [values["p5"], values["p25"], values["p50"], values["p75"], values["p95"]]
                self.assertEqual(ordered, sorted(ordered), f"{year} {metric} 分位应单调")
            mdd = horizon["max_drawdown"]
            self.assertLessEqual(mdd["p5"], mdd["p50"])
            self.assertLessEqual(mdd["p50"], mdd["p95"])
            for prob in list(horizon["target_probabilities"].values()) + [
                horizon["loss_probability"]
            ]:
                self.assertGreaterEqual(prob, 0.0)
                self.assertLessEqual(prob, 1.0)
            self.assertIn("6%", horizon["target_probabilities"])
            self.assertIn("8%", horizon["target_probabilities"])
            self.assertIn("10%", horizon["target_probabilities"])
            self.assertIn("terminal_wealth", horizon)
            self.assertIn("below_principal_probability", horizon)
            self.assertAlmostEqual(
                horizon["terminal_wealth"]["p50"],
                1.0 + horizon["cumulative_return"]["p50"],
                places=9,
            )
            self.assertAlmostEqual(
                horizon["below_principal_probability"], horizon["loss_probability"], places=9
            )
            for scenario in ("bear", "base", "bull"):
                sc_horizon = first["scenarios"][scenario]["horizons"][year]
                self.assertLessEqual(
                    sc_horizon["annualized_return"]["p5"],
                    sc_horizon["annualized_return"]["p95"],
                )
        # 高目标概率不应高于低目标概率
        horizon5 = first["horizons"]["5"]
        self.assertGreaterEqual(
            horizon5["target_probabilities"]["6%"],
            horizon5["target_probabilities"]["10%"],
        )
        # 期限越长，分位区间越宽（累计收益）
        cum1 = first["horizons"]["1"]["cumulative_return"]
        cum5 = first["horizons"]["5"]["cumulative_return"]
        cum10 = first["horizons"]["10"]["cumulative_return"]
        self.assertGreater(cum5["p95"] - cum5["p5"], cum1["p95"] - cum1["p5"])
        self.assertGreater(cum10["p95"] - cum10["p5"], cum5["p95"] - cum5["p5"])
        # 10 年估值回归调整幅度应大于 1 年（期限敏感度）
        adj = first["valuation_adjustment"]["portfolio_adjustment_by_year"]
        self.assertGreater(abs(adj["10"]), abs(adj["1"]))
        self.assertEqual(first["valuation_mode"], "mean_reversion")
        self.assertIn("红利低波", first["valuation_adjustment"]["assets"])
        self.assertAlmostEqual(first["valuation_adjustment"]["assets"]["红利低波"]["percentile"], 0.7268)

    def test_covariance_historical_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dir_path = Path(tmp)
            long_nav, long_meta = _write_small_market_data(dir_path, days=70)
            result = build_forecast(
                allocation={"红利指数": 0.5, "债券指数": 0.5},
                years=1,
                runs=100,
                seed=1,
                nav_path=long_nav,
                metadata_path=long_meta,
                min_observations=30,
            )
            self.assertTrue(result["method"]["historical_nav_used"])
            sources = result["volatility_sources"]
            self.assertEqual(sources["红利指数"]["volatility_source"], "historical")
            self.assertEqual(sources["债券指数"]["volatility_source"], "historical")
            self.assertGreater(sources["红利指数"]["observations"], 0)
            self.assertGreater(result["expected_volatility"], 0)

            short_nav, short_meta = _write_small_market_data(dir_path, days=5)
            fallback = build_forecast(
                allocation={"红利指数": 0.5, "债券指数": 0.5},
                years=1,
                runs=100,
                seed=1,
                nav_path=short_nav,
                metadata_path=short_meta,
                min_observations=30,
            )
            self.assertFalse(fallback["method"]["historical_nav_used"])
            self.assertEqual(
                fallback["volatility_sources"]["红利指数"]["volatility_source"], "assumption"
            )
            expected_cov = compute_assumption_covariance(
                ["红利指数", "债券指数"], self.assumptions
            )
            expected_vol = portfolio_volatility(
                {"红利指数": 0.5, "债券指数": 0.5},
                ["红利指数", "债券指数"],
                expected_cov,
            )
            self.assertAlmostEqual(fallback["expected_volatility"], expected_vol, places=9)

    def test_conditional_satellite_uses_effective_weights(self) -> None:
        result = build_forecast(model_id="10a", years=[5], runs=60, seed=7)
        alloc = result["allocation"]
        # 真实估值：创业板指 399006 低估触发 10%；科创50 000688 中性未触发转货币；黄金 5%
        self.assertIn("创业板指", alloc)
        self.assertNotIn("科创50", alloc)
        self.assertAlmostEqual(alloc["红利指数"], 0.25, places=6)
        self.assertAlmostEqual(alloc["创业板指"], 0.10, places=6)
        self.assertAlmostEqual(alloc["纳斯达克100"], 0.15, places=6)
        self.assertAlmostEqual(alloc["标普500"], 0.20, places=6)
        self.assertAlmostEqual(alloc["债券指数"], 0.15, places=6)
        self.assertAlmostEqual(alloc["黄金指数"], 0.05, places=6)
        self.assertAlmostEqual(alloc["货币指数"], 0.10, places=6)
        self.assertAlmostEqual(sum(alloc.values()), 1.0, places=6)
        self.assertTrue(result["valuation_conditions"])
        self.assertTrue(result["valuation_conditions"][0]["triggered"])
        self.assertFalse(result["valuation_conditions"][1]["triggered"])
        self.assertTrue(result["conditional_display"])
        self.assertIn("低估→已触发", result["conditional_display"][0])
        self.assertIn("未低估→未触发", result["conditional_display"][1])
        self.assertIn("转入货币", result["conditional_display"][1])
        # 无条件的 6a 不应出现条件状态
        plain = build_forecast(model_id="6a", years=[5], runs=20, seed=7)
        self.assertEqual(plain["valuation_conditions"], [])
        self.assertEqual(plain["conditional_display"], [])

    def test_assumption_override_and_custom_allocation(self) -> None:
        base = build_forecast(
            allocation={"标普500": 1.0},
            years=1,
            runs=80,
            seed=7,
            historical=False,
        )
        self.assertAlmostEqual(base["expected_annual_return"], 0.050 * 0.25 + 0.058 * 0.5 + 0.075 * 0.25)
        overridden = build_forecast(
            allocation={"标普500": 1.0},
            years=1,
            runs=80,
            seed=7,
            historical=False,
            overrides=["assets.标普500.scenarios.base.expected_return=0.08"],
        )
        self.assertAlmostEqual(overridden["scenarios"]["base"]["expected_return"], 0.08)
        self.assertGreater(overridden["expected_annual_return"], base["expected_annual_return"])


class TestPlan(unittest.TestCase):
    def test_required_monthly_contribution(self) -> None:
        self.assertAlmostEqual(
            required_monthly_contribution(120000, 10, 0.0),
            1000.0,
            places=6,
        )
        self.assertAlmostEqual(
            required_monthly_contribution(120000, 10, 0.0, initial=12000),
            900.0,
            places=6,
        )
        positive = required_monthly_contribution(1000000, 10, 0.08)
        self.assertGreater(positive, 0)
        self.assertLess(positive, required_monthly_contribution(1000000, 10, 0.02))
        # 已足够覆盖目标时所需月定投为 0
        self.assertEqual(required_monthly_contribution(100000, 5, 0.05, initial=500000), 0.0)
        with self.assertRaises(ForecastError):
            required_monthly_contribution(0, 5, 0.05)

    def test_build_plan_logic(self) -> None:
        low = build_plan(
            model_id="10c",
            goal=1000000,
            years=10,
            monthly=500,
            runs=120,
            seed=42,
        )
        high = build_plan(
            model_id="10c",
            goal=1000000,
            years=10,
            monthly=20000,
            runs=120,
            seed=42,
        )
        self.assertTrue(low["monthly_provided"])
        self.assertEqual(low["effective_monthly"], 500)
        self.assertGreater(high["success_probability"], low["success_probability"])
        self.assertGreaterEqual(low["success_probability"], 0.0)
        self.assertLessEqual(low["success_probability"], 1.0)
        for key in ("weighted", "bear", "base", "bull"):
            self.assertIn(key, low["required_monthly"])
            self.assertGreater(low["required_monthly"][key], 0)
        self.assertGreater(low["required_monthly"]["bear"], low["required_monthly"]["bull"])
        wealth = low["projected_terminal_wealth"]
        ordered = [wealth["p5"], wealth["p25"], wealth["p50"], wealth["p75"], wealth["p95"]]
        self.assertEqual(ordered, sorted(ordered))
        self.assertTrue(low["advice"])
        self.assertTrue(low["warnings"])
        self.assertIn("不构成投资建议", low["disclaimer"])

        no_monthly = build_plan(
            model_id="10a",
            goal=500000,
            years=8,
            runs=80,
            seed=11,
        )
        self.assertFalse(no_monthly["monthly_provided"])
        self.assertAlmostEqual(
            no_monthly["effective_monthly"], no_monthly["required_monthly"]["weighted"]
        )
        self.assertTrue(no_monthly["advice"])

    def test_plan_cli_json(self) -> None:
        proc = run_cli(
            "plan",
            "--model",
            "10c",
            "--goal",
            "1000000",
            "--years",
            "10",
            "--monthly",
            "3000",
            "--runs",
            "150",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["model"]["id"], "10c")
        self.assertEqual(data["goal"], 1000000)
        self.assertEqual(data["years"], 10)
        self.assertEqual(data["monthly"], 3000)
        self.assertIn("success_probability", data)
        self.assertIn("required_monthly", data)


class TestForecastCli(unittest.TestCase):
    def test_forecast_single_json(self) -> None:
        proc = run_cli(
            "forecast",
            "--model",
            "10c",
            "--years",
            "5",
            "--target",
            "0.10",
            "--runs",
            "150",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["model"]["id"], "10c")
        self.assertEqual(data["years"], [5])
        self.assertIn("10%", data["horizons"]["5"]["target_probabilities"])
        self.assertIn("6%", data["horizons"]["5"]["target_probabilities"])
        for key in (
            "expected_annual_return",
            "expected_annual_return_range",
            "expected_volatility",
            "scenarios",
            "disclaimer",
        ):
            self.assertIn(key, data)

    def test_forecast_all_and_text(self) -> None:
        proc = run_cli(
            "forecast",
            "--all",
            "--years",
            "5",
            "--runs",
            "80",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        ids = [item["model"]["id"] for item in payload["results"]]
        self.assertEqual(ids, ["6a", "8a", "10a", "10c", "10d"])
        self.assertIn("不构成投资建议", payload["disclaimer"] or "")
        text_proc = run_cli("forecast", "--all", "--years", "5", "--runs", "60")
        self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
        self.assertIn("前瞻预测对比", text_proc.stdout)
        self.assertIn("P(≥6%)", text_proc.stdout)
        self.assertIn("P(≥8%)", text_proc.stdout)
        self.assertIn("免责声明", text_proc.stdout)

    def test_forecast_cli_supports_10y_and_valuation_modes(self) -> None:
        proc = run_cli(
            "forecast", "--model", "10c", "--years", "1", "3", "5", "10",
            "--runs", "60", "--seed", "42", "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["years"], [1, 3, 5, 10])
        for key in ("6%", "8%", "10%"):
            self.assertIn(key, data["horizons"]["10"]["target_probabilities"])
        base = run_cli(
            "forecast", "--model", "10c", "--years", "10", "--runs", "60",
            "--seed", "42", "--valuation-mode", "base", "--json",
        )
        self.assertEqual(base.returncode, 0, base.stderr)
        base_data = json.loads(base.stdout)
        self.assertEqual(base_data["valuation_mode"], "base")
        self.assertEqual(
            base_data["valuation_adjustment"]["portfolio_adjustment_by_year"]["10"], 0.0
        )
        under = run_cli(
            "forecast", "--model", "10c", "--years", "10", "--runs", "60",
            "--seed", "42", "--valuation-mode", "undervalued", "--json",
        )
        self.assertEqual(under.returncode, 0, under.stderr)
        under_data = json.loads(under.stdout)
        self.assertGreater(
            under_data["valuation_adjustment"]["portfolio_adjustment_by_year"]["10"], 0.0
        )

    def test_forecast_cli_override_and_errors(self) -> None:
        proc = run_cli(
            "forecast",
            "--model",
            "10c",
            "--years",
            "5",
            "--runs",
            "60",
            "--override",
            "assets.标普500.scenarios.base.expected_return=0.07",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        # 新 10c 权重：NDX 25% / SP500 30% / 红利低波 25% / 债券 10% / 黄金 5% / 货币 5%
        base_raw = 0.25 * 0.071 + 0.30 * 0.058 + 0.25 * 0.076 + 0.10 * 0.03 + 0.05 * 0.025 + 0.05 * 0.0175
        self.assertAlmostEqual(
            data["scenarios"]["base"]["expected_return"],
            base_raw + 0.30 * (0.07 - 0.058),
            places=6,
        )
        bad = run_cli("forecast", "--model", "nope", "--runs", "10")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("错误", bad.stderr)
        bad_override = run_cli(
            "forecast",
            "--model",
            "10c",
            "--runs",
            "10",
            "--override",
            "assets.标普500.volatility=-1",
        )
        self.assertNotEqual(bad_override.returncode, 0)


class TestForecastWebAndStatic(unittest.TestCase):
    def setUp(self) -> None:
        self.portfolio = load_portfolio(PORTFOLIO)
        self.nav_data = load_nav_csv(NAV)
        self.server = create_dashboard_server(
            self.portfolio, self.nav_data, "127.0.0.1", 0
        )
        host, port = self.server.server_address[:2]
        self.base_url = f"http://{host}:{port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def get(self, path: str) -> tuple[int, dict[str, str], str]:
        request = urllib.request.Request(self.base_url + path, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                headers = {k.lower(): v for k, v in response.headers.items()}
                return response.status, headers, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            headers = {k.lower(): v for k, v in exc.headers.items()}
            return exc.code, headers, exc.read().decode("utf-8")

    def test_web_page_has_forecast_section(self) -> None:
        status, _, body = self.get("/")
        self.assertEqual(status, 200)
        for expected in (
            "前瞻预测 / 情景与概率",
            'id="forecast-section"',
            "/api/forecast?model=",
            "预测年化",
        ):
            if expected == "预测年化":
                # 页面中应有目标年化输入与预测内容容器
                self.assertIn('id="forecast-target"', body)
            else:
                self.assertIn(expected, body)
        self.assertNotIn("<script src=", body)

    def test_web_api_forecast(self) -> None:
        status, headers, body = self.get(
            "/api/forecast?model=10c&years=5&target=0.10&runs=150&seed=42"
        )
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body)
        self.assertEqual(data["model"]["id"], "10c")
        self.assertEqual(data["years"], [5])
        self.assertEqual(data["runs"], 150)
        self.assertEqual(data["seed"], 42)
        self.assertIn("10%", data["horizons"]["5"]["target_probabilities"])
        self.assertIn("6%", data["horizons"]["5"]["target_probabilities"])
        self.assertIn("scenarios", data)
        self.assertIn("disclaimer", data)
        # 10a 使用有效权重：真实估值下创业板指低估触发 10%、科创50中性转货币 5%、黄金 5%
        status_10a, _, body_10a = self.get(
            "/api/forecast?model=10a&years=5&target=0.10&runs=60&seed=42"
        )
        self.assertEqual(status_10a, 200)
        data_10a = json.loads(body_10a)
        alloc = data_10a["allocation"]
        self.assertIn("创业板指", alloc)
        self.assertNotIn("科创50", alloc)
        self.assertAlmostEqual(alloc["创业板指"], 0.10, places=6)
        self.assertAlmostEqual(alloc["黄金指数"], 0.05, places=6)
        self.assertAlmostEqual(alloc["货币指数"], 0.10, places=6)
        self.assertEqual(len(data_10a["valuation_conditions"]), 2)
        self.assertTrue(data_10a["conditional_display"])
        # 估值状态接口
        status_val, _, body_val = self.get("/api/valuation")
        self.assertEqual(status_val, 200)
        val = json.loads(body_val)
        self.assertIn("399006", val["indices"])
        self.assertIn("000688", val["indices"])
        self.assertIn("000015", val["indices"])
        self.assertIn("518880", val["indices"])
        self.assertTrue(val["indices"]["399006"]["triggered"])
        self.assertFalse(val["indices"]["000688"]["triggered"])
        self.assertTrue(val["dividend_high_valuation_confirmed"])
        self.assertAlmostEqual(val["threshold"], 0.30)
        # 其他原有接口仍正常
        status2, _, body2 = self.get("/api/models")
        self.assertEqual(status2, 200)
        self.assertEqual(len(json.loads(body2)["models"]), 5)

    def test_web_api_forecast_default_includes_10y(self) -> None:
        status, _, body = self.get("/api/forecast?model=10c&runs=50&seed=42")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["years"], [1, 3, 5, 10])
        self.assertIn("10", data["horizons"])
        for key in ("6%", "8%", "10%"):
            self.assertIn(key, data["horizons"]["10"]["target_probabilities"])
        self.assertIn("terminal_wealth", data["horizons"]["10"])
        self.assertIn("below_principal_probability", data["horizons"]["10"])

    def test_web_api_forecast_errors(self) -> None:
        status, _, body = self.get("/api/forecast?model=nope&years=5")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))
        for query in ("model=10c&years=abc", "model=10c&years=5&target=abc", "model=10c&years=5&target=200"):
            status2, _, body2 = self.get("/api/forecast?" + query)
            self.assertEqual(status2, 400, query)
            self.assertIn("error", json.loads(body2))

    def test_static_pages_payload_and_html(self) -> None:
        payload = build_forecast_payload(
            years=[1, 3, 5, 10],
            runs=60,
            valuation_scenario_runs=40,
            seed=42,
            model_ids=["6a", "10c"],
        )
        self.assertEqual([item["model"]["id"] for item in payload["models"]], ["6a", "10c"])
        self.assertEqual(payload["view"], "2027-01-01")
        self.assertEqual(payload["years"], [1, 3, 5, 10])
        self.assertIn("valuation_scenarios", payload)
        self.assertIn("cycle_analysis", payload)
        page = render_forecast_page(payload)
        for expected in (
            "前瞻预测 / 情景与概率",
            "2027-01-01",
            "10 年预测对假设高度敏感，不是承诺",
            "持有 10 年预测对比",
            "三情景结果",
            "不构成投资建议",
            "6a",
            "10c",
            "条件卫星状态",
            "低估→已触发",
            "真实数据结论",
            "科创50",
            "创业板指",
            "估值三情景敏感性",
            "真实数据核实：红利当前处于高估",
            "10 年周期视角",
            "黄金（518880）真实指标与相关性",
            "P(年化≥8%)",
        ):
            self.assertIn(expected, page)
        self.assertNotIn("<script src=", page)
        with tempfile.TemporaryDirectory() as tmp:
            html_path, json_path = write_forecast_pages(tmp, payload=payload)
            self.assertTrue(html_path.exists())
            self.assertTrue(json_path.exists())
            loaded = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(len(loaded["models"]), 2)
            self.assertEqual(html_path.name, "forecast.html")


if __name__ == "__main__":
    unittest.main()
