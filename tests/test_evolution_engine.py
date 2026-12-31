"""进化引擎、晋升/回滚、Meta-evolution 与 CLI 端到端测试。"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from fund_portfolio.evolution.engine import (
    check_acceptance,
    init_evolution,
    load_production,
    promote_version,
    rollback_version,
    run_evolution,
)
from fund_portfolio.evolution.genes import DEFAULT_META_GENOME, default_gene
from fund_portfolio.evolution.storage import (
    append_event,
    read_json,
    read_jsonl,
    replay_events,
    verify_ledger,
    verify_event_chain,
    write_json_atomic,
)

ROOT = Path(__file__).resolve().parent.parent


def make_constant_inputs(directory: Path) -> tuple[Path, Path]:
    portfolio = {
        "name": "恒定净值测试组合",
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
    portfolio_path.write_text(json.dumps(portfolio, ensure_ascii=False), encoding="utf-8")
    start = date(2024, 1, 1)
    days: list[date] = []
    current = start
    while len(days) < 120:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    lines = ["date,fund_code,nav"]
    for day in days:
        lines.append(f"{day.isoformat()},A,1.0")
        lines.append(f"{day.isoformat()},B,1.0")
    nav_path = directory / "nav.csv"
    nav_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return portfolio_path, nav_path


def make_eval(val_sharpe: float, val_mdd: float, hold_sharpe: float, hold_mdd: float) -> dict:
    return {
        "train": {"metrics": {}},
        "validation": {
            "metrics": {
                "risk_adjusted_return": val_sharpe,
                "max_drawdown": val_mdd,
            }
        },
        "holdout": {
            "metrics": {
                "risk_adjusted_return": hold_sharpe,
                "max_drawdown": hold_mdd,
            }
        },
    }


class TestAcceptanceAndVersions(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.data_dir = self.base / "data"
        self.data_dir.mkdir()
        self.portfolio_path, self.nav_path = make_constant_inputs(self.data_dir)
        self.root = self.base / "evo"
        init_evolution(
            self.root,
            self.portfolio_path,
            self.nav_path,
            decision_interval=40,
            outcome_horizons=(5, 20),
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_acceptance_criteria(self) -> None:
        production = make_eval(1.0, 0.05, 0.8, 0.08)
        self.assertEqual(
            check_acceptance(make_eval(1.2, 0.04, 0.9, 0.07), production), []
        )
        # 验证集收益必须严格提升
        self.assertTrue(
            any(
                "验证集风险调整收益未提升" in reason
                for reason in check_acceptance(make_eval(1.0, 0.04, 0.9, 0.07), production)
            )
        )
        self.assertTrue(
            any(
                "验证集最大回撤恶化" in reason
                for reason in check_acceptance(make_eval(1.2, 0.06, 0.9, 0.07), production)
            )
        )
        self.assertTrue(
            any(
                "留出集风险调整收益恶化" in reason
                for reason in check_acceptance(make_eval(1.2, 0.04, 0.7, 0.07), production)
            )
        )
        self.assertTrue(
            any(
                "留出集最大回撤恶化" in reason
                for reason in check_acceptance(make_eval(1.2, 0.04, 0.9, 0.09), production)
            )
        )

    def test_promote_rollback_and_candidate_promotion(self) -> None:
        production = load_production(self.root)
        self.assertEqual(production["version"], "v0")
        base_gene = production["gene"]
        gene_v1 = copy.deepcopy(base_gene)
        gene_v1["version"] = "v1"
        gene_v1["parent"] = "v0"
        gene_v1["rebalance_threshold"] = 0.06
        snapshot_v1 = {
            "schema_version": "1.0",
            "version": "v1",
            "parent": "v0",
            "created_at": "2024-06-01T00:00:00+00:00",
            "source": "test",
            "change_summary": "rebalance_threshold 0.05→0.06",
            "changes": {"rebalance_threshold": {"old": 0.05, "new": 0.06}},
            "gene": gene_v1,
            "metrics": {},
            "lineage": {"generation": 1, "seed": 1, "parents": [], "mutation": "test"},
        }
        write_json_atomic(self.root / "versions" / "v1.json", snapshot_v1)
        new_prod = promote_version(self.root, "v1", reviewer="tester", note="manual")
        self.assertEqual(new_prod["version"], "v1")
        self.assertEqual(load_production(self.root)["version"], "v1")
        self.assertEqual(
            read_json(self.root / "genes.json")["active_gene"]["rebalance_threshold"], 0.06
        )
        with self.assertRaises(ValueError):
            promote_version(self.root, "v1")

        rolled = rollback_version(self.root, "v0", reason="回滚测试", reviewer="tester")
        self.assertEqual(rolled["version"], "v0")
        self.assertEqual(load_production(self.root)["version"], "v0")
        with self.assertRaises(ValueError):
            rollback_version(self.root, "v0")
        with self.assertRaises(ValueError):
            promote_version(self.root, "v999")

        # 候选快照晋升分配下一个版本号
        candidate = copy.deepcopy(snapshot_v1)
        candidate.pop("version")
        candidate["candidate_id"] = "candidate_g01"
        candidate["gene"] = copy.deepcopy(gene_v1)
        candidate["gene"]["version"] = "v_candidate"
        write_json_atomic(self.root / "candidates" / "candidate_g01.json", candidate)
        promoted_candidate = promote_version(
            self.root, "candidate_g01", reviewer="tester", note="candidate"
        )
        self.assertEqual(promoted_candidate["version"], "v2")
        self.assertFalse((self.root / "candidates" / "candidate_g01.json").exists())
        self.assertTrue((self.root / "versions" / "v2.json").exists())
        events = read_jsonl(self.root / "events.jsonl")
        self.assertTrue(verify_event_chain(events)["valid"])
        types = [event["type"] for event in events]
        self.assertIn("version_promoted", types)
        self.assertIn("version_rolled_back", types)
        replay = replay_events(events)
        self.assertEqual(replay["production_version"], "v2")
        self.assertEqual(len(replay["rollbacks"]), 1)
        self.assertEqual(len(replay["promotions"]), 2)

    def test_meta_evolution_and_rejection_recorded(self) -> None:
        result = run_evolution(
            self.root,
            generations=2,
            population_size=6,
            seed=11,
            auto_promote=False,
        )
        self.assertEqual(len(result["generation_history"]), 2)
        events = read_jsonl(self.root / "events.jsonl")
        generation_events = [
            event["payload"] for event in events if event["type"] == "generation_completed"
        ]
        self.assertEqual(len(generation_events), 2)
        for payload in generation_events:
            self.assertIn("best_meta_genome", payload)
            self.assertIn("mean_meta_genome", payload)
            self.assertEqual(set(payload["best_meta_genome"]), set(DEFAULT_META_GENOME))
            self.assertEqual(set(payload["mean_meta_genome"]), set(DEFAULT_META_GENOME))
            self.assertIn("lineage", payload)
        # 变异/选择使种群 meta 参数产生变化（均值或最优与基线不同）
        meta_values = {
            json.dumps(payload["mean_meta_genome"], sort_keys=True)
            for payload in generation_events
        }
        meta_values |= {
            json.dumps(payload["best_meta_genome"], sort_keys=True)
            for payload in generation_events
        }
        baseline = json.dumps(DEFAULT_META_GENOME, sort_keys=True)
        self.assertTrue(any(value != baseline for value in meta_values))
        # 默认不自动晋升，生产版本保持 v0；被拒绝候选写入事件
        self.assertEqual(load_production(self.root)["version"], "v0")
        self.assertEqual(result["production_version"], "v0")
        types = [event["type"] for event in events]
        self.assertIn("candidate_rejected", types)
        self.assertIn("evolution_run_completed", types)
        self.assertTrue(verify_ledger(self.root)["valid"])
        replay = replay_events(events)
        self.assertEqual(replay["production_version"], "v0")
        self.assertTrue(replay["rejected_candidates"])

        # 重复初始化必须显式 --force，避免覆盖账本
        with self.assertRaises(ValueError):
            init_evolution(
                self.root,
                self.portfolio_path,
                self.nav_path,
                decision_interval=40,
                outcome_horizons=(5, 20),
            )
        reset = init_evolution(
            self.root,
            self.portfolio_path,
            self.nav_path,
            decision_interval=40,
            outcome_horizons=(5, 20),
            force=True,
        )
        self.assertEqual(reset["version"], "v0")
        self.assertEqual(len(read_jsonl(self.root / "events.jsonl")) >= 1, True)


class TestEvolutionCli(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "fund_portfolio", "evolve", *args],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )

    def test_cli_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evo_demo_test"
            portfolio = str(ROOT / "data" / "sample_portfolio.json")
            nav = str(ROOT / "data" / "sample_nav.csv")

            init_proc = self.run_cli(
                "init",
                "--root",
                str(root),
                "--portfolio",
                portfolio,
                "--nav",
                nav,
            )
            self.assertEqual(init_proc.returncode, 0, init_proc.stderr)
            self.assertIn("已记录历史决策", init_proc.stdout)

            score_proc = self.run_cli("score", "--root", str(root))
            self.assertEqual(score_proc.returncode, 0, score_proc.stderr)
            self.assertIn("评分完成", score_proc.stdout)

            review_proc = self.run_cli("review", "--root", str(root), "--json")
            self.assertEqual(review_proc.returncode, 0, review_proc.stderr)
            review_data = json.loads(review_proc.stdout)
            self.assertTrue(review_data["lessons"])
            for item in review_data["lessons"]:
                self.assertIn("gate", item)
                if not item["gate"]["passed"]:
                    self.assertTrue(item["gate"]["failures"])

            # 未通过门控的候选不能批准
            failing_lesson_id = next(
                (
                    item["id"]
                    for item in review_data["lessons"]
                    if not item["gate"]["passed"]
                ),
                "lesson_equal_weight_all",
            )
            fail_proc = self.run_cli(
                "approve", failing_lesson_id, "--root", str(root)
            )
            self.assertEqual(fail_proc.returncode, 2)
            self.assertIn("门控未通过", fail_proc.stderr)

            # 注入一条满足门控的候选，验证 CLI 人工批准成功路径
            lessons_state = read_json(root / "lessons.json")
            lessons_state["lessons"].append(
                {
                    "schema_version": "1.0",
                    "id": "lesson_synthetic_pass",
                    "created_at": "2026-12-31T00:00:00+00:00",
                    "status": "quarantined",
                    "title": "测试通过门控的指数规则",
                    "description": "synthetic passing lesson for CLI approve test",
                    "rule": {
                        "type": "regime_blend",
                        "regimes": [],
                        "blend_to": "equal_weight",
                        "blend_fraction": 0.5,
                        "action": "blend_to_equal_weight",
                        "confidence_delta": -0.1,
                    },
                    "evidence": {
                        "independent_signals": 25,
                        "regimes_covered": ["bull_lowvol", "bear_highvol"],
                        "post_cost_risk_adjusted_improvement": 0.2,
                        "max_drawdown_worsened": False,
                        "out_of_sample_confirmed": True,
                    },
                    "gate": {},
                }
            )
            (root / "lessons.json").write_text(
                json.dumps(lessons_state, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            approve_proc = self.run_cli(
                "approve",
                "lesson_synthetic_pass",
                "--root",
                str(root),
                "--reviewer",
                "tester",
                "--note",
                "demo approve",
            )
            self.assertEqual(approve_proc.returncode, 0, approve_proc.stderr)
            self.assertIn("已批准", approve_proc.stdout)
            lessons = read_json(root / "lessons.json")["lessons"]
            status = {item["id"]: item["status"] for item in lessons}
            self.assertEqual(status["lesson_synthetic_pass"], "approved")

            run_proc = self.run_cli(
                "run",
                "--root",
                str(root),
                "--generations",
                "2",
                "--population",
                "4",
                "--seed",
                "42",
                "--auto-promote",
            )
            self.assertEqual(run_proc.returncode, 0, run_proc.stderr)
            self.assertIn("进化运行完成", run_proc.stdout)
            events = read_jsonl(root / "events.jsonl")
            self.assertTrue(verify_event_chain(events)["valid"])
            generation_count = sum(
                1 for event in events if event["type"] == "generation_completed"
            )
            self.assertEqual(generation_count, 2)

            report_path = root / "evolution_report.md"
            report_proc = self.run_cli(
                "report", "--root", str(root), "--out", str(report_path)
            )
            self.assertEqual(report_proc.returncode, 0, report_proc.stderr)
            self.assertTrue(report_path.exists())
            report_text = report_path.read_text(encoding="utf-8")
            for heading in (
                "基金组合自我进化（RSI）报告",
                "## 1. 生产版本与版本历史",
                "## 2. Meta-evolution",
                "## 3. 各代适应度曲线数据",
                "## 4. 经验隔离区",
                "## 5. 决策账本",
                "## 6. 口径、无前视与局限声明",
            ):
                self.assertIn(heading, report_text)

            status_proc = self.run_cli("status", "--root", str(root), "--json")
            self.assertEqual(status_proc.returncode, 0, status_proc.stderr)
            status = json.loads(status_proc.stdout)
            self.assertEqual(status["production_version"], load_production(root)["version"])


if __name__ == "__main__":
    unittest.main()
