"""基金筛选 / 基金池测试：4433、硬门槛、缺数据、去重、打分、CLI 与 Web。"""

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

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.models import NavSeries
from fund_portfolio.model_portfolios import (
    ModelLibraryError,
    export_model_portfolio,
)
from fund_portfolio.screening import (
    CATEGORIES,
    build_fund_pool,
    compute_fund_metrics,
    deduplicate_by_correlation,
    evaluate_4433_ranking,
    evaluate_4433_strict,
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


class TestScreeningRanking(unittest.TestCase):
    def test_quantile_cutoff(self) -> None:
        self.assertEqual(quantile_cutoff(8, 0.25), 2)
        self.assertEqual(quantile_cutoff(8, 1 / 3), 3)
        self.assertEqual(quantile_cutoff(5, 0.25), 2)
        self.assertEqual(quantile_cutoff(4, 0.25), 1)
        self.assertEqual(quantile_cutoff(3, 1 / 3), 1)
        self.assertEqual(quantile_cutoff(1, 0.25), 1)
        self.assertEqual(quantile_cutoff(0, 0.25), 0)

    def test_4433_rank_thresholds(self) -> None:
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
        # 1/4 窗口 cutoff=2（8 只），rank 3 不通过；1/3 窗口 cutoff=3，rank 3 通过
        window_map = {item["window"]: item for item in third["windows"]}
        self.assertFalse(window_map["1y"]["passed"])
        self.assertEqual(window_map["1y"]["cutoff"], 2)
        self.assertTrue(window_map["3m"]["passed"])
        self.assertEqual(window_map["3m"]["cutoff"], 3)
        self.assertTrue(any("1y" in reason for reason in third["reasons"]))
        self.assertFalse(any("3m" in reason for reason in third["reasons"]))

    def test_4433_missing_window_is_skipped_with_note(self) -> None:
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
        self.assertEqual(five_year["rank"], None)

    def test_4433_no_available_window(self) -> None:
        config = load_screening_config()
        result = evaluate_4433_ranking("A", {"A": {}}, config)
        self.assertFalse(result["passed"])
        self.assertIn("无可用排名窗口", result["reasons"][0])


class TestHardFilters(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_screening_config()
        self.as_of = date(2025, 12, 31)
        self.medians = {
            "股票型": {"max_drawdown": 0.15, "sharpe": 0.5},
            "混合型": {"max_drawdown": 0.10, "sharpe": 0.5},
            "债券型": {"max_drawdown": 0.02, "sharpe": 1.0},
            "货币型": {"max_drawdown": 0.0, "sharpe": 1.0},
        }

    def base_candidate(self, **overrides: object) -> dict:
        candidate = {
            "fund_code": "T",
            "code": "T",
            "name": "测试基金",
            "category": "股票型",
            "sub_type": "宽基指数",
            "is_index": True,
            "tracking_index": "沪深300",
            "inception_date": "2015-01-01",
            "scale_billion": 20.0,
            "fee_rate_pct": 0.5,
            "manager_tenure_years": 6.0,
            "manager_fund_count": 5,
            "tracking_error_pct": 1.0,
            "institutional_holding_pct": 40.0,
            "metrics": {
                "history_days": 1000,
                "max_drawdown": 0.10,
                "sharpe": 0.8,
                "returns": {"1y": 0.1},
            },
        }
        candidate.update(overrides)
        return candidate

    def test_base_candidate_passes(self) -> None:
        self.assertEqual(
            evaluate_hard_filters(self.base_candidate(), self.medians, self.config, self.as_of),
            [],
        )

    def test_inception_and_history(self) -> None:
        young = self.base_candidate(inception_date="2023-06-01")
        reasons = evaluate_hard_filters(young, self.medians, self.config, self.as_of)
        self.assertTrue(any("成立时间不足" in reason for reason in reasons))
        short = self.base_candidate()
        short["metrics"]["history_days"] = 100
        reasons = evaluate_hard_filters(short, self.medians, self.config, self.as_of)
        self.assertTrue(any("历史净值数据不足" in reason for reason in reasons))
        missing_date = self.base_candidate(inception_date=None)
        self.assertTrue(
            any("缺少成立日期" in reason for reason in evaluate_hard_filters(missing_date, self.medians, self.config, self.as_of))
        )

    def test_scale_and_fee_limits(self) -> None:
        small = evaluate_hard_filters(self.base_candidate(scale_billion=1.5), self.medians, self.config, self.as_of)
        self.assertTrue(any("低于下限" in reason for reason in small))
        large = evaluate_hard_filters(self.base_candidate(scale_billion=60.0), self.medians, self.config, self.as_of)
        self.assertTrue(any("超过上限" in reason for reason in large))
        expensive = evaluate_hard_filters(self.base_candidate(fee_rate_pct=1.0), self.medians, self.config, self.as_of)
        self.assertTrue(any("费率" in reason for reason in expensive))

    def test_index_tracking_error_and_premium(self) -> None:
        bad_te = evaluate_hard_filters(self.base_candidate(tracking_error_pct=2.8), self.medians, self.config, self.as_of)
        self.assertTrue(any("跟踪误差" in reason for reason in bad_te))
        missing_te = evaluate_hard_filters(self.base_candidate(tracking_error_pct=None), self.medians, self.config, self.as_of)
        self.assertTrue(any("缺少跟踪误差" in reason for reason in missing_te))
        premium = evaluate_hard_filters(self.base_candidate(premium_discount_pct=1.2), self.medians, self.config, self.as_of)
        self.assertTrue(any("折溢价" in reason for reason in premium))

    def test_active_equity_and_mixed_requirements(self) -> None:
        active = self.base_candidate(
            is_index=False,
            sub_type="主动权益",
            tracking_index=None,
            tracking_error_pct=None,
            manager_tenure_years=3.2,
            manager_fund_count=12,
        )
        reasons = evaluate_hard_filters(active, self.medians, self.config, self.as_of)
        self.assertTrue(any("基金经理任职年限" in reason for reason in reasons))
        self.assertTrue(any("在管基金数" in reason for reason in reasons))
        bad_mdd = self.base_candidate(
            is_index=False,
            sub_type="主动权益",
            tracking_index=None,
            tracking_error_pct=None,
        )
        bad_mdd["metrics"]["max_drawdown"] = 0.50  # > max(median 0.15, threshold 0.45)
        self.assertTrue(
            any("最大回撤" in reason for reason in evaluate_hard_filters(bad_mdd, self.medians, self.config, self.as_of))
        )
        bad_sharpe = self.base_candidate(
            is_index=False,
            sub_type="主动权益",
            tracking_index=None,
            tracking_error_pct=None,
        )
        bad_sharpe["metrics"]["sharpe"] = -0.5
        self.assertTrue(
            any("夏普" in reason for reason in evaluate_hard_filters(bad_sharpe, self.medians, self.config, self.as_of))
        )
        # 阈值内或优于中位数任一即可通过
        threshold_ok = self.base_candidate(
            is_index=False,
            sub_type="主动权益",
            tracking_index=None,
            tracking_error_pct=None,
        )
        threshold_ok["metrics"]["max_drawdown"] = 0.40  # <= 0.45 阈值
        threshold_ok["metrics"]["sharpe"] = -0.1  # >= -0.2 阈值
        self.assertEqual(
            evaluate_hard_filters(threshold_ok, self.medians, self.config, self.as_of), []
        )
        mixed_bad = self.base_candidate(
            category="混合型",
            is_index=False,
            sub_type="平衡混合",
            tracking_index=None,
            tracking_error_pct=None,
            manager_tenure_years=2.0,
        )
        self.assertTrue(
            any(
                "基金经理任职年限" in reason
                for reason in evaluate_hard_filters(mixed_bad, self.medians, self.config, self.as_of)
            )
        )

    def test_bond_requirements_and_sub_type_preference(self) -> None:
        bond = self.base_candidate(
            category="债券型",
            is_index=False,
            sub_type="纯债",
            tracking_index=None,
            tracking_error_pct=None,
            fee_rate_pct=0.6,
            institutional_holding_pct=50.0,
        )
        bond["metrics"]["max_drawdown"] = 0.05
        self.assertEqual(
            evaluate_hard_filters(bond, self.medians, self.config, self.as_of), []
        )
        high_inst = copy.deepcopy(bond)
        high_inst["institutional_holding_pct"] = 85.0
        self.assertTrue(
            any("机构持有比例" in reason for reason in evaluate_hard_filters(high_inst, self.medians, self.config, self.as_of))
        )
        high_mdd = copy.deepcopy(bond)
        high_mdd["metrics"]["max_drawdown"] = 0.10
        self.assertTrue(
            any("最大回撤" in reason for reason in evaluate_hard_filters(high_mdd, self.medians, self.config, self.as_of))
        )
        high_fee = copy.deepcopy(bond)
        high_fee["fee_rate_pct"] = 0.95
        self.assertTrue(
            any("费率" in reason for reason in evaluate_hard_filters(high_fee, self.medians, self.config, self.as_of))
        )
        secondary = copy.deepcopy(bond)
        secondary["sub_type"] = "二级债"
        strict_cfg = copy.deepcopy(self.config)
        strict_cfg["bond"]["require_preferred_sub_type"] = True
        self.assertTrue(
            any(
                "子类型" in reason
                for reason in evaluate_hard_filters(secondary, self.medians, strict_cfg, self.as_of)
            )
        )

    def test_money_requirements_and_strict(self) -> None:
        money = self.base_candidate(
            category="货币型",
            is_index=False,
            sub_type="货币",
            tracking_index=None,
            tracking_error_pct=None,
            scale_billion=30.0,
            fee_rate_pct=0.3,
        )
        money["metrics"]["max_drawdown"] = 0.001
        self.assertEqual(
            evaluate_hard_filters(money, self.medians, self.config, self.as_of), []
        )
        small = copy.deepcopy(money)
        small["scale_billion"] = 10.0
        self.assertTrue(
            any("低于下限" in reason for reason in evaluate_hard_filters(small, self.medians, self.config, self.as_of))
        )
        expensive = copy.deepcopy(money)
        expensive["fee_rate_pct"] = 0.8
        self.assertTrue(
            any("费率" in reason for reason in evaluate_hard_filters(expensive, self.medians, self.config, self.as_of))
        )
        risky = copy.deepcopy(money)
        risky["metrics"]["max_drawdown"] = 0.02
        self.assertTrue(
            any("最大回撤" in reason for reason in evaluate_hard_filters(risky, self.medians, self.config, self.as_of))
        )
        short_tenure = copy.deepcopy(money)
        short_tenure["manager_tenure_years"] = 3.0
        strict_ok, strict_reasons = evaluate_4433_strict(short_tenure, self.config)
        self.assertFalse(strict_ok)
        self.assertTrue(any("严选" in reason for reason in strict_reasons))
        too_big = copy.deepcopy(money)
        too_big["scale_billion"] = 80.0
        strict_ok, strict_reasons = evaluate_4433_strict(too_big, self.config)
        self.assertFalse(strict_ok)
        self.assertTrue(any("规模" in reason for reason in strict_reasons))


class TestMissingDataDedupScoring(unittest.TestCase):
    def _synthetic_nav(self, days: int, codes: dict[str, float]) -> dict[str, NavSeries]:
        start = date(2024, 1, 1)
        dates: list[date] = []
        current = start
        while len(dates) < days:
            if current.weekday() < 5:
                dates.append(current)
            current += timedelta(days=1)
        result = {}
        for code, daily in codes.items():
            navs = [1.0]
            for _ in range(days - 1):
                navs.append(navs[-1] * (1.0 + daily))
            result[code] = NavSeries(code=code, dates=dates, navs=navs)
        return result

    def test_missing_nav_fund_is_rejected_without_crash(self) -> None:
        config = copy.deepcopy(load_screening_config())
        config["min_history_days"] = 50
        nav = self._synthetic_nav(120, {"A": 0.001, "B": 0.0005})
        metadata = [
            {
                "fund_code": "A",
                "code": "A",
                "name": "基金A",
                "category": "股票型",
                "sub_type": "宽基指数",
                "is_index": True,
                "tracking_index": "沪深300",
                "inception_date": "2015-01-01",
                "scale_billion": 20.0,
                "fee_rate_pct": 0.5,
                "manager_tenure_years": 6.0,
                "manager_fund_count": 3,
                "tracking_error_pct": 1.0,
            },
            {
                "fund_code": "B",
                "code": "B",
                "name": "基金B",
                "category": "股票型",
                "sub_type": "宽基指数",
                "is_index": True,
                "tracking_index": "中证500",
                "inception_date": "2015-01-01",
                "scale_billion": 10.0,
                "fee_rate_pct": 0.5,
                "manager_tenure_years": 6.0,
                "manager_fund_count": 3,
                "tracking_error_pct": 1.2,
            },
            {
                "fund_code": "C",
                "code": "C",
                "name": "无净值基金C",
                "category": "债券型",
                "sub_type": "纯债",
                "is_index": False,
                "inception_date": "2015-01-01",
                "scale_billion": 10.0,
                "fee_rate_pct": 0.5,
                "manager_tenure_years": 6.0,
                "manager_fund_count": 3,
                "institutional_holding_pct": 50.0,
            },
        ]
        result = screen_funds(
            nav, metadata, config=config, rule="4433"
        )
        # 无净值基金被拒且不会崩溃
        rejected = {item["fund_code"]: item for item in result["rejected"]}
        self.assertIn("C", rejected)
        self.assertTrue(any("缺少净值数据" in reason for reason in rejected["C"]["reasons"]))
        # 只有 120 天历史，A/B 的 2y/3y/5y 窗口缺失但应优雅跳过并记录 notes
        all_candidates = result["pass"] + result["rejected"]
        for item in all_candidates:
            if item["fund_code"] in ("A", "B"):
                notes = item.get("ranking_notes") or []
                self.assertTrue(any("5y" in note for note in notes))
        # 结果可 JSON 序列化
        json.dumps(result, ensure_ascii=False)

    def test_correlation_dedup_keeps_higher_score(self) -> None:
        dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(80)]
        # A/B 使用完全相同的非恒定收益路径，相关系数 = 1；C 为低相关震荡路径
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
            {"fund_code": "A", "code": "A", "name": "A", "category": "股票型", "score": 90.0, "reasons": [], "status": "pass"},
            {"fund_code": "B", "code": "B", "name": "B", "category": "股票型", "score": 80.0, "reasons": [], "status": "pass"},
            {"fund_code": "C", "code": "C", "name": "C", "category": "股票型", "score": 70.0, "reasons": [], "status": "pass"},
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
        # 关闭去重则全部保留
        config["correlation"]["enabled"] = False
        candidates2 = copy.deepcopy(candidates[:2])
        for item in candidates2:
            item["reasons"] = []
            item["status"] = "pass"
        selected2, removed2, _ = deduplicate_by_correlation(candidates2, nav, config)
        self.assertEqual(len(selected2), 2)
        self.assertEqual(removed2, [])

    def test_default_screening_results_and_deterministic_scores(self) -> None:
        config = load_screening_config()
        nav = load_nav_csv(UNIVERSE_NAV)
        metadata = load_fund_metadata(UNIVERSE_META)
        self.assertEqual(len(metadata), 28)
        first = screen_funds(nav, metadata, config=config, rule="4433")
        second = screen_funds(nav, metadata, config=config, rule="4433")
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
        self.assertEqual(selected_by_category["股票型"], ["510300", "900102"])
        self.assertEqual(selected_by_category["混合型"], ["600001"])
        self.assertEqual(selected_by_category["债券型"], ["700001", "700002"])
        self.assertEqual(selected_by_category["货币型"], ["800001"])
        # 被拒样本覆盖成立时间、规模、跟踪误差、经理年限、机构比例等
        rejected_reasons = {
            item["fund_code"]: "；".join(item["reasons"])
            for item in first["rejected"]
        }
        self.assertIn("成立时间不足", rejected_reasons["900103"])
        self.assertIn("规模", rejected_reasons["700005"])
        self.assertIn("跟踪误差", rejected_reasons["512100"])
        self.assertIn("基金经理任职年限", rejected_reasons["900101"])
        self.assertIn("机构持有比例", rejected_reasons["700003"])
        self.assertIn("费率", rejected_reasons["800004"])
        # all 规则触发组合层相关性去重：与 510300 高相关的低分基金被剔除，保留高分者
        all_result = screen_funds(nav, metadata, config=config, rule="all")
        removed = all_result["dedup"]["removed"]
        self.assertTrue(removed)
        self.assertTrue(any(item["conflict_with"] == "510300" for item in removed))
        all_selected_codes = {
            item["fund_code"]
            for group in all_result["categories"].values()
            for item in group["selected"]
        }
        self.assertIn("510300", all_selected_codes)
        for removed_item in removed:
            self.assertNotIn(removed_item["fund_code"], all_selected_codes)
        self.assertEqual(len(all_result["correlation"]["codes"]), 28)
        self.assertEqual(len(all_result["correlation"]["matrix"]), 28)
        self.assertEqual(all_result["correlation"]["matrix"][0][0], 1.0)
        # 所有通过原因/被拒原因与得分均在输出中
        for item in first["pass"]:
            self.assertTrue(item["pass_reasons"])
            self.assertGreaterEqual(item["score"], 0.0)
            self.assertLessEqual(item["score"], 100.0)
            self.assertTrue(item["score_components"])
        # pool 导出按类别包含配置与指标
        pool = build_fund_pool(first, top_n=5)
        self.assertEqual(pool["rule"], "4433")
        self.assertIn("config", pool)
        self.assertEqual(
            set(pool["categories"]),
            {"股票型", "混合型", "债券型", "货币型"},
        )
        json.dumps(pool, ensure_ascii=False)

    def test_metrics_missing_and_calmar(self) -> None:
        dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(30)]
        series = NavSeries(code="X", dates=dates, navs=[1.0 + 0.01 * i for i in range(30)])
        metrics = compute_fund_metrics(series)
        self.assertEqual(metrics["history_days"], 30)
        self.assertIsNone(metrics["returns"]["5y"])
        # 单调上涨无回撤时 Calmar 无定义
        self.assertIsNone(metrics["calmar"])
        volatile_dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(6)]
        volatile = NavSeries(
            code="V",
            dates=volatile_dates,
            navs=[1.0, 1.10, 1.05, 1.15, 1.08, 1.20],
        )
        volatile_metrics = compute_fund_metrics(volatile)
        self.assertIsNotNone(volatile_metrics["max_drawdown"])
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
            "股票型",
            "--rule",
            "4433_strict",
            "--top",
            "5",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(list(result["categories"].keys()), ["股票型"])
        selected = result["categories"]["股票型"]["selected"]
        self.assertEqual([item["fund_code"] for item in selected], ["510300", "900102"])
        self.assertIn("metrics", selected[0])
        self.assertIn("returns", selected[0]["metrics"])
        rejected = {item["fund_code"]: item for item in result["categories"]["股票型"]["rejected"]}
        self.assertIn("512100", rejected)
        self.assertTrue(any("跟踪误差" in reason for reason in rejected["512100"]["reasons"]))

        text_proc = self.run_cli(
            "screen",
            "--nav",
            str(UNIVERSE_NAV),
            "--meta",
            str(UNIVERSE_META),
            "--rule",
            "4433_strict",
            "--show-rejected",
        )
        self.assertEqual(text_proc.returncode, 0, text_proc.stderr)
        for expected in (
            "基金筛选 / 基金池",
            "示例沪深300ETF联接A",
            "示例消费行业股票A",
            "被拒基金及原因",
            "免责声明",
        ):
            self.assertIn(expected, text_proc.stdout)

        bad_category = self.run_cli(
            "screen",
            "--nav",
            str(UNIVERSE_NAV),
            "--meta",
            str(UNIVERSE_META),
            "--category",
            "不存在",
        )
        self.assertEqual(bad_category.returncode, 2)
        self.assertIn("未知基金类别", bad_category.stderr)

    def test_pool_export_to_models_and_analyze(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pool_path = Path(tmp) / "fund_pool.json"
            screen_proc = self.run_cli(
                "screen",
                "--nav",
                str(UNIVERSE_NAV),
                "--meta",
                str(UNIVERSE_META),
                "--rule",
                "4433_strict",
                "--top",
                "5",
                "--out",
                str(pool_path),
            )
            self.assertEqual(screen_proc.returncode, 0, screen_proc.stderr)
            pool = json.loads(pool_path.read_text(encoding="utf-8"))
            self.assertEqual(len(pool["categories"]["股票型"]), 2)
            self.assertEqual(len(pool["categories"]["债券型"]), 2)

            portfolio_path = Path(tmp) / "6a.json"
            model_proc = self.run_cli(
                "models",
                "--export",
                "6a",
                "--pool",
                str(pool_path),
                "--out",
                str(portfolio_path),
            )
            self.assertEqual(model_proc.returncode, 0, model_proc.stderr)
            self.assertTrue(portfolio_path.exists())
            portfolio = load_portfolio(portfolio_path)
            self.assertAlmostEqual(sum(f.target_weight for f in portfolio.funds), 1.0, places=6)
            category_weights = {"股票型": 0.0, "混合型": 0.0, "债券型": 0.0, "货币型": 0.0}
            for fund in portfolio.funds:
                category_weights[fund.category] += fund.target_weight
                self.assertLessEqual(fund.target_weight, 0.35 + 1e-6)
                self.assertGreater(fund.shares or 0.0, 0.0)
            self.assertAlmostEqual(category_weights["股票型"], 0.20, places=6)
            self.assertAlmostEqual(category_weights["混合型"], 0.10, places=6)
            self.assertAlmostEqual(category_weights["债券型"], 0.60, places=6)
            self.assertAlmostEqual(category_weights["货币型"], 0.10, places=6)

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
            self.assertIn("模型组合 6a", analysis["portfolio"]["name"])
            self.assertEqual(len(analysis["allocation"]["funds"]), 6)

            # 10a 股票型 70% 在基金池两只股票中按上限 35% 分配
            portfolio_10a = Path(tmp) / "10a.json"
            proc_10a = self.run_cli(
                "models",
                "--export",
                "10a",
                "--pool",
                str(pool_path),
                "--out",
                str(portfolio_10a),
                "--json",
            )
            self.assertEqual(proc_10a.returncode, 0, proc_10a.stderr)
            exported_10a = json.loads(proc_10a.stdout)
            self.assertTrue(all(item["target_weight"] <= 0.35 + 1e-6 for item in exported_10a["funds"]))
            self.assertAlmostEqual(
                sum(item["target_weight"] for item in exported_10a["funds"]), 1.0, places=6
            )

            # 缺少类别的基金池给出清晰错误
            bad_pool = copy.deepcopy(pool)
            bad_pool["categories"]["混合型"] = []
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
            self.assertIn("基金池缺少类别", bad_proc.stderr)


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
        query = urllib.parse.urlencode({"category": "股票型", "rule": "4433_strict"})
        status, content_type, body = self.get("/api/screen?" + query)
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        payload = json.loads(body)
        self.assertEqual(payload["rule"], "4433_strict")
        self.assertEqual(list(payload["categories"].keys()), ["股票型"])
        selected = payload["categories"]["股票型"]["selected"]
        self.assertEqual([item["fund_code"] for item in selected], ["510300", "900102"])
        rejected = payload["categories"]["股票型"]["rejected"]
        self.assertTrue(rejected)
        self.assertTrue(all(item["reasons"] for item in rejected))

        status, _, body = self.get("/api/screen")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(set(payload["categories"]), set(CATEGORIES))
        self.assertEqual(len(payload["correlation"]["codes"]), 28)

        status, _, body = self.get("/api/screen?rule=bad")
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        query_bad_cat = urllib.parse.urlencode({"category": "不存在"})
        status, _, body = self.get("/api/screen?" + query_bad_cat)
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))

    def test_models_pool_export_and_dashboard_model(self) -> None:
        status, _, body = self.get("/api/models/export?id=6a&pool=1&format=dashboard")
        self.assertEqual(status, 200)
        dashboard = json.loads(body)
        self.assertTrue(dashboard["model"]["used_pool"])
        self.assertIn("模型组合 6a", dashboard["portfolio"]["name"])
        self.assertEqual(len(dashboard["allocation"]["funds"]), 6)
        self.assertIn("rebalance", dashboard)
        # 池生成的组合包含四类基金
        categories = {row["category"] for row in dashboard["allocation"]["funds"]}
        self.assertEqual(categories, set(CATEGORIES))

        status, _, body = self.get("/api/dashboard?model_id=6a&pool=1&cash=1000&risk_free_rate=0.02")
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
            "选基 / 基金池",
            "screen-rule-filter",
            "screen-category-filter",
            "screen-results",
            "model-use-pool",
            "示例沪深300ETF联接A",
        ):
            self.assertIn(expected, body)
        self.assertNotIn("<script src=", body)


if __name__ == "__main__":
    unittest.main()
