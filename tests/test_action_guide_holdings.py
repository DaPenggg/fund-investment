"""Item 23/24 测试：3 步行动指南（推荐/金额）与本机私有持仓（录入/评估/API/隐私）。"""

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
from pathlib import Path

from fund_portfolio.action_guide import (
    ACTION_GUIDE_LOGIC_JS,
    HORIZON_OPTIONS,
    DRAWDOWN_OPTIONS,
    BUY_MAP,
    allocate_amounts,
    recommend_model,
    render_action_guide_section,
)
from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.holdings import (
    DEFAULT_MODEL_ID,
    KNOWN_FUNDS,
    evaluate_holdings,
    load_holdings,
    load_nav_catalog,
    normalize_transaction,
    resolve_storage_path,
    save_holdings,
    transactions_from_csv_text,
    transactions_from_json_text,
    transactions_to_csv_text,
)
from fund_portfolio.holdings_ui import HOLDINGS_LOGIC_JS, render_holdings_section_html
from fund_portfolio.model_portfolios import load_model_library
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.web import build_dashboard_data, create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"
NODE = shutil.which("node")


def _dashboard_data():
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


class TestActionGuideLogic(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.models = load_model_library()["models"]

    def test_recommendation_rules(self) -> None:
        self.assertIn("1-3年", HORIZON_OPTIONS)
        self.assertIn("30%+", DRAWDOWN_OPTIONS)
        self.assertEqual(recommend_model(self.models, "1-3年", "5%"), "6a")
        self.assertEqual(recommend_model(self.models, "1-3年", "10%"), "6a")
        self.assertEqual(recommend_model(self.models, "3-5年", "15-25%"), "10a")
        self.assertEqual(recommend_model(self.models, "5年以上", "30%+"), "10d")
        self.assertIn(recommend_model(self.models, "5年以上", "15-25%"), ("10a", "10c", "10d"))

    def test_buy_mapping_and_allocation(self) -> None:
        self.assertEqual(BUY_MAP["红利指数"][0], "021550.OF")
        self.assertEqual(BUY_MAP["红利低波"][0], "021550.OF")
        payload = {"buy": [{"key": "红利指数", "code": "021550.OF", "name": "博时红利低波100 A", "weight": 0.25, "note": "x"},
                           {"key": "货币指数", "code": "511880", "name": "货币", "weight": 0.10, "note": "y"}]}
        rows = allocate_amounts(payload, 100000, 6)
        self.assertAlmostEqual(rows[0]["total"], 25000.0, places=2)
        self.assertAlmostEqual(rows[0]["monthly"], 25000.0 / 6, places=2)
        self.assertAlmostEqual(rows[1]["total"], 10000.0, places=2)

    def test_action_guide_html_and_script(self) -> None:
        html = render_action_guide_section(self.models)
        for expected in (
            'id="action-guide-section"',
            "怎么用 / 我现在该做什么",
            "3 步开始",
            "第 1 步 · 选模型",
            "第 2 步 · 现在该买什么、怎么买",
            "第 3 步 · 每月怎么跟",
            "用钱年限",
            "能接受最大回撤",
            "1-3年",
            "5年以上",
            "5%",
            "15-25%",
            "30%+",
            "推荐",
            "目标档位（非承诺）",
            "当前估值 10 年中位",
            "P(≥目标档位)",
            "最大回撤 p50",
            "查看该模型",
            "当前估值行动卡",
            "上证红利 84%",
            "中证红利 76%",
            "红利低波 73%",
            "高估",
            "不追高",
            "分批",
            "创业板指",
            "9%",
            "低估",
            "10a 条件卫星已触发 10%",
            "科创50",
            "44%",
            "条件仓 0",
            "转入货币",
            "纳指100",
            "47%",
            "标普500",
            "52%",
            "不纳入机械估值均值回归",
            "黄金",
            "518880",
            "5%",
            "债券",
            "货币",
            "压舱石",
            "计划投入金额",
            "拟分批月数",
            "6",
            "021550.OF",
            "博时红利低波100 A",
            "25,000.00",
            "4,166.67",
            "复制清单",
            "打印清单",
            "选模型",
            "分批买入",
            "每月看估值 / 权重",
            "偏离触发再平衡",
            "记录建议自动评分进化",
            "不会自动下单",
            "手动执行",
            "不构成投资建议",
            "怎么读",
            "结论",
        ):
            self.assertIn(expected, html, expected)
        self.assertNotIn("<script src=", html)
        if NODE:
            with tempfile.TemporaryDirectory() as tmp:
                for idx, script in enumerate(re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)):
                    path = Path(tmp) / f"guide_{idx}.js"
                    path.write_text(script, encoding="utf-8")
                    proc = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, proc.stderr[:300])

    def test_action_guide_js_logic_via_node(self) -> None:
        if not NODE:
            self.skipTest("node 不可用")
        models = load_model_library()["models"]
        data = {m["id"]: {"id": m["id"]} for m in models}
        script = (
            "var DATA = " + json.dumps({"models": data}, ensure_ascii=False) + ";\n"
            + ACTION_GUIDE_LOGIC_JS
            + "\nconsole.log(JSON.stringify({"
            + "a: guideRecommendModel(DATA.models, '1-3年', '5%'),"
            + "b: guideRecommendModel(DATA.models, '3-5年', '15-25%'),"
            + "c: guideRecommendModel(DATA.models, '5年以上', '30%+'),"
            + "rows: guideAllocateRows({buy:[{code:'021550.OF',name:'x',weight:0.25,note:''}]}, 100000, 6)"
            + "}));"
        )
        proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["a"], "6a")
        self.assertEqual(out["b"], "10a")
        self.assertEqual(out["c"], "10d")
        self.assertAlmostEqual(out["rows"][0]["total"], 25000.0, places=2)
        self.assertAlmostEqual(out["rows"][0]["monthly"], 25000.0 / 6, places=2)


class TestHoldingsCalculations(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.models = load_model_library()["models"]
        cls.catalog = load_nav_catalog()

    def test_nav_catalog_has_required_funds_and_021550(self) -> None:
        required = (
            "021550.OF", "510880", "512890", "515080", "159915", "588000", "588080", "588090",
            "513100", "513300", "159941", "513500", "511010", "511260", "511360", "511220",
            "511880", "511990", "511660", "518880",
        )
        for code in required:
            self.assertIn(code, self.catalog, code)
            self.assertGreater(self.catalog[code]["nav"], 0)
            self.assertTrue(self.catalog[code]["date"])
        self.assertEqual(self.catalog["021550.OF"]["date"], "2026-12-31")

    def test_normalize_transaction_amount_and_shares(self) -> None:
        tx = normalize_transaction(
            {"date": "2026-12-15", "code": "021550.OF", "amount": 10000, "nav": 1.0, "fee_rate": 0.1},
            self.catalog,
        )
        self.assertAlmostEqual(tx["shares"], 10000.0, places=4)
        self.assertAlmostEqual(tx["fee"], 10.0, places=2)
        self.assertAlmostEqual(tx["cost"], 10010.0, places=2)
        self.assertAlmostEqual(tx["nav"], 1.0, places=4)
        # 留空 nav 自动用最新公开净值
        tx2 = normalize_transaction(
            {"date": "2026-12-15", "code": "021550.OF", "amount": 10000, "fee_rate": 0},
            self.catalog,
        )
        self.assertAlmostEqual(tx2["nav"], self.catalog["021550.OF"]["nav"], places=4)
        self.assertAlmostEqual(tx2["shares"], 10000 / self.catalog["021550.OF"]["nav"], places=3)
        self.assertEqual(tx2["nav_date"], "2026-12-31")
        # 直接填份额
        tx3 = normalize_transaction(
            {"date": "2026-12-15", "code": "511010", "shares": 10, "nav": 140.0, "fee_rate": 0.01},
            self.catalog,
        )
        self.assertAlmostEqual(tx3["shares"], 10.0, places=4)
        self.assertAlmostEqual(tx3["amount"], 1400.0, places=2)
        self.assertAlmostEqual(tx3["cost"], 1400.14, places=2)

    def test_normalize_transaction_missing_nav_warning(self) -> None:
        tx = normalize_transaction(
            {"date": "2026-12-15", "code": "999999", "amount": 1000, "fee_rate": 0}, self.catalog
        )
        self.assertIsNone(tx["nav"])
        self.assertTrue(tx["warnings"])
        self.assertTrue(any("缺少该基金最新净值" in w for w in tx["warnings"]))

    def test_evaluate_cost_market_value_and_buckets(self) -> None:
        tx1 = {"id": "t1", "date": "2026-12-15", "code": "021550.OF", "name": "博时红利低波100 A",
               "amount": 10000, "shares": 10000, "nav": 1.0, "nav_date": "2026-12-15",
               "fee_rate": 0.1, "note": ""}
        tx2 = {"id": "t2", "date": "2026-12-16", "code": "510880", "name": "红利ETF华泰柏瑞",
               "amount": 5000, "nav": 3.5143, "nav_date": "2026-12-31", "fee_rate": 0, "note": ""}
        ev = evaluate_holdings([tx1, tx2], model_id="10a", models=self.models, nav_catalog=self.catalog)
        self.assertEqual(len(ev["positions"]), 2)
        pos = {p["code"]: p for p in ev["positions"]}
        # 021550: shares 10000 * latest 1.1467 = 11467; cost 10010
        self.assertAlmostEqual(pos["021550.OF"]["market_value"], 11467.0, places=2)
        self.assertAlmostEqual(pos["021550.OF"]["cost"], 10010.0, places=2)
        self.assertAlmostEqual(pos["021550.OF"]["pnl"], 1457.0, places=2)
        # 红利桶合并两只基金
        red = next(b for b in ev["buckets"] if b["bucket"] == "红利")
        self.assertAlmostEqual(red["current_value"], round(11467.0 + round(5000 / 3.5143, 6) * 3.5143, 2), places=1)
        self.assertAlmostEqual(red["target_weight"], 0.25, places=4)
        self.assertEqual(red["action"], "sell")
        self.assertLess(red["diff"], 0)
        self.assertLess(red["raw_diff"], 0)
        self.assertAlmostEqual(red["diff"], red["raw_diff"], places=2)
        # 10a 条件卫星：创业板触发 10%，科创50 0% 转入货币 => 货币 10%
        targets = ev["model"]["targets"]
        self.assertAlmostEqual(targets["创业板指"], 0.10, places=4)
        self.assertNotIn("科创50", targets)
        self.assertAlmostEqual(targets["货币"], 0.10, places=4)
        self.assertTrue(any("创业板指" in c and "已触发" in c for c in ev["conditions"]))
        self.assertTrue(any("科创50" in c and "未触发" in c for c in ev["conditions"]))

    def test_minimum_threshold_hold_and_added_cash(self) -> None:
        # 6a 目标：红利 30% / 债券 60% / 货币 10%；按最新净值构造接近目标的持仓 → 全部不动
        def tx(code, shares, nav):
            return {"id": code, "date": "2026-12-15", "code": code, "name": code,
                    "shares": shares, "nav": nav, "fee_rate": 0, "note": ""}
        red_nav = self.catalog["021550.OF"]["nav"]
        bond_nav = self.catalog["511010"]["nav"]
        money_nav = self.catalog["511880"]["nav"]
        balanced = [
            tx("021550.OF", 30000.0 / red_nav, red_nav),
            tx("511010", 60000.0 / bond_nav, bond_nav),
            tx("511880", 10000.0 / money_nav, money_nav),
        ]
        ev_bal = evaluate_holdings(balanced, model_id="6a", models=self.models, nav_catalog=self.catalog,
                                   min_deviation=0.01, min_amount=100)
        for bucket in ev_bal["buckets"]:
            self.assertEqual(bucket["action"], "hold", bucket["bucket"])
            self.assertEqual(bucket["diff"], 0.0)
        # 单只持仓大偏离，但最小金额阈值设很大 → 金额 <100 万仍不动
        tx_small = tx("021550.OF", 1000, 1.0)
        ev_amount = evaluate_holdings([tx_small], model_id="10a", models=self.models, nav_catalog=self.catalog,
                                      min_deviation=0.01, min_amount=1_000_000)
        for bucket in ev_amount["buckets"]:
            self.assertEqual(bucket["action"], "hold", bucket["bucket"])
        # 追加资金：关闭阈值后目标差额合计 = 追加资金（资金守恒）
        ev_cash = evaluate_holdings(balanced, model_id="6a", models=self.models, nav_catalog=self.catalog,
                                    added_cash=10000, min_deviation=0, min_amount=0)
        self.assertAlmostEqual(
            ev_cash["summary"]["total_value"],
            round(ev_cash["summary"]["total_market_value"] + 10000, 2),
            places=2,
        )
        total_diff = sum(b["diff"] for b in ev_cash["buckets"])
        self.assertAlmostEqual(total_diff, 10000.0, delta=1.0)

    def test_csv_json_roundtrip_and_errors(self) -> None:
        tx = normalize_transaction(
            {"date": "2026-12-15", "code": "021550.OF", "amount": 1000, "fee_rate": 0.1}, self.catalog
        )
        csv_text = transactions_to_csv_text([tx])
        parsed_csv = transactions_from_csv_text(csv_text)
        self.assertEqual(len(parsed_csv), 1)
        self.assertEqual(parsed_csv[0]["code"], "021550.OF")
        json_text = json.dumps({"transactions": [tx]}, ensure_ascii=False)
        self.assertEqual(len(transactions_from_json_text(json_text)), 1)
        with self.assertRaises(ValueError):
            transactions_from_json_text("not-json")

    def test_storage_roundtrip_tempfile_and_privacy_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private" / "holdings.json"
            self.assertEqual(resolve_storage_path(path), path)
            saved = save_holdings(
                [{"date": "2026-12-15", "code": "021550.OF", "amount": 1000, "fee_rate": 0.1}],
                path,
            )
            self.assertEqual(len(saved), 1)
            loaded = load_holdings(path)
            self.assertEqual(len(loaded["transactions"]), 1)
            self.assertEqual(loaded["transactions"][0]["code"], "021550.OF")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            # 默认路径在用户 home，不在仓库工作区
            default_path = resolve_storage_path(None)
            self.assertIn("holdings.json", str(default_path))
            self.assertNotIn(str(ROOT), str(default_path))


class TestHoldingsApi(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.holdings_file = Path(self.tmp.name) / "holdings.json"
        self.server = create_dashboard_server(
            load_portfolio(PORTFOLIO),
            load_nav_csv(NAV),
            "127.0.0.1",
            0,
            holdings_path=self.holdings_file,
        )
        host, port = self.server.server_address[:2]
        self.base_url = f"http://{host}:{port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()

    def tearDown(self) -> None:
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
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_holdings_put_get_roundtrip_temp_file(self) -> None:
        status, payload = self.request("GET", "/api/holdings")
        self.assertEqual(status, 200)
        self.assertEqual(payload["transactions"], [])
        self.assertEqual(payload["storage"]["path"], str(self.holdings_file))
        self.assertFalse(self.holdings_file.exists())
        status, saved = self.request("PUT", "/api/holdings", {
            "transactions": [
                {"date": "2026-12-15", "code": "021550.OF", "amount": 10000, "fee_rate": 0.1, "note": "test"}
            ]
        })
        self.assertEqual(status, 200)
        self.assertEqual(len(saved["transactions"]), 1)
        self.assertAlmostEqual(saved["transactions"][0]["cost"], 10010.0, places=2)
        self.assertTrue(self.holdings_file.exists())
        status, fetched = self.request("GET", "/api/holdings")
        self.assertEqual(status, 200)
        self.assertEqual(len(fetched["transactions"]), 1)
        self.assertEqual(fetched["transactions"][0]["note"], "test")
        # 清空
        status, cleared = self.request("PUT", "/api/holdings", {"transactions": []})
        self.assertEqual(status, 200)
        self.assertEqual(cleared["transactions"], [])

    def test_holdings_api_errors_and_method(self) -> None:
        status, payload = self.request("PUT", "/api/holdings", {"bad": "shape"})
        self.assertEqual(status, 400)
        self.assertIn("error", payload)
        status, payload = self.request("PUT", "/api/other", {"transactions": []})
        self.assertEqual(status, 405)
        self.assertIn("error", payload)
        # 原有 POST 方法仍保持 405 JSON
        req = urllib.request.Request(self.base_url + "/api/dashboard", data=b"", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 405)
        ctx.exception.close()


class TestDashboardActionAndHoldingsUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = _dashboard_data()
        cls.local_html = render_dashboard_html(cls.data, static_mode=False, model_dashboards={})
        cls.static_html = render_dashboard_html(cls.data, static_mode=True, model_dashboards={})

    def test_local_dashboard_has_action_guide_and_holdings_ui(self) -> None:
        html = self.local_html
        for expected in (
            'id="action-guide-section"',
            "怎么用 / 我现在该做什么",
            "第 1 步 · 选模型",
            "第 2 步 · 现在该买什么、怎么买",
            "第 3 步 · 每月怎么跟",
            "当前估值行动卡",
            "上证红利 84%",
            "10a 条件卫星已触发 10%",
            "021550.OF",
            "博时红利低波100 A",
            "25,000.00",
            "4,166.67",
            "复制清单",
            "打印清单",
            "不会自动下单",
            'data-guide-holdings-link',
            'id="my-holdings-section"',
            "我的持仓：录入、评估与再平衡建议",
            "个人持仓只保存在本机 / 当前浏览器",
            "仅本机 127.0.0.1",
            "FUND_INVESTMENT_HOLDINGS_FILE",
            "保存买入记录",
            "持仓明细",
            "评估与再平衡建议",
            "追加资金",
            "偏离 &lt; 1% 或金额 &lt; 100 元",
            "导出 JSON",
            "导出 CSV",
            "导入 JSON/CSV",
            "复制持仓摘要",
            "不会自动交易",
            "T+1",
            "0.20%",
            "QDII",
            "黄金",
            "怎么读",
        ):
            self.assertIn(expected, html, expected)
        self.assertEqual(html.count('id="holding-fund-list"'), 1)
        for code, name in KNOWN_FUNDS:
            self.assertIn(f'value="{code}"', html)
        self.assertIn('id="holdings-model"', html)
        # 空状态：不包含任何用户真实持仓（测试使用空状态，不读取真实用户文件）
        self.assertNotIn('<tr data-tx-id="tx', html)
        self.assertNotIn("<script src=", html)

    def test_static_dashboard_uses_localstorage_and_no_real_holdings(self) -> None:
        html = self.static_html
        self.assertIn("仅保存在当前浏览器 localStorage", html)
        self.assertIn("不上传 GitHub Pages", html)
        self.assertIn("localStorage", html)
        self.assertIn('id="my-holdings-section"', html)
        self.assertIn('id="action-guide-section"', html)

    def test_inline_scripts_node_check(self) -> None:
        if not NODE:
            self.skipTest("node 不可用")
        for label, html in (("local", self.local_html), ("static", self.static_html)):
            with tempfile.TemporaryDirectory() as tmp:
                for idx, script in enumerate(re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)):
                    if not script.strip():
                        continue
                    path = Path(tmp) / f"{label}_{idx}.js"
                    path.write_text(script, encoding="utf-8")
                    proc = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, f"{label} #{idx}: {proc.stderr[:300]}")

    def test_holdings_js_logic_via_node(self) -> None:
        if not NODE:
            self.skipTest("node 不可用")
        models = load_model_library()["models"]
        model_payload = {}
        for m in models:
            sub = m.get("effective_sub_allocation") or m.get("sub_allocation") or {}
            alias = {"红利指数": "红利", "红利低波": "红利", "债券指数": "债券", "货币指数": "货币", "黄金指数": "黄金"}
            targets = {}
            for k, v in sub.items():
                if float(v) > 0:
                    bucket = alias.get(k, k)
                    targets[bucket] = targets.get(bucket, 0.0) + float(v)
            model_payload[m["id"]] = {"id": m["id"], "name": m["name"], "target": m["target_annual_return"], "targets": targets, "conditions": []}
        catalog = load_nav_catalog()
        data = {"models": model_payload, "navCatalog": catalog, "knownFunds": dict(KNOWN_FUNDS), "codeBucket": {}}
        script = (
            "var DATA = " + json.dumps(data, ensure_ascii=False) + ";\n"
            + HOLDINGS_LOGIC_JS
            + "\nvar ev = hEvaluate([{date:'2026-12-15',code:'021550.OF',amount:10000,shares:10000,nav:1.0,fee_rate:0.1}], '6a', DATA.models, DATA.navCatalog, 0, 0.01, 100);"
            + "console.log(JSON.stringify({cost: ev.summary.total_cost, value: ev.summary.total_market_value, buckets: ev.buckets.length, tk: hToCSV(ev.transactions).indexOf('021550.OF') >= 0}));"
        )
        proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertAlmostEqual(out["cost"], 10010.0, places=2)
        self.assertAlmostEqual(out["value"], 11467.0, places=2)
        self.assertGreater(out["buckets"], 0)
        self.assertTrue(out["tk"])

    def test_static_build_does_not_embed_real_holdings_file(self) -> None:
        marker = "PRIVATE_HOLDINGS_MARKER_SHOULD_NOT_BE_PUBLIC_9f3a"
        with tempfile.TemporaryDirectory() as tmp:
            hold_path = Path(tmp) / "holdings.json"
            hold_path.write_text(
                json.dumps({"transactions": [{"date": "2026-12-15", "code": "021550.OF", "amount": 1234, "note": marker}]}),
                encoding="utf-8",
            )
            out = Path(tmp) / "site"
            env = dict(os.environ)
            env["FUND_INVESTMENT_HOLDINGS_FILE"] = str(hold_path)
            proc = subprocess.run(
                [sys.executable, "scripts/build_pages.py", "--out", str(out)],
                cwd=ROOT, text=True, capture_output=True, env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for page_name in ("index.html", "dashboard.html", "forecast.html", "research.html", "rsi-research.html"):
                text = (out / page_name).read_text(encoding="utf-8")
                self.assertNotIn(marker, text, page_name)
                self.assertNotIn(str(hold_path), text, page_name)
            index = (out / "index.html").read_text(encoding="utf-8")
            dashboard = (out / "dashboard.html").read_text(encoding="utf-8")
            self.assertIn("怎么用 / 我现在该做什么", index)
            self.assertIn('href="dashboard.html#holdings"', index)
            self.assertIn("我的持仓：录入、评估与再平衡建议", dashboard)
            self.assertIn("仅保存在当前浏览器 localStorage", dashboard)
            self.assertNotIn("/home/pengys", dashboard)
            self.assertNotIn("PRIVATE_HOLDINGS", index)


if __name__ == "__main__":
    unittest.main()
