"""指数基金筛选 / 基金池测试：硬门槛、相对排名、缺数据、去重、打分、CLI 与 Web。"""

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
from datetime import date, timedelta
from pathlib import Path

from fund_portfolio.categories import INDEX_CATEGORIES
from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.models import NavSeries
from fund_portfolio.screening import (
    CATEGORIES,
    DEFAULT_CONFIG_PATH,
    build_fund_pool,
    compute_fund_metrics,
    deduplicate_by_correlation,
    evaluate_4433_ranking,
    evaluate_hard_filters,
    load_fund_metadata,
    load_screening_config,
    quantile_cutoff,
    run_default_screening,
    screen_funds,
)
from fund_portfolio.web import create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
UNIVERSE_NAV = ROOT / "data" / "fund_universe_nav.csv"
UNIVERSE_META = ROOT / "data" / "fund_metadata.csv"
SAMPLE_PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
SAMPLE_NAV = ROOT / "data" / "sample_nav.csv"


class TestIndexRanking(unittest.TestCase):
    def test_categories_are_index_only(self) -> None:
        self.assertEqual(CATEGORIES, INDEX_CATEGORIES)
        for item in INDEX_CATEGORIES:
            self.assertTrue(item.endswith("指数"))
        self.assertNotIn("股票型", INDEX_CATEGORIES)
        self.assertNotIn("混合型", INDEX_CATEGORIES)

    def test_quantile_cutoff(self) -> None:
        self.assertEqual(quantile_cutoff(8, 0.25), 2)
        self.assertEqual(quantile_cutoff(8, 1 / 3), 3)
        self.assertEqual(quantile_cutoff(5, 0.25), 2)
        self.assertEqual(quantile_cutoff(4, 0.25), 1)
        self.assertEqual(quantile_cutoff(3, 1 / 3), 1)
        self.assertEqual(quantile_cutoff(1, 0.25), 1)
        self.assertEqual(quantile_cutoff(0, 0.25), 0)

    def test_optional_4433_rank_thresholds(self) -> None:
        config = load_screening_config()
        windows = ["3m", "6m", "1y", "2y", "3y", "5y", "ytd"]
        returns_by_fund = {}
        for rank in range(8):
            value = 0.08 - rank * 0.01
            returns_by_fund[f"F{rank}"] = {window: value for window in windows}
        first = evaluate_4433_ranking("F0", returns_by_fund, config)
        self.assertTrue(first["passed"])
        self.assertEqual(first["reasons"], [])
        second = evaluate_4433_ranking("F1", returns_by_fund, config)
        self.assertTrue(second["passed"])
        third = evaluate_4433_ranking("F2", returns_by_fund, config)
        self.assertFalse(third["passed"])
        window_map = {item["window"]: item for item in third["windows"]}
        self.assertFalse(window_map["1y"]["passed"])
        self.assertEqual(window_map["1y"]["cutoff"], 2)
        self.assertTrue(window_map["3m"]["passed"])
        self.assertEqual(window_map["3m"]["cutoff"], 3)
        self.assertTrue(any("1y" in reason for reason in third["reasons"]))
        self.assertFalse(any("3m" in reason for reason in third["reasons"]))

    def test_ranking_missing_window_skipped_with_note(self) -> None:
        config = load_screening_config()
        returns_by_fund = {
            "A": {"3m": 0.05, "6m": 0.07, "1y": 0.1, "2y": 0.2, "3y": 0.3, "5y": None, "ytd": 0.04},
            "B": {"3m": 0.01, "6m": 0.02, "1y": 0.03, "2y": 0.04, "3y": 0.05, "5y": 0.06, "ytd": 0.01},
        }
        result = evaluate_4433_ranking("A", returns_by_fund, config)
        self.assertTrue(result["passed"], result["reasons"])
        self.assertTrue(any("5y" in note for note in result["notes"]))
        five_year = next(item for item in result["windows"] if item["window"] == "5y")
        self.assertIsNone(five_year["passed"])

    def test_ranking_no_available_window(self) -> None:
        result = evaluate_4433_ranking("A", {"A": {}}, load_screening_config())
        self.assertFalse(result["passed"])
        self.assertIn("无可用排名窗口", result["reasons"][0])


class TestIndexHardFilters(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_screening_config()
        self.as_of = date(2026, 12, 31)

    def base_candidate(self, **overrides: object) -> dict:
        candidate = {
            "fund_code": "T",
            "code": "T",
            "name": "示例指数基金",
            "category": "红利指数",
            "sub_type": "上证红利",
            "is_index": True,
            "tracking_index": "上证红利指数",
            "index_name": "上证红利指数",
            "inception_date": "2015-01-01",
            "scale_billion": 20.0,
            "fee_rate_pct": 0.20,
            "tracking_error_pct": 0.40,
            "premium_discount_pct": 0.05,
            "turnover_pct": 80.0,
            "metrics": {
                "history_days": 1000,
                "max_drawdown": 0.10,
                "sharpe": 0.8,
                "returns": {"1y": 0.1},
            },
        }
        candidate.update(overrides)
        return candidate

    def reasons(self, candidate: dict, **kwargs: object) -> list[str]:
        return evaluate_hard_filters(candidate, self.config, self.as_of, **kwargs)

    def test_base_index_candidate_passes(self) -> None:
        self.assertEqual(self.reasons(self.base_candidate()), [])

    def test_non_index_rejected(self) -> None:
        reasons = self.reasons(self.base_candidate(is_index=False))
        self.assertTrue(any("非指数基金" in r for r in reasons))

    def test_inception_and_history(self) -> None:
        young = self.reasons(self.base_candidate(inception_date="2024-09-20"))
        self.assertTrue(any("成立时间不足" in r for r in young))
        short = self.base_candidate()
        short["metrics"]["history_days"] = 100
        self.assertTrue(any("历史净值数据不足" in r for r in self.reasons(short)))
        missing = self.reasons(self.base_candidate(inception_date=None))
        self.assertTrue(any("缺少成立日期" in r for r in missing))

    def test_scale_fee_and_money_thresholds(self) -> None:
        self.assertTrue(any("低于下限" in r for r in self.reasons(self.base_candidate(scale_billion=1.5))))
        self.assertTrue(any("超过上限" in r for r in self.reasons(self.base_candidate(scale_billion=6000.0))))
        money_small = self.base_candidate(
            category="货币指数", sub_type="货币ETF", scale_billion=10.0, fee_rate_pct=0.25
        )
        self.assertTrue(any("低于下限 20" in r for r in self.reasons(money_small)))
        money_ok = self.base_candidate(
            category="货币指数", sub_type="货币ETF", scale_billion=40.0, fee_rate_pct=0.25
        )
        self.assertEqual(self.reasons(money_ok), [])
        fee_high = self.reasons(self.base_candidate(fee_rate_pct=0.90))
        self.assertTrue(any("费率" in r for r in fee_high))
        # 严格规则使用更低的费率上限（债券 0.40 vs 0.50）
        mid_fee = self.base_candidate(
            category="债券指数", sub_type="国债", tracking_index="上证5年期国债指数",
            index_name="上证5年期国债指数", fee_rate_pct=0.45,
        )
        self.assertEqual(self.reasons(mid_fee), [])
        self.assertTrue(any("费率" in r for r in self.reasons(mid_fee, strict=True)))

    def test_tracking_error_qdii_and_premium_constraints(self) -> None:
        # 红利跟踪误差上限 5.5%、创业板/科创板 3.0%，超过则拒
        self.assertTrue(any("跟踪误差" in r for r in self.reasons(self.base_candidate(tracking_error_pct=6.0))))
        self.assertTrue(any("跟踪误差" in r for r in self.reasons(self.base_candidate(
            category="创业板指数", sub_type="创业板指", tracking_index="创业板指数(价格)",
            index_name="创业板指数(价格)", tracking_error_pct=3.5,
        ))))
        self.assertEqual(self.reasons(self.base_candidate(
            category="科创板指数", sub_type="科创50", tracking_index="上证科创板50成份指数",
            index_name="上证科创板50成份指数", tracking_error_pct=0.7,
        )), [])
        # 海外/债券/货币暂无跟踪误差，空值不误杀（标注 N/A）
        self.assertEqual(self.reasons(self.base_candidate(tracking_error_pct=None)), [])
        overseas = self.base_candidate(
            category="海外指数", sub_type="标普500", tracking_error_pct=5.0,
            fee_rate_pct=0.6, premium_discount_pct=0.3,
        )
        self.assertEqual(self.reasons(overseas), [])
        self.assertEqual(self.reasons(overseas, strict=True), [])
        # 折溢价硬阈值 6%，超过且在合理范围（<=10%）内拒绝
        premium = self.base_candidate(premium_discount_pct=7.5)
        self.assertTrue(any("折溢价" in r for r in self.reasons(premium)))
        premium_mid = self.base_candidate(premium_discount_pct=5.5)
        self.assertEqual(self.reasons(premium_mid), [])
        # 超过 sanity limit（10%）的真实异常折溢价视为口径异常，忽略
        anomaly = self.base_candidate(premium_discount_pct=120.0)
        self.assertEqual(self.reasons(anomaly), [])
        # 缺少折溢价字段时不做折溢价约束
        missing_premium = self.base_candidate(premium_discount_pct=None)
        self.assertEqual(self.reasons(missing_premium), [])

    def test_liquidity_optional_threshold(self) -> None:
        config = copy.deepcopy(self.config)
        config["liquidity"]["min_turnover_pct"] = 30.0
        low_liquidity = self.base_candidate(turnover_pct=5.0)
        reasons = evaluate_hard_filters(low_liquidity, config, self.as_of)
        self.assertTrue(any("流动性" in r for r in reasons))
        # 默认不启用流动性门槛
        self.assertEqual(self.reasons(low_liquidity), [])


class TestScreenResultsAndScoring(unittest.TestCase):
    def test_data_dates_and_metadata_are_index_only(self) -> None:
        metadata = load_fund_metadata(UNIVERSE_META)
        self.assertEqual(len(metadata), 20)
        codes = {item["fund_code"] for item in metadata}
        for expected in ("021550.OF", "512890", "510880", "515080", "159915", "588000", "588080", "588090", "513100", "513500", "511010", "511880", "518880"):
            self.assertIn(expected, codes)
        self.assertTrue(all(item["category"] in INDEX_CATEGORIES for item in metadata))
        self.assertTrue(all(item["is_index"] for item in metadata))
        self.assertTrue(all(item["category"] in INDEX_CATEGORIES for item in metadata))
        self.assertFalse(any(item["category"] in ("股票型", "混合型") for item in metadata))
        universe_nav = load_nav_csv(UNIVERSE_NAV)
        sample_nav = load_nav_csv(SAMPLE_NAV)
        universe_dates = sorted(
            {day for series in universe_nav.values() for day in series.dates}
        )
        sample_dates = sorted(
            {day for series in sample_nav.values() for day in series.dates}
        )
        self.assertEqual(universe_dates[0], date(2022, 1, 4))
        self.assertEqual(universe_dates[-1], date(2026, 12, 31))
        self.assertEqual(sample_dates[0], date(2024, 7, 19))
        self.assertEqual(sample_dates[-1], date(2026, 12, 30))
        self.assertEqual(len(sample_dates), 589)

    def test_default_index_screening_results(self) -> None:
        config = load_screening_config()
        nav = load_nav_csv(UNIVERSE_NAV)
        metadata = load_fund_metadata(UNIVERSE_META)
        first = screen_funds(nav, metadata, config=config, rule="index_strict")
        second = screen_funds(nav, metadata, config=config, rule="index_strict")
        self.assertEqual(first["scope"], "index_only")
        self.assertEqual(first["as_of"], "2026-12-31")
        self.assertEqual(first["rule"], "index_strict")
        first_scores = {
            item["fund_code"]: item["score"] for item in first["pass"] + first["rejected"]
        }
        second_scores = {
            item["fund_code"]: item["score"] for item in second["pass"] + second["rejected"]
        }
        self.assertEqual(first_scores, second_scores)
        selected_by_category = {
            cat: [item["fund_code"] for item in group["selected"]]
            for cat, group in first["categories"].items()
        }
        self.assertEqual(
            set(selected_by_category),
            {"红利指数", "创业板指数", "科创板指数", "海外指数", "债券指数", "货币指数", "黄金指数"},
        )
        self.assertEqual(selected_by_category["红利指数"], ["021550.OF", "512890", "510880", "515080"])
        self.assertEqual(selected_by_category["创业板指数"], ["159915"])
        self.assertEqual(selected_by_category["科创板指数"], ["588000"])
        self.assertEqual(selected_by_category["海外指数"], ["513500", "513100"])
        self.assertEqual(selected_by_category["债券指数"], ["511010", "511260", "511360", "511220"])
        self.assertEqual(selected_by_category["货币指数"], ["511990", "511880"])
        self.assertEqual(selected_by_category["黄金指数"], ["518880"])
        self.assertTrue(all(item["is_index"] for item in first["pass"] + first["rejected"]))
        self.assertEqual(set(first["categories"]), set(INDEX_CATEGORIES))
        # 被拒样本覆盖：成立时间/历史不足、跟踪误差、费率、规模、折溢价
        rejected_reasons = {
            item["fund_code"]: "；".join(item["reasons"]) for item in first["rejected"]
        }
        self.assertEqual(
            set(rejected_reasons),
            {"588080", "588090", "159941", "513300", "511660"},
        )
        self.assertIn("相关性", rejected_reasons["588080"])
        self.assertIn("相关性", rejected_reasons["588090"])
        self.assertIn("费率", rejected_reasons["159941"])
        self.assertIn("相关性", rejected_reasons["513300"])
        self.assertIn("费率", rejected_reasons["511660"])
        # 打分成分只包含指数化指标，不含主动基金指标
        for item in first["pass"]:
            components = item["score_components"]
            self.assertIn("fee_rate_pct", components)
            self.assertNotIn("manager_tenure_years", components)
            self.assertTrue(0.0 <= item["score"] <= 100.0)
            self.assertIn("指数硬性门槛通过", item["pass_reasons"])
        self.assertEqual(len(first["correlation"]["codes"]), 20)
        self.assertEqual(len(first["correlation"]["matrix"]), 20)
        self.assertEqual(first["correlation"]["matrix"][0][0], 1.0)
        json.dumps(first, ensure_ascii=False)
        # 可选 4433 规则只在指数同类池内比较且不崩溃
        ranked = screen_funds(nav, metadata, config=config, rule="4433")
        self.assertEqual(ranked["rule"], "4433")
        self.assertEqual(ranked["scope"], "index_only")
        self.assertTrue(ranked["pass"])
        self.assertTrue(any("同类排名" in "；".join(item["reasons"]) for item in ranked["rejected"]))
        pool = build_fund_pool(first, top_n=5)
        self.assertEqual(pool["scope"], "index_only")
        self.assertEqual(pool["as_of"], "2026-12-31")
        self.assertEqual(set(pool["categories"]), set(INDEX_CATEGORIES))
        self.assertIn("config", pool)
        json.dumps(pool, ensure_ascii=False)

    def test_missing_nav_tolerated(self) -> None:
        dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(120)]
        nav = {
            "A": NavSeries(code="A", dates=dates, navs=[1.0 + 0.001 * i for i in range(120)]),
            "B": NavSeries(code="B", dates=dates, navs=[1.0 + 0.0005 * i for i in range(120)]),
        }
        config = copy.deepcopy(load_screening_config())
        config["min_history_days"] = 50
        metadata = [
            {
                "fund_code": code,
                "code": code,
                "name": f"指数{code}",
                "category": "红利指数",
                "sub_type": "上证红利",
                "is_index": True,
                "tracking_index": "上证红利指数",
                "index_name": "上证红利指数",
                "inception_date": "2015-01-01",
                "scale_billion": 20.0,
                "fee_rate_pct": 0.2,
                "tracking_error_pct": 0.4,
                "premium_discount_pct": 0.05,
                "turnover_pct": 50.0,
            }
            for code in ("A", "B", "C")
        ]
        result = screen_funds(nav, metadata, config=config, rule="4433")
        rejected = {item["fund_code"]: item for item in result["rejected"]}
        self.assertIn("C", rejected)
        self.assertTrue(any("缺少净值数据" in reason for reason in rejected["C"]["reasons"]))
        for item in result["pass"] + result["rejected"]:
            if item["fund_code"] in ("A", "B"):
                notes = item.get("ranking_notes") or []
                self.assertTrue(any("5y" in note for note in notes), notes)
        json.dumps(result, ensure_ascii=False)

    def test_correlation_dedup_keeps_higher_score(self) -> None:
        dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(80)]
        navs_ab = [1.0]
        for i in range(79):
            rate = 0.002 + (0.001 if i % 3 == 0 else -0.0005)
            navs_ab.append(navs_ab[-1] * (1.0 + rate))
        nav = {
            "A": NavSeries(code="A", dates=dates, navs=navs_ab),
            "B": NavSeries(code="B", dates=dates, navs=list(navs_ab)),
            "C": NavSeries(
                code="C",
                dates=dates,
                navs=[
                    1.0 + (0.01 if i % 2 == 0 else -0.01) + 0.0001 * i
                    for i in range(len(dates))
                ],
            ),
        }
        candidates = [
            {"fund_code": "A", "code": "A", "name": "A", "category": "红利指数", "score": 90.0, "reasons": [], "status": "pass"},
            {"fund_code": "B", "code": "B", "name": "B", "category": "红利指数", "score": 80.0, "reasons": [], "status": "pass"},
            {"fund_code": "C", "code": "C", "name": "C", "category": "红利指数", "score": 70.0, "reasons": [], "status": "pass"},
        ]
        config = load_screening_config()
        selected, removed, hints = deduplicate_by_correlation(candidates, nav, config)
        selected_codes = [item["fund_code"] for item in selected]
        self.assertEqual(selected_codes, ["A", "C"])
        self.assertEqual(len(removed), 1)
        self.assertEqual(removed[0]["fund_code"], "B")
        self.assertEqual(removed[0]["conflict_with"], "A")
        self.assertGreater(removed[0]["correlation"], 0.85)
        self.assertTrue(hints)
        self.assertEqual(candidates[1]["status"], "reject")
        self.assertTrue(any("相关性" in reason for reason in candidates[1]["reasons"]))
        config["correlation"]["enabled"] = False
        candidates2 = copy.deepcopy(candidates[:2])
        for item in candidates2:
            item["reasons"] = []
            item["status"] = "pass"
        selected2, removed2, _ = deduplicate_by_correlation(candidates2, nav, config)
        self.assertEqual(len(selected2), 2)
        self.assertEqual(removed2, [])

    def test_metrics_missing_and_calmar(self) -> None:
        dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(30)]
        series = NavSeries(code="X", dates=dates, navs=[1.0 + 0.01 * i for i in range(30)])
        metrics = compute_fund_metrics(series)
        self.assertEqual(metrics["history_days"], 30)
        self.assertIsNone(metrics["returns"]["5y"])
        self.assertIsNone(metrics["calmar"])
        volatile_dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(6)]
        volatile = NavSeries(
            code="V", dates=volatile_dates, navs=[1.0, 1.10, 1.05, 1.15, 1.08, 1.20]
        )
        volatile_metrics = compute_fund_metrics(volatile)
        self.assertGreater(volatile_metrics["max_drawdown"], 0.0)
        self.assertIsNotNone(volatile_metrics["calmar"])
        empty = compute_fund_metrics(NavSeries(code="Y", dates=[], navs=[]))
        self.assertEqual(empty["history_days"], 0)
        self.assertIsNone(empty["latest_nav"])


class TestScreeningCliAndPool(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "fund_portfolio", *args],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )

    def test_screen_cli_json_and_text(self) -> None:
        proc = self.run_cli(
            "screen",
            "--nav",
            str(UNIVERSE_NAV),
            "--meta",
            str(UNIVERSE_META),
            "--category",
            "海外指数",
            "--rule",
            "index_strict",
            "--top",
            "5",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["scope"], "index_only")
        self.assertEqual(result["rule"], "index_strict")
        self.assertEqual(result["as_of"], "2026-12-31")
        self.assertEqual(list(result["categories"].keys()), ["海外指数"])
        selected = result["categories"]["海外指数"]["selected"]
        self.assertEqual([item["fund_code"] for item in selected], ["513500", "513100"])
        rejected = {
            item["fund_code"]: item
            for item in result["categories"]["海外指数"]["rejected"]
        }
        self.assertIn("159941", rejected)
        self.assertTrue(any("费率" in reason for reason in rejected["159941"]["reasons"]))

        default_json = self.run_cli(
            "screen", "--nav", str(UNIVERSE_NAV), "--meta", str(UNIVERSE_META), "--json"
        )
        self.assertEqual(default_json.returncode, 0, default_json.stderr)
        default_result = json.loads(default_json.stdout)
        self.assertEqual(default_result["rule"], "index_strict")
        self.assertEqual(set(default_result["categories"]), set(INDEX_CATEGORIES))
        self.assertTrue(all(item["is_index"] for item in default_result["pass"] + default_result["rejected"]))
        self.assertNotIn("股票型", default_json.stdout)
        self.assertNotIn("混合型", default_json.stdout)

        text_proc = self.run_cli(
            "screen",
            "--nav",
            str(UNIVERSE_NAV),
            "--meta",
            str(UNIVERSE_META),
            "--rule",
            "index_strict",
            "--show-rejected",
        )
        self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
        for expected in (
            "指数基金筛选 / 基金池",
            "仅被动指数基金",
            "截至 2026-12-31",
            "红利ETF华泰柏瑞",
            "科创50ETF华夏",
            "指数硬性门槛通过",
            "被拒基金及原因",
            "跟踪误差",
            "折溢价",
            "免责声明",
        ):
            self.assertIn(expected, text_proc.stdout)
        self.assertNotIn("股票型", text_proc.stdout)
        self.assertNotIn("混合型", text_proc.stdout)

        bad_category = self.run_cli(
            "screen",
            "--nav",
            str(UNIVERSE_NAV),
            "--meta",
            str(UNIVERSE_META),
            "--category",
            "股票型",
        )
        self.assertEqual(bad_category.returncode, 2)
        bad_rule = self.run_cli(
            "screen", "--nav", str(UNIVERSE_NAV), "--meta", str(UNIVERSE_META), "--rule", "bad"
        )
        self.assertEqual(bad_rule.returncode, 2)

    def test_pool_export_to_index_models_and_analyze(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pool_path = Path(tmp) / "fund_pool.json"
            screen_proc = self.run_cli(
                "screen",
                "--nav",
                str(UNIVERSE_NAV),
                "--meta",
                str(UNIVERSE_META),
                "--rule",
                "index_strict",
                "--top",
                "5",
                "--out",
                str(pool_path),
            )
            self.assertEqual(screen_proc.returncode, 0, screen_proc.stderr)
            pool = json.loads(pool_path.read_text(encoding="utf-8"))
            self.assertEqual(pool["scope"], "index_only")
            self.assertEqual(pool["as_of"], "2026-12-31")
            self.assertEqual(len(pool["categories"]["红利指数"]), 4)
            self.assertEqual(len(pool["categories"]["创业板指数"]), 1)
            self.assertEqual(len(pool["categories"]["科创板指数"]), 1)
            self.assertEqual(len(pool["categories"]["海外指数"]), 2)
            self.assertEqual(len(pool["categories"]["债券指数"]), 4)
            self.assertEqual(len(pool["categories"]["货币指数"]), 2)
            self.assertEqual(len(pool["categories"]["黄金指数"]), 1)
            self.assertNotIn("A股宽基指数", pool["categories"])
            self.assertTrue(
                all(
                    item["is_index"] and item["category"] in INDEX_CATEGORIES
                    for items in pool["categories"].values()
                    for item in items
                )
            )

            expectations = {
                "6a": {"红利指数": 0.30, "债券指数": 0.60, "货币指数": 0.10},
                "10a": {"红利指数": 0.25, "海外指数": 0.35, "债券指数": 0.15, "货币指数": 0.10,
                        "创业板指数": 0.10, "科创板指数": 0.0, "黄金指数": 0.05},
                "10c": {"海外指数": 0.55, "红利指数": 0.25, "债券指数": 0.10, "货币指数": 0.05, "黄金指数": 0.05},
                "10d": {"海外指数": 0.70, "红利指数": 0.30, "债券指数": 0.0, "货币指数": 0.0},
            }
            for model_id, expected_cat in expectations.items():
                portfolio_path = Path(tmp) / f"{model_id}.json"
                model_proc = self.run_cli(
                    "models",
                    "--export",
                    model_id,
                    "--pool",
                    str(pool_path),
                    "--out",
                    str(portfolio_path),
                    "--json",
                )
                self.assertEqual(model_proc.returncode, 0, model_proc.stderr)
                exported = json.loads(model_proc.stdout)
                self.assertEqual(exported["model_id"], model_id)
                self.assertAlmostEqual(
                    sum(item["target_weight"] for item in exported["funds"]), 1.0, places=6
                )
                self.assertTrue(
                    all(item["category"] in INDEX_CATEGORIES for item in exported["funds"])
                )
                cat_weights = {cat: 0.0 for cat in INDEX_CATEGORIES}
                for item in exported["funds"]:
                    cat_weights[item["category"]] += item["target_weight"]
                for category, weight in expected_cat.items():
                    self.assertAlmostEqual(cat_weights[category], weight, places=6)
                analyze_proc = self.run_cli(
                    "analyze",
                    "--portfolio",
                    str(portfolio_path),
                    "--nav",
                    str(UNIVERSE_NAV),
                    "--json",
                )
                self.assertEqual(analyze_proc.returncode, 0, analyze_proc.stderr)
                analysis = json.loads(analyze_proc.stdout)
                if model_id == "6a":
                    self.assertEqual(analysis["portfolio"]["as_of"], "2026-12-31")
                else:
                    # 含海外指数的导出组合共同交易日截至 2026-12-30
                    self.assertEqual(analysis["portfolio"]["as_of"], "2026-12-30")
                self.assertIn(f"模型组合 {model_id}", analysis["portfolio"]["name"])

            # 10c/10d 子类精确映射：红利低波默认 021550.OF（原 512890 保留备选/对比）
            proc10c = self.run_cli(
                "models", "--export", "10c", "--pool", str(pool_path), "--json"
            )
            by_code = {item["code"]: item for item in json.loads(proc10c.stdout)["funds"]}
            self.assertAlmostEqual(by_code["513100"]["target_weight"], 0.25)
            self.assertAlmostEqual(by_code["513500"]["target_weight"], 0.30)
            self.assertAlmostEqual(by_code["021550.OF"]["target_weight"], 0.25)
            self.assertNotIn("512890", by_code)
            self.assertAlmostEqual(by_code["518880"]["target_weight"], 0.05)
            proc10d = self.run_cli(
                "models", "--export", "10d", "--pool", str(pool_path), "--json"
            )
            exported10d = json.loads(proc10d.stdout)["funds"]
            self.assertEqual(len(exported10d), 3)
            self.assertAlmostEqual(
                {item["code"]: item["target_weight"] for item in exported10d}["513500"],
                0.40,
            )

            bad_pool = copy.deepcopy(pool)
            bad_pool["categories"] = {cat: [] for cat in INDEX_CATEGORIES}
            bad_pool_path = Path(tmp) / "bad_pool.json"
            bad_pool_path.write_text(json.dumps(bad_pool, ensure_ascii=False), encoding="utf-8")
            bad_proc = self.run_cli(
                "models",
                "--export",
                "6a",
                "--pool",
                str(bad_pool_path),
                "--out",
                str(Path(tmp) / "x.json"),
            )
            self.assertEqual(bad_proc.returncode, 2)
            self.assertIn("错误", bad_proc.stderr)


class TestScreeningWeb(unittest.TestCase):
    def setUp(self) -> None:
        self.server = create_dashboard_server(
            load_portfolio(SAMPLE_PORTFOLIO),
            load_nav_csv(SAMPLE_NAV),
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

    def test_api_screen_and_errors(self) -> None:
        query = urllib.parse.urlencode({"category": "海外指数", "rule": "index_strict"})
        status, content_type, body = self.get("/api/screen?" + query)
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        payload = json.loads(body)
        self.assertEqual(payload["rule"], "index_strict")
        self.assertEqual(payload["scope"], "index_only")
        self.assertEqual(payload["as_of"], "2026-12-31")
        self.assertEqual(list(payload["categories"].keys()), ["海外指数"])
        selected = payload["categories"]["海外指数"]["selected"]
        self.assertEqual([item["fund_code"] for item in selected], ["513500", "513100"])
        rejected = payload["categories"]["海外指数"]["rejected"]
        self.assertTrue(any("费率" in "；".join(item["reasons"]) for item in rejected))

        status, _, body = self.get("/api/screen")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["rule"], "index_strict")
        self.assertEqual(set(payload["categories"]), set(INDEX_CATEGORIES))
        self.assertEqual(len(payload["pass"]), 15)
        self.assertEqual(len(payload["rejected"]), 5)
        self.assertEqual(len(payload["correlation"]["codes"]), 20)

        status, _, body = self.get("/api/screen?rule=bad")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        bad_cat = urllib.parse.urlencode({"category": "股票型"})
        status, _, body = self.get("/api/screen?" + bad_cat)
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

    def test_models_index_export_and_dashboard_model(self) -> None:
        query = urllib.parse.urlencode({"id": "10c", "pool": "1", "format": "dashboard"})
        status, _, body = self.get("/api/models/export?" + query)
        self.assertEqual(status, 200)
        dashboard = json.loads(body)
        self.assertTrue(dashboard["model"]["used_pool"])
        self.assertIn("模型组合 10c", dashboard["portfolio"]["name"])
        self.assertEqual(dashboard["portfolio"]["as_of"], "2026-12-30")
        codes = {row["code"] for row in dashboard["allocation"]["funds"]}
        self.assertTrue({"513100", "513500", "021550.OF"}.issubset(codes))
        self.assertTrue(
            all(row["category"] in INDEX_CATEGORIES for row in dashboard["allocation"]["funds"])
        )
        self.assertIn("rebalance", dashboard)

        query = urllib.parse.urlencode({"model_id": "6a", "pool": "1", "cash": "1000", "risk_free_rate": "0.02"})
        status, _, body = self.get("/api/dashboard?" + query)
        self.assertEqual(status, 200)
        model_dashboard = json.loads(body)
        self.assertIn("模型组合 6a", model_dashboard["portfolio"]["name"])
        self.assertEqual(model_dashboard["rebalance"]["mode"], "cash")
        self.assertAlmostEqual(model_dashboard["rebalance"]["summary"]["sell_total"], 0.0)

        status, _, body = self.get("/api/dashboard?model_id=missing")
        self.assertEqual(status, 404)
        self.assertIn("error", json.loads(body))

    def test_index_contains_screening_section(self) -> None:
        status, _, body = self.get("/")
        self.assertEqual(status, 200)
        for expected in (
            "选基 / 指数基金池",
            "screen-rule-filter",
            "screen-category-filter",
            "screen-results",
            "model-use-pool",
            "创业板指数（条件）",
            "科创板指数（条件）",
            "纳斯达克100",
            "红利ETF华泰柏瑞",
            "科创50ETF华夏",
        ):
            self.assertIn(expected, body)
        self.assertNotIn("股票型", body)
        self.assertNotIn("混合型", body)
        self.assertNotIn("经理年限", body)
        self.assertNotIn("<script src=", body)


if __name__ == "__main__":
    unittest.main()
