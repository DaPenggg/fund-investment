"""自我进化（RSI）Markdown 报告生成。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from .gate import load_lessons
from .ledger import load_decisions, load_outcomes
from .storage import (
    read_json,
    read_jsonl,
    replay_events,
    utc_now_iso,
    verify_event_chain,
)


def _pct(value: Any, digits: int = 2, signed: bool = False) -> str:
    if value is None:
        return "-"
    try:
        scaled = float(value) * 100.0
    except (TypeError, ValueError):
        return "-"
    if signed and scaled > 0:
        return f"+{scaled:.{digits}f}%"
    return f"{scaled:.{digits}f}%"


def _num(value: Any, digits: int = 2) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return "-"


def _cell(text: Any) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ")


def _latest_run_events(events: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    run_summary: dict[str, Any] | None = None
    for event in events:
        if event.get("type") == "evolution_run_completed":
            run_summary = dict(event.get("payload") or {})
    if run_summary is None:
        for event in events:
            if event.get("type") == "generation_completed":
                run_summary = {"run_id": (event.get("payload") or {}).get("run_id")}
                break
    if run_summary is None:
        return None, []
    run_id = run_summary.get("run_id")
    generations = [
        dict(event.get("payload") or {})
        for event in events
        if event.get("type") == "generation_completed"
        and (event.get("payload") or {}).get("run_id") == run_id
    ]
    return run_summary, generations


def _segment_metric(snapshot: Mapping[str, Any], segment: str, key: str) -> Any:
    metrics = snapshot.get("metrics") or {}
    segment_data = metrics.get(segment) or {}
    if isinstance(segment_data, dict) and isinstance(segment_data.get("metrics"), dict):
        return segment_data["metrics"].get(key)
    return segment_data.get(key)


def build_evolution_report(root: str | Path) -> str:
    root_path = Path(root)
    meta = read_json(root_path / "meta.json", {}) or {}
    production = read_json(root_path / "production.json", {}) or {}
    versions_dir = root_path / "versions"
    versions: list[dict[str, Any]] = []
    if versions_dir.exists():
        for path in sorted(
            versions_dir.glob("v*.json"),
            key=lambda p: int("".join(ch for ch in p.stem if ch.isdigit()) or 0),
        ):
            data = read_json(path)
            if isinstance(data, dict):
                versions.append(data)
    lessons = load_lessons(root_path).get("lessons", [])
    decisions = load_decisions(root_path)
    outcomes = load_outcomes(root_path)
    events = read_jsonl(root_path / "events.jsonl")
    chain = verify_event_chain(events)
    replay = replay_events(events)
    run_summary, generations = _latest_run_events(events)
    active_version = production.get("version")

    lines: list[str] = []
    lines.append("# 基金组合自我进化（RSI）报告")
    lines.append("")
    lines.append(f"- 生成时间：{utc_now_iso()}")
    lines.append(f"- 组合名称：{meta.get('portfolio_name', '-')}")
    data_range = meta.get("data_range") or {}
    lines.append(
        f"- 数据区间：{data_range.get('start', '-')} 至 {data_range.get('end', '-')}"
        f"（{data_range.get('observations', '-')} 个观测点，{data_range.get('frequency', '-')}，"
        f"年化因子 {data_range.get('annualization_factor', '-')}）"
    )
    lines.append(
        f"- 当前生产版本：**{active_version}**（来源 {production.get('source', '-')}，"
        f"晋升时间 {production.get('promoted_at', '-')}）"
    )
    lines.append(f"- 变更摘要：{production.get('change_summary', '-')}")
    lines.append(
        f"- 账本：{len(events)} 条事件，哈希链校验 "
        + ("通过" if chain["valid"] else f"失败（{len(chain['errors'])} 个错误）")
        + f"；决策 {len(decisions)} 条，outcomes {len(outcomes)} 条"
    )
    if run_summary:
        lines.append(
            f"- 最近一次进化运行：`{run_summary.get('run_id')}`，seed={run_summary.get('seed')}，"
            f"generations={run_summary.get('generations')}，population={run_summary.get('population_size')}，"
            f"auto_promote={run_summary.get('auto_promote')}，结束时生产版本={run_summary.get('production_version')}"
        )
    lines.append("")

    # 1. 生产版本与版本历史
    lines.append("## 1. 生产版本与版本历史")
    lines.append("")
    lines.append(
        "版本快照不可变；候选只有在验证集风险调整收益提升、验证集最大回撤不恶化、"
        "留出集不恶化时才允许晋升（`--auto-promote`）或生成人工晋升候选。"
        "版本历史保留所有晋升与回滚事件。"
    )
    lines.append("")
    lines.append(
        "| 版本 | 父版本 | 来源 | 创建时间 | 训练夏普 | 验证夏普 | 验证回撤 | 留出夏普 | 留出回撤 | 当前 | 变更摘要 |"
    )
    lines.append("| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |")
    for snapshot in versions:
        version = str(snapshot.get("version"))
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(version),
                    _cell(snapshot.get("parent") or "-"),
                    _cell(snapshot.get("source", "-")),
                    _cell(snapshot.get("created_at", "-")),
                    _cell(_num(_segment_metric(snapshot, "train", "risk_adjusted_return"), 4)),
                    _cell(_num(_segment_metric(snapshot, "validation", "risk_adjusted_return"), 4)),
                    _cell(_pct(_segment_metric(snapshot, "validation", "max_drawdown"))),
                    _cell(_num(_segment_metric(snapshot, "holdout", "risk_adjusted_return"), 4)),
                    _cell(_pct(_segment_metric(snapshot, "holdout", "max_drawdown"))),
                    "是" if version == active_version else "",
                    _cell(snapshot.get("change_summary", "")),
                ]
            )
            + " |"
        )
    if not versions:
        lines.append("| - | - | - | - | - | - | - | - | - | - | 暂无版本 |")
    lines.append("")

    rejected_events = [
        event for event in events if event.get("type") == "candidate_rejected"
    ]
    lines.append(f"### 被拒绝的候选（{len(rejected_events)} 条）")
    lines.append("")
    if rejected_events:
        lines.append("| 时间 | 运行 | 代 | 生产版本 | 验证夏普 | 留出夏普 | 拒绝原因 |")
        lines.append("| --- | --- | ---: | --- | ---: | ---: | --- |")
        for event in rejected_events:
            payload = event.get("payload") or {}
            val_sharpe = (
                (payload.get("validation") or {}).get("risk_adjusted_return")
                if isinstance(payload.get("validation"), dict)
                else None
            )
            hold_sharpe = (
                (payload.get("holdout") or {}).get("risk_adjusted_return")
                if isinstance(payload.get("holdout"), dict)
                else None
            )
            lines.append(
                f"| {_cell(event.get('timestamp'))} | {_cell(payload.get('run_id', '-'))} | "
                f"{payload.get('generation', '-')} | {_cell(payload.get('production_version', '-'))} | "
                f"{_num(val_sharpe, 4)} | {_num(hold_sharpe, 4)} | "
                f"{_cell('；'.join(payload.get('reasons') or []))} |"
            )
    else:
        lines.append("无被拒绝候选记录。")
    lines.append("")

    recommended_events = [
        event for event in events if event.get("type") == "candidate_recommended"
    ]
    if recommended_events:
        lines.append(f"### 等待人工晋升的候选（{len(recommended_events)} 条）")
        lines.append("")
        for event in recommended_events:
            payload = event.get("payload") or {}
            lines.append(
                f"- `{payload.get('candidate_id')}`（拟晋升 {payload.get('proposed_version')}，"
                f"generation={payload.get('generation')}）：{payload.get('change_summary', '-')}"
            )
        lines.append("")

    rollback_events = [
        event for event in events if event.get("type") == "version_rolled_back"
    ]
    lines.append(f"### 回滚记录（{len(rollback_events)} 条）")
    lines.append("")
    if rollback_events:
        for event in rollback_events:
            payload = event.get("payload") or {}
            lines.append(
                f"- {event.get('timestamp')}：从 `{payload.get('from_version')}` 回滚到 "
                f"`{payload.get('version')}`，原因：{payload.get('reason', '-')}"
            )
    else:
        lines.append("无回滚记录。")
    lines.append("")

    # 2. Meta-evolution
    lines.append("## 2. Meta-evolution（进化机制自身的进化）")
    lines.append("")
    lines.append(
        "除了策略参数（战略权重、再平衡带宽、动量/RSI 特征权重、风险预算等）外，"
        "每个个体还携带 `meta_genome`（mutation_scale、crossover_rate、selection_pressure、"
        "elitism、exploration_rate）。`meta_genome` 随个体一起交叉、变异并经适应度选择保留，"
        "当代最优个体的 `meta_genome` 会控制下一代的变异幅度、交叉率、锦标赛选择强度、"
        "精英保留比例与探索比例。因此被进化的不只是策略参数，也包括“如何进化”的机制参数，"
        "即 RSI（Recursive Self-Improvement）的机制层自改进。"
    )
    lines.append("")
    if generations:
        lines.append(
            "| 代 | 最优训练夏普 | 平均训练夏普 | mutation_scale | crossover_rate | selection_pressure | elitism | exploration_rate | 晋升动作 |"
        )
        lines.append("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
        for item in generations:
            meta_g = item.get("best_meta_genome") or {}
            promo = item.get("promotion") or {}
            action = str(promo.get("action", "-"))
            if promo.get("version"):
                action += f" {promo.get('version')}"
            if promo.get("candidate_id"):
                action += f" {promo.get('candidate_id')}"
            lines.append(
                f"| {item.get('generation')} | {_num(item.get('best_fitness'), 4)} | "
                f"{_num(item.get('mean_fitness'), 4)} | {_num(meta_g.get('mutation_scale'), 4)} | "
                f"{_num(meta_g.get('crossover_rate'), 2)} | {_num(meta_g.get('selection_pressure'), 2)} | "
                f"{_num(meta_g.get('elitism'), 2)} | {_num(meta_g.get('exploration_rate'), 2)} | "
                f"{_cell(action)} |"
            )
        first_meta = generations[0].get("best_meta_genome") or {}
        last_meta = generations[-1].get("best_meta_genome") or {}
        changed_fields = [
            f"{field}: {first_meta.get(field)} → {last_meta.get(field)}"
            for field in ("mutation_scale", "crossover_rate", "selection_pressure", "elitism", "exploration_rate")
            if first_meta.get(field) != last_meta.get(field)
        ]
        if changed_fields:
            lines.append("")
            lines.append("最优个体 meta 参数首末代变化：" + "；".join(changed_fields))
        else:
            lines.append("")
            lines.append("首末代最优个体 meta 参数未变化（较小种群/代数下机制层可能保持稳定）。")
    else:
        lines.append("尚无进化运行记录，先执行 `evolve run`。")
    lines.append("")

    # 3. 各代适应度曲线数据
    lines.append("## 3. 各代适应度曲线数据（训练集风险调整收益 / 夏普）")
    lines.append("")
    if generations:
        lines.append(
            "| 代 | 最优 fitness | 平均 fitness | 最优年化收益 | 最优最大回撤 | 最优换手率 | 谱系 parent |"
        )
        lines.append("| ---: | ---: | ---: | ---: | ---: | ---: | --- |")
        for item in generations:
            metrics = item.get("best_train_metrics") or {}
            lineage = item.get("lineage") or {}
            parents = lineage.get("parents") or []
            lines.append(
                f"| {item.get('generation')} | {_num(item.get('best_fitness'), 4)} | "
                f"{_num(item.get('mean_fitness'), 4)} | "
                f"{_pct(metrics.get('annualized_return'))} | "
                f"{_pct(metrics.get('max_drawdown'))} | "
                f"{_num(item.get('best_train_turnover'), 4)} | "
                f"{_cell(', '.join(str(p) for p in parents) or 'initial')} |"
            )
        lines.append("")
        best_values = [float(item.get("best_fitness") or 0.0) for item in generations]
        min_val = min(best_values)
        max_val = max(best_values)
        span = max(max_val - min_val, 1e-9)
        lines.append("```text")
        lines.append("每代最优训练 fitness（相对缩放柱状）")
        for item, value in zip(generations, best_values):
            width = int(round((value - min_val) / span * 36))
            bar = "#" * width if width > 0 else "."
            lines.append(f"gen {int(item.get('generation', 0)):02d} | {bar:<36} {value:.4f}")
        lines.append("```")
    else:
        lines.append("暂无各代适应度数据。")
    lines.append("")

    # 4. Lessons 证据与门控
    lines.append("## 4. 经验隔离区（Lessons）与证据门控")
    lines.append("")
    lines.append(
        "候选 lesson 默认处于 `quarantined`，只展示、不能约束决策；"
        "只有通过门控并经人工 `evolve approve` 后才变为 `approved` 并参与未来决策。"
        "门控默认要求：独立信号 ≥ 20、覆盖市场状态 ≥ 2、扣费后风险调整收益提升 > 0、"
        "最大回撤不恶化、样本外确认。"
    )
    lines.append("")
    if lessons:
        lines.append(
            "| ID | 状态 | 信号数 | 覆盖状态 | 扣费后提升 | 回撤恶化 | 样本外确认 | 门控 | 未通过原因 |"
        )
        lines.append("| --- | --- | ---: | --- | ---: | --- | --- | --- | --- |")
        for lesson in lessons:
            evidence = lesson.get("evidence") or {}
            gate = lesson.get("gate") or {}
            lines.append(
                f"| {_cell(lesson.get('id'))} | {_cell(lesson.get('status'))} | "
                f"{evidence.get('independent_signals', '-')} | "
                f"{_cell(', '.join(evidence.get('regimes_covered') or []) or '-')} | "
                f"{_num(evidence.get('post_cost_risk_adjusted_improvement'), 4)} | "
                f"{'是' if evidence.get('max_drawdown_worsened') else '否'} | "
                f"{'是' if evidence.get('out_of_sample_confirmed') else '否'} | "
                f"{'通过' if gate.get('passed') else '未通过'} | "
                f"{_cell('；'.join(gate.get('failures') or []) or '-')} |"
            )
        lines.append("")
        approved = [lesson for lesson in lessons if lesson.get("status") == "approved"]
        if approved:
            lines.append("已批准并生效的 lessons：" + "、".join(
                f"`{lesson.get('id')}`" for lesson in approved
            ))
        else:
            lines.append("当前没有已批准的 lesson（所有候选仅处于展示/隔离状态）。")
    else:
        lines.append("暂无 lesson 候选，先执行 `evolve score` 或 `evolve review`。")
    lines.append("")

    # 5. 决策账本与评分摘要
    lines.append("## 5. 决策账本与前瞻评分摘要")
    lines.append("")
    regime_counts: dict[str, int] = {}
    for decision in decisions:
        regime = str(decision.get("regime", "-"))
        regime_counts[regime] = regime_counts.get(regime, 0) + 1
    lines.append(f"- 决策数量：{len(decisions)}")
    if regime_counts:
        lines.append(
            "- 市场状态分布："
            + "，".join(f"`{key}` {value} 条" for key, value in sorted(regime_counts.items()))
        )
    available_outcomes = [item for item in outcomes if item.get("available")]
    unavailable_outcomes = [item for item in outcomes if not item.get("available")]
    lines.append(
        f"- outcomes：可用 {len(available_outcomes)} 条，数据不足 {len(unavailable_outcomes)} 条"
    )
    if available_outcomes:
        horizons = sorted({int(item.get("horizon", 0)) for item in available_outcomes})
        lines.append("- 前瞻窗口：" + "、".join(f"{h} 交易日" for h in horizons))
        lines.append("")
        lines.append("| 窗口 | 样本数 | 实际组合平均收益 | 持有不动平均收益 | 等权平均收益 | 跑赢持有比例 | 跑赢等权比例 |")
        lines.append("| ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for horizon in horizons:
            subset = [item for item in available_outcomes if int(item.get("horizon", 0)) == horizon]
            count = len(subset)
            def avg_metric(key: str) -> float:
                return sum(
                    float((item.get(key) or {}).get("period_return", 0.0)) for item in subset
                ) / count
            beat_hold = sum(
                1 for item in subset if (item.get("relative") or {}).get("beat_hold")
            ) / count
            beat_equal = sum(
                1 for item in subset if (item.get("relative") or {}).get("beat_equal_weight")
            ) / count
            lines.append(
                f"| {horizon} | {count} | {_pct(avg_metric('actual'))} | "
                f"{_pct(avg_metric('hold'))} | {_pct(avg_metric('equal_weight'))} | "
                f"{_pct(beat_hold)} | {_pct(beat_equal)} |"
            )
    lines.append("")
    lines.append(
        "- 事件流重放一致性："
        f"replay production_version={replay.get('production_version')}，"
        f"replay decisions={len(replay.get('decisions') or [])}，"
        f"replay outcomes={len(replay.get('outcomes') or [])}，"
        f"replay approved_lessons={replay.get('approved_lessons')}"
    )
    lines.append("")

    # 6. 口径、局限与声明
    lines.append("## 6. 口径、无前视与局限声明")
    lines.append("")
    if run_summary:
        split = run_summary.get("data_split") or {}
        lines.append(
            f"- 数据切分（最近运行）：ratios={split.get('ratios')}，purge={split.get('purge')} 天，"
            f"train={split.get('train')}，validation={split.get('validation')}，holdout={split.get('holdout')}"
        )
        lines.append(
            f"- 成本与无风险利率：单边成本率 {run_summary.get('cost_rate')}，"
            f"无风险利率 {run_summary.get('risk_free_rate')}"
        )
    lines.append(
        "- 决策记录只使用 as_of 及以前的数据（`data_cutoff` + `data_digest`），"
        "outcomes 只使用 as_of 之后固定窗口（5/20/60 交易日）的数据计算，杜绝前视。"
    )
    lines.append(
        "- 回测时间口径：T 日收盘用 <=T 的数据计算信号并调仓（成本计入 T 日收盘净值），"
        "T+1 交易日按新权重获取收益；基准为静态战略配置 + 每 20 个交易日定期再平衡，同等成本。"
    )
    lines.append(
        "- 局限：示例数据为真实指数基金复权净值（天天基金/东方财富，截至 2026-12-31，仅研究演示）；进化在小样本、短历史上容易过拟合，"
        "holdout 指标仅作诚实展示，不代表未来收益；meta-evolution 在较小种群下可能只发生轻微变化。"
    )
    lines.append(
        "- 声明：本项目仅用于研究与模拟，不构成投资建议，不自动下单、不连接券商。"
    )
    lines.append("")
    return "\n".join(lines)


def write_evolution_report(root: str | Path, out_path: str | Path) -> str:
    content = build_evolution_report(root)
    path = Path(out_path)
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path)
