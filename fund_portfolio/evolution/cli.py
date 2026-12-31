"""`python3 -m fund_portfolio evolve ...` 子命令实现。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from .engine import (
    init_evolution,
    promote_version,
    rollback_version,
    run_evolution,
)
from .gate import (
    DEFAULT_GATE_CONFIG,
    approve_lesson,
    list_lessons,
    reject_lesson,
)
from .ledger import score_decisions
from .report import write_evolution_report
from .storage import read_json


def _pct(value: Any, digits: int = 2, signed: bool = False) -> str:
    if value is None:
        return "-"
    try:
        scaled = float(value) * 100
    except (TypeError, ValueError):
        return "-"
    return f"{scaled:+.{digits}f}%" if signed and scaled > 0 else f"{scaled:.{digits}f}%"


def _num(value: Any, digits: int = 4) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "-"


def _parse_horizons(raw: str) -> tuple[int, ...]:
    parts = [part.strip() for part in raw.replace("/", ",").split(",") if part.strip()]
    if not parts:
        raise ValueError("outcome horizons 不能为空")
    values = tuple(int(part) for part in parts)
    if any(value <= 0 for value in values):
        raise ValueError("outcome horizons 必须为正整数")
    return values


def _print_review(root: str, as_json: bool) -> int:
    lessons = list_lessons(root)
    if as_json:
        print(json.dumps({"root": str(root), "lessons": lessons}, ensure_ascii=False, indent=2))
        return 0
    print(f"=== 经验隔离区（Lessons）：{root} ===")
    print(f"共 {len(lessons)} 条候选/规则")
    if not lessons:
        print("暂无 lesson。请先运行 `evolve score` 生成 outcomes 与候选。")
        return 0
    for lesson in lessons:
        status = lesson.get("status", "-")
        gate = lesson.get("gate") or {}
        evidence = lesson.get("evidence") or {}
        print("")
        print(f"[{lesson.get('id')}] {status} | {lesson.get('title', '')}")
        print(
            f"  门控: {'通过' if gate.get('passed') else '未通过'} | "
            f"信号数={evidence.get('independent_signals', '-')} | "
            f"覆盖状态={','.join(evidence.get('regimes_covered') or []) or '-'} | "
            f"扣费后提升={_num(evidence.get('post_cost_risk_adjusted_improvement'), 4)} | "
            f"回撤恶化={'是' if evidence.get('max_drawdown_worsened') else '否'} | "
            f"样本外确认={'是' if evidence.get('out_of_sample_confirmed') else '否'}"
        )
        failures = gate.get("failures") or []
        if failures:
            print("  未通过原因: " + "；".join(failures))
        else:
            print("  门控证据满足，可通过 `evolve approve <lesson_id>` 人工批准")
    return 0


def add_evolve_parser(subparsers: Any) -> None:
    evolve = subparsers.add_parser(
        "evolve",
        help="自我进化（RSI）基金组合研究引擎",
        description="可审计、可回滚、带证据门控的自我进化（RSI）研究引擎",
    )
    evolve_sub = evolve.add_subparsers(dest="evolve_command", required=True)

    init_parser = evolve_sub.add_parser("init", help="初始化进化根目录并记录多轮历史决策")
    init_parser.add_argument("--root", default="evolution", help="进化根目录，默认 evolution")
    init_parser.add_argument(
        "--portfolio", default="data/sample_portfolio.json", help="组合配置路径"
    )
    init_parser.add_argument("--nav", default="data/sample_nav.csv", help="净值 CSV 路径")
    init_parser.add_argument(
        "--decision-interval", type=int, default=20, help="决策间隔交易日，默认 20"
    )
    init_parser.add_argument(
        "--outcome-horizons", default="5,20,60", help="前瞻评分窗口，默认 5,20,60"
    )
    init_parser.add_argument("--cost-rate", type=float, default=0.001, help="单边交易成本率")
    init_parser.add_argument("--risk-free-rate", type=float, default=0.02, help="无风险利率")
    init_parser.add_argument("--force", action="store_true", help="删除并重建已存在的根目录")

    score_parser = evolve_sub.add_parser("score", help="对历史决策按固定前瞻窗口评分")
    score_parser.add_argument("--root", default="evolution", help="进化根目录")
    score_parser.add_argument("--json", action="store_true", help="输出 JSON")
    score_parser.add_argument(
        "--no-derive-lessons", action="store_true", help="只评分，不归纳 lesson 候选"
    )

    review_parser = evolve_sub.add_parser("review", help="展示候选 lesson 及门控证据")
    review_parser.add_argument("--root", default="evolution", help="进化根目录")
    review_parser.add_argument("--json", action="store_true", help="输出 JSON")

    approve_parser = evolve_sub.add_parser("approve", help="人工批准通过门控的 lesson")
    approve_parser.add_argument("lesson_id", help="lesson ID")
    approve_parser.add_argument("--root", default="evolution", help="进化根目录")
    approve_parser.add_argument("--reviewer", default="user", help="审批人")
    approve_parser.add_argument("--note", default="", help="审批备注")

    reject_parser = evolve_sub.add_parser("reject", help="拒绝 lesson 候选")
    reject_parser.add_argument("lesson_id", help="lesson ID")
    reject_parser.add_argument("--root", default="evolution", help="进化根目录")
    reject_parser.add_argument("--reviewer", default="user", help="审批人")
    reject_parser.add_argument("--note", default="", help="拒绝原因")

    run_parser = evolve_sub.add_parser("run", help="运行遗传/进化循环与 meta-evolution")
    run_parser.add_argument("--root", default="evolution", help="进化根目录")
    run_parser.add_argument("--generations", type=int, default=20, help="进化代数，默认 20")
    run_parser.add_argument("--population", type=int, default=30, help="种群规模，默认 30")
    run_parser.add_argument("--seed", type=int, default=42, help="随机种子，默认 42")
    run_parser.add_argument(
        "--data-split",
        default="0.5,0.25,0.25",
        help="train/validation/holdout 比例，默认 0.5,0.25,0.25",
    )
    run_parser.add_argument("--purge", type=int, default=5, help="切分边界 purge 天数")
    run_parser.add_argument(
        "--auto-promote",
        action="store_true",
        help="通过接受准则时自动晋升新版本（默认关闭，仅生成候选建议）",
    )
    run_parser.add_argument("--cost-rate", type=float, default=None, help="覆盖成本率")
    run_parser.add_argument("--risk-free-rate", type=float, default=None, help="覆盖无风险利率")
    run_parser.add_argument("--json", action="store_true", help="输出 JSON")

    promote_parser = evolve_sub.add_parser("promote", help="人工晋升候选或历史版本")
    promote_parser.add_argument("version", help="版本号（如 v1）或候选 ID")
    promote_parser.add_argument("--root", default="evolution", help="进化根目录")
    promote_parser.add_argument("--reviewer", default="user", help="审批人")
    promote_parser.add_argument("--note", default="", help="晋升备注")

    rollback_parser = evolve_sub.add_parser("rollback", help="回滚到历史版本")
    rollback_parser.add_argument("version", help="目标版本号（如 v0）")
    rollback_parser.add_argument("--root", default="evolution", help="进化根目录")
    rollback_parser.add_argument("--reason", default="manual rollback", help="回滚原因")
    rollback_parser.add_argument("--reviewer", default="user", help="操作人")

    report_parser = evolve_sub.add_parser("report", help="生成自我进化 Markdown 报告")
    report_parser.add_argument("--root", default="evolution", help="进化根目录")
    report_parser.add_argument("--out", default=None, help="输出 Markdown 路径，默认 <root>/evolution_report.md")

    status_parser = evolve_sub.add_parser("status", help="查看当前生产版本与运行摘要")
    status_parser.add_argument("--root", default="evolution", help="进化根目录")
    status_parser.add_argument("--json", action="store_true", help="输出 JSON")


def handle_evolve_command(args: argparse.Namespace) -> int:
    command = args.evolve_command
    try:
        if command == "init":
            summary = init_evolution(
                args.root,
                args.portfolio,
                args.nav,
                decision_interval=args.decision_interval,
                outcome_horizons=_parse_horizons(args.outcome_horizons),
                cost_rate=args.cost_rate,
                risk_free_rate=args.risk_free_rate,
                force=args.force,
            )
            print(f"已初始化进化根目录: {summary['root']}")
            print(f"组合: {summary['portfolio']} | 数据区间: {summary['data_range']['start']} ~ {summary['data_range']['end']}")
            print(f"生产版本: {summary['version']} | 已记录历史决策: {summary['decisions_created']} 条")
            print(
                "基线验证集: 夏普 "
                f"{_num(summary['baseline_validation'].get('risk_adjusted_return'))} | "
                "留出集: 夏普 "
                f"{_num(summary['baseline_holdout'].get('risk_adjusted_return'))}"
            )
            return 0

        if command == "score":
            summary = score_decisions(
                args.root, derive_lessons=not args.no_derive_lessons
            )
            if args.json:
                print(json.dumps(summary, ensure_ascii=False, indent=2))
            else:
                print(
                    f"评分完成: 新增可用 outcomes {summary['scored']} 条，"
                    f"数据不足 {summary['unavailable']} 条，跳过已存在 {summary['skipped']} 条；"
                    f"outcomes 总计 {summary['outcomes_total']} 条"
                )
                if summary["lessons_created"]:
                    print("新归纳 lesson 候选: " + "、".join(summary["lessons_created"]))
                print("下一步: `evolve review --root " + str(args.root) + "`")
            return 0

        if command == "review":
            return _print_review(args.root, args.json)

        if command == "approve":
            lesson = approve_lesson(
                args.root, args.lesson_id, reviewer=args.reviewer, note=args.note
            )
            print(f"已批准 lesson: {lesson['id']}（状态: {lesson['status']}）")
            print("该规则将进入未来决策的 approved lessons 集合，并记录审计事件。")
            return 0

        if command == "reject":
            lesson = reject_lesson(
                args.root, args.lesson_id, reviewer=args.reviewer, note=args.note
            )
            print(f"已拒绝 lesson: {lesson['id']}（状态: {lesson['status']}）")
            return 0

        if command == "run":
            result = run_evolution(
                args.root,
                generations=args.generations,
                population_size=args.population,
                seed=args.seed,
                data_split=args.data_split,
                purge=args.purge,
                auto_promote=args.auto_promote,
                cost_rate=args.cost_rate,
                risk_free_rate=args.risk_free_rate,
            )
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            print(f"=== 进化运行完成: {result['run_id']} ===")
            print(
                f"seed={result['seed']} generations={result['generations']} "
                f"population={result['population_size']} auto_promote={result['auto_promote']}"
            )
            print(
                f"最优训练 fitness: 初始 {_num(result['initial_best_fitness'])} → "
                f"最终 {_num(result['final_best_fitness'])}"
            )
            if result["promotions"]:
                print(f"自动晋升 {len(result['promotions'])} 个版本:")
                for item in result["promotions"]:
                    print(
                        f"  - {item['version']}（generation {item['generation']}，"
                        f"父版本 {item['previous_version']}）: {item['change_summary']}"
                    )
            else:
                print("本次运行没有版本被自动晋升。")
            if result["recommendations"]:
                print(f"人工晋升候选 {len(result['recommendations'])} 个:")
                for item in result["recommendations"]:
                    print(
                        f"  - {item['candidate_id']}（拟晋升 {item['proposed_version']}）: "
                        f"{item['change_summary']}"
                    )
            print(f"被拒绝候选: {result['rejected_count']} 个；当前生产版本: {result['production_version']}")
            print("下一步: `evolve report --root " + str(args.root) + f" --out {Path(args.root) / 'evolution_report.md'}`")
            return 0

        if command == "promote":
            production = promote_version(
                args.root, args.version, reviewer=args.reviewer, note=args.note
            )
            print(f"已晋升生产版本: {production['version']}")
            print(f"变更摘要: {production.get('change_summary', '-')}")
            print("已追加 version_promoted 审计事件。")
            return 0

        if command == "rollback":
            production = rollback_version(
                args.root,
                args.version,
                reason=args.reason,
                reviewer=args.reviewer,
            )
            print(f"已回滚生产版本到: {production['version']}")
            print("已追加 version_rolled_back 审计事件。")
            return 0

        if command == "report":
            out_path = args.out or str(Path(args.root) / "evolution_report.md")
            written = write_evolution_report(args.root, out_path)
            print(f"自我进化报告已生成: {written}")
            return 0

        if command == "status":
            production = read_json(Path(args.root) / "production.json", {}) or {}
            lessons = list_lessons(args.root)
            payload = {
                "root": str(args.root),
                "production_version": production.get("version"),
                "source": production.get("source"),
                "change_summary": production.get("change_summary"),
                "promoted_at": production.get("promoted_at"),
                "meta_genome": (production.get("gene") or {}).get("meta_genome"),
                "lessons": {
                    status: sum(1 for lesson in lessons if lesson.get("status") == status)
                    for status in ("quarantined", "approved", "rejected")
                },
                "gate_config": read_json(Path(args.root) / "meta.json", {}).get(
                    "gate_config", DEFAULT_GATE_CONFIG
                ),
            }
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print(f"生产版本: {payload['production_version']}（{payload['source']}）")
                print(f"变更摘要: {payload['change_summary']}")
                print(f"meta_genome: {json.dumps(payload['meta_genome'], ensure_ascii=False)}")
                print(f"lessons: {payload['lessons']}")
            return 0
    except Exception as exc:  # noqa: BLE001
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    return 1
