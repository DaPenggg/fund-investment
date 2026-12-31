"""经验隔离区、证据门控与审批生效测试。"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.evolution.gate import (
    DEFAULT_GATE_CONFIG,
    active_lessons,
    apply_lessons_to_weights,
    approve_lesson,
    evaluate_gate,
    load_lessons,
    reject_lesson,
    save_lessons,
)
from fund_portfolio.evolution.genes import default_gene
from fund_portfolio.evolution.ledger import make_decision
from fund_portfolio.evolution.storage import read_jsonl, write_json_atomic

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


def passing_lesson(lesson_id: str = "lesson_pass") -> dict:
    return {
        "schema_version": "1.0",
        "id": lesson_id,
        "created_at": "2024-01-01T00:00:00+00:00",
        "status": "quarantined",
        "title": "测试候选",
        "description": "test",
        "rule": {
            "type": "regime_blend",
            "regimes": [],
            "blend_to": "equal_weight",
            "blend_fraction": 0.5,
            "action": "blend_to_equal_weight",
            "confidence_delta": -0.1,
        },
        "evidence": {
            "independent_signals": 20,
            "regimes_covered": ["bull_lowvol", "bear_highvol"],
            "post_cost_risk_adjusted_improvement": 0.1,
            "max_drawdown_worsened": False,
            "out_of_sample_confirmed": True,
        },
        "gate": {},
        "reviewed_at": None,
        "reviewed_by": None,
        "review_note": "",
    }


class TestGate(unittest.TestCase):
    def test_passing_lesson(self) -> None:
        result = evaluate_gate(passing_lesson(), DEFAULT_GATE_CONFIG)
        self.assertTrue(result["passed"])
        self.assertEqual(result["failures"], [])
        for key in (
            "min_signals",
            "min_regimes",
            "risk_adjusted_improvement",
            "max_drawdown_not_worse",
            "out_of_sample_confirmed",
        ):
            self.assertTrue(result["checks"][key])

    def test_each_failure_condition_has_reason(self) -> None:
        cases = [
            ("independent_signals", 19, "独立信号数"),
            ("regimes_covered", ["bull_lowvol"], "覆盖市场状态数"),
            ("post_cost_risk_adjusted_improvement", 0.0, "风险调整收益提升"),
            ("post_cost_risk_adjusted_improvement", -0.2, "风险调整收益提升"),
            ("max_drawdown_worsened", True, "最大回撤恶化"),
            ("out_of_sample_confirmed", False, "样本外确认"),
        ]
        for field, value, expected_reason in cases:
            lesson = passing_lesson()
            lesson["evidence"][field] = value
            result = evaluate_gate(lesson)
            self.assertFalse(result["passed"], field)
            self.assertTrue(
                any(expected_reason in reason for reason in result["failures"]),
                result["failures"],
            )

    def test_multiple_failures_and_config_override(self) -> None:
        lesson = passing_lesson()
        lesson["evidence"].update(
            {
                "independent_signals": 2,
                "regimes_covered": ["bull_lowvol"],
                "post_cost_risk_adjusted_improvement": -1.0,
                "max_drawdown_worsened": True,
                "out_of_sample_confirmed": False,
            }
        )
        result = evaluate_gate(lesson)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["failures"]), 5)
        relaxed = {
            "min_signals": 2,
            "min_regimes": 1,
            "min_risk_adjusted_improvement": -2.0,
            "require_max_drawdown_not_worse": False,
            "require_out_of_sample": False,
        }
        self.assertTrue(evaluate_gate(lesson, relaxed)["passed"])
        # 缺失回撤/样本外字段时 fail-closed
        bare = passing_lesson()
        bare["evidence"].pop("max_drawdown_worsened")
        bare["evidence"].pop("out_of_sample_confirmed")
        self.assertFalse(evaluate_gate(bare)["passed"])


class TestLessonLifecycle(unittest.TestCase):
    def _make_root(self, directory: Path, lessons: list[dict]) -> Path:
        root = directory / "root"
        root.mkdir()
        write_json_atomic(
            root / "meta.json",
            {"gate_config": DEFAULT_GATE_CONFIG},
        )
        save_lessons(root, {"schema_version": "1.0", "lessons": lessons})
        return root

    def test_quarantined_cannot_affect_weights_until_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_root(
                Path(tmp),
                [passing_lesson("lesson_pass"), passing_lesson("lesson_reject")],
            )
            state = load_lessons(root)
            self.assertEqual(active_lessons(state), [])
            base = {"A": 0.7, "B": 0.3}
            current = {"A": 0.6, "B": 0.4}
            result = apply_lessons_to_weights(base, current, "bull_lowvol", state)
            self.assertEqual(result["weights"], base)
            self.assertEqual(result["applied_lessons"], [])

            with self.assertRaises(ValueError):
                approve_lesson(root, "missing_id")

            approved = approve_lesson(root, "lesson_pass", reviewer="tester", note="ok")
            self.assertEqual(approved["status"], "approved")
            state = load_lessons(root)
            self.assertEqual([item["id"] for item in active_lessons(state)], ["lesson_pass"])
            result = apply_lessons_to_weights(base, current, "bull_lowvol", state)
            self.assertEqual(result["applied_lessons"], ["lesson_pass"])
            # 50% 向等权 0.5/0.5 倾斜
            self.assertAlmostEqual(result["weights"]["A"], 0.6)
            self.assertAlmostEqual(result["weights"]["B"], 0.4)

            rejected = reject_lesson(root, "lesson_reject", reviewer="tester", note="no")
            self.assertEqual(rejected["status"], "rejected")
            state = load_lessons(root)
            result2 = apply_lessons_to_weights(base, current, "bull_lowvol", state)
            self.assertEqual(result2["applied_lessons"], ["lesson_pass"])
            events = read_jsonl(root / "events.jsonl")
            types = [event["type"] for event in events]
            self.assertIn("lesson_approved", types)
            self.assertIn("lesson_rejected", types)
            with self.assertRaises(ValueError):
                approve_lesson(root, "lesson_pass")

    def test_failed_gate_cannot_be_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lesson = passing_lesson("lesson_fail")
            lesson["evidence"]["independent_signals"] = 3
            root = self._make_root(Path(tmp), [lesson])
            with self.assertRaises(ValueError) as ctx:
                approve_lesson(root, "lesson_fail")
            self.assertIn("门控未通过", str(ctx.exception))
            self.assertEqual(load_lessons(root)["lessons"][0]["status"], "quarantined")
            self.assertFalse((root / "events.jsonl").exists())

    def test_approved_lesson_affects_new_decision_but_quarantined_does_not(self) -> None:
        portfolio = load_portfolio(PORTFOLIO)
        nav = load_nav_csv(NAV)
        weights = {fund.code: fund.target_weight for fund in portfolio.funds}
        gene = default_gene(weights)
        as_of = "2025-01-02"
        empty_state = {"schema_version": "1.0", "lessons": []}
        base_decision = make_decision(portfolio, nav, gene, empty_state, as_of, "d0")

        quarantined_state = {
            "schema_version": "1.0",
            "lessons": [passing_lesson("lesson_q")],
        }
        q_decision = make_decision(portfolio, nav, gene, quarantined_state, as_of, "d1")
        self.assertEqual(
            q_decision["judgment"]["target_weights"],
            base_decision["judgment"]["target_weights"],
        )
        self.assertEqual(q_decision["approved_lessons"], [])
        self.assertEqual(q_decision["applied_lessons"], [])

        approved_state = copy.deepcopy(quarantined_state)
        approved_state["lessons"][0]["status"] = "approved"
        a_decision = make_decision(portfolio, nav, gene, approved_state, as_of, "d2")
        self.assertEqual(a_decision["approved_lessons"], ["lesson_q"])
        self.assertEqual(a_decision["applied_lessons"], ["lesson_q"])
        self.assertNotEqual(
            a_decision["judgment"]["target_weights"],
            base_decision["judgment"]["target_weights"],
        )
        self.assertIn("blend_to_equal_weight", a_decision["judgment"]["action"])
        self.assertLess(
            a_decision["judgment"]["confidence"],
            base_decision["judgment"]["confidence"],
        )


if __name__ == "__main__":
    unittest.main()
