"""可配置、可审计、可回测的再平衡规则引擎（纯标准库，不自动下单）。

本模块只做三件事：
1. 基于 ``holdings.evaluate_holdings`` 的结果，按可配置规则给出带审计理由的再平衡动作；
2. 用仓库真实历史净值与模型权重回测买入持有/月度/季度/带宽再平衡；
3. 输出自包含内联 HTML（图表优先、无外部依赖），供本地仪表盘与静态 Pages 复用。

隐私：不读取本机私有持仓文件；只消费调用方传入的公开评估结果/公开数据。
定位：非投资建议、不预测短期、不保证收益；回测不代表未来。
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import html as _html
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .rebalance import allocate_cents

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES_PATH = ROOT / "data" / "rebalance_rules.json"
DEFAULT_VALUATION_PATH = ROOT / "data" / "valuation_snapshot.json"
DEFAULT_NAV_PATH = ROOT / "data" / "fund_universe_nav_10y.csv"
DEFAULT_MODEL_LIBRARY_PATH = ROOT / "data" / "model_portfolios.json"

RULES_VERSION = "1.0"
DISCLAIMER = (
    "本工具仅用于组合研究与纪律辅助：非投资建议、不自动下单、不预测短期涨跌；"
    "历史估值与回测不代表未来收益，实际交易前请核对基金合同、最新费率与净值。"
)

# 与 holdings.CODE_BUCKET / valuation.py 保持一致的指数代码 -> 资产桶映射
VALUATION_INDEX_BUCKET: dict[str, str] = {
    "000015": "红利",
    "000922": "红利",
    "H30269": "红利",
    "930955": "红利",
    "399006": "创业板指",
    "000688": "科创50",
    "NDX": "纳斯达克100",
    "SP500": "标普500",
    "518880": "黄金",
}
US_INDEX_BUCKETS = ("纳斯达克100", "标普500")
NOT_APPLICABLE_BUCKETS = ("债券", "货币", "黄金")
KNOWN_BUCKETS = {
    "红利",
    "纳斯达克100",
    "标普500",
    "创业板指",
    "科创50",
    "债券",
    "货币",
    "黄金",
    "其他",
}
DIVIDEND_INDEX_CODES = ("000015", "000922", "H30269", "930955")

# 回测用真实基金代理（均在 data/fund_universe_nav_10y.csv 中；长历史优先）
BUCKET_PROXY_FUND: dict[str, str] = {
    "红利": "510880",
    "纳斯达克100": "513100",
    "标普500": "513500",
    "创业板指": "159915",
    "科创50": "588000",
    "债券": "511010",
    "货币": "511880",
    "黄金": "518880",
}
CANONICAL_ALIAS: dict[str, str] = {
    "红利指数": "红利",
    "红利低波": "红利",
    "红利": "红利",
    "债券指数": "债券",
    "货币指数": "货币",
    "黄金指数": "黄金",
    "纳斯达克100": "纳斯达克100",
    "标普500": "标普500",
    "创业板指": "创业板指",
    "科创50": "科创50",
}
DIFFERENT_BUCKET_FUNDS: dict[str, tuple[str, ...]] = {
    "红利": ("021550.OF", "510880", "512890", "515080"),
    "科创50": ("588000", "588080", "588090"),
    "纳斯达克100": ("513100", "513300", "159941"),
    "债券": ("511010", "511260", "511360", "511220"),
    "货币": ("511880", "511990", "511660"),
}

DEFAULT_RULES: dict[str, Any] = {
    "schema_version": "1.0",
    "rules_version": RULES_VERSION,
    "bands": {
        "mode": "either",  # either | both | absolute | relative
        "absolute": 0.05,
        "relative": 0.25,
        "notes": "绝对偏离=当前权重-目标权重（百分点）；相对偏离=|偏离|/目标权重（目标为 0 时仅用绝对阈值）；mode=either 表示任一满足即触发。",
    },
    "min_trade_amount": 200.0,
    "min_trade_weight": 0.005,
    "new_cash_policy": {
        "enabled": True,
        "allocation_method": "deficit_proportional",  # deficit_proportional | lowest_underweight_first
        "reserve_ratio": 0.0,
        "apply_min_trade": True,
        "notes": "新增现金只买不卖；按总市值+可投资现金口径计算正缺口，按缺口比例或优先补最低配分配；保留现金比例从新增现金中扣除。",
    },
    "valuation_rules": {
        "enabled": True,
        "low_percentile": 0.20,
        "high_percentile": 0.80,
        "respect_snapshot_state": True,
        "index_bucket_map": dict(VALUATION_INDEX_BUCKET),
        "block_high_buckets": ["红利", "创业板指", "科创50"],
        "warn_only_buckets": ["纳斯达克100", "标普500"],
        "not_applicable_buckets": ["债券", "货币", "黄金"],
        "high_action": "block_buy",
        "low_action": "allow_buy",
        "conditional_buckets": ["创业板指", "科创50"],
        "low_percentile_boost": 0.0,
        "us_mean_reversion": False,
        "notes": (
            "历史估值分位 0-1：低估(<=low)允许买入/条件仓；高估(>=high)对 A 股红利/创业板/科创50 暂停买入、不追高，"
            "允许再平衡减仓；美股 NDX/SP500 不纳入机械估值均值回归，仅风险提示；黄金/债券/货币不适用 PE/PB 分位(N/A)。"
        ),
    },
    "turnover_cap": {
        "max_turnover_rate": 0.30,
        "max_trade_amount": None,
        "notes": "换手率=(买入金额+卖出金额)/组合市值；也可设单次最大交易额（买入+卖出合计）；超出按比例缩减买卖两侧。",
    },
    "cooldown": {
        "enabled": True,
        "days": 30,
        "extreme_deviation": 0.10,
        "allow_new_cash": True,
        "notes": "距上次再平衡不足 N 天时，只允许极端偏离（|偏离|>=extreme_deviation）、极端估值触发或新增资金买入。",
    },
    "max_single_fund_weight": 0.35,
    "diversification": {
        "warn_multiple_funds_same_bucket": True,
        "notes": "同桶多只基金可能高度重叠（尤其多只科创50/纳指ETF），只提示不强制；单只基金权重超上限仅提示。",
    },
    "fee_notes": [
        "021550.OF（场外联接）：申购费优惠约 0.10%（<100 万），管理+托管 0.20%/年；赎回持有 <7 天 1.50%，>=7 天 0.00%；T+1 确认，赎回到账通常 T+1~T+3 或更长。实际以基金合同/销售机构为准。",
        "一般场外基金：持有不足 7 天赎回费通常 1.50%（惩罚性），7 天后按合同递减/为零；QDII 赎回到账较慢且可能限购/溢价。",
        "场内 ETF：约 100 份/手，需按整数手申报，存在折溢价与佣金；场外基金份额可小数。以上只提示，不强制。",
    ],
    "lot_notes": [
        "场外基金（如 021550.OF）：份额可小数，按金额申购。",
        "场内 ETF（如 510880/513100/518880）：约 100 份/手，估算份额需向上取整到手并核对折溢价。",
    ],
}

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def _safe_float(value: Any, default: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, str) and not value.strip():
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return num


def _is_finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _round2(value: float) -> float:
    return round(float(value) + (1e-12 if value >= 0 else -1e-12), 2)


def _to_cents(value: Any, default: int = 0) -> int:
    num = _safe_float(value)
    if num is None:
        return default
    return int(round(num * 100.0))


def _cents_to_money(cents: int) -> float:
    return round(cents / 100.0, 2)


def _pct(value: Any, digits: int = 1) -> str:
    num = _safe_float(value)
    if num is None:
        return "N/A"
    return f"{num * 100.0:.{digits}f}%"


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any] | None) -> dict[str, Any]:
    result: dict[str, Any] = copy.deepcopy(dict(base))
    if not isinstance(override, Mapping):
        return result
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_rebalance_rules(path: str | Path | None = None) -> dict[str, Any]:
    """加载默认规则配置（data/rebalance_rules.json），缺失键用 DEFAULT_RULES 补齐。"""
    rules_path = Path(path) if path is not None else DEFAULT_RULES_PATH
    if path is not None or rules_path.exists():
        try:
            raw = json.loads(rules_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ValueError(f"找不到再平衡规则文件: {rules_path}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"再平衡规则文件读取失败 ({rules_path}): {exc}") from exc
        if not isinstance(raw, Mapping):
            raise ValueError("rebalance_rules.json 顶层必须是对象")
        return _deep_merge(DEFAULT_RULES, raw)
    return copy.deepcopy(DEFAULT_RULES)


def _normalize_rules(rules: Any) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    if rules is None:
        try:
            raw = load_rebalance_rules()
        except Exception as exc:  # noqa: BLE001 - 规则读取失败时回退默认并提示
            warnings.append(f"默认规则加载失败，已回退内置 DEFAULT_RULES：{exc}")
            raw = copy.deepcopy(DEFAULT_RULES)
    elif isinstance(rules, (str, Path)):
        try:
            raw = load_rebalance_rules(rules)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"规则文件加载失败，已回退内置 DEFAULT_RULES：{exc}")
            raw = copy.deepcopy(DEFAULT_RULES)
    elif isinstance(rules, Mapping):
        raw = _deep_merge(DEFAULT_RULES, rules)
    else:
        warnings.append("rules 不是对象/路径，已回退内置 DEFAULT_RULES")
        raw = copy.deepcopy(DEFAULT_RULES)

    norm = copy.deepcopy(raw)
    bands = norm.get("bands") if isinstance(norm.get("bands"), Mapping) else {}
    mode = str(bands.get("mode") or "either").lower()
    if mode not in ("either", "both", "absolute", "relative"):
        warnings.append(f"bands.mode={mode!r} 非法，回退 either")
        mode = "either"
    abs_thr = _safe_float(bands.get("absolute"), 0.05)
    rel_thr = _safe_float(bands.get("relative"), 0.25)
    if abs_thr is None or abs_thr < 0:
        warnings.append("bands.absolute 非法，回退 0.05")
        abs_thr = 0.05
    if rel_thr is None or rel_thr < 0:
        warnings.append("bands.relative 非法，回退 0.25")
        rel_thr = 0.25
    norm["bands"] = {**dict(bands), "mode": mode, "absolute": float(abs_thr), "relative": float(rel_thr)}

    for key, default, lo, hi in (
        ("min_trade_amount", 200.0, 0.0, None),
        ("min_trade_weight", 0.005, 0.0, 1.0),
        ("max_single_fund_weight", 0.35, 0.0, 1.0),
    ):
        val = _safe_float(norm.get(key), default)
        if val is None or val < lo or (hi is not None and val > hi):
            warnings.append(f"{key} 非法，回退 {default}")
            val = default
        norm[key] = float(val)

    ncp = norm.get("new_cash_policy") if isinstance(norm.get("new_cash_policy"), Mapping) else {}
    method = str(ncp.get("allocation_method") or "deficit_proportional")
    if method not in ("deficit_proportional", "lowest_underweight_first"):
        warnings.append(f"new_cash_policy.allocation_method={method!r} 非法，回退 deficit_proportional")
        method = "deficit_proportional"
    reserve = _safe_float(ncp.get("reserve_ratio"), 0.0)
    if reserve is None or reserve < 0 or reserve > 1:
        warnings.append("new_cash_policy.reserve_ratio 应在 [0,1]，已截断")
        reserve = 0.0 if reserve is None else max(0.0, min(1.0, reserve))
    norm["new_cash_policy"] = {
        **dict(ncp),
        "enabled": bool(ncp.get("enabled", True)),
        "allocation_method": method,
        "reserve_ratio": float(reserve),
        "apply_min_trade": bool(ncp.get("apply_min_trade", True)),
    }

    vr = norm.get("valuation_rules") if isinstance(norm.get("valuation_rules"), Mapping) else {}
    low = _safe_float(vr.get("low_percentile"), 0.20)
    high = _safe_float(vr.get("high_percentile"), 0.80)
    if low is None or low < 0 or low > 1:
        warnings.append("valuation_rules.low_percentile 非法，回退 0.20")
        low = 0.20
    if high is None or high < 0 or high > 1:
        warnings.append("valuation_rules.high_percentile 非法，回退 0.80")
        high = 0.80
    if low >= high:
        warnings.append(f"valuation_rules 低/高阈值顺序异常（{low} >= {high}），已回退 0.20/0.80")
        low, high = 0.20, 0.80
    index_map = dict(VALUATION_INDEX_BUCKET)
    custom_map = vr.get("index_bucket_map")
    if isinstance(custom_map, Mapping):
        for k, v in custom_map.items():
            if isinstance(k, str) and isinstance(v, str) and k and v:
                index_map[k] = v
    boost = _safe_float(vr.get("low_percentile_boost"), 0.0)
    if boost is None or boost < 0 or boost > 1:
        warnings.append("valuation_rules.low_percentile_boost 非法，回退 0.0")
        boost = 0.0
    norm["valuation_rules"] = {
        **dict(vr),
        "enabled": bool(vr.get("enabled", True)),
        "low_percentile": float(low),
        "high_percentile": float(high),
        "respect_snapshot_state": bool(vr.get("respect_snapshot_state", True)),
        "index_bucket_map": index_map,
        "block_high_buckets": list(vr.get("block_high_buckets") or DEFAULT_RULES["valuation_rules"]["block_high_buckets"]),
        "warn_only_buckets": list(vr.get("warn_only_buckets") or DEFAULT_RULES["valuation_rules"]["warn_only_buckets"]),
        "not_applicable_buckets": list(vr.get("not_applicable_buckets") or NOT_APPLICABLE_BUCKETS),
        "high_action": str(vr.get("high_action") or "block_buy"),
        "low_action": str(vr.get("low_action") or "allow_buy"),
        "conditional_buckets": list(vr.get("conditional_buckets") or ["创业板指", "科创50"]),
        "low_percentile_boost": float(boost),
        "us_mean_reversion": bool(vr.get("us_mean_reversion", False)),
    }

    tc = norm.get("turnover_cap") if isinstance(norm.get("turnover_cap"), Mapping) else {}
    for key in ("max_turnover_rate", "max_trade_amount"):
        if key in tc and tc.get(key) is not None:
            val = _safe_float(tc.get(key))
            if val is None or val < 0:
                warnings.append(f"turnover_cap.{key} 非法，已禁用该项")
                tc = {**dict(tc), key: None}
            else:
                tc = {**dict(tc), key: float(val)}
    norm["turnover_cap"] = {**dict(tc)}

    cd = norm.get("cooldown") if isinstance(norm.get("cooldown"), Mapping) else {}
    days = _safe_float(cd.get("days"), 30.0)
    if days is None or days < 0:
        warnings.append("cooldown.days 非法，回退 30")
        days = 30.0
    extreme = _safe_float(cd.get("extreme_deviation"), 0.10)
    if extreme is None or extreme < 0 or extreme > 1:
        warnings.append("cooldown.extreme_deviation 非法，回退 0.10")
        extreme = 0.10
    norm["cooldown"] = {
        **dict(cd),
        "enabled": bool(cd.get("enabled", True)),
        "days": int(round(days)),
        "extreme_deviation": float(extreme),
        "allow_new_cash": bool(cd.get("allow_new_cash", True)),
    }

    div = norm.get("diversification") if isinstance(norm.get("diversification"), Mapping) else {}
    norm["diversification"] = {
        **dict(div),
        "warn_multiple_funds_same_bucket": bool(div.get("warn_multiple_funds_same_bucket", True)),
    }
    if not isinstance(norm.get("fee_notes"), list):
        norm["fee_notes"] = list(DEFAULT_RULES["fee_notes"])
    if not isinstance(norm.get("lot_notes"), list):
        norm["lot_notes"] = list(DEFAULT_RULES["lot_notes"])
    norm["rules_version"] = str(norm.get("rules_version") or RULES_VERSION)
    return norm, warnings


def _parse_date(value: Any, label: str, warnings: list[str]) -> _dt.date | None:
    if value is None or value == "":
        return None
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return _dt.date.fromisoformat(text[:10])
    except ValueError:
        warnings.append(f"{label}={value!r} 日期格式非法（应为 YYYY-MM-DD），已忽略")
        return None


# ---------------------------------------------------------------------------
# 估值快照解析
# ---------------------------------------------------------------------------


def _load_valuation_tolerant(valuation: Any, warnings: list[str]) -> tuple[dict[str, Any], str | None]:
    as_of = None
    if valuation is None:
        path = DEFAULT_VALUATION_PATH
        if not path.exists():
            warnings.append(f"未提供估值快照且默认文件缺失（{path.name}），估值规则按缺数据不阻止处理")
            return {}, None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            warnings.append(f"默认估值快照读取失败：{exc}；估值规则按缺数据不阻止处理")
            return {}, None
        as_of = data.get("as_of") if isinstance(data, Mapping) else None
        return data if isinstance(data, dict) else {}, as_of
    if isinstance(valuation, Mapping):
        data = dict(valuation)
        # 兼容 evaluate_valuation 输出（indices 内含 has_data/state_label）
        as_of = data.get("as_of")
        return data, as_of
    warnings.append("valuation 不是对象，已按缺失估值处理")
    return {}, None


def _extract_indices(data: Mapping[str, Any]) -> dict[str, Any]:
    indices = data.get("indices")
    if isinstance(indices, Mapping):
        return dict(indices)
    # 容忍直接传入 code -> item 的映射
    if any(isinstance(k, str) and k in VALUATION_INDEX_BUCKET for k in data.keys()):
        return {str(k): v for k, v in data.items() if str(k) in VALUATION_INDEX_BUCKET}
    return {}


def _normalize_index_entry(code: str, raw: Any, vr: Mapping[str, Any]) -> dict[str, Any]:
    item = raw if isinstance(raw, Mapping) else {}
    percentile = _safe_float(item.get("percentile"))
    if percentile is not None and not (0.0 <= percentile <= 1.0):
        percentile = None
    status = str(item.get("status") or item.get("raw_status") or ("ok" if percentile is not None else "pending_data"))
    raw_state = item.get("state_label") or item.get("state") or ""
    state_text = str(raw_state)
    if state_text.lower() in ("high",):
        state_text = "高估"
    elif state_text.lower() in ("low",):
        state_text = "低估"
    elif state_text.lower() in ("neutral", "mid"):
        state_text = "中性"
    kind = str(item.get("kind") or "")
    bucket = vr["index_bucket_map"].get(code)
    not_applicable = (
        status == "not_applicable"
        or kind in ("gold", "bond", "cash", "money")
        or (bucket in vr["not_applicable_buckets"] and percentile is None)
    )
    has_data_raw = item.get("has_data")
    has_data = (
        percentile is not None
        and status not in ("pending_data", "not_applicable", "missing")
        and has_data_raw is not False
        and not not_applicable
    )
    included = item.get("included_in_mean_reversion")
    if included is None:
        if kind == "us" or code in ("NDX", "SP500"):
            included = False if not vr.get("us_mean_reversion") else True
        elif not_applicable or status == "not_applicable":
            included = False
        else:
            included = True
    else:
        included = bool(included)
    low = has_data and (
        (percentile is not None and percentile <= float(vr["low_percentile"]))
        or (vr.get("respect_snapshot_state") and state_text == "低估")
    )
    high = has_data and (
        (percentile is not None and percentile >= float(vr["high_percentile"]))
        or (vr.get("respect_snapshot_state") and state_text == "高估")
    )
    return {
        "code": code,
        "name": str(item.get("name") or code),
        "kind": kind,
        "percentile": percentile,
        "pe": item.get("pe"),
        "pb": item.get("pb"),
        "status": status,
        "state": state_text or ("待数据" if not has_data else "中性"),
        "has_data": has_data,
        "not_applicable": not_applicable,
        "included_in_mean_reversion": included,
        "low": bool(low and included),
        "high": bool(high),
        "bucket": bucket,
        "note": str(item.get("note") or ""),
        "as_of": item.get("as_of"),
    }


def _evaluate_bucket_valuations(
    valuation_data: Mapping[str, Any],
    rules: Mapping[str, Any],
    buckets: Sequence[str],
    warnings: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    vr = rules["valuation_rules"]
    indices_raw = _extract_indices(valuation_data)
    indices: dict[str, dict[str, Any]] = {}
    for code, raw in indices_raw.items():
        code_s = str(code)
        if code_s in vr["index_bucket_map"]:
            indices[code_s] = _normalize_index_entry(code_s, raw, vr)
    by_bucket: dict[str, dict[str, Any]] = {}
    missing_warned = False
    for bucket in buckets:
        related = [info for info in indices.values() if info.get("bucket") == bucket]
        # 也兼容 index_bucket_map 指向的桶
        for info in indices.values():
            if info.get("bucket") == bucket and info not in related:
                related.append(info)
        risk_only = bucket in vr["warn_only_buckets"]
        is_na_bucket = bucket in vr["not_applicable_buckets"]
        active = [info for info in related if info["has_data"] and info["included_in_mean_reversion"]]
        has_data_all = [info for info in related if info["has_data"]]
        highs = [info for info in active if info["high"]]
        lows = [info for info in active if info["low"]]
        any_high_all = [info for info in related if info["has_data"] and info["high"]]
        pending = [info for info in related if not info["has_data"] and not info["not_applicable"]]
        if (related and all(info["not_applicable"] for info in related)) or (is_na_bucket and not has_data_all):
            state = "not_applicable"
        elif highs:
            state = "high"
        elif lows:
            state = "low"
        elif has_data_all:
            state = "high" if (risk_only and any_high_all) else "neutral"
        elif pending:
            state = "pending_data"
        elif is_na_bucket:
            state = "not_applicable"
        else:
            state = "missing" if not related else "pending_data"
        blocked_buy = bool(
            vr["enabled"]
            and state == "high"
            and bucket in vr["block_high_buckets"]
            and not risk_only
            and vr.get("high_action", "block_buy") == "block_buy"
        )
        if risk_only and any_high_all and vr["enabled"]:
            pcts = "、".join(
                f"{i['code']} {_pct(i['percentile'])}" for i in any_high_all if i["percentile"] is not None
            )
            warnings.append(
                f"美股 {bucket} 仅风险提示：{pcts or '估值偏高'}；不纳入机械估值均值回归，不因估值分位阻止买入。"
            )
        if pending and vr["enabled"]:
            codes = "、".join(i["code"] for i in pending)
            warnings.append(f"估值数据待获取/不完整：{bucket}（{codes}），按未触发处理，不编造分位。")
        if state == "missing" and vr["enabled"]:
            if not missing_warned:
                warnings.append("估值快照缺少部分/全部指数或字段，相关桶按缺数据不阻止买入处理（不编造估值）。")
                missing_warned = True
        if bucket == "黄金" or is_na_bucket:
            note = "不适用 PE/PB 分位（N/A）"
        elif risk_only:
            note = "美股不纳入机械估值均值回归，仅风险提示"
        elif state == "pending_data":
            note = "待分位数据（pending_data），不参与触发"
        else:
            note = ""
        detail_indices = []
        for info in related:
            detail_indices.append(
                {
                    "code": info["code"],
                    "name": info["name"],
                    "percentile": info["percentile"],
                    "pe": info["pe"],
                    "pb": info["pb"],
                    "status": info["status"],
                    "state": info["state"],
                    "has_data": info["has_data"],
                    "not_applicable": info["not_applicable"],
                    "included_in_mean_reversion": info["included_in_mean_reversion"],
                    "low": info["low"],
                    "high": info["high"],
                }
            )
        percentiles = [i["percentile"] for i in related if i["percentile"] is not None and i["has_data"]]
        by_bucket[bucket] = {
            "state": state,
            "blocked_buy": blocked_buy,
            "risk_only": risk_only,
            "indices": detail_indices,
            "percentiles": percentiles,
            "max_percentile": max(percentiles) if percentiles else None,
            "min_percentile": min(percentiles) if percentiles else None,
            "note": note,
            "thresholds": {
                "low_percentile": float(vr["low_percentile"]),
                "high_percentile": float(vr["high_percentile"]),
            },
        }
    return indices, by_bucket


# ---------------------------------------------------------------------------
# 规则口径辅助
# ---------------------------------------------------------------------------


def _band_triggered(
    deviation: float,
    target_weight: float,
    bands: Mapping[str, Any],
) -> tuple[bool, dict[str, Any]]:
    abs_dev = abs(deviation)
    abs_thr = float(bands.get("absolute", 0.05))
    rel_thr = float(bands.get("relative", 0.25))
    mode = str(bands.get("mode") or "either")
    rel_dev: float | None = (abs_dev / target_weight) if target_weight > 1e-12 else None
    abs_hit = abs_dev >= abs_thr - 1e-12
    rel_hit = (rel_dev is not None and rel_dev >= rel_thr - 1e-12)
    if target_weight <= 1e-12:
        # 目标为 0 时相对阈值无定义，仅按绝对阈值
        hit = abs_hit if mode in ("either", "both", "absolute", "relative") else False
    elif mode == "absolute":
        hit = abs_hit
    elif mode == "relative":
        hit = rel_hit
    elif mode == "both":
        hit = abs_hit and rel_hit
    else:
        hit = abs_hit or rel_hit
    return bool(hit), {
        "mode": mode,
        "absolute": abs_thr,
        "relative": rel_thr,
        "abs_deviation": abs_dev,
        "rel_deviation": rel_dev,
        "abs_hit": abs_hit,
        "rel_hit": rel_hit,
    }


def _min_trade_ok(amount_cents: int, total_cents: int, rules: Mapping[str, Any]) -> tuple[bool, int, str]:
    min_amount_cents = _to_cents(rules.get("min_trade_amount", 200.0))
    min_weight = float(rules.get("min_trade_weight", 0.005))
    ok_amount = amount_cents >= min_amount_cents
    weight = (amount_cents / total_cents) if total_cents > 0 else 0.0
    ok_weight = weight >= min_weight - 1e-12
    detail = (
        f"金额 {_cents_to_money(amount_cents):,.2f} 元 {'≥' if ok_amount else '<'} {_cents_to_money(min_amount_cents):,.2f} 元，"
        f"占组合 {_pct(weight, 2)} {'≥' if ok_weight else '<'} {_pct(min_weight, 1)}"
    )
    return bool(ok_amount and ok_weight), min_amount_cents, detail


def _action_label(action: str) -> str:
    return {"buy": "买入", "sell": "卖出", "hold": "不动", "blocked": "估值阻止"}.get(action, action)


# ---------------------------------------------------------------------------
# 核心评估
# ---------------------------------------------------------------------------


def evaluate_rebalance_rules(
    evaluation: Mapping[str, Any] | None,
    rules: Mapping[str, Any] | str | Path | None = None,
    valuation: Mapping[str, Any] | None = None,
    new_cash: float = 0.0,
    last_rebalance_date: Any = None,
    today: Any = None,
) -> dict[str, Any]:
    """根据 holdings.evaluate_holdings 的结果应用再平衡规则并返回结构化动作。"""
    norm_rules, rule_warnings = _normalize_rules(rules)
    warnings: list[str] = list(rule_warnings)
    vr = norm_rules["valuation_rules"]
    bands = norm_rules["bands"]
    cash_policy = norm_rules["new_cash_policy"]
    turnover_cfg = norm_rules["turnover_cap"]
    cooldown_cfg = norm_rules["cooldown"]

    # 日期
    if today is None:
        today_date = _dt.date.today()
    else:
        today_date = _parse_date(today, "today", warnings)
        if today_date is None:
            today_date = _dt.date.today()
    today_iso = today_date.isoformat()
    last_date = _parse_date(last_rebalance_date, "last_rebalance_date", warnings)
    cooldown_active = False
    days_since_last: int | None = None
    cooldown_days_remaining = 0
    if cooldown_cfg["enabled"] and last_date is not None:
        days_since_last = (today_date - last_date).days
        if days_since_last < 0:
            warnings.append(f"last_rebalance_date={last_date.isoformat()} 晚于 today={today_iso}，已忽略冷却期")
            days_since_last = None
        elif days_since_last < int(cooldown_cfg["days"]):
            cooldown_active = True
            cooldown_days_remaining = int(cooldown_cfg["days"]) - days_since_last

    # 估值
    valuation_data, valuation_as_of = _load_valuation_tolerant(valuation, warnings)

    # 输入 evaluation 解析
    eval_warnings: list[str] = []
    if not isinstance(evaluation, Mapping):
        warnings.append("evaluation 不是对象（应传入 holdings.evaluate_holdings 的结果），按空持仓处理")
        eval_map: Mapping[str, Any] = {}
    else:
        eval_map = evaluation
        raw_warns = eval_map.get("warnings")
        if isinstance(raw_warns, list):
            eval_warnings.extend(str(w) for w in raw_warns)
    warnings.extend(eval_warnings)

    model_meta: dict[str, Any] = {}
    raw_model = eval_map.get("model")
    if isinstance(raw_model, Mapping):
        model_meta = {
            "id": str(raw_model.get("id") or raw_model.get("model_id") or ""),
            "name": str(raw_model.get("name") or ""),
            "risk": str(raw_model.get("risk") or raw_model.get("risk_level") or ""),
            "target": raw_model.get("target"),
            "conditions": list(raw_model.get("conditions") or []),
        }
        if isinstance(raw_model.get("targets"), Mapping):
            model_meta["targets"] = dict(raw_model["targets"])

    summary_in = eval_map.get("summary") if isinstance(eval_map.get("summary"), Mapping) else {}
    positions_raw = eval_map.get("positions") if isinstance(eval_map.get("positions"), list) else []
    positions: list[dict[str, Any]] = []
    for p in positions_raw:
        if isinstance(p, Mapping):
            positions.append(dict(p))

    raw_buckets_list = eval_map.get("buckets") if isinstance(eval_map.get("buckets"), list) else []
    buckets_data: list[dict[str, Any]] = []
    seen_buckets: set[str] = set()
    for idx, raw in enumerate(raw_buckets_list):
        if not isinstance(raw, Mapping):
            warnings.append(f"evaluation.buckets[{idx}] 不是对象，已跳过")
            continue
        bucket = str(raw.get("bucket") or raw.get("name") or "").strip() or f"未命名桶{idx + 1}"
        if bucket in seen_buckets:
            warnings.append(f"evaluation.buckets 中桶名重复：{bucket}，已跳过重复项")
            continue
        seen_buckets.add(bucket)
        current_value = _safe_float(raw.get("current_value"))
        current_weight_raw = _safe_float(raw.get("current_weight"))
        target_weight = _safe_float(raw.get("target_weight"), 0.0) or 0.0
        if current_value is None or current_value < 0:
            if current_weight_raw is not None and current_weight_raw >= 0:
                # 稍后用总市值反推
                current_value = None
            else:
                current_value = 0.0
        target_weight = max(0.0, min(1.0, float(target_weight)))
        buckets_data.append(
            {
                "bucket": bucket,
                "current_value": current_value,
                "current_weight_raw": current_weight_raw,
                "target_weight": target_weight,
                "held_codes": [str(c) for c in (raw.get("held_codes") or []) if str(c).strip()],
                "fund_hint": str(raw.get("fund_hint") or ""),
                "risk_note": str(raw.get("risk_note") or ""),
            }
        )

    # 总市值：优先桶 current_value 合计；否则回退 summary/positions
    total_value_from_buckets = sum(float(b["current_value"] or 0.0) for b in buckets_data)
    total_market_value = _safe_float(summary_in.get("total_market_value"))
    total_summary = _safe_float(summary_in.get("total_value"))
    added_cash_in_eval = _safe_float(summary_in.get("added_cash"), 0.0) or 0.0
    if added_cash_in_eval > 0.005:
        warnings.append("evaluation.summary.added_cash > 0：本引擎按现有持仓市值重新计算，请避免与 new_cash 重复计入")
    if total_value_from_buckets > 0:
        total_value = total_value_from_buckets
        if total_market_value is not None and abs(total_market_value - total_value) > 0.05:
            warnings.append(
                f"桶市值合计 {total_value:,.2f} 与 summary.total_market_value {total_market_value:,.2f} 不一致，以桶合计为准"
            )
    elif total_market_value is not None and total_market_value > 0:
        total_value = total_market_value
    elif total_summary is not None and total_summary - added_cash_in_eval > 0:
        total_value = max(0.0, total_summary - added_cash_in_eval)
    else:
        total_value = sum(
            max(0.0, _safe_float(p.get("market_value"), 0.0) or 0.0) for p in positions
        )

    # 反推缺失 current_value 与 held_codes（无 held_codes 时从 positions 按代码映射补齐）
    code_bucket_map: dict[str, str] = {}
    try:
        from .holdings import CODE_BUCKET as _HOLDINGS_CODE_BUCKET

        code_bucket_map = dict(_HOLDINGS_CODE_BUCKET)
    except Exception:  # noqa: BLE001
        code_bucket_map = {}
    for b in buckets_data:
        if b["current_value"] is None:
            cw = b.get("current_weight_raw")
            b["current_value"] = max(0.0, (float(cw) if cw is not None else 0.0) * total_value)
        if not b["held_codes"] and positions:
            derived: list[str] = []
            for p in positions:
                code = str(p.get("code") or "").strip()
                if not code:
                    continue
                pbucket = str(p.get("bucket") or "").strip()
                mapped_bucket = pbucket or code_bucket_map.get(code, "")
                if mapped_bucket == b["bucket"] and code not in derived:
                    derived.append(code)
            b["held_codes"] = derived

    if total_value <= 0.0000001:
        warnings.append("组合当前总市值为 0 或没有有效持仓：仅返回空动作/提示，不生成交易")

    # new_cash 规范化
    new_cash_val = _safe_float(new_cash, 0.0)
    if new_cash_val is None:
        warnings.append(f"new_cash={new_cash!r} 非法，按 0 处理")
        new_cash_val = 0.0
    if new_cash_val < 0:
        warnings.append(f"new_cash={new_cash} 为负数，按 0 处理")
        new_cash_val = 0.0
    if new_cash_val > 0 and not cash_policy["enabled"]:
        warnings.append("new_cash_policy.enabled=false：忽略 new_cash，仅做标准再平衡")
        new_cash_val = 0.0
    new_cash_cents = _to_cents(new_cash_val)
    new_cash_val = _cents_to_money(new_cash_cents)
    mode = "cash" if new_cash_cents > 0 else ("rebalance" if total_value > 0 else "empty")

    bucket_names = [b["bucket"] for b in buckets_data]
    indices_info, bucket_val = _evaluate_bucket_valuations(valuation_data, norm_rules, bucket_names, warnings)
    # 如果 buckets 为空，也评估所有已知估值以给 HTML/诊断用
    if not bucket_names:
        _, bucket_val_all = _evaluate_bucket_valuations(valuation_data, norm_rules, list(VALUATION_INDEX_BUCKET.values()), [])
        bucket_val = bucket_val_all

    # 目标权重（支持低估条件仓加成）
    targets = [float(b["target_weight"]) for b in buckets_data]
    boost = float(vr.get("low_percentile_boost", 0.0))
    if vr["enabled"] and boost > 0 and total_value > 0:
        boosted = False
        for i, b in enumerate(buckets_data):
            vinfo = bucket_val.get(b["bucket"], {})
            if vinfo.get("state") == "low" and b["bucket"] in vr["conditional_buckets"]:
                old = targets[i]
                targets[i] = min(1.0, old + boost)
                delta = targets[i] - old
                if delta > 0:
                    boosted = True
                    # 优先从货币桶腾出权重，否则按比例缩减其他桶
                    cash_idx = next((j for j, x in enumerate(buckets_data) if x["bucket"] == "货币" and j != i), None)
                    if cash_idx is not None and targets[cash_idx] >= delta - 1e-12:
                        targets[cash_idx] -= delta
                    else:
                        others = [j for j in range(len(targets)) if j != i and targets[j] > 0]
                        pool = sum(targets[j] for j in others)
                        if pool > 0:
                            for j in others:
                                targets[j] = max(0.0, targets[j] - delta * targets[j] / pool)
                        else:
                            targets[i] = old
        if boosted:
            s = sum(targets)
            if s > 0 and abs(s - 1.0) > 1e-6:
                targets = [t / s for t in targets]
            warnings.append(
                f"低估条件仓加成 low_percentile_boost={_pct(boost)} 已应用（条件桶低估值时临时提高目标权重）"
            )
    target_sum = sum(targets)
    if buckets_data and target_sum > 0 and abs(target_sum - 1.0) > 0.01:
        warnings.append(
            f"目标权重合计 {target_sum:.4f} 偏离 100%，按现有 rebalance.allocate_cents 口径归一化处理"
        )
    if buckets_data and target_sum <= 0:
        warnings.append("所有桶目标权重均为 0：不生成买入，超配持仓可能按目标 0 处理")

    # 基金单只权重 & 同桶多基金提示
    max_single_cap = float(norm_rules.get("max_single_fund_weight", 0.35))
    if positions and total_value > 0:
        for p in positions:
            code = str(p.get("code") or "")
            cw = _safe_float(p.get("current_weight"))
            if cw is None:
                mv = _safe_float(p.get("market_value"), 0.0) or 0.0
                cw = mv / total_value if total_value > 0 else 0.0
            if cw > max_single_cap + 1e-9:
                warnings.append(
                    f"单只基金 {code or '?'} 当前权重 {_pct(cw)} 超过单只上限 {_pct(max_single_cap)}（仅分散提示，不强制卖出）"
                )
    if norm_rules["diversification"].get("warn_multiple_funds_same_bucket", True):
        for b in buckets_data:
            codes = b["held_codes"]
            if len(codes) > 1:
                same = DIFFERENT_BUCKET_FUNDS.get(b["bucket"], ())
                overlap = [c for c in codes if c in same]
                warnings.append(
                    f"桶「{b['bucket']}」持有多只基金（{'、'.join(codes)}），可能存在同指数重复/重叠暴露；"
                    f"建议按费率/跟踪误差去重（仅提示）"
                    + (f"；同指数候选：{'、'.join(overlap)}" if overlap else "")
                )
    unknown_buckets = [b["bucket"] for b in buckets_data if b["bucket"] not in KNOWN_BUCKETS]
    if unknown_buckets:
        warnings.append(f"出现未知资产桶：{'、'.join(unknown_buckets)}（估值 N/A，按目标权重与绝对带宽规则处理）")

    # 精度（分）
    total_cents = _to_cents(total_value)
    current_cents_list = [_to_cents(b["current_value"]) for b in buckets_data]
    # 若反推/舍入导致微小不一致，以 current 列表合计为准
    if current_cents_list:
        total_cents = sum(current_cents_list)
        total_value = _cents_to_money(total_cents)

    target_cents_list: list[int] = [0] * len(buckets_data)
    if total_cents > 0 and targets:
        if sum(targets) > 0:
            target_cents_list = allocate_cents(total_cents, targets)
        else:
            target_cents_list = [0] * len(buckets_data)

    # 全局检查说明
    checks_global: list[str] = [
        f"bands: mode={bands['mode']}, 绝对阈值 {_pct(bands['absolute'])} / 相对阈值 {_pct(bands['relative'])}（目标为 0 时只用绝对阈值）",
        f"min_trade: 单笔 >= {float(norm_rules['min_trade_amount']):,.2f} 元 且 >= 组合市值 {_pct(norm_rules['min_trade_weight'], 2)}",
        (
            "valuation: "
            + (
                f"启用；低估<={_pct(vr['low_percentile'])}，高估>={_pct(vr['high_percentile'])}；高估阻止买入桶={','.join(vr['block_high_buckets'])}；"
                f"美股仅提示={','.join(vr['warn_only_buckets'])}；不适用={','.join(vr['not_applicable_buckets'])}"
                if vr["enabled"]
                else "禁用"
            )
        ),
        (
            "turnover_cap: "
            f"max_turnover_rate={_pct(turnover_cfg.get('max_turnover_rate')) if turnover_cfg.get('max_turnover_rate') is not None else '不限'}, "
            f"max_trade_amount={turnover_cfg.get('max_trade_amount') if turnover_cfg.get('max_trade_amount') is not None else '不限'}（买入+卖出合计）"
        ),
        (
            "cooldown: "
            + (
                f"启用 {cooldown_cfg['days']} 天，极端偏离阈值 {_pct(cooldown_cfg['extreme_deviation'])}，"
                f"新增现金{'允许' if cooldown_cfg['allow_new_cash'] else '不允许'}；"
                + (
                    f"当前冷却中（距上次 {days_since_last} 天，剩 {cooldown_days_remaining} 天）"
                    if cooldown_active
                    else ("未在冷却期" if last_date is not None else "未提供上次再平衡日期")
                )
                if cooldown_cfg["enabled"]
                else "禁用"
            )
        ),
        (
            "new_cash_policy: "
            f"mode={cash_policy['allocation_method']}, reserve_ratio={_pct(cash_policy['reserve_ratio'])}, "
            f"apply_min_trade={cash_policy['apply_min_trade']}, 只买不卖"
        ),
        "conservation: 标准再平衡买卖金额精确守恒；新增现金模式卖出为 0 且买入 <= 新增现金",
    ]

    # 动作候选结构
    actions_internal: list[dict[str, Any]] = []
    for i, b in enumerate(buckets_data):
        bucket = b["bucket"]
        cur_c = current_cents_list[i]
        tgt_c = target_cents_list[i]
        cur_w = (cur_c / total_cents) if total_cents > 0 else 0.0
        tgt_w = targets[i]
        dev = cur_w - tgt_w
        vinfo = bucket_val.get(bucket, {"state": "missing", "blocked_buy": False, "indices": [], "note": "", "risk_only": False})
        actions_internal.append(
            {
                "index": i,
                "bucket": bucket,
                "current_cents": cur_c,
                "target_cents": tgt_c,
                "current_weight": cur_w,
                "target_weight": tgt_w,
                "deviation": dev,
                "raw_diff_cents": tgt_c - cur_c,
                "fund_hint": b["fund_hint"],
                "held_codes": b["held_codes"],
                "valuation": vinfo,
                "action": "hold",
                "amount_cents": 0,
                "side": None,
                "is_candidate": False,
                "blocked": False,
                "reason": "",
                "checks": [],
                "raw_candidate_cents": 0,
                "truncated_notes": [],
            }
        )

    # 将动作映射回 evaluation 的 bucket 顺序：actions_internal 与 buckets_data 对齐

    # 辅助：给单桶生成估值检查文本
    def _val_text(vinfo: Mapping[str, Any]) -> str:
        state = vinfo.get("state", "missing")
        state_cn = {
            "high": "高估",
            "low": "低估",
            "neutral": "中性",
            "pending_data": "待数据",
            "not_applicable": "不适用(N/A)",
            "missing": "缺估值",
        }.get(state, state)
        parts: list[str] = []
        for idx in vinfo.get("indices") or []:
            pct_txt = _pct(idx.get("percentile"))
            tag = idx.get("state") or ""
            inc = "" if idx.get("included_in_mean_reversion", True) else "，仅风险提示/不纳入均值回归"
            if idx.get("not_applicable"):
                parts.append(f"{idx.get('code')} N/A")
            else:
                parts.append(f"{idx.get('code')} {pct_txt} {tag}{inc}".strip())
        return f"{state_cn}" + (f"（{'；'.join(parts)}）" if parts else "")

    # 新增现金模式
    if mode == "cash":
        reserve_ratio = float(cash_policy["reserve_ratio"])
        reserve_cents = int(round(new_cash_cents * reserve_ratio))
        budget_cents = new_cash_cents - reserve_cents
        if budget_cents < 0:
            budget_cents = 0
        total_after_cents = total_cents + budget_cents
        target_after = (
            allocate_cents(total_after_cents, targets)
            if total_after_cents > 0 and sum(targets) > 0
            else [0] * len(buckets_data)
        )
        eligible_indices: list[int] = []
        deficits: dict[int, int] = {}
        for i, item in enumerate(actions_internal):
            item["checks"].append(f"new_cash: 新增现金 {new_cash_val:,.2f} 元，保留比例 {_pct(reserve_ratio)}，可投 {_cents_to_money(budget_cents):,.2f} 元；只买不卖")
            if cooldown_active:
                if cooldown_cfg["allow_new_cash"]:
                    item["checks"].append(f"cooldown: 冷却期（剩 {cooldown_days_remaining} 天）内新增现金买入允许")
                else:
                    item["checks"].append(f"cooldown: 冷却期（剩 {cooldown_days_remaining} 天）且不允许新增现金买入 → 暂停")
                    item["reason"] = f"冷却期内且 allow_new_cash=false，暂缓新增现金买入（距下次可再平衡约 {cooldown_days_remaining} 天）"
                    continue
            deficit_c = max(0, target_after[i] - item["current_cents"])
            item["deficit_cents"] = deficit_c
            vinfo = item["valuation"]
            item["checks"].append(f"valuation: {item['bucket']} {_val_text(vinfo)}")
            can_buy_here = (
                deficit_c > 0
                and total_after_cents > 0
                and item["target_weight"] > 0
                and budget_cents > 0
            )
            if can_buy_here and vinfo.get("blocked_buy"):
                item["action"] = "blocked"
                item["blocked"] = True
                item["amount_cents"] = 0
                item["reason"] = (
                    f"估值高估（{_val_text(vinfo)}）→ 暂停买入/禁止追高；现金不投入该桶，留待再平衡减仓或估值回归"
                )
                item["checks"].append("valuation_rule: 高估 A 股桶禁止追高 → 买入 blocked")
                continue
            if deficit_c > 0 and budget_cents > 0:
                if item["target_weight"] <= 0:
                    item["checks"].append("valuation/target: 目标权重为 0 → 不买入")
                else:
                    eligible_indices.append(i)
                    deficits[i] = deficit_c
            else:
                if item["raw_diff_cents"] < 0:
                    item["reason"] = "新增现金模式只买不卖：超配部分不卖出"
                elif deficit_c <= 0:
                    item["reason"] = "按总市值+新增现金口径已无正缺口，不买入"
                elif budget_cents <= 0:
                    item["reason"] = "新增现金全部按保留比例留存，不买入"
                item["checks"].append("new_cash: 无正缺口/可投预算为 0")

        buy_alloc: dict[int, int] = {i: 0 for i in range(len(actions_internal))}
        if eligible_indices and budget_cents > 0:
            total_deficit = sum(deficits[i] for i in eligible_indices)
            invest_target = min(budget_cents, total_deficit)
            method = cash_policy["allocation_method"]
            allocations: dict[int, int] = {i: 0 for i in eligible_indices}
            min_amount_c = _to_cents(norm_rules["min_trade_amount"])
            min_weight = float(norm_rules["min_trade_weight"])
            eff_min_c = max(
                min_amount_c,
                int(math.ceil(min_weight * total_cents - 1e-9)) if total_cents > 0 else min_amount_c,
            )
            apply_min = bool(cash_policy.get("apply_min_trade", True))
            if method == "lowest_underweight_first":
                ordered = sorted(eligible_indices, key=lambda idx: (actions_internal[idx]["deviation"], idx))
                remaining = invest_target
                for idx in ordered:
                    if remaining <= 0:
                        break
                    take = min(deficits[idx], remaining)
                    if apply_min and take < eff_min_c:
                        if remaining < eff_min_c:
                            break
                        continue
                    allocations[idx] = take
                    remaining -= take
            else:
                active = [
                    i for i in eligible_indices
                    if (not apply_min) or deficits[i] >= eff_min_c
                ]
                guard = 0
                while active and guard <= len(eligible_indices) + 1:
                    guard += 1
                    cap_budget = min(budget_cents, sum(deficits[i] for i in active))
                    if cap_budget <= 0:
                        break
                    cents = allocate_cents(cap_budget, [float(deficits[i]) for i in active])
                    trial = {i: min(amt, deficits[i]) for i, amt in zip(active, cents)}
                    if not apply_min:
                        allocations = {i: 0 for i in eligible_indices}
                        allocations.update(trial)
                        break
                    bad = [i for i, amt in trial.items() if 0 < amt < eff_min_c]
                    if not bad:
                        allocations = {i: 0 for i in eligible_indices}
                        allocations.update(trial)
                        break
                    active = [i for i in active if i not in bad]
                if not active:
                    allocations = {i: 0 for i in eligible_indices}
            for i, amt in allocations.items():
                buy_alloc[i] = amt
            removed_total = max(0, budget_cents - min(invest_target, sum(buy_alloc.values())))
        else:
            removed_total = 0

        # 换手上限（新增现金模式只有买入）
        buy_total_cents = sum(buy_alloc.values())
        turnover_capped = False
        cap_parts: list[str] = []
        max_cap: int | None = None
        mt = turnover_cfg.get("max_turnover_rate")
        if mt is not None:
            cap = int(math.floor(float(mt) * total_cents))
            cap_parts.append(f"max_turnover_rate={_pct(mt)} → 交易额上限 {_cents_to_money(cap):,.2f} 元")
            max_cap = cap if max_cap is None else min(max_cap, cap)
        ma = turnover_cfg.get("max_trade_amount")
        if ma is not None:
            cap = _to_cents(ma)
            cap_parts.append(f"max_trade_amount={float(ma):,.2f} 元")
            max_cap = cap if max_cap is None else min(max_cap, cap)
        if max_cap is not None and buy_total_cents > max_cap:
            old_total = buy_total_cents
            weights = [float(buy_alloc[i]) for i in eligible_indices if buy_alloc[i] > 0]
            active = [i for i in eligible_indices if buy_alloc[i] > 0]
            if active and max_cap > 0:
                cents = allocate_cents(max_cap, weights)
                new_alloc = {i: 0 for i in eligible_indices}
                for idx, amt in zip(active, cents):
                    new_alloc[idx] = amt
                # 过滤低于最小额的被打散小单
                if cash_policy.get("apply_min_trade", True):
                    for idx in active:
                        if new_alloc[idx] > 0 and not _min_trade_ok(new_alloc[idx], total_cents, norm_rules)[0]:
                            new_alloc[idx] = 0
                buy_alloc = new_alloc
            else:
                buy_alloc = {i: 0 for i in eligible_indices}
            buy_total_cents = sum(buy_alloc.values())
            turnover_capped = True
            warnings.append(
                f"新增现金买入 {_cents_to_money(old_total):,.2f} 元超过单次换手/交易额上限，已按比例缩减至 {_cents_to_money(buy_total_cents):,.2f} 元（{'; '.join(cap_parts)}）"
            )

        # 写入动作
        for i, item in enumerate(actions_internal):
            if item["action"] == "blocked":
                continue
            amt = buy_alloc.get(i, 0)
            if amt > 0:
                item["action"] = "buy"
                item["side"] = "buy"
                item["amount_cents"] = amt
                item["is_candidate"] = True
                dev_pct = _pct(item["deviation"])
                item["reason"] = (
                    f"新增现金按缺口比例{'/优先最低配' if cash_policy['allocation_method'] == 'lowest_underweight_first' else ''}买入约 {_cents_to_money(amt):,.2f} 元"
                    f"（当前 {_pct(item['current_weight'])} / 目标 {_pct(item['target_weight'])}，偏离 {dev_pct}）"
                )
                item["checks"].append(
                    f"min_trade: 买入 {_cents_to_money(amt):,.2f} 元，{_min_trade_ok(amt, total_cents, norm_rules)[2]}"
                )
                if item["valuation"].get("state") == "low":
                    item["checks"].append("valuation_rule: 低估桶允许买入/条件仓（low<=阈值）")
                if item["valuation"].get("risk_only"):
                    item["checks"].append("valuation_rule: 美股仅风险提示，不阻止买入")
                if item["valuation"].get("blocked_buy"):
                    # blocked bucket shouldn't reach here
                    item["action"] = "blocked"
                    item["amount_cents"] = 0
                    item["side"] = None
            else:
                if item["action"] != "blocked":
                    item["action"] = "hold"
                    item["amount_cents"] = 0
                    item["side"] = None
                    if not item["reason"]:
                        item["reason"] = "新增现金分配后未达到最小交易额或正缺口为 0 → 不动"
                    if item["valuation"].get("blocked_buy"):
                        item["checks"].append("valuation_rule: 高估桶不追高（当前无需/无法买入）")
                    if removed_total > 0 and i in eligible_indices:
                        item["checks"].append(f"min_trade: 分配额低于最小交易额已跳过，剩余现金留存（累计跳过 {_cents_to_money(removed_total):,.2f} 元）")
            if turnover_capped and item["action"] == "buy":
                item["checks"].append(
                    f"turnover_cap: 超过上限已按比例缩减（{'; '.join(cap_parts)}）"
                )
                item["truncated_notes"].append("受换手上限缩减")

        buy_total_cents = sum(it["amount_cents"] for it in actions_internal if it["action"] == "buy")
        sell_total_cents = 0
        blocked_names = [it["bucket"] for it in actions_internal if it["action"] == "blocked"]
        cash_left_cents = new_cash_cents - buy_total_cents
        if cash_left_cents < 0:
            cash_left_cents = 0
        cash_used_cents = buy_total_cents
        cooldown_info = {
            "active": cooldown_active,
            "days_since_last": days_since_last,
            "days_remaining": cooldown_days_remaining,
        }
    else:
        # 标准再平衡（new_cash=0）或空持仓
        cooldown_info = {
            "active": cooldown_active,
            "days_since_last": days_since_last,
            "days_remaining": cooldown_days_remaining,
        }
        blocked_names = []
        turnover_capped = False
        cap_parts = []
        for i, item in enumerate(actions_internal):
            item["checks"].append(f"valuation: {item['bucket']} {_val_text(item['valuation'])}")
            if total_cents <= 0:
                item["action"] = "hold"
                item["reason"] = "组合总市值为 0，无可再平衡金额"
                item["checks"].append("empty: total_value=0 → 不交易")
                continue
            diff_c = item["raw_diff_cents"]
            if diff_c == 0:
                item["action"] = "hold"
                item["reason"] = f"当前权重 {_pct(item['current_weight'])} 已贴合目标 {_pct(item['target_weight'])} → 不动"
                item["checks"].append("deviation: 0，无需交易")
                continue
            side = "buy" if diff_c > 0 else "sell"
            abs_diff = abs(diff_c)
            dev = item["deviation"]
            hit, band_detail = _band_triggered(dev, item["target_weight"], bands)
            band_txt = (
                f"带宽规则{bands['mode']}: 绝对偏离 {_pct(band_detail['abs_deviation'], 2)} "
                f"{'≥' if band_detail['abs_hit'] else '<'} {_pct(band_detail['absolute'])}；"
                f"相对偏离 {_pct(band_detail['rel_deviation']) if band_detail['rel_deviation'] is not None else 'N/A'} "
                f"{'≥' if band_detail['rel_hit'] else '<'} {_pct(band_detail['relative'])} → "
                f"{'命中' if hit else '未命中'}"
            )
            item["checks"].append(band_txt)
            if not hit:
                item["action"] = "hold"
                item["reason"] = (
                    f"偏离 {_pct(dev)} 未触发带宽规则（绝对 {_pct(band_detail['abs_deviation'], 2)} < {_pct(band_detail['absolute'])} 且"
                    f"相对 {_pct(band_detail['rel_deviation']) if band_detail['rel_deviation'] is not None else 'N/A'} 未超阈值）→ 不动"
                )
                continue
            ok_min, _, min_detail = _min_trade_ok(abs_diff, total_cents, norm_rules)
            item["checks"].append(f"min_trade: {min_detail} → {'通过' if ok_min else '未通过'}")
            if not ok_min:
                item["action"] = "hold"
                item["reason"] = (
                    f"命中带宽但金额 {_cents_to_money(abs_diff):,.2f} 元/权重 {_pct(abs_diff / total_cents, 2)} 低于最小交易门槛 → 不动"
                )
                continue
            # 冷却期
            if cooldown_active:
                extreme_dev = abs(dev) >= float(cooldown_cfg["extreme_deviation"]) - 1e-12
                vstate = item["valuation"].get("state")
                extreme_val = vstate in ("low", "high") and not item["valuation"].get("risk_only", False)
                cd_ok = extreme_dev or extreme_val
                item["checks"].append(
                    f"cooldown: 距上次 {days_since_last} 天 < {cooldown_cfg['days']} 天（剩 {cooldown_days_remaining} 天）；"
                    f"极端偏离 {_pct(abs(dev), 2)} {'≥' if extreme_dev else '<'} {_pct(cooldown_cfg['extreme_deviation'])}，"
                    f"极端估值触发={'是' if extreme_val else '否'} → {'允许' if cd_ok else '冷却中不动'}"
                )
                if not cd_ok:
                    item["action"] = "hold"
                    item["reason"] = (
                        f"冷却期内（距上次再平衡 {days_since_last} 天 < {cooldown_cfg['days']} 天）且非极端偏离/估值 → 本次不动"
                    )
                    continue
            # 估值规则
            if side == "buy" and item["valuation"].get("blocked_buy"):
                item["action"] = "blocked"
                item["blocked"] = True
                item["reason"] = (
                    f"低配但估值高估（{_val_text(item['valuation'])}）→ 禁止追高，买入 blocked；可等待估值回归或仅再平衡减仓"
                )
                item["checks"].append("valuation_rule: 高估 A 股桶暂停买入/不追高 → blocked")
                blocked_names.append(item["bucket"])
                continue
            if side == "sell" and item["valuation"].get("state") == "high":
                item["checks"].append("valuation_rule: 高估桶允许再平衡减仓（不追高，仅降低超配）")
            if side == "buy" and item["valuation"].get("state") == "low":
                item["checks"].append("valuation_rule: 低估桶允许买入/条件仓（low<=阈值）")
            if side == "buy" and item["valuation"].get("risk_only"):
                item["checks"].append("valuation_rule: 美股仅风险提示，不阻止买入")
            item["action"] = side
            item["side"] = side
            item["raw_candidate_cents"] = abs_diff
            item["is_candidate"] = True
            item["reason"] = (
                ("低配" if side == "buy" else "超配")
                + f" {_pct(abs(dev))}（当前 {_pct(item['current_weight'])} / 目标 {_pct(item['target_weight'])}），"
                + f"按目标差额{'买入' if side == 'buy' else '卖出'}约 {_cents_to_money(abs_diff):,.2f} 元"
            )

        candidates = [it for it in actions_internal if it["is_candidate"]]
        buy_cands = [it for it in candidates if it["side"] == "buy"]
        sell_cands = [it for it in candidates if it["side"] == "sell"]
        buy_want = sum(it["raw_candidate_cents"] for it in buy_cands)
        sell_want = sum(it["raw_candidate_cents"] for it in sell_cands)
        matched = min(buy_want, sell_want)
        if candidates and matched == 0:
            warnings.append("命中带宽的买卖方向无法配对（买卖守恒），本次不执行交易")
            for it in candidates:
                it["action"] = "hold"
                it["side"] = None
                it["is_candidate"] = False
                it["amount_cents"] = 0
                it["reason"] = "命中带宽但无对手方资金（买卖守恒要求买入=卖出）→ 缩减为 0"
                it["checks"].append("conservation: 无对手盘，交易缩减为 0")
        elif matched > 0:
            if buy_want != matched or sell_want != matched:
                warnings.append(
                    f"部分桶未通过带宽/最小交易额/冷却/估值过滤，买卖原始需求不等（买 {_cents_to_money(buy_want):,.2f} / 卖 {_cents_to_money(sell_want):,.2f}），按守恒缩减至 {_cents_to_money(matched):,.2f} 元"
                )
            # 换手上限
            max_cap_total: int | None = None
            mt = turnover_cfg.get("max_turnover_rate")
            if mt is not None:
                cap = int(math.floor(float(mt) * total_cents))
                cap_parts.append(f"max_turnover_rate={_pct(mt)} → 买卖合计上限 {_cents_to_money(cap):,.2f} 元")
                max_cap_total = cap if max_cap_total is None else min(max_cap_total, cap)
            ma = turnover_cfg.get("max_trade_amount")
            if ma is not None:
                cap = _to_cents(ma)
                cap_parts.append(f"max_trade_amount={float(ma):,.2f} 元（买卖合计）")
                max_cap_total = cap if max_cap_total is None else min(max_cap_total, cap)
            cap_matched: int | None = None
            if max_cap_total is not None:
                cap_matched = max(0, max_cap_total // 2)
            if max_cap_total is not None and matched * 2 > max_cap_total:
                new_matched = max(0, max_cap_total // 2)
                if new_matched < matched:
                    warnings.append(
                        f"换手上限触发：原买卖合计 {_cents_to_money(matched * 2):,.2f} 元（换手率 {_pct((matched * 2) / total_cents)}）"
                        f"超过上限，按比例缩减买卖两侧至各 {_cents_to_money(new_matched):,.2f} 元（{'; '.join(cap_parts)}）"
                    )
                    matched = new_matched
                    turnover_capped = True

            # 按买卖两侧分别最大余数分配；如缩减后某笔低于最小额则剔除并按守恒重新配对
            def _allocate_side(side_items: list[dict[str, Any]], total_c: int) -> dict[int, int]:
                if not side_items:
                    return {}
                weights = [float(it["raw_candidate_cents"]) for it in side_items]
                cents = allocate_cents(total_c, weights)
                return {it["index"]: amt for it, amt in zip(side_items, cents)}

            active_buy = list(buy_cands)
            active_sell = list(sell_cands)
            final_alloc: dict[int, int] = {}
            loop_guard = 0
            while matched > 0 and active_buy and active_sell and loop_guard < len(candidates) + 3:
                loop_guard += 1
                b_alloc = _allocate_side(active_buy, matched)
                s_alloc = _allocate_side(active_sell, matched)
                bad_buy = [
                    it for it in active_buy
                    if b_alloc.get(it["index"], 0) > 0 and not _min_trade_ok(b_alloc[it["index"]], total_cents, norm_rules)[0]
                ]
                bad_sell = [
                    it for it in active_sell
                    if s_alloc.get(it["index"], 0) > 0 and not _min_trade_ok(s_alloc[it["index"]], total_cents, norm_rules)[0]
                ]
                if not bad_buy and not bad_sell:
                    final_alloc = {**b_alloc, **s_alloc}
                    break
                for it in bad_buy + bad_sell:
                    it["checks"].append("min_trade: 按换手/守恒缩减后低于最小交易额，已剔除并重新配对")
                    it["truncated_notes"].append("缩减后低于最小交易额")
                active_buy = [it for it in active_buy if it not in bad_buy]
                active_sell = [it for it in active_sell if it not in bad_sell]
                if not active_buy or not active_sell:
                    matched = 0
                    final_alloc = {}
                    break
                b_want = sum(it["raw_candidate_cents"] for it in active_buy)
                s_want = sum(it["raw_candidate_cents"] for it in active_sell)
                new_matched = min(b_want, s_want)
                if cap_matched is not None:
                    new_matched = min(new_matched, cap_matched)
                if new_matched <= 0:
                    matched = 0
                    final_alloc = {}
                    break
                matched = new_matched

            for it in candidates:
                amt = final_alloc.get(it["index"], 0)
                if amt > 0:
                    it["action"] = it["side"]
                    it["amount_cents"] = amt
                    if amt != it["raw_candidate_cents"]:
                        it["checks"].append(
                            f"scaling: 原始需求 {_cents_to_money(it['raw_candidate_cents']):,.2f} 元，"
                            f"按守恒/换手上限缩减为 {_cents_to_money(amt):,.2f} 元"
                        )
                        it["truncated_notes"].append(
                            "受换手上限缩减" if turnover_capped else "按买卖守恒缩减"
                        )
                        it["reason"] = it["reason"] + f"；缩减后执行约 {_cents_to_money(amt):,.2f} 元"
                else:
                    it["action"] = "hold"
                    it["side"] = None
                    it["amount_cents"] = 0
                    it["reason"] = it["reason"] + "；因守恒/换手上限/最小额缩减为 0 → 本次不动"
                    it["checks"].append("scaling: 缩减为 0，不执行")
        else:
            for it in candidates:
                it["action"] = "hold"
                it["side"] = None
                it["is_candidate"] = False
                it["amount_cents"] = 0

        buy_total_cents = sum(it["amount_cents"] for it in actions_internal if it["action"] == "buy")
        sell_total_cents = sum(it["amount_cents"] for it in actions_internal if it["action"] == "sell")
        # 最终守恒兜底（理论上应精确相等）
        if buy_total_cents != sell_total_cents:
            warnings.append(
                f"内部精度告警：买卖未完全守恒（买 {_cents_to_money(buy_total_cents):,.2f} / 卖 {_cents_to_money(sell_total_cents):,.2f}）"
            )
        blocked_names = [it["bucket"] for it in actions_internal if it["action"] == "blocked"]
        cash_left_cents = 0
        cash_reserved_cents = 0
        cash_used_cents = 0
        if turnover_capped and buy_total_cents > 0:
            for it in actions_internal:
                if it["action"] in ("buy", "sell") and "turnover_cap" not in " ".join(it["checks"]):
                    it["checks"].append(f"turnover_cap: 已按上限缩减（{'; '.join(cap_parts)}）")

    # 构建公开动作
    positions_by_code = {str(p.get("code")): p for p in positions if p.get("code")}
    actions_out: list[dict[str, Any]] = []
    for item in actions_internal:
        bucket = item["bucket"]
        vinfo = item["valuation"]
        # 估算份额（仅在可得净值时，标明为估算）
        estimated_shares = None
        est_code = None
        lot_note = ""
        held = item.get("held_codes") or []
        nav_code = None
        nav_val = None
        if held:
            for code in held:
                pos = positions_by_code.get(code)
                nav = _safe_float(pos.get("latest_nav")) if isinstance(pos, Mapping) else None
                if nav is not None and nav > 0:
                    nav_code, nav_val = code, nav
                    break
        if nav_code is None and item["action"] == "buy" and held:
            pos = positions_by_code.get(held[0])
            nav = _safe_float(pos.get("latest_nav")) if isinstance(pos, Mapping) else None
            if nav is not None and nav > 0:
                nav_code, nav_val = held[0], nav
        if item["amount_cents"] > 0 and nav_val and nav_val > 0:
            estimated_shares = round(_cents_to_money(item["amount_cents"]) / nav_val, 2)
            est_code = nav_code
            if nav_code and str(nav_code).endswith(".OF"):
                lot_note = "场外份额可小数；021550 赎回 <7 天 1.5%、>=7 天 0（真实费率见 profile）"
            else:
                lot_note = "场内 ETF 约 100 份/手，估算份额仅参考，需按整数手/实际佣金核对"
        elif item["action"] in ("buy", "sell"):
            lot_note = "缺少可用净值，无法估算份额；场外可小数，场内约 100 份/手"
        reason = item["reason"] or ("无需动作" if item["action"] == "hold" else "")
        if item["truncated_notes"] and item["action"] in ("buy", "sell"):
            reason = reason + "（已缩减：" + "、".join(dict.fromkeys(item["truncated_notes"])) + "）"
        checks = list(dict.fromkeys(item["checks"]))
        actions_out.append(
            {
                "bucket": bucket,
                "action": item["action"],
                "action_label": _action_label(item["action"]),
                "current_weight": round(item["current_weight"], 6),
                "target_weight": round(item["target_weight"], 6),
                "deviation": round(item["deviation"], 6),
                "deviation_pct_points": round(item["deviation"] * 100.0, 2),
                "current_value": _cents_to_money(item["current_cents"]),
                "target_value": _cents_to_money(item["target_cents"] if mode != "cash" else item["target_cents"]),
                "amount": _cents_to_money(item["amount_cents"]),
                "estimated_shares": estimated_shares,
                "estimated_fund_code": est_code,
                "lot_note": lot_note,
                "reason": reason,
                "checks": checks,
                "valuation": {
                    "state": vinfo.get("state", "missing"),
                    "blocked_buy": bool(vinfo.get("blocked_buy")),
                    "risk_only": bool(vinfo.get("risk_only")),
                    "note": vinfo.get("note", ""),
                    "percentiles": vinfo.get("percentiles", []),
                    "indices": vinfo.get("indices", []),
                    "text": _val_text(vinfo),
                },
                "fund_hint": item.get("fund_hint", ""),
            }
        )

    buy_total = _cents_to_money(buy_total_cents)
    sell_total = _cents_to_money(sell_total_cents)
    turnover_rate = ((buy_total_cents + sell_total_cents) / total_cents) if total_cents > 0 else 0.0
    # 现金模式下按总市值（不含 new_cash）计算，保持口径一致
    action_required = any(a["action"] in ("buy", "sell") and a["amount"] > 0 for a in actions_out)
    if mode == "empty" or total_cents <= 0:
        summary_reason = "空持仓或总市值为 0，未生成交易动作"
    elif action_required:
        pieces = [f"买入 {buy_total:,.2f} 元", f"卖出 {sell_total:,.2f} 元", f"换手率 {_pct(turnover_rate, 2)}"]
        if blocked_names:
            pieces.append(f"估值阻止：{'、'.join(blocked_names)}")
        if turnover_capped:
            pieces.append("已触发换手上限缩减")
        if cooldown_active:
            pieces.append("冷却期内：仅极端偏离/估值或新增现金允许")
        summary_reason = "命中规则：" + "，".join(pieces)
    elif blocked_names:
        summary_reason = f"无买入/卖出执行；高估估值规则阻止买入：{'、'.join(blocked_names)}"
    elif cooldown_active:
        summary_reason = f"冷却期内（距上次再平衡 {days_since_last} 天 < {cooldown_cfg['days']} 天）且未达极端偏离/估值 → 本次不动"
    else:
        summary_reason = "各桶偏离在带宽/最小交易额阈值内或无需交易 → 本次不动"

    cash_reserved_cents = 0
    if mode == "cash":
        cash_reserved_cents = int(round(new_cash_cents * float(cash_policy["reserve_ratio"])))
        cash_left_cents = max(0, new_cash_cents - buy_total_cents)
    else:
        cash_left_cents = 0

    # 针对 blocked 但非候选的桶补充检查/理由
    for a in actions_out:
        if a["action"] == "blocked":
            a["checks"] = list(dict.fromkeys(a["checks"] + ["valuation_rule: 高估 A 股桶禁止追高 → blocked"]))
            if not a["reason"]:
                a["reason"] = f"估值高估（{a['valuation']['text']}）→ 暂停买入"

    summary = {
        "action_required": bool(action_required),
        "reason": summary_reason,
        "buy_total": buy_total,
        "sell_total": sell_total,
        "turnover_rate": round(turnover_rate, 6),
        "new_cash": new_cash_val,
        "cash_used": _cents_to_money(cash_used_cents if mode == "cash" else buy_total_cents),
        "cash_reserved": _cents_to_money(cash_reserved_cents),
        "cash_left": _cents_to_money(cash_left_cents),
        "blocked_by_valuation": blocked_names,
        "cooldown_active": bool(cooldown_active),
        "cooldown_days_remaining": int(cooldown_days_remaining),
        "days_since_last_rebalance": days_since_last,
        "turnover_capped": bool(turnover_capped),
        "mode": mode,
    }

    as_of = str(valuation_as_of or model_meta.get("as_of") or today_iso)
    payload = {
        "as_of": as_of,
        "generated_at": today_iso,
        "model": model_meta or {"id": "", "name": "", "risk": "", "target": None, "conditions": []},
        "rules_version": norm_rules["rules_version"],
        "summary": summary,
        "actions": actions_out,
        "checks": checks_global,
        "warnings": list(dict.fromkeys(warnings)),
        "disclaimer": DISCLAIMER,
        "rules": norm_rules,
        "valuation_as_of": valuation_as_of,
        "valuation_indices": {
            code: {
                "code": info["code"],
                "name": info["name"],
                "percentile": info["percentile"],
                "state": info["state"],
                "status": info["status"],
                "has_data": info["has_data"],
                "not_applicable": info["not_applicable"],
                "included_in_mean_reversion": info["included_in_mean_reversion"],
            }
            for code, info in indices_info.items()
        },
        "meta": {
            "total_value": _cents_to_money(total_cents),
            "new_cash_input": new_cash_val,
            "last_rebalance_date": last_date.isoformat() if last_date else None,
            "today": today_iso,
            "band_absolute": bands["absolute"],
            "band_relative": bands["relative"],
            "band_mode": bands["mode"],
        },
    }
    return payload


# ---------------------------------------------------------------------------
# 规则回测
# ---------------------------------------------------------------------------

BACKTEST_LABELS: dict[str, str] = {
    "buy_and_hold": "买入持有",
    "monthly": "月度再平衡",
    "quarterly": "季度再平衡",
    "band": "带宽规则再平衡",
}
BACKTEST_STRATEGY_ORDER = ["buy_and_hold", "monthly", "quarterly", "band"]


def _load_model_weights_from_json(
    model_id: str,
    library_path: str | Path | None,
    warnings: list[str],
) -> tuple[dict[str, Any], dict[str, float]]:
    path = Path(library_path) if library_path is not None else DEFAULT_MODEL_LIBRARY_PATH
    if not path.exists():
        raise ValueError(f"找不到模型库文件: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"模型库读取失败 ({path}): {exc}") from exc
    models = data.get("models") if isinstance(data, Mapping) else None
    if not isinstance(models, list) or not models:
        raise ValueError("模型库缺少 models 数组")
    selected = None
    for m in models:
        if isinstance(m, Mapping) and str(m.get("id")) == str(model_id):
            selected = m
            break
    if selected is None:
        raise ValueError(f"找不到模型组合: {model_id}")
    sub = selected.get("sub_allocation")
    if not isinstance(sub, Mapping) or not sub:
        raise ValueError(f"模型 {model_id} 缺少 sub_allocation")
    weights: dict[str, float] = {}
    for key, val in sub.items():
        w = _safe_float(val)
        if w is None or w <= 0:
            continue
        bucket = CANONICAL_ALIAS.get(str(key), str(key))
        weights[bucket] = weights.get(bucket, 0.0) + w
    total = sum(weights.values())
    if total <= 0:
        raise ValueError(f"模型 {model_id} 没有正权重")
    if abs(total - 1.0) > 1e-6:
        warnings.append(f"模型 {model_id} 子类权重合计 {total:.6f} != 1，回测按归一化处理")
        weights = {k: v / total for k, v in weights.items()}
    meta = {
        "id": str(selected.get("id")),
        "name": str(selected.get("name") or selected.get("id")),
        "risk": str(selected.get("risk_level") or ""),
        "target_annual_return": selected.get("target_annual_return"),
        "conditional_satellites": [
            dict(c) for c in (selected.get("conditional_satellites") or []) if isinstance(c, Mapping)
        ],
        "weights": {k: round(v, 6) for k, v in weights.items()},
        "weight_basis": "sub_allocation（名义目标权重；未做历史估值择时）",
    }
    return meta, weights


def _align_proxy_navs(
    nav_data: Mapping[str, Any],
    codes: Sequence[str],
    start_arg: Any,
    end_arg: Any,
    warnings: list[str],
) -> tuple[list[_dt.date], dict[str, list[float]]]:
    firsts = []
    lasts = []
    for code in codes:
        series = nav_data.get(code)
        if series is None or not getattr(series, "dates", None):
            raise ValueError(f"净值数据缺少基金 {code}")
        firsts.append(series.dates[0])
        lasts.append(series.dates[-1])
    start = max(firsts)
    end = min(lasts)
    if start_arg is not None:
        parsed = _parse_date(start_arg, "start", warnings)
        if parsed is not None:
            start = max(start, parsed)
    if end_arg is not None:
        parsed = _parse_date(end_arg, "end", warnings)
        if parsed is not None:
            end = min(end, parsed)
    if start > end:
        raise ValueError(f"回测可用区间为空：start={start.isoformat()} > end={end.isoformat()}")
    all_dates: set[_dt.date] = set()
    for code in codes:
        series = nav_data[code]
        for d in series.dates:
            if start <= d <= end:
                all_dates.add(d)
    dates = sorted(all_dates)
    if len(dates) < 2:
        raise ValueError("回测区间内共同可用交易日少于 2 天")
    aligned: dict[str, list[float]] = {}
    for code in codes:
        series = nav_data[code]
        pairs = sorted(zip(series.dates, series.navs), key=lambda x: x[0])
        pointer = 0
        last_nav = None
        out: list[float] = []
        for d in dates:
            while pointer < len(pairs) and pairs[pointer][0] <= d:
                last_nav = pairs[pointer][1]
                pointer += 1
            if last_nav is None:
                # 理论上不会发生（start>=first）
                last_nav = pairs[0][1]
            out.append(float(last_nav))
        aligned[code] = out
    return dates, aligned


def _simulate_strategy(
    strategy: str,
    dates: Sequence[_dt.date],
    nav_by_bucket: Mapping[str, list[float]],
    weights: Mapping[str, float],
    *,
    initial_capital: float,
    cost_rate: float,
    bands: Mapping[str, Any],
    rules: Mapping[str, Any],
) -> dict[str, Any]:
    """按日模拟一个再平衡策略；使用股数 + 现金守恒，不引入未来信息。"""
    buckets = list(weights.keys())
    shares: dict[str, float] = {}
    for b in buckets:
        nav0 = nav_by_bucket[b][0]
        shares[b] = (initial_capital * float(weights[b]) / nav0) if nav0 > 0 else 0.0
    cash = 0.0

    nav_curve: list[float] = []
    total_turnover = 0.0
    trade_count = 0
    rebalance_count = 0
    total_cost = 0.0
    last_rebalance_date: _dt.date | None = None

    min_amount = float(rules.get("min_trade_amount", 200.0))
    min_weight = float(rules.get("min_trade_weight", 0.005))
    cooldown_cfg = rules.get("cooldown") or {}

    def _rebalance(t: int) -> None:
        nonlocal shares, cash, total_turnover, trade_count, rebalance_count, total_cost
        values = {b: shares[b] * nav_by_bucket[b][t] for b in buckets}
        pre_value = sum(values.values()) + cash
        if pre_value <= 0:
            return
        target = {b: pre_value * float(weights[b]) for b in buckets}
        deltas = {b: target[b] - values[b] for b in buckets}
        buy_total = sum(d for d in deltas.values() if d > 0)
        sell_total = sum(-d for d in deltas.values() if d < 0)
        epsilon = max(1e-9, pre_value * 1e-10)
        sides = [b for b, d in deltas.items() if abs(d) > epsilon]
        if not sides or buy_total <= epsilon or sell_total <= epsilon:
            return
        min_required = max(min_amount, min_weight * pre_value)
        if min(buy_total, sell_total) < min_required:
            return
        cost = (buy_total + sell_total) * cost_rate
        # 卖出高配到目标；用卖出所得扣除成本后按正缺口比例买入低配
        new_shares = dict(shares)
        for b, d in deltas.items():
            if d < 0:
                new_shares[b] = target[b] / nav_by_bucket[b][t]
        budget = max(0.0, sell_total - cost)
        if buy_total > 0:
            for b, d in deltas.items():
                if d > 0:
                    alloc = budget * (d / buy_total)
                    # 低配桶保留原持仓，只增加买入份额
                    new_shares[b] = shares[b] + alloc / nav_by_bucket[b][t]
        shares = new_shares
        cash = 0.0
        if buy_total + sell_total > 0:
            total_turnover += (buy_total + sell_total) / pre_value
            trade_count += len(sides)
            rebalance_count += 1
            total_cost += cost

    peak = initial_capital
    worst_dd = 0.0
    prev_date = dates[0]
    for t, d in enumerate(dates):
        if t > 0:
            should = False
            if strategy == "monthly":
                should = d.month != prev_date.month
            elif strategy == "quarterly":
                should = d.month != prev_date.month and d.month in (1, 4, 7, 10)
            elif strategy == "band":
                values = {b: shares[b] * nav_by_bucket[b][t] for b in buckets}
                total_now = sum(values.values()) + cash
                if total_now > 0:
                    triggered = False
                    extreme = False
                    for b in buckets:
                        cur_w = values[b] / total_now
                        hit, detail = _band_triggered(cur_w - float(weights[b]), float(weights[b]), bands)
                        if hit:
                            triggered = True
                        if detail["abs_deviation"] >= float(cooldown_cfg.get("extreme_deviation", 0.10)) - 1e-12:
                            extreme = True
                    if triggered:
                        cooldown_active = False
                        if cooldown_cfg.get("enabled", True) and last_rebalance_date is not None:
                            days_since = (d - last_rebalance_date).days
                            if 0 <= days_since < int(cooldown_cfg.get("days", 30)):
                                cooldown_active = True
                        if not cooldown_active or extreme:
                            should = True
            if should:
                before_trades = trade_count
                _rebalance(t)
                if trade_count > before_trades:
                    last_rebalance_date = d
        value_now = sum(shares[b] * nav_by_bucket[b][t] for b in buckets) + cash
        nav_now = value_now / initial_capital if initial_capital > 0 else 0.0
        nav_curve.append(nav_now)
        if nav_now > peak:
            peak = nav_now
        dd = 1.0 - (nav_now / peak) if peak > 0 else 0.0
        if dd > worst_dd:
            worst_dd = dd
        prev_date = d

    # 日收益序列
    returns = [
        (nav_curve[i] / nav_curve[i - 1] - 1.0)
        for i in range(1, len(nav_curve))
        if nav_curve[i - 1] > 0
    ]
    peak = nav_curve[0] if nav_curve else 1.0
    mdd = 0.0
    for v in nav_curve:
        if v > peak:
            peak = v
        dd = 1.0 - (v / peak) if peak > 0 else 0.0
        if dd > mdd:
            mdd = dd
    return {
        "nav_curve": nav_curve,
        "returns": returns,
        "max_drawdown": mdd,
        "total_turnover": total_turnover,
        "trade_count": trade_count,
        "rebalance_count": rebalance_count,
        "total_cost": total_cost,
        "ending_value": nav_curve[-1] * initial_capital if nav_curve else 0.0,
    }


def _annualized_metrics(
    sim: Mapping[str, Any],
    *,
    periods_per_year: int,
    risk_free_rate: float,
) -> dict[str, Any]:
    nav_curve = sim["nav_curve"]
    if len(nav_curve) < 2 or nav_curve[0] <= 0:
        cagr = None
        vol = 0.0
        sharpe = None
    else:
        growth = nav_curve[-1] / nav_curve[0]
        periods = len(nav_curve) - 1
        if growth > 0:
            cagr = growth ** (periods_per_year / periods) - 1.0
        else:
            cagr = -1.0
        returns = sim["returns"]
        if len(returns) >= 2:
            mean = sum(returns) / len(returns)
            var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
            vol = math.sqrt(max(0.0, var)) * math.sqrt(periods_per_year)
        else:
            vol = 0.0
        sharpe = ((cagr - risk_free_rate) / vol) if (vol > 1e-12 and cagr is not None) else None
    return {
        "cagr": cagr,
        "max_drawdown": sim["max_drawdown"],
        "annualized_volatility": vol,
        "sharpe": sharpe,
        "total_turnover": sim["total_turnover"],
        "trade_count": int(sim["trade_count"]),
        "rebalance_count": int(sim["rebalance_count"]),
        "total_cost": round(float(sim["total_cost"]), 2),
        "ending_nav": round(float(nav_curve[-1]), 6) if nav_curve else None,
    }


def _drawdown_series(nav_values: Sequence[float]) -> list[float]:
    out: list[float] = []
    peak = nav_values[0] if nav_values else 0.0
    for v in nav_values:
        if v > peak:
            peak = v
        out.append(round(1.0 - (v / peak), 6) if peak > 0 else 0.0)
    return out


def backtest_rebalance_rules(
    model_id: str = "8a",
    *,
    rules: Mapping[str, Any] | str | Path | None = None,
    start: Any = None,
    end: Any = None,
    cost_rate: float = 0.001,
    risk_free_rate: float = 0.02,
    initial_capital: float = 100000.0,
    periods_per_year: int = 252,
    nav_path: str | Path | None = None,
    model_library_path: str | Path | None = None,
    chart_points: int = 120,
) -> dict[str, Any]:
    """用仓库真实历史净值比较 买入持有/月度/季度/带宽规则再平衡。

    - 数据：``data/fund_universe_nav_10y.csv``（真实复权净值）与 ``model_portfolios.json`` 模型名义权重；
    - 代理基金：每个资产桶选一只长历史真实基金（见 BUCKET_PROXY_FUND），多市场日期按并集前向填充；
    - 交易成本：默认单边 0.1%（``cost_rate``），初始建仓成本不计，各策略从同一目标权重起步；
    - 不使用未来信息：不做估值择时，条件卫星权重按模型名义权重并如实说明。
    """
    warnings: list[str] = []
    norm_rules, rule_warnings = _normalize_rules(rules)
    warnings.extend(rule_warnings)
    cr = _safe_float(cost_rate, 0.001)
    if cr is None or cr < 0:
        warnings.append(f"cost_rate={cost_rate!r} 非法，回退 0.001")
        cr = 0.001
    rf = _safe_float(risk_free_rate, 0.02)
    if rf is None:
        warnings.append(f"risk_free_rate={risk_free_rate!r} 非法，回退 0.02")
        rf = 0.02
    cap = _safe_float(initial_capital, 100000.0)
    if cap is None or cap <= 0:
        warnings.append(f"initial_capital={initial_capital!r} 非法，回退 100000")
        cap = 100000.0
    ppy = int(periods_per_year) if isinstance(periods_per_year, (int, float)) and periods_per_year > 0 else 252
    points = max(12, int(chart_points)) if isinstance(chart_points, (int, float)) else 120

    meta, weights = _load_model_weights_from_json(model_id, model_library_path, warnings)
    if meta.get("conditional_satellites"):
        warnings.append(
            f"模型 {meta['id']} 含条件卫星（{'、'.join(str(c.get('sub_key') or c.get('category')) for c in meta['conditional_satellites'])}）；"
            "回测按模型名义 sub_allocation 权重，不做历史估值择时（避免引入当前估值快照的前视偏差）。"
        )

    nav_file = Path(nav_path) if nav_path is not None else DEFAULT_NAV_PATH
    if not nav_file.exists():
        raise ValueError(f"找不到历史净值文件: {nav_file}")
    from .data import load_nav_csv  # 延迟导入，避免模块导入副作用

    try:
        nav_data = load_nav_csv(nav_file)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"历史净值加载失败: {exc}") from exc

    # 映射桶 -> 代理基金；缺失代理则剔除并重新归一化（如实告警）
    active_weights: dict[str, float] = {}
    proxy_map: dict[str, str] = {}
    dropped: list[str] = []
    for bucket, w in weights.items():
        code = BUCKET_PROXY_FUND.get(bucket)
        if not code or code not in nav_data or not getattr(nav_data.get(code), "dates", None):
            dropped.append(bucket)
            continue
        active_weights[bucket] = float(w)
        proxy_map[bucket] = code
    if dropped:
        warnings.append(f"以下资产桶缺少真实代理基金/净值，已从回测中剔除并重新归一化：{'、'.join(dropped)}")
    if not active_weights:
        raise ValueError("回测没有可用的资产桶代理基金（请检查模型权重与净值数据）")
    total_w = sum(active_weights.values())
    if total_w <= 0:
        raise ValueError("回测可用资产权重合计必须大于 0")
    active_weights = {k: v / total_w for k, v in active_weights.items()}
    meta = {**meta, "weights": {k: round(v, 6) for k, v in active_weights.items()}, "proxy_funds": dict(proxy_map)}
    meta["weight_basis"] = "sub_allocation（名义目标权重，剔除缺失代理后归一化）"

    codes = list(proxy_map.values())
    dates, aligned_nav = _align_proxy_navs(nav_data, codes, start, end, warnings)
    nav_by_bucket = {b: aligned_nav[proxy_map[b]] for b in active_weights}
    if len(dates) < 2:
        raise ValueError("回测区间交易日不足 2 天")
    years = (dates[-1] - dates[0]).days / 365.25
    if years < 1.0:
        warnings.append(f"回测窗口较短（{dates[0].isoformat()}~{dates[-1].isoformat()}，约 {years:.2f} 年），年化指标参考意义有限。")
    if "红利" in active_weights and proxy_map.get("红利") == "510880":
        warnings.append(
            "红利桶长历史代理使用 510880（上证红利ETF，2016 起）；021550.OF 成立于 2024-07-19 仅约 2.45 年，"
            "不足以覆盖长窗口，未用其短暂历史冒充长期业绩。"
        )
    warnings.append("回测使用前向填充对齐不同市场交易日（A 股/美股休市日沿用最近可得净值），不含申赎限额/溢价/税费与分红再投细节；回测不代表未来。")

    bands = norm_rules["bands"]
    strategies: dict[str, dict[str, Any]] = {}
    series_full: dict[str, list[float]] = {}
    for sid in BACKTEST_STRATEGY_ORDER:
        sim = _simulate_strategy(
            sid,
            dates,
            nav_by_bucket,
            active_weights,
            initial_capital=cap,
            cost_rate=cr,
            bands=bands,
            rules=norm_rules,
        )
        sim_nocost = _simulate_strategy(
            sid,
            dates,
            nav_by_bucket,
            active_weights,
            initial_capital=cap,
            cost_rate=0.0,
            bands=bands,
            rules=norm_rules,
        )
        metrics = _annualized_metrics(sim, periods_per_year=ppy, risk_free_rate=rf)
        metrics_nocost = _annualized_metrics(sim_nocost, periods_per_year=ppy, risk_free_rate=rf)
        cagr = metrics["cagr"]
        cagr_nocost = metrics_nocost["cagr"]
        cost_drag = (
            (cagr_nocost - cagr)
            if (cagr_nocost is not None and cagr is not None)
            else None
        )
        metrics.update(
            {
                "label": BACKTEST_LABELS[sid],
                "cost_drag": round(cost_drag, 8) if cost_drag is not None else None,
                "cost_drag_pct": round(cost_drag * 100.0, 4) if cost_drag is not None else None,
                "cagr_without_cost": cagr_nocost,
            }
        )
        strategies[sid] = metrics
        series_full[sid] = sim["nav_curve"]

    # 下采样供 SVG 画图（指标仍按全部交易日计算）
    n = len(dates)
    if n <= points:
        idxs = list(range(n))
    else:
        step = (n - 1) / (points - 1)
        idxs = sorted({int(round(i * step)) for i in range(points)} | {0, n - 1})
    chart_dates = [dates[i].isoformat() for i in idxs]
    chart_series: dict[str, dict[str, Any]] = {}
    for sid in BACKTEST_STRATEGY_ORDER:
        full_nav = series_full[sid]
        dd_full = _drawdown_series(full_nav)
        chart_series[sid] = {
            "label": BACKTEST_LABELS[sid],
            "nav": [round(full_nav[i], 6) for i in idxs],
            "drawdown": [round(dd_full[i], 6) for i in idxs],
        }
    benchmark = {
        "dates": chart_dates,
        "series": chart_series,
        "metrics": {sid: dict(strategies[sid]) for sid in BACKTEST_STRATEGY_ORDER},
        "strategy_order": list(BACKTEST_STRATEGY_ORDER),
        "labels": dict(BACKTEST_LABELS),
        "full_trading_days": n,
        "chart_points": len(idxs),
    }
    result = {
        "as_of": dates[-1].isoformat(),
        "model": meta,
        "window": {
            "start": dates[0].isoformat(),
            "end": dates[-1].isoformat(),
            "trading_days": n,
            "years": round(years, 2),
            "initial_capital": cap,
        },
        "assumptions": {
            "data_source": f"{nav_file.name}（真实复权净值，按并集前向填充）",
            "model_source": f"{Path(model_library_path).name if model_library_path else DEFAULT_MODEL_LIBRARY_PATH.name} 的 sub_allocation",
            "proxy_funds": dict(proxy_map),
            "cost_rate": cr,
            "cost_rule": "单边交易成本 = 成交额 * cost_rate（买入+卖出分别计）；初始建仓不计成本；成本从组合扣除",
            "risk_free_rate": rf,
            "periods_per_year": ppy,
            "turnover_definition": "单次换手率=(买入+卖出)/交易前组合市值，总换手为各次相加",
            "rebalance_rules": {
                "bands": dict(bands),
                "min_trade_amount": norm_rules["min_trade_amount"],
                "min_trade_weight": norm_rules["min_trade_weight"],
                "cooldown": dict(norm_rules["cooldown"]),
            },
            "limitations": [
                "不做历史估值择时，未使用 valuation_snapshot 做买卖时点；条件仓位按名义权重。",
                "未计申购费差异、赎回持有期惩罚、QDII 溢价/限购、税费、佣金最低 5 元等细节。",
                "代理基金与真实持有基金可能跟踪不同指数（如红利 510880 vs 021550 跟踪 930955）。",
                "历史回测不代表未来，规则参数经过观察后存在过拟合风险。",
            ],
        },
        "strategies": {sid: dict(strategies[sid]) for sid in BACKTEST_STRATEGY_ORDER},
        "metrics": {sid: dict(strategies[sid]) for sid in BACKTEST_STRATEGY_ORDER},
        "labels": dict(BACKTEST_LABELS),
        "strategy_order": list(BACKTEST_STRATEGY_ORDER),
        "benchmark": benchmark,
        "warnings": list(dict.fromkeys(warnings)),
        "disclaimer": DISCLAIMER,
    }
    return result


# ---------------------------------------------------------------------------
# 自包含 HTML 渲染（内联 CSS/JS/SVG，无外网依赖）
# ---------------------------------------------------------------------------

_HTML_CSS = r"""
.rbr{--rbr-bg:var(--bg,#f6f7f9);--rbr-surface:var(--surface,#ffffff);--rbr-surface2:var(--surface-2,#f1f3f6);
--rbr-text:var(--text,#111827);--rbr-muted:var(--muted,#6b7280);--rbr-border:var(--border,#d9dde5);
--rbr-accent:var(--accent,#2563eb);--rbr-accent-soft:var(--accent-soft,#dbeafe);
--rbr-pos:var(--positive,#15803d);--rbr-neg:var(--negative,#b91c1c);--rbr-warn:var(--warn,#b45309);
--rbr-warn-bg:var(--warn-bg,#fef3c7);--rbr-radius:var(--radius,10px);--rbr-font:var(--font-sans,system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans SC",sans-serif);
font-family:var(--rbr-font);color:var(--rbr-text);line-height:1.45;max-width:100%;box-sizing:border-box;font-size:14px}
.rbr *,.rbr *::before,.rbr *::after{box-sizing:border-box}
.rbr h2,.rbr h3{margin:0 0 .35rem;line-height:1.25}
.rbr h2{font-size:1.15rem}.rbr h3{font-size:.95rem}
.rbr .rbr-head{display:flex;flex-wrap:wrap;gap:.5rem 1rem;align-items:baseline;justify-content:space-between;margin-bottom:.6rem}
.rbr .rbr-muted{color:var(--rbr-muted);font-size:.82rem}
.rbr .rbr-card{background:var(--rbr-surface);border:1px solid var(--rbr-border);border-radius:var(--rbr-radius);padding:.75rem;margin:0 0 .75rem;max-width:100%;overflow:hidden}
.rbr .rbr-chips{display:flex;flex-wrap:wrap;gap:.35rem;margin:.25rem 0 .1rem}
.rbr .rbr-chip{display:inline-flex;gap:.25rem;align-items:center;max-width:100%;background:var(--rbr-surface2);border:1px solid var(--rbr-border);
border-radius:999px;padding:.15rem .55rem;font-size:.75rem;color:var(--rbr-text);white-space:normal;word-break:break-word}
.rbr .rbr-chip b{font-weight:600;color:var(--rbr-muted)}
.rbr .rbr-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(140px,100%),1fr));gap:.5rem}
.rbr .rbr-kpi{background:var(--rbr-surface2);border:1px solid var(--rbr-border);border-radius:8px;padding:.5rem .6rem;min-width:0}
.rbr .rbr-kpi .k{font-size:.72rem;color:var(--rbr-muted)}
.rbr .rbr-kpi .v{font-size:1.02rem;font-weight:650;word-break:break-word}
.rbr .rbr-badge{display:inline-block;padding:.1rem .5rem;border-radius:999px;font-size:.75rem;font-weight:600;border:1px solid transparent}
.rbr .rbr-badge.ok{background:var(--accent-soft,#dbeafe);color:var(--rbr-accent)}
.rbr .rbr-badge.warn{background:var(--rbr-warn-bg);color:var(--rbr-warn)}
.rbr .rbr-badge.off{background:var(--rbr-surface2);color:var(--rbr-muted);border-color:var(--rbr-border)}
.rbr .rbr-reason{font-size:.85rem;margin:.35rem 0 0;word-break:break-word}
.rbr .rbr-bars{display:flex;flex-direction:column;gap:.45rem}
.rbr .rbr-bar-row{display:grid;grid-template-columns:minmax(70px,110px) 1fr minmax(120px,auto);gap:.45rem;align-items:center;min-width:0}
.rbr .rbr-bar-name{font-size:.8rem;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.rbr .rbr-track{position:relative;height:14px;background:var(--rbr-surface2);border-radius:4px;overflow:hidden;min-width:40px}
.rbr .rbr-band{position:absolute;top:0;bottom:0;background:var(--rbr-accent-soft);opacity:.9}
.rbr .rbr-fill{position:absolute;top:2px;bottom:2px;left:0;background:var(--rbr-accent);border-radius:3px;max-width:100%}
.rbr .rbr-fill.over{background:var(--rbr-warn)}
.rbr .rbr-tick{position:absolute;top:0;bottom:0;width:2px;background:var(--rbr-text);opacity:.75}
.rbr .rbr-bar-val{font-size:.74rem;color:var(--rbr-muted);white-space:nowrap;text-align:right}
.rbr .rbr-actions{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:.55rem}
.rbr .rbr-act{border:1px solid var(--rbr-border);border-left:4px solid var(--rbr-border);border-radius:8px;padding:.55rem .65rem;background:var(--rbr-surface);min-width:0}
.rbr .rbr-act.buy{border-left-color:var(--rbr-pos)}
.rbr .rbr-act.sell{border-left-color:var(--rbr-neg)}
.rbr .rbr-act.blocked{border-left-color:var(--rbr-warn);background:var(--rbr-warn-bg)}
.rbr .rbr-act.hold{opacity:.9}
.rbr .rbr-act-top{display:flex;justify-content:space-between;gap:.4rem;align-items:baseline;flex-wrap:wrap}
.rbr .rbr-act-name{font-weight:650;word-break:break-word}
.rbr .rbr-act-tag{font-size:.72rem;border-radius:999px;padding:.05rem .45rem;border:1px solid var(--rbr-border);white-space:nowrap}
.rbr .rbr-act-tag.buy{color:var(--rbr-pos);border-color:var(--rbr-pos)}
.rbr .rbr-act-tag.sell{color:var(--rbr-neg);border-color:var(--rbr-neg)}
.rbr .rbr-act-tag.blocked{color:var(--rbr-warn);border-color:var(--rbr-warn)}
.rbr .rbr-act-amt{font-size:1rem;font-weight:700;margin:.25rem 0}
.rbr .rbr-act-reason{font-size:.8rem;word-break:break-word;margin:0}
.rbr .rbr-mini{margin-top:.35rem;font-size:.75rem;color:var(--rbr-muted)}
.rbr .rbr-mini summary{cursor:pointer}
.rbr .rbr-mini ul{margin:.25rem 0 0;padding-left:1.1rem;word-break:break-word}
.rbr .rbr-cash-row{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.rbr input[type=range]{flex:1 1 160px;max-width:100%;min-width:0;accent-color:var(--rbr-accent)}
.rbr input[type=number]{width:7.5rem;max-width:100%;padding:.3rem .4rem;border:1px solid var(--rbr-border);border-radius:6px;background:var(--rbr-surface);color:var(--rbr-text);font:inherit}
.rbr .rbr-preview{margin-top:.5rem;font-size:.82rem}
.rbr .rbr-preview ul{margin:.25rem 0 0;padding-left:1.1rem}
.rbr .rbr-table-wrap{overflow-x:auto;max-width:100%;-webkit-overflow-scrolling:touch}
.rbr table.rbr-table{border-collapse:collapse;width:100%;font-size:.76rem;min-width:560px}
.rbr table.rbr-table th,.rbr table.rbr-table td{padding:.32rem .4rem;border-bottom:1px solid var(--rbr-border);text-align:right;white-space:nowrap}
.rbr table.rbr-table th:first-child,.rbr table.rbr-table td:first-child{text-align:left}
.rbr .rbr-legend{display:flex;flex-wrap:wrap;gap:.4rem .8rem;font-size:.75rem;margin:.25rem 0 .35rem}
.rbr .rbr-swatch{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:.25rem;vertical-align:middle}
.rbr .rbr-svg{display:block;width:100%;height:auto;max-width:100%}
.rbr details.rbr-details{margin-top:.25rem}
.rbr details.rbr-details summary{cursor:pointer;font-weight:600;font-size:.85rem}
.rbr .rbr-details-body{font-size:.8rem;color:var(--rbr-text);word-break:break-word}
.rbr .rbr-details-body ul{padding-left:1.1rem;margin:.25rem 0}
.rbr .rbr-warnlist{font-size:.78rem;color:var(--rbr-warn);word-break:break-word}
.rbr .rbr-empty{color:var(--rbr-muted);font-size:.84rem;margin:0}
@media (max-width:430px){
  .rbr .rbr-card{padding:.6rem}
  .rbr .rbr-bar-row{grid-template-columns:minmax(56px,84px) 1fr;row-gap:.15rem}
  .rbr .rbr-bar-val{grid-column:1 / -1;text-align:left;white-space:normal}
  .rbr .rbr-actions{grid-template-columns:1fr}
  .rbr h2{font-size:1.02rem}
}
"""

_HTML_COLORS = ["#2563eb", "#16a34a", "#d97706", "#dc2626", "#7c3aed", "#0891b2"]


def _esc(value: Any) -> str:
    return _html.escape("" if value is None else str(value), quote=True)


def _fmt_money(value: Any, sign: bool = False) -> str:
    num = _safe_float(value)
    if num is None:
        return "N/A"
    if sign:
        return f"{'+' if num > 0 else ('-' if num < 0 else '')}¥{abs(num):,.2f}"
    return f"¥{num:,.2f}"


def _fmt_pct(value: Any, digits: int = 1) -> str:
    num = _safe_float(value)
    if num is None:
        return "N/A"
    return f"{num * 100.0:.{digits}f}%"


def _safe_json_for_html(data: Any) -> str:
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _svg_line_chart(
    dates: Sequence[str],
    series: Mapping[str, Mapping[str, Any]],
    value_key: str,
    title: str,
    strategy_order: Sequence[str],
    *,
    drawdown: bool = False,
) -> str:
    width, height = 640.0, 190.0
    left, right, top, bottom = 48.0, 12.0, 14.0, 26.0
    plot_w = width - left - right
    plot_h = height - top - bottom
    n = len(dates)
    if n < 2 or not series:
        return f'<p class="rbr-empty">{_esc(title)}：数据不足，无法绘图</p>'
    vals_all: list[float] = []
    for sid in strategy_order:
        item = series.get(sid) or {}
        vals = item.get(value_key) or []
        if len(vals) == n:
            vals_all.extend(float(v) for v in vals if isinstance(v, (int, float)))
    if not vals_all:
        return f'<p class="rbr-empty">{_esc(title)}：无有效数据</p>'
    if drawdown:
        y_min = 0.0
        y_max = max(0.01, max(vals_all))
    else:
        y_min = min(vals_all)
        y_max = max(vals_all)
        pad = (y_max - y_min) * 0.06 or max(0.01, abs(y_max) * 0.02)
        y_min = max(0.0, y_min - pad)
        y_max = y_max + pad
    if y_max - y_min < 1e-9:
        y_max = y_min + 1.0

    def x_of(i: int) -> float:
        return left + plot_w * (i / (n - 1))

    def y_of(v: float) -> float:
        return top + plot_h * (1.0 - (v - y_min) / (y_max - y_min))

    parts: list[str] = [
        f'<svg class="rbr-svg" viewBox="0 0 {int(width)} {int(height)}" role="img" aria-label="{_esc(title)}" preserveAspectRatio="xMidYMid meet">'
    ]
    # 网格与 y 轴刻度
    for k in range(5):
        frac = k / 4.0
        val = y_max - (y_max - y_min) * frac
        y = top + plot_h * frac
        parts.append(
            f'<line x1="{left:.1f}" y1="{y:.1f}" x2="{width-right:.1f}" y2="{y:.1f}" stroke="currentColor" stroke-opacity="0.12" stroke-width="1"/>'
        )
        label = f"{val * 100:.0f}%" if drawdown else f"{val:.2f}"
        parts.append(
            f'<text x="{left-5:.1f}" y="{y+3.5:.1f}" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.65">{_esc(label)}</text>'
        )
    # x 轴首尾日期
    parts.append(
        f'<text x="{left:.1f}" y="{height-8:.1f}" font-size="10" fill="currentColor" fill-opacity="0.65">{_esc(str(dates[0])[:10])}</text>'
    )
    parts.append(
        f'<text x="{width-right:.1f}" y="{height-8:.1f}" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.65">{_esc(str(dates[-1])[:10])}</text>'
    )
    for idx, sid in enumerate(strategy_order):
        item = series.get(sid) or {}
        vals = item.get(value_key) or []
        if len(vals) != n:
            continue
        color = _HTML_COLORS[idx % len(_HTML_COLORS)]
        points = " ".join(f"{x_of(i):.1f},{y_of(float(v)):.1f}" for i, v in enumerate(vals))
        parts.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" points="{points}"/>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _render_rules_chips(rules: Mapping[str, Any]) -> str:
    bands = rules.get("bands") or {}
    ncp = rules.get("new_cash_policy") or {}
    vr = rules.get("valuation_rules") or {}
    tc = rules.get("turnover_cap") or {}
    cd = rules.get("cooldown") or {}
    mode_cn = {"either": "任一", "both": "同时", "absolute": "绝对", "relative": "相对"}.get(str(bands.get("mode")), "任一")
    turnover = "不限"
    if tc.get("max_turnover_rate") is not None:
        turnover = _fmt_pct(tc.get("max_turnover_rate"))
    if tc.get("max_trade_amount") is not None:
        turnover += f" / {_fmt_money(tc.get('max_trade_amount'))}"
    cash_method = "缺口比例" if ncp.get("allocation_method") == "deficit_proportional" else "优先最低配"
    val_txt = "已禁用"
    if vr.get("enabled"):
        val_txt = (
            f"低≤{_fmt_pct(vr.get('low_percentile'))} 高≥{_fmt_pct(vr.get('high_percentile'))} · "
            f"高估禁买 {','.join(vr.get('block_high_buckets') or [])} · 美股仅提示"
        )
    chips = [
        ("带宽", f"{_fmt_pct(bands.get('absolute'))} / 相对 {_fmt_pct(bands.get('relative'))}（{mode_cn}）"),
        ("最小交易", f"{_fmt_money(rules.get('min_trade_amount'))} 且 ≥{_fmt_pct(rules.get('min_trade_weight'), 2)}"),
        ("换手上限", turnover),
        ("冷却", f"{int(cd.get('days', 0))} 天" if cd.get("enabled") else "禁用"),
        ("估值规则", val_txt),
        ("新增现金", f"只买不卖 · {cash_method} · 保留 {_fmt_pct(ncp.get('reserve_ratio'))}"),
    ]
    return '<div class="rbr-chips" aria-label="规则摘要">' + "".join(
        f'<span class="rbr-chip"><b>{_esc(k)}</b>{_esc(v)}</span>' for k, v in chips
    ) + "</div>"


def _render_deviation_bars(payload: Mapping[str, Any], rules: Mapping[str, Any]) -> str:
    actions = payload.get("actions") or []
    if not actions:
        return '<p class="rbr-empty">暂无资产桶/持仓数据。</p>'
    bands = rules.get("bands") or {}
    mode = str(bands.get("mode") or "either")
    abs_band = float(bands.get("absolute") or 0.05) if mode != "relative" else 0.0
    rows: list[str] = []
    for a in actions:
        cur = float(a.get("current_weight") or 0.0)
        tgt = float(a.get("target_weight") or 0.0)
        dev = float(a.get("deviation") or 0.0)
        scale = max(0.1, max(cur, tgt) * 1.25, max(cur, tgt) + abs_band * 1.2, 0.06)
        cur_w = max(0.0, min(100.0, cur / scale * 100.0))
        tgt_left = max(0.0, min(100.0, tgt / scale * 100.0))
        band_l = max(0.0, min(100.0, (tgt - abs_band) / scale * 100.0)) if abs_band > 0 else tgt_left
        band_r = max(0.0, min(100.0, (tgt + abs_band) / scale * 100.0)) if abs_band > 0 else tgt_left
        band_w = max(0.0, band_r - band_l)
        over = abs(dev) >= abs_band and abs_band > 0
        action_cls = str(a.get("action") or "hold")
        rows.append(
            '<div class="rbr-bar-row">'
            f'<div class="rbr-bar-name" title="{_esc(a.get("bucket"))}">{_esc(a.get("bucket"))}</div>'
            f'<div class="rbr-track" title="当前 {_fmt_pct(cur)} / 目标 {_fmt_pct(tgt)} / 偏离 {dev*100:+.1f}pp">'
            f'<div class="rbr-band" style="left:{band_l:.1f}%;width:{band_w:.1f}%"></div>'
            f'<div class="rbr-fill{" over" if over else ""}" style="width:{cur_w:.1f}%"></div>'
            f'<div class="rbr-tick" style="left:{tgt_left:.1f}%"></div>'
            "</div>"
            f'<div class="rbr-bar-val">现 {_fmt_pct(cur)} / 目标 {_fmt_pct(tgt)} · 偏 {dev*100:+.1f}pp'
            + (f' · <span class="rbr-act-tag {_esc(action_cls)}">{_esc(_action_label(action_cls))}</span>' if action_cls in ("buy", "sell", "blocked") else "")
            + "</div></div>"
        )
    return (
        '<div class="rbr-bars" role="img" aria-label="当前权重与目标权重及带宽区间">'
        + "".join(rows)
        + '</div><p class="rbr-muted" style="margin:.35rem 0 0">横条=当前权重；细竖线=目标权重；浅色带=目标±绝对带宽区间。</p>'
    )


def _render_action_cards(payload: Mapping[str, Any]) -> str:
    actions = payload.get("actions") or []
    if not actions:
        return '<p class="rbr-empty">暂无动作（空持仓或输入为空）。</p>'
    cards: list[str] = []
    for a in actions:
        action = str(a.get("action") or "hold")
        amount = _safe_float(a.get("amount"), 0.0) or 0.0
        if action == "buy":
            amt_txt = "+" + _fmt_money(amount)
        elif action == "sell":
            amt_txt = "-" + _fmt_money(amount)
        else:
            amt_txt = _fmt_money(0.0) if action in ("hold", "blocked") else _fmt_money(amount)
        checks = a.get("checks") or []
        checks_html = (
            '<details class="rbr-mini"><summary>规则检查（' + str(len(checks)) + '）</summary><ul>'
            + "".join(f"<li>{_esc(c)}</li>" for c in checks)
            + "</ul></details>"
            if checks
            else ""
        )
        shares = a.get("estimated_shares")
        share_txt = ""
        if shares is not None and amount > 0:
            share_txt = (
                f'<div class="rbr-muted">约 {_esc(shares)} 份'
                + (f'（{_esc(a.get("estimated_fund_code"))} 估算）' if a.get("estimated_fund_code") else "")
                + "</div>"
            )
        lot_txt = a.get("lot_note")
        cards.append(
            f'<article class="rbr-act {_esc(action)}" data-action="{_esc(action)}" data-bucket="{_esc(a.get("bucket"))}">'
            '<div class="rbr-act-top">'
            f'<span class="rbr-act-name">{_esc(a.get("bucket"))}</span>'
            f'<span class="rbr-act-tag {_esc(action)}">{_esc(a.get("action_label") or _action_label(action))}</span>'
            "</div>"
            f'<div class="rbr-act-amt">{_esc(amt_txt)}</div>'
            f'<p class="rbr-act-reason">{_esc(a.get("reason") or "")}</p>'
            + (f'<div class="rbr-muted" style="margin-top:.2rem">{_esc(lot_txt)}</div>' if lot_txt else "")
            + share_txt
            + checks_html
            + "</article>"
        )
    return '<div class="rbr-actions">' + "".join(cards) + "</div>"


def _render_backtest_section(backtest: Mapping[str, Any] | None) -> str:
    if not backtest or not isinstance(backtest, Mapping):
        return (
            '<div class="rbr-card"><h3>规则回测</h3>'
            '<p class="rbr-empty">未提供回测数据。调用 backtest_rebalance_rules() 后，把结果放入 payload["backtest"] 即可显示净值/回撤图与指标表。</p></div>'
        )
    benchmark = backtest.get("benchmark") if isinstance(backtest.get("benchmark"), Mapping) else backtest
    dates = benchmark.get("dates") or []
    series = benchmark.get("series") or {}
    order = benchmark.get("strategy_order") or list(series.keys())
    metrics = backtest.get("metrics") or benchmark.get("metrics") or {}
    labels = backtest.get("labels") or benchmark.get("labels") or {}
    window = backtest.get("window") or {}
    nav_svg = _svg_line_chart(dates, series, "nav", "策略净值曲线（初始=1）", order, drawdown=False)
    dd_svg = _svg_line_chart(dates, series, "drawdown", "策略回撤曲线", order, drawdown=True)
    legend = '<div class="rbr-legend">' + "".join(
        f'<span><span class="rbr-swatch" style="background:{_HTML_COLORS[i % len(_HTML_COLORS)]}"></span>'
        f'{_esc(labels.get(sid) or (series.get(sid) or {}).get("label") or sid)}</span>'
        for i, sid in enumerate(order)
    ) + "</div>"
    rows: list[str] = []
    for sid in order:
        m = metrics.get(sid) or {}
        rows.append(
            "<tr>"
            f"<td>{_esc(m.get('label') or labels.get(sid) or sid)}</td>"
            f"<td>{_fmt_pct(m.get('cagr'), 2)}</td>"
            f"<td>{_fmt_pct(m.get('max_drawdown'), 2)}</td>"
            f"<td>{_fmt_pct(m.get('annualized_volatility'), 2)}</td>"
            f"<td>{_fmt_pct(m.get('sharpe'), 2) if m.get('sharpe') is not None else 'N/A'}</td>"
            f"<td>{_fmt_pct(m.get('total_turnover'), 1)}</td>"
            f"<td>{_esc(m.get('trade_count', 'N/A'))}</td>"
            f"<td>{_fmt_pct(m.get('cost_drag'), 2)}</td>"
            f"<td>{_esc(m.get('ending_nav', 'N/A'))}</td>"
            "</tr>"
        )
    table = (
        '<div class="rbr-table-wrap"><table class="rbr-table"><thead><tr>'
        "<th>策略</th><th>CAGR</th><th>最大回撤</th><th>年化波动</th><th>夏普</th>"
        "<th>总换手</th><th>交易次数</th><th>成本拖累(年化)</th><th>期末净值</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
    )
    model = backtest.get("model") or {}
    window_txt = ""
    if window:
        window_txt = (
            f"{_esc(window.get('start'))} ~ {_esc(window.get('end'))} · {_esc(window.get('trading_days'))} 交易日 · "
            f"初始 {_fmt_money(window.get('initial_capital'))} · 单边成本 {_fmt_pct((backtest.get('assumptions') or {}).get('cost_rate'), 2)}"
        )
    return (
        '<div class="rbr-card"><h3>规则回测对比</h3>'
        f'<div class="rbr-muted">模型 {_esc(model.get("id"))} {_esc(model.get("name"))} · {window_txt}</div>'
        + legend
        + f'<div class="rbr-muted">净值曲线</div>{nav_svg}'
        + f'<div class="rbr-muted" style="margin-top:.35rem">回撤曲线</div>{dd_svg}'
        + table
        + '<p class="rbr-muted" style="margin:.4rem 0 0">回测采用真实历史净值与模型名义权重，不构成未来收益预测；详见下方规则说明与免责声明。</p>'
        "</div>"
    )


_HTML_JS = r"""
(function () {
  var DATA = RBR_DATA;
  var R = DATA.rules || {};
  var buckets = DATA.buckets || [];
  var totalCents = Math.max(0, Math.round((Number(DATA.totalValue) || 0) * 100));
  var rangeEl = document.getElementById('rbr-cash-range');
  var inputEl = document.getElementById('rbr-cash-input');
  var previewEl = document.getElementById('rbr-cash-preview');
  var buyEl = document.getElementById('rbr-sum-buy');
  var sellEl = document.getElementById('rbr-sum-sell');
  var leftEl = document.getElementById('rbr-sum-cashleft');
  if (!rangeEl || !inputEl || !previewEl) { return; }

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function money(cents) {
    var v = (Number(cents) || 0) / 100;
    return '¥' + v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function allocateCents(total, weights) {
    var n = weights.length;
    var out = [];
    var i;
    for (i = 0; i < n; i++) { out.push(0); }
    if (n === 0 || total <= 0) { return out; }
    var sum = 0;
    for (i = 0; i < n; i++) { sum += Math.max(0, Number(weights[i]) || 0); }
    var use = weights;
    if (sum <= 0) { use = []; for (i = 0; i < n; i++) { use.push(1); } sum = n; }
    var exact = [], floors = [], rem = 0;
    for (i = 0; i < n; i++) {
      var val = total * Math.max(0, Number(use[i]) || 0) / sum;
      exact.push(val);
      floors.push(Math.floor(val));
      rem += Math.floor(val);
    }
    var left = total - rem;
    var order = [];
    for (i = 0; i < n; i++) { order.push(i); }
    order.sort(function (a, b) { return (exact[b] - floors[b]) - (exact[a] - floors[a]) || a - b; });
    for (i = 0; i < left && i < order.length; i++) { floors[order[i]] += 1; }
    return floors;
  }
  function minTradeOk(cents) {
    var minAmount = Math.round((Number(R.minTradeAmount) || 0) * 100);
    var minWeight = Number(R.minTradeWeight) || 0;
    if (cents < minAmount) { return false; }
    if (totalCents > 0 && (cents / totalCents) < minWeight - 1e-12) { return false; }
    return true;
  }
  function computeCash(newCash) {
    var n = buckets.length;
    var cashCents = Math.max(0, Math.round((Number(newCash) || 0) * 100));
    var reserveRatio = Math.max(0, Math.min(1, Number(R.reserveRatio) || 0));
    var reserved = Math.round(cashCents * reserveRatio);
    var budget = cashCents - reserved;
    var targets = buckets.map(function (b) { return Math.max(0, Number(b.targetWeight) || 0); });
    var curCents = buckets.map(function (b) { return Math.max(0, Math.round((Number(b.currentValue) || 0) * 100)); });
    var totalAfter = totalCents + budget;
    var targetAfter = (totalAfter > 0) ? allocateCents(totalAfter, targets) : buckets.map(function () { return 0; });
    var deficits = buckets.map(function (b, i) {
      if (b.blocked || (Number(b.targetWeight) || 0) <= 0) { return 0; }
      return Math.max(0, targetAfter[i] - curCents[i]);
    });
    var sumDef = 0;
    var i;
    for (i = 0; i < n; i++) { sumDef += deficits[i]; }
    var invest = Math.min(budget, sumDef);
    var alloc = [];
    for (i = 0; i < n; i++) { alloc.push(0); }
    var eligible = [];
    for (i = 0; i < n; i++) { if (deficits[i] > 0) { eligible.push(i); } }
    if (invest > 0 && eligible.length > 0) {
      if (R.allocationMethod === 'lowest_underweight_first') {
        eligible.sort(function (a, b) {
          return (Number(buckets[a].deviation) || 0) - (Number(buckets[b].deviation) || 0) || a - b;
        });
        var remaining = invest;
        for (i = 0; i < eligible.length; i++) {
          var idx = eligible[i];
          var take = Math.min(deficits[idx], remaining);
          alloc[idx] = take;
          remaining -= take;
          if (remaining <= 0) { break; }
        }
      } else {
        var allocEligible = allocateCents(invest, eligible.map(function (idx) { return deficits[idx]; }));
        for (i = 0; i < eligible.length; i++) {
          alloc[eligible[i]] = Math.min(allocEligible[i], deficits[eligible[i]]);
        }
      }
      if (R.applyMinTrade !== false) {
        var iter;
        for (iter = 0; iter < n + 1; iter++) {
          var bad = [];
          for (i = 0; i < n; i++) { if (alloc[i] > 0 && !minTradeOk(alloc[i])) { bad.push(i); } }
          if (bad.length === 0) { break; }
          for (i = 0; i < bad.length; i++) { alloc[bad[i]] = 0; }
          var used = 0;
          for (i = 0; i < n; i++) { used += alloc[i]; }
          var remain = invest - used;
          if (remain <= 0) { break; }
          var pool = [];
          for (i = 0; i < n; i++) {
            if (alloc[i] === 0 && deficits[i] >= Math.round((Number(R.minTradeAmount) || 0) * 100)) { pool.push(i); }
          }
          var poolDef = 0;
          for (i = 0; i < pool.length; i++) { poolDef += deficits[pool[i]]; }
          if (!pool.length || poolDef <= 0) { break; }
          var extra = allocateCents(remain, pool.map(function (idx) { return deficits[idx]; }));
          var progressed = false;
          for (i = 0; i < pool.length; i++) {
            var add = Math.min(extra[i], deficits[pool[i]]);
            if (add > 0) { alloc[pool[i]] = add; progressed = true; }
          }
          if (!progressed) { break; }
        }
      }
    }
    var buyTotal = 0;
    for (i = 0; i < n; i++) { buyTotal += alloc[i]; }
    var maxCap = Infinity;
    if (R.maxTurnoverRate !== null && R.maxTurnoverRate !== undefined) {
      maxCap = Math.min(maxCap, Math.floor((Number(R.maxTurnoverRate) || 0) * totalCents));
    }
    if (R.maxTradeAmount !== null && R.maxTradeAmount !== undefined) {
      maxCap = Math.min(maxCap, Math.round((Number(R.maxTradeAmount) || 0) * 100));
    }
    var capped = false;
    if (buyTotal > maxCap && isFinite(maxCap)) {
      var active = [], weights = [];
      for (i = 0; i < n; i++) { if (alloc[i] > 0) { active.push(i); weights.push(alloc[i]); } }
      var scaled = (maxCap > 0 && active.length) ? allocateCents(maxCap, weights) : active.map(function () { return 0; });
      for (i = 0; i < n; i++) { alloc[i] = 0; }
      for (i = 0; i < active.length; i++) { alloc[active[i]] = scaled[i]; }
      buyTotal = 0;
      for (i = 0; i < n; i++) { buyTotal += alloc[i]; }
      capped = true;
    }
    return {
      cashCents: cashCents,
      reserved: reserved,
      budget: budget,
      alloc: alloc,
      buyTotal: buyTotal,
      cashLeft: Math.max(0, cashCents - buyTotal),
      capped: capped
    };
  }
  function render() {
    var newCash = Number(inputEl.value);
    if (!isFinite(newCash) || newCash < 0) { newCash = 0; }
    var res = computeCash(newCash);
    var html = '';
    if (res.cashCents <= 0) {
      html = '<p class="rbr-muted">新增现金为 0：显示服务端评估动作（买入 ' + esc(money(Math.round((Number(DATA.summary.buyTotal) || 0) * 100))) +
        ' / 卖出 ' + esc(money(Math.round((Number(DATA.summary.sellTotal) || 0) * 100))) + '）。</p>';
      if (buyEl) { buyEl.textContent = money(Math.round((Number(DATA.summary.buyTotal) || 0) * 100)); }
      if (sellEl) { sellEl.textContent = money(Math.round((Number(DATA.summary.sellTotal) || 0) * 100)); }
      if (leftEl) { leftEl.textContent = money(0); }
    } else {
      var lines = [];
      var blocked = [];
      for (var i = 0; i < buckets.length; i++) {
        if (res.alloc[i] > 0) {
          lines.push('<li><b>' + esc(buckets[i].bucket) + '</b> 买入 ' + esc(money(res.alloc[i])) +
            '（缺口比例分配；当前 ' + (Number(buckets[i].currentWeight) * 100).toFixed(1) + '% / 目标 ' +
            (Number(buckets[i].targetWeight) * 100).toFixed(1) + '%）</li>');
        } else if (buckets[i].blocked) {
          blocked.push(esc(buckets[i].bucket));
        }
      }
      html = '<div>可投 ' + esc(money(res.budget)) + '（保留 ' + esc(money(res.reserved)) + '）· 买入合计 <b>' +
        esc(money(res.buyTotal)) + '</b> · 剩余现金 ' + esc(money(res.cashLeft)) +
        (res.capped ? ' · <span class="rbr-act-tag blocked">已触发换手上限缩减</span>' : '') + '</div>';
      if (lines.length) { html += '<ul>' + lines.join('') + '</ul>'; }
      else { html += '<p class="rbr-muted">当前没有可买入的正缺口。</p>'; }
      if (blocked.length) { html += '<p class="rbr-muted">估值阻止买入：' + blocked.join('、') + '（不追高）</p>'; }
      html += '<p class="rbr-muted">浏览器端按相同规则近似重算；精确结果以服务端 evaluate_rebalance_rules 返回为准。</p>';
      if (buyEl) { buyEl.textContent = money(res.buyTotal); }
      if (sellEl) { sellEl.textContent = money(0); }
      if (leftEl) { leftEl.textContent = money(res.cashLeft); }
    }
    previewEl.innerHTML = html;
  }
  rangeEl.addEventListener('input', function () {
    inputEl.value = rangeEl.value;
    render();
  });
  inputEl.addEventListener('input', function () {
    var v = Number(inputEl.value);
    if (!isFinite(v) || v < 0) { v = 0; }
    var max = Number(rangeEl.max) || 10000;
    rangeEl.value = String(Math.min(v, max));
    render();
  });
  render();
})();
"""


def render_rebalance_rules_html(payload: Mapping[str, Any], *, standalone: bool = True) -> str:
    """渲染自包含再平衡规则 HTML（无外链；payload 可含 backtest 结果）。"""
    if not isinstance(payload, Mapping):
        payload = {}
    eval_payload: Mapping[str, Any]
    backtest: Mapping[str, Any] | None = None
    if isinstance(payload.get("evaluation"), Mapping):
        eval_payload = payload["evaluation"]  # type: ignore[assignment]
        bt = payload.get("backtest") or payload.get("benchmark")
        backtest = bt if isinstance(bt, Mapping) else None
    else:
        eval_payload = payload
        bt = payload.get("backtest")
        if not isinstance(bt, Mapping) and isinstance(payload.get("benchmark"), Mapping) and payload.get("dates") is None:
            bt = payload
        backtest = bt if isinstance(bt, Mapping) else None

    rules = eval_payload.get("rules")
    if not isinstance(rules, Mapping):
        try:
            rules, _ = _normalize_rules(None)
        except Exception:  # noqa: BLE001
            rules = copy.deepcopy(DEFAULT_RULES)
    summary = eval_payload.get("summary") if isinstance(eval_payload.get("summary"), Mapping) else {}
    model = eval_payload.get("model") if isinstance(eval_payload.get("model"), Mapping) else {}
    actions = eval_payload.get("actions") if isinstance(eval_payload.get("actions"), list) else []
    warnings = eval_payload.get("warnings") if isinstance(eval_payload.get("warnings"), list) else []
    checks = eval_payload.get("checks") if isinstance(eval_payload.get("checks"), list) else []
    disclaimer = str(eval_payload.get("disclaimer") or DISCLAIMER)
    as_of = str(eval_payload.get("as_of") or "")
    rules_version = str(eval_payload.get("rules_version") or rules.get("rules_version") or RULES_VERSION)

    action_required = bool(summary.get("action_required"))
    status_badge = (
        '<span class="rbr-badge warn">需要动作</span>' if action_required else '<span class="rbr-badge ok">无需交易</span>'
    )
    if not action_required and (summary.get("blocked_by_valuation") or []):
        status_badge = '<span class="rbr-badge warn">估值阻止买入</span>'
    if summary.get("cooldown_active"):
        status_badge += ' <span class="rbr-badge off">冷却期</span>'

    model_txt = f"{model.get('id') or '-'} {model.get('name') or ''}".strip()
    head = (
        '<div class="rbr-head"><div>'
        '<h2>再平衡规则引擎</h2>'
        f'<div class="rbr-muted">模型 {_esc(model_txt)} · 估值日期 {_esc(as_of or "N/A")} · 规则 v{_esc(rules_version)} · '
        f'非投资建议 / 不自动下单</div></div><div>{status_badge}</div></div>'
    )
    summary_card = (
        '<div class="rbr-card">'
        + _render_rules_chips(rules)
        + '<div class="rbr-summary" style="margin-top:.55rem">'
        + f'<div class="rbr-kpi"><div class="k">买入合计</div><div class="v" id="rbr-sum-buy">{_esc(_fmt_money(summary.get("buy_total")))}</div></div>'
        + f'<div class="rbr-kpi"><div class="k">卖出合计</div><div class="v" id="rbr-sum-sell">{_esc(_fmt_money(summary.get("sell_total")))}</div></div>'
        + f'<div class="rbr-kpi"><div class="k">换手率</div><div class="v">{_esc(_fmt_pct(summary.get("turnover_rate"), 2))}</div></div>'
        + f'<div class="rbr-kpi"><div class="k">新增现金</div><div class="v">{_esc(_fmt_money(summary.get("new_cash")))}</div></div>'
        + f'<div class="rbr-kpi"><div class="k">剩余现金</div><div class="v" id="rbr-sum-cashleft">{_esc(_fmt_money(summary.get("cash_left")))}</div></div>'
        + "</div>"
        + f'<p class="rbr-reason"><b>结论：</b>{_esc(summary.get("reason") or "")}</p>'
        + (
            '<p class="rbr-warnlist" style="margin:.35rem 0 0">估值阻止买入：'
            + _esc("、".join(str(x) for x in (summary.get("blocked_by_valuation") or [])))
            + "</p>"
            if summary.get("blocked_by_valuation")
            else ""
        )
        + "</div>"
    )

    deviation_card = '<div class="rbr-card"><h3>当前偏离 vs 目标与带宽</h3>' + _render_deviation_bars(eval_payload, rules) + "</div>"
    actions_card = '<div class="rbr-card"><h3>动作卡（含审计理由）</h3>' + _render_action_cards(eval_payload) + "</div>"

    initial_cash = _safe_float(summary.get("new_cash"), 0.0) or 0.0
    total_value = _safe_float((eval_payload.get("meta") or {}).get("total_value"), 0.0) if isinstance(eval_payload.get("meta"), Mapping) else 0.0
    total_value = total_value or 0.0
    slider_max = max(10000.0, round(max(initial_cash * 2.0, total_value * 0.2, 1000.0), 2))
    # 浏览器端重算所需的最小数据
    js_buckets = []
    for a in actions:
        if not isinstance(a, Mapping):
            continue
        val = a.get("valuation") if isinstance(a.get("valuation"), Mapping) else {}
        js_buckets.append(
            {
                "bucket": str(a.get("bucket") or ""),
                "targetWeight": float(a.get("target_weight") or 0.0),
                "currentWeight": float(a.get("current_weight") or 0.0),
                "currentValue": float(a.get("current_value") or 0.0),
                "deviation": float(a.get("deviation") or 0.0),
                "blocked": bool(val.get("blocked_buy") or a.get("action") == "blocked"),
            }
        )
    ncp = rules.get("new_cash_policy") or {}
    tc = rules.get("turnover_cap") or {}
    js_data = {
        "rules": {
            "allocationMethod": ncp.get("allocation_method", "deficit_proportional"),
            "reserveRatio": ncp.get("reserve_ratio", 0.0),
            "applyMinTrade": ncp.get("apply_min_trade", True),
            "minTradeAmount": rules.get("min_trade_amount", 200.0),
            "minTradeWeight": rules.get("min_trade_weight", 0.005),
            "maxTurnoverRate": tc.get("max_turnover_rate"),
            "maxTradeAmount": tc.get("max_trade_amount"),
        },
        "totalValue": total_value,
        "sumCents": _to_cents(total_value),
        "buckets": js_buckets,
        "summary": {
            "buyTotal": summary.get("buy_total", 0.0),
            "sellTotal": summary.get("sell_total", 0.0),
            "newCash": initial_cash,
        },
    }
    cash_card = (
        '<div class="rbr-card"><h3>新增现金实时试算（只买不卖）</h3>'
        '<div class="rbr-cash-row">'
        f'<label class="rbr-muted" for="rbr-cash-input">新增现金（元）</label>'
        f'<input type="range" id="rbr-cash-range" min="0" max="{slider_max:.0f}" step="100" value="{initial_cash:.0f}" aria-label="新增现金滑块">'
        f'<input type="number" id="rbr-cash-input" min="0" step="100" value="{initial_cash:.2f}" aria-label="新增现金金额">'
        "</div>"
        '<div id="rbr-cash-preview" class="rbr-preview" aria-live="polite"></div>'
        "</div>"
    )
    backtest_card = _render_backtest_section(backtest)

    # 折叠说明与免责声明
    rule_notes = []
    bands = rules.get("bands") or {}
    rule_notes.append(f"带宽规则：mode={bands.get('mode')}，绝对阈值 {_fmt_pct(bands.get('absolute'))}，相对阈值 {_fmt_pct(bands.get('relative'))}；超出才动。")
    rule_notes.append(f"最小交易：单笔 ≥ {_fmt_money(rules.get('min_trade_amount'))} 且 ≥ 组合市值 {_fmt_pct(rules.get('min_trade_weight'), 2)}；不满足则不动。")
    rule_notes.append(
        f"换手上限：单次买卖合计不超过 {_fmt_pct(tc.get('max_turnover_rate')) if tc.get('max_turnover_rate') is not None else '不限'}"
        f" / {_fmt_money(tc.get('max_trade_amount')) if tc.get('max_trade_amount') is not None else '不限'}；超出按比例缩减并注明。"
    )
    cd = rules.get("cooldown") or {}
    rule_notes.append(
        f"冷却期：{int(cd.get('days', 0))} 天（{'启用' if cd.get('enabled') else '禁用'}）；冷却中只允许极端偏离 ≥ {_fmt_pct(cd.get('extreme_deviation'))}、极端估值或新增资金买入。"
    )
    vr = rules.get("valuation_rules") or {}
    rule_notes.append(
        f"估值规则：历史分位 0-1；低估值 ≤ {_fmt_pct(vr.get('low_percentile'))} 允许买入/条件仓；高估值 ≥ {_fmt_pct(vr.get('high_percentile'))} "
        f"对 {','.join(vr.get('block_high_buckets') or [])} 暂停买入、不追高（允许再平衡减仓）；"
        f"美股 {','.join(vr.get('warn_only_buckets') or [])} 不纳入机械均值回归、仅风险提示；黄金/债券/货币不适用 PE/PB（N/A）。"
    )
    rule_notes.append("新增现金：只买不卖；按正缺口比例或优先补最低配；可配置保留现金比例；冷却期允许（除非配置禁止）。")
    rule_notes.append(str((rules.get("new_cash_policy") or {}).get("notes", "")))
    fee_items = rules.get("fee_notes") or []
    lot_items = rules.get("lot_notes") or []
    disclaimer_items = [disclaimer]
    if backtest:
        assumptions = backtest.get("assumptions") if isinstance(backtest.get("assumptions"), Mapping) else {}
        for lim in assumptions.get("limitations") or []:
            disclaimer_items.append(str(lim))
    details = (
        '<details class="rbr-details"><summary>查看规则说明与免责声明</summary>'
        '<div class="rbr-details-body">'
        "<h3>规则语义</h3><ul>" + "".join(f"<li>{_esc(x)}</li>" for x in rule_notes if x) + "</ul>"
        + ("<h3>费用与最小交易单位提示（只提示不强制）</h3><ul>" + "".join(f"<li>{_esc(x)}</li>" for x in fee_items) + "</ul>" if fee_items else "")
        + ("<h3>场内/场外最小交易单位</h3><ul>" + "".join(f"<li>{_esc(x)}</li>" for x in lot_items) + "</ul>" if lot_items else "")
        + ("<h3>全局规则检查</h3><ul>" + "".join(f"<li>{_esc(x)}</li>" for x in checks) + "</ul>" if checks else "")
        + ("<h3>提示与警告</h3><ul>" + "".join(f"<li>{_esc(x)}</li>" for x in warnings) + "</ul>" if warnings else "")
        + ("<h3>回测局限</h3><ul>" + "".join(f"<li>{_esc(x)}</li>" for x in disclaimer_items[1:]) + "</ul>" if len(disclaimer_items) > 1 else "")
        + f'<h3>免责声明</h3><p>{_esc(disclaimer_items[0])}</p>'
        + "</div></details>"
    )

    body = (
        '<section class="rbr" id="rebalance-rules" data-rules-version="' + _esc(rules_version) + '">'
        f"<style>{_HTML_CSS}</style>"
        + head
        + summary_card
        + deviation_card
        + actions_card
        + cash_card
        + backtest_card
        + '<div class="rbr-card">' + details + "</div>"
        + f"<script>var RBR_DATA = {_safe_json_for_html(js_data)};\n{_HTML_JS.lstrip()}</script>"
        + "</section>"
    )
    if not standalone:
        return body
    return (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>再平衡规则引擎</title>"
        "<style>html,body{margin:0;padding:0;background:var(--bg,#f6f7f9);color:var(--text,#111827)}"
        "body{padding:12px}.rbr{margin:0 auto;max-width:980px}</style>"
        "</head><body>" + body + "</body></html>"
    )


# ---------------------------------------------------------------------------
# CLI 与演示
# ---------------------------------------------------------------------------


def _demo_transactions() -> list[dict[str, Any]]:
    """构造演示用公开组合（不使用任何本机私有持仓）。"""
    return [
        {"date": "2024-07-19", "code": "510880", "amount": 30000.0},
        {"date": "2024-07-19", "code": "513100", "amount": 10000.0},
        {"date": "2024-07-19", "code": "513500", "amount": 10000.0},
        {"date": "2024-07-19", "code": "511010", "amount": 45000.0},
        {"date": "2024-07-19", "code": "511880", "amount": 5000.0},
    ]


def build_demo_payload(*, new_cash: float = 5000.0, include_backtest: bool = True) -> dict[str, Any]:
    from .holdings import evaluate_holdings, load_nav_catalog

    catalog = load_nav_catalog()
    evaluation = evaluate_holdings(_demo_transactions(), model_id="8a", nav_catalog=catalog)
    try:
        snapshot = json.loads(DEFAULT_VALUATION_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        snapshot = {}
    payload = evaluate_rebalance_rules(evaluation, valuation=snapshot, new_cash=new_cash)
    if include_backtest:
        payload["backtest"] = backtest_rebalance_rules("8a")
    return payload


def format_rebalance_rules(payload: Mapping[str, Any]) -> str:
    summary = payload.get("summary") if isinstance(payload.get("summary"), Mapping) else {}
    model = payload.get("model") if isinstance(payload.get("model"), Mapping) else {}
    lines = [
        "=== 再平衡规则评估（非投资建议，不自动下单） ===",
        f"模型: {model.get('id') or '-'} {model.get('name') or ''} | 规则 v{payload.get('rules_version')} | 估值日期: {payload.get('as_of') or '-'}",
        f"结论: {summary.get('reason')}",
        f"买入 {_fmt_money(summary.get('buy_total'))} | 卖出 {_fmt_money(summary.get('sell_total'))} | "
        f"换手率 {_fmt_pct(summary.get('turnover_rate'), 2)} | 新增现金 {_fmt_money(summary.get('new_cash'))} | "
        f"剩余现金 {_fmt_money(summary.get('cash_left'))}",
    ]
    if summary.get("blocked_by_valuation"):
        lines.append("估值阻止买入: " + "、".join(str(x) for x in summary.get("blocked_by_valuation") or []))
    lines.append("")
    for a in payload.get("actions") or []:
        lines.append(
            f"- {a.get('bucket')}: {a.get('action_label') or a.get('action')} {_fmt_money(a.get('amount'), sign=True)} | "
            f"当前 {_fmt_pct(a.get('current_weight'))} / 目标 {_fmt_pct(a.get('target_weight'))} | 偏离 {float(a.get('deviation') or 0) * 100:+.1f}pp"
        )
        lines.append(f"  理由: {a.get('reason')}")
    warnings = payload.get("warnings") or []
    if warnings:
        lines.append("")
        lines.append("提示/警告:")
        for w in warnings:
            lines.append(f"- {w}")
    bt = payload.get("backtest")
    if isinstance(bt, Mapping):
        lines.append("")
        lines.append("=== 规则回测（真实历史净值，回测不代表未来） ===")
        w = bt.get("window") or {}
        lines.append(f"模型 {((bt.get('model') or {}).get('id'))} | 区间 {w.get('start')}~{w.get('end')} | {w.get('trading_days')} 交易日")
        for sid in bt.get("strategy_order") or list((bt.get("strategies") or {}).keys()):
            m = (bt.get("strategies") or {}).get(sid) or {}
            sharpe = m.get("sharpe")
            sharpe_txt = "N/A" if sharpe is None else f"{float(sharpe):.2f}"
            lines.append(
                f"- {m.get('label') or sid}: CAGR {_fmt_pct(m.get('cagr'), 2)} | 最大回撤 {_fmt_pct(m.get('max_drawdown'), 2)} | "
                f"波动 {_fmt_pct(m.get('annualized_volatility'), 2)} | 夏普 {sharpe_txt} | "
                f"总换手 {_fmt_pct(m.get('total_turnover'), 1)} | 交易 {m.get('trade_count')} | 成本拖累 {_fmt_pct(m.get('cost_drag'), 2)} | 期末 {m.get('ending_nav')}"
            )
    lines.append("")
    lines.append(str(payload.get("disclaimer") or DISCLAIMER))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="再平衡规则引擎（演示/JSON/HTML，不自动下单）")
    parser.add_argument("--demo", action="store_true", help="用公开演示组合 + 真实估值/历史净值跑一次并打印")
    parser.add_argument("--json", action="store_true", help="输出 JSON（含回测 benchmark 结构）")
    parser.add_argument("--html", action="store_true", help="输出自包含 HTML")
    parser.add_argument("--model", default="8a", help="回测模型 id（默认 8a，6a/8a/10a/10c/10d）")
    parser.add_argument("--new-cash", type=float, default=5000.0, help="演示新增现金（默认 5000）")
    parser.add_argument("--no-backtest", action="store_true", help="跳过回测（更快）")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not (args.demo or args.json or args.html):
        args.demo = True
    # 所有模式都使用公开演示组合，绝不读取本机私有持仓文件
    payload = build_demo_payload(new_cash=args.new_cash, include_backtest=not args.no_backtest)
    if args.model != "8a" and not args.no_backtest:
        payload["backtest"] = backtest_rebalance_rules(args.model)
    if args.html:
        sys.stdout.write(render_rebalance_rules_html(payload, standalone=True))
        sys.stdout.write("\n")
    elif args.json:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2))
        sys.stdout.write("\n")
    else:
        sys.stdout.write(format_rebalance_rules(payload) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "DEFAULT_RULES",
    "DEFAULT_RULES_PATH",
    "DEFAULT_VALUATION_PATH",
    "DEFAULT_NAV_PATH",
    "DEFAULT_MODEL_LIBRARY_PATH",
    "RULES_VERSION",
    "DISCLAIMER",
    "VALUATION_INDEX_BUCKET",
    "BUCKET_PROXY_FUND",
    "load_rebalance_rules",
    "evaluate_rebalance_rules",
    "backtest_rebalance_rules",
    "render_rebalance_rules_html",
    "build_demo_payload",
    "format_rebalance_rules",
    "main",
]
