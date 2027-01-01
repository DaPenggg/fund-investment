"""本机私有持仓记录、成本/市值计算与按模型规则的再平衡建议。

隐私边界：
- 个人持仓只通过本地 127.0.0.1 服务写入本机私有文件（默认
  ``~/.local/share/fund-investment/holdings.json``，可用环境变量
  ``FUND_INVESTMENT_HOLDINGS_FILE`` 覆盖），绝不进入静态站点构建或 public 仓库。
- 静态 Pages 的前端只在浏览器 localStorage 保存，不上传；可导出/导入 JSON/CSV。
- 模块内所有计算只基于用户录入交易与仓库内公开净值/估值/模型数据，不编造数据。
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping

DEFAULT_HOLDINGS_RELATIVE = Path(".local/share/fund-investment/holdings.json")
HOLDINGS_ENV_VAR = "FUND_INVESTMENT_HOLDINGS_FILE"
DEFAULT_MODEL_ID = "10a"
DEFAULT_MIN_DEVIATION = 0.01
DEFAULT_MIN_AMOUNT = 100.0

# 现有基金池 20 只代码（含 021550.OF 默认红利标的与备选/对比 ETF）
KNOWN_FUNDS: list[tuple[str, str]] = [
    ("021550.OF", "博时红利低波100 A"),
    ("510880", "红利ETF华泰柏瑞"),
    ("512890", "红利低波ETF华泰柏瑞"),
    ("515080", "中证红利ETF招商"),
    ("159915", "创业板ETF易方达"),
    ("588000", "科创50ETF华夏"),
    ("588080", "科创50ETF易方达"),
    ("588090", "科创50ETF华泰柏瑞"),
    ("513100", "纳指ETF国泰"),
    ("513300", "纳斯达克ETF华夏"),
    ("159941", "纳指ETF广发"),
    ("513500", "标普500ETF博时"),
    ("511010", "国债ETF国泰"),
    ("511260", "十年国债ETF国泰"),
    ("511360", "短融ETF海富通"),
    ("511220", "城投债ETF海富通"),
    ("511880", "银华日利ETF"),
    ("511990", "华宝添益ETF"),
    ("511660", "货币ETF建信"),
    ("518880", "黄金ETF华安"),
]
KNOWN_FUND_NAMES = dict(KNOWN_FUNDS)

# 代码 -> 资产桶（与各模型 sub_allocation 归一后的 canonical 桶对应）
CODE_BUCKET: dict[str, str] = {}
for _code in ("021550.OF", "510880", "512890", "515080"):
    CODE_BUCKET[_code] = "红利"
for _code in ("513100", "513300", "159941"):
    CODE_BUCKET[_code] = "纳斯达克100"
for _code in ("588000", "588080", "588090"):
    CODE_BUCKET[_code] = "科创50"
for _code in ("511010", "511260", "511360", "511220"):
    CODE_BUCKET[_code] = "债券"
for _code in ("511880", "511990", "511660"):
    CODE_BUCKET[_code] = "货币"
CODE_BUCKET.update(
    {
        "159915": "创业板指",
        "513500": "标普500",
        "518880": "黄金",
    }
)

BUCKET_DEFAULT_FUND: dict[str, str] = {
    "红利": "021550.OF 博时红利低波100 A（默认红利标的）",
    "纳斯达克100": "513100 纳指100ETF（或 513300/159941）",
    "标普500": "513500 标普500ETF",
    "创业板指": "159915 创业板ETF（仅低估时条件卫星）",
    "科创50": "588000 科创50ETF（仅低估时条件卫星）",
    "债券": "511010 国债ETF / 511260 / 511360 / 511220",
    "货币": "511880 银华日利ETF / 511990 / 511660",
    "黄金": "518880 黄金ETF（仅 10a/10c 5% 卫星）",
    "其他": "未映射资产（目标 0%，按需自行处理）",
}

BUCKET_RISK_NOTE: dict[str, str] = {
    "红利": "021550.OF 为场外联接（管理+托管 0.20%，申购 T+1 确认，赎回到账 T+1~T+3 或更长），跟踪 930955.CSI；当前红利整体高估，分批/不追高。",
    "纳斯达克100": "QDII 可能溢价/限购，场内价格可能偏离净值；按目标权重定投，不纳入机械估值均值回归。",
    "标普500": "QDII 可能溢价/限购；按目标权重定投，不纳入机械估值均值回归。",
    "创业板指": "高波动高回撤，仅估值分位 ≤30% 时条件卫星小仓配置；当前已触发。",
    "科创50": "高波动高回撤，仅估值分位 ≤30% 时条件卫星小仓配置；当前中性未触发（权重转入货币）。",
    "债券": "债券指数压舱石；票息收益，不适用 PE/PB。",
    "货币": "货币/同业存单压舱石；利息收益，不适用 PE/PB。",
    "黄金": "518880 仅 10a/10c 各 5% 小仓位避险卫星；不重仓、不追高。",
    "其他": "未映射到当前模型资产桶；目标权重 0%。",
}

CANONICAL_ALIAS = {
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


def resolve_storage_path(path: str | Path | None = None) -> Path:
    """解析本机私有持仓文件路径（测试应显式传 tempfile 或覆盖环境变量）。"""
    if path is not None:
        return Path(path).expanduser()
    env = os.environ.get(HOLDINGS_ENV_VAR) or os.environ.get("FUND_INVESTMENT_HOLDINGS_PATH")
    if env:
        return Path(env).expanduser()
    return Path.home() / DEFAULT_HOLDINGS_RELATIVE


def _safe_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    return num


def _load_csv_latest_nav(path: Path, value_column: str = "nav") -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            fields = reader.fieldnames or []
            for row in reader:
                if "date" not in row:
                    continue
                date = str(row.get("date") or "").strip()
                if "fund_code" in fields and "fund_code" in row:
                    code = str(row.get("fund_code") or "").strip()
                    nav = _safe_float(row.get(value_column))
                    if code and date and nav is not None and nav > 0:
                        prev = out.get(code)
                        if prev is None or date >= prev["date"]:
                            out[code] = {
                                "nav": nav,
                                "date": date,
                                "source": f"{path.name}",
                            }
                else:
                    nav = _safe_float(row.get(value_column)) or _safe_float(row.get("unit_nav"))
                    if date and nav is not None and nav > 0:
                        out["021550.OF"] = {
                            "nav": nav,
                            "date": date,
                            "source": f"{path.name}（021550.OF 真实净值）",
                        }
    except (OSError, csv.Error):
        return out
    return out


def load_nav_catalog(*, root: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """加载公开最新净值表：同花顺快照 > 021550.OF 真实净值 CSV > sample_nav 回退。"""
    base = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    data_dir = base / "data"
    catalog: dict[str, dict[str, Any]] = {}
    # 1) 同花顺 MCP 真实最新单位净值（19 只 ETF）
    snap_path = data_dir / "hithink_nav_snapshot.json"
    if snap_path.exists():
        try:
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            for item in snap.get("items") or []:
                if not isinstance(item, Mapping):
                    continue
                if str(item.get("status") or "ok") != "ok":
                    continue
                code = str(item.get("fund_code") or "").strip()
                nav = _safe_float(item.get("unit_nav"))
                if not code or nav is None or nav <= 0:
                    continue
                catalog[code] = {
                    "nav": nav,
                    "date": str(item.get("nav_date_iso") or snap.get("as_of") or ""),
                    "name": str(item.get("name") or KNOWN_FUND_NAMES.get(code, code)),
                    "source": "同花顺 MCP 最新单位净值快照",
                }
        except (OSError, json.JSONDecodeError):
            pass
    # 2) 021550.OF 真实单位净值 CSV（同花顺）
    fund_nav = _load_csv_latest_nav(data_dir / "fund_021550_nav.csv", "unit_nav")
    for code, info in fund_nav.items():
        if code not in catalog or code == "021550.OF":
            catalog[code] = {
                "nav": info["nav"],
                "date": info["date"],
                "name": KNOWN_FUND_NAMES.get(code, code),
                "source": "同花顺 MCP / 021550.OF 真实净值 CSV（unit_nav）",
            }
    # 3) 补充/回退：sample_nav.csv 最新净值（仅对仍缺失的代码）
    sample_nav = _load_csv_latest_nav(data_dir / "sample_nav.csv", "nav")
    for code, info in sample_nav.items():
        if code not in catalog:
            catalog[code] = {
                "nav": info["nav"],
                "date": info["date"],
                "name": KNOWN_FUND_NAMES.get(code, code),
                "source": "sample_nav.csv（最近可得净值）",
            }
    return catalog


def _today_iso() -> str:
    return _dt.date.today().isoformat()


def normalize_transaction(
    raw: Mapping[str, Any],
    nav_catalog: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """规范化并计算单条买入记录（份额/费用/成本；不编造净值）。"""
    catalog = nav_catalog if isinstance(nav_catalog, Mapping) else load_nav_catalog()
    date_raw = str(raw.get("date") or "").strip()
    if date_raw:
        try:
            date = _dt.date.fromisoformat(date_raw[:10]).isoformat()
        except ValueError as exc:
            raise ValueError(f"买入日期格式应为 YYYY-MM-DD: {date_raw}") from exc
    else:
        date = _today_iso()
    code = str(raw.get("code") or "").strip()
    name_input = str(raw.get("name") or "").strip()
    if not code and name_input:
        # 允许只填名称：反查代码
        for c, n in KNOWN_FUNDS:
            if name_input.lower() in (c.lower(), n.lower()) or name_input == n:
                code = c
                break
    if not code:
        raise ValueError("请填写基金代码（或从基金池选择）")
    name = name_input or KNOWN_FUND_NAMES.get(code, code)
    catalog_entry = catalog.get(code) if isinstance(catalog.get(code), Mapping) else None
    catalog_nav = _safe_float(catalog_entry.get("nav")) if catalog_entry else None
    catalog_date = str(catalog_entry.get("date") or "") if catalog_entry else ""

    amount_in = _safe_float(raw.get("amount"))
    shares_in = _safe_float(raw.get("shares"))
    nav_in = _safe_float(raw.get("nav"))
    fee_rate = _safe_float(raw.get("fee_rate"), 0.0) or 0.0
    if fee_rate < 0:
        raise ValueError("申购费率不能为负数")
    note = str(raw.get("note") or "").strip()[:200]

    nav_used = nav_in if (nav_in is not None and nav_in > 0) else catalog_nav
    nav_date = ""
    nav_source = ""
    if nav_in is not None and nav_in > 0:
        nav_date = str(raw.get("nav_date") or date)
        nav_source = "用户录入净值"
    elif catalog_nav is not None:
        nav_date = catalog_date
        nav_source = str(catalog_entry.get("source") or "本地最新净值")

    amount = amount_in if amount_in is not None else None
    shares = shares_in if (shares_in is not None and shares_in > 0) else None
    if shares is None and amount is not None and nav_used is not None and nav_used > 0:
        shares = amount / nav_used
    if amount is None and shares is not None and nav_used is not None and nav_used > 0:
        amount = shares * nav_used
    if amount is None:
        amount = 0.0
    if amount < 0:
        raise ValueError("买入金额不能为负数")
    if shares is not None and shares < 0:
        raise ValueError("持有份额不能为负数")
    fee_rate = max(0.0, min(100.0, fee_rate))
    fee = amount * fee_rate / 100.0
    cost = amount + fee
    warnings: list[str] = []
    if nav_used is None or nav_used <= 0:
        warnings.append("缺少该基金最新净值：请填写份额或最新净值（不编造净值），当前市值无法计算")
    if shares is None or shares <= 0:
        warnings.append("缺少持有份额：请输入金额/份额/净值")
    tx_id = str(raw.get("id") or "").strip()
    if not tx_id:
        tx_id = f"tx-{date.replace('-', '')}-{abs(hash((code, date, amount, shares))) % 1000000:06d}"
    return {
        "id": tx_id,
        "date": date,
        "code": code,
        "name": name,
        "amount": round(amount, 2),
        "shares": round(shares, 6) if shares is not None else None,
        "nav": round(nav_used, 6) if nav_used is not None else None,
        "nav_date": nav_date,
        "nav_source": nav_source,
        "fee_rate": round(fee_rate, 4),
        "fee": round(fee, 2),
        "cost": round(cost, 2),
        "note": note,
        "warnings": warnings,
    }


def normalize_transactions(
    transactions: Iterable[Mapping[str, Any]],
    nav_catalog: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    catalog = nav_catalog if isinstance(nav_catalog, Mapping) else load_nav_catalog()
    out: list[dict[str, Any]] = []
    for idx, raw in enumerate(transactions):
        if not isinstance(raw, Mapping):
            raise ValueError(f"第 {idx + 1} 条记录不是对象")
        out.append(normalize_transaction(raw, catalog))
    return out


def load_holdings(path: str | Path | None = None) -> dict[str, Any]:
    storage = resolve_storage_path(path)
    if not storage.exists():
        return {"schema_version": 1, "transactions": []}
    try:
        data = json.loads(storage.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"持仓文件读取失败: {exc}") from exc
    if isinstance(data, list):
        return {"schema_version": 1, "transactions": data}
    if not isinstance(data, dict) or not isinstance(data.get("transactions"), list):
        raise ValueError("持仓文件格式错误：需要 transactions 列表")
    return {"schema_version": int(data.get("schema_version") or 1), "transactions": data["transactions"]}


def save_holdings(
    transactions: Iterable[Mapping[str, Any]],
    path: str | Path | None = None,
    *,
    nav_catalog: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """校验并原子写入本机私有文件（0600）；不触碰 public 构建。"""
    storage = resolve_storage_path(path)
    catalog = nav_catalog if isinstance(nav_catalog, Mapping) else load_nav_catalog()
    normalized = normalize_transactions(transactions, catalog)
    storage.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(storage.parent, 0o700)
    except OSError:
        pass
    payload = {
        "schema_version": 1,
        "updated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "transactions": normalized,
    }
    fd, tmp_name = tempfile.mkstemp(prefix="holdings-", suffix=".json", dir=str(storage.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        try:
            os.chmod(tmp_name, 0o600)
        except OSError:
            pass
        os.replace(tmp_name, storage)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    try:
        os.chmod(storage, 0o600)
    except OSError:
        pass
    return normalized


def transactions_from_json_text(text: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 解析失败: {exc}") from exc
    if isinstance(data, list):
        return [dict(item) for item in data if isinstance(item, Mapping)]
    if isinstance(data, Mapping) and isinstance(data.get("transactions"), list):
        return [dict(item) for item in data["transactions"] if isinstance(item, Mapping)]
    raise ValueError("JSON 需要是交易列表或包含 transactions 数组的对象")


def transactions_from_csv_text(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    out: list[dict[str, Any]] = []
    for row in reader:
        if not any(str(v or "").strip() for v in row.values()):
            continue
        out.append(
            {
                "date": row.get("date") or row.get("买入日期") or "",
                "code": row.get("code") or row.get("fund_code") or row.get("基金代码") or "",
                "name": row.get("name") or row.get("基金名称") or "",
                "amount": row.get("amount") or row.get("金额") or None,
                "shares": row.get("shares") or row.get("份额") or None,
                "nav": row.get("nav") or row.get("净值") or None,
                "fee_rate": row.get("fee_rate") or row.get("费率") or 0,
                "note": row.get("note") or row.get("备注") or "",
                "id": row.get("id") or "",
            }
        )
    return out


def transactions_to_csv_text(transactions: Iterable[Mapping[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["date", "code", "name", "amount", "shares", "nav", "nav_date", "fee_rate", "fee", "cost", "note", "id"]
    )
    for tx in transactions:
        writer.writerow(
            [
                tx.get("date", ""),
                tx.get("code", ""),
                tx.get("name", ""),
                tx.get("amount", ""),
                tx.get("shares", ""),
                tx.get("nav", ""),
                tx.get("nav_date", ""),
                tx.get("fee_rate", ""),
                tx.get("fee", ""),
                tx.get("cost", ""),
                tx.get("note", ""),
                tx.get("id", ""),
            ]
        )
    return buf.getvalue()


def _model_targets(
    model_id: str,
    models: list[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, float], dict[str, Any], list[str]]:
    prepared: list[Mapping[str, Any]] = []
    if models:
        for model in models:
            if "effective_sub_allocation" not in model or "valuation_conditions" not in model:
                try:
                    from .valuation import apply_valuation_to_model

                    model = apply_valuation_to_model(model)
                except Exception:
                    pass
            prepared.append(model)
    else:
        try:
            from .model_portfolios import load_model_library

            prepared = list(load_model_library().get("models", []))
        except Exception:
            prepared = []
    selected = None
    for model in prepared:
        if str(model.get("id")) == str(model_id):
            selected = model
            break
    if selected is None and prepared:
        selected = prepared[0]
        model_id = str(selected.get("id") or model_id)
    if selected is None:
        return {}, {"id": model_id, "name": model_id}, []
    sub = selected.get("effective_sub_allocation") or selected.get("sub_allocation") or {}
    targets: dict[str, float] = {}
    for key, weight in sub.items():
        try:
            w = float(weight)
        except (TypeError, ValueError):
            continue
        if w <= 1e-12:
            continue
        bucket = CANONICAL_ALIAS.get(str(key), str(key))
        targets[bucket] = targets.get(bucket, 0.0) + w
    conditions: list[str] = []
    for cond in selected.get("valuation_conditions") or []:
        if not isinstance(cond, Mapping):
            continue
        try:
            pct = float(cond.get("percentile")) * 100
            threshold = float(cond.get("threshold")) * 100
            eff = float(cond.get("effective_weight")) * 100
        except (TypeError, ValueError):
            continue
        moved = cond.get("moved_to")
        conditions.append(
            f"{cond.get('index_name') or cond.get('sub_key')}：{cond.get('state') or '-'}"
            f"（分位 {pct:.1f}% / 阈值 ≤{threshold:.0f}%，实际 {eff:.0f}%"
            + (f"，转入{moved}" if moved else "")
            + "）"
        )
    meta = {
        "id": str(selected.get("id") or model_id),
        "name": str(selected.get("name") or ""),
        "risk": str(selected.get("risk_level") or ""),
        "target": selected.get("target_annual_return"),
        "conditions": conditions,
        "targets": targets,
    }
    return targets, meta, conditions


def evaluate_holdings(
    transactions: Iterable[Mapping[str, Any]] | None = None,
    *,
    model_id: str = DEFAULT_MODEL_ID,
    models: list[Mapping[str, Any]] | None = None,
    nav_catalog: Mapping[str, Mapping[str, Any]] | None = None,
    added_cash: float = 0.0,
    min_deviation: float = DEFAULT_MIN_DEVIATION,
    min_amount: float = DEFAULT_MIN_AMOUNT,
) -> dict[str, Any]:
    """计算持仓成本/市值/盈亏、资产桶映射与按模型目标权重的再平衡建议。"""
    catalog = nav_catalog if isinstance(nav_catalog, Mapping) else load_nav_catalog()
    raw_txs = list(transactions or [])
    warnings: list[str] = []
    normalized: list[dict[str, Any]] = []
    for idx, raw in enumerate(raw_txs):
        if not isinstance(raw, Mapping):
            continue
        try:
            tx = normalize_transaction(raw, catalog)
        except ValueError as exc:
            warnings.append(f"第 {idx + 1} 条记录无效：{exc}")
            continue
        normalized.append(tx)
        for warning in tx.get("warnings") or []:
            warnings.append(f"{tx.get('date')} {tx.get('code')}: {warning}")

    positions: dict[str, dict[str, Any]] = {}
    for tx in normalized:
        code = tx["code"]
        pos = positions.setdefault(
            code,
            {
                "code": code,
                "name": tx.get("name") or KNOWN_FUND_NAMES.get(code, code),
                "shares": 0.0,
                "cost": 0.0,
                "amount": 0.0,
                "fee": 0.0,
                "last_tx_nav": None,
                "last_tx_nav_date": "",
                "tx_count": 0,
            },
        )
        if tx.get("shares"):
            pos["shares"] += float(tx["shares"] or 0.0)
        pos["cost"] += float(tx.get("cost") or 0.0)
        pos["amount"] += float(tx.get("amount") or 0.0)
        pos["fee"] += float(tx.get("fee") or 0.0)
        pos["tx_count"] += 1
        if tx.get("nav"):
            pos["last_tx_nav"] = float(tx["nav"])
            pos["last_tx_nav_date"] = str(tx.get("nav_date") or tx.get("date") or "")
    added_cash_val = max(0.0, _safe_float(added_cash, 0.0) or 0.0)

    # 用最新公开净值计算市值（缺失时回退最近录入净值并标注，不编造）
    total_market_value = 0.0
    for code, pos in positions.items():
        entry = catalog.get(code) if isinstance(catalog.get(code), Mapping) else None
        if entry and _safe_float(entry.get("nav")) and float(entry["nav"]) > 0:
            nav = float(entry["nav"])
            nav_date = str(entry.get("date") or "")
            nav_source = str(entry.get("source") or "本地最新净值")
            name_from_catalog = str(entry.get("name") or "")
            if name_from_catalog and (not pos["name"] or pos["name"] == code):
                pos["name"] = name_from_catalog
        elif pos.get("last_tx_nav"):
            nav = float(pos["last_tx_nav"])
            nav_date = str(pos.get("last_tx_nav_date") or "")
            nav_source = "最近录入净值（非最新行情，请手动更新）"
            warnings.append(f"{code} 缺少最新公开净值，暂用最近录入净值 {nav}（{nav_date}），请核对最新净值/份额")
        else:
            nav = None
            nav_date = ""
            nav_source = "缺少净值"
            warnings.append(f"{code} 缺少最新净值与录入净值，无法计算市值；请填写最新净值或份额")
        pos["latest_nav"] = nav
        pos["nav_date"] = nav_date
        pos["nav_source"] = nav_source
        shares = float(pos.get("shares") or 0.0)
        pos["market_value"] = round(shares * nav, 2) if nav is not None else None
        if pos["market_value"] is not None:
            total_market_value += pos["market_value"]
        pos["cost"] = round(pos["cost"], 2)
        pos["amount"] = round(pos["amount"], 2)
        pos["fee"] = round(pos["fee"], 2)
        pos["shares"] = round(shares, 6)
        pos["bucket"] = CODE_BUCKET.get(code, "其他")
        pos["pnl"] = round(pos["market_value"] - pos["cost"], 2) if pos["market_value"] is not None else None
        pos["pnl_pct"] = (
            (pos["pnl"] / pos["cost"] * 100.0)
            if pos["pnl"] is not None and pos["cost"] > 0
            else None
        )
        pos["missing_nav"] = nav is None
    total_value = total_market_value + added_cash_val
    for pos in positions.values():
        mv = pos.get("market_value")
        pos["current_weight"] = (mv / total_value) if (mv is not None and total_value > 0) else 0.0

    targets, meta, conditions = _model_targets(model_id, models)
    buckets: list[str] = []
    for key in list(targets.keys()) + list(CODE_BUCKET.values()):
        if key not in buckets and (key in targets or any(p["bucket"] == key for p in positions.values())):
            buckets.append(key)
    for pos in positions.values():
        if pos["bucket"] not in buckets:
            buckets.append(pos["bucket"])

    bucket_map: dict[str, dict[str, Any]] = {}
    for bucket in buckets:
        held = [p for p in positions.values() if p["bucket"] == bucket]
        current_value = sum((p["market_value"] or 0.0) for p in held)
        cost_value = sum(p["cost"] for p in held)
        target_weight = float(targets.get(bucket, 0.0))
        current_weight = (current_value / total_value) if total_value > 0 else 0.0
        target_value = total_value * target_weight
        raw_diff = target_value - current_value
        deviation = current_weight - target_weight
        if (abs(deviation) < min_deviation) or (abs(raw_diff) < min_amount):
            action = "hold"
            diff = 0.0
            reason = f"偏离 {deviation * 100:+.1f}% / 差额 {raw_diff:,.2f} 元在阈值（<{min_deviation * 100:.0f}% 或 <{min_amount:.0f} 元）内 → 不动"
        elif raw_diff > 0:
            action = "buy"
            diff = raw_diff
            reason = f"低配 {abs(deviation) * 100:.1f}% → 买入约 {raw_diff:,.2f} 元"
        else:
            action = "sell"
            diff = raw_diff
            reason = f"超配 {abs(deviation) * 100:.1f}% → 卖出约 {abs(raw_diff):,.2f} 元"
        hint = BUCKET_DEFAULT_FUND.get(bucket, "")
        if action == "buy" and bucket in ("红利", "纳斯达克100", "标普500", "创业板指", "科创50", "债券", "货币", "黄金"):
            pass
        bucket_map[bucket] = {
            "bucket": bucket,
            "target_weight": target_weight,
            "current_weight": current_weight,
            "target_value": round(target_value, 2),
            "current_value": round(current_value, 2),
            "cost": round(cost_value, 2),
            "raw_diff": round(raw_diff, 2),
            "diff": round(diff, 2),
            "deviation": deviation,
            "deviation_pct_points": round(deviation * 100, 2),
            "action": action,
            "action_label": {"buy": "买入", "sell": "卖出", "hold": "不动"}[action],
            "reason": reason,
            "fund_hint": hint,
            "risk_note": BUCKET_RISK_NOTE.get(bucket, ""),
            "held_codes": [p["code"] for p in held],
        }

    total_cost = round(sum(p["cost"] for p in positions.values()), 2)
    total_pnl = round(total_market_value - total_cost, 2)
    total_pnl_pct = (total_pnl / total_cost * 100.0) if total_cost > 0 else None
    return {
        "model": meta,
        "conditions": conditions,
        "transactions": normalized,
        "positions": list(positions.values()),
        "buckets": list(bucket_map.values()),
        "summary": {
            "total_cost": total_cost,
            "total_market_value": round(total_market_value, 2),
            "added_cash": round(added_cash_val, 2),
            "total_value": round(total_value, 2),
            "total_pnl": total_pnl,
            "total_pnl_pct": round(total_pnl_pct, 2) if total_pnl_pct is not None else None,
            "position_count": len(positions),
            "tx_count": len(normalized),
            "min_deviation": min_deviation,
            "min_amount": min_amount,
        },
        "warnings": warnings,
    }


__all__ = [
    "KNOWN_FUNDS",
    "KNOWN_FUND_NAMES",
    "CODE_BUCKET",
    "BUCKET_DEFAULT_FUND",
    "HOLDINGS_ENV_VAR",
    "DEFAULT_MODEL_ID",
    "resolve_storage_path",
    "load_nav_catalog",
    "normalize_transaction",
    "normalize_transactions",
    "load_holdings",
    "save_holdings",
    "transactions_from_json_text",
    "transactions_from_csv_text",
    "transactions_to_csv_text",
    "evaluate_holdings",
]
