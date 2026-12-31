"""模型组合库、导出与 Web 接口测试。"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from fund_portfolio.analysis import analyze_portfolio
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


class TestModelLibrary(unittest.TestCase):
    def setUp(self) -> None:
        self.library = load_model_library()

    def test_required_models_and_weights(self) -> None:
        models = {model["id"]: model for model in self.library["models"]}
        self.assertEqual(set(models), {"6a", "6b", "8a", "10a", "10b", "10c", "10d"})
        expected_weights = {
            "6a": {"股票型": 0.20, "混合型": 0.10, "债券型": 0.60, "货币型": 0.10},
            "6b": {"股票型": 0.15, "混合型": 0.05, "债券型": 0.65, "货币型": 0.15},
            "8a": {"股票型": 0.45, "混合型": 0.10, "债券型": 0.40, "货币型": 0.05},
            "10a": {"股票型": 0.70, "混合型": 0.10, "债券型": 0.15, "货币型": 0.05},
            "10b": {"股票型": 0.65, "混合型": 0.10, "债券型": 0.20, "货币型": 0.05},
            "10c": {"股票型": 0.85, "混合型": 0.00, "债券型": 0.10, "货币型": 0.05},
            "10d": {"股票型": 1.00, "混合型": 0.00, "债券型": 0.00, "货币型": 0.00},
        }
        for model_id, weights in expected_weights.items():
            model = models[model_id]
            self.assertEqual(set(model["category_weights"]), set(CATEGORIES))
            self.assertAlmostEqual(sum(model["category_weights"].values()), 1.0)
            for category, weight in weights.items():
                self.assertAlmostEqual(model["category_weights"][category], weight)
            self.assertAlmostEqual(sum(model["sub_allocation"].values()), 1.0, places=6)
            self.assertIn(model["risk_level"], RISK_LEVELS)
            self.assertTrue(model["expected_annual_return"])
            self.assertTrue(model["expected_volatility"])
            self.assertTrue(model["expected_max_drawdown"])
            self.assertTrue(model["horizon"])
            self.assertTrue(model["description"])
            self.assertEqual(set(model["fund_type_hints"]), set(CATEGORIES))
        self.assertIn("不构成", self.library["disclaimer"])
        self.assertTrue(self.library["placeholder_note"])
        self.assertEqual(models["6a"]["target_annual_return"], 6)
        self.assertEqual(models["10a"]["target_annual_return"], 10)
        self.assertEqual(models["8a"]["target_annual_return"], 8)
        targets = {model["target_annual_return"] for model in self.library["models"]}
        self.assertTrue({6, 8, 10}.issubset(targets))
        self.assertEqual(models["6a"]["risk_level"], "稳健")
        self.assertEqual(models["6b"]["risk_level"], "保守")
        self.assertEqual(models["8a"]["risk_level"], "平衡")
        self.assertEqual(models["10a"]["risk_level"], "进取")
        self.assertEqual(models["10b"]["risk_level"], "进取")
        self.assertEqual(models["10c"]["name"], "美股红利·压舱石")
        self.assertEqual(models["10c"]["risk_level"], "进取")
        self.assertEqual(models["10c"]["target_annual_return"], 10)
        self.assertEqual(models["10c"]["horizon"], "3-5年")
        self.assertEqual(models["10c"]["expected_annual_return"], "8%-10%")
        self.assertEqual(models["10c"]["expected_volatility"], "15%-18%")
        self.assertEqual(models["10c"]["expected_max_drawdown"], "20%-28%")
        self.assertEqual(
            models["10c"]["sub_allocation"],
            {"纳斯达克100": 0.25, "标普500": 0.35, "红利低波": 0.25, "债券": 0.10, "货币": 0.05},
        )
        self.assertIn("汇率", models["10c"]["description"])
        self.assertIn("QDII", models["10c"]["description"])
        self.assertEqual(models["10d"]["name"], "纯三标的进取")
        self.assertEqual(models["10d"]["risk_level"], "进取")
        self.assertEqual(models["10d"]["target_annual_return"], 10)
        self.assertEqual(models["10d"]["horizon"], "5年以上")
        self.assertEqual(models["10d"]["expected_annual_return"], "9%-12%")
        self.assertEqual(models["10d"]["expected_volatility"], "18%-22%")
        self.assertEqual(models["10d"]["expected_max_drawdown"], "30%-40%")
        self.assertEqual(
            models["10d"]["sub_allocation"],
            {"纳斯达克100": 0.30, "标普500": 0.40, "红利低波": 0.30},
        )
        self.assertIn("30%+", models["10d"]["description"])
        self.assertIn("再平衡", models["10d"]["description"])
        # 10a/10b 的股票内部参考占比之和等于股票型类别权重
        self.assertAlmostEqual(
            models["10a"]["sub_allocation"]["宽基指数"]
            + models["10a"]["sub_allocation"]["行业/主题"]
            + models["10a"]["sub_allocation"]["海外QDII"],
            models["10a"]["category_weights"]["股票型"],
        )
        self.assertAlmostEqual(
            models["10b"]["sub_allocation"]["宽基指数"]
            + models["10b"]["sub_allocation"]["行业/主题"]
            + models["10b"]["sub_allocation"]["海外QDII"],
            models["10b"]["category_weights"]["股票型"],
        )

    def test_validation_rejects_bad_library(self) -> None:
        validate_model_library(self.library)
        bad_weight = copy.deepcopy(self.library)
        bad_weight["models"][0]["category_weights"]["股票型"] = 0.3
        with self.assertRaises(ModelLibraryError):
            validate_model_library(bad_weight)
        bad_category = copy.deepcopy(self.library)
        bad_category["models"][0]["category_weights"]["另类"] = 0.1
        bad_category["models"][0]["category_weights"]["货币型"] = 0.0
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
        del missing_field["models"][0]["fund_type_hints"]
        with self.assertRaises(ModelLibraryError):
            validate_model_library(missing_field)
        duplicate = copy.deepcopy(self.library)
        duplicate["models"][1]["id"] = duplicate["models"][0]["id"]
        with self.assertRaises(ModelLibraryError):
            validate_model_library(duplicate)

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
            [
                model["id"]
                for model in filter_models(self.library, target=10)
            ],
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


class TestModelExport(unittest.TestCase):
    def test_build_model_portfolio_equal_weight_and_shares(self) -> None:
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
        # 股票型 20% 在两只股票基金中等权 => 各 10%
        self.assertAlmostEqual(by_code["110020"]["target_weight"], 0.10)
        self.assertAlmostEqual(by_code["161725"]["target_weight"], 0.10)
        self.assertAlmostEqual(by_code["163402"]["target_weight"], 0.10)
        self.assertAlmostEqual(by_code["000171"]["target_weight"], 0.60)
        self.assertAlmostEqual(by_code["000198"]["target_weight"], 0.10)
        for item in funds:
            latest = nav_data[item["code"]].navs[-1]
            expected_shares = 100000.0 * item["target_weight"] / latest
            self.assertAlmostEqual(item["shares"], expected_shares, places=3)
            self.assertGreater(item["shares"], 0.0)
        self.assertIn("不构成", exported["disclaimer"])
        # 导出配置能通过现有配置校验与 analyze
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
            for category in CATEGORIES:
                self.assertAlmostEqual(
                    category_dist[category], model["category_weights"][category]
                )

    def test_export_missing_category_has_clear_error(self) -> None:
        library = load_model_library()
        model = get_model("6a", library)
        nav_data = load_nav_csv(NAV)
        portfolio = load_portfolio(PORTFOLIO)
        catalog = [
            {"code": f.code, "name": f.name, "category": f.category}
            for f in portfolio.funds
            if f.category != "货币型"
        ]
        with self.assertRaises(ModelLibraryError) as ctx:
            build_model_portfolio(model, nav_data, catalog)
        self.assertIn("货币型", str(ctx.exception))

    def test_10c_10d_sample_nav_export(self) -> None:
        library = load_model_library()
        nav_data = load_nav_csv(NAV)
        portfolio = load_portfolio(PORTFOLIO)
        catalog = [
            {"code": f.code, "name": f.name, "category": f.category}
            for f in portfolio.funds
        ]
        model_10c = get_model("10c", library)
        exported_10c = build_model_portfolio(model_10c, nav_data, catalog)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10c["funds"]), 1.0
        )
        cat_10c = {"股票型": 0.0, "混合型": 0.0, "债券型": 0.0, "货币型": 0.0}
        for item in exported_10c["funds"]:
            cat_10c[item["category"]] += item["target_weight"]
        self.assertAlmostEqual(cat_10c["股票型"], 0.85, places=6)
        self.assertAlmostEqual(cat_10c["混合型"], 0.0, places=6)
        self.assertAlmostEqual(cat_10c["债券型"], 0.10, places=6)
        self.assertAlmostEqual(cat_10c["货币型"], 0.05, places=6)
        self.assertTrue(any("未提供基金池" in w for w in exported_10c["warnings"]))
        self.assertEqual(exported_10c["sub_allocation"]["纳斯达克100"], 0.25)

        model_10d = get_model("10d", library)
        exported_10d = build_model_portfolio(model_10d, nav_data, catalog)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10d["funds"]), 1.0
        )
        self.assertTrue(
            all(item["category"] == "股票型" for item in exported_10d["funds"])
        )
        self.assertEqual(len(exported_10d["funds"]), 2)

    def test_sub_allocation_pool_mapping_and_fallback(self) -> None:
        from fund_portfolio.screening import (
            build_fund_pool,
            load_fund_pool,
            run_default_screening,
        )

        library = load_model_library()
        pool_all = build_fund_pool(run_default_screening(rule="all"))
        stock_codes = {
            item["fund_code"] for item in pool_all["categories"]["股票型"]
        }
        self.assertTrue({"513100", "513500", "515080"}.issubset(stock_codes))

        exported_10c = export_model_portfolio(
            "10c", pool_data=pool_all, library=library
        )
        by_code = {item["code"]: item for item in exported_10c["funds"]}
        self.assertAlmostEqual(by_code["513100"]["target_weight"], 0.25)
        self.assertAlmostEqual(by_code["513500"]["target_weight"], 0.35)
        self.assertAlmostEqual(by_code["515080"]["target_weight"], 0.25)
        bond_total = sum(
            item["target_weight"]
            for item in exported_10c["funds"]
            if item["category"] == "债券型"
        )
        money_total = sum(
            item["target_weight"]
            for item in exported_10c["funds"]
            if item["category"] == "货币型"
        )
        self.assertAlmostEqual(bond_total, 0.10, places=6)
        self.assertAlmostEqual(money_total, 0.05, places=6)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10c["funds"]), 1.0, places=6
        )

        exported_10d = export_model_portfolio(
            "10d", pool_data=pool_all, library=library
        )
        by_code_10d = {item["code"]: item for item in exported_10d["funds"]}
        self.assertEqual(len(exported_10d["funds"]), 3)
        self.assertAlmostEqual(by_code_10d["513100"]["target_weight"], 0.30)
        self.assertAlmostEqual(by_code_10d["513500"]["target_weight"], 0.40)
        self.assertAlmostEqual(by_code_10d["515080"]["target_weight"], 0.30)
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in exported_10d["funds"]), 1.0, places=6
        )

        # 默认 4433 严选基金池不含美股/红利子类时按类别回退并给出提示
        strict_pool = load_fund_pool(ROOT / "data" / "fund_pool.json")
        fallback = export_model_portfolio(
            "10c", pool_data=strict_pool, library=library
        )
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in fallback["funds"]), 1.0, places=6
        )
        self.assertTrue(
            any("基金池未包含子类" in warning for warning in fallback["warnings"])
        )
        fallback_10d = export_model_portfolio(
            "10d", pool_data=strict_pool, library=library
        )
        self.assertAlmostEqual(
            sum(item["target_weight"] for item in fallback_10d["funds"]), 1.0, places=6
        )
        self.assertTrue(fallback_10d["warnings"])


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
            "10a",
            "10b",
            "10c",
            "美股红利·压舱石",
            "10d",
            "纯三标的进取",
            "纳斯达克100 25.00%",
            "标普500 35.00%",
            "红利低波 25.00%",
            "预期波动: 15%-18%",
            "预期最大回撤: 20%-28%",
        ):
            self.assertIn(expected, target10_text.stdout)

        text_proc = self.run_cli()
        self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
        for expected in (
            "6a",
            "稳健固收+",
            "10a",
            "核心卫星",
            "股票型 20.00%",
            "预期波动: 6%-8%",
            "建议持有 1-3年",
            "免责声明",
            "8% 平衡档",
        ):
            self.assertIn(expected, text_proc.stdout)

        empty_proc = self.run_cli("--target", "7")
        self.assertEqual(empty_proc.returncode, 0, empty_proc.stderr)
        self.assertIn("未找到匹配的模型组合", empty_proc.stdout)

    def test_export_and_run_analyze(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "6a.json"
            proc = self.run_cli(
                "--export",
                "6a",
                "--nav",
                str(NAV),
                "--out",
                str(out),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out.exists())
            portfolio = load_portfolio(out)
            self.assertEqual(len(portfolio.funds), 5)
            self.assertAlmostEqual(sum(f.target_weight for f in portfolio.funds), 1.0)
            self.assertTrue(all(f.shares and f.shares > 0 for f in portfolio.funds))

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
            data = json.loads(analyze_proc.stdout)
            self.assertEqual(data["portfolio"]["name"], "模型组合 6a · 稳健固收+")
            self.assertEqual(len(data["allocation"]["funds"]), 5)

            json_out = Path(tmp) / "10a.json"
            json_proc = self.run_cli(
                "--export",
                "10a",
                "--nav",
                str(NAV),
                "--out",
                str(json_out),
                "--json",
            )
            self.assertEqual(json_proc.returncode, 0, json_proc.stderr)
            exported = json.loads(json_proc.stdout)
            self.assertEqual(exported["model_id"], "10a")
            self.assertAlmostEqual(
                sum(item["target_weight"] for item in exported["funds"]), 1.0
            )

            # 10c / 10d 导出（sample_nav 按类别映射）并可直接 analyze
            for model_id in ("10c", "10d"):
                out_path = Path(tmp) / f"{model_id}.json"
                model_proc = self.run_cli(
                    "--export",
                    model_id,
                    "--nav",
                    str(NAV),
                    "--out",
                    str(out_path),
                    "--json",
                )
                self.assertEqual(model_proc.returncode, 0, model_proc.stderr)
                payload = json.loads(model_proc.stdout)
                self.assertEqual(payload["model_id"], model_id)
                self.assertAlmostEqual(
                    sum(item["target_weight"] for item in payload["funds"]), 1.0
                )
                self.assertTrue(all(item["target_weight"] > 0 for item in payload["funds"]))
                analyze_model = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "fund_portfolio",
                        "analyze",
                        "--portfolio",
                        str(out_path),
                        "--nav",
                        str(NAV),
                        "--json",
                    ],
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(analyze_model.returncode, 0, analyze_model.stderr)
                analyzed = json.loads(analyze_model.stdout)
                self.assertIn(f"模型组合 {model_id}", analyzed["portfolio"]["name"])

            # 10c 使用基金池（无对应子类时按股票型类别回退）并可 analyze
            pool_10c_path = Path(tmp) / "10c_pool.json"
            pool_proc = self.run_cli(
                "--export",
                "10c",
                "--pool",
                str(ROOT / "data" / "fund_pool.json"),
                "--out",
                str(pool_10c_path),
                "--json",
            )
            self.assertEqual(pool_proc.returncode, 0, pool_proc.stderr)
            pool_10c = json.loads(pool_proc.stdout)
            self.assertAlmostEqual(
                sum(item["target_weight"] for item in pool_10c["funds"]), 1.0
            )
            self.assertTrue(any("基金池未包含子类" in w for w in pool_10c["warnings"]))
            analyze_pool = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "fund_portfolio",
                    "analyze",
                    "--portfolio",
                    str(pool_10c_path),
                    "--nav",
                    str(ROOT / "data" / "fund_universe_nav.csv"),
                    "--json",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertEqual(analyze_pool.returncode, 0, analyze_pool.stderr)

    def test_export_error_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_nav = Path(tmp) / "subset_nav.csv"
            lines = ["date,fund_code,nav"]
            for line in NAV.read_text(encoding="utf-8").splitlines()[1:]:
                if ",000198," not in line:
                    lines.append(line)
            missing_nav.write_text("\n".join(lines) + "\n", encoding="utf-8")
            proc = self.run_cli(
                "--export",
                "6a",
                "--nav",
                str(missing_nav),
                "--out",
                str(Path(tmp) / "x.json"),
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("货币型", proc.stderr)
            self.assertIn("缺少类别", proc.stderr)

            unknown = self.run_cli(
                "--export", "nope", "--nav", str(NAV), "--out", str(Path(tmp) / "y.json")
            )
            self.assertEqual(unknown.returncode, 2)
            self.assertIn("找不到模型组合", unknown.stderr)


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
            with urllib.request.urlopen(request, timeout=5) as response:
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
        self.assertTrue(payload["placeholder_note"])

        status, _, body = self.get("/api/models")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["models"]), 7)
        status, _, body = self.get("/api/models?target=10")
        self.assertEqual(status, 200)
        self.assertEqual(
            {m["id"] for m in json.loads(body)["models"]},
            {"10a", "10b", "10c", "10d"},
        )
        from urllib.parse import quote

        status, _, body = self.get("/api/models?target=8&risk=" + quote("平衡"))
        self.assertEqual(status, 200)
        self.assertEqual([m["id"] for m in json.loads(body)["models"]], ["8a"])

        status, _, body = self.get("/api/models?target=abc")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

        status, _, body = self.get("/api/models/export?id=6a")
        self.assertEqual(status, 200)
        exported = json.loads(body)
        self.assertEqual(exported["model_id"], "6a")
        self.assertEqual(len(exported["funds"]), 5)
        self.assertAlmostEqual(sum(f["target_weight"] for f in exported["funds"]), 1.0)

        status, _, body = self.get("/api/models/export?id=10a&format=dashboard")
        self.assertEqual(status, 200)
        dashboard = json.loads(body)
        self.assertIn("portfolio", dashboard)
        self.assertIn("rebalance", dashboard)
        self.assertEqual(dashboard["model"]["id"], "10a")
        self.assertIn("模型组合 10a", dashboard["portfolio"]["name"])
        self.assertEqual(len(dashboard["allocation"]["funds"]), 5)

        status, _, body = self.get("/api/models/export?id=10c&format=dashboard")
        self.assertEqual(status, 200)
        dashboard_10c = json.loads(body)
        self.assertEqual(dashboard_10c["model"]["id"], "10c")
        self.assertIn("模型组合 10c", dashboard_10c["portfolio"]["name"])
        self.assertEqual(len(dashboard_10c["allocation"]["funds"]), 4)
        self.assertEqual(
            dashboard_10c["model"]["exported_portfolio"]["sub_allocation"]["纳斯达克100"],
            0.25,
        )

        status, _, body = self.get("/api/models/export?id=10d")
        self.assertEqual(status, 200)
        exported_10d = json.loads(body)
        self.assertEqual(exported_10d["model_id"], "10d")
        self.assertEqual(len(exported_10d["funds"]), 2)
        self.assertAlmostEqual(
            sum(f["target_weight"] for f in exported_10d["funds"]), 1.0
        )

        status, _, body = self.get("/api/models/export?id=10c&pool=1&format=dashboard")
        self.assertEqual(status, 200)
        pool_dashboard = json.loads(body)
        self.assertEqual(pool_dashboard["model"]["id"], "10c")
        self.assertTrue(pool_dashboard["model"]["used_pool"])

        status, _, body = self.get("/api/models/export")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        status, _, body = self.get("/api/models/export?id=zz")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

    def test_index_contains_models_section(self) -> None:
        status, _, body = self.get("/")
        self.assertEqual(status, 200)
        for expected in (
            "模型组合推荐",
            "model-filter",
            "models-grid",
            "稳健固收+",
            "核心卫星（A股为主）",
            "美股红利·压舱石",
            "纯三标的进取",
            "纳斯达克100",
            "标普500",
            "红利低波",
            "载入此组合",
        ):
            self.assertIn(expected, body)
        self.assertNotIn("<script src=", body)


if __name__ == "__main__":
    unittest.main()
