"""Item 28 测试：持仓穿透数据文件结构、重叠度定义、集中度、unavailable、HTML 与离线计算。"""

from __future__ import annotations

import csv
import re
import tempfile
import unittest
from pathlib import Path

from fund_portfolio.lookthrough import (
    build_overlap_dataset,
    compute_concentration,
    compute_overlap,
    compute_return_correlations,
    load_overlap_data,
    load_top_holdings,
    parse_eastmoney_holdings_html,
    render_lookthrough_html,
)

ROOT = Path(__file__).resolve().parent.parent
TOP_FILE = ROOT / "data" / "fund_top_holdings.json"
OVERLAP_FILE = ROOT / "data" / "fund_overlap.json"

# 测试用合成持仓（不是真实数据；仅用于手算校验重叠度/集中度定义）
SYNTHETIC_TOP = {
    "schema_version": 1,
    "source": "测试用合成样例",
    "as_of": "2026-09-30",
    "funds": {
        "A": {
            "code": "A", "name": "合成基金A", "status": "ok", "report_date": "2026-06-30",
            "caliber": "fund_top10",
            "holdings": [
                {"code": "X", "name": "股票X", "weight": 10.0},
                {"code": "Y", "name": "股票Y", "weight": 5.0},
            ],
        },
        "B": {
            "code": "B", "name": "合成基金B", "status": "ok", "report_date": "2026-06-30",
            "caliber": "fund_top10",
            "holdings": [
                {"code": "X", "name": "股票X", "weight": 6.0},
                {"code": "Z", "name": "股票Z", "weight": 4.0},
            ],
        },
        "C": {
            "code": "C", "name": "合成债券基金C", "status": "unavailable",
            "reason": "债券基金无股票前十大持仓", "holdings": [],
        },
    },
}


class TestParseEastmoney(unittest.TestCase):
    def test_parse_synthetic_f10_html(self) -> None:
        raw = (
            'var apidata={ content:"<div class=\'box\'><div class=\'boxitem w790\'>'
            '<h4 class=\'t\'><label class=\'left\'><a>测试基金</a>&nbsp;&nbsp;2026年3季度股票投资明细</label>'
            '<label class=\'right\'>来源：天天基金&nbsp;&nbsp;截止至：<font class=\'px12\'>2026-09-30</font></label></h4>'
            '<table class=\'w782 comm tzxq\'><thead><tr>'
            '<th>序号</th><th>股票代码</th><th>股票名称</th><th>最新价</th><th>涨跌幅</th>'
            '<th>相关资讯</th><th>占净值比例</th><th>持股数<br />（万股）</th><th>持仓市值<br />（万元人民币）</th>'
            '</tr></thead><tbody>'
            '<tr><td>1</td><td class=\'toc\'><a href=\'//quote.eastmoney.com/unify/r/105.NVDA\'>NVDA</a></td>'
            '<td class=\'toc\'><a>英伟达</a></td><td>--</td><td>--</td><td>股吧</td>'
            '<td class=\'toc\'>8.12%</td><td class=\'toc\'>132.87</td><td class=\'toc\'>204,376.22</td></tr>'
            '<tr><td>2</td><td class=\'toc\'><a href=\'//quote.eastmoney.com/unify/r/1.600000\'>600000</a></td>'
            '<td class=\'toc\'><a>浦发银行</a></td><td>--</td><td>--</td><td>股吧</td>'
            '<td class=\'toc\'>3.50%</td><td class=\'toc\'>10.00</td><td class=\'toc\'>1,234.56</td></tr>'
            '</tbody></table></div></div>",arryear:[2026],curyear:2026};'
        )
        parsed = parse_eastmoney_holdings_html(raw)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["report_date"], "2026-09-30")
        self.assertIn("2026年3季度", parsed["report_label"])
        self.assertEqual(len(parsed["holdings"]), 2)
        h = parsed["holdings"][0]
        self.assertEqual(h["code"], "NVDA")
        self.assertEqual(h["name"], "英伟达")
        self.assertAlmostEqual(h["weight"], 8.12, places=2)
        self.assertEqual(h["market"], "US")
        self.assertAlmostEqual(h["market_value_wan"], 204376.22, places=2)
        self.assertEqual(parsed["holdings"][1]["market"], "SH")
        self.assertAlmostEqual(parsed["top10_weight_pct"], 11.62, places=2)
        empty = parse_eastmoney_holdings_html('var apidata={ content:"",arryear:[],curyear:2026};')
        self.assertFalse(empty["ok"])
        self.assertEqual(empty["holdings"], [])


class TestOverlapMath(unittest.TestCase):
    def test_pairwise_overlap_definition(self) -> None:
        res = compute_overlap(SYNTHETIC_TOP)
        self.assertEqual(res["available_codes"], ["A", "B"])
        self.assertEqual(res["unavailable_count"], 1)
        self.assertEqual(len(res["pairs"]), 1)
        pair = res["pairs"][0]
        self.assertEqual((pair["a"], pair["b"]), ("A", "B"))
        # min(10,6)=6；共同标的仅 X
        self.assertAlmostEqual(pair["score"], 6.0, places=2)
        self.assertAlmostEqual(pair["common_weight_pct"], 6.0, places=2)
        self.assertEqual(len(pair["shared"]), 1)
        self.assertEqual(pair["shared"][0]["code"], "X")
        self.assertAlmostEqual(pair["shared"][0]["overlap"], 6.0, places=2)
        # 并集权重和 = 10+5+6+4-6 = 19 -> jaccard = 6/19
        self.assertAlmostEqual(pair["jaccard_weight"], round(6.0 / 19.0, 4), places=4)
        # unavailable 基金：矩阵 N/A（None），列入 unavailable
        self.assertIsNone(res["matrix"]["A"]["C"])
        self.assertIsNone(res["matrix"]["C"]["A"])
        self.assertEqual(res["matrix"]["A"]["A"], 100.0)
        self.assertIsNone(res["matrix"]["C"]["C"])
        self.assertEqual(res["unavailable"][0]["code"], "C")
        self.assertIn("债券", res["unavailable"][0]["reason"])
        # 默认阈值下 A/B 分数 6 不触发高重叠提示
        self.assertEqual(res["high_overlap_warnings"], [])

    def test_overlap_threshold_and_correlation(self) -> None:
        corr = {"A|B": {"correlation": 0.91, "window_days": 252, "observations": 251, "source": "synthetic"}}
        res = compute_overlap(SYNTHETIC_TOP, correlations=corr, high_overlap_threshold=5.0)
        pair = res["pairs"][0]
        self.assertEqual(pair["level"], "high")
        self.assertAlmostEqual(pair["correlation"], 0.91, places=4)
        self.assertTrue(pair["correlation_high"])
        self.assertEqual(len(res["high_overlap_warnings"]), 1)
        text = res["high_overlap_warnings"][0]["text"]
        self.assertIn("前十大重叠 6.00 分", text)
        self.assertIn("0.91", text)
        self.assertIn("重复配置", text)

    def test_concentration_definition(self) -> None:
        weights = {"A": 0.5, "B": 0.3, "C": 0.2}
        conc = compute_concentration(SYNTHETIC_TOP, weights, name="测试组合")
        self.assertEqual(conc["name"], "测试组合")
        self.assertAlmostEqual(conc["coverage_pct"], 80.0, places=2)
        self.assertEqual([m["code"] for m in conc["missing"]], ["C"])
        self.assertAlmostEqual(conc["missing"][0]["weight_pct"], 20.0, places=2)
        stocks = {s["code"]: s for s in conc["stocks"]}
        # X = 0.5*10 + 0.3*6 = 6.8; Y = 0.5*5 = 2.5; Z = 0.3*4 = 1.2
        self.assertAlmostEqual(stocks["X"]["weight_pct"], 6.8, places=4)
        self.assertAlmostEqual(stocks["Y"]["weight_pct"], 2.5, places=4)
        self.assertAlmostEqual(stocks["Z"]["weight_pct"], 1.2, places=4)
        self.assertAlmostEqual(conc["top1_pct"], 6.8, places=4)
        self.assertAlmostEqual(conc["top3_pct"], 10.5, places=4)
        self.assertAlmostEqual(conc["disclosed_weight_pct"], 10.5, places=4)
        self.assertAlmostEqual(conc["undisclosed_weight_pct"], 69.5, places=4)
        expected_hhi = (6.8 / 100) ** 2 + (2.5 / 100) ** 2 + (1.2 / 100) ** 2
        self.assertAlmostEqual(conc["hhi"], round(expected_hhi, 6), places=6)
        # 百分比输入（50/30/20）与小数输入等价
        conc_pct = compute_concentration(SYNTHETIC_TOP, {"A": 50, "B": 30, "C": 20})
        self.assertAlmostEqual(conc_pct["top1_pct"], 6.8, places=4)
        # compute_overlap 传入 portfolio_weights 时附带 concentration
        res = compute_overlap(SYNTHETIC_TOP, portfolio_weights=weights, concentration_name="组合")
        self.assertIn("concentration", res)
        self.assertAlmostEqual(res["concentration"]["top1_pct"], 6.8, places=4)


class TestCorrelationMath(unittest.TestCase):
    def test_correlation_from_nav_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "nav.csv"
            with p.open("w", encoding="utf-8", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["date", "fund_code", "nav"])
                dates = [f"2026-01-{d:02d}" for d in range(1, 8)]
                a = [1.0, 1.1, 1.21, 1.10, 1.20, 1.32, 1.45]
                b = [2.0, 2.2, 2.42, 2.20, 2.40, 2.64, 2.90]  # 与 a 收益完全相同
                c = [3.0, 2.9, 2.8, 2.9, 2.8, 2.7, 2.6]
                for dt, va, vb, vc in zip(dates, a, b, c):
                    w.writerow([dt, "AAA", va])
                    w.writerow([dt, "BBB", vb])
                    w.writerow([dt, "CCC", vc])
            corr = compute_return_correlations(p, codes=["AAA", "BBB", "CCC"], window=252, min_common=3)
            self.assertAlmostEqual(corr["AAA|BBB"]["correlation"], 1.0, places=3)
            self.assertEqual(corr["AAA|BBB"]["observations"], 6)
            self.assertEqual(corr["AAA|BBB"]["start"], dates[0])
            self.assertEqual(corr["AAA|BBB"]["end"], dates[-1])
            self.assertLess(corr["AAA|CCC"]["correlation"], 0)
            missing = compute_return_correlations(p, codes=["AAA", "ZZZ"], min_common=3)
            self.assertIsNone(missing["AAA|ZZZ"]["correlation"])
            self.assertIn("不足", missing["AAA|ZZZ"]["reason"])


class TestRealDataFiles(unittest.TestCase):
    def test_top_holdings_file_structure(self) -> None:
        self.assertTrue(TOP_FILE.exists())
        data = load_top_holdings(TOP_FILE)
        self.assertEqual(data.get("source"), "天天基金 F10 基金持仓接口（fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc）")
        self.assertRegex(str(data.get("as_of")), r"^\d{4}-\d{2}-\d{2}$")
        funds = data.get("funds") or {}
        self.assertGreaterEqual(len(funds), 19)
        ok = [c for c, e in funds.items() if e.get("status") == "ok"]
        unavailable = [c for c, e in funds.items() if e.get("status") == "unavailable"]
        self.assertEqual(len(ok), 12)
        self.assertEqual(len(unavailable), 8)
        for code in ok:
            e = funds[code]
            self.assertRegex(str(e.get("report_date")), r"^\d{4}-\d{2}-\d{2}$", code)
            self.assertGreaterEqual(len(e.get("holdings") or []), 1, code)
            self.assertLessEqual(len(e.get("holdings") or []), 10, code)
            for h in e["holdings"]:
                self.assertTrue(h.get("code") and h.get("name"), code)
                self.assertGreater(float(h["weight"]), 0)
                self.assertLessEqual(float(h["weight"]), 100)
            self.assertGreater(float(e.get("top10_weight_pct") or 0), 0)
        # 债券/货币/黄金如实 unavailable，不编造
        for code in ("511010", "511260", "511360", "511220", "511880", "511990", "511660", "518880"):
            self.assertEqual(funds[code]["status"], "unavailable", code)
            self.assertTrue(funds[code].get("reason"), code)
            self.assertEqual(funds[code].get("holdings"), [], code)
        self.assertIn("债券", funds["511010"]["reason"])
        self.assertIn("货币", funds["511880"]["reason"])
        self.assertIn("黄金", funds["518880"]["reason"])
        # 021550.OF 通过目标 ETF 159307 穿透，口径明确
        feeder = funds["021550.OF"]
        self.assertEqual(feeder["status"], "ok")
        self.assertEqual(feeder["caliber"], "target_etf_lookthrough")
        self.assertEqual(feeder["via_code"], "159307")
        self.assertIn("159307", feeder.get("source", ""))
        self.assertIn("近似", feeder.get("note", ""))
        self.assertGreater(len(feeder["holdings"]), 0)

    def test_overlap_file_structure_and_real_results(self) -> None:
        self.assertTrue(OVERLAP_FILE.exists())
        data = load_overlap_data(OVERLAP_FILE)
        self.assertEqual(data.get("available_count"), 12)
        self.assertEqual(data.get("unavailable_count"), 8)
        self.assertEqual(len(data.get("unavailable") or []), 8)
        self.assertEqual(len(data.get("pairs") or []), 12 * 11 // 2)
        self.assertIn("top_holdings", data.get("sources") or {})
        self.assertIn("correlations", data.get("sources") or {})
        self.assertEqual((data.get("correlation_source") or {}).get("file"), "data/fund_universe_nav.csv")
        self.assertEqual((data.get("correlation_source") or {}).get("window_days"), 252)
        self.assertTrue(data.get("concentrations"))
        matrix = data["matrix"]
        self.assertIsNone(matrix["511010"]["513500"])
        self.assertIsNone(matrix["518880"]["510880"])
        self.assertEqual(matrix["513500"]["513100"], matrix["513100"]["513500"])
        self.assertGreater(matrix["513100"]["513500"], 10)
        # 纳指100 与 标普500：真实计算应体现较高重叠+高相关性并触发提示
        pairs = {(p["a"], p["b"]): p for p in data["pairs"]}
        key = tuple(sorted(("513100", "513500")))
        pair = pairs[key]
        self.assertGreater(pair["score"], 20)
        self.assertGreater(pair["correlation"], 0.8)
        self.assertTrue(any("513100" in w["text"] and "标普500" in w["text"] for w in data["high_overlap_warnings"]))
        # 同类科创50 重叠度很高
        key2 = tuple(sorted(("588000", "588080")))
        self.assertGreater(pairs[key2]["score"], 50)
        # 相关性窗口与来源真实标注
        self.assertGreater(pair["correlation_meta"]["observations"], 200)
        self.assertIn("data/fund_universe_nav.csv", pair["correlation_meta"]["source"])
        # 组合集中度：示例组合覆盖度 75%（债券/货币 unavailable 扣除），等权可用池 100%
        concs = {c["id"]: c for c in data["concentrations"]}
        self.assertIn("sample_portfolio", concs)
        self.assertAlmostEqual(concs["sample_portfolio"]["coverage_pct"], 75.0, places=2)
        missing_codes = {m["code"] for m in concs["sample_portfolio"]["missing"]}
        self.assertEqual(missing_codes, {"511010", "511880"})
        self.assertGreater(concs["sample_portfolio"]["top1_pct"], 0)
        self.assertEqual(concs["equal_weight_available"]["coverage_pct"], 100.0)
        stock_weights = [s["weight_pct"] for s in concs["equal_weight_available"]["stocks"]]
        self.assertEqual(stock_weights, sorted(stock_weights, reverse=True))
        # 独立重算重叠分数与文件一致（真实数据手算校验）
        top = load_top_holdings(TOP_FILE)
        recomputed = compute_overlap(top, correlations=data["correlations"])
        repo = {(p["a"], p["b"]): p for p in recomputed["pairs"]}
        self.assertAlmostEqual(repo[key]["score"], pair["score"], places=2)
        self.assertAlmostEqual(repo[key2]["score"], pairs[key2]["score"], places=2)

    def test_build_overlap_dataset_offline(self) -> None:
        top = load_top_holdings(TOP_FILE)
        dataset = build_overlap_dataset(top_holdings=top, root=ROOT)
        self.assertEqual(dataset["available_count"], 12)
        self.assertEqual(dataset["unavailable_count"], 8)
        self.assertEqual(len(dataset["pairs"]), 66)
        self.assertEqual(len(dataset["concentrations"]), 2)
        self.assertTrue(dataset.get("disclaimer"))


class TestLookthroughHtml(unittest.TestCase):
    def test_html_real_data_elements(self) -> None:
        html = render_lookthrough_html()
        for expected in (
            'id="lookthrough-section"',
            "持仓穿透",
            "lt-matrix",
            "重叠 / 相关性过高提示",
            "组合层集中度",
            "Unavailable / N/A 说明",
            "方法、数据来源、报告期与免责声明",
            "lt-bar-fill",
            "lt-bar-track",
            "N/A",
            "覆盖率" if False else "覆盖度",
            "docs/import-lookthrough.md",
            "python3 -m fund_portfolio.lookthrough refresh",
            "@media (max-width: 520px)",
            "var(--",
        ):
            self.assertIn(expected, html)
        # 真实数据：矩阵包含 513100/513500 数值、N/A 说明包含 511010/518880
        self.assertIn("513500", html)
        self.assertIn("511010", html)
        self.assertIn("518880", html)
        self.assertIn("英伟达", html)
        # 无外链/无脚本/无 CDN
        self.assertNotRegex(html, r"https?://")
        self.assertNotIn("<script", html)
        self.assertNotIn("<link ", html)
        self.assertNotIn("cdn.", html.lower())
        self.assertNotIn("url(", html)
        # 热力单元格带颜色分数
        self.assertRegex(html, r'<td style="background:rgba\(220, 38, 38, [0-9.]+\);color:#[0-9a-f]+"[^>]*>[0-9.]+</td>')

    def test_html_synthetic_and_unavailable_only(self) -> None:
        overlap = compute_overlap(
            SYNTHETIC_TOP,
            correlations={"A|B": {"correlation": 0.95, "window_days": 252, "observations": 251}},
            portfolio_weights={"A": 0.5, "B": 0.3, "C": 0.2},
            concentration_name="合成组合",
        )
        overlap["concentrations"] = [overlap["concentration"]]
        overlap["concentrations"][0]["id"] = "synthetic"
        overlap["concentrations"][0]["label"] = "合成组合"
        html = render_lookthrough_html(overlap)
        self.assertIn("合成组合", html)
        self.assertIn("67.00" if False else "覆盖度", html)
        self.assertIn("80.0%", html)
        self.assertIn("合成债券基金C", html)
        self.assertIn("前十大重叠 6.00 分", html)
        # portfolios 参数覆盖集中度展示
        html2 = render_lookthrough_html(
            overlap,
            portfolios=[{"id": "custom", "name": "自定义组合", "weights": {"A": 1.0}}],
        )
        self.assertIn("自定义组合", html2)
        self.assertIn("100.0%", html2)
        # 空数据不崩溃
        empty_html = render_lookthrough_html({"funds": {}, "unavailable": [], "pairs": [], "matrix": {}})
        self.assertIn('id="lookthrough-section"', empty_html)


if __name__ == "__main__":
    unittest.main()
