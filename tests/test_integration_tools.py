"""item 25-28 集成测试：仪表盘/Pages 模块入口、隐私边界、API、自包含与移动端兼容。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from unittest import mock

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.web import build_dashboard_data, create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"
NODE = shutil.which("node")
TABS = ["overview", "trend", "holdings", "corr", "rebalance", "more"]

NEW_LABELS = ("数据质量", "本周该不该动", "对账单导入", "持仓穿透", "再平衡规则")
NEW_IDS = (
    "weekly-review",
    "quality-section",
    "rebalance-rules",
    "statement-import-section",
    "lookthrough-section",
)
LEGACY_LABELS = (
    "怎么用 / 我现在该做什么",
    "指数估值与分红",
    "我的持仓：录入、评估与再平衡建议",
    "模型组合推荐（纯指数基金）",
    "前瞻预测 / 情景与概率",
)


def _dashboard_data() -> dict:
    data = build_dashboard_data(load_portfolio(PORTFOLIO), load_nav_csv(NAV), 0.02, 0.0)
    data["evolution"] = {
        "overview": {"production_version": "v0", "events": 1},
        "generations": [],
        "versions": [],
        "lessons": {},
        "links": [],
        "commands": [],
    }
    return data


def _write_fake_private(tmp: str, marker: str) -> tuple[Path, Path]:
    hold_path = Path(tmp) / "holdings.json"
    hold_path.write_text(
        json.dumps(
            {
                "transactions": [
                    {
                        "date": "2024-07-19",
                        "code": "510880",
                        "amount": 30000,
                        "note": marker,
                    },
                    {"date": "2024-07-19", "code": "511010", "amount": 70000, "note": marker + "-2"},
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    state_dir = Path(tmp) / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "refresh_status.json").write_text(
        json.dumps(
            {
                "last_run": {
                    "started_at": "2026-12-31T09:00:00",
                    "finished_at": "2026-12-31T09:01:00",
                    "ok": True,
                    "exit_code": 0,
                    "summary": {"ok": 2, "skipped": 2, "failed": 0, "timeout": 0},
                },
                "jobs": {
                    "valuation": {"status": "ok"},
                    "hithink_fund": {"status": "skipped"},
                },
                "private_note": marker + "-STATE",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return hold_path, state_dir


class TestLocalDashboardIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.marker = "PRIVATE_HOLDINGS_MARKER_SHOULD_NOT_BE_PUBLIC_9f3a"
        cls.hold_path, cls.state_dir = _write_fake_private(cls.tmp.name, cls.marker)
        cls.state_marker = cls.marker + "-STATE"
        cls.data = _dashboard_data()
        with mock.patch.dict(
            os.environ,
            {
                "FUND_INVESTMENT_HOLDINGS_FILE": str(cls.hold_path),
                "FUND_INVESTMENT_STATE_DIR": str(cls.state_dir),
            },
        ):
            cls.local_html = render_dashboard_html(
                cls.data,
                static_mode=False,
                model_dashboards={},
                holdings_path=cls.hold_path,
            )
            cls.static_html = render_dashboard_html(cls.data, static_mode=True, model_dashboards={})

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_local_and_static_contain_all_new_modules_and_legacy_sections(self) -> None:
        for label, html in (("local", self.local_html), ("static", self.static_html)):
            for new_label in NEW_LABELS:
                self.assertIn(new_label, html, f"{label}: {new_label}")
            for section_id in NEW_IDS:
                self.assertIn(f'id="{section_id}"', html, f"{label}: {section_id}")
            for legacy in LEGACY_LABELS:
                self.assertIn(legacy, html, f"{label}: {legacy}")
            self.assertIn('id="bottom-tab-nav"', html, label)
            for tab in TABS:
                self.assertIn(f'data-tab="{tab}"', html, f"{label}: {tab}")
            self.assertIn("仅保存在当前浏览器 localStorage", html)
            self.assertIn("不构成投资建议", html)

    def test_local_reads_real_private_holdings_but_static_never_does(self) -> None:
        local = self.local_html
        static = self.static_html
        self.assertIn("已读取本机私有持仓", local)
        self.assertIn("最近刷新 2026-12-31T09:01:00", local)
        # 本机私有文件路径/备注/私有状态附加字段不进入静态页
        for secret in (self.marker, self.state_marker, str(self.hold_path), str(self.state_dir)):
            self.assertNotIn(secret, static)
            self.assertNotIn(secret, local)
        static_section = re.search(
            r'<div class="weekly-wrap" id="weekly-review-wrap">.*?<section id="weekly-review".*?</section>',
            static,
            re.S,
        )
        self.assertIsNotNone(static_section)
        self.assertIn("尚未录入持仓", static_section.group(0))
        self.assertIn("仅当前浏览器、不上传", static_section.group(0))
        self.assertIn("本周该不该动", static_section.group(0))
        self.assertIn("公开静态演示", static)
        self.assertIn("不含任何个人持仓", static)

    def test_no_duplicate_ids_and_no_external_assets(self) -> None:
        for label, html in (("local", self.local_html), ("static", self.static_html)):
            ids = re.findall(r'\bid="([^"]+)"', html)
            dups = [k for k, v in Counter(ids).items() if v > 1]
            self.assertEqual(dups, [], f"{label} duplicate ids: {dups[:10]}")
            self.assertNotIn("<script src=", html, label)
            self.assertNotIn('rel="stylesheet"', html, label)
            self.assertNotIn("https://cdn", html, label)
            self.assertNotIn("@import url(", html, label)

    def test_integration_compat_css_for_dark_theme_and_mobile(self) -> None:
        for html in (self.local_html, self.static_html):
            for expected in (
                "body #weekly-review",
                "body .rbr#rebalance-rules",
                "body .dq-root",
                "body .statement-import.card",
                "body .lookthrough-section.card",
                "min-height: 44px",
                "overflow-wrap: anywhere",
                "prefers-color-scheme: dark",
            ):
                self.assertIn(expected, html)
        # 新模块各自移动端规则存在
        for marker in (
            "@media (max-width: 460px)",
            "@media (max-width:430px)",
            "@media (max-width: 520px)",
            "@media (max-width:720px)",
        ):
            self.assertIn(marker, self.static_html)
        self.assertIn("overflow-x: auto", self.static_html)

    def test_inline_scripts_pass_node_check(self) -> None:
        if not NODE:
            self.skipTest("node 不可用")
        for label, html in (("local", self.local_html), ("static", self.static_html)):
            scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
            with tempfile.TemporaryDirectory() as tmp:
                for idx, script in enumerate(scripts):
                    if not script.strip():
                        continue
                    path = Path(tmp) / f"{label}_{idx}.js"
                    path.write_text(script, encoding="utf-8")
                    proc = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, f"{label} #{idx}: {proc.stderr[:400]}")


class TestStaticPagesIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.marker = "PRIVATE_HOLDINGS_MARKER_SHOULD_NOT_BE_PUBLIC_9f3a"
        cls.hold_path, cls.state_dir = _write_fake_private(cls.tmp.name, cls.marker)
        cls.out = Path(cls.tmp.name) / "site"
        env = dict(os.environ)
        env["FUND_INVESTMENT_HOLDINGS_FILE"] = str(cls.hold_path)
        env["FUND_INVESTMENT_STATE_DIR"] = str(cls.state_dir)
        proc = subprocess.run(
            [sys.executable, "scripts/build_pages.py", "--out", str(cls.out)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            env=env,
        )
        if proc.returncode != 0:
            raise AssertionError(proc.stderr)
        cls.pages = {
            name: (cls.out / name).read_text(encoding="utf-8")
            for name in (
                "index.html",
                "dashboard.html",
                "forecast.html",
                "research.html",
                "rsi-research.html",
            )
        }

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_static_pages_contain_new_entries_and_preserved_sections(self) -> None:
        index = self.pages["index.html"]
        dashboard = self.pages["dashboard.html"]
        for label, html in (("index", index), ("dashboard", dashboard)):
            for entry in NEW_LABELS:
                self.assertIn(entry, html, f"{label}: {entry}")
            for legacy in ("指数估值与分红", "怎么用", "我的持仓"):
                self.assertIn(legacy, html, f"{label}: {legacy}")
        for section_id in NEW_IDS:
            self.assertIn(f'id="{section_id}"', dashboard, section_id)
        for tab in TABS:
            self.assertIn(f'data-tab="{tab}"', dashboard, tab)
        self.assertIn('id="bottom-tab-nav"', dashboard)
        self.assertIn("仅当前浏览器、不上传", dashboard)
        self.assertIn("公开静态演示", dashboard)
        self.assertIn("尚未录入持仓", dashboard)

    def test_static_build_does_not_leak_private_holdings_or_state(self) -> None:
        for name, html in self.pages.items():
            for secret in (
                self.marker,
                self.marker + "-STATE",
                str(self.hold_path),
                str(self.state_dir),
                "/home/pengys",
            ):
                self.assertFalse(secret in html, f"{name}: leaked {secret[:40]}")
            self.assertFalse(str(self.hold_path.parent) in html, f"{name}: leaked private dir path")

    def test_static_pages_no_external_assets_and_no_duplicate_ids(self) -> None:
        for name, html in self.pages.items():
            self.assertNotIn("<script src=", html, name)
            self.assertNotIn('rel="stylesheet"', html, name)
            self.assertNotIn("@import url(", html, name)
            self.assertNotIn("https://cdn", html, name)
            ids = re.findall(r'\bid="([^"]+)"', html)
            self.assertEqual([k for k, v in Counter(ids).items() if v > 1], [], name)

    def test_built_site_has_no_personal_paths_or_keys(self) -> None:
        for name, text in self.pages.items():
            self.assertNotIn("/home/", text, name)
            self.assertNotIn("HITHINK_FINANCE_API_KEY", text, name)
            self.assertNotRegex(text, r"sk-[A-Za-z0-9]{16,}", name)
            self.assertNotRegex(text, r"api_key\s*[:=]\s*['\"][A-Za-z0-9]{12,}", name)

    def test_static_index_and_dashboard_scripts_pass_node_check(self) -> None:
        if not NODE:
            self.skipTest("node 不可用")
        for name in ("index.html", "dashboard.html"):
            scripts = re.findall(r"<script[^>]*>(.*?)</script>", self.pages[name], re.S)
            with tempfile.TemporaryDirectory() as tmp:
                for idx, script in enumerate(scripts):
                    if not script.strip():
                        continue
                    path = Path(tmp) / f"{name}_{idx}.js"
                    path.write_text(script, encoding="utf-8")
                    proc = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, f"{name} #{idx}: {proc.stderr[:400]}")


class TestIntegrationApi(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.hold_path, self.state_dir = _write_fake_private(self.tmp.name, "API_PRIVATE_MARKER")
        self.server = create_dashboard_server(
            load_portfolio(PORTFOLIO),
            load_nav_csv(NAV),
            "127.0.0.1",
            0,
            holdings_path=self.hold_path,
        )
        host, port = self.server.server_address[:2]
        self.base_url = f"http://{host}:{port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "FUND_INVESTMENT_HOLDINGS_FILE": str(self.hold_path),
                "FUND_INVESTMENT_STATE_DIR": str(self.state_dir),
            },
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def request(self, method: str, path: str, body: dict | None = None):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.base_url + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8")
                ctype = resp.headers.get("Content-Type", "")
                if "json" in ctype:
                    return resp.status, json.loads(raw)
                return resp.status, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, raw

    def test_new_json_endpoints(self) -> None:
        status, quality = self.request("GET", "/api/quality")
        self.assertEqual(status, 200)
        self.assertIn("overall", quality)
        self.assertIn("score", quality["overall"])
        self.assertIn("datasets", quality)
        self.assertGreater(len(quality["datasets"]), 0)

        status, review = self.request("GET", "/api/weekly-review")
        self.assertEqual(status, 200)
        self.assertIn("summary", review)
        self.assertEqual(review["holdings_status"]["status"], "ok")
        self.assertEqual(review["holdings_status"]["position_count"], 2)

        status, rules = self.request("GET", "/api/rebalance-rules?model_id=10a&new_cash=1000")
        self.assertEqual(status, 200)
        self.assertIn("summary", rules)
        self.assertIn("actions", rules)
        self.assertTrue(rules["holdings_status"]["has_holdings"])
        self.assertIn("backtest", rules)
        self.assertIn("strategies", rules["backtest"])
        self.assertTrue(rules["actions"])

        status, bad = self.request("GET", "/api/rebalance-rules?new_cash=-1")
        self.assertEqual(status, 400)
        self.assertIn("error", bad)

    def test_import_preview_endpoint_and_existing_api_compat(self) -> None:
        sample = (
            "确认日期,基金代码,基金名称,业务类型,确认金额,确认份额,确认净值,手续费,交易状态\n"
            "2026-01-05,510880,红利ETF,买入,1000.00,400.00,2.5000,1.00,已确认\n"
        )
        status, preview = self.request("POST", "/api/import-preview", {"text": sample})
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["source"], "generic")
        self.assertEqual(len(preview["transactions"]), 1)
        self.assertEqual(preview["transactions"][0]["code"], "510880")
        self.assertTrue(preview["holdings_transactions"])
        self.assertIn("privacy", preview)
        self.assertNotIn("raw", preview["transactions"][0])
        # 导入预览不写私有文件
        self.assertEqual(json.loads(self.hold_path.read_text(encoding="utf-8"))["transactions"][0]["code"], "510880")

        status, bad = self.request("POST", "/api/import-preview", {"text": ""})
        self.assertEqual(status, 400)
        self.assertIn("error", bad)

        # 既有 /api/holdings 与 /api/dashboard 兼容；POST /api/dashboard 仍 405
        status, holdings = self.request("GET", "/api/holdings")
        self.assertEqual(status, 200)
        self.assertEqual(len(holdings["transactions"]), 2)
        status, dash = self.request("GET", "/api/dashboard?risk_free_rate=0.02&cash=0")
        self.assertEqual(status, 200)
        self.assertIn("portfolio", dash)
        status, _ = self.request("POST", "/api/dashboard", {})
        self.assertEqual(status, 405)

    def test_dashboard_page_has_local_modules_and_no_private_note(self) -> None:
        status, html = self.request("GET", "/")
        self.assertEqual(status, 200)
        for label in NEW_LABELS:
            self.assertIn(label, html)
        for section_id in NEW_IDS:
            self.assertIn(f'id="{section_id}"', html)
        self.assertIn("已读取本机私有持仓", html)
        self.assertIn("最近刷新 2026-12-31T09:01:00", html)
        self.assertNotIn("API_PRIVATE_MARKER", html)


class TestRealDataAndPrivacyGrep(unittest.TestCase):
    def test_real_quality_report_keeps_real_warn(self) -> None:
        report = json.loads((ROOT / "data" / "data_quality_report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["overall"]["status"], "warn")
        self.assertGreaterEqual(report["overall"]["score"], 90)
        self.assertTrue(report["alerts"])
        self.assertTrue(any(a.get("severity") == "warn" for a in report["alerts"]))

    def test_real_lookthrough_and_rules_data_present(self) -> None:
        overlap = json.loads((ROOT / "data" / "fund_overlap.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(overlap.get("available_count", 0), 10)
        self.assertGreaterEqual(overlap.get("unavailable_count", 0), 1)
        self.assertTrue(overlap.get("matrix"))
        rules = json.loads((ROOT / "data" / "rebalance_rules.json").read_text(encoding="utf-8"))
        self.assertIn("bands", rules)
        self.assertIn("new_cash_policy", rules)

if __name__ == "__main__":
    unittest.main()
