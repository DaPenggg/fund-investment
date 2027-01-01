"""红利默认标的 021550.OF（博时红利低波100 A）真实数据/模型/页面/文档测试。"""

from __future__ import annotations

import csv
import json
import re
import unittest
from datetime import date
from pathlib import Path

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.dividend_fund import build_dividend_fund_payload, render_dividend_fund_section_html
from fund_portfolio.forecast_pages import build_forecast_payload, render_forecast_page
from fund_portfolio.model_portfolios import (
    DEFAULT_DIVIDEND_FUND_CODE,
    export_model_portfolio,
    get_model,
    load_model_library,
)
from fund_portfolio.screening import (
    build_fund_pool,
    evaluate_hard_filters,
    load_fund_metadata,
    load_screening_config,
    run_default_screening,
)
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.valuation import evaluate_valuation, load_valuation_config, load_valuation_snapshot
from fund_portfolio.web import build_dashboard_data

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PROFILE = DATA / "fund_021550_profile.json"
PROFILE_NAV = DATA / "fund_021550_nav.csv"
COMPARISON = DATA / "fund_021550_comparison.json"
PROXY_NAV = DATA / "index_930955_proxy_008114_nav.csv"
PRICE_NAV = DATA / "index_930955_price.csv"
TR_NAV = DATA / "index_930955_total_return.csv"
FACTSHEET = DATA / "index_930955_factsheet.json"


class TestFund021550RealData(unittest.TestCase):
    def test_profile_real_values_and_short_history(self) -> None:
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        self.assertEqual(profile["fund_code"], "021550.OF")
        self.assertEqual(profile["name"], "博时中证红利低波动100ETF联接A")
        self.assertEqual(profile["short_name"], "博时红利低波100 A")
        self.assertEqual(profile["inception_date"], "2024-07-19")
        self.assertEqual(profile["tracking_index"]["code"], "930955.CSI")
        self.assertIn("100", profile["tracking_index"]["name"])
        self.assertAlmostEqual(profile["scale"]["value_billion"], 29.78, places=2)
        self.assertEqual(profile["scale"]["as_of"], "2026-09-30")
        self.assertTrue(profile["history"]["is_short_history"])
        self.assertEqual(profile["history"]["nav_count"], 590)
        self.assertEqual(profile["history"]["start"], "2024-07-19")
        self.assertEqual(profile["history"]["end"], "2026-12-31")
        self.assertLess(profile["history"]["years"], 3.0)
        self.assertEqual(profile["underlying_etf"]["code"], "159307.SZ")
        self.assertAlmostEqual(profile["underlying_etf"]["holding_ratio_pct"], 94.53, places=2)
        # 真实净值 CSV：590 行，首日复权净值 1.0，末日 1.2608
        with PROFILE_NAV.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 590)
        self.assertEqual(rows[0]["date"], "2024-07-19")
        self.assertEqual(rows[-1]["date"], "2026-12-31")
        self.assertAlmostEqual(float(rows[0]["adj_nav"]), 1.0)
        self.assertAlmostEqual(float(rows[-1]["adj_nav"]), 1.2608)
        self.assertAlmostEqual(float(rows[-1]["unit_nav"]), 1.1467)

    def test_verified_fees_dividends_returns_drawdowns(self) -> None:
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        fees = profile["fees"]
        self.assertAlmostEqual(fees["ongoing"]["management_pct"], 0.15)
        self.assertAlmostEqual(fees["ongoing"]["custody_pct"], 0.05)
        self.assertAlmostEqual(fees["ongoing"]["sales_service_pct"], 0.0)
        self.assertAlmostEqual(fees["ongoing"]["ongoing_total_pct"], 0.20)
        self.assertEqual(fees["purchase"][0]["standard_rate"], "1.00%")
        self.assertEqual(fees["purchase"][0]["discounted_rate"], "0.10%")
        self.assertEqual(fees["redemption"][0]["condition"], "小于7天")
        self.assertEqual(fees["redemption"][0]["standard_rate"], "1.50%")
        self.assertEqual(fees["redemption"][1]["condition"], "大于等于7天")
        self.assertEqual(fees["redemption"][1]["standard_rate"], "0.00%")
        # 截图 7-30/≥30 档位与真实来源不一致，必须如实标注而非照抄
        discrepancy = fees["screenshot_discrepancy"]
        self.assertIn("0.30%", discrepancy["screenshot_claim"])
        self.assertIn("0.00%", discrepancy["verified"])
        self.assertIn("以基金合同", discrepancy["handling"])
        returns = profile["returns_pct"]
        self.assertAlmostEqual(returns["1y"], 6.69)
        self.assertAlmostEqual(returns["2y"], 10.78)
        self.assertAlmostEqual(returns["since_inception"], 26.08)
        drawdowns = profile["drawdowns_pct"]
        self.assertAlmostEqual(drawdowns["1y"], 11.8271)
        self.assertAlmostEqual(drawdowns["since_inception"], 12.0629)
        dividends = profile["dividends"]
        self.assertEqual(dividends["count"], 8)
        self.assertAlmostEqual(dividends["total_per_unit"], 0.1068)
        self.assertEqual(len(dividends["records"]), 8)
        self.assertIn("按季", dividends["frequency"])
        self.assertIn("T+1", profile["notes"][0])
        self.assertIn("场外", profile["notes"][0])

    def test_comparison_and_official_930955_long_history(self) -> None:
        comparison = json.loads(COMPARISON.read_text(encoding="utf-8"))
        rows = {row["code"]: row for row in comparison["overlap_comparison"]}
        self.assertEqual(set(rows), {"512890", "510880", "515080"})
        self.assertAlmostEqual(rows["512890"]["paired"]["correlation"], 0.9061, places=4)
        self.assertAlmostEqual(rows["512890"]["021550"]["annualized_return"], 0.099193, places=5)
        self.assertAlmostEqual(rows["512890"]["peer"]["annualized_return"], 0.079502, places=5)
        self.assertAlmostEqual(rows["512890"]["fee_rate_pct"], 0.60)
        self.assertAlmostEqual(rows["510880"]["fee_rate_pct"], 0.60)
        self.assertAlmostEqual(rows["515080"]["fee_rate_pct"], 0.30)
        etf = comparison["underlying_etf_159307"]["overlap_with_021550"]["paired"]
        self.assertGreater(etf["correlation"], 0.99)
        self.assertLess(etf["tracking_error_annualized"], 0.03)
        official = comparison["index_930955_official"]
        self.assertIn("data/index_930955_price.csv", official["price_index"]["file"])
        self.assertIn("H20955", official["total_return_index"]["code"])
        self.assertLess(official["price_index"]["metrics_10y"]["annualized_return"], 0.06)
        self.assertGreater(official["total_return_index"]["metrics_10y"]["annualized_return"], 0.07)
        self.assertLess(official["total_return_index"]["metrics_10y"]["max_drawdown"], 0.30)
        # 官方 930955 10 年价格/全收益与 008114 同指数代理文件真实存在且覆盖长度正确
        with PRICE_NAV.open(encoding="utf-8") as h:
            price_rows = list(csv.DictReader(h))
        with TR_NAV.open(encoding="utf-8") as h:
            tr_rows = list(csv.DictReader(h))
        self.assertEqual(len(price_rows), 2673)
        self.assertEqual(len(tr_rows), 2673)
        self.assertEqual(price_rows[0]["date"], "2016-01-04")
        self.assertEqual(price_rows[-1]["date"], "2026-12-31")
        self.assertEqual(tr_rows[0]["date"], "2016-01-04")
        self.assertEqual(tr_rows[-1]["date"], "2026-12-31")
        with PROXY_NAV.open(encoding="utf-8") as h:
            proxy_rows = list(csv.DictReader(h))
        self.assertGreaterEqual(len(proxy_rows), 1700)
        self.assertEqual(proxy_rows[0]["date"], "2019-12-10")
        self.assertEqual(proxy_rows[-1]["date"], "2026-12-31")
        proxy = comparison["same_index_proxy_008114"]
        self.assertIn("非 021550", proxy["role"])
        facts = json.loads(FACTSHEET.read_text(encoding="utf-8"))
        self.assertEqual(facts["index_code"], "930955.CSI")
        self.assertEqual(facts["as_of"], "2026-11-30")
        self.assertAlmostEqual(facts["valuation"]["pe_ttm"], 9.36)
        self.assertAlmostEqual(facts["valuation"]["pb"], 0.79)
        self.assertAlmostEqual(facts["valuation"]["dividend_yield"], 0.049)

    def test_dividend_fund_payload_and_section_html(self) -> None:
        payload = build_dividend_fund_payload()
        self.assertEqual(payload["code"], "021550.OF")
        self.assertEqual(payload["tracking_index"], "930955.CSI")
        html = render_dividend_fund_section_html()
        for expected in (
            "021550.OF",
            "博时红利低波100 A",
            "博时中证红利低波动100ETF联接A",
            "930955.CSI",
            "H30269",
            "29.78",
            "0.20%",
            "1.00%",
            "0.10%",
            "1.50%",
            "0.00%",
            "0.1068",
            "8 次",
            "按季",
            "11.83%",
            "6.69",
            "+9.92%",
            "512890",
            "510880",
            "515080",
            "+3.61%",
            "+8.03%",
            "pending_data",
            "新浪财经",
            "天天基金",
            "中证指数",
            "场外联接",
            "T+1",
            "不是同一指数",
        ):
            self.assertIn(expected, html)
        # 区块不能把 H30269 的 72.68% 当作 930955 分位
        self.assertIn("不把 H30269 分位当成 930955 分位", html)


class TestFund021550ScreeningModelsValuation(unittest.TestCase):
    def test_metadata_and_otc_feeder_channel(self) -> None:
        metadata = {item["fund_code"]: item for item in load_fund_metadata(DATA / "fund_metadata.csv")}
        fund = metadata["021550.OF"]
        self.assertTrue(fund["is_index"])
        self.assertTrue(fund["is_otc"])
        self.assertEqual(fund["screening_channel"], "otc_feeder")
        self.assertEqual(fund["tracking_index_code"], "930955.CSI")
        self.assertIn("红利低波", fund["default_for"])
        self.assertEqual(fund["fee_rate_pct"], 0.2)
        self.assertEqual(fund["inception_date"], "2024-07-19")
        # 场外联接专属通道：不套用 ETF 3 年/750 日门槛
        config = load_screening_config()
        candidate = dict(fund)
        candidate["metrics"] = {"history_days": 590}
        self.assertEqual(
            evaluate_hard_filters(candidate, config, date(2026, 12, 31), strict=True),
            [],
        )
        # 同条件普通 ETF 会被拒（成立/历史不足），说明不是放宽了所有基金
        etf = dict(candidate)
        etf["is_otc"] = False
        etf["screening_channel"] = None
        etf["fund_code"] = "TEST"
        reasons = evaluate_hard_filters(etf, config, date(2026, 12, 31), strict=True)
        self.assertTrue(any("成立时间不足" in r for r in reasons))
        self.assertTrue(any("历史净值数据不足" in r for r in reasons))

    def test_fund_pool_default_and_legacy_alternatives_retained(self) -> None:
        pool = build_fund_pool(run_default_screening(rule="index_strict"))
        red = pool["categories"]["红利指数"]
        self.assertEqual([item["fund_code"] for item in red], ["021550.OF", "512890", "510880", "515080"])
        self.assertEqual(red[0]["role"], "default")
        self.assertEqual(red[0]["screening_channel"], "otc_feeder")
        self.assertFalse(red[0]["etf_rules_applicable"])
        self.assertTrue(any("场外联接基金专属通道" in item for item in red[0]["pass_reasons"]))
        for item in red[1:]:
            self.assertEqual(item["role"], "alternative")
            self.assertEqual(item["status"], "pass")
        # 真实历史文件保留：19 只原 ETF 仍全部保留 + 021550.OF
        nav = load_nav_csv(DATA / "fund_universe_nav.csv")
        self.assertEqual(len(nav), 20)
        self.assertIn("021550.OF", nav)
        self.assertEqual(len(nav["021550.OF"].dates), 590)

    def test_models_map_all_dividend_weights_to_021550_unchanged(self) -> None:
        library = load_model_library()
        self.assertEqual(DEFAULT_DIVIDEND_FUND_CODE, "021550.OF")
        models = {model["id"]: model for model in library["models"]}
        expected_red_weights = {"6a": 0.30, "8a": 0.25, "10a": 0.25, "10c": 0.25, "10d": 0.30}
        for mid, weight in expected_red_weights.items():
            self.assertAlmostEqual(models[mid]["index_category_weights"]["红利指数"], weight)
            self.assertIn("021550.OF", models[mid]["fund_types"]["红利指数"])
            self.assertIn("510880", models[mid]["fund_types"]["红利指数"])
            self.assertIn("512890", models[mid]["fund_types"]["红利指数"])
            risk_text = "；".join(models[mid]["risks"])
            self.assertIn("021550.OF", risk_text)
            self.assertIn("930955", risk_text)
            self.assertIn("2024-07", risk_text)
        self.assertAlmostEqual(models["10c"]["sub_allocation"]["红利低波"], 0.25)
        self.assertAlmostEqual(models["10d"]["sub_allocation"]["红利低波"], 0.30)
        pool = build_fund_pool(run_default_screening(rule="index_strict"))
        for mid, weight in expected_red_weights.items():
            exported = export_model_portfolio(mid, pool_data=pool, library=library)
            by_code = {item["code"]: item for item in exported["funds"]}
            self.assertIn("021550.OF", by_code, mid)
            self.assertAlmostEqual(by_code["021550.OF"]["target_weight"], weight, places=6)
            for legacy in ("510880", "512890", "515080"):
                self.assertNotIn(legacy, by_code, mid)
        # 示例组合使用 021550.OF 默认 + 512890 对比，模型无池导出同样映射 021550
        sample = load_portfolio(DATA / "sample_portfolio.json")
        codes = {fund.code: fund.target_weight for fund in sample.funds}
        self.assertAlmostEqual(codes["021550.OF"], 0.25)
        self.assertAlmostEqual(codes["512890"], 0.15)
        sample_nav = load_nav_csv(DATA / "sample_nav.csv")
        self.assertIn("021550.OF", sample_nav)
        self.assertEqual(len(sample_nav["021550.OF"].dates), 589)
        self.assertEqual(sample_nav["021550.OF"].dates[0], date(2024, 7, 19))
        exported_10c = export_model_portfolio("10c", library=library)
        by_code = {item["code"]: item for item in exported_10c["funds"]}
        self.assertAlmostEqual(by_code["021550.OF"]["target_weight"], 0.25)

    def test_valuation_snapshot_distinguishes_930955_from_h30269(self) -> None:
        snapshot = load_valuation_snapshot()
        row = snapshot["indices"]["930955"]
        self.assertEqual(row["name"], "红利低波100")
        self.assertEqual(row["tracking_funds"], ["021550.OF"])
        self.assertAlmostEqual(row["pe"], 9.36)
        self.assertAlmostEqual(row["pb"], 0.79)
        self.assertAlmostEqual(row["dividend_yield"], 0.049)
        self.assertEqual(row["as_of"], "2026-11-30")
        self.assertIsNone(row["percentile"])
        self.assertEqual(row["status"], "pending_data")
        self.assertIn("factsheet", row["source"])
        h30269 = snapshot["indices"]["H30269"]
        self.assertAlmostEqual(h30269["percentile"], 0.7268)
        self.assertEqual(h30269["state"], "高估")
        self.assertEqual(h30269["as_of"], "2026-12-31")
        self.assertNotEqual(h30269["source_index_code"], row["source_index_code"])
        ev = evaluate_valuation()
        self.assertIsNone(ev["indices"]["930955"]["percentile"])
        self.assertEqual(ev["indices"]["930955"]["status"], "pending_data")
        self.assertFalse(ev["indices"]["930955"]["has_data"])
        self.assertEqual(set(ev["high_valuation_dividend_codes"]), {"000015", "000922", "H30269"})
        self.assertNotIn("930955", ev["high_valuation_dividend_codes"])
        cfg = load_valuation_config()
        self.assertEqual(cfg["valuation_indices"]["红利低波100"], "930955")
        assumptions = json.loads((DATA / "forward_assumptions.json").read_text(encoding="utf-8"))
        for key in ("红利指数", "红利低波"):
            self.assertEqual(assumptions["assets"][key]["default_fund"], "021550.OF")
            self.assertEqual(assumptions["assets"][key]["default_fund_tracking_index"], "930955.CSI")
            self.assertIn("H30269", assumptions["assets"][key]["proxy_note"])
            self.assertIn("930955", assumptions["assets"][key]["proxy_note"])
        risk_text = " ".join(assumptions["risk_notes"])
        self.assertIn("021550.OF", risk_text)
        self.assertIn("930955", risk_text)
        self.assertIn("2024-07-19", risk_text)
        self.assertIn("7-30天 0.30%", risk_text)

    def test_dashboard_and_forecast_pages_show_021550_and_item19_block(self) -> None:
        data = build_dashboard_data(
            load_portfolio(DATA / "sample_portfolio.json"),
            load_nav_csv(DATA / "sample_nav.csv"),
            0.02,
            0.0,
        )
        html = render_dashboard_html(data, static_mode=True, model_dashboards={})
        for expected in (
            "021550.OF",
            "博时红利低波100 A",
            "指数估值与分红",
            "高估 · 84%分位",
            "新浪财经 ↗",
            "T+1",
            'id="bottom-tab-nav"',
        ):
            self.assertIn(expected, html)
        # 新集成模块（数据质量/每周复盘/对账单/穿透/再平衡规则）可能如实提及 930955 等公开数据；
        # 这里移除这些新模块后再验证旧仪表盘已移除 021550 专属资料区块与红利长解读。
        legacy_html = re.sub(r'<div class="weekly-wrap".*?(?=<div class="guide-quick-links">)', "", html, flags=re.S)
        legacy_html = re.sub(r'<section class="integration-block" id="quality-section".*?(?=<div class="tab-panel" id="panel-trend")', "", legacy_html, flags=re.S)
        legacy_html = re.sub(r'<section class="card statement-import".*?(?=<div class="tab-panel" id="panel-corr")', "", legacy_html, flags=re.S)
        legacy_html = re.sub(r'<div class="rebalance-rules-wrap".*?(?=<section class="card" aria-labelledby="hint-title">)', "", legacy_html, flags=re.S)
        # 仪表盘已移除 021550 专属资料区块与红利长解读；指数估值紧凑表保留（不含 930955 专属行）
        for removed in (
            'id="dividend-fund-section"',
            "红利默认标的：博时",
            "博时红利低波100 A（021550.OF）",
            "021550.OF 红利低波100",
            "29.78",
            "0.20%",
            "0.1068",
            "11.83%",
            "6.69",
            "待分位数据",
            "有分红 · 股息率 4.90%",
            "PE 9.36 · PB 0.79",
            "不把 H30269 分位当成 930955 分位",
            "930955",
        ):
            self.assertNotIn(removed, legacy_html)
        payload = build_forecast_payload(
            years=[1, 10], runs=20, valuation_scenario_runs=10, seed=42, include_cycle=False
        )
        page = render_forecast_page(payload)
        for expected in (
            "021550.OF",
            "博时红利低波100 A",
            "930955.CSI",
            "29.78",
            "0.20%",
            "0.1068",
            "11.83%",
            "指数估值与分红",
            "有分红 · 股息率 4.90%",
            "不把 H30269 分位当成 930955 分位",
            "新浪财经 ↗",
        ):
            self.assertIn(expected, page)

    def test_docs_and_readme_updated_with_risk_notes(self) -> None:
        for rel in (
            "README.md",
            "docs/fund-selection.md",
            "docs/data-sources.md",
            "docs/forward-looking.md",
            "docs/research.md",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("021550.OF", text, rel)
            self.assertIn("930955", text, rel)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for expected in (
            "博时中证红利低波动100ETF联接A",
            "博时红利低波100 A",
            "29.78 亿元",
            "0.20%",
            "0.1068",
            "11.83%",
            "6.69%",
            "T+1",
            "2024-07-19",
            "H30269",
            "不是同一指数",
            "0.30%",
            "0.05%",
            "pending_data",
        ):
            self.assertIn(expected, readme)
        for rel in ("docs/fund-selection.md", "docs/data-sources.md", "docs/forward-looking.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            for expected in ("29.78", "0.20%", "0.1068", "11.83", "pending_data", "H30269"):
                self.assertIn(expected, text, f"{rel} missing {expected}")
        # 脚本与数据文件不得包含 key
        key_pattern = "sk-" + "fuyao"
        for path in (
            ROOT / "scripts" / "fetch_fund_021550.py",
            PROFILE,
            PROFILE_NAV,
            COMPARISON,
            PRICE_NAV,
            TR_NAV,
            PROXY_NAV,
            FACTSHEET,
        ):
            self.assertNotIn(key_pattern, path.read_text(encoding="utf-8"), str(path))


if __name__ == "__main__":
    unittest.main()
