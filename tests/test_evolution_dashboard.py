"""自我进化（RSI）面板：后端汇总、/api/evolution、HTML 与静态站点测试。"""

from __future__ import annotations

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

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.evolution_dashboard import build_evolution_summary
from fund_portfolio.web import create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


class TestEvolutionSummary(unittest.TestCase):
    def test_real_evolution_demo_structure_and_values(self) -> None:
        summary = build_evolution_summary()
        self.assertEqual(summary["root"], "evolution_demo")
        overview = summary["overview"]
        self.assertEqual(overview["production_version"], "v0")
        self.assertIsNone(overview["parent_version"])
        self.assertEqual(overview["source"], "baseline")
        self.assertIn("基线策略", overview["change_summary"])
        self.assertEqual(overview["events"], 273)
        self.assertEqual(overview["decisions"], 55)
        self.assertEqual(overview["outcomes"], 165)
        self.assertEqual(overview["lessons"], 10)
        self.assertEqual(overview["lessons_total"], 10)
        self.assertEqual(overview["lessons_approved"], 1)
        self.assertEqual(overview["lessons_quarantined"], 9)
        self.assertEqual(overview["candidates_rejected"], 20)
        self.assertEqual(overview["promotions"], 0)
        self.assertTrue(overview["hash_chain_valid"])
        self.assertEqual(overview["hash_chain"]["count"], 273)
        self.assertEqual(overview["hash_chain"]["errors"], [])
        self.assertEqual(overview["data_range"]["start"], "2022-01-04")
        self.assertEqual(overview["data_range"]["end"], "2026-12-30")
        self.assertIn("天天基金/东方财富", overview["data_source"])
        self.assertIn("回测/模拟推演", overview["disclaimer"])

        run = summary["run"]
        self.assertEqual(run["seed"], 42)
        self.assertEqual(run["generations"], 20)
        self.assertEqual(run["population"], 30)
        self.assertIs(run["auto_promote"], True)
        self.assertEqual(run["data_split"]["ratios"]["train"], 0.5)
        self.assertEqual(run["data_split"]["ratios"]["validation"], 0.25)
        self.assertEqual(run["data_split"]["ratios"]["holdout"], 0.25)
        self.assertEqual(run["data_split"]["purge"], 5)
        self.assertAlmostEqual(run["cost_rate"], 0.001)
        self.assertAlmostEqual(run["initial_best_fitness"], 1.095383, places=6)
        self.assertAlmostEqual(run["final_best_fitness"], 1.904273, places=6)

        generations = summary["generations"]
        self.assertEqual(len(generations), 20)
        self.assertEqual([g["generation"] for g in generations], list(range(1, 21)))
        self.assertAlmostEqual(generations[0]["best_fitness"], 1.095383, places=6)
        self.assertAlmostEqual(generations[-1]["best_fitness"], 1.904273, places=6)
        self.assertIn("meta_genome", generations[0])
        self.assertAlmostEqual(generations[0]["meta_genome"]["mutation_scale"], 0.1532)

        versions = {item["version"]: item for item in summary["versions"]}
        self.assertEqual(set(versions), {"v0"})
        self.assertTrue(versions["v0"]["is_current"])
        self.assertAlmostEqual(versions["v0"]["metrics"]["train"]["sharpe"], 1.089635, places=6)
        self.assertAlmostEqual(versions["v0"]["metrics"]["validation"]["sharpe"], 0.645241, places=6)
        self.assertAlmostEqual(versions["v0"]["metrics"]["holdout"]["sharpe"], 0.396839, places=6)
        self.assertGreater(versions["v0"]["metrics"]["holdout"]["sharpe"], 0.0)

        lessons = summary["lessons"]
        self.assertEqual(lessons["total"], 10)
        self.assertEqual(lessons["approved_count"], 1)
        self.assertEqual(lessons["quarantined_count"], 9)
        approved = lessons["approved"][0]
        self.assertEqual(approved["id"], "lesson_equal_weight_all")
        self.assertEqual(approved["status"], "approved")
        evidence = approved["evidence"]
        self.assertEqual(evidence["independent_signals"], 55)
        self.assertEqual(len(evidence["regimes_covered"]), 6)
        self.assertAlmostEqual(evidence["post_cost_risk_adjusted_improvement"], 0.004292, places=6)
        self.assertIs(evidence["max_drawdown_worsened"], False)
        self.assertIs(evidence["out_of_sample_confirmed"], True)
        self.assertAlmostEqual(evidence["out_of_sample_improvement"], 0.062534, places=6)
        self.assertEqual(evidence["out_of_sample_signals"], 17)
        self.assertEqual(approved["failure_reasons"], [])
        for item in lessons["quarantined"]:
            self.assertEqual(item["status"], "quarantined")
            self.assertTrue(item["failure_reasons"])

        rejected = summary["rejected_candidates"]
        self.assertEqual(len(rejected), 20)
        self.assertTrue(all(item["reasons"] for item in rejected))

        meta_evolution = summary["meta_evolution"]
        self.assertEqual(len(meta_evolution["series"]), 20)
        self.assertAlmostEqual(meta_evolution["initial"]["mutation_scale"], 0.1532)
        self.assertAlmostEqual(meta_evolution["final"]["mutation_scale"], 0.1322)
        self.assertIn("递归", meta_evolution["description"])
        self.assertTrue(summary["commands"])
        self.assertTrue(any("evolve review" in cmd for cmd in summary["commands"]))
        json.dumps(summary, ensure_ascii=False)

    def test_missing_root_raises(self) -> None:
        with self.assertRaises(ValueError):
            build_evolution_summary(ROOT / "no-such-evolution-root")


class TestEvolutionWeb(unittest.TestCase):
    def setUp(self) -> None:
        self.server = create_dashboard_server(
            load_portfolio(PORTFOLIO),
            load_nav_csv(NAV),
            "127.0.0.1",
            0,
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

    def test_api_evolution_returns_structured_payload(self) -> None:
        status, content_type, body = self.get("/api/evolution")
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        payload = json.loads(body)
        self.assertEqual(payload["overview"]["production_version"], "v0")
        self.assertEqual(payload["overview"]["events"], 273)
        self.assertEqual(payload["overview"]["decisions"], 55)
        self.assertEqual(payload["overview"]["outcomes"], 165)
        self.assertEqual(payload["overview"]["lessons_approved"], 1)
        self.assertEqual(len(payload["generations"]), 20)
        self.assertEqual(len(payload["versions"]), 1)
        self.assertEqual(payload["lessons"]["approved"][0]["id"], "lesson_equal_weight_all")
        self.assertEqual(len(payload["rejected_candidates"]), 20)
        self.assertTrue(payload["overview"]["hash_chain_valid"])

        status, _, body = self.get("/api/evolution?root=evolution_demo")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["overview"]["events"], 273)

        query = urllib.parse.urlencode({"root": "no-such-root"})
        status, _, body = self.get("/api/evolution?" + query)
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

    def test_index_html_contains_evolution_section_and_data(self) -> None:
        status, _, body = self.get("/")
        self.assertEqual(status, 200)
        for expected in (
            "自我进化（RSI）",
            'id="evolution-section"',
            "evolution-content",
            "window.__EVOLUTION_DATA__",
            "lesson_equal_weight_all",
            "lesson_equal_weight_bear_lowvol",
            "273",
            "v0",
        ):
            self.assertIn(expected, body)
        # 初始数据中内联了进化摘要
        self.assertIn('"evolution":', body)
        self.assertIn('"events":273', body)


class TestStaticEvolutionDashboard(unittest.TestCase):
    def test_build_pages_static_dashboard_inlines_evolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            proc = subprocess.run(
                [sys.executable, "scripts/build_pages.py", "--out", str(out)],
                cwd=ROOT,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            dashboard = (out / "dashboard.html").read_text(encoding="utf-8")
            self.assertIn("window.__STATIC_MODE__ = true", dashboard)
            self.assertIn("window.__EVOLUTION_DATA__", dashboard)
            self.assertIn('id="bottom-tab-nav"', dashboard)
            for tab in ("overview", "trend", "holdings", "corr", "rebalance", "more"):
                self.assertIn(f'data-tab="{tab}"', dashboard)
                self.assertIn(f'id="panel-{tab}"', dashboard)
            self.assertIn("'evolution-section': 'more'", dashboard)
            self.assertIn('id="evolution-section"', dashboard)
            self.assertIn("lesson_equal_weight_all", dashboard)
            self.assertIn('"events":273', dashboard)
            self.assertIn("回测/模拟推演，不代表未来收益，不构成投资建议", dashboard)
            self.assertIn("evolve review --root evolution_demo", dashboard)
            self.assertIn("指数估值与分红", dashboard)
            self.assertIn("指数估值来自蛋卷API", dashboard)
            self.assertIn("hithink-finance-fund", dashboard)
            self.assertIn("hithink-market-section", dashboard)
            for expected in (
                "红利+低估成长+美股",
                "条件仓位",
                "创业板指（仅低估时）",
                "低估→已触发",
                "preference-section",
                "10 年周期视角",
                "真实数据结论",
                "科创50",
                "588000",
                "021550.OF",
                "博时红利低波100 A",
                "指数估值与分红",
                "新浪财经 ↗",
            ):
                self.assertIn(expected, dashboard)
            for removed in (
                "红利默认标的：博时",
                "博时红利低波100 A（021550.OF）",
                "不把 H30269 分位当成 930955 分位",
                "0.1068",
                "11.83%",
            ):
                self.assertNotIn(removed, dashboard)

            forecast_html = (out / "forecast.html").read_text(encoding="utf-8")
            self.assertIn("前瞻预测 / 情景与概率", forecast_html)
            self.assertIn("指数估值与分红", forecast_html)
            for expected in ("021550.OF", "博时红利低波100 A", "930955.CSI", "0.1068"):
                self.assertIn(expected, forecast_html)
            index_html = (out / "index.html").read_text(encoding="utf-8")
            for expected in ("021550.OF", "博时红利低波100 A", "指数估值与分红", "上证红利", "新浪财经 ↗"):
                self.assertIn(expected, index_html)
            for removed in ("红利默认标的", "930955.CSI", "29.78", "0.1068", "不把 H30269 分位当成 930955 分位"):
                self.assertNotIn(removed, index_html)
            self.assertIn("指数估值来自蛋卷API", forecast_html)
            self.assertIn("hithink-finance-fund", forecast_html)
            for expected in (
                "红利+低估成长+美股",
                "红利+美股平衡",
                "6a",
                "8a",
                "10a",
                "10c",
                "10d",
                "条件卫星状态",
                "低估→已触发",
                "真实数据结论",
                "10 年周期视角",
                "588000",
            ):
                self.assertIn(expected, forecast_html)
            self.assertTrue((out / "forecast.json").exists())
            loaded_forecast = json.loads((out / "forecast.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [item["model"]["id"] for item in loaded_forecast["models"]],
                ["6a", "8a", "10a", "10c", "10d"],
            )
            index = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("进入仪表盘", index)
            self.assertIn("自我进化（RSI）真实产物摘要", index)
            self.assertIn("dashboard.html#evolution-section", index)
            self.assertIn("用户偏好、条件卫星、真实估值与黄金 5% 避险卫星", index)
            self.assertIn("10 年周期视角（2016-01 ~ 2026-12", index)
            self.assertIn("273", index)
            self.assertIn("指数估值与分红", index)
            self.assertIn("指数估值来自蛋卷API", index)
            self.assertIn("hithink-finance-fund", index)
            self.assertIn("数据源状态", index)


if __name__ == "__main__":
    unittest.main()
