"""纯指数基金模型组合库、导出与 Web 接口测试。"""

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
        self.assertEqual(set(models), {"6a", "6b", "8a", "10a", "10b", "10c", "10d"})
        self.assertEqual(CATEGORIES, INDEX_CATEGORIES)
        expected_index_weights = {
            "6a": {"A股宽基指数": 0.20, "红利指数": 0.10, "海外指数": 0.0, "债券指数": 0.60, "货币指数": 0.10, "黄金指数": 0.0},
            "6b": {"A股宽基指数": 0.15, "红利指数": 0.05, "海外指数": 0.0, "债券指数": 0.65, "货币指数": 0.15, "黄金指数": 0.0},
            "8a": {"A股宽基指数": 0.35, "红利指数": 0.10, "海外指数": 0.15, "债券指数": 0.35, "货币指数": 0.05, "黄金指数": 0.0},
            "10a": {"A股宽基指数": 0.40, "红利指数": 0.15, "海外指数": 0.25, "债券指数": 0.15, "货币指数": 0.05, "黄金指数": 0.0},
            "10b": {"A股宽基指数": 0.30, "红利指数": 0.20, "海外指数": 0.30, "债券指数": 0.15, "货币指数": 0.05, "黄金指数": 0.0},
            "10c": {"A股宽基指数": 0.0, "红利指数": 0.25, "海外指数": 0.60, "债券指数": 0.10, "货币指数": 0.05, "黄金指数": 0.0},
            "10d": {"A股宽基指数": 0.0, "红利指数": 0.30, "海外指数": 0.70, "债券指数": 0.0, "货币指数": 0.0, "黄金指数": 0.0},
        }
        expected_subs = {
            "6a": {"A股宽基指数": 0.20, "红利指数": 0.10, "债券指数": 0.60, "货币指数": 0.10},
            "10a": {"A股宽基指数": 0.40, "红利指数": 0.15, "标普500": 0.15, "纳斯达克100": 0.10, "债券指数": 0.15, "货币指数": 0.05},
            "10b": {"A股宽基指数": 0.30, "标普500": 0.15, "纳斯达克100": 0.15, "红利指数": 0.20, "债券指数": 0.15, "货币指数": 0.05},
            "10c": {"纳斯达克100": 0.25, "标普500": 0.35, "红利低波": 0.25, "债券指数": 0.10, "货币指数": 0.05},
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
            self.assertTrue(model["expected_annual_return"])
            self.assertTrue(model["expected_volatility"])
            self.assertTrue(model["expected_max_drawdown"])
            self.assertTrue(model["horizon"])
            self.assertTrue(model["description"])
            self.assertEqual(set(model["fund_types"]), set(INDEX_CATEGORIES))
            self.assertTrue(model["fund_types"])
            self.assertTrue(model["risks"])
            if model_id in expected_subs:
                self.assertEqual(model["sub_allocation"], expected_subs[model_id])
        self.assertIn("不构成", self.library["disclaimer"])
        self.assertIn("指数", self.library["disclaimer"])
        self.assertTrue(self.library["placeholder_note"])
        self.assertEqual(models["6a"]["name"], "稳健固收+（指数版）")
        self.assertEqual(models["10b"]["name"], "全球指数分散")
        self.assertEqual(models["10c"]["name"], "美股红利·压舱石")
        self.assertEqual(models["10d"]["name"], "纯三指数进取")
        self.assertEqual(models["6a"]["risk_level"], "稳健")
        self.assertEqual(models["6b"]["risk_level"], "保守")
        self.assertEqual(models["8a"]["risk_level"], "平衡")
        for model_id in ("10a", "10b", "10c", "10d"):
            self.assertEqual(models[model_id]["risk_level"], "进取")
            self.assertEqual(models[model_id]["target_annual_return"], 10)
        self.assertEqual(models["10c"]["expected_annual_return"], "8%-10%")
        self.assertEqual(models["10c"]["expected_volatility"], "15%-18%")
        self.assertEqual(models["10c"]["expected_max_drawdown"], "20%-28%")
        self.assertEqual(models["10c"]["horizon"], "3-5年")
        self.assertEqual(models["10d"]["expected_annual_return"], "9%-12%")
        self.assertEqual(models["10d"]["expected_volatility"], "18%-22%")
        self.assertEqual(models["10d"]["expected_max_drawdown"], "30%-40%")
        self.assertEqual(models["10d"]["horizon"], "5年以上")
        # 模型库任何位置都不应再出现旧基金类别字眼
        library_text = json.dumps(self.library, ensure_ascii=False)
        self.assertNotIn("股票型", library_text)
        self.assertNotIn("混合型", library_text)
        self.assertIn("纳斯达克100", json.dumps(models["10c"], ensure_ascii=False))
        self.assertIn("红利低波", json.dumps(models["10d"], ensure_ascii=False))

    def test_validation_rejects_bad_index_library(self) -> None:
        validate_model_library(self.library)
        bad_weight = copy.deepcopy(self.library)
        bad_weight["models"][0]["index_category_weights"]["A股宽基指数"] = 0.3
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_weight)
        bad_category = copy.deepcopy(self.library)
        bad_category["models"][0]["index_category_weights"]["股票型"] = 0.1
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

    def test_filters(self) -> None:
        self.assertEqual(len(filter_models(self.library, include_all=True)), 7)
        default_ids = [
            model["id"]
            for model in filter_models(
                self.library, default_targets=(6, 10), include_all=False
            )
        ]
        self.assertEqual(default_ids, ["6a", "6b", "10a", "10b", "10c", "10d"])
        self.assertEqual(
            [model["id"] for model in filter_models(self.library, target=10)],
            ["10a", "10b", "10c", "10d"],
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
            ["10a", "10b", "10c", "10d"],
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
        # A股宽基 20% 在两只 A股宽基指数基金中等权 => 各 10%
        self.assertAlmostEqual(by_code["510300"]["target_weight"], 0.10)
        self.assertAlmostEqual(by_code["510500"]["target_weight"], 0.10)
        self.assertAlmostEqual(by_code["512890"]["target_weight"], 0.10)
        self.assertAlmostEqual(by_code["511010"]["target_weight"], 0.60)
        self.assertAlmostEqual(by_code["511880"]["target_weight"], 0.10)
        for item in funds:
            self.assertIn(item["category"], INDEX_CATEGORIES)
            latest = nav_data[item["code"]].navs[-1]
            expected_shares = 100000.0 * item["target_weight"] / latest
            self.assertAlmostEqual(item["shares"], expected_shares, places=3)
            self.assertGreater(item["shares"], 0.0)
        self.assertTrue(any("未提供基金池" in w for w in exported["warnings"]))
        # 导出配置可被 analyze 直接使用，类别分布使用指数类别
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "6a.json"
            out.write_text(json.dumps(exported, ensure_ascii=False), encoding="utf-8")
            loaded = load_portfolio(out)
            self.assertEqual(len(loaded.funds), 5)
            self.assertAlmostEqual(sum(f.target_weight for f in loaded.funds), 1.0)
            analysis = analyze_portfolio(loaded, nav_data)
            self.assertEqual(len(analysis["allocation"]["funds"]), 5)
            category_dist = {
                item["category"]: item["target_weight"]
                for item in analysis["allocation"]["category_distribution"]
            }
            for category in ("A股宽基指数", "红利指数", "债券指数", "货币指数"):
                self.assertAlmostEqual(
                    category_dist[category], model["index_category_weights"][category]
                )
            self.assertNotIn("股票型", category_dist)
            self.assertNotIn("混合型", category_dist)

    def test_10c_10d_sample_nav_fallback(self) -> None:
        library = load_model_library()
        nav_data = load_nav_csv(NAV)
        portfolio = load_portfolio(PORTFOLIO)
        catalog = [
            {"code": f.code, "name": f.name, "category": f.category}
            for f in portfolio.funds
        ]
        exported_10c = build_model_portfolio(
            get_model("10c", library), nav_data, catalog
        )
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10c["funds"]), 1.0, places=6
        )
        cat_10c = {cat: 0.0 for cat in INDEX_CATEGORIES}
        for item in exported_10c["funds"]:
            self.assertIn(item["category"], INDEX_CATEGORIES)
            cat_10c[item["category"]] += item["target_weight"]
        # sample_nav 没有海外指数，回退到 A股宽基指数；红利/债券/货币仍在
        self.assertAlmostEqual(cat_10c["A股宽基指数"], 0.60, places=6)
        self.assertAlmostEqual(cat_10c["红利指数"], 0.25, places=6)
        self.assertAlmostEqual(cat_10c["债券指数"], 0.10, places=6)
        self.assertAlmostEqual(cat_10c["货币指数"], 0.05, places=6)
        self.assertTrue(any("海外指数" in w or "未提供基金池" in w for w in exported_10c["warnings"]))
        self.assertEqual(exported_10c["sub_allocation"]["纳斯达克100"], 0.25)

        exported_10d = build_model_portfolio(
            get_model("10d", library), nav_data, catalog
        )
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10d["funds"]), 1.0, places=6
        )
        self.assertEqual(len(exported_10d["funds"]), 3)
        self.assertTrue(any("海外指数" in w for w in exported_10d["warnings"]))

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
        from fund_portfolio.screening import (
            build_fund_pool,
            run_default_screening,
        )

        library = load_model_library()
        pool = build_fund_pool(run_default_screening(rule="index_strict"))
        self.assertEqual(pool["scope"], "index_only")
        stock_codes = {
            item["fund_code"] for item in pool["categories"]["A股宽基指数"]
        }
        self.assertEqual(stock_codes, {"510300", "510500", "512100", "159915"})
        overseas_codes = {
            item["fund_code"] for item in pool["categories"]["海外指数"]
        }
        self.assertEqual(overseas_codes, {"513100", "513500"})

        exported_10c = export_model_portfolio("10c", pool_data=pool, library=library)
        by_code = {item["code"]: item for item in exported_10c["funds"]}
        self.assertAlmostEqual(by_code["513100"]["target_weight"], 0.25)
        self.assertAlmostEqual(by_code["513500"]["target_weight"], 0.35)
        self.assertAlmostEqual(by_code["512890"]["target_weight"], 0.25)
        bond_total = sum(
            item["target_weight"]
            for item in exported_10c["funds"]
            if item["category"] == "债券指数"
        )
        money_total = sum(
            item["target_weight"]
            for item in exported_10c["funds"]
            if item["category"] == "货币指数"
        )
        self.assertAlmostEqual(bond_total, 0.10, places=6)
        self.assertAlmostEqual(money_total, 0.05, places=6)
        self.assertTrue(all(item["category"] in INDEX_CATEGORIES for item in exported_10c["funds"]))
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10c["funds"]), 1.0, places=6
        )
        self.assertFalse(any("基金池未包含" in w for w in exported_10c["warnings"]))

        exported_10d = export_model_portfolio("10d", pool_data=pool, library=library)
        by_code_10d = {item["code"]: item for item in exported_10d["funds"]}
        self.assertEqual(len(exported_10d["funds"]), 3)
        self.assertAlmostEqual(by_code_10d["513100"]["target_weight"], 0.30)
        self.assertAlmostEqual(by_code_10d["513500"]["target_weight"], 0.40)
        self.assertAlmostEqual(by_code_10d["512890"]["target_weight"], 0.30)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10d["funds"]), 1.0, places=6
        )

        exported_10a = export_model_portfolio("10a", pool_data=pool, library=library)
        by_code_10a = {item["code"]: item for item in exported_10a["funds"]}
        self.assertAlmostEqual(by_code_10a["513500"]["target_weight"], 0.15)
        self.assertAlmostEqual(by_code_10a["513100"]["target_weight"], 0.10)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10a["funds"]), 1.0, places=6
        )
        self.assertTrue(
            all(item["category"] in INDEX_CATEGORIES for item in exported_10a["funds"])
        )

        exported_8a = export_model_portfolio("8a", pool_data=pool, library=library)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_8a["funds"]), 1.0, places=6
        )
        self.assertTrue(
            all(item["category"] in INDEX_CATEGORIES for item in exported_8a["funds"])
        )

    def test_pool_missing_category_fallback(self) -> None:
        library = load_model_library()
        pool = {
            "rule": "index_custom",
            "categories": {
                "A股宽基指数": [
                    {
                        "fund_code": "510300",
                        "code": "510300",
                        "name": "示例沪深300ETF",
                        "category": "A股宽基指数",
                        "sub_type": "沪深300",
                        "score": 80.0,
                        "metrics": {"latest_nav": 1.5},
                        "status": "pass",
                    }
                ],
                "红利指数": [
                    {
                        "fund_code": "515080",
                        "code": "515080",
                        "name": "示例红利低波ETF",
                        "category": "红利指数",
                        "sub_type": "红利低波",
                        "score": 85.0,
                        "metrics": {"latest_nav": 1.8},
                        "status": "pass",
                    }
                ],
            },
        }
        exported = export_model_portfolio("10c", pool_data=pool, library=library)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported["funds"]), 1.0, places=6
        )
        self.assertTrue(any("缺少指数类别" in w or "未包含子类" in w for w in exported["warnings"]))
        self.assertTrue(all(item["category"] in ("A股宽基指数", "红利指数") for item in exported["funds"]))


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
            ["6a", "6b", "10a", "10b", "10c", "10d"],
        )
        self.assertIn("不构成", payload["disclaimer"])
        self.assertTrue(payload["placeholder_note"])
        for target, expected in (
            ("6", {"6a", "6b"}),
            ("8", {"8a"}),
            ("10", {"10a", "10b", "10c", "10d"}),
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
            {"10a", "10b", "10c", "10d"},
        )
        target10_text = self.run_cli("--target", "10")
        self.assertEqual(target10_text.returncode, 0, target10_text.stderr)
        for expected in (
            "纯指数基金模型组合推荐",
            "10a",
            "核心卫星（指数版）",
            "10b",
            "全球指数分散",
            "10c",
            "美股红利·压舱石",
            "10d",
            "纯三指数进取",
            "指数类别权重",
            "A股宽基指数 40.00%",
            "纳斯达克100 25.00%",
            "标普500 35.00%",
            "红利低波 25.00%",
            "纯指数基金",
        ):
            self.assertIn(expected, target10_text.stdout)
        self.assertNotIn("股票型", target10_text.stdout)
        self.assertNotIn("混合型", target10_text.stdout)
        empty_proc = self.run_cli("--target", "7")
        self.assertEqual(empty_proc.returncode, 0, empty_proc.stderr)
        self.assertIn("未找到匹配的模型组合", empty_proc.stdout)

    def test_export_and_run_analyze(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for model_id in ("6a", "10c", "10d"):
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
                analyze_proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "fund_portfolio",
                        "analyze",
                        "--portfolio",
                        str(out),
                        "--nav",
                        str(NAV),
                        "--json",
                    ],
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(analyze_proc.returncode, 0, analyze_proc.stderr)
                analyzed = json.loads(analyze_proc.stdout)
                self.assertIn(f"模型组合 {model_id}", analyzed["portfolio"]["name"])
                categories = {
                    item["category"] for item in analyzed["allocation"]["funds"]
                }
                self.assertTrue(categories.issubset(set(INDEX_CATEGORIES)))

            # 使用指数基金池导出 10c / 10d 并 analyze
            pool_path = ROOT / "data" / "fund_pool.json"
            for model_id, expected_weights in (
                ("10c", {"513100": 0.25, "513500": 0.35, "512890": 0.25}),
                ("10d", {"513100": 0.30, "513500": 0.40, "512890": 0.30}),
            ):
                out = Path(tmp) / f"{model_id}_pool.json"
                proc = self.run_cli(
                    "--export",
                    model_id,
                    "--pool",
                    str(pool_path),
                    "--out",
                    str(out),
                    "--json",
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                exported = json.loads(proc.stdout)
                by_code = {item["code"]: item for item in exported["funds"]}
                for code, weight in expected_weights.items():
                    self.assertAlmostEqual(by_code[code]["target_weight"], weight)
                self.assertAlmostEqual(
                    sum(item["target_weight"] for item in exported["funds"]), 1.0, places=6
                )
                analyze_proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "fund_portfolio",
                        "analyze",
                        "--portfolio",
                        str(out),
                        "--nav",
                        str(UNIVERSE_NAV),
                        "--json",
                    ],
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(analyze_proc.returncode, 0, analyze_proc.stderr)
                analyzed = json.loads(analyze_proc.stdout)
                # 海外指数基金 513100/513500 最后净值日为 2026-12-30，组合共同交易日截至 2026-12-30
                self.assertEqual(analyzed["portfolio"]["as_of"], "2026-12-30")

    def test_export_error_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unknown = self.run_cli(
                "--export", "nope", "--nav", str(NAV), "--out", str(Path(tmp) / "y.json")
            )
            self.assertEqual(unknown.returncode, 2)
            self.assertIn("找不到模型组合", unknown.stderr)
            missing = self.run_cli(
                "--export",
                "6a",
                "--nav",
                str(Path(tmp) / "missing_nav.csv"),
                "--out",
                str(Path(tmp) / "x.json"),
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
        self.assertEqual({m["id"] for m in payload["models"]}, {"6a", "6b"})
        self.assertTrue(payload["disclaimer"])
        self.assertNotIn("股票型", body)
        self.assertNotIn("混合型", body)
        status, _, body = self.get("/api/models")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["models"]), 7)
        status, _, body = self.get("/api/models?target=10")
        self.assertEqual(status, 200)
        self.assertEqual(
            {m["id"] for m in json.loads(body)["models"]},
            {"10a", "10b", "10c", "10d"},
        )
        status, _, body = self.get("/api/models?target=abc")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

        status, _, body = self.get("/api/models/export?id=6a")
        self.assertEqual(status, 200)
        exported = json.loads(body)
        self.assertEqual(exported["model_id"], "6a")
        self.assertEqual(len(exported["funds"]), 5)
        self.assertAlmostEqual(sum(f["target_weight"] for f in exported["funds"]), 1.0)
        self.assertTrue(
            all(f["category"] in INDEX_CATEGORIES for f in exported["funds"])
        )

        status, _, body = self.get("/api/models/export?id=10c&format=dashboard")
        self.assertEqual(status, 200)
        dashboard_10c = json.loads(body)
        self.assertEqual(dashboard_10c["model"]["id"], "10c")
        self.assertIn("模型组合 10c", dashboard_10c["portfolio"]["name"])
        self.assertEqual(dashboard_10c["portfolio"]["as_of"], "2026-12-31")
        self.assertEqual(
            dashboard_10c["model"]["exported_portfolio"]["sub_allocation"]["纳斯达克100"],
            0.25,
        )
        self.assertTrue(
            all(
                row["category"] in INDEX_CATEGORIES
                for row in dashboard_10c["allocation"]["funds"]
            )
        )

        status, _, body = self.get("/api/models/export?id=10d&pool=1&format=dashboard")
        self.assertEqual(status, 200)
        pool_dashboard = json.loads(body)
        self.assertTrue(pool_dashboard["model"]["used_pool"])
        self.assertIn("模型组合 10d", pool_dashboard["portfolio"]["name"])
        codes = {row["code"] for row in pool_dashboard["allocation"]["funds"]}
        self.assertEqual(codes, {"513100", "513500", "512890"})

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
            "美股红利·压舱石",
            "纯三指数进取",
            "全球指数分散",
            "纳斯达克100",
            "标普500",
            "红利低波",
            "A股宽基指数",
            "债券指数",
            "货币指数",
            "载入此组合",
        ):
            self.assertIn(expected, body)
        self.assertNotIn("股票型", body)
        self.assertNotIn("混合型", body)
        self.assertNotIn("<script src=", body)


if __name__ == "__main__":
    unittest.main()
