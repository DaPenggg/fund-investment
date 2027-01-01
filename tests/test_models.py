"""纯指数基金模型组合库、条件仓位、估值、导出与 Web 接口测试。"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from fund_portfolio.analysis import analyze_portfolio
from fund_portfolio.categories import INDEX_CATEGORIES
from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.forecast import build_forecast
from fund_portfolio.history_cycle import build_cycle_analysis
from fund_portfolio.model_portfolios import (
    CATEGORIES,
    RISK_LEVELS,
    ModelLibraryError,
    build_model_portfolio,
    export_model_portfolio,
    filter_models,
    get_model,
    load_model_library,
    validate_model_library,
)
from fund_portfolio.valuation import apply_valuation_to_model, evaluate_valuation
from fund_portfolio.web import create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"
UNIVERSE_NAV = ROOT / "data" / "fund_universe_nav.csv"


class TestIndexModelLibrary(unittest.TestCase):
    def setUp(self) -> None:
        self.library = load_model_library()

    def test_required_index_models_and_weights(self) -> None:
        models = {model["id"]: model for model in self.library["models"]}
        self.assertEqual(set(models), {"6a", "8a", "10a", "10c", "10d"})
        self.assertEqual(CATEGORIES, INDEX_CATEGORIES)
        self.assertEqual(
            INDEX_CATEGORIES,
            ("红利指数", "创业板指数", "科创板指数", "海外指数", "债券指数", "货币指数", "黄金指数"),
        )
        expected_index_weights = {
            "6a": {"红利指数": 0.30, "创业板指数": 0.0, "科创板指数": 0.0, "海外指数": 0.0, "债券指数": 0.60, "货币指数": 0.10, "黄金指数": 0.0},
            "8a": {"红利指数": 0.25, "创业板指数": 0.0, "科创板指数": 0.0, "海外指数": 0.20, "债券指数": 0.45, "货币指数": 0.10, "黄金指数": 0.0},
            "10a": {"红利指数": 0.25, "创业板指数": 0.10, "科创板指数": 0.05, "海外指数": 0.35, "债券指数": 0.15, "货币指数": 0.05, "黄金指数": 0.05},
            "10c": {"红利指数": 0.25, "创业板指数": 0.0, "科创板指数": 0.0, "海外指数": 0.55, "债券指数": 0.10, "货币指数": 0.05, "黄金指数": 0.05},
            "10d": {"红利指数": 0.30, "创业板指数": 0.0, "科创板指数": 0.0, "海外指数": 0.70, "债券指数": 0.0, "货币指数": 0.0, "黄金指数": 0.0},
        }
        expected_subs = {
            "6a": {"红利指数": 0.30, "债券指数": 0.60, "货币指数": 0.10},
            "8a": {"红利指数": 0.25, "纳斯达克100": 0.10, "标普500": 0.10, "债券指数": 0.45, "货币指数": 0.10},
            "10a": {"红利指数": 0.25, "创业板指": 0.10, "科创50": 0.05, "纳斯达克100": 0.15, "标普500": 0.20, "债券指数": 0.15, "黄金指数": 0.05, "货币指数": 0.05},
            "10c": {"纳斯达克100": 0.25, "标普500": 0.30, "红利低波": 0.25, "债券指数": 0.10, "黄金指数": 0.05, "货币指数": 0.05},
            "10d": {"纳斯达克100": 0.30, "标普500": 0.40, "红利低波": 0.30},
        }
        for model_id, weights in expected_index_weights.items():
            model = models[model_id]
            self.assertEqual(set(model["index_category_weights"]), set(INDEX_CATEGORIES))
            self.assertAlmostEqual(sum(model["index_category_weights"].values()), 1.0)
            for category, weight in weights.items():
                self.assertAlmostEqual(model["index_category_weights"][category], weight)
            self.assertAlmostEqual(sum(model["sub_allocation"].values()), 1.0, places=6)
            self.assertIn(model["risk_level"], RISK_LEVELS)
            for field in (
                "expected_annual_return",
                "expected_volatility",
                "expected_max_drawdown",
                "horizon",
                "description",
            ):
                self.assertTrue(model[field])
            self.assertEqual(set(model["fund_types"]), set(INDEX_CATEGORIES))
            self.assertTrue(model["risks"])
            if model_id in expected_subs:
                self.assertEqual(set(model["sub_allocation"]), set(expected_subs[model_id]))
                for key, value in expected_subs[model_id].items():
                    self.assertAlmostEqual(model["sub_allocation"][key], value)
        self.assertIn("不构成", self.library["disclaimer"])
        self.assertIn("指数", self.library["disclaimer"])
        self.assertTrue(self.library["placeholder_note"])
        self.assertEqual(models["6a"]["name"], "稳健红利固收+")
        self.assertEqual(models["8a"]["name"], "红利+美股平衡")
        self.assertEqual(models["10a"]["name"], "红利+低估成长+美股")
        self.assertEqual(models["10c"]["name"], "美股红利·压舱石")
        self.assertEqual(models["10d"]["name"], "纯三指数进取")
        self.assertEqual(models["6a"]["risk_level"], "稳健")
        self.assertEqual(models["8a"]["risk_level"], "平衡")
        for model_id in ("10a", "10c", "10d"):
            self.assertEqual(models[model_id]["risk_level"], "进取")
            self.assertEqual(models[model_id]["target_annual_return"], 10)
        # 模型名中的 6%/8%/10% 只是目标档位；旧的过时静态区间必须移除，改为当前前瞻/回测导出的 current_forecast
        for model_id, model in models.items():
            target = model["target_annual_return"]
            cf = model["current_forecast"]
            self.assertIn("目标档位", cf["summary_text"])
            self.assertIn("非承诺", cf["summary_text"])
            self.assertAlmostEqual(cf["target_annual_return"], target)
            self.assertEqual(cf["horizon_years"], 10)
            self.assertEqual(cf["scenario"], "mean_reversion")
            self.assertEqual(cf["runs"], 4000)
            self.assertEqual(cf["seed"], 42)
            self.assertLessEqual(cf["annualized_p5"], cf["annualized_p50"])
            self.assertLessEqual(cf["annualized_p50"], cf["annualized_p95"])
            self.assertIn("backtest_10y", cf)
            self.assertIn("annualized_return", cf["backtest_10y"])
            self.assertNotIn("expected_volatility_range", model)
            self.assertNotIn("expected_max_drawdown_range", model)
        self.assertEqual(models["6a"]["horizon"], "1-3年")
        self.assertEqual(models["8a"]["horizon"], "1-3年")
        self.assertEqual(models["10a"]["horizon"], "3-5年")
        self.assertAlmostEqual(models["6a"]["current_forecast"]["annualized_p50"], 0.03491655, places=5)
        self.assertAlmostEqual(models["6a"]["current_forecast"]["prob_target"], 0.1031875, places=5)
        self.assertAlmostEqual(
            models["6a"]["current_forecast"]["backtest_10y"]["annualized_return"], 0.03424218, places=6
        )
        self.assertAlmostEqual(
            models["6a"]["current_forecast"]["backtest_10y"]["max_drawdown"], 0.05366927, places=6
        )
        library_text = json.dumps(self.library, ensure_ascii=False)
        old_static_ranges = ("5.5%-6.5%", "7%-8.5%", "8.5%-11%", "9%-12%")
        for old in old_static_ranges:
            self.assertNotIn(old, library_text)
        self.assertNotIn("股票型", library_text)
        self.assertNotIn("混合型", library_text)
        self.assertIn("黄金指数", library_text)
        self.assertIn("不配置沪深300等A股宽基", library_text)
        self.assertIn("本模型不配置黄金", library_text)
        for mid in ("6a", "8a", "10d"):
            self.assertEqual(models[mid]["sub_allocation"].get("黄金指数", 0.0), 0.0)
        self.assertAlmostEqual(models["10a"]["sub_allocation"].get("黄金指数", 0.0), 0.05)
        self.assertAlmostEqual(models["10c"]["sub_allocation"].get("黄金指数", 0.0), 0.05)
        self.assertIn("纳斯达克100", json.dumps(models["10c"], ensure_ascii=False))
        self.assertIn("红利低波", json.dumps(models["10d"], ensure_ascii=False))

    def test_valuation_condition_enrichment_real_data(self) -> None:
        models = {m["id"]: m for m in self.library["models"]}
        m10a = models["10a"]
        self.assertEqual(len(m10a["valuation_conditions"]), 2)
        # 真实估值：创业板指 399006 综合分位 9.1% 低估触发 10%；科创50 000688 43.6% 中性未触发 5% 转货币
        chinext, star = m10a["valuation_conditions"]
        self.assertTrue(chinext["triggered"])
        self.assertEqual(chinext["status"], "triggered")
        self.assertAlmostEqual(chinext["effective_weight"], 0.10)
        self.assertIsNone(chinext["moved_to"])
        self.assertFalse(star["triggered"])
        self.assertEqual(star["status"], "not_triggered")
        self.assertAlmostEqual(star["effective_weight"], 0.0)
        self.assertEqual(star["moved_to"], "货币指数")
        self.assertAlmostEqual(m10a["effective_index_category_weights"]["创业板指数"], 0.10)
        self.assertAlmostEqual(m10a["effective_index_category_weights"]["科创板指数"], 0.0)
        self.assertAlmostEqual(m10a["effective_index_category_weights"]["黄金指数"], 0.05)
        self.assertAlmostEqual(m10a["effective_index_category_weights"]["货币指数"], 0.10)
        self.assertAlmostEqual(sum(m10a["effective_index_category_weights"].values()), 1.0)
        self.assertAlmostEqual(sum(m10a["effective_sub_allocation"].values()), 1.0)
        self.assertAlmostEqual(m10a["effective_sub_allocation"]["货币指数"], 0.10, places=6)
        self.assertIn("低估→已触发", m10a["conditional_display"][0])
        self.assertIn("实际 10%", m10a["conditional_display"][0])
        self.assertIn("未低估→未触发", m10a["conditional_display"][1])
        self.assertIn("转入货币", m10a["conditional_display"][1])
        # 不配置条件卫星的模型：有效权重等于名义权重，无 condition
        self.assertEqual(models["6a"]["valuation_conditions"], [])
        self.assertEqual(models["6a"]["effective_sub_allocation"], models["6a"]["sub_allocation"])
        # 无条件的 6a/8a/10c/10d 有效权重等于名义权重
        for mid in ("6a", "8a", "10c", "10d"):
            self.assertEqual(
                models[mid]["effective_index_category_weights"],
                {k: float(v) for k, v in models[mid]["index_category_weights"].items()},
            )

    def test_validation_rejects_bad_index_library(self) -> None:
        validate_model_library(self.library)
        bad_weight = copy.deepcopy(self.library)
        bad_weight["models"][0]["index_category_weights"]["红利指数"] = 0.9
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_weight)
        bad_category = copy.deepcopy(self.library)
        bad_category["models"][0]["index_category_weights"]["A股宽基指数"] = 0.1
        bad_category["models"][0]["index_category_weights"]["货币指数"] = 0.0
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_category)
        bad_risk = copy.deepcopy(self.library)
        bad_risk["models"][0]["risk_level"] = "激进"
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_risk)
        bad_mapping = copy.deepcopy(self.library)
        bad_mapping["models"][0]["risk_level"] = "进取"
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_mapping)
        missing_target = copy.deepcopy(self.library)
        missing_target["models"] = [
            model for model in missing_target["models"] if model["id"] != "8a"
        ]
        with self.assertRaises(ModelLibraryError):
            validate_model_library(missing_target)
        missing_field = copy.deepcopy(self.library)
        del missing_field["models"][0]["fund_types"]
        with self.assertRaises(ModelLibraryError):
            validate_model_library(missing_field)
        duplicate = copy.deepcopy(self.library)
        duplicate["models"][1]["id"] = duplicate["models"][0]["id"]
        with self.assertRaises(ModelLibraryError):
            validate_model_library(duplicate)
        bad_sub = copy.deepcopy(self.library)
        bad_sub["models"][0]["sub_allocation"]["纯债"] = 0.1
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_sub)
        forbidden = copy.deepcopy(self.library)
        forbidden["models"][0]["description"] += " 配置股票型基金"
        with self.assertRaises(ModelLibraryError):
            validate_model_library(forbidden)
        empty_risks = copy.deepcopy(self.library)
        empty_risks["models"][0]["risks"] = []
        with self.assertRaises(ModelLibraryError):
            validate_model_library(empty_risks)
        bad_cond = copy.deepcopy(self.library)
        m10a = next(m for m in bad_cond["models"] if m["id"] == "10a")
        m10a["conditional_satellites"][0]["category"] = "A股宽基指数"
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_cond)

    def test_filters(self) -> None:
        self.assertEqual(len(filter_models(self.library, include_all=True)), 5)
        default_ids = [
            model["id"]
            for model in filter_models(
                self.library, default_targets=(6, 10), include_all=False
            )
        ]
        self.assertEqual(default_ids, ["6a", "10a", "10c", "10d"])
        self.assertEqual(
            [model["id"] for model in filter_models(self.library, target=10)],
            ["10a", "10c", "10d"],
        )
        self.assertEqual(
            [model["id"] for model in filter_models(self.library, target=6)],
            ["6a"],
        )
        self.assertEqual(
            [model["id"] for model in filter_models(self.library, target=8)],
            ["8a"],
        )
        self.assertEqual(
            [model["id"] for model in filter_models(self.library, risk="稳健")],
            ["6a"],
        )
        self.assertEqual(
            [
                model["id"]
                for model in filter_models(self.library, target=10, risk="进取")
            ],
            ["10a", "10c", "10d"],
        )
        self.assertEqual(filter_models(self.library, target=7), [])
        with self.assertRaises(ModelLibraryError):
            get_model("missing", self.library)


class TestIndexModelExport(unittest.TestCase):
    def test_build_model_portfolio_sample_nav(self) -> None:
        library = load_model_library()
        model = get_model("6a", library)
        nav_data = load_nav_csv(NAV)
        portfolio = load_portfolio(PORTFOLIO)
        catalog = [
            {"code": f.code, "name": f.name, "category": f.category}
            for f in portfolio.funds
        ]
        exported = build_model_portfolio(
            model,
            nav_data,
            catalog,
            total_assets=100000.0,
            disclaimer=library["disclaimer"],
        )
        funds = exported["funds"]
        self.assertAlmostEqual(sum(f["target_weight"] for f in funds), 1.0, places=8)
        by_code = {f["code"]: f for f in funds}
        # 红利 30% 默认映射到 021550.OF（博时红利低波100 A，场外联接）；原场内 ETF 保留备选/对比
        self.assertAlmostEqual(by_code["021550.OF"]["target_weight"], 0.30, places=6)
        self.assertNotIn("512890", by_code)
        self.assertAlmostEqual(by_code["511010"]["target_weight"], 0.60, places=6)
        self.assertAlmostEqual(by_code["511880"]["target_weight"], 0.10, places=6)
        self.assertEqual(len(funds), 3)
        for item in funds:
            self.assertIn(item["category"], INDEX_CATEGORIES)
            latest = nav_data[item["code"]].navs[-1]
            expected_shares = 100000.0 * item["target_weight"] / latest
            self.assertAlmostEqual(item["shares"], expected_shares, places=3)
            self.assertGreater(item["shares"], 0.0)
        self.assertTrue(any("未提供基金池" in w for w in exported["warnings"]))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "6a.json"
            out.write_text(json.dumps(exported, ensure_ascii=False), encoding="utf-8")
            loaded = load_portfolio(out)
            self.assertEqual(len(loaded.funds), 3)
            self.assertAlmostEqual(sum(f.target_weight for f in loaded.funds), 1.0)
            analysis = analyze_portfolio(loaded, nav_data)
            category_dist = {
                item["category"]: item["target_weight"]
                for item in analysis["allocation"]["category_distribution"]
            }
            for category in ("红利指数", "债券指数", "货币指数"):
                self.assertAlmostEqual(
                    category_dist[category], model["effective_index_category_weights"][category]
                )
            self.assertNotIn("股票型", category_dist)
            self.assertNotIn("混合型", category_dist)
            self.assertNotIn("A股宽基指数", category_dist)

    def test_10a_conditional_export_untriggered_moves_to_cash(self) -> None:
        library = load_model_library()
        nav_data = load_nav_csv(NAV)
        portfolio = load_portfolio(PORTFOLIO)
        catalog = [
            {"code": f.code, "name": f.name, "category": f.category}
            for f in portfolio.funds
        ]
        model = get_model("10a", library)
        exported = build_model_portfolio(model, nav_data, catalog)
        self.assertAlmostEqual(sum(f["target_weight"] for f in exported["funds"]), 1.0, places=6)
        category_weights = {cat: 0.0 for cat in INDEX_CATEGORIES}
        for item in exported["funds"]:
            self.assertIn(item["category"], INDEX_CATEGORIES)
            category_weights[item["category"]] += item["target_weight"]
        self.assertAlmostEqual(category_weights["红利指数"], 0.25, places=6)
        self.assertAlmostEqual(category_weights["创业板指数"], 0.0, places=6)
        self.assertAlmostEqual(category_weights["科创板指数"], 0.0, places=6)
        self.assertAlmostEqual(category_weights["海外指数"], 0.35, places=6)
        self.assertAlmostEqual(category_weights["债券指数"], 0.15, places=6)
        self.assertAlmostEqual(category_weights["黄金指数"], 0.0, places=6)
        # 示例 NAV 缺少 159915/518880 -> 条件已触发但按防御回退至货币（0.25）
        self.assertAlmostEqual(category_weights["货币指数"], 0.25, places=6)
        self.assertEqual(len(exported["valuation_conditions"]), 2)
        self.assertTrue(exported["valuation_conditions"][0]["triggered"])
        self.assertFalse(exported["valuation_conditions"][1]["triggered"])
        self.assertTrue(exported["conditional_display"])
        codes = {f["code"] for f in exported["funds"]}
        self.assertNotIn("159915", codes)
        self.assertNotIn("588000", codes)
        self.assertNotIn("518880", codes)

    def test_10c_10d_sample_nav_mapping(self) -> None:
        library = load_model_library()
        nav_data = load_nav_csv(NAV)
        portfolio = load_portfolio(PORTFOLIO)
        catalog = [
            {"code": f.code, "name": f.name, "category": f.category}
            for f in portfolio.funds
        ]
        exported_10c = build_model_portfolio(get_model("10c", library), nav_data, catalog)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10c["funds"]), 1.0, places=6
        )
        cat_10c = {cat: 0.0 for cat in INDEX_CATEGORIES}
        for item in exported_10c["funds"]:
            self.assertIn(item["category"], INDEX_CATEGORIES)
            cat_10c[item["category"]] += item["target_weight"]
        self.assertAlmostEqual(cat_10c["海外指数"], 0.55, places=6)
        self.assertAlmostEqual(cat_10c["红利指数"], 0.25, places=6)
        self.assertAlmostEqual(cat_10c["债券指数"], 0.10, places=6)
        self.assertAlmostEqual(cat_10c["黄金指数"], 0.0, places=6)
        # 示例 NAV 缺少 518880 -> 5% 黄金卫星按防御回退至货币（合计 0.10）
        self.assertAlmostEqual(cat_10c["货币指数"], 0.10, places=6)
        by_code = {item["code"]: item for item in exported_10c["funds"]}
        self.assertAlmostEqual(by_code["513100"]["target_weight"], 0.25, places=6)
        self.assertAlmostEqual(by_code["513500"]["target_weight"], 0.30, places=6)
        self.assertAlmostEqual(by_code["021550.OF"]["target_weight"], 0.25, places=6)
        self.assertNotIn("512890", by_code)

        exported_10d = build_model_portfolio(get_model("10d", library), nav_data, catalog)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10d["funds"]), 1.0, places=6
        )
        self.assertEqual(len(exported_10d["funds"]), 3)
        self.assertEqual({item["code"] for item in exported_10d["funds"]}, {"513100", "513500", "021550.OF"})

    def test_missing_category_falls_back_with_warning_and_empty_errors(self) -> None:
        library = load_model_library()
        model = get_model("6a", library)
        nav_data = load_nav_csv(NAV)
        portfolio = load_portfolio(PORTFOLIO)
        catalog_missing_money = [
            {"code": f.code, "name": f.name, "category": f.category}
            for f in portfolio.funds
            if f.category != "货币指数"
        ]
        exported = build_model_portfolio(model, nav_data, catalog_missing_money)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported["funds"]), 1.0, places=6
        )
        self.assertTrue(any("货币指数" in w for w in exported["warnings"]))
        with self.assertRaises(ModelLibraryError):
            build_model_portfolio(model, nav_data, [])

    def test_sub_allocation_pool_mapping(self) -> None:
        from fund_portfolio.screening import build_fund_pool, run_default_screening

        library = load_model_library()
        pool = build_fund_pool(run_default_screening(rule="index_strict"))
        self.assertEqual(pool["scope"], "index_only")
        red_codes = {item["fund_code"] for item in pool["categories"]["红利指数"]}
        self.assertEqual(red_codes, {"021550.OF", "512890", "510880", "515080"})
        chinext_codes = {item["fund_code"] for item in pool["categories"]["创业板指数"]}
        self.assertEqual(chinext_codes, {"159915"})
        star_codes = {item["fund_code"] for item in pool["categories"]["科创板指数"]}
        self.assertEqual(star_codes, {"588000"})
        overseas_codes = {item["fund_code"] for item in pool["categories"]["海外指数"]}
        self.assertEqual(overseas_codes, {"513100", "513500"})
        self.assertNotIn("A股宽基指数", pool["categories"])
        gold_codes = {item["fund_code"] for item in pool["categories"]["黄金指数"]}
        self.assertEqual(gold_codes, {"518880"})

        exported_10c = export_model_portfolio("10c", pool_data=pool, library=library)
        by_code = {item["code"]: item for item in exported_10c["funds"]}
        self.assertAlmostEqual(by_code["513100"]["target_weight"], 0.25)
        self.assertAlmostEqual(by_code["513500"]["target_weight"], 0.30)
        self.assertAlmostEqual(by_code["021550.OF"]["target_weight"], 0.25)
        self.assertAlmostEqual(by_code["518880"]["target_weight"], 0.05)
        self.assertNotIn("512890", by_code)
        bond_total = sum(
            item["target_weight"] for item in exported_10c["funds"] if item["category"] == "债券指数"
        )
        money_total = sum(
            item["target_weight"] for item in exported_10c["funds"] if item["category"] == "货币指数"
        )
        self.assertAlmostEqual(bond_total, 0.10, places=6)
        self.assertAlmostEqual(money_total, 0.05, places=6)
        self.assertAlmostEqual(sum(item["target_weight"] for item in exported_10c["funds"]), 1.0, places=6)
        self.assertTrue(all(item["category"] in INDEX_CATEGORIES for item in exported_10c["funds"]))

        exported_10d = export_model_portfolio("10d", pool_data=pool, library=library)
        by_code_10d = {item["code"]: item for item in exported_10d["funds"]}
        self.assertEqual(len(exported_10d["funds"]), 3)
        self.assertAlmostEqual(by_code_10d["513100"]["target_weight"], 0.30)
        self.assertAlmostEqual(by_code_10d["513500"]["target_weight"], 0.40)
        self.assertAlmostEqual(by_code_10d["021550.OF"]["target_weight"], 0.30)
        self.assertNotIn("512890", by_code_10d)

        # 10a 真实估值：创业板指低估触发 10%、科创50 中性未触发 5% 转货币；黄金 5% 配置 518880
        exported_10a = export_model_portfolio("10a", pool_data=pool, library=library)
        codes_10a = {item["code"] for item in exported_10a["funds"]}
        self.assertIn("159915", codes_10a)
        self.assertNotIn("588000", codes_10a)
        self.assertIn("518880", codes_10a)
        by_code_10a = {item["code"]: item for item in exported_10a["funds"]}
        self.assertAlmostEqual(by_code_10a["513100"]["target_weight"], 0.15, places=6)
        self.assertAlmostEqual(by_code_10a["513500"]["target_weight"], 0.20, places=6)
        self.assertAlmostEqual(by_code_10a["518880"]["target_weight"], 0.05, places=6)
        self.assertAlmostEqual(by_code_10a["021550.OF"]["target_weight"], 0.25, places=6)
        cat_10a = {cat: 0.0 for cat in INDEX_CATEGORIES}
        for item in exported_10a["funds"]:
            cat_10a[item["category"]] += item["target_weight"]
        self.assertAlmostEqual(cat_10a["红利指数"], 0.25, places=6)
        self.assertAlmostEqual(cat_10a["海外指数"], 0.35, places=6)
        self.assertAlmostEqual(cat_10a["债券指数"], 0.15, places=6)
        self.assertAlmostEqual(cat_10a["黄金指数"], 0.05, places=6)
        self.assertAlmostEqual(cat_10a["货币指数"], 0.10, places=6)
        self.assertAlmostEqual(cat_10a["创业板指数"], 0.10, places=6)
        self.assertAlmostEqual(cat_10a["科创板指数"], 0.0, places=6)
        self.assertAlmostEqual(sum(item["target_weight"] for item in exported_10a["funds"]), 1.0, places=6)
        self.assertTrue(all(item["category"] in INDEX_CATEGORIES for item in exported_10a["funds"]))

        exported_8a = export_model_portfolio("8a", pool_data=pool, library=library)
        self.assertAlmostEqual(sum(item["target_weight"] for item in exported_8a["funds"]), 1.0, places=6)
        self.assertTrue(all(item["category"] in INDEX_CATEGORIES for item in exported_8a["funds"]))

    def test_pool_missing_category_fallback(self) -> None:
        library = load_model_library()
        pool = {
            "rule": "index_custom",
            "categories": {
                "红利指数": [
                    {
                        "fund_code": "512890",
                        "code": "512890",
                        "name": "红利低波ETF华泰柏瑞",
                        "category": "红利指数",
                        "sub_type": "红利低波",
                        "score": 85.0,
                        "metrics": {"latest_nav": 2.5},
                        "status": "pass",
                    }
                ]
            },
        }
        exported = export_model_portfolio("10c", pool_data=pool, library=library)
        self.assertAlmostEqual(sum(item["target_weight"] for item in exported["funds"]), 1.0, places=6)
        self.assertTrue(any("缺少指数类别" in w or "未包含子类" in w for w in exported["warnings"]))
        self.assertTrue(all(item["category"] in INDEX_CATEGORIES for item in exported["funds"]))


class TestModelForecastConsistency(unittest.TestCase):
    def test_current_forecast_matches_forecast_and_backtest(self) -> None:
        library = load_model_library()
        cycle = build_cycle_analysis()
        backtests = cycle.get("model_backtests") or {}
        for model in library["models"]:
            mid = model["id"]
            cf = model["current_forecast"]
            result = build_forecast(
                model_id=mid,
                years=[10],
                runs=4000,
                seed=42,
                valuation_mode="mean_reversion",
            )
            horizon = result["horizons"]["10"]
            ann = horizon["annualized_return"]
            mdd = horizon["max_drawdown"]
            target = model["target_annual_return"]
            prob = horizon["target_probabilities"][f"{target:g}%"]
            self.assertAlmostEqual(cf["expected_annual_return"], result["expected_annual_return_by_horizon"]["10"], places=7)
            self.assertAlmostEqual(cf["annualized_p5"], ann["p5"], places=7)
            self.assertAlmostEqual(cf["annualized_p50"], ann["p50"], places=7)
            self.assertAlmostEqual(cf["annualized_p95"], ann["p95"], places=7)
            self.assertAlmostEqual(cf["prob_target"], prob, places=7)
            self.assertAlmostEqual(
                cf["prob_below_principal"],
                horizon["below_principal_probability"],
                places=7,
            )
            self.assertAlmostEqual(cf["max_drawdown_p50"], mdd["p50"], places=7)
            self.assertAlmostEqual(cf["max_drawdown_p95"], mdd["p95"], places=7)
            self.assertAlmostEqual(cf["expected_volatility"], result["expected_volatility"], places=7)
            long_bt = backtests[mid]["long"]
            self.assertAlmostEqual(
                cf["backtest_10y"]["annualized_return"], long_bt["annualized_return"], places=6
            )
            self.assertAlmostEqual(
                cf["backtest_10y"]["annualized_volatility"], long_bt["annualized_volatility"], places=6
            )
            self.assertAlmostEqual(
                cf["backtest_10y"]["max_drawdown"], long_bt["max_drawdown"], places=6
            )
            self.assertEqual(cf["backtest_10y"]["start"], long_bt["start"])
            self.assertEqual(cf["backtest_10y"]["end"], long_bt["end"])
        # 6a 真实回测与文档/页面口径一致（约 +3.42% / 3.9% / -5.4%）
        cf6a = next(m for m in library["models"] if m["id"] == "6a")["current_forecast"]
        self.assertAlmostEqual(cf6a["backtest_10y"]["annualized_return"], 0.0342, places=3)
        self.assertAlmostEqual(cf6a["backtest_10y"]["annualized_volatility"], 0.0389, places=3)
        self.assertAlmostEqual(cf6a["backtest_10y"]["max_drawdown"], 0.0537, places=3)

    def test_invalid_current_forecast_rejected(self) -> None:
        library = load_model_library()
        bad = copy.deepcopy(library)
        del bad["models"][0]["current_forecast"]
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad)
        bad2 = copy.deepcopy(library)
        bad2["models"][0]["current_forecast"]["annualized_p50"] = 0.99
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad2)
        bad3 = copy.deepcopy(library)
        bad3["models"][0]["current_forecast"]["summary_text"] = "目标 6%"
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad3)


class TestModelsCli(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "fund_portfolio", "models", *args],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )

    def test_list_filter_json_and_text(self) -> None:
        proc = self.run_cli("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(
            [model["id"] for model in payload["models"]],
            ["6a", "10a", "10c", "10d"],
        )
        self.assertIn("不构成", payload["disclaimer"])
        self.assertTrue(payload["placeholder_note"])
        all_proc = self.run_cli("--all", "--json")
        self.assertEqual(all_proc.returncode, 0, all_proc.stderr)
        self.assertEqual(
            [model["id"] for model in json.loads(all_proc.stdout)["models"]],
            ["6a", "8a", "10a", "10c", "10d"],
        )
        for target, expected in (
            ("6", {"6a"}),
            ("8", {"8a"}),
            ("10", {"10a", "10c", "10d"}),
        ):
            result = self.run_cli("--target", target, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            ids = {model["id"] for model in json.loads(result.stdout)["models"]}
            self.assertEqual(ids, expected)
        result = self.run_cli("--risk", "稳健", "--json")
        self.assertEqual([m["id"] for m in json.loads(result.stdout)["models"]], ["6a"])
        result = self.run_cli("--target", "10", "--risk", "进取", "--json")
        self.assertEqual(
            {m["id"] for m in json.loads(result.stdout)["models"]},
            {"10a", "10c", "10d"},
        )
        target10_text = self.run_cli("--target", "10")
        self.assertEqual(target10_text.returncode, 0, target10_text.stderr)
        for expected in (
            "纯指数基金模型组合推荐",
            "10a",
            "红利+低估成长+美股",
            "10c",
            "美股红利·压舱石",
            "10d",
            "纯三指数进取",
            "条件仓位",
            "创业板指（仅低估时）",
            "低估→已触发",
            "实际 10%",
            "未低估→未触发",
            "转入货币",
            "黄金指数 5.00%",
            "科创50（仅低估时）",
            "有效指数类别权重",
            "纳斯达克100 15.00%",
            "标普500 20.00%",
            "有效子类权重",
            "红利低波 25.00%",
        ):
            self.assertIn(expected, target10_text.stdout)
        self.assertNotIn("股票型", target10_text.stdout)
        self.assertNotIn("混合型", target10_text.stdout)
        empty_proc = self.run_cli("--target", "7")
        self.assertEqual(empty_proc.returncode, 0, empty_proc.stderr)
        self.assertIn("未找到匹配的模型组合", empty_proc.stdout)

    def test_export_and_run_analyze(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for model_id in ("6a", "10a", "10c", "10d"):
                out = Path(tmp) / f"{model_id}_sample.json"
                proc = self.run_cli(
                    "--export", model_id, "--nav", str(NAV), "--out", str(out), "--json"
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                exported = json.loads(proc.stdout)
                self.assertEqual(exported["model_id"], model_id)
                self.assertAlmostEqual(
                    sum(item["target_weight"] for item in exported["funds"]), 1.0, places=6
                )
                self.assertTrue(
                    all(item["category"] in INDEX_CATEGORIES for item in exported["funds"])
                )
                if model_id == "10a":
                    self.assertEqual(len(exported["valuation_conditions"]), 2)
                    self.assertTrue(exported["valuation_conditions"][0]["triggered"])
                    self.assertFalse(exported["valuation_conditions"][1]["triggered"])
                    # 示例 NAV 缺 159915/518880：按防御回退到货币，不错误配置成长
                    self.assertFalse(any(item["category"] in ("创业板指数", "科创板指数") for item in exported["funds"]))
                analyze_proc = subprocess.run(
                    [
                        sys.executable, "-m", "fund_portfolio", "analyze",
                        "--portfolio", str(out), "--nav", str(NAV), "--json",
                    ],
                    cwd=ROOT, text=True, capture_output=True,
                )
                self.assertEqual(analyze_proc.returncode, 0, analyze_proc.stderr)
                analyzed = json.loads(analyze_proc.stdout)
                self.assertIn(f"模型组合 {model_id}", analyzed["portfolio"]["name"])
                categories = {item["category"] for item in analyzed["allocation"]["funds"]}
                self.assertTrue(categories.issubset(set(INDEX_CATEGORIES)))

            pool_path = ROOT / "data" / "fund_pool.json"
            for model_id, expected_weights in (
                ("10c", {"513100": 0.25, "513500": 0.30, "021550.OF": 0.25, "518880": 0.05}),
                ("10d", {"513100": 0.30, "513500": 0.40, "021550.OF": 0.30}),
            ):
                out = Path(tmp) / f"{model_id}_pool.json"
                proc = self.run_cli(
                    "--export", model_id, "--pool", str(pool_path), "--out", str(out), "--json"
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                exported = json.loads(proc.stdout)
                by_code = {item["code"]: item for item in exported["funds"]}
                for code, weight in expected_weights.items():
                    self.assertAlmostEqual(by_code[code]["target_weight"], weight)
                analyze_proc = subprocess.run(
                    [
                        sys.executable, "-m", "fund_portfolio", "analyze",
                        "--portfolio", str(out), "--nav", str(UNIVERSE_NAV), "--json",
                    ],
                    cwd=ROOT, text=True, capture_output=True,
                )
                self.assertEqual(analyze_proc.returncode, 0, analyze_proc.stderr)
                analyzed = json.loads(analyze_proc.stdout)
                self.assertEqual(analyzed["portfolio"]["as_of"], "2026-12-30")

    def test_export_error_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unknown = self.run_cli(
                "--export", "nope", "--nav", str(NAV), "--out", str(Path(tmp) / "y.json")
            )
            self.assertEqual(unknown.returncode, 2)
            self.assertIn("找不到模型组合", unknown.stderr)
            missing = self.run_cli(
                "--export", "6a", "--nav", str(Path(tmp) / "missing_nav.csv"),
                "--out", str(Path(tmp) / "x.json"),
            )
            self.assertEqual(missing.returncode, 2)
            self.assertIn("找不到 NAV 数据文件", missing.stderr)


class TestModelsWeb(unittest.TestCase):
    def setUp(self) -> None:
        self.server = create_dashboard_server(
            load_portfolio(PORTFOLIO), load_nav_csv(NAV), "127.0.0.1", 0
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
        self.assertFalse(self.thread.is_alive())

    def get(self, path: str) -> tuple[int, str, str]:
        request = urllib.request.Request(self.base_url + path, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return (
                    response.status,
                    response.headers.get("Content-Type", ""),
                    response.read().decode("utf-8"),
                )
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers.get("Content-Type", ""), exc.read().decode("utf-8")

    def test_api_models_and_export(self) -> None:
        status, content_type, body = self.get("/api/models?target=6")
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        payload = json.loads(body)
        self.assertEqual({m["id"] for m in payload["models"]}, {"6a"})
        self.assertIn("valuation", payload)
        self.assertTrue(payload["disclaimer"])
        self.assertNotIn("股票型", body)
        self.assertNotIn("混合型", body)
        status, _, body = self.get("/api/models")
        self.assertEqual(status, 200)
        payload_all = json.loads(body)
        self.assertEqual([m["id"] for m in payload_all["models"]], ["6a", "8a", "10a", "10c", "10d"])
        status, _, body = self.get("/api/models?target=10")
        self.assertEqual(status, 200)
        self.assertEqual(
            {m["id"] for m in json.loads(body)["models"]},
            {"10a", "10c", "10d"},
        )
        # 10a 条件状态可见
        status, _, body = self.get("/api/models?target=10")
        m10a = next(m for m in json.loads(body)["models"] if m["id"] == "10a")
        self.assertEqual(len(m10a["valuation_conditions"]), 2)
        self.assertAlmostEqual(m10a["effective_index_category_weights"]["货币指数"], 0.10)
        self.assertIn("低估→已触发", m10a["conditional_display"][0])
        self.assertIn("未低估→未触发", m10a["conditional_display"][1])
        self.assertAlmostEqual(m10a["effective_index_category_weights"]["黄金指数"], 0.05)
        status, _, body = self.get("/api/models?target=abc")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

        status, _, body = self.get("/api/models/export?id=6a")
        self.assertEqual(status, 200)
        exported = json.loads(body)
        self.assertEqual(exported["model_id"], "6a")
        self.assertEqual(len(exported["funds"]), 3)
        self.assertAlmostEqual(sum(f["target_weight"] for f in exported["funds"]), 1.0)
        self.assertTrue(all(f["category"] in INDEX_CATEGORIES for f in exported["funds"]))

        status, _, body = self.get("/api/models/export?id=10a&pool=1&format=dashboard")
        self.assertEqual(status, 200)
        dashboard_10a = json.loads(body)
        self.assertEqual(dashboard_10a["model"]["id"], "10a")
        self.assertIn("模型组合 10a", dashboard_10a["portfolio"]["name"])
        self.assertTrue(dashboard_10a["model"]["conditional_display"])
        self.assertAlmostEqual(dashboard_10a["model"]["effective_index_category_weights"]["货币指数"], 0.10)
        self.assertAlmostEqual(dashboard_10a["model"]["effective_index_category_weights"]["黄金指数"], 0.05)
        self.assertTrue(any(row["category"] == "创业板指数" for row in dashboard_10a["allocation"]["funds"]))
        self.assertTrue(any(row["category"] == "黄金指数" for row in dashboard_10a["allocation"]["funds"]))
        self.assertFalse(any(row["category"] == "科创板指数" for row in dashboard_10a["allocation"]["funds"]))

        status, _, body = self.get("/api/models/export?id=10c&format=dashboard")
        self.assertEqual(status, 200)
        dashboard_10c = json.loads(body)
        self.assertEqual(dashboard_10c["model"]["id"], "10c")
        self.assertIn("模型组合 10c", dashboard_10c["portfolio"]["name"])
        self.assertEqual(dashboard_10c["portfolio"]["as_of"], "2026-12-30")
        self.assertEqual(
            dashboard_10c["model"]["exported_portfolio"]["sub_allocation"]["纳斯达克100"],
            0.25,
        )
        self.assertTrue(
            all(row["category"] in INDEX_CATEGORIES for row in dashboard_10c["allocation"]["funds"])
        )

        status, _, body = self.get("/api/models/export?id=10d&pool=1&format=dashboard")
        self.assertEqual(status, 200)
        pool_dashboard = json.loads(body)
        self.assertTrue(pool_dashboard["model"]["used_pool"])
        self.assertIn("模型组合 10d", pool_dashboard["portfolio"]["name"])
        codes = {row["code"] for row in pool_dashboard["allocation"]["funds"]}
        self.assertEqual(codes, {"513100", "513500", "021550.OF"})

        status, _, body = self.get("/api/models/export")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        status, _, body = self.get("/api/models/export?id=zz")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

    def test_index_contains_index_models_section(self) -> None:
        status, _, body = self.get("/")
        self.assertEqual(status, 200)
        for expected in (
            "模型组合推荐（纯指数基金）",
            "红利+低估成长+美股",
            "美股红利·压舱石",
            "纯三指数进取",
            "纳斯达克100",
            "标普500",
            "红利低波",
            "条件仓位",
            "创业板指（仅低估时）",
            "科创50（仅低估时）",
            "低估→已触发",
            "未低估→未触发",
            "债券指数",
            "黄金指数",
            "货币指数",
            "载入此组合",
            "preference-section",
            "目标档位",
            "非承诺",
            "当前估值 10 年中位",
            "P(≥目标档位",
            "10 年末低于本金概率",
            "10 年真实回测年化",
            "当前估值下 10 年更可能落在",
        ):
            self.assertIn(expected, body)
        self.assertNotIn("股票型", body)
        self.assertNotIn("混合型", body)
        self.assertNotIn("<script src=", body)


if __name__ == "__main__":
    unittest.main()
