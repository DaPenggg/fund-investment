"""集成区块渲染：把 item 25/26/27/28 四个模块嵌入本地仪表盘与静态 Pages。

隐私边界：
- ``static_mode=True`` 绝不读取本机私有持仓 ``holdings.json``、本机私有每周复盘或
  ``refresh_status.json``；每周复盘使用通用空持仓提示，再平衡规则使用公开演示组合。
- 本地模式只读本机私有文件（不写入仓库/日志）；结果只在本机 127.0.0.1 页面展示。
"""

from __future__ import annotations

import html
import json
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent.parent
QUALITY_REPORT_PATH = ROOT / "data" / "data_quality_report.json"
DEFAULT_MODEL_ID = "10a"

STATUS_LABELS = {"ok": "正常", "warn": "注意", "error": "告警", "info": "提示"}


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _load_quality_report() -> dict[str, Any]:
    from .data_quality import build_quality_report

    try:
        if QUALITY_REPORT_PATH.exists():
            report = json.loads(QUALITY_REPORT_PATH.read_text(encoding="utf-8"))
            if isinstance(report, dict) and isinstance(report.get("overall"), dict):
                return report
    except (OSError, ValueError):
        pass
    try:
        return build_quality_report(ROOT)
    except Exception as exc:  # noqa: BLE001
        return {
            "overall": {"status": "error", "score": 0, "counts": {}},
            "datasets": [],
            "cross_checks": [],
            "alerts": [{"severity": "error", "dataset": "quality_report", "message": f"报告生成失败：{exc}", "action": "检查 data/ 数据文件"}],
            "generated_at": "",
            "as_of_reference_date": "",
            "disclaimer": "数据质量报告仅用于研究监控，不替代人工核对原始数据。",
        }


@lru_cache(maxsize=8)
def _cached_backtest(model_id: str = "8a") -> dict[str, Any]:
    from .rebalance_rules import backtest_rebalance_rules

    return backtest_rebalance_rules(model_id)


def _load_rebalance_payload(static_mode: bool, holdings_path: str | Path | None = None) -> tuple[dict[str, Any], str, bool]:
    """返回 (payload, note_html, has_holdings)。static_mode 不读任何私有文件。"""
    from .rebalance_rules import build_demo_payload, evaluate_rebalance_rules

    if static_mode:
        payload = build_demo_payload(new_cash=5000.0, include_backtest=False)
        payload = dict(payload)
        try:
            payload["backtest"] = _cached_backtest("8a")
        except Exception:
            pass
        note = (
            '<div class="integration-note" role="note"><strong>公开静态演示：</strong>'
            "当前为公开演示组合（510880 / 513100 / 513500 / 511010 / 511880）的规则评估与真实历史回测，"
            "不含任何个人持仓；本机 127.0.0.1 仪表盘会用你本机私有持仓只读运行同一引擎。"
            "结果仅用于纪律研究，不构成投资建议、不自动下单。</div>"
        )
        return payload, note, False

    from .holdings import evaluate_holdings, load_holdings, load_nav_catalog

    holdings_error = ""
    transactions: list[Mapping[str, Any]] = []
    try:
        loaded = load_holdings(holdings_path)
        transactions = [t for t in (loaded.get("transactions") or []) if isinstance(t, Mapping)]
    except Exception as exc:  # noqa: BLE001
        holdings_error = f"本机私有持仓读取失败（{type(exc).__name__}）：已按空持仓处理，请检查持仓文件格式。"
        transactions = []
    try:
        evaluation = evaluate_holdings(transactions, model_id=DEFAULT_MODEL_ID, nav_catalog=load_nav_catalog())
        payload = evaluate_rebalance_rules(evaluation)
        payload = dict(payload)
    except Exception as exc:  # noqa: BLE001
        evaluation = {
            "model": {"id": DEFAULT_MODEL_ID, "name": "10a", "risk": "", "conditions": []},
            "buckets": [],
            "positions": [],
            "summary": {"total_market_value": 0, "total_value": 0},
            "warnings": [f"规则评估失败：{type(exc).__name__}"],
        }
        payload = dict(evaluate_rebalance_rules(evaluation))
        holdings_error = holdings_error or f"规则评估失败（{type(exc).__name__}），已降级为空动作。"
    try:
        payload["backtest"] = _cached_backtest(DEFAULT_MODEL_ID)
    except Exception:
        pass
    has_holdings = bool(evaluation.get("positions")) and bool(
        (evaluation.get("summary") or {}).get("total_market_value")
    )
    if holdings_error:
        note = f'<div class="integration-note" role="note"><strong>提示：</strong>{_esc(holdings_error)}</div>'
    elif not has_holdings:
        note = (
            '<div class="integration-note" role="note"><strong>尚未录入持仓：</strong>'
            "当前不会产生交易动作；请先在「我的持仓」录入真实买入记录（仅保存本机私有文件），刷新本页后"
            "即可按真实持仓 + 当前估值快照运行规则引擎。下方仍可查看规则说明与真实历史回测。</div>"
        )
    else:
        note = (
            '<div class="integration-note" role="note"><strong>本机真实持仓只读评估：</strong>'
            f"使用本机私有持仓 + 当前估值快照，默认模型 {DEFAULT_MODEL_ID}（只读，不写入仓库/日志/公开页）；"
            "新增现金为只买不卖试算。结果不构成投资建议、不自动下单。</div>"
        )
    return payload, note, has_holdings


def render_rebalance_rules_section(
    *,
    static_mode: bool = False,
    holdings_path: str | Path | None = None,
) -> str:
    from .rebalance_rules import render_rebalance_rules_html

    payload, note, _has = _load_rebalance_payload(static_mode, holdings_path)
    try:
        body = render_rebalance_rules_html(payload, standalone=False)
    except Exception as exc:  # noqa: BLE001
        body = f'<section class="card" id="rebalance-rules"><h3>再平衡规则引擎暂不可用</h3><p class="small muted">渲染失败：{_esc(type(exc).__name__)}</p></section>'
    return f'<div class="rebalance-rules-wrap" id="rebalance-rules-wrap">{note}{body}</div>'


def _static_weekly_review() -> dict[str, Any]:
    """生成公开静态页每周复盘：显式空持仓 + 临时私有目录，绝不读取真实 home/env 私有文件。"""
    from .refresh_jobs import build_weekly_review

    with tempfile.TemporaryDirectory(prefix="fund-static-weekly-") as tmp:
        return build_weekly_review(
            holdings=[],
            private_dir=Path(tmp) / "private",
            root=ROOT,
        )


def render_weekly_review_section(
    *,
    static_mode: bool = False,
    holdings_path: str | Path | None = None,
) -> str:
    from .refresh_jobs import build_weekly_review, render_weekly_review_html

    if static_mode:
        try:
            review = _static_weekly_review()
        except Exception as exc:  # noqa: BLE001
            review = {
                "week_of": "",
                "summary": {"action": "setup_needed", "headline": f"复盘暂不可用（{type(exc).__name__}）", "reasons": []},
                "holdings_status": {"status": "empty", "message": "尚未录入持仓"},
                "disclaimer": "仅用于研究演示，不构成投资建议。",
            }
        note = (
            '<div class="integration-note integration-privacy" role="note"><strong>本周该不该动 · 静态页隐私：</strong>'
            "不读取任何本机私有持仓或私有复盘；当前为通用空持仓提示，仅当前浏览器、不上传。"
            "个人持仓请在「我的持仓 / 对账单导入」中仅存于当前浏览器 localStorage。"
            "本机仪表盘才会只读本机私有持仓生成真实复盘。</div>"
        )
    else:
        try:
            kwargs: dict[str, Any] = {"root": ROOT}
            if holdings_path is not None:
                kwargs["holdings_path"] = holdings_path
            review = build_weekly_review(**kwargs)
        except Exception as exc:  # noqa: BLE001
            try:
                with tempfile.TemporaryDirectory(prefix="fund-weekly-fallback-") as tmp:
                    review = build_weekly_review(holdings=[], private_dir=Path(tmp) / "private", root=ROOT)
                review.setdefault("warnings", [])
                review["warnings"] = list(review.get("warnings") or []) + [f"真实持仓读取失败，已降级为空持仓：{type(exc).__name__}"]
            except Exception:
                review = {
                    "week_of": "",
                    "summary": {"action": "setup_needed", "headline": "复盘暂不可用", "reasons": []},
                    "holdings_status": {"status": "error", "message": "复盘生成失败"},
                    "disclaimer": "仅用于研究演示，不构成投资建议。",
                }
        note = (
            '<div class="integration-note integration-privacy" role="note"><strong>本周该不该动 · 本机私有只读：</strong>'
            "每周复盘只读本机私有持仓与公开数据生成，不写入仓库/公开页；结果仅供纪律参考，不构成投资建议。</div>"
        )
    try:
        body = render_weekly_review_html(review, standalone=False)
    except Exception as exc:  # noqa: BLE001
        body = f'<section id="weekly-review"><h2>本周「该不该动」复盘暂不可用</h2><p class="small muted">渲染失败：{_esc(type(exc).__name__)}</p></section>'
    return f'<div class="weekly-wrap" id="weekly-review-wrap">{note}{body}</div>'


def _refresh_status_html(static_mode: bool) -> str:
    cmd_quick = "python3 scripts/run_refresh_jobs.py --group quick --json"
    cmd_quality = "python3 -m fund_portfolio.data_quality --write --fail-on error"
    if static_mode:
        return (
            '<div class="integration-note integration-refresh" role="note"><strong>定期刷新（公开静态页不读取本机状态）：</strong>'
            f"本地可运行 <code>{_esc(cmd_quick)}</code> 刷新数据与报告；质量门禁 <code>{_esc(cmd_quality)}</code>。"
            "私有状态写入 ~/.local/share/fund-investment/，不进入仓库或 Pages。</div>"
        )
    try:
        from .refresh_jobs import resolve_private_dir

        status_path = resolve_private_dir() / "refresh_status.json"
        if not status_path.exists():
            return (
                '<div class="integration-note integration-refresh" role="note"><strong>定期刷新：</strong>'
                f"尚未运行（可选）。本地可运行 <code>{_esc(cmd_quick)}</code>；质量门禁 <code>{_esc(cmd_quality)}</code>。"
                "只读本机私有状态，不存在不报错。</div>"
            )
        raw = json.loads(status_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("状态文件格式无法识别")
        last_run = raw.get("last_run") if isinstance(raw.get("last_run"), dict) else raw
        finished = last_run.get("finished_at") or raw.get("updated_at") or "未知时间"
        ok = last_run.get("ok")
        summary = last_run.get("summary") if isinstance(last_run.get("summary"), dict) else {}
        failed: list[str] = []
        jobs_map = raw.get("jobs") if isinstance(raw.get("jobs"), dict) else {}
        for jid, info in jobs_map.items():
            if isinstance(info, dict) and str(info.get("status")) in ("failed", "timeout", "error", "cancelled"):
                failed.append(str(jid))
        ok_label = "全部成功/跳过" if ok is not False else "存在失败/未完成"
        parts = [f"最近刷新 {_esc(finished)} · {_esc(ok_label)}"]
        if summary:
            parts.append(
                "任务统计 ok={} / skipped={} / failed={} / timeout={}".format(
                    int(summary.get("ok", 0) or 0),
                    int(summary.get("skipped", 0) or 0),
                    int(summary.get("failed", 0) or 0),
                    int(summary.get("timeout", 0) or 0),
                )
            )
        if failed:
            parts.append("未成功任务：" + "、".join(failed[:6]))
        return (
            '<div class="integration-note integration-refresh" role="note"><strong>定期刷新状态（只读本机私有）：</strong>'
            + _esc(" · ".join(parts))
            + f"；重新运行 <code>{_esc(cmd_quick)}</code>。</div>"
        )
    except Exception:  # noqa: BLE001
        return (
            '<div class="integration-note integration-refresh" role="note"><strong>定期刷新：</strong>'
            f"状态文件无法读取（不影响质量报告）；可重新运行 <code>{_esc(cmd_quick)}</code> 更新本机私有状态。</div>"
        )


def render_quality_section(*, static_mode: bool = False) -> str:
    from .data_quality import render_quality_html

    report = _load_quality_report()
    try:
        quality_html = render_quality_html(report, standalone=False)
    except Exception as exc:  # noqa: BLE001
        quality_html = f'<section class="dq-root" id="quality-section"><h2>数据质量中心</h2><p class="small muted">渲染失败：{_esc(type(exc).__name__)}</p></section>'
    return (
        '<section class="integration-block" id="quality-section" aria-label="数据质量中心与定期刷新">'
        + _refresh_status_html(static_mode)
        + quality_html
        + "</section>"
    )


def render_import_section(*, static_mode: bool = False) -> str:
    from .statement_import import render_import_section_html

    return render_import_section_html(static_mode=static_mode)


def render_lookthrough_section() -> str:
    from .lookthrough import render_lookthrough_html

    try:
        return render_lookthrough_html()
    except Exception as exc:  # noqa: BLE001
        return (
            '<section class="card lookthrough-section" id="lookthrough-section">'
            "<h2>持仓穿透：底层重叠热力、相关性与集中度</h2>"
            f'<p class="small muted">穿透数据暂不可用（{_esc(type(exc).__name__)}）；可运行 '
            "<code>python3 -m fund_portfolio.lookthrough refresh</code> 重建。</p></section>"
        )


def render_index_tools_section() -> str:
    """首页新模块入口卡（真实摘要来自公开数据；不读取任何私有文件）。"""
    report = _load_quality_report()
    overall = report.get("overall") if isinstance(report.get("overall"), Mapping) else {}
    q_status = str(overall.get("status") or "warn")
    q_score = overall.get("score", "-")
    q_counts = overall.get("counts") if isinstance(overall.get("counts"), Mapping) else {}
    q_alerts = report.get("alerts") if isinstance(report.get("alerts"), list) else []
    q_datasets = report.get("datasets") if isinstance(report.get("datasets"), list) else []

    try:
        from .lookthrough import load_overlap_data

        overlap = load_overlap_data()
    except Exception:
        overlap = {}
    avail = overlap.get("available_count", sum(1 for f in (overlap.get("funds") or {}).values() if isinstance(f, Mapping) and f.get("available")))
    unavail = overlap.get("unavailable_count", sum(1 for f in (overlap.get("funds") or {}).values() if isinstance(f, Mapping) and not f.get("available")))
    high_warns = overlap.get("high_overlap_warnings") or []
    overlap_as_of = overlap.get("as_of") or "-"

    try:
        weekly = _static_weekly_review()
        w_summary = weekly.get("summary") if isinstance(weekly.get("summary"), Mapping) else {}
        weekly_headline = str(w_summary.get("headline") or "尚未录入持仓：先录入本机持仓，再按周复盘")
    except Exception:
        weekly_headline = "尚未录入持仓：先录入本机持仓，再按周复盘"

    try:
        rb_payload, _note, _has = _load_rebalance_payload(True)
        rb_summary = rb_payload.get("summary") if isinstance(rb_payload.get("summary"), Mapping) else {}
        bt = rb_payload.get("backtest") if isinstance(rb_payload.get("backtest"), Mapping) else {}
        bt_strategies = bt.get("strategies") if isinstance(bt.get("strategies"), Mapping) else {}
        band = bt_strategies.get("band") if isinstance(bt_strategies.get("band"), Mapping) else {}
        buy_hold = bt_strategies.get("buy_and_hold") if isinstance(bt_strategies.get("buy_and_hold"), Mapping) else {}
        rb_line = (
            f"示例 8a：{rb_summary.get('reason') or '规则评估可用'}；回测 "
            f"带宽策略 CAGR {float(band.get('cagr') or 0) * 100:.2f}% vs 买入持有 {float(buy_hold.get('cagr') or 0) * 100:.2f}%"
        )
    except Exception:
        rb_line = "规则评估与真实历史回测可用"

    cards = [
        (
            "数据质量中心",
            f"总分 {q_score} · 状态 {STATUS_LABELS.get(q_status, q_status)} · {len(q_datasets)} 个数据集 · "
            f"ok {q_counts.get('ok', 0)} / warn {q_counts.get('warn', 0)} / error {q_counts.get('error', 0)} · 告警 {len(q_alerts)} 条（可折叠）。",
            "dashboard.html#quality-section",
            "打开数据质量中心 →",
        ),
        (
            "本周该不该动 · 每周复盘",
            f"{weekly_headline}。公开页使用通用空持仓提示、不读取本机私有持仓；仅当前浏览器、不上传。",
            "dashboard.html#weekly-review",
            "查看每周复盘 →",
        ),
        (
            "对账单导入",
            "支付宝 / 天天基金 / 通用 CSV 粘贴或选文件 → 预览异常行 → 重建净持仓 → 转为持仓记录。"
            "静态页纯浏览器解析，只写当前浏览器 localStorage，不上传。",
            "dashboard.html#statement-import-section",
            "打开对账单导入 →",
        ),
        (
            "持仓穿透 / 重叠度",
            f"真实前十大持仓：{avail} 只有数据、{unavail} 只 N/A（债券/货币/黄金）；"
            f"过高重叠/相关性提示 {len(high_warns)} 条 · 数据 as_of {overlap_as_of}。",
            "dashboard.html#lookthrough-section",
            "查看持仓穿透 →",
        ),
        (
            "再平衡规则引擎",
            f"{rb_line}。含规则 chips、动作卡、偏离条与新增现金只买不卖试算。",
            "dashboard.html#rebalance-rules",
            "查看再平衡规则 →",
        ),
    ]
    card_html = "".join(
        '<article class="feature-card">'
        f"<h3>{_esc(title)}</h3>"
        f"<p>{_esc(desc)}</p>"
        f'<a class="btn" href="{_esc(href)}">{_esc(cta)}</a>'
        "</article>"
        for title, desc, href, cta in cards
    )
    return f"""
<section id="tools-section" class="section-block">
  <h2 class="section-title">新模块入口：数据质量 · 每周复盘 · 对账单导入 · 持仓穿透 · 再平衡规则</h2>
  <div class="read-guide"><strong>怎么读：</strong>五块新工具都已嵌入静态仪表盘对应 Tab（总览 / 持仓 / 再平衡），也可从下方直接进入；公开页不读取任何本机私有持仓。<span class="conclusion-tag">结论：先看数据质量 → 每周复盘 → 再按规则手动执行</span></div>
  <div class="feature-grid">{card_html}</div>
</section>
"""


load_quality_report = _load_quality_report


__all__ = [
    "load_quality_report",
    "render_rebalance_rules_section",
    "render_weekly_review_section",
    "render_quality_section",
    "render_import_section",
    "render_lookthrough_section",
    "render_index_tools_section",
]
