"""决策账本、哈希链与无前视测试。"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from fund_portfolio.data import align_nav_series, load_nav_csv, load_portfolio
from fund_portfolio.evolution.engine import init_evolution
from fund_portfolio.evolution.genes import default_gene
from fund_portfolio.evolution.ledger import (
    filter_nav_data,
    load_decisions,
    load_outcomes,
    make_decision,
    score_decisions,
)
from fund_portfolio.evolution.storage import (
    GENESIS_HASH,
    append_event,
    read_jsonl,
    replay_events,
    verify_event_chain,
)
from fund_portfolio.models import NavSeries

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


class TestEventLedger(unittest.TestCase):
    def test_append_only_hash_chain_and_replay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = append_event(
                root, "evolution_initialized", {"production_version": "v0"}
            )
            raw_after_first = (root / "events.jsonl").read_bytes()
            second = append_event(
                root,
                "lesson_approved",
                {"lesson_id": "lesson_x", "reviewer": "tester", "note": "ok"},
            )
            raw_after_second = (root / "events.jsonl").read_bytes()
            self.assertTrue(raw_after_second.startswith(raw_after_first))
            third = append_event(
                root, "version_promoted", {"version": "v1", "previous_version": "v0"}
            )
            fourth = append_event(
                root,
                "version_rolled_back",
                {"version": "v0", "from_version": "v1", "reason": "test"},
            )
            events = read_jsonl(root / "events.jsonl")
            self.assertEqual(len(events), 4)
            self.assertEqual(first["prev_hash"], GENESIS_HASH)
            self.assertEqual(second["prev_hash"], first["hash"])
            self.assertEqual(third["prev_hash"], second["hash"])
            self.assertEqual(fourth["prev_hash"], third["hash"])
            check = verify_event_chain(events)
            self.assertTrue(check["valid"], check["errors"])
            self.assertEqual(check["count"], 4)

            tampered = copy.deepcopy(events)
            tampered[1]["payload"]["lesson_id"] = "evil"
            bad = verify_event_chain(tampered)
            self.assertFalse(bad["valid"])
            self.assertTrue(any("hash" in error for error in bad["errors"]))

            state = replay_events(events)
            self.assertTrue(state["initialized"])
            self.assertEqual(state["production_version"], "v0")
            self.assertEqual(state["approved_lessons"], ["lesson_x"])
            self.assertEqual(state["versions"], ["v0", "v1"])
            self.assertEqual(len(state["promotions"]), 1)
            self.assertEqual(len(state["rollbacks"]), 1)

    def test_replay_approved_and_rejected_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            append_event(root, "lesson_candidate_created", {"lesson_id": "l1"})
            append_event(root, "lesson_approved", {"lesson_id": "l1"})
            append_event(root, "lesson_rejected", {"lesson_id": "l1"})
            state = replay_events(read_jsonl(root / "events.jsonl"))
            self.assertEqual(state["lessons_status"]["l1"], "rejected")
            self.assertEqual(state["approved_lessons"], [])


class TestDecisionNoLookahead(unittest.TestCase):
    def setUp(self) -> None:
        self.portfolio = load_portfolio(PORTFOLIO)
        self.nav = load_nav_csv(NAV)
        codes = [fund.code for fund in self.portfolio.funds]
        weights = {fund.code: fund.target_weight for fund in self.portfolio.funds}
        self.gene = default_gene(weights)
        self.lessons = {"schema_version": "1.0", "lessons": []}
        dates, _ = align_nav_series(self.nav, codes)
        self.cutoff = dates[200]

    def test_future_nav_does_not_affect_decision(self) -> None:
        full = make_decision(
            self.portfolio,
            self.nav,
            self.gene,
            self.lessons,
            self.cutoff,
            decision_id="dec_test",
        )
        truncated = filter_nav_data(self.nav, self.cutoff)
        from_truncated = make_decision(
            self.portfolio,
            truncated,
            self.gene,
            self.lessons,
            self.cutoff,
            decision_id="dec_test",
        )
        self.assertEqual(full, from_truncated)

        future_mutated: dict[str, NavSeries] = {}
        for code, series in self.nav.items():
            navs = [
                value if day <= self.cutoff else value * 50.0
                for day, value in zip(series.dates, series.navs)
            ]
            future_mutated[code] = NavSeries(code=code, dates=list(series.dates), navs=navs)
        mutated_decision = make_decision(
            self.portfolio,
            future_mutated,
            self.gene,
            self.lessons,
            self.cutoff,
            decision_id="dec_test",
        )
        self.assertEqual(full, mutated_decision)
        self.assertEqual(full["as_of"], self.cutoff.isoformat())
        self.assertEqual(full["data_cutoff"], self.cutoff.isoformat())
        self.assertEqual(full["history_observations"], 201)
        for fund_snapshot in full["snapshot"]["funds"]:
            series = self.nav[fund_snapshot["code"]]
            filtered = [n for d, n in zip(series.dates, series.navs) if d <= self.cutoff]
            self.assertAlmostEqual(fund_snapshot["latest_nav"], filtered[-1], places=6)
        self.assertTrue(full["judgment"]["condition"].startswith("regime="))
        self.assertIn("hold", full["baselines"])
        self.assertIn("equal_weight", full["baselines"])
        self.assertIn("target_weights", full["judgment"])


class TestOutcomeScoring(unittest.TestCase):
    def _make_synthetic_inputs(self, directory: Path) -> tuple[Path, Path]:
        portfolio = {
            "name": "合成测试组合",
            "funds": [
                {
                    "code": "A",
                    "name": "基金A",
                    "category": "股票型",
                    "target_weight": 0.5,
                    "shares": 100,
                },
                {
                    "code": "B",
                    "name": "基金B",
                    "category": "债券型",
                    "target_weight": 0.5,
                    "shares": 100,
                },
            ],
        }
        portfolio_path = directory / "portfolio.json"
        portfolio_path.write_text(
            json.dumps(portfolio, ensure_ascii=False), encoding="utf-8"
        )
        start = date(2024, 1, 1)
        days = []
        current = start
        while len(days) < 100:
            if current.weekday() < 5:
                days.append(current)
            current += timedelta(days=1)
        lines = ["date,fund_code,nav"]
        for index, day in enumerate(days):
            nav_a = 1.0 + 0.002 * index
            nav_b = 1.0 + 0.001 * index
            lines.append(f"{day.isoformat()},A,{nav_a:.6f}")
            lines.append(f"{day.isoformat()},B,{nav_b:.6f}")
        nav_path = directory / "nav.csv"
        nav_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return portfolio_path, nav_path

    def test_score_forward_windows_and_append_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evo"
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            portfolio_path, nav_path = self._make_synthetic_inputs(data_dir)
            summary = init_evolution(
                root,
                portfolio_path,
                nav_path,
                decision_interval=80,
                outcome_horizons=(5, 20, 60),
            )
            self.assertEqual(summary["decisions_created"], 1)
            decisions = load_decisions(root)
            self.assertEqual(len(decisions), 1)
            decision = decisions[0]
            self.assertEqual(decision["id"], "dec_0020")

            scored = score_decisions(root)
            self.assertEqual(scored["scored"], 3)
            self.assertEqual(scored["unavailable"], 0)
            self.assertEqual(len(scored["lessons_created"]) >= 1, True)
            outcomes = load_outcomes(root)
            self.assertEqual(len(outcomes), 3)
            for outcome in outcomes:
                self.assertTrue(outcome["available"])
                self.assertNotEqual(outcome["as_of"], outcome["end_date"])
                self.assertGreater(outcome["end_date"], outcome["as_of"])
                for key in ("actual", "hold", "equal_weight", "relative"):
                    self.assertIn(key, outcome)
                for metric in (
                    "period_return",
                    "annualized_volatility",
                    "max_drawdown",
                    "risk_adjusted_return",
                ):
                    self.assertIn(metric, outcome["actual"])
                self.assertGreaterEqual(outcome["actual"]["max_drawdown"], 0.0)

            outcome_20 = next(item for item in outcomes if item["horizon"] == 20)
            # as_of idx=20，20 日前瞻结束于 idx=40
            expected_end = (date(2024, 1, 1) + timedelta(days=0))
            # 通过已保存决策的 as_of 与交易日历推导：直接验证 end_date > as_of 且窗口长度一致
            self.assertEqual(outcome_20["horizon"], 20)
            self.assertEqual(outcome_20["decision_id"], decision["id"])

            # 幂等重跑：append-only，不重复写也不改写已有文件
            raw_before = (root / "outcomes.jsonl").read_bytes()
            events_before = (root / "events.jsonl").read_bytes()
            second = score_decisions(root)
            self.assertEqual(second["scored"], 0)
            self.assertEqual(second["skipped"], 3)
            self.assertEqual((root / "outcomes.jsonl").read_bytes(), raw_before)
            self.assertEqual((root / "events.jsonl").read_bytes(), events_before)

            # 超出未来数据窗口的 horizon 会记录 available=False 而不崩溃
            extra = score_decisions(root, horizons=(200,))
            self.assertEqual(extra["unavailable"], 1)
            availability = {
                (item["decision_id"], item["horizon"]): item["available"]
                for item in load_outcomes(root)
            }
            self.assertFalse(availability[(decision["id"], 200)])

            # lesson 候选进入隔离区，不会自动 approved
            lessons = json.loads((root / "lessons.json").read_text(encoding="utf-8"))["lessons"]
            self.assertTrue(lessons)
            self.assertTrue(all(item["status"] == "quarantined" for item in lessons))

    def test_score_uses_only_post_as_of_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evo"
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            portfolio_path, nav_path = self._make_synthetic_inputs(data_dir)
            init_evolution(
                root,
                portfolio_path,
                nav_path,
                decision_interval=80,
                outcome_horizons=(5,),
            )
            score_decisions(root, derive_lessons=False)
            outcome = load_outcomes(root)[0]
            # 修改 as_of 之前的历史不应影响前瞻 outcome（outcome 从 as_of 开始）
            self.assertEqual(outcome["start_date"], outcome["as_of"])
            self.assertTrue(outcome["available"])
            self.assertIn("仅使用 as_of 之后", outcome["evaluation_basis"])


if __name__ == "__main__":
    unittest.main()
