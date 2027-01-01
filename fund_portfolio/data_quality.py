"""数据质量中心（纯标准库、离线可运行）。

为本地 8765 仪表盘 / GitHub Pages 静态页 / 定时任务提供可复现的数据质量报告：
- 数据集注册表：元信息、必需性、新鲜度阈值、来源标注与检查器；
- ``build_quality_report(root=None, *, today=None)`` 生成确定性报告（含 sha256 账本）；
- ``render_quality_html(report, *, standalone=True)`` 渲染自包含 HTML 片段；
- CLI：``python3 -m fund_portfolio.data_quality --json|--html|--write``。

不联网、不读取环境变量值、不修改业务数据文件。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import math
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT_REL = "data/data_quality_report.json"

DISCLAIMER = (
    "数据质量报告仅基于仓库本地数据文件做离线一致性/新鲜度/结构校验，"
    "不能替代人工核对原始来源；历史分位、复权净值与指数全收益等口径差异请以来源说明为准。"
    "本报告仅用于研究演示，不构成投资建议。"
)

STATUS_ORDER = {"ok": 0, "info": 1, "warn": 2, "error": 3}
STATUS_LABEL = {"ok": "正常", "warn": "注意", "error": "告警", "info": "提示"}
STATUS_ICON = {"ok": "✓", "warn": "!", "error": "✕", "info": "i"}

# 跨源校验容差（阈值均写在报告中，便于审计）
CROSS_TOLERANCES = {
    "valuation_pe_pb_rel_pct": 5.0,       # 930955 指数 PE/PB：快照 vs 官方 factsheet
    "hithink_index_valuation_rel_pct": 10.0,  # 同花顺估值 vs 指数估值（若有重叠代码）
    "nav_latest_abs_pct": 0.5,            # 同花顺净值快照 eastmoney_latest_nav vs NAV CSV 最新
    "nav_adj_note_pct": 1.0,              # 复权口径差异提示阈值（仅 info）
    "price_vs_nav_warn_pct": 100.0,       # 场内价格 vs 单位净值极端偏离告警阈值
    "profile_vs_nav_rel_pct": 0.1,        # 021550 档案最新净值 vs NAV CSV 末行
}

# 新的一天默认阈值（在注册表中按数据性质覆写并注释）
FRESHNESS_NOTES = {
    3: "行情/净值/抓取报告：3 天内视为新鲜（覆盖周末/节假日停更）",
    7: "估值/快照/基金池/资料：7 天内视为新鲜",
    120: "季度/研究型资料（官方 factsheet、模型与前瞻假设等）：120 天",
    400: "年度/静态元数据或规则配置：400 天（无日期字段时不判过期）",
}

SOURCE_KEYS = {
    "source", "data_source", "provider", "sources", "source_note", "source_url",
}
DISCLAIMER_KEYS = {
    "disclaimer", "disclaimers", "docs", "doc", "note", "notes", "method",
    "methodology", "extraction",
}
SECRET_KEY_RE = re.compile(
    r"^(?:api[_-]?key|apikey|secret|client[_-]?secret|access[_-]?token|"
    r"auth[_-]?token|refresh[_-]?token|password|private[_-]?key|authorization)$",
    re.IGNORECASE,
)
SECRET_TEXT_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"(?i)(?:api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*['\"][A-Za-z0-9_\-]{8,}['\"]"),
]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


# ---------------------------------------------------------------------------
# 数据集注册表
# ---------------------------------------------------------------------------
# freshness_days: 新鲜度阈值（天）；freshness_optional=True 时缺日期只给 info，不降分。
# required: 缺失时 error（True）或 warn（False）。
# validators: 由 VALIDATORS 中同名函数实现，声明式附加规则也在 spec 内。
REGISTRY: list[dict[str, Any]] = [
    {
        "id": "fetch_report",
        "name": "2 年净值抓取报告",
        "path": "data/fetch_report.json",
        "kind": "json",
        "required": True,
        "freshness_days": 3,
        "as_of_fields": ["fetched_at", "as_of"],
        "validator": "fetch_report",
    },
    {
        "id": "fetch_report_10y",
        "name": "10 年净值抓取报告",
        "path": "data/fetch_report_10y.json",
        "kind": "json",
        "required": True,
        "freshness_days": 3,
        "as_of_fields": ["fetched_at", "as_of"],
        "validator": "fetch_report",
    },
    {
        "id": "valuation_snapshot",
        "name": "指数估值快照（蛋卷）",
        "path": "data/valuation_snapshot.json",
        "kind": "json",
        "required": True,
        "freshness_days": 7,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "valuation_snapshot",
    },
    {
        "id": "hithink_valuation_snapshot",
        "name": "同花顺个股估值样例快照",
        "path": "data/hithink_valuation_snapshot.json",
        "kind": "json",
        "required": True,
        "freshness_days": 7,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "hithink_valuation_snapshot",
    },
    {
        "id": "hithink_market_snapshot",
        "name": "同花顺 ETF 行情快照",
        "path": "data/hithink_market_snapshot.json",
        "kind": "json",
        "required": True,
        "freshness_days": 3,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "hithink_market_snapshot",
    },
    {
        "id": "hithink_nav_snapshot",
        "name": "同花顺基金净值快照",
        "path": "data/hithink_nav_snapshot.json",
        "kind": "json",
        "required": True,
        "freshness_days": 3,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "hithink_nav_snapshot",
    },
    {
        "id": "fund_021550_profile",
        "name": "021550.OF 基金档案",
        "path": "data/fund_021550_profile.json",
        "kind": "json",
        "required": True,
        "freshness_days": 7,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "fund_021550_profile",
    },
    {
        "id": "fund_021550_comparison",
        "name": "021550.OF 对比与指数资料",
        "path": "data/fund_021550_comparison.json",
        "kind": "json",
        "required": True,
        "freshness_days": 7,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "fund_021550_comparison",
    },
    {
        "id": "index_930955_factsheet",
        "name": "中证 930955 官方 factsheet",
        "path": "data/index_930955_factsheet.json",
        "kind": "json",
        "required": True,
        "freshness_days": 120,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "index_930955_factsheet",
    },
    {
        "id": "index_sina_links",
        "name": "指数新浪行情页链接",
        "path": "data/index_sina_links.json",
        "kind": "json",
        "required": True,
        "freshness_days": 120,
        "as_of_fields": ["verified_at", "fetched_at"],
        "extra_source_keys": ["method"],
        "validator": "index_sina_links",
    },
    {
        "id": "model_portfolios",
        "name": "模型组合配置",
        "path": "data/model_portfolios.json",
        "kind": "json",
        "required": True,
        "freshness_days": 120,
        "as_of_fields": ["forecast_basis.as_of", "as_of"],
        "validator": "model_portfolios",
    },
    {
        "id": "fund_pool",
        "name": "指数基金池",
        "path": "data/fund_pool.json",
        "kind": "json",
        "required": True,
        "freshness_days": 7,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "fund_pool",
    },
    {
        "id": "fund_metadata",
        "name": "基金元数据表",
        "path": "data/fund_metadata.csv",
        "kind": "csv",
        "required": True,
        "freshness_days": 400,
        "freshness_optional": True,
        "date_column": None,
        "as_of_fields": [],
        "docs_refs": ["docs/data-sources.md"],
        "docs_match": ["fund_metadata.csv"],
        "validator": "csv_metadata",
    },
    {
        "id": "fund_universe_nav",
        "name": "2 年基金复权净值表",
        "path": "data/fund_universe_nav.csv",
        "kind": "csv",
        "required": True,
        "freshness_days": 3,
        "date_column": "date",
        "as_of_fields": [],
        "provenance_from": ["fetch_report"],
        "validator": "csv_nav_universe",
        "options": {"required_cols": ["date", "fund_code", "nav"], "positive_cols": ["nav"], "group_col": "fund_code", "jump_threshold": 0.25},
    },
    {
        "id": "fund_universe_nav_10y",
        "name": "10 年基金复权净值表",
        "path": "data/fund_universe_nav_10y.csv",
        "kind": "csv",
        "required": True,
        "freshness_days": 3,
        "date_column": "date",
        "as_of_fields": [],
        "docs_refs": ["docs/data-sources.md"],
        "docs_match": ["fund_universe_nav_10y.csv"],
        "provenance_from": ["fetch_report_10y"],
        "validator": "csv_nav_universe",
        "options": {"required_cols": ["date", "fund_code", "nav"], "positive_cols": ["nav"], "group_col": "fund_code", "jump_threshold": 0.25},
    },
    {
        "id": "fund_021550_nav",
        "name": "021550.OF 复权净值表",
        "path": "data/fund_021550_nav.csv",
        "kind": "csv",
        "required": True,
        "freshness_days": 3,
        "date_column": "date",
        "as_of_fields": [],
        "docs_refs": ["docs/data-sources.md"],
        "docs_match": ["fund_021550_nav.csv"],
        "validator": "csv_timeseries",
        "options": {
            "required_cols": ["date", "unit_nav", "adj_nav"],
            "positive_cols": ["unit_nav", "adj_nav"],
            "jump_threshold": 0.25,
            "dividend_lookup_file": "data/fund_021550_profile.json",
        },
    },
    {
        "id": "index_930955_price",
        "name": "930955 价格指数历史行情",
        "path": "data/index_930955_price.csv",
        "kind": "csv",
        "required": True,
        "freshness_days": 3,
        "date_column": "date",
        "as_of_fields": [],
        "docs_refs": ["docs/data-sources.md"],
        "docs_match": ["index_930955_price.csv"],
        "validator": "csv_timeseries",
        "options": {
            "required_cols": ["date", "close"],
            "positive_cols": ["close"],
            "optional_positive_cols": ["pe_ttm"],
            "jump_threshold": 0.25,
        },
    },
    {
        "id": "index_930955_total_return",
        "name": "930955 全收益指数历史行情",
        "path": "data/index_930955_total_return.csv",
        "kind": "csv",
        "required": True,
        "freshness_days": 3,
        "date_column": "date",
        "as_of_fields": [],
        "docs_refs": ["docs/data-sources.md"],
        "docs_match": ["index_930955_total_return.csv"],
        "validator": "csv_timeseries",
        "options": {
            "required_cols": ["date", "close"],
            "positive_cols": ["close"],
            "jump_threshold": 0.25,
        },
    },
    {
        "id": "index_930955_proxy_008114_nav",
        "name": "930955 同指数代理 008114 净值",
        "path": "data/index_930955_proxy_008114_nav.csv",
        "kind": "csv",
        "required": True,
        "freshness_days": 3,
        "date_column": "date",
        "as_of_fields": [],
        "docs_refs": ["docs/data-sources.md"],
        "docs_match": ["index_930955_proxy_008114_nav.csv"],
        "validator": "csv_timeseries",
        "options": {
            "required_cols": ["date", "adj_nav"],
            "positive_cols": ["adj_nav"],
            "jump_threshold": 0.25,
        },
    },
    {
        "id": "sample_portfolio",
        "name": "示例组合",
        "path": "data/sample_portfolio.json",
        "kind": "json",
        "required": False,
        "freshness_days": 120,
        "as_of_fields": ["as_of", "fetched_at"],
        "validator": "sample_portfolio",
    },
    {
        "id": "sample_nav",
        "name": "示例组合净值表",
        "path": "data/sample_nav.csv",
        "kind": "csv",
        "required": False,
        "freshness_days": 3,
        "date_column": "date",
        "as_of_fields": [],
        "provenance_from": ["sample_portfolio"],
        "validator": "csv_nav_universe",
        "options": {"required_cols": ["date", "fund_code", "nav"], "positive_cols": ["nav"], "group_col": "fund_code", "jump_threshold": 0.25},
    },
    {
        "id": "forward_assumptions",
        "name": "前瞻假设",
        "path": "data/forward_assumptions.json",
        "kind": "json",
        "required": True,
        "freshness_days": 120,
        "as_of_fields": ["as_of"],
        "validator": "forward_assumptions",
    },
    {
        "id": "valuation_config",
        "name": "估值规则配置",
        "path": "data/valuation_config.json",
        "kind": "json",
        "required": True,
        "freshness_days": 400,
        "freshness_optional": True,
        "as_of_fields": ["as_of"],
        "validator": "valuation_config",
    },
    {
        "id": "screening_config",
        "name": "选基筛选配置",
        "path": "data/screening_config.json",
        "kind": "json",
        "required": True,
        "freshness_days": 400,
        "freshness_optional": True,
        "as_of_fields": ["as_of"],
        "validator": "screening_config",
    },
]

REGISTRY_BY_ID = {spec["id"]: spec for spec in REGISTRY}


# ---------------------------------------------------------------------------
# 通用辅助
# ---------------------------------------------------------------------------
def _check(cid: str, status: str, message: str, detail: Any | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"id": cid, "status": status, "message": message}
    if detail is not None:
        item["detail"] = detail
    return item


def _worst(statuses: Iterable[str]) -> str:
    worst = "ok"
    for status in statuses:
        if STATUS_ORDER.get(status, 0) > STATUS_ORDER.get(worst, 0):
            worst = status
    return worst


def _round(value: float | None, digits: int = 4) -> float | None:
    if value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return round(float(value), digits)


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not DATE_RE.match(s):
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _lookup_path(data: Any, dotted: str) -> tuple[Any, bool]:
    cur = data
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None, False
    return cur, True


def _iter_pairs(obj: Any, path: str = ""):
    if isinstance(obj, dict):
        for key, value in obj.items():
            child = f"{path}.{key}" if path else str(key)
            yield child, str(key), value
            yield from _iter_pairs(value, child)
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            yield from _iter_pairs(value, f"{path}[{idx}]")


def _find_nonfinite(obj: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(obj, float):
        if not math.isfinite(obj):
            found.append(path or "$")
    elif isinstance(obj, dict):
        for key, value in obj.items():
            found.extend(_find_nonfinite(value, f"{path}.{key}" if path else str(key)))
    elif isinstance(obj, list):
        for idx, value in enumerate(obj):
            found.extend(_find_nonfinite(value, f"{path}[{idx}]"))
    return found


def _status_from_issues(issues: list[tuple[str, str]]) -> str:
    """issues: [(severity, message)] -> worst severity/status."""
    if not issues:
        return "ok"
    return _worst(sev for sev, _ in issues)


class DataParseError(ValueError):
    pass


# ---------------------------------------------------------------------------
# 解析与基础检查
# ---------------------------------------------------------------------------
def _parse_file(path: Path, kind: str) -> tuple[Any, str]:
    if not path.is_file():
        raise FileNotFoundError(str(path))
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise DataParseError(f"文件读取失败：{type(exc).__name__}") from exc
    if not raw.strip():
        raise DataParseError("空文件")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DataParseError(f"编码错误（需要 UTF-8）：{exc.reason}") from exc
    if kind == "json":
        try:
            return json.loads(text), f"JSON 解析成功（{len(raw)} 字节）"
        except json.JSONDecodeError as exc:
            raise DataParseError(f"JSON 损坏：第 {exc.lineno} 行第 {exc.colno} 列 {exc.msg}") from exc
        except ValueError as exc:
            raise DataParseError(f"JSON 损坏：{type(exc).__name__}") from exc
    if kind == "csv":
        try:
            rows = list(csv.reader(io.StringIO(text)))
        except csv.Error as exc:
            raise DataParseError(f"CSV 损坏：{exc}") from exc
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        if not rows:
            raise DataParseError("CSV 空文件")
        header = [cell.strip() for cell in rows[0]]
        if not header or all(not cell for cell in header):
            raise DataParseError("CSV 缺少表头")
        data_rows: list[dict[str, Any]] = []
        width_issues = 0
        for row in rows[1:]:
            if len(row) != len(header):
                width_issues += 1
            padded = list(row) + [""] * max(0, len(header) - len(row))
            data_rows.append({header[i]: (padded[i].strip() if i < len(padded) else "") for i in range(len(header)) if header[i]})
        if not data_rows:
            raise DataParseError("CSV 无数据行")
        return {"header": header, "rows": data_rows, "width_issues": width_issues}, f"CSV 解析成功（{len(data_rows)} 行，{len(header)} 列）"
    raise DataParseError(f"未知数据类型：{kind}")


def _extract_as_of(spec: Mapping[str, Any], data: Any) -> tuple[date | None, str | None, str]:
    """返回 (as_of_date, as_of_raw, reason)。"""
    if spec.get("kind") == "csv":
        col = spec.get("date_column")
        if not col:
            return None, None, "static"
        rows = data.get("rows", []) if isinstance(data, dict) else []
        parsed: list[tuple[date, str]] = []
        for row in rows:
            value = row.get(col)
            d = _parse_date(value)
            if d is not None:
                parsed.append((d, value.strip()))
        if not parsed:
            return None, None, "missing"
        d, raw = max(parsed, key=lambda item: item[0])
        return d, raw, "ok"
    # JSON
    fields = spec.get("as_of_fields") or []
    for field in fields:
        value, present = _lookup_path(data, field)
        if not present or value is None or (isinstance(value, str) and not value.strip()):
            continue
        if isinstance(value, str):
            d = _parse_date(value)
            if d is not None:
                return d, value.strip(), "ok"
            return None, value.strip(), "invalid"
    return None, None, "missing"


def _freshness_check(spec: Mapping[str, Any], as_of_date: date | None, as_of_raw: str | None,
                     reason: str, today: date) -> tuple[dict[str, Any], int | None]:
    threshold = spec.get("freshness_days")
    optional = bool(spec.get("freshness_optional"))
    if as_of_date is None:
        age_days = None
        if reason == "static" or optional:
            detail = {"age_days": None, "threshold_days": threshold, "state": "unknown"}
            msg = "无日期字段或为静态/规则配置，跳过新鲜度判断"
            return _check("freshness", "info", msg, detail), age_days
        detail = {"age_days": None, "threshold_days": threshold, "state": "unknown"}
        status = "warn"
        msg = "缺少可解析的 as_of/fetched_at/updated_at 日期字段，无法判断新鲜度"
        if reason == "invalid":
            msg = f"日期字段无法解析（{as_of_raw!r}），无法判断新鲜度"
        return _check("freshness", status, msg, detail), age_days
    age_days = (today - as_of_date).days
    detail = {
        "age_days": age_days,
        "threshold_days": threshold,
        "state": "fresh",
        "as_of": as_of_date.isoformat(),
        "reference_date": today.isoformat(),
    }
    if threshold is None:
        return _check("freshness", "info", f"as_of={as_of_date.isoformat()}，未设新鲜度阈值", detail), age_days
    if age_days < 0:
        detail["state"] = "future"
        return (
            _check(
                "freshness", "warn",
                f"as_of={as_of_date.isoformat()} 晚于参考日 {today.isoformat()}（未来 {-age_days} 天），请核对来源日期",
                detail,
            ),
            age_days,
        )
    if age_days <= threshold:
        return (
            _check(
                "freshness", "ok",
                f"as_of={as_of_date.isoformat()}，距参考日 {age_days} 天（新鲜，阈值 {threshold} 天）",
                detail,
            ),
            age_days,
        )
    if age_days <= threshold * 2:
        detail["state"] = "stale"
        return (
            _check(
                "freshness", "warn",
                f"as_of={as_of_date.isoformat()}，距参考日 {age_days} 天（过期 stale，阈值 {threshold} 天）",
                detail,
            ),
            age_days,
        )
    detail["state"] = "very_stale"
    return (
        _check(
            "freshness", "error",
            f"as_of={as_of_date.isoformat()}，距参考日 {age_days} 天（严重过期 very_stale，阈值 {threshold} 天）",
            detail,
        ),
        age_days,
    )


def _provenance_info(spec: Mapping[str, Any], data: Any, parsed: Mapping[str, Any],
                     root: Path) -> tuple[dict[str, Any], str | None]:
    source_keys = set(SOURCE_KEYS) | set(spec.get("extra_source_keys", []))
    disclaimer_keys = set(DISCLAIMER_KEYS) | set(spec.get("extra_disclaimer_keys", []))
    has_source = False
    has_disclaimer = False
    source_value: str | None = None
    nested_sources: list[str] = []
    for path, key, value in _iter_pairs(data):
        key_l = key.lower()
        if key_l in source_keys and isinstance(value, str) and value.strip():
            has_source = True
            if "." not in path and "[" not in path:
                source_value = source_value or value.strip()
            nested_sources.append(value.strip())
        if key_l in disclaimer_keys and isinstance(value, str) and value.strip():
            has_disclaimer = True
    # 顶层 source/as_of 字段（显式声明）
    for field in spec.get("source_fields", []):
        value, present = _lookup_path(data, field)
        if present and isinstance(value, str) and value.strip():
            has_source = True
            source_value = source_value or value.strip()
    docs_found: list[str] = []
    docs_matched: list[str] = []
    for rel in spec.get("docs_refs", []):
        doc_path = root / rel
        try:
            text = doc_path.read_text(encoding="utf-8", errors="ignore") if doc_path.is_file() else ""
        except OSError:
            text = ""
        if text.strip():
            docs_found.append(rel)
            matches = spec.get("docs_match") or []
            if not matches or any(token in text for token in matches):
                docs_matched.append(rel)
    if docs_matched:
        has_disclaimer = True
    for companion_id in spec.get("provenance_from", []):
        companion = parsed.get(companion_id)
        if companion is None:
            # 注册表按 id 排序执行，伴生数据集可能尚未扫描；按需懒解析
            comp_spec = REGISTRY_BY_ID.get(companion_id)
            if comp_spec is not None:
                try:
                    companion, _msg = _parse_file(root / comp_spec["path"], comp_spec["kind"])
                except (DataParseError, OSError):
                    companion = None
        if companion is None:
            continue
        for _path, key, value in _iter_pairs(companion):
            key_l = key.lower()
            if key_l in SOURCE_KEYS and isinstance(value, str) and value.strip():
                has_source = True
                source_value = source_value or value.strip()
                break
        for _path, key, value in _iter_pairs(companion):
            key_l = key.lower()
            if key_l in DISCLAIMER_KEYS and isinstance(value, str) and value.strip():
                has_disclaimer = True
                break
    if source_value is None and nested_sources:
        source_value = nested_sources[0]
    if source_value is None and docs_matched:
        source_value = f"docs:{docs_matched[0]}"
    detail = {
        "has_source": has_source,
        "has_disclaimer_or_docs": has_disclaimer,
        "docs_matched": sorted(docs_matched),
        "provenance_from": sorted(spec.get("provenance_from", [])),
    }
    if has_source or has_disclaimer:
        missing = []
        if not has_source:
            missing.append("source")
        if not has_disclaimer:
            missing.append("disclaimer/docs")
        msg = "来源标注完整"
        if missing:
            msg = f"来源标注部分缺失（缺少 {'、'.join(missing)}），已有其余标注"
        return _check("provenance", "ok", msg, detail), source_value
    return (
        _check("provenance", "warn", "缺少来源标注（source/来源字段/免责声明/docs 引用均未发现）", detail),
        source_value,
    )


def _key_leak_check(data: Any, raw_text: str) -> dict[str, Any] | None:
    fields: list[str] = []
    for path, key, _value in _iter_pairs(data):
        if SECRET_KEY_RE.match(key):
            fields.append(path)
    hits = 0
    for pattern in SECRET_TEXT_PATTERNS:
        hits += len(pattern.findall(raw_text))
    if not fields and not hits:
        return None
    detail = {"suspicious_field_count": len(fields), "suspicious_token_pattern_count": hits}
    if fields:
        detail["fields"] = fields[:10]
    return _check(
        "key_leak", "warn",
        "检测到疑似敏感字段或令牌模式（仅记录位置/数量，不记录其值）",
        detail,
    )


# ---------------------------------------------------------------------------
# 数据集校验器
# ---------------------------------------------------------------------------
def _issues_check(cid: str, issues: list[tuple[str, str]], ok_message: str,
                  detail_key: str = "issues", max_detail: int = 12) -> dict[str, Any]:
    status = _status_from_issues(issues)
    if not issues:
        return _check(cid, "ok", ok_message)
    detail = {detail_key: [msg for _sev, msg in issues[:max_detail]], "issue_count": len(issues)}
    if len(issues) > max_detail:
        detail["truncated"] = len(issues) - max_detail
    prefix = "存在问题" if status != "warn" else "存在告警"
    return _check(cid, status, f"{ok_message.split('：')[0]}：{prefix} {len(issues)} 项（{issues[0][1]}）", detail)


def _require_keys(obj: Mapping[str, Any], keys: Iterable[str], issues: list[tuple[str, str]], prefix: str = "") -> None:
    for key in keys:
        if key not in obj:
            issues.append(("error", f"{prefix}缺少必需字段 {key}"))


def _validate_fetch_report(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["source", "fetched_at", "funds", "nav_rows", "per_fund"], issues)
    if issues:
        checks.append(_issues_check("schema", issues, "顶层字段齐全"))
        return checks
    checks.append(_check("schema", "ok", "顶层字段齐全"))

    issues = []
    funds = _as_float(data.get("funds"))
    nav_rows = _as_float(data.get("nav_rows"))
    if funds is None or funds <= 0 or funds != int(funds):
        issues.append(("error", "funds 应为正整数"))
    if nav_rows is None or nav_rows <= 0 or nav_rows != int(nav_rows):
        issues.append(("error", "nav_rows 应为正整数"))
    if not isinstance(data.get("failed"), list):
        issues.append(("warn", "failed 字段应为列表"))
    per_fund = data.get("per_fund")
    total_rows = 0
    if not isinstance(per_fund, dict) or not per_fund:
        issues.append(("error", "per_fund 应为非空对象"))
    else:
        if funds is not None and len(per_fund) != int(funds):
            issues.append(("warn", f"funds={int(funds)} 与 per_fund 数量 {len(per_fund)} 不一致"))
        for code, item in sorted(per_fund.items()):
            if not isinstance(item, dict):
                issues.append(("error", f"per_fund.{code} 应为对象"))
                continue
            rows = _as_float(item.get("rows"))
            if rows is None or rows <= 0:
                issues.append(("error", f"per_fund.{code}.rows 应为正数"))
            else:
                total_rows += int(rows)
            start = _parse_date(item.get("start"))
            end = _parse_date(item.get("end"))
            if start is None or end is None:
                issues.append(("warn", f"per_fund.{code} start/end 日期无法解析"))
            elif start > end:
                issues.append(("error", f"per_fund.{code} start 晚于 end"))
            if not str(item.get("name", "")).strip():
                issues.append(("warn", f"per_fund.{code} 缺少 name"))
    if nav_rows is not None and total_rows and int(nav_rows) != total_rows:
        issues.append(("warn", f"nav_rows={int(nav_rows)} 与 per_fund 行数合计 {total_rows} 不一致"))
    checks.append(_issues_check("values", issues, "字段与数值校验通过"))
    return checks


def _validate_valuation_snapshot(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["indices", "source", "as_of"], schema_issues)
    indices = data.get("indices")
    if not isinstance(indices, dict) or not indices:
        schema_issues.append(("error", "indices 应为非空对象"))
        indices = {}
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    seen_codes: set[str] = set()
    dup_codes: list[str] = []
    for key in sorted(indices.keys()):
        item = indices[key]
        if not isinstance(item, dict):
            value_issues.append(("error", f"indices.{key} 应为对象"))
            continue
        code = str(item.get("code") or key)
        if code in seen_codes:
            dup_codes.append(code)
        seen_codes.add(code)
        if item.get("code") is not None and str(item.get("code")) != str(key):
            value_issues.append(("warn", f"indices.{key}.code={item.get('code')} 与键名不一致"))
        status = item.get("status")
        if status not in {"ok", "pending_data", "not_applicable"}:
            value_issues.append(("warn", f"indices.{key}.status={status!r} 未知"))
        pe = item.get("pe")
        pb = item.get("pb")
        if status == "ok":
            for name, val in (("pe", pe), ("pb", pb)):
                num = _as_float(val)
                if num is None or num <= 0:
                    value_issues.append(("error", f"indices.{key}.{name} 应为正数，实际 {val!r}"))
        else:
            for name, val in (("pe", pe), ("pb", pb)):
                if val is None:
                    continue
                num = _as_float(val)
                if num is None or num <= 0:
                    value_issues.append(("error", f"indices.{key}.{name} 非空时必须为正数，实际 {val!r}"))
        pct_fields = ("pe_percentile", "pb_percentile", "percentile")
        pcts: dict[str, float | None] = {}
        for field in pct_fields:
            val = item.get(field)
            if val is None:
                pcts[field] = None
                continue
            num = _as_float(val)
            if num is None or num < 0.0 or num > 1.0:
                value_issues.append(("error", f"indices.{key}.{field} 越界（应 0-1），实际 {val!r}"))
                pcts[field] = None
            else:
                pcts[field] = num
        combined = pcts.get("percentile")
        pe_p = pcts.get("pe_percentile")
        pb_p = pcts.get("pb_percentile")
        if combined is not None and pe_p is not None and pb_p is not None:
            expected = (pe_p + pb_p) / 2.0
            if abs(combined - expected) > 0.01:
                value_issues.append((
                    "warn",
                    f"indices.{key}.percentile={combined} 与 PE/PB 分位均值 {expected:.4f} 偏差超过 0.01",
                ))
        if status == "ok" and combined is None:
            value_issues.append(("warn", f"indices.{key} status=ok 但 percentile 缺失"))
        as_of = item.get("as_of")
        if as_of is not None and _parse_date(as_of) is None:
            value_issues.append(("error", f"indices.{key}.as_of 日期无法解析：{as_of!r}"))
        if not str(item.get("name", "")).strip():
            value_issues.append(("warn", f"indices.{key} 缺少 name"))
        if status in {"ok", "pending_data"} and not str(item.get("source", "")).strip():
            value_issues.append(("warn", f"indices.{key} 缺少 source"))
    if dup_codes:
        value_issues.append(("error", f"指数代码重复：{sorted(set(dup_codes))}"))
    checks.append(_issues_check("values", value_issues, "估值字段、分位与状态校验通过"))
    return checks


def _validate_hithink_valuation(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["items", "source", "as_of"], schema_issues)
    items = data.get("items")
    if not isinstance(items, list) or not items:
        schema_issues.append(("error", "items 应为非空列表"))
        items = []
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            value_issues.append(("error", "items 元素应为对象"))
            continue
        ticker = str(item.get("ticker") or item.get("thscode") or "").strip()
        if not ticker:
            value_issues.append(("error", "items 缺少 ticker/thscode"))
        elif ticker in seen:
            value_issues.append(("error", f"重复估值代码 {ticker}"))
        seen.add(ticker)
        for field in ("pe_ttm", "pe_mrq", "pb_mrq", "ps_ttm", "pcf_ttm"):
            val = item.get(field)
            if val is None:
                continue
            num = _as_float(val)
            if num is None or num <= 0:
                value_issues.append(("error", f"{ticker}.{field} 应为正数，实际 {val!r}"))
        if _parse_date(item.get("as_of")) is None:
            value_issues.append(("warn", f"{ticker}.as_of 日期无法解析"))
        if not str(item.get("name", "")).strip():
            value_issues.append(("warn", f"{ticker} 缺少 name"))
    if not isinstance(data.get("index_valuation_supported"), bool):
        value_issues.append(("warn", "index_valuation_supported 应为布尔值"))
    checks.append(_issues_check("values", value_issues, "个股估值数值与代码校验通过"))
    probes = data.get("index_probes")
    if isinstance(probes, list):
        checks.append(_check(
            "scope", "info",
            f"能力边界：指数估值支持={data.get('index_valuation_supported')}；已记录 {len(probes)} 个指数探测",
        ))
    return checks


def _validate_hithink_market(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["items", "summary", "source", "as_of"], schema_issues)
    items = data.get("items")
    if not isinstance(items, list) or not items:
        schema_issues.append(("error", "items 应为非空列表"))
        items = []
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    if summary:
        total = _as_float(summary.get("total"))
        available = _as_float(summary.get("available"))
        missing = _as_float(summary.get("missing"))
        if total is None or int(total) != len(items):
            value_issues.append(("warn", f"summary.total={summary.get('total')} 与 items 数量 {len(items)} 不一致"))
        if available is not None and missing is not None and total is not None:
            if int(available) + int(missing) != int(total):
                value_issues.append(("warn", "summary available+missing 不等于 total"))
        if available is not None and int(available) != len(items):
            value_issues.append(("warn", f"summary.available={int(available)} 与 items 数量 {len(items)} 不一致"))

    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            value_issues.append(("error", "items 元素应为对象"))
            continue
        code = str(item.get("fund_code") or "").strip()
        if not code:
            value_issues.append(("error", "items 缺少 fund_code"))
        elif code in seen:
            value_issues.append(("error", f"重复基金代码 {code}"))
        seen.add(code)
        last = _as_float(item.get("last_price"))
        prev = _as_float(item.get("prev_price"))
        if last is None or last <= 0:
            value_issues.append(("error", f"{code}.last_price 应为正数，实际 {item.get('last_price')!r}"))
        if prev is None or prev <= 0:
            value_issues.append(("error", f"{code}.prev_price 应为正数，实际 {item.get('prev_price')!r}"))
        high = _as_float(item.get("high_price"))
        low = _as_float(item.get("low_price"))
        if high is not None and low is not None and high < low:
            value_issues.append(("error", f"{code}.high_price 小于 low_price"))
        change = _as_float(item.get("price_change"))
        if last is not None and prev is not None and change is not None:
            if abs((last - prev) - change) > 0.02:
                value_issues.append(("warn", f"{code} price_change 与 last_price-prev_price 不一致"))
        ratio = item.get("price_change_ratio_pct")
        if ratio is not None:
            num = _as_float(ratio)
            if num is None:
                value_issues.append(("error", f"{code}.price_change_ratio_pct 应为有限数值"))
            elif abs(num) > 50:
                value_issues.append(("warn", f"{code}.price_change_ratio_pct={num} 单日涨跌幅异常"))
        if str(item.get("status", "ok")) != "ok":
            value_issues.append(("warn", f"{code}.status={item.get('status')!r}"))
    checks.append(_issues_check("values", value_issues, "行情字段与 summary 校验通过"))
    return checks


def _validate_hithink_nav(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["items", "summary", "source", "as_of"], schema_issues)
    items = data.get("items")
    if not isinstance(items, list) or not items:
        schema_issues.append(("error", "items 应为非空列表"))
        items = []
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    if summary:
        total = _as_float(summary.get("total"))
        available = _as_float(summary.get("available"))
        if total is not None and int(total) != len(items):
            value_issues.append(("warn", f"summary.total={summary.get('total')} 与 items 数量 {len(items)} 不一致"))
        if available is not None and int(available) != len(items):
            value_issues.append(("warn", f"summary.available={int(available)} 与 items 数量 {len(items)} 不一致"))
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            value_issues.append(("error", "items 元素应为对象"))
            continue
        code = str(item.get("fund_code") or "").strip()
        if not code:
            value_issues.append(("error", "items 缺少 fund_code"))
        elif code in seen:
            value_issues.append(("error", f"重复基金代码 {code}"))
        seen.add(code)
        for field in ("unit_nav", "adj_nav"):
            val = item.get(field)
            num = _as_float(val)
            if num is None or num <= 0:
                value_issues.append(("error", f"{code}.{field} 应为正数，实际 {val!r}"))
        if _parse_date(item.get("nav_date_iso")) is None:
            value_issues.append(("error", f"{code}.nav_date_iso 日期无法解析"))
        chg = item.get("chg_pct")
        if chg is not None and _as_float(chg) is None:
            value_issues.append(("error", f"{code}.chg_pct 应为有限数值"))
        if str(item.get("status", "ok")) != "ok":
            value_issues.append(("warn", f"{code}.status={item.get('status')!r}"))
    checks.append(_issues_check("values", value_issues, "净值字段与 summary 校验通过"))
    return checks


def _validate_fund_021550_profile(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["fund_code", "name", "inception_date", "latest_nav", "history", "dividends", "as_of"], schema_issues)
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    if _parse_date(data.get("inception_date")) is None:
        value_issues.append(("error", "inception_date 日期无法解析"))
    latest = data.get("latest_nav")
    if not isinstance(latest, dict):
        value_issues.append(("error", "latest_nav 应为对象"))
    else:
        for field in ("unit_nav", "adj_nav"):
            num = _as_float(latest.get(field))
            if num is None or num <= 0:
                value_issues.append(("error", f"latest_nav.{field} 应为正数，实际 {latest.get(field)!r}"))
        if _parse_date(latest.get("date")) is None:
            value_issues.append(("error", "latest_nav.date 日期无法解析"))
        chg = latest.get("chg_pct")
        if chg is not None and _as_float(chg) is None:
            value_issues.append(("error", "latest_nav.chg_pct 应为有限数值"))
    history = data.get("history")
    if isinstance(history, dict):
        nav_count = _as_float(history.get("nav_count"))
        if nav_count is None or nav_count <= 0:
            value_issues.append(("error", "history.nav_count 应为正数"))
        years = _as_float(history.get("years"))
        if years is not None and years <= 0:
            value_issues.append(("error", "history.years 应为正数"))
    dividends = data.get("dividends")
    if isinstance(dividends, dict):
        count = _as_float(dividends.get("count"))
        records = dividends.get("records")
        if not isinstance(records, list):
            value_issues.append(("error", "dividends.records 应为列表"))
            records = []
        if count is None or int(count) != len(records):
            value_issues.append(("error", f"dividends.count={dividends.get('count')} 与 records 数量 {len(records)} 不一致"))
        total = _as_float(dividends.get("total_per_unit"))
        if total is None or total <= 0:
            value_issues.append(("error", "dividends.total_per_unit 应为正数"))
        dates_seen: list[str] = []
        total_cash = 0.0
        for idx, rec in enumerate(records):
            if not isinstance(rec, dict):
                value_issues.append(("error", f"dividends.records[{idx}] 应为对象"))
                continue
            ex_date = rec.get("ex_dividend_date")
            if _parse_date(ex_date) is None:
                value_issues.append(("error", f"dividends.records[{idx}].ex_dividend_date 日期无法解析"))
            else:
                dates_seen.append(str(ex_date))
            cash = _as_float(rec.get("per_unit_cash"))
            if cash is None or cash <= 0:
                value_issues.append(("error", f"dividends.records[{idx}].per_unit_cash 应为正数"))
            else:
                total_cash += cash
        if dates_seen != sorted(dates_seen):
            value_issues.append(("warn", "dividends.records.ex_dividend_date 未按日期升序"))
        if len(dates_seen) != len(set(dates_seen)):
            value_issues.append(("error", "dividends.records 存在重复除息日"))
        if total is not None and total_cash > 0 and abs(total - total_cash) > 0.001:
            value_issues.append(("warn", f"dividends.total_per_unit={total} 与记录合计 {total_cash:.4f} 不一致"))
    returns = data.get("returns_pct")
    if isinstance(returns, dict):
        for key, val in sorted(returns.items()):
            if key == "source" or val is None:
                continue
            if _as_float(val) is None:
                value_issues.append(("error", f"returns_pct.{key} 应为有限数值或 null"))
    drawdowns = data.get("drawdowns_pct")
    if isinstance(drawdowns, dict):
        for key, val in sorted(drawdowns.items()):
            if key == "source" or val is None:
                continue
            num = _as_float(val)
            if num is None or num < 0:
                value_issues.append(("error", f"drawdowns_pct.{key} 应为非负数"))
    fees = data.get("fees")
    if isinstance(fees, dict) and isinstance(fees.get("ongoing"), dict):
        ongoing = _as_float(fees["ongoing"].get("ongoing_total_pct"))
        if ongoing is None or ongoing < 0:
            value_issues.append(("error", "fees.ongoing.ongoing_total_pct 应为非负数"))
    checks.append(_issues_check("values", value_issues, "档案净值/分红/收益字段校验通过"))
    return checks


def _validate_fund_021550_comparison(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["as_of", "overlap_comparison", "sources", "disclaimer"], schema_issues)
    if not isinstance(data.get("overlap_comparison"), list) or not data.get("overlap_comparison"):
        schema_issues.append(("error", "overlap_comparison 应为非空列表"))
    if not isinstance(data.get("sources"), list) or not data.get("sources"):
        schema_issues.append(("error", "sources 应为非空列表"))
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    window = data.get("overlap_window")
    if isinstance(window, dict):
        start = _parse_date(window.get("start"))
        end = _parse_date(window.get("end"))
        if start is None or end is None:
            value_issues.append(("error", "overlap_window start/end 日期无法解析"))
        elif start > end:
            value_issues.append(("error", "overlap_window start 晚于 end"))
    seen: set[str] = set()
    for idx, item in enumerate(data.get("overlap_comparison") or []):
        if not isinstance(item, dict):
            value_issues.append(("error", f"overlap_comparison[{idx}] 应为对象"))
            continue
        code = str(item.get("code") or "").strip()
        if not code:
            value_issues.append(("error", f"overlap_comparison[{idx}] 缺少 code"))
        elif code in seen:
            value_issues.append(("error", f"overlap_comparison 重复代码 {code}"))
        seen.add(code)
        for field in ("fee_rate_pct", "tracking_error_pct"):
            if item.get(field) is None:
                continue
            num = _as_float(item.get(field))
            if num is None or num < 0:
                value_issues.append(("error", f"{code}.{field} 应为非负数"))
    embedded = data.get("index_930955_factsheet")
    if isinstance(embedded, dict):
        valuation = embedded.get("valuation")
        if isinstance(valuation, dict):
            for field in ("pe_ttm", "pb"):
                num = _as_float(valuation.get(field))
                if num is None or num <= 0:
                    value_issues.append(("error", f"内嵌 factsheet.valuation.{field} 应为正数"))
    checks.append(_issues_check("values", value_issues, "对比区间与对比项字段校验通过"))
    return checks


def _validate_index_930955_factsheet(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["index_code", "as_of", "valuation", "basic", "performance_price_index_pct"], schema_issues)
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    valuation = data.get("valuation")
    if not isinstance(valuation, dict):
        value_issues.append(("error", "valuation 应为对象"))
    else:
        for field in ("pe_ttm", "pb"):
            num = _as_float(valuation.get(field))
            if num is None or num <= 0:
                value_issues.append(("error", f"valuation.{field} 应为正数，实际 {valuation.get(field)!r}"))
        dy = _as_float(valuation.get("dividend_yield"))
        if dy is None or dy < 0 or dy > 1:
            value_issues.append(("error", f"valuation.dividend_yield 应在 0-1 比例区间，实际 {valuation.get('dividend_yield')!r}"))
    basic = data.get("basic")
    if isinstance(basic, dict):
        constituents = _as_float(basic.get("constituents"))
        if constituents is None or constituents <= 0:
            value_issues.append(("error", "basic.constituents 应为正数"))
        if not str(basic.get("total_return_index", "")).strip():
            value_issues.append(("warn", "basic.total_return_index 缺失"))
    perf = data.get("performance_price_index_pct")
    if isinstance(perf, dict):
        for key, val in sorted(perf.items()):
            if _as_float(val) is None:
                value_issues.append(("error", f"performance_price_index_pct.{key} 应为有限数值"))
    checks.append(_issues_check("values", value_issues, "factsheet 估值/基本资料/业绩字段校验通过"))
    return checks


def _validate_index_sina_links(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["verified_at", "links"], schema_issues)
    links = data.get("links")
    if not isinstance(links, dict) or not links:
        schema_issues.append(("error", "links 应为非空对象"))
        links = {}
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    seen_urls: set[str] = set()
    for code, item in sorted(links.items()):
        if not isinstance(item, dict):
            value_issues.append(("error", f"links.{code} 应为对象"))
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            value_issues.append(("error", f"links.{code}.url 不是 http(s) 链接"))
        elif url in seen_urls:
            value_issues.append(("warn", f"links.{code}.url 重复"))
        seen_urls.add(url)
        status_code = _as_float(item.get("verified_status"))
        if status_code is None or int(status_code) != 200:
            value_issues.append(("warn", f"links.{code}.verified_status={item.get('verified_status')!r} 非 200"))
        if not str(item.get("name", "")).strip():
            value_issues.append(("warn", f"links.{code} 缺少 name"))
    checks.append(_issues_check("values", value_issues, "链接与校验状态字段通过"))
    return checks


def _validate_model_portfolios(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    weight_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["models", "disclaimer"], schema_issues)
    models = data.get("models")
    if not isinstance(models, list) or not models:
        schema_issues.append(("error", "models 应为非空列表"))
        models = []
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    seen_ids: set[str] = set()
    tol = 0.005
    for idx, model in enumerate(models):
        if not isinstance(model, dict):
            value_issues.append(("error", f"models[{idx}] 应为对象"))
            continue
        mid = str(model.get("id") or f"#{idx}")
        if mid in seen_ids:
            value_issues.append(("error", f"模型 id 重复：{mid}"))
        seen_ids.add(mid)
        if not str(model.get("name", "")).strip():
            value_issues.append(("warn", f"模型 {mid} 缺少 name"))
        for field in ("index_category_weights", "sub_allocation"):
            weights = model.get(field)
            if not isinstance(weights, dict) or not weights:
                weight_issues.append(("error", f"模型 {mid}.{field} 应为非空对象"))
                continue
            total = 0.0
            for key, val in sorted(weights.items()):
                num = _as_float(val)
                if num is None:
                    weight_issues.append(("error", f"模型 {mid}.{field}.{key} 不是有限数值"))
                    continue
                if num < 0 or num > 1:
                    weight_issues.append(("error", f"模型 {mid}.{field}.{key}={num} 超出 [0,1]"))
                total += num
            if abs(total - 1.0) > tol:
                weight_issues.append(("error", f"模型 {mid}.{field} 权重和={total:.4f}，不为 1（容差 {tol}）"))
        satellites = model.get("conditional_satellites")
        if satellites is not None:
            if not isinstance(satellites, list):
                value_issues.append(("warn", f"模型 {mid}.conditional_satellites 应为列表"))
            else:
                for sat in satellites:
                    if not isinstance(sat, dict):
                        value_issues.append(("error", f"模型 {mid} conditional_satellites 元素应为对象"))
                        continue
                    mw = _as_float(sat.get("max_weight"))
                    if mw is None or mw <= 0 or mw > 1:
                        weight_issues.append(("error", f"模型 {mid} 条件卫星 {sat.get('sub_key') or sat.get('category')} max_weight 应在 (0,1]"))
    checks.append(_issues_check("weights", weight_issues, "模型权重和为 1 且单权重在 [0,1]"))
    checks.append(_issues_check("values", value_issues, "模型字段校验通过"))
    return checks


def _validate_fund_pool(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["categories", "as_of", "data_source", "disclaimer"], schema_issues)
    categories = data.get("categories")
    if not isinstance(categories, dict) or not categories:
        schema_issues.append(("error", "categories 应为非空对象"))
        categories = {}
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for category, arr in sorted(categories.items()):
        if not isinstance(arr, list) or not arr:
            value_issues.append(("error", f"categories.{category} 应为非空列表"))
            continue
        for idx, item in enumerate(arr):
            if not isinstance(item, dict):
                value_issues.append(("error", f"categories.{category}[{idx}] 应为对象"))
                continue
            code = str(item.get("fund_code") or item.get("code") or "").strip()
            if not code:
                value_issues.append(("error", f"categories.{category}[{idx}] 缺少 fund_code"))
                continue
            if code in seen:
                duplicates.append(code)
            seen[code] = category
            if not str(item.get("name", "")).strip():
                value_issues.append(("warn", f"{code} 缺少 name"))
            if item.get("category") and item.get("category") != category:
                value_issues.append(("warn", f"{code} category={item.get('category')} 与所在键 {category} 不一致"))
            for field in ("tracking_error_pct", "fee_rate_pct"):
                if item.get(field) is None:
                    continue
                num = _as_float(item.get(field))
                if num is None or num < 0:
                    value_issues.append(("error", f"{code}.{field} 应为非负数"))
    if duplicates:
        value_issues.append(("error", f"基金代码在基金池中重复：{sorted(set(duplicates))}"))
    checks.append(_issues_check("values", value_issues, "基金池代码唯一且字段校验通过"))
    return checks


def _validate_csv_metadata(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "CSV 解析结构异常")]
    header = data.get("header") or []
    rows = data.get("rows") or []
    required_cols = ["fund_code", "name", "category", "is_index", "inception_date"]
    missing = [col for col in required_cols if col not in header]
    if missing:
        schema_issues.append(("error", f"缺少必需列：{missing}"))
    width_issues = int(data.get("width_issues") or 0)
    if width_issues:
        schema_issues.append(("error", f"{width_issues} 行 CSV 列数与表头不一致"))
    checks.append(_issues_check("schema", schema_issues, "CSV 表头与列数校验通过"))

    seen: set[str] = set()
    dup: list[str] = []
    percent_fields_0_100 = {
        "fee_rate_pct", "institutional_holding_pct", "turnover_pct",
        "management_fee_pct", "custody_fee_pct", "sales_service_fee_pct",
        "tracking_error_pct",
    }
    for idx, row in enumerate(rows, start=2):
        code = str(row.get("fund_code") or "").strip()
        if not code:
            value_issues.append(("error", f"第 {idx} 行缺少 fund_code"))
            continue
        if code in seen:
            dup.append(code)
        seen.add(code)
        if not str(row.get("name", "")).strip():
            value_issues.append(("warn", f"{code} 缺少 name"))
        is_index = str(row.get("is_index", "")).strip().lower()
        if is_index not in {"true", "false", "1", "0", "yes", "no"}:
            value_issues.append(("warn", f"{code}.is_index={row.get('is_index')!r} 不是布尔值"))
        if _parse_date(row.get("inception_date")) is None:
            value_issues.append(("error", f"{code}.inception_date 日期无法解析"))
        for field, val in sorted(row.items()):
            if field in {"fund_code", "name", "category", "sub_type", "is_index", "tracking_index",
                         "inception_date", "manager_name", "company", "fund_type", "tracking_index_code",
                         "is_otc", "screening_channel", "default_for", "role"}:
                continue
            if val is None or str(val).strip() == "":
                continue
            num = _as_float(val)
            if num is None:
                value_issues.append(("error", f"{code}.{field} 不是有限数值：{val!r}"))
                continue
            if field == "scale_billion" and num <= 0:
                value_issues.append(("error", f"{code}.scale_billion 应为正数"))
            if field == "premium_discount_pct":
                # 场内价格与复权净值口径差异可使折溢价率远超 ±100%（如债券/货币 ETF），
                # screening_config 已注明这些异常值需人工核对/忽略；此处提示而非直接判数据损坏。
                if abs(num) > 100:
                    value_issues.append((
                        "warn",
                        f"{code}.premium_discount_pct={num} 超出常规范围（价格/复权净值口径异常，需人工核对）",
                    ))
            elif field in percent_fields_0_100:
                if num < 0 or num > 100:
                    value_issues.append(("error", f"{code}.{field} 越界 [0,100]"))
            if field == "manager_tenure_years" and num < 0:
                value_issues.append(("error", f"{code}.manager_tenure_years 应为非负数"))
            if field == "manager_fund_count" and (num < 0 or num != int(num)):
                value_issues.append(("error", f"{code}.manager_fund_count 应为非负整数"))
    if dup:
        value_issues.append(("error", f"fund_code 重复：{sorted(set(dup))}"))
    checks.append(_issues_check("values", value_issues, "元数据字段与值域校验通过"))
    return checks


def _csv_timeseries_checks(data: Any, options: Mapping[str, Any],
                           dividend_dates: set[str] | None = None) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "CSV 解析结构异常")]
    header = data.get("header") or []
    rows = data.get("rows") or []
    required_cols = list(options.get("required_cols", []))
    positive_cols = list(options.get("positive_cols", []))
    optional_positive = list(options.get("optional_positive_cols", []))
    group_col = options.get("group_col")
    date_col = options.get("date_col", "date")
    jump_threshold = float(options.get("jump_threshold", 0.25))

    schema_issues: list[tuple[str, str]] = []
    missing = [col for col in required_cols if col not in header]
    if missing:
        schema_issues.append(("error", f"缺少必需列：{missing}"))
    width_issues = int(data.get("width_issues") or 0)
    if width_issues:
        schema_issues.append(("error", f"{width_issues} 行 CSV 列数与表头不一致"))
    checks.append(_issues_check("schema", schema_issues, "CSV 表头与列数校验通过"))
    if missing:
        return checks

    value_issues: list[tuple[str, str]] = []
    parsed_rows: list[dict[str, Any]] = []
    for idx, row in enumerate(rows, start=2):
        raw_date = row.get(date_col)
        d = _parse_date(raw_date)
        if d is None:
            value_issues.append(("error", f"第 {idx} 行 date 无法解析：{raw_date!r}"))
            continue
        code = str(row.get(group_col, "")).strip() if group_col else ""
        if group_col and not code:
            value_issues.append(("error", f"第 {idx} 行缺少 {group_col}"))
            continue
        nums: dict[str, float] = {}
        ok = True
        for col in positive_cols:
            num = _as_float(row.get(col))
            if num is None:
                value_issues.append(("error", f"第 {idx} 行 {col} 非有限数值：{row.get(col)!r}"))
                ok = False
            elif num <= 0:
                value_issues.append(("error", f"第 {idx} 行 {col} 应为正数，实际 {num}"))
                ok = False
            else:
                nums[col] = num
        for col in optional_positive:
            raw_val = row.get(col)
            if raw_val is None or str(raw_val).strip() == "":
                continue
            num = _as_float(raw_val)
            if num is None or num <= 0:
                value_issues.append(("error", f"第 {idx} 行 {col} 非空时必须为正数，实际 {raw_val!r}"))
                ok = False
            else:
                nums[col] = num
        if ok:
            parsed_rows.append({"date": d.isoformat(), "code": code, "nums": nums})
    checks.append(_issues_check("values", value_issues, "日期与数值字段校验通过"))

    # 重复与日期乱序
    dup_issues: list[tuple[str, str]] = []
    order_issues: list[tuple[str, str]] = []
    groups: dict[str, list[dict[str, Any]]] = {}
    if group_col:
        seen_pairs: dict[tuple[str, str], int] = {}
        for row in parsed_rows:
            key = (row["date"], row["code"])
            seen_pairs[key] = seen_pairs.get(key, 0) + 1
            groups.setdefault(row["code"], []).append(row)
        dups = [f"{k[1]}@{k[0]}" for k, count in sorted(seen_pairs.items()) if count > 1]
        if dups:
            dup_issues.append(("error", f"重复 (date, code) {len(dups)} 条，例如 {dups[:5]}"))
        for code, arr in sorted(groups.items()):
            for i in range(1, len(arr)):
                if arr[i]["date"] < arr[i - 1]["date"]:
                    order_issues.append(("error", f"{code} 日期乱序：{arr[i - 1]['date']} → {arr[i]['date']}"))
                    break
    else:
        dates = [row["date"] for row in parsed_rows]
        if len(dates) != len(set(dates)):
            dup_issues.append(("error", f"存在重复日期 {len(dates) - len(set(dates))} 条"))
        for i in range(1, len(dates)):
            if dates[i] < dates[i - 1]:
                order_issues.append(("error", f"日期乱序：{dates[i - 1]} → {dates[i]}"))
                break
    checks.append(_issues_check("duplicates", dup_issues, "无重复日期/代码"))
    checks.append(_issues_check("date_order", order_issues, "日期按升序排列"))

    # 跳变异常
    price_col = positive_cols[0] if positive_cols else None
    jump_issues: list[tuple[str, str]] = []
    jump_info: list[tuple[str, str]] = []
    if price_col:
        if group_col:
            iter_groups = sorted(groups.items())
        else:
            iter_groups = [("", parsed_rows)]
        for code, arr in iter_groups:
            for i in range(1, len(arr)):
                prev = arr[i - 1]["nums"].get(price_col)
                cur = arr[i]["nums"].get(price_col)
                if prev is None or cur is None or prev <= 0:
                    continue
                change = cur / prev - 1.0
                if abs(change) > jump_threshold:
                    label = f"{code}@{arr[i]['date']}" if code else arr[i]["date"]
                    pct = round(change * 100.0, 2)
                    msg = f"{label} 单日 {pct:+.2f}%（阈值 ±{jump_threshold * 100:.0f}%）"
                    is_dividend = False
                    if dividend_dates and arr[i]["date"] in dividend_dates:
                        is_dividend = True
                    if is_dividend:
                        jump_info.append(("info", f"{msg}，疑似分红/拆分除权，请核对"))
                    else:
                        jump_issues.append(("warn", msg))
    if jump_issues:
        checks.append(_issues_check("jumps", jump_issues, "净值/价格跳变在校验阈值内", "anomalies"))
    elif jump_info:
        checks.append(_check(
            "jumps", "info",
            f"跳变超过阈值但落在分红/拆分除息日附近（提示 {len(jump_info)} 处）",
            {"anomalies": [msg for _sev, msg in jump_info[:12]]},
        ))
    else:
        checks.append(_check("jumps", "ok", f"净值/价格跳变在校验阈值内（±{jump_threshold * 100:.0f}%）"))
    return checks


def _dividend_dates_from_file(root: Path, rel: str) -> set[str]:
    try:
        payload = json.loads((root / rel).read_text(encoding="utf-8-sig"))
    except Exception:
        return set()
    result: set[str] = set()
    dividends = payload.get("dividends") if isinstance(payload, dict) else None
    records = dividends.get("records") if isinstance(dividends, dict) else None
    if not isinstance(records, list):
        return result
    for rec in records:
        if isinstance(rec, dict):
            ex_date = _parse_date(rec.get("ex_dividend_date"))
            if ex_date is not None:
                result.add(ex_date.isoformat())
                # 除息日前后 1 个交易日也可能体现净值变化
                ts = ex_date.toordinal()
                result.add(date.fromordinal(ts + 1).isoformat())
                result.add(date.fromordinal(ts - 1).isoformat())
    return result


def _validate_csv_timeseries(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    options = spec.get("options", {})
    dividend_dates = None
    lookup = options.get("dividend_lookup_file")
    if lookup:
        dividend_dates = _dividend_dates_from_file(ctx["root"], lookup)
    return _csv_timeseries_checks(data, options, dividend_dates=dividend_dates)


def _validate_csv_nav_universe(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks = _csv_timeseries_checks(data, spec.get("options", {}))
    # 额外信息：基金覆盖数
    if isinstance(data, dict):
        rows = data.get("rows") or []
        codes = sorted({str(row.get("fund_code", "")).strip() for row in rows if str(row.get("fund_code", "")).strip()})
        checks.append(_check("coverage", "info", f"覆盖 {len(codes)} 只基金", {"codes": codes}))
    return checks


def _validate_sample_portfolio(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    weight_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["name", "as_of", "funds"], schema_issues)
    funds = data.get("funds")
    if not isinstance(funds, list) or not funds:
        schema_issues.append(("error", "funds 应为非空列表"))
        funds = []
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))
    total_weight = 0.0
    seen: set[str] = set()
    for idx, item in enumerate(funds):
        if not isinstance(item, dict):
            value_issues.append(("error", f"funds[{idx}] 应为对象"))
            continue
        code = str(item.get("code") or "").strip()
        if not code:
            value_issues.append(("error", f"funds[{idx}] 缺少 code"))
        elif code in seen:
            value_issues.append(("error", f"funds 重复代码 {code}"))
        seen.add(code)
        weight = _as_float(item.get("target_weight"))
        if weight is None or weight < 0 or weight > 1:
            weight_issues.append(("error", f"{code}.target_weight 应在 [0,1]，实际 {item.get('target_weight')!r}"))
        else:
            total_weight += weight
        shares = _as_float(item.get("shares"))
        if shares is not None and shares < 0:
            value_issues.append(("error", f"{code}.shares 应为非负数"))
    if abs(total_weight - 1.0) > 0.005:
        weight_issues.append(("error", f"target_weight 合计={total_weight:.4f}，不为 1"))
    checks.append(_issues_check("weights", weight_issues, "组合目标权重合计为 1"))
    checks.append(_issues_check("values", value_issues, "组合字段校验通过"))
    return checks


def _validate_forward_assumptions(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    weight_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["as_of", "disclaimer", "scenario_weights", "assets"], schema_issues)
    if not isinstance(data.get("assets"), dict) or not data.get("assets"):
        schema_issues.append(("error", "assets 应为非空对象"))
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))

    weights = data.get("scenario_weights")
    if isinstance(weights, dict):
        total = 0.0
        for key, val in sorted(weights.items()):
            num = _as_float(val)
            if num is None or num < 0 or num > 1:
                weight_issues.append(("error", f"scenario_weights.{key} 应在 [0,1]"))
            else:
                total += num
        if abs(total - 1.0) > 0.005:
            weight_issues.append(("error", f"scenario_weights 合计={total:.4f}，不为 1"))
    else:
        weight_issues.append(("error", "scenario_weights 应为对象"))
    checks.append(_issues_check("weights", weight_issues, "情景权重合计为 1"))

    corr = data.get("correlation_rules")
    if isinstance(corr, dict):
        for key, val in sorted(corr.items()):
            num = _as_float(val)
            if num is None or num < -1 or num > 1:
                value_issues.append(("error", f"correlation_rules.{key}={val!r} 越界 [-1,1]"))
    assets = data.get("assets")
    if isinstance(assets, dict):
        for key, item in sorted(assets.items()):
            if not isinstance(item, dict):
                value_issues.append(("error", f"assets.{key} 应为对象"))
                continue
            vol = item.get("volatility")
            if vol is not None:
                num = _as_float(vol)
                if num is None or num <= 0:
                    value_issues.append(("error", f"assets.{key}.volatility 应为正数"))
    checks.append(_issues_check("values", value_issues, "相关性/波动率等值域校验通过"))
    return checks


def _validate_valuation_config(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["buy_percentile_threshold", "high_percentile_threshold", "valuation_indices"], schema_issues)
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))
    buy = _as_float(data.get("buy_percentile_threshold"))
    high = _as_float(data.get("high_percentile_threshold"))
    if buy is None or buy < 0 or buy > 1:
        value_issues.append(("error", "buy_percentile_threshold 应在 [0,1]"))
    if high is None or high < 0 or high > 1:
        value_issues.append(("error", "high_percentile_threshold 应在 [0,1]"))
    if buy is not None and high is not None and buy > high:
        value_issues.append(("error", "buy_percentile_threshold 不应高于 high_percentile_threshold"))
    prange = data.get("percentile_range")
    if isinstance(prange, list) and len(prange) == 2:
        lo, hi = _as_float(prange[0]), _as_float(prange[1])
        if lo is None or hi is None or lo < 0 or hi > 1 or lo >= hi:
            value_issues.append(("error", f"percentile_range={prange!r} 应在 [0,1] 且升序"))
    else:
        value_issues.append(("warn", "percentile_range 应为长度为 2 的列表"))
    indices = data.get("valuation_indices")
    if isinstance(indices, dict):
        if not indices:
            value_issues.append(("error", "valuation_indices 应为非空对象"))
        for key, val in sorted(indices.items()):
            if not isinstance(val, str) or not val.strip():
                value_issues.append(("error", f"valuation_indices.{key} 应为非空代码"))
    overrides = data.get("manual_overrides")
    if isinstance(overrides, dict):
        for key, item in sorted(overrides.items()):
            if not isinstance(item, dict):
                value_issues.append(("error", f"manual_overrides.{key} 应为对象"))
                continue
            pct = item.get("percentile")
            if pct is not None:
                num = _as_float(pct)
                if num is None or num < 0 or num > 1:
                    value_issues.append(("error", f"manual_overrides.{key}.percentile 越界 [0,1]"))
    checks.append(_issues_check("values", value_issues, "估值阈值与配置值域校验通过"))
    return checks


def _validate_screening_config(data: Any, spec: Mapping[str, Any], ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    schema_issues: list[tuple[str, str]] = []
    value_issues: list[tuple[str, str]] = []
    weight_issues: list[tuple[str, str]] = []
    if not isinstance(data, dict):
        return [_check("schema", "error", "顶层应为 JSON 对象")]
    _require_keys(data, ["data_source", "score_weights", "fees_max_pct"], schema_issues)
    checks.append(_issues_check("schema", schema_issues, "顶层字段齐全"))
    weights = data.get("score_weights")
    if isinstance(weights, dict):
        total = 0.0
        for key, val in sorted(weights.items()):
            num = _as_float(val)
            if num is None or num < 0 or num > 1:
                weight_issues.append(("error", f"score_weights.{key} 应在 [0,1]"))
            else:
                total += num
        if abs(total - 1.0) > 0.005:
            weight_issues.append(("error", f"score_weights 合计={total:.4f}，不为 1"))
    else:
        weight_issues.append(("error", "score_weights 应为对象"))
    checks.append(_issues_check("weights", weight_issues, "评分权重合计为 1"))
    top_n = _as_float(data.get("top_n"))
    if top_n is not None and (top_n <= 0 or top_n != int(top_n)):
        value_issues.append(("error", "top_n 应为正整数"))
    fees = data.get("fees_max_pct")
    if isinstance(fees, dict):
        for key, val in sorted(fees.items()):
            num = _as_float(val)
            if num is None or num < 0:
                value_issues.append(("error", f"fees_max_pct.{key} 应为非负数"))
    scale = data.get("scale_billion")
    if isinstance(scale, dict):
        lo, hi = _as_float(scale.get("min")), _as_float(scale.get("max"))
        if lo is not None and hi is not None and lo > hi:
            value_issues.append(("error", "scale_billion.min 大于 max"))
    corr = data.get("correlation")
    if isinstance(corr, dict) and corr.get("threshold") is not None:
        num = _as_float(corr.get("threshold"))
        if num is None or num <= 0 or num > 1:
            value_issues.append(("error", "correlation.threshold 应在 (0,1]"))
    checks.append(_issues_check("values", value_issues, "筛选配置值域校验通过"))
    return checks


VALIDATORS: dict[str, Callable[[Any, Mapping[str, Any], Mapping[str, Any]], list[dict[str, Any]]]] = {
    "fetch_report": _validate_fetch_report,
    "valuation_snapshot": _validate_valuation_snapshot,
    "hithink_valuation_snapshot": _validate_hithink_valuation,
    "hithink_market_snapshot": _validate_hithink_market,
    "hithink_nav_snapshot": _validate_hithink_nav,
    "fund_021550_profile": _validate_fund_021550_profile,
    "fund_021550_comparison": _validate_fund_021550_comparison,
    "index_930955_factsheet": _validate_index_930955_factsheet,
    "index_sina_links": _validate_index_sina_links,
    "model_portfolios": _validate_model_portfolios,
    "fund_pool": _validate_fund_pool,
    "csv_metadata": _validate_csv_metadata,
    "csv_timeseries": _validate_csv_timeseries,
    "csv_nav_universe": _validate_csv_nav_universe,
    "sample_portfolio": _validate_sample_portfolio,
    "forward_assumptions": _validate_forward_assumptions,
    "valuation_config": _validate_valuation_config,
    "screening_config": _validate_screening_config,
}


# ---------------------------------------------------------------------------
# 跨源一致性校验
# ---------------------------------------------------------------------------
def _cross_result(cid: str, name: str, status: str, message: str,
                  left: Any, right: Any, diff: Any | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": cid,
        "name": name,
        "status": status,
        "message": message,
        "left": left,
        "right": right,
    }
    if diff is not None:
        item["diff"] = diff
    return item


def _csv_latest_by_code(parsed: Any) -> tuple[dict[str, tuple[str, float]], int]:
    if not isinstance(parsed, dict):
        return {}, 0
    rows = parsed.get("rows") or []
    latest: dict[str, tuple[str, float]] = {}
    for row in rows:
        code = str(row.get("fund_code") or "").strip()
        raw_date = str(row.get("date") or "").strip()
        nav = _as_float(row.get("nav"))
        if not code or nav is None or _parse_date(raw_date) is None:
            continue
        prev = latest.get(code)
        if prev is None or raw_date > prev[0]:
            latest[code] = (raw_date, nav)
    return latest, len(rows)


def _cross_valuation_factsheet(ctx: Mapping[str, Any]) -> dict[str, Any]:
    v = ctx["parsed"].get("valuation_snapshot")
    f = ctx["parsed"].get("index_930955_factsheet")
    cid = "valuation_930955_factsheet_vs_snapshot"
    name = "930955 估值：估值快照 vs 中证官方 factsheet"
    if not isinstance(v, dict) or not isinstance(f, dict):
        return _cross_result(cid, name, "warn", "缺少 valuation_snapshot 或 index_930955_factsheet，无法比对", None, None)
    indices = v.get("indices") if isinstance(v.get("indices"), dict) else {}
    left_item = indices.get("930955") if isinstance(indices.get("930955"), dict) else None
    right_item = f.get("valuation") if isinstance(f.get("valuation"), dict) else None
    if not left_item or not right_item:
        return _cross_result(cid, name, "warn", "缺少 930955 估值字段，无法比对", None, None)
    lpe, lpb = _as_float(left_item.get("pe")), _as_float(left_item.get("pb"))
    rpe, rpb = _as_float(right_item.get("pe_ttm")), _as_float(right_item.get("pb"))
    if None in (lpe, lpb, rpe, rpb):
        return _cross_result(
            cid, name, "warn", "930955 PE/PB 字段缺失或非数值，无法比对",
            {"pe": left_item.get("pe"), "pb": left_item.get("pb"), "as_of": left_item.get("as_of")},
            {"pe_ttm": right_item.get("pe_ttm"), "pb": right_item.get("pb"), "as_of": f.get("as_of")},
        )
    tol = CROSS_TOLERANCES["valuation_pe_pb_rel_pct"]
    pe_rel = abs(lpe - rpe) / max(abs(rpe), 1e-9) * 100.0
    pb_rel = abs(lpb - rpb) / max(abs(rpb), 1e-9) * 100.0
    diff = {
        "pe_rel_pct": _round(pe_rel, 2),
        "pb_rel_pct": _round(pb_rel, 2),
        "tolerance_pct": tol,
    }
    left = {"pe": lpe, "pb": lpb, "as_of": left_item.get("as_of")}
    right = {"pe_ttm": rpe, "pb": rpb, "as_of": f.get("as_of")}
    date_note = ""
    if str(left_item.get("as_of")) != str(f.get("as_of")):
        date_note = f"；注意日期口径不同（快照 as_of={left_item.get('as_of')}，factsheet as_of={f.get('as_of')}）"
    if pe_rel <= tol and pb_rel <= tol:
        msg = f"930955 PE/PB 与中证官方 factsheet 一致（容差 {tol}%）{date_note}"
        return _cross_result(cid, name, "ok", msg, left, right, diff)
    msg = f"930955 PE/PB 与官方 factsheet 差异超过 {tol}% 容差（PE {pe_rel:.2f}%，PB {pb_rel:.2f}%）{date_note}"
    return _cross_result(cid, name, "warn", msg, left, right, diff)


def _cross_hithink_valuation(ctx: Mapping[str, Any]) -> dict[str, Any]:
    hv = ctx["parsed"].get("hithink_valuation_snapshot")
    v = ctx["parsed"].get("valuation_snapshot")
    cid = "valuation_hithink_vs_snapshot"
    name = "估值口径：同花顺 a-share 个股快照 vs 指数估值快照"
    if not isinstance(hv, dict) or not isinstance(v, dict):
        return _cross_result(cid, name, "warn", "缺少同花顺估值快照或指数估值快照，无法比对", None, None)
    items = hv.get("items") if isinstance(hv.get("items"), list) else []
    indices = v.get("indices") if isinstance(v.get("indices"), dict) else {}
    tickers = sorted({
        str(it.get("ticker") or str(it.get("thscode", "")).split(".")[0]).strip()
        for it in items if isinstance(it, dict)
    } - {""})
    idx_codes = sorted(str(k) for k in indices.keys())
    left = {"scope": "A股个股", "count": len(items), "codes": tickers}
    right = {"scope": "指数估值", "count": len(indices), "codes": idx_codes}
    overlap: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        ticker = str(it.get("ticker") or str(it.get("thscode", "")).split(".")[0]).strip()
        if ticker in indices and isinstance(indices[ticker], dict):
            overlap.append((ticker, it, indices[ticker]))
    if not overlap:
        msg = (
            f"同花顺 a-share 估值快照仅含 {len(items)} 只个股（指数估值支持={hv.get('index_valuation_supported')}），"
            f"与指数估值快照 {len(indices)} 个代码无重叠；口径不同，不做数值比较"
        )
        return _cross_result(cid, name, "info", msg, left, right, {"overlap_count": 0})
    tol = CROSS_TOLERANCES["hithink_index_valuation_rel_pct"]
    issues: list[str] = []
    worst: dict[str, Any] = {}
    for ticker, left_item, right_item in sorted(overlap):
        for lfield, rfield in (("pe_ttm", "pe"), ("pb_mrq", "pb")):
            lv, rv = _as_float(left_item.get(lfield)), _as_float(right_item.get(rfield))
            if lv is None or rv is None:
                issues.append(f"{ticker}.{lfield}/{rfield} 缺失")
                continue
            rel = abs(lv - rv) / max(abs(rv), 1e-9) * 100.0
            worst[f"{ticker}.{lfield}_rel_pct"] = _round(rel, 2)
            if rel > tol:
                issues.append(f"{ticker}.{lfield}={lv} vs {rfield}={rv} 差异 {rel:.2f}%")
    diff = {"overlap_count": len(overlap), "tolerance_pct": tol, "rel_pct": worst}
    if issues:
        return _cross_result(cid, name, "warn", f"重叠代码估值差异超过 {tol}% 容差：{issues[0]}", left, right, diff)
    return _cross_result(cid, name, "ok", f"重叠 {len(overlap)} 个代码的 PE/PB 在 {tol}% 容差内一致", left, right, diff)


def _cross_nav_latest(ctx: Mapping[str, Any]) -> dict[str, Any]:
    hn = ctx["parsed"].get("hithink_nav_snapshot")
    nav_parsed = ctx["parsed"].get("fund_universe_nav_10y")
    cid = "nav_hithink_vs_csv_latest"
    name = "最新净值：同花顺净值快照 vs 10 年 NAV CSV"
    if not isinstance(hn, dict) or not isinstance(nav_parsed, dict):
        return _cross_result(cid, name, "warn", "缺少 hithink_nav_snapshot 或 fund_universe_nav_10y.csv，无法比对", None, None)
    items = hn.get("items") if isinstance(hn.get("items"), list) else []
    csv_latest, csv_rows = _csv_latest_by_code(nav_parsed)
    tol = CROSS_TOLERANCES["nav_latest_abs_pct"]
    matched = 0
    missing_in_csv: list[str] = []
    date_mismatches: list[dict[str, Any]] = []
    diffs: list[tuple[str, float]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        code = str(it.get("fund_code") or "").strip()
        if code not in csv_latest:
            missing_in_csv.append(code)
            continue
        matched += 1
        csv_date, csv_nav = csv_latest[code]
        snap_nav = _as_float(it.get("eastmoney_latest_nav"))
        if snap_nav is None:
            snap_nav = _as_float(it.get("adj_nav"))
        snap_date = str(it.get("eastmoney_latest_date") or it.get("nav_date_iso") or "")
        if snap_date and snap_date != csv_date:
            date_mismatches.append({"code": code, "snapshot": snap_date, "csv": csv_date})
        if snap_nav is not None and csv_nav > 0:
            diffs.append((code, abs(snap_nav - csv_nav) / csv_nav * 100.0))
        else:
            diffs.append((code, float("inf")))
    max_diff = max((d for _c, d in diffs if math.isfinite(d)), default=0.0)
    bad = sorted([(code, round(d, 4)) for code, d in diffs if not math.isfinite(d) or d > tol], key=lambda x: (-x[1], x[0]))
    left = {
        "dataset": "hithink_nav_snapshot",
        "count": len(items),
        "matched": matched,
        "missing_in_csv": sorted(missing_in_csv),
        "date_mismatches": date_mismatches[:10],
        "max_abs_diff_pct": _round(max_diff, 4),
    }
    right = {"dataset": "fund_universe_nav_10y", "rows": csv_rows, "funds": len(csv_latest)}
    diff = {"tolerance_pct": tol, "over_limit_count": len(bad), "over_limit": bad[:10]}
    if matched == 0:
        return _cross_result(cid, name, "warn", "同花顺净值快照与 10 年 NAV CSV 无共同基金代码", left, right, diff)
    issues = []
    if bad:
        issues.append(f"{len(bad)} 只最新净值差异超过 {tol}%（最大 {bad[0][1]}% @ {bad[0][0]}）")
    if date_mismatches:
        issues.append(f"{len(date_mismatches)} 只最新日期不一致")
    if missing_in_csv:
        issues.append(f"{len(missing_in_csv)} 只未在 CSV 中找到：{sorted(missing_in_csv)[:5]}")
    if issues:
        return _cross_result(cid, name, "warn", "；".join(issues), left, right, diff)
    return _cross_result(
        cid, name, "ok",
        f"共同 {matched} 只基金最新净值与日期一致（阈值 {tol}%）",
        left, right, diff,
    )


def _cross_nav_adj_note(ctx: Mapping[str, Any]) -> dict[str, Any]:
    hn = ctx["parsed"].get("hithink_nav_snapshot")
    nav_parsed = ctx["parsed"].get("fund_universe_nav_10y")
    cid = "nav_hithink_adj_vs_csv_caliber"
    name = "复权口径提示：同花顺 adj_nav vs NAV CSV"
    if not isinstance(hn, dict) or not isinstance(nav_parsed, dict):
        return _cross_result(cid, name, "warn", "缺少 hithink_nav_snapshot 或 fund_universe_nav_10y.csv，无法比对", None, None)
    items = hn.get("items") if isinstance(hn.get("items"), list) else []
    csv_latest, _rows = _csv_latest_by_code(nav_parsed)
    tol = CROSS_TOLERANCES["nav_adj_note_pct"]
    named: list[dict[str, Any]] = []
    max_abs = 0.0
    for it in items:
        if not isinstance(it, dict):
            continue
        code = str(it.get("fund_code") or "").strip()
        if code not in csv_latest:
            continue
        adj = _as_float(it.get("adj_nav"))
        csv_nav = csv_latest[code][1]
        if adj is None or csv_nav <= 0:
            continue
        rel = abs(adj - csv_nav) / csv_nav * 100.0
        max_abs = max(max_abs, rel)
        if rel > tol:
            named.append({"code": code, "adj_nav": adj, "csv_nav": csv_nav, "diff_pct": _round(rel, 2)})
    named.sort(key=lambda x: x["code"])
    left = {"dataset": "hithink_nav_snapshot", "adj_nav_compared": len(items)}
    right = {"dataset": "fund_universe_nav_10y", "tolerance_pct": tol}
    diff = {"over_tolerance_count": len(named), "max_abs_diff_pct": _round(max_abs, 2), "codes": named[:12]}
    if named:
        msg = (
            f"{len(named)} 只复权净值与东财 NAV CSV 差异 >{tol}%"
            "（分红再投资/份额折算口径差异，仅提示，不替换 10 年 NAV CSV）"
        )
        return _cross_result(cid, name, "info", msg, left, right, diff)
    return _cross_result(cid, name, "ok", f"复权净值与 NAV CSV 差异均在 {tol}% 内", left, right, diff)


def _cross_market_price_vs_nav(ctx: Mapping[str, Any]) -> dict[str, Any]:
    hm = ctx["parsed"].get("hithink_market_snapshot")
    hn = ctx["parsed"].get("hithink_nav_snapshot")
    cid = "market_price_vs_nav"
    name = "场内价格 vs 单位净值（折溢价提示）"
    if not isinstance(hm, dict) or not isinstance(hn, dict):
        return _cross_result(cid, name, "warn", "缺少行情快照或净值快照，无法比对", None, None)
    market_items = {str(it.get("fund_code")): it for it in (hm.get("items") or []) if isinstance(it, dict)}
    nav_items = {str(it.get("fund_code")): it for it in (hn.get("items") or []) if isinstance(it, dict)}
    common = sorted(set(market_items) & set(nav_items))
    diffs: list[tuple[str, float]] = []
    for code in common:
        price = _as_float(market_items[code].get("last_price"))
        unit = _as_float(nav_items[code].get("unit_nav"))
        if price is None or unit is None or unit <= 0:
            continue
        diffs.append((code, (price / unit - 1.0) * 100.0))
    if not diffs:
        return _cross_result(cid, name, "warn", "行情快照与净值快照无共同可比较代码", None, None)
    abs_values = sorted(abs(v) for _c, v in diffs)
    median_abs = abs_values[len(abs_values) // 2]
    max_code, max_val = max(diffs, key=lambda x: abs(x[1]))
    warn_threshold = CROSS_TOLERANCES["price_vs_nav_warn_pct"]
    extremes = [{"code": c, "premium_pct": _round(v, 2)} for c, v in sorted(diffs, key=lambda x: -abs(x[1])) if abs(v) > 20][:10]
    left = {"dataset": "hithink_market_snapshot", "count": len(market_items), "as_of": hm.get("as_of")}
    right = {"dataset": "hithink_nav_snapshot", "count": len(nav_items), "as_of": hn.get("as_of")}
    diff = {
        "common_count": len(diffs),
        "max_abs_premium_pct": _round(abs(max_val), 2),
        "max_abs_code": max_code,
        "median_abs_premium_pct": _round(median_abs, 2),
        "over_20pct": extremes,
        "warn_threshold_pct": warn_threshold,
    }
    if abs(max_val) > warn_threshold:
        return _cross_result(
            cid, name, "warn",
            f"场内价格与单位净值极端偏离 >{warn_threshold:.0f}%（最大 |{max_val:.2f}%| @ {max_code}），可能为份额折算或口径差异，请人工核对",
            left, right, diff,
        )
    msg = (
        f"共同 {len(diffs)} 只：场内价格 vs 单位净值中位偏离 {median_abs:.2f}%，"
        f"最大 |{max_val:.2f}%| @ {max_code}（QDII/折溢价/交易时点差异，仅提示不误报）"
    )
    return _cross_result(cid, name, "info", msg, left, right, diff)


def _cross_market_pool_coverage(ctx: Mapping[str, Any]) -> dict[str, Any]:
    hm = ctx["parsed"].get("hithink_market_snapshot")
    pool = ctx["parsed"].get("fund_pool")
    cid = "market_vs_pool_coverage"
    name = "覆盖范围：行情快照基金数 vs 基金池覆盖数"
    if not isinstance(hm, dict) or not isinstance(pool, dict):
        return _cross_result(cid, name, "warn", "缺少行情快照或基金池，无法比对覆盖范围", None, None)
    market_codes = {str(it.get("fund_code")) for it in (hm.get("items") or []) if isinstance(it, dict) and it.get("fund_code")}
    pool_codes = {
        str(item.get("fund_code") or item.get("code"))
        for arr in (pool.get("categories") or {}).values() if isinstance(arr, list)
        for item in arr if isinstance(item, dict) and (item.get("fund_code") or item.get("code"))
    }
    pool_missing = sorted(pool_codes - market_codes)
    otc_missing = sorted(c for c in pool_missing if c.upper().endswith(".OF"))
    unexpected_missing = sorted(set(pool_missing) - set(otc_missing))
    market_extra = sorted(market_codes - pool_codes)
    left = {"dataset": "hithink_market_snapshot", "count": len(market_codes), "as_of": hm.get("as_of")}
    right = {"dataset": "fund_pool", "count": len(pool_codes), "as_of": pool.get("as_of")}
    diff = {
        "overlap": len(market_codes & pool_codes),
        "pool_missing_in_market": pool_missing,
        "otc_without_market_quote": otc_missing,
        "market_not_in_pool": market_extra,
    }
    if unexpected_missing:
        return _cross_result(
            cid, name, "warn",
            f"基金池 {len(pool_codes)} 只中有 {len(unexpected_missing)} 只不在行情快照内：{unexpected_missing[:5]}",
            left, right, diff,
        )
    msg = (
        f"行情快照 {len(market_codes)} 只，基金池 {len(pool_codes)} 只；"
        f"覆盖交集 {len(market_codes & pool_codes)} 只"
        + (f"，基金池另有场外代码 {otc_missing}（无场内行情）" if otc_missing else "")
        + f"，行情快照另有 {len(market_extra)} 只未入池备选"
    )
    return _cross_result(cid, name, "ok", msg, left, right, diff)


def _cross_metadata_pool_codes(ctx: Mapping[str, Any]) -> dict[str, Any]:
    metadata = ctx["parsed"].get("fund_metadata")
    pool = ctx["parsed"].get("fund_pool")
    cid = "metadata_vs_pool_codes"
    name = "代码对应：基金元数据表 vs 基金池"
    if not isinstance(metadata, dict) or not isinstance(pool, dict):
        return _cross_result(cid, name, "warn", "缺少基金元数据表或基金池，无法比对代码", None, None)
    meta_codes = {str(row.get("fund_code", "")).strip() for row in (metadata.get("rows") or []) if str(row.get("fund_code", "")).strip()}
    pool_codes = {
        str(item.get("fund_code") or item.get("code"))
        for arr in (pool.get("categories") or {}).values() if isinstance(arr, list)
        for item in arr if isinstance(item, dict) and (item.get("fund_code") or item.get("code"))
    }
    missing_in_meta = sorted(pool_codes - meta_codes)
    extra_meta = sorted(meta_codes - pool_codes)
    left = {"dataset": "fund_metadata", "count": len(meta_codes)}
    right = {"dataset": "fund_pool", "count": len(pool_codes)}
    diff = {"missing_in_metadata": missing_in_meta, "metadata_not_in_pool": extra_meta}
    if missing_in_meta:
        return _cross_result(
            cid, name, "warn",
            f"基金池有 {len(missing_in_meta)} 个代码不在基金元数据表中：{missing_in_meta[:5]}",
            left, right, diff,
        )
    return _cross_result(
        cid, name, "ok",
        f"基金池 {len(pool_codes)} 个代码全部存在于基金元数据（{len(meta_codes)} 只）；元数据另有 {len(extra_meta)} 只未入池",
        left, right, diff,
    )


def _cross_index_price_total_return(ctx: Mapping[str, Any]) -> dict[str, Any]:
    price = ctx["parsed"].get("index_930955_price")
    total = ctx["parsed"].get("index_930955_total_return")
    factsheet = ctx["parsed"].get("index_930955_factsheet")
    cid = "index_930955_price_vs_total_return"
    name = "指数口径：930955 价格指数 vs 全收益指数"
    if not isinstance(price, dict) or not isinstance(total, dict):
        return _cross_result(cid, name, "warn", "缺少 index_930955_price.csv 或 index_930955_total_return.csv", None, None)
    price_map = {
        str(r.get("date")): _as_float(r.get("close"))
        for r in (price.get("rows") or []) if _parse_date(r.get("date")) is not None
    }
    total_map = {
        str(r.get("date")): _as_float(r.get("close"))
        for r in (total.get("rows") or []) if _parse_date(r.get("date")) is not None
    }
    price_map = {k: v for k, v in price_map.items() if v is not None}
    total_map = {k: v for k, v in total_map.items() if v is not None}
    common = sorted(set(price_map) & set(total_map))
    only_left = sorted(set(price_map) - set(total_map))
    only_right = sorted(set(total_map) - set(price_map))
    if not common:
        return _cross_result(cid, name, "warn", "价格指数与全收益指数无共同交易日", None, None)
    start, end = common[0], common[-1]
    price_return = (price_map[end] / price_map[start] - 1.0) * 100.0 if price_map[start] > 0 else None
    total_return = (total_map[end] / total_map[start] - 1.0) * 100.0 if total_map[start] > 0 else None
    gap = (total_return - price_return) if price_return is not None and total_return is not None else None
    tr_code = None
    if isinstance(factsheet, dict) and isinstance(factsheet.get("basic"), dict):
        tr_code = factsheet["basic"].get("total_return_index")
    left = {
        "file": "index_930955_price.csv",
        "rows": len(price_map),
        "start": start,
        "end": end,
        "latest_close": price_map[end],
        "cumulative_return_pct": _round(price_return, 2),
    }
    right = {
        "file": "index_930955_total_return.csv",
        "rows": len(total_map),
        "start": start,
        "end": end,
        "latest_close": total_map[end],
        "cumulative_return_pct": _round(total_return, 2),
        "factsheet_total_return_index": tr_code,
    }
    diff = {
        "cumulative_return_gap_pct": _round(gap, 2),
        "rows_only_price": len(only_left),
        "rows_only_total_return": len(only_right),
    }
    if only_left or only_right:
        return _cross_result(
            cid, name, "warn",
            f"价格指数与全收益指数日期不完全对齐（仅价格 {len(only_left)} 天，仅全收益 {len(only_right)} 天）",
            left, right, diff,
        )
    msg = (
        f"价格指数(930955.CSI)不含现金分红，全收益指数{('(' + str(tr_code) + ')') if tr_code else ''}含分红再投资；"
        f"{start}~{end} 累计收益差 {gap:.2f} 个百分点（口径不同，非错误）"
    )
    return _cross_result(cid, name, "info", msg, left, right, diff)


def _cross_profile_vs_nav(ctx: Mapping[str, Any]) -> dict[str, Any]:
    profile = ctx["parsed"].get("fund_021550_profile")
    nav = ctx["parsed"].get("fund_021550_nav")
    cid = "nav_021550_profile_vs_csv"
    name = "021550.OF 最新净值：档案 vs NAV CSV 末行"
    if not isinstance(profile, dict) or not isinstance(nav, dict):
        return _cross_result(cid, name, "warn", "缺少 021550 档案或 NAV CSV", None, None)
    latest = profile.get("latest_nav") if isinstance(profile.get("latest_nav"), dict) else {}
    rows = nav.get("rows") or []
    last_row = rows[-1] if rows else None
    if not isinstance(last_row, dict) or not latest:
        return _cross_result(cid, name, "warn", "缺少 021550 最新净值字段", None, None)
    left = {"date": latest.get("date"), "unit_nav": latest.get("unit_nav"), "adj_nav": latest.get("adj_nav")}
    right = {"date": last_row.get("date"), "unit_nav": _as_float(last_row.get("unit_nav")), "adj_nav": _as_float(last_row.get("adj_nav"))}
    tol = CROSS_TOLERANCES["profile_vs_nav_rel_pct"]
    issues: list[str] = []
    if str(left["date"]) != str(right["date"]):
        issues.append(f"日期不一致 {left['date']} vs {right['date']}")
    diffs: dict[str, Any] = {}
    for field in ("unit_nav", "adj_nav"):
        lv = _as_float(left[field])
        rv = _as_float(right[field])
        if lv is None or rv is None or rv <= 0:
            issues.append(f"{field} 缺失或非数值")
            continue
        rel = abs(lv - rv) / rv * 100.0
        diffs[f"{field}_rel_pct"] = _round(rel, 4)
        if rel > tol:
            issues.append(f"{field} 差异 {rel:.3f}% > {tol}%")
    diff = {"tolerance_pct": tol, **diffs}
    if issues:
        return _cross_result(cid, name, "warn", "；".join(issues), left, right, diff)
    return _cross_result(cid, name, "ok", "021550 档案最新净值与 NAV CSV 末行一致", left, right, diff)


def _cross_fetch_report_vs_csv(ctx: Mapping[str, Any]) -> dict[str, Any]:
    cid = "fetch_report_vs_nav_csv"
    name = "抓取报告 vs NAV CSV 行数与代码覆盖"
    pairs = [
        ("fetch_report", "fund_universe_nav", "2 年"),
        ("fetch_report_10y", "fund_universe_nav_10y", "10 年"),
    ]
    summary: dict[str, Any] = {}
    issues: list[str] = []
    for report_id, csv_id, label in pairs:
        report = ctx["parsed"].get(report_id)
        csv_data = ctx["parsed"].get(csv_id)
        if not isinstance(report, dict) or not isinstance(csv_data, dict):
            issues.append(f"缺少 {report_id} 或 {csv_id}")
            summary[label] = {"available": False}
            continue
        per_fund = report.get("per_fund") if isinstance(report.get("per_fund"), dict) else {}
        report_codes = set(per_fund.keys())
        csv_codes = {
            str(r.get("fund_code", "")).strip()
            for r in (csv_data.get("rows") or []) if str(r.get("fund_code", "")).strip()
        }
        report_rows = _as_float(report.get("nav_rows"))
        csv_rows = len(csv_data.get("rows") or [])
        summary[label] = {
            "report_funds": len(report_codes),
            "csv_funds": len(csv_codes),
            "report_nav_rows": int(report_rows) if report_rows is not None else None,
            "csv_rows": csv_rows,
            "codes_only_in_report": sorted(report_codes - csv_codes),
            "codes_only_in_csv": sorted(csv_codes - report_codes),
        }
        if report_codes != csv_codes:
            issues.append(f"{label} 代码集合不一致")
        if report_rows is None or int(report_rows) != csv_rows:
            issues.append(f"{label} nav_rows={report.get('nav_rows')} != CSV {csv_rows} 行")
    left = {"reports": [p[0] for p in pairs]}
    right = {"csv": [p[1] for p in pairs]}
    diff = summary
    if issues:
        return _cross_result(cid, name, "warn", "；".join(issues), left, right, diff)
    total_2y = summary.get("2 年", {}).get("csv_rows")
    total_10y = summary.get("10 年", {}).get("csv_rows")
    return _cross_result(
        cid, name, "ok",
        f"抓取报告与 NAV CSV 的代码集合及行数一致（2 年 {total_2y} 行，10 年 {total_10y} 行）",
        left, right, diff,
    )


def _cross_valuation_config_coverage(ctx: Mapping[str, Any]) -> dict[str, Any]:
    cfg = ctx["parsed"].get("valuation_config")
    v = ctx["parsed"].get("valuation_snapshot")
    cid = "valuation_config_vs_snapshot_coverage"
    name = "估值配置代码 vs 估值快照覆盖"
    if not isinstance(cfg, dict) or not isinstance(v, dict):
        return _cross_result(cid, name, "warn", "缺少 valuation_config 或 valuation_snapshot", None, None)
    indices = cfg.get("valuation_indices") if isinstance(cfg.get("valuation_indices"), dict) else {}
    cfg_codes = sorted({str(val) for val in indices.values() if str(val).strip()})
    snap = v.get("indices") if isinstance(v.get("indices"), dict) else {}
    snap_codes = sorted(str(k) for k in snap.keys())
    missing = sorted(set(cfg_codes) - set(snap_codes))
    extra = sorted(set(snap_codes) - set(cfg_codes))
    left = {"dataset": "valuation_config", "codes": cfg_codes}
    right = {"dataset": "valuation_snapshot", "codes": snap_codes}
    diff = {"missing_in_snapshot": missing, "snapshot_extra": extra}
    if missing:
        return _cross_result(cid, name, "warn", f"估值配置引用的代码未在快照中：{missing}", left, right, diff)
    return _cross_result(
        cid, name, "ok",
        f"估值配置引用 {len(cfg_codes)} 个代码均在估值快照中覆盖（快照另有 {len(extra)} 个代码）",
        left, right, diff,
    )


def _cross_comparison_factsheet(ctx: Mapping[str, Any]) -> dict[str, Any]:
    comparison = ctx["parsed"].get("fund_021550_comparison")
    factsheet = ctx["parsed"].get("index_930955_factsheet")
    cid = "comparison_embedded_factsheet_vs_factsheet"
    name = "内嵌 factsheet：021550 对比文件 vs 独立 factsheet"
    if not isinstance(comparison, dict) or not isinstance(factsheet, dict):
        return _cross_result(cid, name, "warn", "缺少对比文件或 factsheet", None, None)
    embedded = comparison.get("index_930955_factsheet")
    if not isinstance(embedded, dict) or not isinstance(embedded.get("valuation"), dict):
        return _cross_result(cid, name, "warn", "对比文件缺少内嵌 factsheet.valuation", None, None)
    left_v = embedded.get("valuation") or {}
    right_v = factsheet.get("valuation") if isinstance(factsheet.get("valuation"), dict) else {}
    left = {"pe_ttm": left_v.get("pe_ttm"), "pb": left_v.get("pb"), "as_of": embedded.get("as_of")}
    right = {"pe_ttm": right_v.get("pe_ttm"), "pb": right_v.get("pb"), "as_of": factsheet.get("as_of")}
    lpe, lpb = _as_float(left_v.get("pe_ttm")), _as_float(left_v.get("pb"))
    rpe, rpb = _as_float(right_v.get("pe_ttm")), _as_float(right_v.get("pb"))
    if None in (lpe, lpb, rpe, rpb):
        return _cross_result(cid, name, "warn", "内嵌或独立 factsheet 缺少 PE/PB", left, right)
    tol = CROSS_TOLERANCES["valuation_pe_pb_rel_pct"]
    pe_rel = abs(lpe - rpe) / max(abs(rpe), 1e-9) * 100.0
    pb_rel = abs(lpb - rpb) / max(abs(rpb), 1e-9) * 100.0
    diff = {"pe_rel_pct": _round(pe_rel, 2), "pb_rel_pct": _round(pb_rel, 2), "tolerance_pct": tol}
    if pe_rel <= tol and pb_rel <= tol and str(left.get("as_of")) == str(right.get("as_of")):
        return _cross_result(cid, name, "ok", "内嵌 factsheet 的 930955 PE/PB 与日期同独立 factsheet 一致", left, right, diff)
    return _cross_result(
        cid, name, "warn",
        f"内嵌 factsheet 与独立 factsheet 不一致（PE 差 {pe_rel:.2f}%，PB 差 {pb_rel:.2f}%，日期 {left.get('as_of')} vs {right.get('as_of')}）",
        left, right, diff,
    )


CROSS_CHECKS: list[tuple[str, str, Callable[[Mapping[str, Any]], dict[str, Any]]]] = [
    ("comparison_embedded_factsheet_vs_factsheet", "内嵌 factsheet：021550 对比文件 vs 独立 factsheet", _cross_comparison_factsheet),
    ("fetch_report_vs_nav_csv", "抓取报告 vs NAV CSV 行数与代码覆盖", _cross_fetch_report_vs_csv),
    ("index_930955_price_vs_total_return", "指数口径：930955 价格指数 vs 全收益指数", _cross_index_price_total_return),
    ("market_price_vs_nav", "场内价格 vs 单位净值（折溢价提示）", _cross_market_price_vs_nav),
    ("market_vs_pool_coverage", "覆盖范围：行情快照基金数 vs 基金池覆盖数", _cross_market_pool_coverage),
    ("metadata_vs_pool_codes", "代码对应：基金元数据表 vs 基金池", _cross_metadata_pool_codes),
    ("nav_021550_profile_vs_csv", "021550.OF 最新净值：档案 vs NAV CSV 末行", _cross_profile_vs_nav),
    ("nav_hithink_adj_vs_csv_caliber", "复权口径提示：同花顺 adj_nav vs NAV CSV", _cross_nav_adj_note),
    ("nav_hithink_vs_csv_latest", "最新净值：同花顺净值快照 vs 10 年 NAV CSV", _cross_nav_latest),
    ("valuation_930955_factsheet_vs_snapshot", "930955 估值：估值快照 vs 中证官方 factsheet", _cross_valuation_factsheet),
    ("valuation_config_vs_snapshot_coverage", "估值配置代码 vs 估值快照覆盖", _cross_valuation_config_coverage),
    ("valuation_hithink_vs_snapshot", "估值口径：同花顺 a-share 个股快照 vs 指数估值快照", _cross_hithink_valuation),
]


# ---------------------------------------------------------------------------
# 报告构建
# ---------------------------------------------------------------------------
def _normalize_today(today: Any) -> date:
    if today is None:
        return date.today()
    if isinstance(today, datetime):
        return today.date()
    if isinstance(today, date):
        return today
    if isinstance(today, str):
        parsed = _parse_date(today)
        if parsed is None:
            raise ValueError(f"today 需为 YYYY-MM-DD：{today!r}")
        return parsed
    raise TypeError("today 需为 YYYY-MM-DD 字符串或 date")


def _action_for_check(check_id: str) -> str:
    mapping = {
        "exists": "恢复/补齐数据文件后重跑数据质量检查。",
        "parse": "检查文件编码（UTF-8）与 JSON/CSV 格式，必要时从上游重新抓取。",
        "schema": "核对抓取/生成脚本与字段定义，重新生成该数据文件。",
        "values": "核对异常数值来源（抓取错误/口径变更），修正后重新生成。",
        "weights": "核对模型或配置权重，确保权重和为 1 且单权重在 [0,1]。",
        "duplicates": "删除重复日期/代码记录并重跑生成脚本。",
        "date_order": "按日期升序重新排序并重新生成文件。",
        "jumps": "核对单日跳变对应交易日/分红拆分公告，确认是真实行情还是数据错误。",
        "freshness": "运行对应刷新脚本更新数据，或在报告中标注 as_of 日期。",
        "provenance": "在数据文件或 docs/ 中补充来源、as_of 与免责声明。",
        "key_leak": "移除疑似密钥字段/令牌并轮换相关凭据（不要把 key 写入仓库）。",
        "validator_error": "检查数据质量校验器实现与该数据集结构。",
        "numeric_finite": "排查 NaN/Infinity 来源，修复上游计算或抓取逻辑。",
    }
    return mapping.get(check_id, "查看检查详情并人工核对数据来源。")


def _action_for_cross(check_id: str) -> str:
    if check_id.startswith("valuation"):
        return "核对估值快照/factsheet 的日期与口径；如为口径差异请在文档中注明，不混算。"
    if check_id.startswith("nav_hithink"):
        return "核对同花顺净值快照与天天基金复权净值口径；差异大时以源文件说明为准，不直接替换。"
    if check_id == "market_price_vs_nav":
        return "场内价格含折溢价/QDII 时差，仅作提示；如偏离极端请人工核对份额折算。"
    if check_id in {"market_vs_pool_coverage", "metadata_vs_pool_codes"}:
        return "核对基金池/元数据/行情快照的代码清单，补齐缺失代码或说明场外代码。"
    if check_id == "index_930955_price_vs_total_return":
        return "确认使用价格指数还是全收益指数口径，并在展示与文档中标注。"
    return "核对跨源差异并查看 docs/data-quality.md 的口径说明。"


def _run_dataset(spec: Mapping[str, Any], root: Path, today: date,
                 parsed_cache: dict[str, Any], raw_text_cache: dict[str, str]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    path = root / spec["path"]
    source: str | None = None
    as_of_date: date | None = None
    as_of_raw: str | None = None
    as_of_reason = "missing"
    age_days: int | None = None
    try:
        if not path.exists():
            status = "error" if spec.get("required") else "warn"
            checks.append(_check(
                "exists", status,
                f"文件缺失（{'必需' if spec.get('required') else '可选'}）：{spec['path']}",
            ))
            parsed_cache[spec["id"]] = None
            return _finalize_dataset(spec, checks, age_days, source, None)
        checks.append(_check("exists", "ok", f"文件存在：{spec['path']}"))
        try:
            data, parse_msg = _parse_file(path, spec["kind"])
            raw_text = path.read_text(encoding="utf-8-sig", errors="ignore")
        except DataParseError as exc:
            checks.append(_check("parse", "error", f"解析失败：{exc}"))
            parsed_cache[spec["id"]] = None
            return _finalize_dataset(spec, checks, None, None, None)
        raw_text_cache[spec["id"]] = raw_text
        parsed_cache[spec["id"]] = data
        checks.append(_check("parse", "ok", parse_msg))

        # 非有限数值扫描（适用于 JSON；CSV 数值由校验器检查）
        if spec["kind"] == "json":
            nonfinite = _find_nonfinite(data)
            if nonfinite:
                checks.append(_check(
                    "numeric_finite", "error",
                    f"存在 {len(nonfinite)} 处 NaN/Infinity 数值",
                    {"paths": nonfinite[:12]},
                ))

        # 自定义校验器（异常隔离）
        validator_name = spec.get("validator")
        validator = VALIDATORS.get(validator_name) if validator_name else None
        if validator is None:
            checks.append(_check("validator_error", "error", f"未注册的校验器：{validator_name!r}"))
        else:
            ctx = {"root": root, "today": today, "parsed": parsed_cache}
            try:
                result_checks = validator(data, spec, ctx)
                if isinstance(result_checks, list):
                    checks.extend(result_checks)
                else:
                    checks.append(_check("validator_error", "warn", "校验器未返回检查列表"))
            except Exception as exc:  # noqa: BLE001 - 单个检查器异常必须隔离
                checks.append(_check(
                    "validator_error", "error",
                    f"校验器 {validator_name} 执行异常：{type(exc).__name__}: {exc}",
                ))

        # 新鲜度
        try:
            as_of_date, as_of_raw, as_of_reason = _extract_as_of(spec, data)
            freshness, age_days = _freshness_check(spec, as_of_date, as_of_raw, as_of_reason, today)
            checks.append(freshness)
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("freshness", "warn", f"新鲜度检查异常：{type(exc).__name__}: {exc}"))

        # 来源标注
        try:
            prov_check, source = _provenance_info(spec, data, parsed_cache, root)
            checks.append(prov_check)
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("provenance", "warn", f"来源标注检查异常：{type(exc).__name__}: {exc}"))

        # key 泄漏（仅模式检测，不输出值）
        try:
            key_check = _key_leak_check(data, raw_text_cache.get(spec["id"], ""))
            if key_check is not None:
                checks.append(key_check)
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("key_leak", "warn", f"敏感字段扫描异常：{type(exc).__name__}"))
    except Exception as exc:  # noqa: BLE001 - 数据集级别最后防线
        checks.append(_check("internal_error", "error", f"数据集检查异常：{type(exc).__name__}: {exc}"))
    as_of_str = as_of_date.isoformat() if as_of_date is not None else None
    return _finalize_dataset(spec, checks, age_days, source, as_of_str)


def _finalize_dataset(spec: Mapping[str, Any], checks: list[dict[str, Any]],
                      age_days: int | None, source: str | None,
                      as_of: str | None) -> dict[str, Any]:
    severity_checks = [c["status"] for c in checks if c["status"] != "info"]
    status = _worst(severity_checks) if severity_checks else "ok"
    errors = sum(1 for c in checks if c["status"] == "error")
    warns = sum(1 for c in checks if c["status"] == "warn")
    score = max(0, 100 - 35 * errors - 10 * warns)
    return {
        "id": spec["id"],
        "name": spec["name"],
        "path": spec["path"],
        "kind": spec["kind"],
        "status": status,
        "score": int(score),
        "checks": checks,
        "age_days": age_days,
        "source": source,
        "as_of": as_of,
    }


def _build_ledger(root: Path) -> dict[str, Any]:
    data_dir = root / "data"
    files: dict[str, str] = {}
    if data_dir.is_dir():
        candidates = []
        for p in data_dir.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if rel == DEFAULT_REPORT_REL or p.name.startswith("."):
                continue
            candidates.append((rel, p))
        for rel, p in sorted(candidates, key=lambda item: item[0]):
            try:
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                continue
            files[rel] = digest
    return {"algorithm": "sha256", "files": files}


def build_quality_report(root: str | Path | None = None, *, today: Any = None) -> dict[str, Any]:
    """构建数据质量报告（纯标准库、离线、确定性排序）。"""
    root_path = Path(root).resolve() if root is not None else ROOT
    today_date = _normalize_today(today)
    generated_at = datetime.now().astimezone().isoformat(timespec="seconds")

    parsed_cache: dict[str, Any] = {}
    raw_text_cache: dict[str, str] = {}
    datasets: list[dict[str, Any]] = []
    for spec in sorted(REGISTRY, key=lambda s: s["id"]):
        try:
            datasets.append(_run_dataset(spec, root_path, today_date, parsed_cache, raw_text_cache))
        except Exception as exc:  # noqa: BLE001 - 最终隔离
            datasets.append({
                "id": spec["id"], "name": spec["name"], "path": spec["path"], "kind": spec["kind"],
                "status": "error", "score": 0,
                "checks": [_check("internal_error", "error", f"数据集运行异常：{type(exc).__name__}: {exc}")],
                "age_days": None, "source": None, "as_of": None,
            })

    ctx = {"root": root_path, "today": today_date, "parsed": parsed_cache}
    cross_checks: list[dict[str, Any]] = []
    for cid, name, fn in sorted(CROSS_CHECKS, key=lambda item: item[0]):
        try:
            result = fn(ctx)
        except Exception as exc:  # noqa: BLE001
            result = _cross_result(cid, name, "warn", f"跨源校验异常：{type(exc).__name__}: {exc}", None, None)
        if not isinstance(result, dict):
            result = _cross_result(cid, name, "warn", "跨源校验未返回结果", None, None)
        result.setdefault("id", cid)
        result.setdefault("name", name)
        result.setdefault("status", "warn")
        result.setdefault("message", "")
        result.setdefault("left", None)
        result.setdefault("right", None)
        # 固定字段顺序
        ordered = {
            "id": result["id"], "name": result["name"], "status": result["status"],
            "message": result["message"], "left": result["left"], "right": result["right"],
        }
        if "diff" in result and result["diff"] is not None:
            ordered["diff"] = result["diff"]
        cross_checks.append(ordered)
    cross_checks.sort(key=lambda item: item["id"])

    alerts: list[dict[str, Any]] = []
    for ds in datasets:
        for chk in ds["checks"]:
            if chk["status"] in {"warn", "error"}:
                alerts.append({
                    "severity": chk["status"],
                    "dataset": ds["id"],
                    "message": f"{ds['name']}：{chk['message']}",
                    "action": _action_for_check(chk["id"]),
                })
    for cc in cross_checks:
        if cc["status"] in {"warn", "error"}:
            alerts.append({
                "severity": cc["status"],
                "dataset": cc["id"],
                "message": f"跨源校验 {cc['name']}：{cc['message']}",
                "action": _action_for_cross(cc["id"]),
            })
    alerts.sort(key=lambda a: (-STATUS_ORDER.get(a["severity"], 0), a["dataset"], a["message"]))

    counts = {"ok": 0, "warn": 0, "error": 0, "info": 0}
    for ds in datasets:
        for chk in ds["checks"]:
            if chk["status"] in counts:
                counts[chk["status"]] += 1

    overall_status = _worst(
        [ds["status"] for ds in datasets if ds["status"] in {"ok", "warn", "error"}]
        + [cc["status"] for cc in cross_checks if cc["status"] in {"warn", "error"}]
    )
    if overall_status not in {"ok", "warn", "error"}:
        overall_status = "ok"
    if not datasets:
        overall_status = "error"
    if datasets:
        avg_score = sum(ds["score"] for ds in datasets) / len(datasets)
    else:
        avg_score = 0.0
    cross_warn = sum(1 for cc in cross_checks if cc["status"] == "warn")
    cross_error = sum(1 for cc in cross_checks if cc["status"] == "error")
    overall_score = int(max(0, min(100, round(avg_score - 5 * cross_warn - 15 * cross_error))))
    if overall_status == "ok":
        overall_score = max(overall_score, 60)

    return {
        "generated_at": generated_at,
        "as_of_reference_date": today_date.isoformat(),
        "overall": {
            "status": overall_status,
            "score": overall_score,
            "counts": counts,
        },
        "datasets": datasets,
        "cross_checks": cross_checks,
        "alerts": alerts,
        "ledger": _build_ledger(root_path),
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# HTML 渲染
# ---------------------------------------------------------------------------
def _strip_urls(text: str) -> str:
    return re.sub(r"https?://[^\s\"'<>]+", "（外链已省略）", text)


def _esc(value: Any) -> str:
    return html.escape(_strip_urls(str(value)), quote=True)


def _compact_json(value: Any, limit: int = 900) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):
        text = str(value)
    if len(text) > limit:
        text = text[:limit] + "…"
    return _strip_urls(text)


def _badge(status: str) -> str:
    label = STATUS_LABEL.get(status, status)
    icon = STATUS_ICON.get(status, "?")
    return f'<span class="dq-badge dq-badge-{_esc(status)}"><span class="dq-ico" aria-hidden="true">{_esc(icon)}</span>{_esc(label)}</span>'


def _render_ring(score: int, status: str) -> str:
    radius = 52.0
    circumference = 2 * math.pi * radius
    clamped = max(0, min(100, int(score)))
    dash = circumference * clamped / 100.0
    return (
        f'<svg class="dq-ring dq-ring-{_esc(status)}" viewBox="0 0 120 120" role="img" '
        f'aria-label="数据质量总分 {clamped} / 100">'
        f'<circle class="dq-ring-track" cx="60" cy="60" r="{radius:.0f}" fill="none" stroke-width="10"/>'
        f'<circle class="dq-ring-value" cx="60" cy="60" r="{radius:.0f}" fill="none" stroke-width="10" '
        f'stroke-linecap="round" stroke-dasharray="{dash:.2f} {circumference:.2f}" transform="rotate(-90 60 60)"/>'
        f'<text class="dq-ring-score" x="60" y="60" text-anchor="middle">{clamped}</text>'
        f'<text class="dq-ring-sub" x="60" y="77" text-anchor="middle">/ 100</text>'
        f'</svg>'
    )


def _html_css() -> str:
    return """
.dq-root{
  --dq-bg: var(--bg, #f6f7f9);
  --dq-surface: var(--surface, #ffffff);
  --dq-surface-2: var(--surface-2, #f1f4f8);
  --dq-text: var(--text, #182235);
  --dq-text-2: var(--text-2, #5c6b82);
  --dq-border: var(--border, #dfe5ee);
  --dq-accent: var(--accent, #2563eb);
  --dq-ok: var(--positive, #15803d);
  --dq-ok-bg: var(--positive-bg, #e9f7ef);
  --dq-warn: var(--warn, #b45309);
  --dq-warn-bg: var(--warn-bg, #fdf3e2);
  --dq-error: var(--negative, #b91c1c);
  --dq-error-bg: var(--negative-bg, #fdecec);
  --dq-info: var(--info, #1d4ed8);
  --dq-info-bg: var(--info-bg, #eaf1ff);
  box-sizing:border-box;
  width:100%; max-width:100%;
  background:var(--dq-bg); color:var(--dq-text);
  border:1px solid var(--dq-border); border-radius:14px;
  padding:16px; font-family:var(--font-sans, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif);
  font-size:14px; line-height:1.55; overflow-wrap:anywhere;
}
.dq-root *{box-sizing:border-box;}
.dq-root h2{font-size:16px; margin:0 0 10px; letter-spacing:.01em;}
.dq-root h3{font-size:14px; margin:0 0 6px;}
.dq-root code{font-family:var(--font-mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace); font-size:12px; background:var(--dq-surface-2); padding:1px 5px; border-radius:5px;}
.dq-top{display:grid; grid-template-columns:minmax(0,1.1fr) minmax(0,1.4fr); gap:14px; align-items:stretch;}
@media (max-width:720px){.dq-top{grid-template-columns:minmax(0,1fr);}}
.dq-hero{display:flex; gap:14px; align-items:center; background:var(--dq-surface); border:1px solid var(--dq-border); border-radius:12px; padding:14px; min-width:0;}
.dq-ring{width:112px; height:112px; flex:0 0 112px; max-width:112px;}
.dq-ring-track{stroke:var(--dq-border);}
.dq-ring-value{stroke:var(--dq-accent); transition:stroke-dasharray .3s ease;}
.dq-ring-ok .dq-ring-value{stroke:var(--dq-ok);}
.dq-ring-warn .dq-ring-value{stroke:var(--dq-warn);}
.dq-ring-error .dq-ring-value{stroke:var(--dq-error);}
.dq-ring-score{fill:var(--dq-text); font-size:30px; font-weight:700;}
.dq-ring-sub{fill:var(--dq-text-2); font-size:11px;}
.dq-title{font-size:18px; font-weight:700; margin-bottom:6px;}
.dq-meta{color:var(--dq-text-2); font-size:12px; margin-top:6px;}
.dq-badge{display:inline-flex; align-items:center; gap:4px; padding:2px 8px; border-radius:999px; font-size:12px; font-weight:600; border:1px solid transparent; white-space:nowrap;}
.dq-ico{display:inline-flex; width:15px; height:15px; align-items:center; justify-content:center; border-radius:50%; font-size:11px; line-height:1; font-weight:700; background:currentColor;}
.dq-ico::first-letter{color:#fff;}
.dq-badge-ok{color:var(--dq-ok); background:var(--dq-ok-bg); border-color:color-mix(in srgb, var(--dq-ok) 25%, transparent);}
.dq-badge-warn{color:var(--dq-warn); background:var(--dq-warn-bg); border-color:color-mix(in srgb, var(--dq-warn) 25%, transparent);}
.dq-badge-error{color:var(--dq-error); background:var(--dq-error-bg); border-color:color-mix(in srgb, var(--dq-error) 25%, transparent);}
.dq-badge-info{color:var(--dq-info); background:var(--dq-info-bg); border-color:color-mix(in srgb, var(--dq-info) 25%, transparent);}
.dq-badge .dq-ico{color:currentColor;}
.dq-badge .dq-ico::first-letter{color:var(--dq-surface);}
.dq-stats{display:grid; grid-template-columns:repeat(auto-fit, minmax(96px, 1fr)); gap:10px;}
.dq-stat{background:var(--dq-surface); border:1px solid var(--dq-border); border-radius:12px; padding:10px 12px; min-width:0;}
.dq-stat-label{font-size:11px; color:var(--dq-text-2);}
.dq-stat-value{font-size:22px; font-weight:700; line-height:1.2;}
.dq-stat-ok .dq-stat-value{color:var(--dq-ok);} .dq-stat-warn .dq-stat-value{color:var(--dq-warn);}
.dq-stat-error .dq-stat-value{color:var(--dq-error);} .dq-stat-info .dq-stat-value{color:var(--dq-info);}
.dq-toolbar{display:flex; flex-wrap:wrap; gap:8px; margin:14px 0 0;}
.dq-root button{font:inherit; font-size:12px; padding:5px 10px; border-radius:8px; border:1px solid var(--dq-border); background:var(--dq-surface); color:var(--dq-text); cursor:pointer;}
.dq-root button:hover{border-color:var(--dq-accent);}
.dq-section{margin-top:18px;}
.dq-matrix{display:grid; grid-template-columns:minmax(0,1fr); gap:8px;}
.dq-matrix-row{background:var(--dq-surface); border:1px solid var(--dq-border); border-left:4px solid var(--dq-border); border-radius:10px; padding:10px 12px; min-width:0;}
.dq-row-ok{border-left-color:var(--dq-ok);} .dq-row-warn{border-left-color:var(--dq-warn);}
.dq-row-error{border-left-color:var(--dq-error);} .dq-row-info{border-left-color:var(--dq-info);}
.dq-matrix-head{display:flex; flex-wrap:wrap; align-items:center; gap:6px 8px; min-width:0;}
.dq-matrix-name{font-weight:600; min-width:0;}
.dq-matrix-meta{color:var(--dq-text-2); font-size:12px; margin-left:auto; white-space:nowrap;}
.dq-progress{height:7px; background:var(--dq-surface-2); border-radius:999px; overflow:hidden; margin:8px 0 4px;}
.dq-progress > span{display:block; height:100%; background:var(--dq-accent); border-radius:999px;}
.dq-row-ok .dq-progress > span{background:var(--dq-ok);} .dq-row-warn .dq-progress > span{background:var(--dq-warn);}
.dq-row-error .dq-progress > span{background:var(--dq-error);} .dq-row-info .dq-progress > span{background:var(--dq-info);}
.dq-root details{margin-top:6px;}
.dq-root summary{cursor:pointer; font-size:12px; color:var(--dq-text-2);}
.dq-check-list{list-style:none; margin:6px 0 0; padding:0; display:grid; gap:4px;}
.dq-check-list li{display:flex; flex-wrap:wrap; align-items:baseline; gap:6px; font-size:12px; padding:4px 0; border-top:1px dashed var(--dq-border); min-width:0;}
.dq-check-id{font-family:var(--font-mono, monospace); font-size:11px; color:var(--dq-text-2);}
.dq-detail-pre{white-space:pre-wrap; word-break:break-word; font-size:11px; background:var(--dq-surface-2); border-radius:6px; padding:6px 8px; margin:4px 0 0; max-width:100%; overflow-x:auto;}
.dq-timeline{display:grid; gap:6px; background:var(--dq-surface); border:1px solid var(--dq-border); border-radius:12px; padding:12px;}
.dq-tl-row{display:grid; grid-template-columns:minmax(110px,1.1fr) minmax(0,2fr) minmax(76px,auto); gap:8px; align-items:center; min-width:0; font-size:12px;}
@media (max-width:520px){.dq-tl-row{grid-template-columns:minmax(0,1fr); gap:2px;}}
.dq-tl-label{min-width:0; font-weight:600;}
.dq-tl-barwrap{height:12px; background:var(--dq-surface-2); border-radius:999px; overflow:hidden; min-width:0;}
.dq-tl-bar{height:100%; border-radius:999px; background:var(--dq-accent); min-width:3px;}
.dq-tl-fresh .dq-tl-bar{background:var(--dq-ok);} .dq-tl-stale .dq-tl-bar{background:var(--dq-warn);}
.dq-tl-very_stale .dq-tl-bar{background:var(--dq-error);} .dq-tl-future .dq-tl-bar{background:var(--dq-warn);}
.dq-tl-unknown .dq-tl-bar{background:var(--dq-text-2);}
.dq-tl-meta{color:var(--dq-text-2); text-align:right; white-space:nowrap;}
@media (max-width:520px){.dq-tl-meta{text-align:left;}}
.dq-table-wrap{width:100%; max-width:100%; overflow-x:auto; border:1px solid var(--dq-border); border-radius:10px; background:var(--dq-surface);}
.dq-table{width:100%; min-width:560px; border-collapse:collapse; font-size:12px;}
.dq-table th, .dq-table td{padding:8px; text-align:left; vertical-align:top; border-bottom:1px solid var(--dq-border);}
.dq-table th{background:var(--dq-surface-2); font-size:11px; color:var(--dq-text-2); font-weight:600;}
.dq-table tr:last-child td{border-bottom:none;}
.dq-cell-msg{min-width:180px;}
.dq-cell-json{max-width:220px; font-family:var(--font-mono, monospace); font-size:11px; color:var(--dq-text-2); word-break:break-word;}
.dq-alerts{display:grid; gap:6px;}
.dq-alert{background:var(--dq-surface); border:1px solid var(--dq-border); border-radius:10px; padding:8px 10px; margin:0;}
.dq-alert-error{border-left:4px solid var(--dq-error);} .dq-alert-warn{border-left:4px solid var(--dq-warn);}
.dq-alert summary{font-size:13px; color:var(--dq-text); display:flex; flex-wrap:wrap; gap:6px; align-items:baseline;}
.dq-alert-body{font-size:12px; color:var(--dq-text-2); margin-top:6px;}
.dq-fold{display:grid; gap:6px; margin-top:18px;}
.dq-fold details{background:var(--dq-surface); border:1px solid var(--dq-border); border-radius:10px; padding:8px 10px; margin:0;}
.dq-fold summary{font-size:13px; color:var(--dq-text); font-weight:600;}
.dq-fold-body{font-size:12px; color:var(--dq-text-2); margin-top:6px;}
.dq-fold-body ul{margin:4px 0 0 18px; padding:0;}
.dq-note{color:var(--dq-text-2); font-size:12px; margin:6px 0 0;}
.dq-empty{color:var(--dq-text-2); font-size:13px; background:var(--dq-surface); border:1px dashed var(--dq-border); border-radius:10px; padding:12px;}
@media (max-width:400px){
  .dq-root{padding:12px; border-radius:10px;}
  .dq-hero{flex-direction:column; align-items:flex-start;}
  .dq-ring{width:96px; height:96px; flex-basis:96px;}
  .dq-matrix-meta{margin-left:0; white-space:normal;}
  .dq-stat-value{font-size:19px;}
}
"""


def _html_js() -> str:
    return """
(function () {
  var roots = document.querySelectorAll('[data-dq-root]');
  for (var i = 0; i < roots.length; i++) {
    (function (root) {
      var buttons = root.querySelectorAll('[data-dq-toggle]');
      for (var j = 0; j < buttons.length; j++) {
        buttons[j].addEventListener('click', function (ev) {
          var action = ev.currentTarget.getAttribute('data-dq-action');
          var open = action === 'open';
          var items = root.querySelectorAll('details');
          for (var k = 0; k < items.length; k++) {
            items[k].open = open;
          }
        });
      }
    })(roots[i]);
  }
})();
""".strip()


def render_quality_html(report: Mapping[str, Any], *, standalone: bool = True) -> str:
    """渲染自包含数据质量 HTML 片段（内联 CSS/JS/SVG，无外网依赖）。"""
    overall = report.get("overall", {}) if isinstance(report, Mapping) else {}
    status = str(overall.get("status", "error"))
    score = int(overall.get("score", 0) or 0)
    counts = overall.get("counts", {}) if isinstance(overall.get("counts"), dict) else {}
    datasets = list(report.get("datasets", []) or [])
    cross_checks = list(report.get("cross_checks", []) or [])
    alerts = list(report.get("alerts", []) or [])
    disclaimer = report.get("disclaimer", DISCLAIMER)

    parts: list[str] = []
    parts.append('<section class="dq-root" data-dq-root data-status="%s">' % _esc(status))
    parts.append("<style>%s</style>" % _html_css())
    # 顶部总分
    parts.append('<div class="dq-top">')
    parts.append('<div class="dq-hero">')
    parts.append(_render_ring(score, status))
    parts.append('<div>')
    parts.append('<div class="dq-title">数据质量中心</div>')
    parts.append('<div class="dq-overall-badge">%s</div>' % _badge(status))
    parts.append(
        '<div class="dq-meta">参考日 %s · 生成 %s · 数据集 %d 个</div>'
        % (_esc(report.get("as_of_reference_date", "")), _esc(report.get("generated_at", "")), len(datasets))
    )
    parts.append("</div></div>")
    parts.append('<div class="dq-stats">')
    stat_cards = [
        ("ok", "正常", counts.get("ok", 0)),
        ("warn", "注意", counts.get("warn", 0)),
        ("error", "告警", counts.get("error", 0)),
        ("info", "提示", counts.get("info", 0)),
        ("datasets", "数据集合计", len(datasets)),
    ]
    for key, label, value in stat_cards:
        cls = key if key in {"ok", "warn", "error", "info"} else "info"
        parts.append(
            '<div class="dq-stat dq-stat-%s"><div class="dq-stat-label">%s</div>'
            '<div class="dq-stat-value">%s</div></div>' % (cls, _esc(label), _esc(value))
        )
    parts.append("</div></div>")
    parts.append(
        '<div class="dq-toolbar"><button type="button" data-dq-toggle data-dq-action="open">展开全部详情</button>'
        '<button type="button" data-dq-toggle data-dq-action="close">收起全部详情</button></div>'
    )

    # 数据集状态矩阵
    parts.append('<div class="dq-section" id="dq-datasets"><h2>数据集状态矩阵</h2><div class="dq-matrix">')
    for ds in datasets:
        ds_status = str(ds.get("status", "ok"))
        checks = list(ds.get("checks", []) or [])
        age = ds.get("age_days")
        age_label = "—" if age is None else f"{age} 天"
        parts.append('<div class="dq-matrix-row dq-row-%s" data-dataset="%s" data-status="%s">' % (
            _esc(ds_status), _esc(ds.get("id", "")), _esc(ds_status)
        ))
        parts.append('<div class="dq-matrix-head">')
        parts.append(_badge(ds_status))
        parts.append('<code>%s</code>' % _esc(ds.get("id", "")))
        parts.append('<span class="dq-matrix-name">%s</span>' % _esc(ds.get("name", "")))
        parts.append(
            '<span class="dq-matrix-meta">得分 %s · as_of %s · %s</span>'
            % (_esc(ds.get("score", 0)), _esc(ds.get("as_of") or "—"), _esc(age_label))
        )
        parts.append("</div>")
        parts.append(
            '<div class="dq-progress" role="img" aria-label="%s 得分 %s"><span style="width:%d%%"></span></div>'
            % (_esc(ds.get("name", "")), _esc(ds.get("score", 0)), max(0, min(100, int(ds.get("score", 0) or 0))))
        )
        parts.append("<details><summary>检查项（%d）· %s</summary><ul class=\"dq-check-list\">" % (
            len(checks), _esc(STATUS_LABEL.get(ds_status, ds_status))
        ))
        for chk in checks:
            c_status = str(chk.get("status", "ok"))
            detail = chk.get("detail")
            parts.append('<li>%s <span class="dq-check-id">%s</span> <span>%s</span>' % (
                _badge(c_status), _esc(chk.get("id", "")), _esc(chk.get("message", ""))
            ))
            if detail is not None:
                parts.append('<pre class="dq-detail-pre">%s</pre>' % _esc(_compact_json(detail)))
            parts.append("</li>")
        parts.append("</ul></details></div>")
    if not datasets:
        parts.append('<div class="dq-empty">无数据集记录</div>')
    parts.append("</div></div>")

    # 新鲜度时间线
    timeline_rows: list[tuple[int, int, str, dict[str, Any]]] = []
    max_age = 1
    for ds in datasets:
        age = ds.get("age_days")
        if isinstance(age, (int, float)) and age >= 0:
            max_age = max(max_age, int(age))
    for idx, ds in enumerate(datasets):
        age = ds.get("age_days")
        state = "unknown"
        threshold = None
        for chk in ds.get("checks", []) or []:
            if chk.get("id") == "freshness":
                detail = chk.get("detail") if isinstance(chk.get("detail"), dict) else {}
                state = str(detail.get("state", "unknown"))
                threshold = detail.get("threshold_days")
                if chk.get("status") == "warn" and state == "unknown":
                    state = "unknown"
                break
        sort_age = int(age) if isinstance(age, (int, float)) else -10**9
        timeline_rows.append((-sort_age, idx, state, ds))
    timeline_rows.sort(key=lambda row: (row[0], row[1]))
    parts.append('<div class="dq-section" id="dq-freshness"><h2>数据新鲜度时间线</h2><div class="dq-timeline">')
    for neg_age, _idx, state, ds in timeline_rows:
        age = ds.get("age_days")
        if isinstance(age, (int, float)):
            denom = max(max_age, 1)
            width = max(3, min(100, int(round((max(0, age)) / denom * 100))))
            age_text = f"{int(age)} 天"
        else:
            width = 3
            age_text = "无日期"
        state_label = {
            "fresh": "新鲜", "stale": "过期", "very_stale": "严重过期",
            "future": "日期超前", "unknown": "未知",
        }.get(state, state)
        icon = STATUS_ICON.get(
            {"fresh": "ok", "stale": "warn", "very_stale": "error", "future": "warn"}.get(state, "info"), "i"
        )
        parts.append(
            '<div class="dq-tl-row dq-tl-%s" data-freshness="%s">'
            '<div class="dq-tl-label"><span aria-hidden="true">%s</span> %s</div>'
            '<div class="dq-tl-barwrap" role="img" aria-label="%s %s"><div class="dq-tl-bar" style="width:%d%%"></div></div>'
            '<div class="dq-tl-meta">as_of %s · %s · %s</div></div>'
            % (
                _esc(state), _esc(state), _esc(icon), _esc(ds.get("id", "")),
                _esc(ds.get("id", "")), _esc(age_text), width,
                _esc(ds.get("as_of") or "—"), _esc(age_text), _esc(state_label),
            )
        )
    parts.append("</div></div>")

    # 跨源校验表
    parts.append('<div class="dq-section" id="dq-cross"><h2>跨源一致性校验</h2>')
    if cross_checks:
        parts.append('<div class="dq-table-wrap"><table class="dq-table"><thead><tr>'
                     '<th>结论</th><th>检查</th><th>左</th><th>右</th><th>差异</th>'
                     '</tr></thead><tbody>')
        for cc in cross_checks:
            cc_status = str(cc.get("status", "info"))
            diff_val = cc.get("diff")
            parts.append(
                '<tr data-cross="%s" data-status="%s"><td>%s</td>'
                '<td class="dq-cell-msg"><strong>%s</strong><div class="dq-note">%s</div></td>'
                '<td class="dq-cell-json">%s</td><td class="dq-cell-json">%s</td><td class="dq-cell-json">%s</td></tr>'
                % (
                    _esc(cc.get("id", "")), _esc(cc_status), _badge(cc_status),
                    _esc(cc.get("name", cc.get("id", ""))), _esc(cc.get("message", "")),
                    _esc(_compact_json(cc.get("left"), 500)),
                    _esc(_compact_json(cc.get("right"), 500)),
                    _esc("—" if diff_val is None else _compact_json(diff_val, 500)),
                )
            )
        parts.append("</tbody></table></div>")
    else:
        parts.append('<div class="dq-empty">无跨源校验记录</div>')
    parts.append("</div>")

    # 问题列表
    parts.append('<div class="dq-section" id="dq-alerts"><h2>问题列表（按严重级别）</h2>')
    if alerts:
        ordered_alerts = sorted(
            alerts,
            key=lambda a: (-STATUS_ORDER.get(str(a.get("severity", "warn")), 2), str(a.get("dataset", "")), str(a.get("message", ""))),
        )
        parts.append('<div class="dq-alerts">')
        for alert in ordered_alerts:
            sev = str(alert.get("severity", "warn"))
            open_attr = " open" if sev == "error" else ""
            parts.append(
                '<details class="dq-alert dq-alert-%s"%s><summary>%s <strong>%s</strong> %s</summary>'
                '<div class="dq-alert-body"><strong>建议处理：</strong>%s</div></details>'
                % (
                    _esc(sev), open_attr, _badge(sev), _esc(alert.get("dataset", "")),
                    _esc(alert.get("message", "")), _esc(alert.get("action", "")),
                )
            )
        parts.append("</div>")
    else:
        parts.append('<div class="dq-empty">暂无需要注意的告警；可继续定期运行定时检查。</div>')
    parts.append("</div>")

    # 折叠说明
    parts.append('<div class="dq-fold">')
    parts.append(
        '<details id="dq-how-to-read"><summary>怎么读</summary><div class="dq-fold-body">'
        '<p>总分 0-100 为各数据集得分均值，再按跨源告警/错误扣分；状态取最严重级别（数据级错误 &gt; 注意 &gt; 正常）。'
        '每个数据集分数=100 − 35×错误数 − 10×注意数（最低 0）。</p>'
        '<ul><li><strong>正常（✓）</strong>：结构、值域、新鲜度、来源与跨源校验均通过。</li>'
        '<li><strong>注意（!）</strong>：存在过期、来源标注缺失、跳变或跨源容差外差异等问题，需要关注。</li>'
        '<li><strong>告警（✕）</strong>：文件缺失/损坏、schema 破坏、数值非正/越界、权重和不为 1 或严重过期。</li>'
        '<li><strong>提示（i）</strong>：口径说明/折溢价等非错误信息，不降低分数。</li></ul>'
        '</div></details>'
    )
    guide_items = []
    if alerts:
        for alert in alerts[:8]:
            guide_items.append(f"<li>{_esc(alert.get('dataset', ''))}：{_esc(alert.get('action', ''))}</li>")
    guide_html = "".join(guide_items) if guide_items else "<li>当前无告警；建议在每次数据刷新后运行 <code>python3 -m fund_portfolio.data_quality --write</code>，并用 <code>--fail-on warn</code> 接入定时任务。</li>"
    parts.append(
        '<details id="dq-actions-guide"><summary>出了什么问题该怎么办</summary><div class="dq-fold-body">'
        '<p>按严重级别优先处理告警，再处理注意项；不要直接修改来源快照来“消除”告警，应核对抓取脚本或上游数据。</p>'
        f'<ul>{guide_html}</ul></div></details>'
    )
    parts.append(
        '<details id="dq-disclaimer"><summary>免责声明</summary><div class="dq-fold-body"><p>%s</p></div></details>'
        % _esc(disclaimer)
    )
    parts.append("</div>")

    parts.append("<script>%s</script>" % _html_js())
    parts.append("</section>")
    body = "".join(parts)
    if not standalone:
        return body
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>数据质量中心</title>"
        "<style>html,body{margin:0;padding:0;background:var(--bg,#f6f7f9);}"
        "body{padding:16px;}@media (max-width:400px){body{padding:8px;}}</style>"
        f"</head><body>{body}</body></html>"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m fund_portfolio.data_quality",
        description="数据质量中心：离线生成 JSON/HTML 报告，支持定时告警退出码。",
    )
    parser.add_argument("--root", default=None, help="仓库根目录（默认当前仓库根）")
    parser.add_argument("--today", default=None, help="参考日期 YYYY-MM-DD（默认系统今天）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告到 stdout")
    parser.add_argument("--html", action="store_true", help="输出自包含 HTML 片段到 stdout")
    parser.add_argument("--write", action="store_true", help="写报告 JSON 到文件（默认 data/data_quality_report.json）")
    parser.add_argument("--out", default=None, help="配合 --write 指定输出路径（默认 data/data_quality_report.json）")
    parser.add_argument("--fragment", action="store_true", help="配合 --html 输出非 standalone 片段")
    parser.add_argument("--fail-on", choices=["warn", "error"], default=None,
                        help="overall 状态达到该级别时返回非零退出码（用于定时告警）")
    return parser


def _should_fail(overall_status: str, fail_on: str | None) -> bool:
    if fail_on is None:
        return False
    if fail_on == "error":
        return overall_status == "error"
    if fail_on == "warn":
        return overall_status in {"warn", "error"}
    return False


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        report = build_quality_report(args.root, today=args.today)
    except (ValueError, TypeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if not (args.json or args.html or args.write or args.out):
        args.write = True
    if args.out and not args.write:
        args.write = True
    if args.write:
        root_path = Path(args.root).resolve() if args.root else ROOT
        target = Path(args.out) if args.out else root_path / DEFAULT_REPORT_REL
        if not target.is_absolute():
            target = root_path / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.html:
        print(render_quality_html(report, standalone=not args.fragment))
    if _should_fail(report["overall"]["status"], args.fail_on):
        print(
            f"数据质量检查未通过：overall={report['overall']['status']}（fail-on={args.fail_on}）",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = [
    "REGISTRY",
    "VALIDATORS",
    "CROSS_CHECKS",
    "CROSS_TOLERANCES",
    "build_quality_report",
    "render_quality_html",
    "main",
]
