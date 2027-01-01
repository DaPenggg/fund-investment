"""Item 28 测试：对账单导入、净持仓重建、转换持仓记录、去重、隐私与 HTML/JS。

所有 fixtures 均为「测试用合成样例」，不是真实个人对账单；不对接真实账户/网络。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fund_portfolio.holdings import (
    normalize_transaction,
    normalize_transactions,
    resolve_storage_path,
)
from fund_portfolio.statement_import import (
    HOLDINGS_LS_KEY,
    IMPORT_LOGIC_JS,
    IMPORT_UI_JS,
    STATEMENT_HOLDINGS_NOTE,
    build_net_positions,
    detect_statement_source,
    find_duplicate_imports,
    merge_import_transactions,
    parse_statement_text,
    preview_statement_import,
    render_import_section_html,
    to_holdings_transactions,
)

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

# 测试用合成样例：支付宝格式（GBK 可编码；非真实对账单）
SYNTHETIC_ALIPAY = """支付宝（中国）网络技术有限公司 基金交易对账单
账户：测试用户（测试用合成样例，非真实对账单）
说明：本文件为测试用合成样例
确认日期,基金代码,基金名称,业务类型,确认金额,确认份额,确认净值,手续费,交易状态,持有收益,累计收益
2026-01-05,021550.OF,博时中证红利低波动100ETF联接A,买入,"￥1,000.00","1,000.00",1.0000,0.00,确认成功,12.34,56.78
2026/02/05,021550,博时中证红利低波动100ETF联接A,定投,"￥600.00","500.00",1.2000,0.00,确认成功,12.34,56.78
2026-03-05 15:00:00,021550.OF,博时中证红利低波动100ETF联接A,赎回,"￥550.00","500.00",1.1000,5.00,确认成功,0,0
2026年3月10日,021550.OF,博时中证红利低波动100ETF联接A,现金分红,"￥50.00",,,0.00,确认成功,0,0
2026-04-10,021550.OF,博时中证红利低波动100ETF联接A,红利再投资,"￥40.00","40.00",1.0000,0,确认成功,0,0
2026-04-11,510880,红利ETF华泰柏瑞,买入,"￥300.00","100.00",3.0000,0,确认成功,0,0
2026-04-12,510880,红利ETF华泰柏瑞,赎回,"￥320.00","100.00",3.2000,1.00,确认成功,0,0
2026-04-13,513500,标普500ETF博时,买入,"￥400.00","100.00",4.0000,0,确认成功,0,0
2026-04-14,513500,标普500ETF博时,赎回,"￥600.00","150.00",4.0000,0,确认成功,0,0
2026-04-15,159915,创业板ETF易方达,赎回,"￥100.00","10.00",10.0000,0,确认成功,0,0
2026-04-16,510880,红利ETF华泰柏瑞,转换转出,"￥100.00","30.00",3.2000,0,确认成功,0,0
2026-04-17,588000,科创50ETF华夏,拆分,"￥0.00","100.00",1.0000,0,确认成功,0,0
2026-04-18,513100,纳指ETF国泰,买入,"￥100.00","10.00",10.0000,0,确认失败,0,0
合计,,,,,,,,
"""

# 测试用合成样例：天天基金格式（含拼音列与 20260205 日期；非真实对账单）
SYNTHETIC_EASTMONEY = """天天基金网 交易记录导出（测试用合成样例）
基金代码,基金名称,拼音,业务类型,交易日期,确认份额,确认金额,确认净值,手续费,交易状态
513100,纳指ETF国泰,nsETF,定投,20260205,10.000000,100.00,10.0000,0.00,确认成功
513100,纳指ETF国泰,nsETF,赎回,2026/02/10,5.000000,55.00,11.0000,0.50,确认成功
513100,纳指ETF国泰,nsETF,现金分红,2026-02-15,,5.50,,0.00,确认成功
"""


class TestStatementSourceDetection(unittest.TestCase):
    def test_sources(self) -> None:
        self.assertEqual(detect_statement_source(SYNTHETIC_ALIPAY), "alipay")
        self.assertEqual(detect_statement_source(SYNTHETIC_EASTMONEY), "eastmoney")
        generic = "date,code,name,action,amount,shares,nav\n2026-01-01,510880,红利ETF,买入,100,50,2\n"
        self.assertEqual(detect_statement_source(generic), "generic")
        self.assertEqual(detect_statement_source("这是一段没有表头的随机文本"), "unknown")
        self.assertEqual(detect_statement_source(SYNTHETIC_ALIPAY.encode("gbk")), "alipay")


class TestStatementParsing(unittest.TestCase):
    def test_alipay_gbk_bytes_and_fields(self) -> None:
        res = parse_statement_text(SYNTHETIC_ALIPAY.encode("gbk"))
        self.assertEqual(res["source"], "alipay")
        self.assertIn(res["encoding"], ("gb18030", "gbk"))
        self.assertEqual(res["detected_columns"]["date"], "确认日期")
        self.assertEqual(res["detected_columns"]["code"], "基金代码")
        self.assertEqual(res["detected_columns"]["amount"], "确认金额")
        self.assertEqual(len(res["transactions"]), 12)  # 13 行数据，其中 1 行确认失败被跳过
        by_status = [w for w in res["warnings"] if "确认失败" in w["reason"]]
        self.assertEqual(len(by_status), 1)
        self.assertEqual(by_status[0]["row"], 17)  # 含说明行的文件行号
        self.assertGreaterEqual(res["skipped_count"], 2)  # 失败行 + 合计汇总行

        txs = res["transactions"]
        # 金额 ¥/千分位、代码归一、日期多格式
        self.assertEqual(txs[0]["date"], "2026-01-05")
        self.assertEqual(txs[0]["code"], "021550.OF")
        self.assertEqual(txs[0]["action"], "buy")
        self.assertAlmostEqual(txs[0]["amount"], 1000.0, places=2)
        self.assertAlmostEqual(txs[0]["shares"], 1000.0, places=6)
        self.assertAlmostEqual(txs[0]["nav"], 1.0, places=6)
        self.assertEqual(txs[1]["date"], "2026-02-05")
        self.assertEqual(txs[1]["code"], "021550.OF")  # 021550 归一为 021550.OF
        self.assertEqual(txs[1]["action"], "buy")  # 定投 -> buy
        self.assertEqual(txs[2]["date"], "2026-03-05")
        self.assertEqual(txs[2]["action"], "sell")
        self.assertEqual(txs[3]["date"], "2026-03-10")
        self.assertEqual(txs[3]["action"], "dividend")
        self.assertEqual(txs[3]["dividend_type"], "cash")
        self.assertEqual(txs[4]["action"], "dividend")
        self.assertEqual(txs[4]["dividend_type"], "reinvest")
        self.assertEqual(txs[5]["action"], "buy")
        self.assertEqual(txs[6]["action"], "sell")
        self.assertEqual(txs[10]["action"], "convert")
        self.assertEqual(txs[11]["action"], "other")
        self.assertIn("确认成功", txs[0]["raw_status"])
        self.assertIn("_line", txs[0]["raw"])
        self.assertEqual(txs[0]["raw"]["基金代码"], "021550.OF")

    def test_encoding_hint_and_bom_str(self) -> None:
        res = parse_statement_text(SYNTHETIC_ALIPAY.encode("gbk"), encoding_hint="gbk")
        self.assertEqual(res["encoding"], "gbk")
        self.assertEqual(res["source"], "alipay")
        res2 = parse_statement_text("\ufeff" + SYNTHETIC_EASTMONEY)
        self.assertEqual(res2["transactions"][0]["date"], "2026-02-05")
        self.assertEqual(res2["detected_columns"]["name"], "基金名称")

    def test_eastmoney_parse_and_dates(self) -> None:
        res = parse_statement_text(SYNTHETIC_EASTMONEY)
        self.assertEqual(res["source"], "eastmoney")
        self.assertEqual(len(res["transactions"]), 3)
        txs = res["transactions"]
        self.assertEqual(txs[0]["date"], "2026-02-05")
        self.assertEqual(txs[0]["action"], "buy")
        self.assertEqual(txs[1]["date"], "2026-02-10")
        self.assertEqual(txs[1]["action"], "sell")
        self.assertAlmostEqual(txs[1]["fee"], 0.5, places=2)
        self.assertEqual(txs[2]["action"], "dividend")
        self.assertEqual(txs[2]["dividend_type"], "cash")
        self.assertAlmostEqual(txs[2]["amount"], 5.5, places=2)
        self.assertEqual(res["detected_columns"]["code"], "基金代码")

    def test_generic_tsv_and_unknown(self) -> None:
        tsv = (
            "交易日期\t基金代码\t基金名称\t业务类型\t成交金额\t成交份额\t单位净值\t手续费\t交易状态\n"
            "20260101\t510880\t红利ETF华泰柏瑞\t买入\t1,000.00\t400.00\t2.5000\t1.00\t成功\n"
            "20260102\t510880\t红利ETF华泰柏瑞\t卖出\t600.00\t200.00\t3.0000\t0.50\t成功\n"
        )
        res = parse_statement_text(tsv)
        self.assertEqual(res["source"], "generic")
        self.assertEqual(len(res["transactions"]), 2)
        self.assertEqual(res["transactions"][0]["code"], "510880")
        self.assertEqual(res["transactions"][0]["action"], "buy")
        self.assertEqual(res["transactions"][1]["action"], "sell")
        bad = parse_statement_text("只有一些说明文字\n没有表头")
        self.assertEqual(bad["source"], "unknown")
        self.assertEqual(bad["transactions"], [])
        self.assertTrue(bad["warnings"])
        # 来源可显式覆盖
        forced = parse_statement_text(SYNTHETIC_EASTMONEY, source="generic")
        self.assertEqual(forced["source"], "generic")

    def test_code_suffix_and_negative_clean(self) -> None:
        text = (
            "确认日期,基金代码,基金名称,业务类型,确认金额,确认份额,确认净值,手续费,交易状态\n"
            "2026-01-01,of510880,红利ETF华泰柏瑞,买入,\"-1,000.00\",\"-200.00\",2.5000,-1.50,成功\n"
            "2026-01-02,161725.OF,某LOF,买入,100,10,1.0,0,成功\n"
        )
        res = parse_statement_text(text)
        tx = res["transactions"][0]
        self.assertEqual(res["transactions"][1]["code"], "161725.OF")
        self.assertEqual(tx["code"], "510880")
        self.assertAlmostEqual(tx["amount"], 1000.0, places=2)
        self.assertAlmostEqual(tx["shares"], 200.0, places=6)
        self.assertAlmostEqual(tx["fee"], 1.5, places=2)


class TestNetPositions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.parsed = parse_statement_text(SYNTHETIC_ALIPAY)
        cls.net = build_net_positions(cls.parsed)

    def test_positions_cost_and_shares(self) -> None:
        positions = {p["code"]: p for p in self.net["positions"]}
        self.assertIn("021550.OF", positions)
        p = positions["021550.OF"]
        # 买入 1000@1.0 + 定投 500@1.2 => 1500 份 / 1600 成本；卖 500 结转 533.33；分红现金 50；再投 40 份/40 元
        self.assertAlmostEqual(p["shares"], 1040.0, places=6)
        self.assertAlmostEqual(p["cost_basis"], 1106.67, places=2)
        self.assertAlmostEqual(p["avg_cost"], 1.0641, places=4)
        self.assertAlmostEqual(p["realized_pnl"], 11.67, places=2)
        self.assertAlmostEqual(p["dividends"], 90.0, places=2)
        self.assertEqual(p["first_date"], "2026-01-05")
        self.assertEqual(p["last_date"], "2026-04-10")
        self.assertEqual(p["transactions_count"], 5)
        self.assertAlmostEqual(p["latest_nav"], 1.0, places=6)
        # 现金分红不增加份额/不进市值、不冲减成本；再投资增加份额与成本
        self.assertEqual(p["shares"], round(1000 - 500 + 500 + 40, 6))
        # 清仓基金不进入 positions，进入 closed_positions
        self.assertNotIn("510880", positions)
        closed = {c["code"]: c for c in self.net["closed_positions"]}
        self.assertIn("510880", closed)
        self.assertAlmostEqual(closed["510880"]["realized_pnl"], 19.0, places=2)
        # 超卖异常：持仓保持不变且无负份额
        self.assertIn("513500", positions)
        self.assertAlmostEqual(positions["513500"]["shares"], 100.0, places=6)
        self.assertAlmostEqual(positions["513500"]["cost_basis"], 400.0, places=2)
        for item in self.net["positions"]:
            self.assertGreater(item["shares"], 0)

    def test_excluded_rows(self) -> None:
        excluded = self.net["excluded"]
        reasons = " | ".join(e["reason"] for e in excluded)
        self.assertIn("超过持有份额", reasons)  # 513500 超卖
        self.assertIn("未持有该基金却出现卖出", reasons)  # 159915 未持有卖出
        self.assertIn("转换记录", reasons)  # 510880 转换
        self.assertIn("无法可靠处理", reasons)  # 588000 拆分
        self.assertTrue(any(e["code"] == "513500" and "超过持有份额" in e["reason"] for e in excluded))
        self.assertTrue(any(e["code"] == "159915" and "未持有" in e["reason"] for e in excluded))
        self.assertTrue(self.net["warnings"])
        # 异常的 513100 确认失败行未进入 transactions；510880 的买入仍保留（转换仅排除该行）
        positions = {p["code"]: p for p in self.net["positions"]}
        self.assertNotIn("513100", positions)

    def test_as_of_filter(self) -> None:
        net = build_net_positions(self.parsed, as_of="2026-02-10")
        codes = {p["code"] for p in net["positions"]}
        self.assertEqual(codes, {"021550.OF"})
        p = net["positions"][0]
        self.assertAlmostEqual(p["shares"], 1500.0, places=6)
        self.assertAlmostEqual(p["cost_basis"], 1600.0, places=2)
        self.assertTrue(any(e["reason"].startswith("晚于截止日") for e in net["excluded"]))
        self.assertEqual(net["as_of"], "2026-02-10")

    def test_rounding_and_empty(self) -> None:
        parsed = {
            "transactions": [
                {"date": "2026-01-01", "code": "510880", "name": "", "action": "buy",
                 "amount": 100.005, "shares": 33.3333333, "nav": 3.0, "fee": 0.0, "raw": {"_line": 2}},
            ]
        }
        net = build_net_positions(parsed)
        p = net["positions"][0]
        self.assertEqual(len(str(p["shares"]).split(".")[-1]), 6)
        self.assertEqual(len(str(p["cost_basis"]).split(".")[-1]) <= 2, True)
        empty = build_net_positions({"transactions": []})
        self.assertEqual(empty["positions"], [])


class TestHoldingsTransactionsAndDedupe(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.net = build_net_positions(parse_statement_text(SYNTHETIC_ALIPAY))
        cls.records = to_holdings_transactions(cls.net)

    def test_to_holdings_transactions_compatible(self) -> None:
        self.assertEqual(len(self.records), 2)  # 021550.OF + 513500
        rec = next(r for r in self.records if r["code"] == "021550.OF")
        self.assertEqual(rec["note"], STATEMENT_HOLDINGS_NOTE)
        self.assertEqual(rec["fee_rate"], 0)
        self.assertEqual(rec["date"], "2026-01-05")
        self.assertAlmostEqual(rec["shares"], 1040.0, places=6)
        self.assertAlmostEqual(rec["amount"], 1106.67, places=2)
        self.assertAlmostEqual(rec["nav"], 1.0, places=6)
        # 与现有 normalize_transactions 兼容（空 catalog 也能接受）
        normalized = normalize_transactions(self.records, nav_catalog={})
        by_code = {n["code"]: n for n in normalized}
        self.assertIn("021550.OF", by_code)
        self.assertAlmostEqual(by_code["021550.OF"]["cost"], 1106.67, places=2)
        self.assertAlmostEqual(by_code["021550.OF"]["shares"], 1040.0, places=6)
        self.assertEqual(by_code["021550.OF"]["note"], STATEMENT_HOLDINGS_NOTE)
        self.assertIn("warnings", by_code["513500"])
        # 自定义 catalog 时也不会伪造净值：若记录 nav=None 则使用公开 catalog 或不填
        no_nav = to_holdings_transactions(
            [{"code": "510880", "name": "红利ETF华泰柏瑞", "shares": 10, "cost_basis": 25, "first_date": "2026-01-02"}]
        )
        self.assertIsNone(no_nav[0]["nav"])
        n = normalize_transaction(no_nav[0], nav_catalog={})
        self.assertIsNone(n["nav"])
        self.assertAlmostEqual(n["cost"], 25.0, places=2)

    def test_dedupe_merge_and_preview(self) -> None:
        existing = [
            {"date": "2026-01-05", "code": "021550", "name": "旧记录", "shares": 1040, "amount": 1000, "nav": 1.0},
            {"date": "2025-12-01", "code": "510880", "name": "已有持仓", "shares": 100, "amount": 250, "nav": 2.5},
        ]
        dups = find_duplicate_imports(existing, self.records)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["code"], "021550.OF")
        self.assertEqual(dups[0]["date"], "2026-01-05")
        self.assertIn("已存在基金", dups[0]["reason"])

        merged_keep = merge_import_transactions(existing, self.records, replace=False)
        self.assertEqual(len(merged_keep["duplicates"]), 1)
        self.assertFalse(merged_keep["replaced"])
        codes_dates = [(t["code"], t["date"]) for t in merged_keep["transactions"]]
        self.assertIn(("021550", "2026-01-05"), codes_dates)  # replace=False 保留旧记录（不改写既有数据）
        self.assertIn(("510880", "2025-12-01"), codes_dates)
        self.assertIn(("513500", "2026-04-13"), codes_dates)
        old = next(t for t in merged_keep["transactions"] if t["code"] == "021550" and t["date"] == "2026-01-05")
        self.assertEqual(old["name"], "旧记录")

        merged_replace = merge_import_transactions(existing, self.records, replace=True)
        self.assertTrue(merged_replace["replaced"])
        new = next(t for t in merged_replace["transactions"] if t["code"] == "021550.OF" and t["date"] == "2026-01-05")
        self.assertEqual(new["note"], STATEMENT_HOLDINGS_NOTE)
        self.assertAlmostEqual(new["amount"], 1106.67, places=2)
        self.assertEqual(len(merged_replace["removed"]), 1)

        preview = preview_statement_import(SYNTHETIC_ALIPAY, existing_transactions=existing)
        self.assertEqual(preview["parsed"]["source"], "alipay")
        self.assertEqual(len(preview["net_positions"]["positions"]), 2)
        self.assertEqual(len(preview["duplicates"]), 1)
        self.assertIn("仅", preview["privacy"])
        self.assertEqual(len(preview["merged_transactions"]), 3)


class TestPrivacyAndHTML(unittest.TestCase):
    def test_privacy_no_disk_writes_and_no_content_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp) / "holdings.json"
            old_env = os.environ.get("FUND_INVESTMENT_HOLDINGS_FILE")
            os.environ["FUND_INVESTMENT_HOLDINGS_FILE"] = str(storage)
            try:
                # 合成文本中放一个唯一隐私标记，确认不被渲染进 HTML，也不落盘
                marked = SYNTHETIC_ALIPAY.replace("测试用户（测试用合成样例，非真实对账单）", "隐私标记-XYZ-9981 测试用合成样例")
                parsed = parse_statement_text(marked)
                net = build_net_positions(parsed)
                records = to_holdings_transactions(net)
                preview_statement_import(marked, existing_transactions=[])
                html_static = render_import_section_html(static_mode=True)
                html_local = render_import_section_html(static_mode=False)
                self.assertFalse(storage.exists())
                self.assertEqual(resolve_storage_path(), storage)
                for page in (html_static, html_local):
                    self.assertNotIn("隐私标记-XYZ-9981", page)
                    self.assertNotIn("021550.OF,博时中证红利", page)
                    self.assertNotIn("1,000.00", page)
                self.assertEqual(len(records), 2)
            finally:
                if old_env is None:
                    os.environ.pop("FUND_INVESTMENT_HOLDINGS_FILE", None)
                else:
                    os.environ["FUND_INVESTMENT_HOLDINGS_FILE"] = old_env

    def test_html_elements_privacy_and_no_external(self) -> None:
        html_static = render_import_section_html(static_mode=True)
        html_local = render_import_section_html(static_mode=False)
        for page in (html_static, html_local):
            for expected in (
                'id="statement-import-section"',
                'id="stmt-input"',
                'id="stmt-file"',
                'id="stmt-source-select"',
                'id="stmt-source-detect"',
                'id="stmt-parse-btn"',
                'id="stmt-convert-btn"',
                'id="stmt-preview"',
                'id="stmt-net"',
                'id="stmt-output"',
                'id="stmt-copy-btn"',
                'id="stmt-apply-local"',
                "仅当前浏览器",
                "不上传",
                "导入的是当前净持仓快照",
                "支持格式、隐私说明、导入的是净持仓快照",
                HOLDINGS_LS_KEY,
            ):
                self.assertIn(expected, page)
            self.assertNotRegex(page, r"https?://")
            self.assertNotIn("<script src", page)
            self.assertNotIn("<link ", page)
            self.assertNotIn("cdn.", page.lower())
            self.assertNotIn("url(", page)
            self.assertIn("@media (max-width: 520px)", page)
            self.assertIn("var(--", page)
        self.assertIn("本机 /api/holdings", html_local)
        self.assertIn("当前为公开静态页", html_static)

    def test_js_syntax_and_logic_via_node(self) -> None:
        html = render_import_section_html(static_mode=True)
        scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
        self.assertTrue(scripts)
        if not NODE:
            self.skipTest("node 不可用")
        with tempfile.TemporaryDirectory() as tmp:
            for idx, script in enumerate(scripts):
                path = Path(tmp) / f"stmt_{idx}.js"
                path.write_text(script, encoding="utf-8")
                proc = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr[:500])
            # 逻辑一致性：Pages 端解析器对同一合成样例得到与 Python 一致的关键结果
            js_sample = json.dumps(SYNTHETIC_ALIPAY, ensure_ascii=False)
            test_script = (
                IMPORT_LOGIC_JS
                + "\nvar SAMPLE = " + js_sample + ";\n"
                + "var p = stmtParseStatement(SAMPLE, 'auto', 'utf-8');\n"
                + "var net = stmtBuildNetPositions(p, null);\n"
                + "var ht = stmtToHoldingsTransactions(net, null);\n"
                + "console.log(JSON.stringify({source: p.source, n: p.transactions.length, skipped: p.skipped_count,"
                + " pos: net.positions, excluded: net.excluded.length, ht: ht}));\n"
            )
            proc = subprocess.run([NODE, "-e", test_script], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["source"], "alipay")
            self.assertEqual(out["n"], 12)
            self.assertGreaterEqual(out["skipped"], 2)
            pos = {p["code"]: p for p in out["pos"]}
            self.assertAlmostEqual(pos["021550.OF"]["shares"], 1040.0, places=6)
            self.assertAlmostEqual(pos["021550.OF"]["cost_basis"], 1106.67, places=2)
            self.assertAlmostEqual(pos["021550.OF"]["realized_pnl"], 11.67, places=2)
            self.assertAlmostEqual(pos["021550.OF"]["dividends"], 90.0, places=2)
            self.assertEqual(len(out["ht"]), 2)
            self.assertEqual(out["ht"][0]["note"], STATEMENT_HOLDINGS_NOTE)
            self.assertEqual(out["excluded"], 4)  # 超卖 / 未持有卖出 / 转换 / 拆分
        # 单独常量语法检查
        for name, code in (("logic", IMPORT_LOGIC_JS), ("ui", IMPORT_UI_JS)):
            proc = subprocess.run([NODE, "--check"], input=code, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"{name}: {proc.stderr[:300]}")


if __name__ == "__main__":
    unittest.main()
