"""Web 仪表盘端到端测试：后台线程随机端口服务 + urllib。"""

from __future__ import annotations

import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.web import build_dashboard_data, create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


class TestDashboardWeb(unittest.TestCase):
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
        self.assertFalse(self.thread.is_alive(), "服务线程未正常退出")

    def get(self, path: str) -> tuple[int, dict[str, str], str]:
        request = urllib.request.Request(self.base_url + path, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                headers = {k.lower(): v for k, v in response.headers.items()}
                return response.status, headers, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            headers = {k.lower(): v for k, v in exc.headers.items()}
            return exc.code, headers, exc.read().decode("utf-8")

    def test_index_returns_html_with_sections_and_initial_data(self) -> None:
        status, headers, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        for expected in (
            "基金组合仪表盘",
            "目标权重 vs 当前权重",
            "类别分布",
            "净值走势",
            "持仓明细",
            "相关性热力图",
            "再平衡面板",
            "分散度与风险提示",
            "下载 Markdown 报告",
            "window.__INITIAL_DATA__",
        ):
            self.assertIn(expected, body)
        # 确认没有引入外部脚本/样式依赖
        self.assertNotIn("<script src=", body)
        self.assertNotIn('rel="stylesheet"', body)
        match = re.search(
            r"window\.__INITIAL_DATA__\s*=\s*(\{.*?\});\s*</script>", body, re.S
        )
        self.assertIsNotNone(match)
        initial = json.loads(match.group(1))
        self.assertIn("nav_series", initial)
        self.assertIn("rebalance", initial)
        self.assertEqual(initial["portfolio"]["name"], "红利+低估创业板+美股 指数示例组合")

    def test_dashboard_api_structure(self) -> None:
        status, headers, body = self.get("/api/dashboard?risk_free_rate=0.02&cash=0")
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers.get("content-type", ""))
        data = json.loads(body)
        for key in (
            "portfolio",
            "allocation",
            "performance",
            "correlation",
            "diversification",
            "nav_series",
            "rebalance",
        ):
            self.assertIn(key, data)
        self.assertEqual(data["portfolio"]["name"], "红利+低估创业板+美股 指数示例组合")
        self.assertEqual(data["portfolio"]["frequency"], "daily")
        self.assertEqual(data["portfolio"]["risk_free_rate"], 0.02)
        self.assertEqual(len(data["allocation"]["funds"]), 6)
        self.assertIn("category_distribution", data["allocation"])
        self.assertIn("portfolio", data["performance"])
        self.assertEqual(len(data["performance"]["funds"]), 6)
        self.assertEqual(len(data["correlation"]["matrix"]), 6)
        self.assertTrue(data["diversification"]["hints"])
        nav = data["nav_series"]
        self.assertEqual(len(nav["dates"]), 1210)
        self.assertEqual(len(nav["portfolio"]), 1210)
        self.assertAlmostEqual(nav["portfolio"][0], 1.0)
        for code in data["correlation"]["codes"]:
            self.assertEqual(len(nav["funds"][code]), 1210)
        self.assertEqual(data["rebalance"]["mode"], "rebalance")

    def test_dashboard_api_cash_rebalance(self) -> None:
        status, _, body = self.get("/api/dashboard?risk_free_rate=0.02&cash=10000")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["query"]["cash"], 10000.0)
        rebalance = data["rebalance"]
        self.assertEqual(rebalance["mode"], "cash")
        self.assertAlmostEqual(rebalance["summary"]["buy_total"], 10000.0)
        self.assertAlmostEqual(rebalance["summary"]["sell_total"], 0.0)
        self.assertAlmostEqual(rebalance["summary"]["cash_left"], 0.0)
        self.assertTrue(all(row["action"] != "sell" for row in rebalance["funds"]))
        self.assertAlmostEqual(
            sum(row["amount"] for row in rebalance["funds"]), 10000.0, places=2
        )

    def test_dashboard_invalid_params_return_400_json(self) -> None:
        for query in (
            "cash=-1",
            "risk_free_rate=abc",
            "risk_free_rate=2",
            "risk_free_rate=",
            "cash=nan",
        ):
            status, headers, body = self.get("/api/dashboard?" + query)
            self.assertEqual(status, 400, query)
            self.assertIn("application/json", headers.get("content-type", ""))
            payload = json.loads(body)
            self.assertIn("error", payload)
            self.assertTrue(payload["error"])
        status, _, body = self.get("/api/report?cash=-1")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

    def test_report_endpoint_returns_markdown_and_download(self) -> None:
        status, headers, body = self.get("/api/report?risk_free_rate=0.02&cash=0")
        self.assertEqual(status, 200)
        self.assertIn("text/markdown", headers.get("content-type", ""))
        self.assertTrue(body.startswith("# 基金组合投研报告"))
        for heading in ("## 1. 组合配置", "## 2. 绩效分析", "## 5. 再平衡建议"):
            self.assertIn(heading, body)
        status2, headers2, body2 = self.get(
            "/api/report?risk_free_rate=0.02&cash=10000&download=1"
        )
        self.assertEqual(status2, 200)
        self.assertIn("attachment", headers2.get("content-disposition", ""))
        self.assertIn("fund_portfolio_report.md", headers2.get("content-disposition", ""))
        self.assertIn("新增现金", body2)

    def test_unknown_route_and_method_return_json_errors(self) -> None:
        status, headers, body = self.get("/api/not-found")
        self.assertEqual(status, 404)
        self.assertIn("application/json", headers.get("content-type", ""))
        self.assertIn("error", json.loads(body))
        request = urllib.request.Request(
            self.base_url + "/api/dashboard", data=b"", method="POST"
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(ctx.exception.code, 405)
        payload = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertIn("error", payload)
        ctx.exception.close()

    def test_build_dashboard_data_direct(self) -> None:
        data = build_dashboard_data(self.portfolio, self.nav_data, 0.01, 0.0)
        self.assertEqual(data["portfolio"]["risk_free_rate"], 0.01)
        self.assertEqual(data["query"], {"risk_free_rate": 0.01, "cash": 0.0})
        self.assertEqual(len(data["nav_series"]["dates"]), 1210)
        # 数据可直接 JSON 序列化
        json.dumps(data, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
