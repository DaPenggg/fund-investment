"""基金对账单导入：来源识别、容错解析、净持仓重建与 HTML 导入段。

支持支付宝/蚂蚁财富基金对账单、天天基金交易记录/对账单，以及通用 CSV/TSV/粘贴文本。
隐私边界：解析只在内存中进行；本模块不写入任何用户对账单内容到仓库/日志/公开页。
浏览器端解析（``render_import_section_html`` 内嵌 JS）只读写当前浏览器 localStorage，
不上传服务器；本地仪表盘可选调用现有 ``/api/holdings`` 写入本机私有文件（0600）。

成本口径（净持仓重建）：
- 卖出采用**移动加权平均成本法**：卖出时按当前平均成本结转成本，差额计入已实现盈亏。
- 买入/申购/定投：份额增加，成本增加「确认金额 + 手续费」。
- 红利再投资：份额增加，成本增加分红金额（分红再投入，视为新增投入成本）；同时累计分红。
- 现金分红：不增加份额、不计入持仓市值、不冲减成本，只单独累计到 ``dividends``。
- 转换/拆分/未识别业务：不猜测处理，明确列入 ``excluded`` 并给出 warning。
- 不允许负份额：未持有却卖出或卖出超过持有份额的异常行会被忽略并报警。
"""

from __future__ import annotations

import csv
import datetime as _dt
import html
import io
import json
import math
import re
from typing import Any, Iterable, Mapping

from .holdings import CODE_BUCKET, KNOWN_FUNDS, KNOWN_FUND_NAMES

STATEMENT_HOLDINGS_NOTE = "由对账单导入（净持仓，已核对）"
HOLDINGS_LS_KEY = "fund-investment-holdings-v1"

SOURCE_LABELS = {
    "alipay": "支付宝 / 蚂蚁财富",
    "eastmoney": "天天基金 / 东方财富",
    "generic": "通用 CSV / TSV / 粘贴文本",
    "unknown": "未识别",
}

# 表头别名（去空格/单位后精确匹配；按优先级排列）
COLUMN_ALIASES: dict[str, list[str]] = {
    "date": [
        "确认日期", "交易日期", "成交时间", "确认时间", "交易时间", "申请日期",
        "成交日期", "日期", "申请时间", "业务日期", "发生日期",
    ],
    "code": ["基金代码", "产品代码", "基金编号", "代码", "fundcode", "code"],
    "name": ["基金名称", "产品名称", "基金简称", "名称", "fundname", "name"],
    "action": [
        "业务类型", "交易类型", "业务名称", "交易动作", "业务", "类型", "操作",
        "action", "type", "业务说明",
    ],
    "amount": [
        "确认金额", "交易金额", "成交金额", "发生金额", "申购金额", "赎回金额",
        "金额", "金额元", "amount",
    ],
    "shares": [
        "确认份额", "交易份额", "成交份额", "发生份额", "份额", "确认份额份",
        "shares", "share",
    ],
    "nav": [
        "确认净值", "单位净值", "成交净值", "基金净值", "净值", "nav",
    ],
    "fee": [
        "手续费", "交易费", "费用", "佣金", "服务费", "申购费", "赎回费", "fee",
    ],
    "status": [
        "交易状态", "确认状态", "业务状态", "状态", "status",
    ],
}

# 兼容基金池名称反查（对账单可能只给名称或简称）
_NAME_TO_CODE: dict[str, str] = {}
for _code, _name in KNOWN_FUNDS:
    _NAME_TO_CODE[_name] = _code
    _NAME_TO_CODE[_name.replace(" ", "")] = _code
_NAME_TO_CODE.update(
    {
        "博时中证红利低波动100ETF联接A": "021550.OF",
        "博时中证红利低波动100ETF联接A类": "021550.OF",
        "博时红利低波100A": "021550.OF",
        "标普500ETF博时": "513500",
        "纳指ETF国泰": "513100",
    }
)


# ---------------------------------------------------------------------------
# 基础清洗工具
# ---------------------------------------------------------------------------

def _decode_text(text: str | bytes, encoding_hint: str | None = None) -> tuple[str, str]:
    """把文本/字节解码为 str；支付宝导出常见 GBK/GB18030，兼容 BOM。"""
    if isinstance(text, str):
        enc = encoding_hint or "utf-8"
        if text.startswith("\ufeff"):
            return text.lstrip("\ufeff"), "utf-8-sig"
        return text, enc
    if not isinstance(text, (bytes, bytearray)):
        raise TypeError("text 需要是 str 或 bytes")
    raw = bytes(text)
    candidates: list[str] = []
    if encoding_hint:
        candidates.append(encoding_hint)
    if raw.startswith(b"\xef\xbb\xbf"):
        candidates.append("utf-8-sig")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates.extend(["utf-16", "utf-16-le", "utf-16-be"])
    candidates.extend(["utf-8-sig", "gb18030", "gbk", "utf-8"])
    tried: list[str] = []
    for enc in candidates:
        if enc in tried:
            continue
        tried.append(enc)
        try:
            return raw.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace").lstrip("\ufeff"), "utf-8(replace)"


def _clean_header_cell(value: Any) -> str:
    text = str(value or "").strip().replace("\ufeff", "")
    text = re.sub(r"\s+", "", text)
    text = text.replace("（", "(").replace("）", ")")
    # 去掉括号单位，如 金额(元) / 份额(份) / 净值(人民币)
    text = re.sub(r"\((?:元|份|人民币|人民币元|RMB|CNY)\)", "", text, flags=re.I)
    text = text.replace("\n", "").replace("\r", "")
    return text.lower()


def _map_columns(headers: Iterable[str]) -> dict[str, int | None]:
    """把原始表头映射到标准字段 -> 列下标。"""
    normalized = [_clean_header_cell(h) for h in headers]
    mapping: dict[str, int | None] = {}
    used: set[int] = set()
    for field, aliases in COLUMN_ALIASES.items():
        found: int | None = None
        alias_norm = [_clean_header_cell(a) for a in aliases]
        # 先精确匹配，再对较长别名做前缀/包含匹配（避免「持有收益」误配金额）
        for idx, head in enumerate(normalized):
            if idx in used or not head:
                continue
            if head in alias_norm:
                found = idx
                break
        if found is None:
            for idx, head in enumerate(normalized):
                if idx in used or not head:
                    continue
                for al in alias_norm:
                    if len(al) >= 4 and (head.startswith(al) or al in head):
                        found = idx
                        break
                if found is not None:
                    break
        mapping[field] = found
        if found is not None:
            used.add(found)
    return mapping


def _parse_number(value: Any, *, allow_percent: bool = False) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    text = str(value).strip()
    if not text or text in ("-", "--", "—", "——", "N/A", "n/a", "无", "/"):
        return None
    text = text.replace("\u00a0", " ").strip()
    text = text.replace("¥", "").replace("￥", "").replace("元", "")
    text = text.replace("人民币", "").replace("份", "").replace(",", "").replace("，", "")
    text = text.replace(" ", "")
    is_pct = text.endswith("%")
    if is_pct:
        if not allow_percent:
            return None
        text = text[:-1]
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]
    if text.startswith("+"):
        text = text[1:]
    if text.endswith("-") and len(text) > 1:
        negative = True
        text = text[:-1]
    try:
        num = float(text)
    except ValueError:
        return None
    if not math.isfinite(num):
        return None
    if is_pct:
        num = num / 100.0
    return -abs(num) if negative else num


def _normalize_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text or text in ("-", "--", "—"):
        return None
    text = text.replace("年", "-").replace("月", "-").replace("日", " ")
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if not m:
        m = re.search(r"(\d{4})(\d{2})(\d{2})", text)
    if not m:
        return None
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return None


def _normalize_fund_code(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    # 全角数字转半角
    text = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    has_of = bool(re.search(r"(?i)(?:\.of\b|\bof\s*\d{6}|^of)", text))
    digits = re.search(r"(\d{6})", text)
    if not digits:
        return ""
    code = digits.group(1)
    # 统一基金池内代码：021550 / 021550.OF 视为同一只基金
    if code in KNOWN_FUND_NAMES:
        return code
    if f"{code}.OF" in KNOWN_FUND_NAMES:
        return f"{code}.OF"
    if has_of or re.search(r"(?i)\.of$", text):
        return f"{code}.OF"
    return code


def _classify_action(value: Any) -> tuple[str, bool, str]:
    """返回 (action, is_reinvest, normalized_text)。"""
    text = re.sub(r"\s+", "", str(value or "").strip())
    low = text.lower()
    if any(k in text for k in ("转换",)):
        return "convert", False, text
    if any(k in text for k in ("分红", "红利", "股息", "收益分配", "派息")):
        reinvest = any(k in text for k in ("再投资", "再投", "红利转投", "转投", "份额"))
        return "dividend", reinvest, text
    if any(k in text for k in ("赎回", "卖出", "变现")):
        return "sell", False, text
    if any(k in text for k in ("买入", "申购", "认购", "定投", "定期定额", "定期投资", "转入", "追加")):
        return "buy", False, text
    if any(k in text for k in ("拆分", "折算", "份额调整", "红利发放")):
        return "other", False, text
    if any(k in low for k in ("buy", "purchase", "subscribe")):
        return "buy", False, text
    if any(k in low for k in ("sell", "redeem")):
        return "sell", False, text
    if any(k in low for k in ("dividend",)):
        return "dividend", False, text
    if any(k in low for k in ("convert", "switch")):
        return "convert", False, text
    return "other", False, text


def _detect_delimiter(line: str) -> str:
    if line.count("\t") >= line.count(",") and "\t" in line:
        return "\t"
    if line.count(";") > line.count(",") and ";" in line:
        return ";"
    return ","


def _find_header_row(text: str) -> tuple[int | None, list[str], str, dict[str, int | None]]:
    lines = text.splitlines()
    for idx, line in enumerate(lines[:80]):
        if not line.strip():
            continue
        delim = _detect_delimiter(line)
        try:
            cells = next(csv.reader([line], delimiter=delim))
        except csv.Error:
            continue
        cells = [str(c).strip() for c in cells]
        mapping = _map_columns(cells)
        recognized = sum(1 for v in mapping.values() if v is not None)
        if recognized >= 2 and (
            mapping.get("date") is not None
            or mapping.get("code") is not None
            or mapping.get("name") is not None
        ):
            return idx, cells, delim, mapping
    return None, [], ",", {k: None for k in COLUMN_ALIASES}


def _detect_source_decoded(text: str) -> str:
    low = text.lower()
    alipay_markers = ("支付宝", "蚂蚁财富", "蚂蚁基金", "余额宝", "alipay")
    east_markers = ("天天基金", "东方财富", "eastmoney", "1234567")
    a_score = sum(3 for m in alipay_markers if m in low)
    e_score = sum(3 for m in east_markers if m in low)
    if "交易分类" in low and "商品说明" in low:
        a_score += 1
    if "基金交易对账单" in low or "月度数据" in low:
        e_score += 1
    _, headers, _, mapping = _find_header_row(text)
    normalized_headers = {_clean_header_cell(h) for h in headers}
    if normalized_headers & {"支付宝交易号", "商家订单号", "交易号"}:
        a_score += 4
    if any("拼音" in h for h in normalized_headers):
        e_score += 3
    if a_score > 0 and a_score >= e_score:
        return "alipay"
    if e_score > 0 and e_score > a_score:
        return "eastmoney"
    if sum(1 for v in mapping.values() if v is not None) >= 2:
        return "generic"
    return "unknown"


def detect_statement_source(text: str | bytes, encoding_hint: str | None = None) -> str:
    """识别对账单来源：'alipay' | 'eastmoney' | 'generic' | 'unknown'。"""
    decoded, _ = _decode_text(text, encoding_hint)
    return _detect_source_decoded(decoded)


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------

def parse_statement_text(
    text: str | bytes,
    *,
    source: str | None = None,
    encoding_hint: str | None = None,
) -> dict[str, Any]:
    """容错解析对账单文本，返回标准化交易列表（不写文件、不打日志）。

    返回::

        {
          "source": "alipay|eastmoney|generic|unknown",
          "encoding": "utf-8|gbk|gb18030|...",
          "transactions": [{date, code, name, action, amount, shares, nav, fee,
                            raw_status, raw}],
          "warnings": [{row, reason}],
          "skipped_count": int,
          "detected_columns": {canonical: original_header_or_None},
        }
    """
    decoded, encoding = _decode_text(text, encoding_hint)
    decoded = decoded.lstrip("\ufeff")
    detected = _detect_source_decoded(decoded)
    if source and source in ("alipay", "eastmoney", "generic"):
        src = source
    elif source == "unknown":
        src = "unknown"
    else:
        src = detected

    header_idx, headers, delimiter, mapping = _find_header_row(decoded)
    detected_columns: dict[str, str | None] = {
        field: (headers[idx] if idx is not None and idx < len(headers) else None)
        for field, idx in mapping.items()
    }
    warnings: list[dict[str, Any]] = []
    transactions: list[dict[str, Any]] = []
    skipped_count = 0
    if header_idx is None:
        warnings.append(
            {
                "row": 1,
                "reason": "未识别到对账单表头（需要日期/基金代码或名称、业务类型、金额/份额/净值等列）",
            }
        )
        return {
            "source": src,
            "encoding": encoding,
            "transactions": [],
            "warnings": warnings,
            "skipped_count": 0,
            "detected_columns": detected_columns,
        }

    lines = decoded.splitlines()
    data_text = "\n".join(lines[header_idx:])
    reader = csv.reader(io.StringIO(data_text), delimiter=delimiter)
    try:
        next(reader)  # header
    except StopIteration:
        pass

    idx_date = mapping.get("date")
    idx_code = mapping.get("code")
    idx_name = mapping.get("name")
    idx_action = mapping.get("action")
    idx_amount = mapping.get("amount")
    idx_shares = mapping.get("shares")
    idx_nav = mapping.get("nav")
    idx_fee = mapping.get("fee")
    idx_status = mapping.get("status")

    def cell(row: list[str], idx: int | None) -> str:
        if idx is None or idx < 0 or idx >= len(row):
            return ""
        return str(row[idx] or "").strip()

    for row in reader:
        line_no = header_idx + reader.line_num
        cells = [str(c or "").strip() for c in row]
        if not any(cells):
            continue
        joined = "|".join(cells)
        if re.match(r"^[\s\-_=—=*#.]+$", joined):
            continue
        first_nonempty = next((c for c in cells if c), "")
        if first_nonempty.startswith(("注：", "注:", "说明：", "说明:", "备注：", "备注:")):
            skipped_count += 1
            continue
        date_raw = cell(row, idx_date)
        code_raw = cell(row, idx_code)
        name_raw = cell(row, idx_name)
        action_raw = cell(row, idx_action)
        has_core = bool(date_raw or code_raw or name_raw)
        if not has_core and any(k in joined for k in ("合计", "总计", "汇总", "小计")):
            skipped_count += 1
            continue
        if any(date_raw.startswith(k) or code_raw.startswith(k) for k in ("合计", "总计", "汇总", "小计")):
            skipped_count += 1
            continue
        if not date_raw and not code_raw and not name_raw and not action_raw:
            skipped_count += 1
            continue

        raw_status = cell(row, idx_status)
        status_text = raw_status.replace(" ", "")
        if status_text and any(k in status_text for k in ("失败", "撤单", "撤销", "已撤", "无效", "拒绝", "关闭", "未成交")):
            warnings.append({"row": line_no, "reason": f"交易状态为「{raw_status}」，非有效成交，已跳过"})
            skipped_count += 1
            continue
        if status_text and any(k in status_text for k in ("待确认", "处理中", "确认中", "未确认", "在途")):
            warnings.append({"row": line_no, "reason": f"交易状态为「{raw_status}」，尚未确认，已跳过"})
            skipped_count += 1
            continue

        date = _normalize_date(date_raw)
        code = _normalize_fund_code(code_raw)
        name = name_raw.strip()
        if not code and name:
            code = _NAME_TO_CODE.get(name) or _NAME_TO_CODE.get(name.replace(" ", ""), "")
        if date is None or not code:
            reason = []
            if date is None:
                reason.append(f"日期无法解析({date_raw or '空'})")
            if not code:
                reason.append(f"基金代码缺失/非法({code_raw or name_raw or '空'})")
            warnings.append({"row": line_no, "reason": "，".join(reason) + "，已跳过"})
            skipped_count += 1
            continue

        action, is_reinvest, action_text = _classify_action(action_raw)
        if not name:
            name = KNOWN_FUND_NAMES.get(code, code)
        amount = _parse_number(cell(row, idx_amount))
        shares = _parse_number(cell(row, idx_shares))
        nav = _parse_number(cell(row, idx_nav))
        fee = _parse_number(cell(row, idx_fee))
        # 方向由业务类型决定：买卖/赎回金额份额统一取绝对值，避免账面符号差异
        if amount is not None:
            amount = abs(amount)
        if shares is not None:
            shares = abs(shares)
        if nav is not None:
            nav = abs(nav)
        if fee is not None:
            fee = abs(fee)
        if action == "other":
            warnings.append({"row": line_no, "reason": f"业务类型「{action_raw or '空'}」未识别，标记为 other，净持仓重建时将被排除"})

        raw_map: dict[str, Any] = {}
        for i, h in enumerate(headers):
            if h:
                raw_map[h] = cells[i] if i < len(cells) else ""
        raw_map["_line"] = line_no
        tx = {
            "date": date,
            "code": code,
            "name": name,
            "action": action,
            "amount": round(amount, 2) if amount is not None else None,
            "shares": round(shares, 6) if shares is not None else None,
            "nav": round(nav, 6) if nav is not None else None,
            "fee": round(fee, 2) if fee is not None else None,
            "raw_status": raw_status,
            "raw": raw_map,
        }
        if action == "dividend":
            tx["dividend_type"] = "reinvest" if (is_reinvest or (shares is not None and shares > 0)) else "cash"
        transactions.append(tx)

    if not transactions and not warnings:
        warnings.append({"row": header_idx + 1, "reason": "表头已识别，但没有可解析的有效交易行"})
    return {
        "source": src,
        "encoding": encoding,
        "transactions": transactions,
        "warnings": warnings,
        "skipped_count": skipped_count,
        "detected_columns": detected_columns,
    }


# ---------------------------------------------------------------------------
# 净持仓重建（移动加权平均成本法）
# ---------------------------------------------------------------------------

def _row_of(tx: Mapping[str, Any], index: int) -> Any:
    raw = tx.get("raw")
    if isinstance(raw, Mapping):
        line = raw.get("_line")
        if line is not None:
            return line
    return index


def build_net_positions(parsed: Mapping[str, Any] | Iterable[Mapping[str, Any]], *, as_of: str | None = None) -> dict[str, Any]:
    """从解析结果重建当前净持仓（移动加权平均成本法）。

    不抛异常：异常行（超卖、未持有卖出、转换/拆分/未识别、缺金额等）列入 ``excluded`` 并报警。
    输出::

        {
          "positions": [{code, name, shares, cost_basis, avg_cost, realized_pnl,
                         dividends, first_date, last_date, transactions_count,
                         latest_nav, latest_nav_date}],
          "warnings": [...],
          "excluded": [{row, code, date, reason}],
          "closed_positions": [...],
          "method": "moving_weighted_average",
          "as_of": str|None,
        }
    """
    if isinstance(parsed, Mapping):
        txs = list(parsed.get("transactions") or [])
    else:
        txs = [dict(t) for t in parsed]
    as_of_date = _normalize_date(as_of) if as_of else None
    warnings: list[str] = []
    excluded: list[dict[str, Any]] = []

    indexed = list(enumerate(txs))
    # 稳定按日期排序；同日期保持原始顺序
    valid_sort: list[tuple[str, int, Mapping[str, Any]]] = []
    for idx, tx in indexed:
        if not isinstance(tx, Mapping):
            excluded.append({"row": idx + 1, "code": "", "date": "", "reason": "交易记录不是对象"})
            continue
        date = _normalize_date(tx.get("date"))
        if not date:
            excluded.append(
                {"row": _row_of(tx, idx + 1), "code": str(tx.get("code") or ""), "date": "", "reason": "日期无效"}
            )
            warnings.append(f"第 {_row_of(tx, idx + 1)} 行日期无效，已排除")
            continue
        if as_of_date and date > as_of_date:
            excluded.append(
                {
                    "row": _row_of(tx, idx + 1),
                    "code": str(tx.get("code") or ""),
                    "date": date,
                    "reason": f"晚于截止日 {as_of_date}",
                }
            )
            continue
        valid_sort.append((date, idx, tx))
    valid_sort.sort(key=lambda item: (item[0], item[1]))

    states: dict[str, dict[str, Any]] = {}
    closed: dict[str, dict[str, Any]] = {}

    def exclude(tx: Mapping[str, Any], idx_orig: int, date: str, code: str, reason: str) -> None:
        row = _row_of(tx, idx_orig + 1)
        excluded.append({"row": row, "code": code, "date": date, "reason": reason})
        warnings.append(f"第 {row} 行 {date} {code}: {reason}")

    def state_for(code: str, name: str) -> dict[str, Any]:
        st = states.get(code)
        if st is None:
            st = {
                "code": code,
                "name": name or KNOWN_FUND_NAMES.get(code, code),
                "shares": 0.0,
                "cost": 0.0,
                "realized_pnl": 0.0,
                "dividends": 0.0,
                "first_date": "",
                "last_date": "",
                "transactions_count": 0,
                "latest_nav": None,
                "latest_nav_date": "",
            }
            states[code] = st
        elif name and (not st["name"] or st["name"] == code):
            st["name"] = name
        return st

    for date, idx_orig, tx in valid_sort:
        code = _normalize_fund_code(tx.get("code"))
        name = str(tx.get("name") or "").strip()
        if not code:
            exclude(tx, idx_orig, date, "", "基金代码缺失/非法")
            continue
        action = str(tx.get("action") or "other")
        shares_in = _parse_number(tx.get("shares"))
        amount_in = _parse_number(tx.get("amount"))
        nav_in = _parse_number(tx.get("nav"))
        fee_in = _parse_number(tx.get("fee")) or 0.0
        if shares_in is not None:
            shares_in = abs(shares_in)
        if amount_in is not None:
            amount_in = abs(amount_in)
        if nav_in is not None:
            nav_in = abs(nav_in)
        fee_in = abs(fee_in)
        raw = tx.get("raw") if isinstance(tx.get("raw"), Mapping) else {}
        business = str(raw.get("业务类型") or raw.get("交易类型") or raw.get("业务") or tx.get("raw_status") or "")

        if action == "buy":
            if shares_in is None and amount_in is not None and nav_in and nav_in > 0:
                shares_in = amount_in / nav_in
            if shares_in is None or shares_in <= 0:
                exclude(tx, idx_orig, date, code, "买入记录缺少确认份额（且无法由金额/净值推算）")
                continue
            if amount_in is None:
                if nav_in and nav_in > 0:
                    amount_in = shares_in * nav_in
                else:
                    exclude(tx, idx_orig, date, code, "买入记录缺少确认金额与净值，无法确定成本")
                    continue
            st = state_for(code, name)
            st["shares"] += shares_in
            st["cost"] += amount_in + fee_in
            st["transactions_count"] += 1
            if not st["first_date"]:
                st["first_date"] = date
            st["last_date"] = date
            if nav_in and nav_in > 0:
                st["latest_nav"] = nav_in
                st["latest_nav_date"] = date

        elif action == "sell":
            if shares_in is None and amount_in is not None and nav_in and nav_in > 0:
                shares_in = amount_in / nav_in
            if shares_in is None or shares_in <= 0:
                exclude(tx, idx_orig, date, code, "卖出记录缺少确认份额（且无法由金额/净值推算）")
                continue
            st = states.get(code)
            held = st["shares"] if st else 0.0
            if held <= 1e-9:
                exclude(tx, idx_orig, date, code, "未持有该基金却出现卖出（异常行，已忽略，不产生负份额）")
                continue
            tolerance = max(1e-4, held * 1e-8)
            if shares_in > held + tolerance:
                exclude(
                    tx,
                    idx_orig,
                    date,
                    code,
                    f"卖出份额 {shares_in:.6f} 超过持有份额 {held:.6f}（异常行，已忽略）",
                )
                continue
            if shares_in > held:
                shares_in = held
            st = state_for(code, name)
            avg = st["cost"] / st["shares"] if st["shares"] > 0 else 0.0
            cost_removed = avg * shares_in
            if shares_in >= st["shares"] - tolerance:
                shares_in = st["shares"]
                cost_removed = st["cost"]
                st["shares"] = 0.0
                st["cost"] = 0.0
            else:
                st["shares"] -= shares_in
                st["cost"] -= cost_removed
            proceeds: float | None
            if amount_in is not None:
                proceeds = amount_in
            elif nav_in and nav_in > 0:
                proceeds = shares_in * nav_in
            else:
                proceeds = None
                warnings.append(f"第 {_row_of(tx, idx_orig + 1)} 行 {date} {code}: 卖出缺少确认金额与净值，已实现盈亏未计入")
            if proceeds is not None:
                st["realized_pnl"] += proceeds - fee_in - cost_removed
            st["transactions_count"] += 1
            st["last_date"] = date
            if nav_in and nav_in > 0:
                st["latest_nav"] = nav_in
                st["latest_nav_date"] = date
            if st["shares"] <= 1e-9:
                st["shares"] = 0.0
                st["cost"] = 0.0
                closed[code] = st.copy()
                states.pop(code, None)

        elif action == "dividend":
            reinvest = (
                tx.get("dividend_type") == "reinvest"
                or (shares_in is not None and shares_in > 0)
                or any(k in business for k in ("再投资", "再投", "红利转投", "转投"))
            )
            st = states.get(code)
            if st is None or st["shares"] <= 1e-9:
                exclude(tx, idx_orig, date, code, "未持有该基金却出现分红记录（无法核对，已忽略）")
                continue
            st = state_for(code, name)
            if reinvest:
                if shares_in is None and amount_in is not None and nav_in and nav_in > 0:
                    shares_in = amount_in / nav_in
                if shares_in is None or shares_in <= 0:
                    exclude(tx, idx_orig, date, code, "红利再投资缺少确认份额（且无法由金额/净值推算）")
                    continue
                div_amount = amount_in if (amount_in is not None and amount_in > 0) else None
                if div_amount is None and nav_in and nav_in > 0:
                    div_amount = shares_in * nav_in
                if div_amount is None:
                    div_amount = 0.0
                    warnings.append(f"第 {_row_of(tx, idx_orig + 1)} 行 {date} {code}: 红利再投资缺少金额/净值，按 0 成本入账，请核对")
                st["shares"] += shares_in
                st["cost"] += div_amount + fee_in
                st["dividends"] += div_amount
                if nav_in and nav_in > 0:
                    st["latest_nav"] = nav_in
                    st["latest_nav_date"] = date
            else:
                if amount_in is None or amount_in <= 0:
                    exclude(tx, idx_orig, date, code, "现金分红缺少金额")
                    continue
                st["dividends"] += amount_in
            st["transactions_count"] += 1
            if not st["first_date"]:
                st["first_date"] = date
            st["last_date"] = date

        elif action == "convert":
            exclude(tx, idx_orig, date, code, f"转换记录（{business or '转换'}）无法可靠拆分转出/转入，已排除，请人工核对")
        else:
            exclude(tx, idx_orig, date, code, f"无法可靠处理的业务类型（{business or action}，如转换/拆分），已排除")

    positions: list[dict[str, Any]] = []
    for st in states.values():
        shares = round(st["shares"], 6)
        cost_basis = round(st["cost"], 2)
        avg_cost = round(cost_basis / shares, 4) if shares > 0 else 0.0
        positions.append(
            {
                "code": st["code"],
                "name": st["name"],
                "shares": shares,
                "cost_basis": cost_basis,
                "avg_cost": avg_cost,
                "realized_pnl": round(st["realized_pnl"], 2),
                "dividends": round(st["dividends"], 2),
                "first_date": st["first_date"],
                "last_date": st["last_date"],
                "transactions_count": st["transactions_count"],
                "latest_nav": st["latest_nav"],
                "latest_nav_date": st["latest_nav_date"],
            }
        )
    positions.sort(key=lambda p: (p["code"],))
    closed_positions: list[dict[str, Any]] = []
    for st in closed.values():
        if abs(st["realized_pnl"]) > 1e-9 or abs(st["dividends"]) > 1e-9:
            closed_positions.append(
                {
                    "code": st["code"],
                    "name": st["name"],
                    "shares": 0.0,
                    "realized_pnl": round(st["realized_pnl"], 2),
                    "dividends": round(st["dividends"], 2),
                    "first_date": st["first_date"],
                    "last_date": st["last_date"],
                    "transactions_count": st["transactions_count"],
                }
            )
    return {
        "positions": positions,
        "warnings": warnings,
        "excluded": excluded,
        "closed_positions": closed_positions,
        "method": "moving_weighted_average",
        "as_of": as_of_date,
    }


# ---------------------------------------------------------------------------
# 转成现有 holdings 买入记录 / 去重
# ---------------------------------------------------------------------------

def to_holdings_transactions(
    positions: Mapping[str, Any] | Iterable[Mapping[str, Any]],
    *,
    date: str | None = None,
) -> list[dict[str, Any]]:
    """把净持仓转为兼容 ``holdings.normalize_transactions`` 的「期初净持仓」买入列表。

    - 每只基金一条记录；
    - ``shares`` = 净份额；``amount`` = 累计净投入（成本基准，含手续费，保证成本/收益合理）；
    - ``nav`` = 对账单中最近确认净值（若有），否则为 None，由现有逻辑使用最新公开净值（不伪造）；
    - ``fee_rate`` = 0；``note`` = '由对账单导入（净持仓，已核对）'。
    """
    if isinstance(positions, Mapping):
        items = list(positions.get("positions") or [])
    else:
        items = [dict(p) for p in positions]
    fallback_date = _normalize_date(date) or _dt.date.today().isoformat()
    out: list[dict[str, Any]] = []
    for pos in items:
        if not isinstance(pos, Mapping):
            continue
        code = _normalize_fund_code(pos.get("code"))
        shares = _parse_number(pos.get("shares"))
        if not code or shares is None or shares <= 0:
            continue
        amount = _parse_number(pos.get("cost_basis"))
        if amount is None:
            amount = _parse_number(pos.get("amount")) or 0.0
        tx_date = _normalize_date(pos.get("first_date")) or fallback_date
        nav_raw = _parse_number(pos.get("latest_nav"))
        nav = round(nav_raw, 6) if nav_raw is not None and nav_raw > 0 else None
        record: dict[str, Any] = {
            "date": tx_date,
            "code": code,
            "name": str(pos.get("name") or KNOWN_FUND_NAMES.get(code, code)),
            "amount": round(max(0.0, amount), 2),
            "shares": round(shares, 6),
            "nav": nav,
            "fee_rate": 0,
            "note": STATEMENT_HOLDINGS_NOTE,
        }
        nav_date = _normalize_date(pos.get("latest_nav_date"))
        if nav is not None and nav_date:
            record["nav_date"] = nav_date
        out.append(record)
    out.sort(key=lambda r: (r["date"], r["code"]))
    return out


def _tx_key(record: Mapping[str, Any]) -> tuple[str, str]:
    code = _normalize_fund_code(record.get("code"))
    date = _normalize_date(record.get("date")) or str(record.get("date") or "")[:10]
    return code, date


def find_duplicate_imports(
    existing_transactions: Iterable[Mapping[str, Any]] | None,
    incoming_transactions: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """按 (基金代码, 日期) 检查重复，返回已存在基金/日期列表。"""
    existing_map: dict[tuple[str, str], int] = {}
    for idx, rec in enumerate(existing_transactions or []):
        if isinstance(rec, Mapping):
            existing_map.setdefault(_tx_key(rec), idx)
    duplicates: list[dict[str, Any]] = []
    for idx, rec in enumerate(incoming_transactions or []):
        if not isinstance(rec, Mapping):
            continue
        key = _tx_key(rec)
        if key in existing_map:
            duplicates.append(
                {
                    "code": key[0],
                    "date": key[1],
                    "existing_index": existing_map[key],
                    "incoming_index": idx,
                    "name": str(rec.get("name") or ""),
                    "reason": f"已存在基金 {key[0]} 日期 {key[1]} 的持仓记录",
                }
            )
    return duplicates


def merge_import_transactions(
    existing_transactions: Iterable[Mapping[str, Any]] | None,
    incoming_transactions: Iterable[Mapping[str, Any]],
    *,
    replace: bool = False,
) -> dict[str, Any]:
    """合并导入记录：默认跳过重复 (code,date)；``replace=True`` 时替换已有同键记录。"""
    existing = [dict(t) for t in (existing_transactions or []) if isinstance(t, Mapping)]
    incoming = [dict(t) for t in (incoming_transactions or []) if isinstance(t, Mapping)]
    duplicates = find_duplicate_imports(existing, incoming)
    dup_keys = {(d["code"], d["date"]) for d in duplicates}
    incoming_keys = {_tx_key(t) for t in incoming}
    added: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    if replace:
        for rec in existing:
            key = _tx_key(rec)
            if key in dup_keys or key in incoming_keys:
                removed.append(rec)
            else:
                kept.append(rec)
        added = incoming
    else:
        kept = existing
        seen_incoming: set[tuple[str, str]] = set()
        for rec in incoming:
            key = _tx_key(rec)
            if key in dup_keys or key in seen_incoming:
                continue
            seen_incoming.add(key)
            added.append(rec)
    return {
        "transactions": kept + added,
        "added": added,
        "removed": removed,
        "duplicates": duplicates,
        "replaced": bool(replace and (duplicates or removed)),
    }


def preview_statement_import(
    text: str | bytes,
    *,
    existing_transactions: Iterable[Mapping[str, Any]] | None = None,
    source: str | None = None,
    encoding_hint: str | None = None,
    as_of: str | None = None,
    date: str | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """导入预览：解析 -> 净持仓 -> 转持仓记录 -> 去重/合并（全部内存中完成）。"""
    parsed = parse_statement_text(text, source=source, encoding_hint=encoding_hint)
    net = build_net_positions(parsed, as_of=as_of)
    holdings_transactions = to_holdings_transactions(net, date=date)
    existing = list(existing_transactions or [])
    duplicates = find_duplicate_imports(existing, holdings_transactions)
    merged = merge_import_transactions(existing, holdings_transactions, replace=replace)
    return {
        "parsed": parsed,
        "net_positions": net,
        "holdings_transactions": holdings_transactions,
        "duplicates": duplicates,
        "merged_transactions": merged["transactions"],
        "merged": merged,
        "replace": bool(replace),
        "privacy": "解析仅在内存中完成；不写入仓库/日志/公开页，不保存原始对账单内容。",
    }


__all__ = [
    "STATEMENT_HOLDINGS_NOTE",
    "HOLDINGS_LS_KEY",
    "SOURCE_LABELS",
    "detect_statement_source",
    "parse_statement_text",
    "build_net_positions",
    "to_holdings_transactions",
    "find_duplicate_imports",
    "merge_import_transactions",
    "preview_statement_import",
]


# ---------------------------------------------------------------------------
# HTML 导入段（自包含 CSS + 精简 JS 解析器，Pages 端仅 localStorage）
# ---------------------------------------------------------------------------

IMPORT_LOGIC_JS = r'''
  var STMT_COLUMN_ALIASES = {
    date: ['确认日期','交易日期','成交时间','确认时间','交易时间','申请日期','成交日期','日期','申请时间','业务日期','发生日期'],
    code: ['基金代码','产品代码','基金编号','代码','fundcode','code'],
    name: ['基金名称','产品名称','基金简称','名称','fundname','name'],
    action: ['业务类型','交易类型','业务名称','交易动作','业务','类型','操作','action','type','业务说明'],
    amount: ['确认金额','交易金额','成交金额','发生金额','申购金额','赎回金额','金额','金额元','amount'],
    shares: ['确认份额','交易份额','成交份额','发生份额','份额','确认份额份','shares','share'],
    nav: ['确认净值','单位净值','成交净值','基金净值','净值','nav'],
    fee: ['手续费','交易费','费用','佣金','服务费','申购费','赎回费','fee'],
    status: ['交易状态','确认状态','业务状态','状态','status']
  };
  var STMT_SOURCE_LABELS = { alipay: '支付宝 / 蚂蚁财富', eastmoney: '天天基金 / 东方财富', generic: '通用 CSV / TSV / 粘贴文本', unknown: '未识别' };
  var STMT_KNOWN_OF = { '021550': '021550.OF' };
  function stmtCleanHeader(value) {
    var t = String(value === null || value === undefined ? '' : value).replace(/^\ufeff/, '').replace(/\s+/g, '');
    t = t.replace(/（/g, '(').replace(/）/g, ')');
    t = t.replace(/\((?:元|份|人民币|人民币元|RMB|CNY)\)/gi, '');
    return t.replace(/[\r\n]/g, '').toLowerCase();
  }
  function stmtParseNumber(value, allowPercent) {
    if (value === null || value === undefined) return null;
    if (typeof value === 'number') return isFinite(value) ? value : null;
    var t = String(value).trim();
    if (!t || t === '-' || t === '--' || t === '—' || t === '——' || t === 'N/A' || t === 'n/a' || t === '无' || t === '/') return null;
    t = t.replace(/\u00a0/g, ' ').replace(/¥/g, '').replace(/￥/g, '').replace(/元/g, '').replace(/人民币/g, '').replace(/份/g, '').replace(/[,，]/g, '').replace(/\s/g, '');
    var isPct = /%$/.test(t);
    if (isPct) { if (!allowPercent) return null; t = t.slice(0, -1); }
    var neg = false;
    if (t.charAt(0) === '(' && t.charAt(t.length - 1) === ')') { neg = true; t = t.slice(1, -1); }
    if (t.charAt(0) === '+') t = t.slice(1);
    if (t.charAt(t.length - 1) === '-' && t.length > 1) { neg = true; t = t.slice(0, -1); }
    if (!/^-?\d+(\.\d+)?$/.test(t)) return null;
    var n = parseFloat(t);
    if (!isFinite(n)) return null;
    if (isPct) n = n / 100;
    return neg ? -Math.abs(n) : n;
  }
  function stmtNormalizeDate(value) {
    if (value === null || value === undefined) return null;
    var t = String(value).trim();
    if (!t) return null;
    t = t.replace(/年/g, '-').replace(/月/g, '-').replace(/日/g, ' ');
    var m = t.match(/(\d{4})[-\/.](\d{1,2})[-\/.](\d{1,2})/);
    if (!m) m = t.match(/(\d{4})(\d{2})(\d{2})/);
    if (!m) return null;
    var y = parseInt(m[1], 10), mo = parseInt(m[2], 10), d = parseInt(m[3], 10);
    if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
    var dt = new Date(Date.UTC(y, mo - 1, d));
    if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) return null;
    return y + '-' + ('0' + mo).slice(-2) + '-' + ('0' + d).slice(-2);
  }
  function stmtNormalizeCode(value) {
    if (value === null || value === undefined) return '';
    var t = String(value).trim();
    if (!t) return '';
    t = t.replace(/[０-９]/g, function (ch) { return String.fromCharCode(ch.charCodeAt(0) - 65248); });
    var hasOf = /(\.of\b|\bof\s*\d{6}|^of)/i.test(t) || /\.of$/i.test(t);
    var m = t.match(/(\d{6})/);
    if (!m) return '';
    var code = m[1];
    if (STMT_KNOWN_OF[code]) return STMT_KNOWN_OF[code];
    return hasOf ? code + '.OF' : code;
  }
  function stmtClassifyAction(value) {
    var t = String(value === null || value === undefined ? '' : value).replace(/\s+/g, '');
    var low = t.toLowerCase();
    if (t.indexOf('转换') >= 0) return { action: 'convert', reinvest: false, text: t };
    if (/分红|红利|股息|收益分配|派息/.test(t)) {
      return { action: 'dividend', reinvest: /再投资|再投|红利转投|转投|份额/.test(t), text: t };
    }
    if (/赎回|卖出|变现/.test(t)) return { action: 'sell', reinvest: false, text: t };
    if (/买入|申购|认购|定投|定期定额|定期投资|转入|追加/.test(t)) return { action: 'buy', reinvest: false, text: t };
    if (/拆分|折算|份额调整/.test(t)) return { action: 'other', reinvest: false, text: t };
    if (/buy|purchase|subscribe/.test(low)) return { action: 'buy', reinvest: false, text: t };
    if (/sell|redeem/.test(low)) return { action: 'sell', reinvest: false, text: t };
    if (/dividend/.test(low)) return { action: 'dividend', reinvest: false, text: t };
    if (/convert|switch/.test(low)) return { action: 'convert', reinvest: false, text: t };
    return { action: 'other', reinvest: false, text: t };
  }
  function stmtDetectDelimiter(line) {
    var tabs = (line.match(/\t/g) || []).length;
    var commas = (line.match(/,/g) || []).length;
    var semis = (line.match(/;/g) || []).length;
    if (tabs > 0 && tabs >= commas) return '\t';
    if (semis > commas) return ';';
    return ',';
  }
  function stmtParseCsvLine(line, delim) {
    var out = [], cur = '', inQ = false, i, ch;
    for (i = 0; i < line.length; i++) {
      ch = line.charAt(i);
      if (inQ) {
        if (ch === '"') {
          if (line.charAt(i + 1) === '"') { cur += '"'; i++; }
          else inQ = false;
        } else cur += ch;
      } else if (ch === '"') {
        inQ = true;
      } else if (ch === delim) {
        out.push(cur); cur = '';
      } else cur += ch;
    }
    out.push(cur);
    return out;
  }
  function stmtMapColumns(headers) {
    var normalized = headers.map(stmtCleanHeader);
    var mapping = {}, used = {};
    Object.keys(STMT_COLUMN_ALIASES).forEach(function (field) {
      var aliases = STMT_COLUMN_ALIASES[field].map(stmtCleanHeader);
      var found = null, i, j;
      for (i = 0; i < normalized.length; i++) {
        if (used[i] || !normalized[i]) continue;
        if (aliases.indexOf(normalized[i]) >= 0) { found = i; break; }
      }
      if (found === null) {
        for (i = 0; i < normalized.length; i++) {
          if (used[i] || !normalized[i]) continue;
          for (j = 0; j < aliases.length; j++) {
            var al = aliases[j];
            if (al.length >= 4 && (normalized[i].indexOf(al) === 0 || normalized[i].indexOf(al) >= 0)) { found = i; break; }
          }
          if (found !== null) break;
        }
      }
      mapping[field] = found;
      if (found !== null) used[found] = true;
    });
    return mapping;
  }
  function stmtFindHeaderRow(text) {
    var lines = text.split(/\r?\n/);
    var limit = Math.min(lines.length, 80), i;
    for (i = 0; i < limit; i++) {
      if (!lines[i].trim()) continue;
      var delim = stmtDetectDelimiter(lines[i]);
      var cells = stmtParseCsvLine(lines[i], delim).map(function (c) { return c.trim(); });
      var mapping = stmtMapColumns(cells);
      var recognized = 0;
      Object.keys(mapping).forEach(function (k) { if (mapping[k] !== null) recognized++; });
      if (recognized >= 2 && (mapping.date !== null || mapping.code !== null || mapping.name !== null)) {
        return { index: i, headers: cells, delimiter: delim, mapping: mapping, lines: lines };
      }
    }
    return { index: null, headers: [], delimiter: ',', mapping: null, lines: lines };
  }
  function stmtDetectSource(text) {
    var low = String(text || '').toLowerCase();
    var a = 0, e = 0;
    ['支付宝','蚂蚁财富','蚂蚁基金','余额宝','alipay'].forEach(function (m) { if (low.indexOf(m) >= 0) a += 3; });
    ['天天基金','东方财富','eastmoney','1234567'].forEach(function (m) { if (low.indexOf(m) >= 0) e += 3; });
    if (low.indexOf('基金交易对账单') >= 0 || low.indexOf('月度数据') >= 0) e += 1;
    var hdr = stmtFindHeaderRow(String(text || ''));
    var norm = hdr.headers.map(stmtCleanHeader);
    if (norm.indexOf('支付宝交易号') >= 0 || norm.indexOf('商家订单号') >= 0 || norm.indexOf('交易号') >= 0) a += 4;
    norm.forEach(function (h) { if (h.indexOf('拼音') >= 0) e += 3; });
    if (a > 0 && a >= e) return 'alipay';
    if (e > 0 && e > a) return 'eastmoney';
    if (hdr.mapping) {
      var count = 0;
      Object.keys(hdr.mapping).forEach(function (k) { if (hdr.mapping[k] !== null) count++; });
      if (count >= 2) return 'generic';
    }
    return 'unknown';
  }
  function stmtParseStatement(text, sourceChoice, encodingLabel) {
    text = String(text || '').replace(/^\ufeff/, '');
    var detected = stmtDetectSource(text);
    var src = (sourceChoice && sourceChoice !== 'auto' && sourceChoice !== 'unknown') ? sourceChoice : (sourceChoice === 'unknown' ? 'unknown' : detected);
    var hdr = stmtFindHeaderRow(text);
    var warnings = [], transactions = [], skipped = 0, detectedColumns = {};
    var allFields = Object.keys(STMT_COLUMN_ALIASES);
    allFields.forEach(function (f) { detectedColumns[f] = (hdr.mapping && hdr.mapping[f] !== null) ? hdr.headers[hdr.mapping[f]] : null; });
    if (hdr.index === null) {
      warnings.push({ row: 1, reason: '未识别到对账单表头（需要日期/基金代码或名称、业务类型、金额/份额/净值等列）' });
      return { source: src, encoding: encodingLabel || 'utf-8', transactions: [], warnings: warnings, skipped_count: 0, detected_columns: detectedColumns };
    }
    var m = hdr.mapping, lines = hdr.lines, i;
    function cell(cells, key) {
      var idx = m[key];
      return (idx === null || idx === undefined || idx >= cells.length) ? '' : String(cells[idx] === null || cells[idx] === undefined ? '' : cells[idx]).trim();
    }
    for (i = hdr.index + 1; i < lines.length; i++) {
      if (!lines[i] || !lines[i].trim()) continue;
      var cells = stmtParseCsvLine(lines[i], hdr.delimiter).map(function (c) { return String(c || '').trim(); });
      if (!cells.some(function (c) { return c; })) continue;
      var joined = cells.join('|');
      if (/^[\s\-_=—=*#.]+$/.test(joined)) continue;
      var first = '';
      for (var fi = 0; fi < cells.length; fi++) { if (cells[fi]) { first = cells[fi]; break; } }
      if (/^(注：|注:|说明：|说明:|备注：|备注:)/.test(first)) { skipped++; continue; }
      var dateRaw = cell(cells, 'date'), codeRaw = cell(cells, 'code'), nameRaw = cell(cells, 'name'), actionRaw = cell(cells, 'action');
      if (!dateRaw && !codeRaw && !nameRaw && /合计|总计|汇总|小计/.test(joined)) { skipped++; continue; }
      if (/^(合计|总计|汇总|小计)/.test(dateRaw) || /^(合计|总计|汇总|小计)/.test(codeRaw)) { skipped++; continue; }
      if (!dateRaw && !codeRaw && !nameRaw && !actionRaw) { skipped++; continue; }
      var rawStatus = cell(cells, 'status'), stx = rawStatus.replace(/\s/g, '');
      if (stx && /失败|撤单|撤销|已撤|无效|拒绝|关闭|未成交/.test(stx)) {
        warnings.push({ row: i + 1, reason: '交易状态为「' + rawStatus + '」，非有效成交，已跳过' }); skipped++; continue;
      }
      if (stx && /待确认|处理中|确认中|未确认|在途/.test(stx)) {
        warnings.push({ row: i + 1, reason: '交易状态为「' + rawStatus + '」，尚未确认，已跳过' }); skipped++; continue;
      }
      var date = stmtNormalizeDate(dateRaw), code = stmtNormalizeCode(codeRaw), name = nameRaw;
      if (date === null || !code) {
        var reasons = [];
        if (date === null) reasons.push('日期无法解析(' + (dateRaw || '空') + ')');
        if (!code) reasons.push('基金代码缺失/非法(' + (codeRaw || nameRaw || '空') + ')');
        warnings.push({ row: i + 1, reason: reasons.join('，') + '，已跳过' }); skipped++; continue;
      }
      var act = stmtClassifyAction(actionRaw);
      if (!name) name = code;
      var amount = stmtParseNumber(cell(cells, 'amount')), shares = stmtParseNumber(cell(cells, 'shares')), nav = stmtParseNumber(cell(cells, 'nav')), fee = stmtParseNumber(cell(cells, 'fee'));
      if (amount !== null) amount = Math.abs(amount);
      if (shares !== null) shares = Math.abs(shares);
      if (nav !== null) nav = Math.abs(nav);
      if (fee !== null) fee = Math.abs(fee);
      if (act.action === 'other') warnings.push({ row: i + 1, reason: '业务类型「' + (actionRaw || '空') + '」未识别，标记为 other，净持仓重建时将被排除' });
      var rawMap = { _line: i + 1 };
      hdr.headers.forEach(function (h, hi) { if (h) rawMap[h] = cells[hi] || ''; });
      var tx = {
        date: date, code: code, name: name, action: act.action,
        amount: amount === null ? null : Math.round(amount * 100) / 100,
        shares: shares === null ? null : Math.round(shares * 1000000) / 1000000,
        nav: nav === null ? null : Math.round(nav * 1000000) / 1000000,
        fee: fee === null ? null : Math.round(fee * 100) / 100,
        raw_status: rawStatus, raw: rawMap
      };
      if (act.action === 'dividend') tx.dividend_type = (act.reinvest || (shares !== null && shares > 0)) ? 'reinvest' : 'cash';
      transactions.push(tx);
    }
    if (!transactions.length && !warnings.length) warnings.push({ row: hdr.index + 1, reason: '表头已识别，但没有可解析的有效交易行' });
    return { source: src, encoding: encodingLabel || 'utf-8', transactions: transactions, warnings: warnings, skipped_count: skipped, detected_columns: detectedColumns };
  }
  function stmtBuildNetPositions(parsed, asOf) {
    var txs = (parsed && parsed.transactions) ? parsed.transactions.slice() : [];
    var asOfDate = asOf ? stmtNormalizeDate(asOf) : null;
    var warnings = [], excluded = [], states = {}, closed = [];
    var indexed = [];
    txs.forEach(function (tx, idx) {
      var date = stmtNormalizeDate(tx.date);
      if (!date) { excluded.push({ row: (tx.raw && tx.raw._line) || idx + 1, code: tx.code || '', date: '', reason: '日期无效' }); return; }
      if (asOfDate && date > asOfDate) { excluded.push({ row: (tx.raw && tx.raw._line) || idx + 1, code: tx.code || '', date: date, reason: '晚于截止日 ' + asOfDate }); return; }
      indexed.push({ date: date, idx: idx, tx: tx });
    });
    indexed.sort(function (a, b) { return a.date < b.date ? -1 : (a.date > b.date ? 1 : a.idx - b.idx); });
    function round(v, d) { var p = Math.pow(10, d); return Math.round(v * p) / p; }
    function exclude(tx, idx, date, code, reason) {
      var row = (tx.raw && tx.raw._line) || (idx + 1);
      excluded.push({ row: row, code: code, date: date, reason: reason });
      warnings.push('第 ' + row + ' 行 ' + date + ' ' + code + ': ' + reason);
    }
    function stateFor(code, name) {
      if (!states[code]) states[code] = { code: code, name: name || code, shares: 0, cost: 0, realized: 0, dividends: 0, first: '', last: '', count: 0, latest_nav: null, latest_nav_date: '' };
      else if (name && (!states[code].name || states[code].name === code)) states[code].name = name;
      return states[code];
    }
    indexed.forEach(function (item) {
      var tx = item.tx, date = item.date, idx = item.idx;
      var code = stmtNormalizeCode(tx.code), name = String(tx.name || '').trim();
      if (!code) { exclude(tx, idx, date, '', '基金代码缺失/非法'); return; }
      var action = tx.action || 'other';
      var sh = stmtParseNumber(tx.shares), am = stmtParseNumber(tx.amount), nav = stmtParseNumber(tx.nav), fee = stmtParseNumber(tx.fee) || 0;
      if (sh !== null) sh = Math.abs(sh);
      if (am !== null) am = Math.abs(am);
      if (nav !== null) nav = Math.abs(nav);
      fee = Math.abs(fee);
      var raw = tx.raw || {};
      var business = String(raw['业务类型'] || raw['交易类型'] || raw['业务'] || tx.raw_status || '');
      var st;
      if (action === 'buy') {
        if (sh === null && am !== null && nav && nav > 0) sh = am / nav;
        if (sh === null || sh <= 0) { exclude(tx, idx, date, code, '买入记录缺少确认份额（且无法由金额/净值推算）'); return; }
        if (am === null) { if (nav && nav > 0) am = sh * nav; else { exclude(tx, idx, date, code, '买入记录缺少确认金额与净值，无法确定成本'); return; } }
        st = stateFor(code, name);
        st.shares += sh; st.cost += am + fee; st.count++;
        if (!st.first) st.first = date;
        st.last = date;
        if (nav && nav > 0) { st.latest_nav = nav; st.latest_nav_date = date; }
      } else if (action === 'sell') {
        if (sh === null && am !== null && nav && nav > 0) sh = am / nav;
        if (sh === null || sh <= 0) { exclude(tx, idx, date, code, '卖出记录缺少确认份额（且无法由金额/净值推算）'); return; }
        st = states[code];
        var held = st ? st.shares : 0;
        if (held <= 1e-9) { exclude(tx, idx, date, code, '未持有该基金却出现卖出（异常行，已忽略，不产生负份额）'); return; }
        var tol = Math.max(1e-4, held * 1e-8);
        if (sh > held + tol) { exclude(tx, idx, date, code, '卖出份额 ' + sh.toFixed(6) + ' 超过持有份额 ' + held.toFixed(6) + '（异常行，已忽略）'); return; }
        if (sh > held) sh = held;
        st = stateFor(code, name);
        var avg = st.shares > 0 ? st.cost / st.shares : 0;
        var costRemoved = avg * sh;
        if (sh >= st.shares - tol) { sh = st.shares; costRemoved = st.cost; st.shares = 0; st.cost = 0; }
        else { st.shares -= sh; st.cost -= costRemoved; }
        var proceeds = null;
        if (am !== null) proceeds = am;
        else if (nav && nav > 0) proceeds = sh * nav;
        else warnings.push('第 ' + ((tx.raw && tx.raw._line) || idx + 1) + ' 行 ' + date + ' ' + code + ': 卖出缺少确认金额与净值，已实现盈亏未计入');
        if (proceeds !== null) st.realized += proceeds - fee - costRemoved;
        st.count++; st.last = date;
        if (nav && nav > 0) { st.latest_nav = nav; st.latest_nav_date = date; }
        if (st.shares <= 1e-9) {
          st.shares = 0; st.cost = 0;
          closed.push({ code: code, name: st.name, shares: 0, realized_pnl: round(st.realized, 2), dividends: round(st.dividends, 2), first_date: st.first, last_date: st.last, transactions_count: st.count });
          delete states[code];
        }
      } else if (action === 'dividend') {
        var reinvest = tx.dividend_type === 'reinvest' || (sh !== null && sh > 0) || /再投资|再投|红利转投|转投/.test(business);
        st = states[code];
        if (!st || st.shares <= 1e-9) { exclude(tx, idx, date, code, '未持有该基金却出现分红记录（无法核对，已忽略）'); return; }
        if (reinvest) {
          if (sh === null && am !== null && nav && nav > 0) sh = am / nav;
          if (sh === null || sh <= 0) { exclude(tx, idx, date, code, '红利再投资缺少确认份额（且无法由金额/净值推算）'); return; }
          var divAmt = (am !== null && am > 0) ? am : null;
          if (divAmt === null && nav && nav > 0) divAmt = sh * nav;
          if (divAmt === null) { divAmt = 0; warnings.push('第 ' + ((tx.raw && tx.raw._line) || idx + 1) + ' 行 ' + date + ' ' + code + ': 红利再投资缺少金额/净值，按 0 成本入账，请核对'); }
          st.shares += sh; st.cost += divAmt + fee; st.dividends += divAmt;
          if (nav && nav > 0) { st.latest_nav = nav; st.latest_nav_date = date; }
        } else {
          if (am === null || am <= 0) { exclude(tx, idx, date, code, '现金分红缺少金额'); return; }
          st.dividends += am;
        }
        st.count++;
        if (!st.first) st.first = date;
        st.last = date;
      } else if (action === 'convert') {
        exclude(tx, idx, date, code, '转换记录（' + (business || '转换') + '）无法可靠拆分转出/转入，已排除，请人工核对');
      } else {
        exclude(tx, idx, date, code, '无法可靠处理的业务类型（' + (business || action) + '，如转换/拆分），已排除');
      }
    });
    var positions = Object.keys(states).sort().map(function (code) {
      var s = states[code];
      var shares = round(s.shares, 6), cost = round(s.cost, 2);
      return {
        code: s.code, name: s.name, shares: shares, cost_basis: cost,
        avg_cost: shares > 0 ? round(cost / shares, 4) : 0,
        realized_pnl: round(s.realized, 2), dividends: round(s.dividends, 2),
        first_date: s.first, last_date: s.last, transactions_count: s.count,
        latest_nav: s.latest_nav, latest_nav_date: s.latest_nav_date
      };
    });
    return { positions: positions, warnings: warnings, excluded: excluded, closed_positions: closed, method: 'moving_weighted_average', as_of: asOfDate };
  }
  function stmtToHoldingsTransactions(net, date) {
    var items = (net && net.positions) ? net.positions : [];
    var fallback = stmtNormalizeDate(date) || '1970-01-01';
    var out = [];
    items.forEach(function (p) {
      var code = stmtNormalizeCode(p.code), sh = stmtParseNumber(p.shares);
      if (!code || sh === null || sh <= 0) return;
      var am = stmtParseNumber(p.cost_basis);
      if (am === null) am = stmtParseNumber(p.amount) || 0;
      var nav = stmtParseNumber(p.latest_nav);
      nav = (nav !== null && nav > 0) ? Math.round(nav * 1000000) / 1000000 : null;
      var rec = {
        date: stmtNormalizeDate(p.first_date) || fallback,
        code: code, name: p.name || code,
        amount: Math.round(Math.max(0, am) * 100) / 100,
        shares: Math.round(sh * 1000000) / 1000000,
        nav: nav, fee_rate: 0, note: '由对账单导入（净持仓，已核对）'
      };
      var nd = stmtNormalizeDate(p.latest_nav_date);
      if (nav !== null && nd) rec.nav_date = nd;
      out.push(rec);
    });
    out.sort(function (a, b) { return a.date < b.date ? -1 : (a.date > b.date ? 1 : (a.code < b.code ? -1 : 1)); });
    return out;
  }
  function stmtTxKey(rec) {
    return stmtNormalizeCode(rec && rec.code) + '|' + (stmtNormalizeDate(rec && rec.date) || String((rec && rec.date) || '').slice(0, 10));
  }
  function stmtFindDuplicates(existing, incoming) {
    var map = {}, dups = [];
    (existing || []).forEach(function (r, idx) { var k = stmtTxKey(r); if (!(k in map)) map[k] = idx; });
    (incoming || []).forEach(function (r, idx) {
      var k = stmtTxKey(r);
      if (k in map) {
        var parts = k.split('|');
        dups.push({ code: parts[0], date: parts[1], existing_index: map[k], incoming_index: idx, name: r.name || '', reason: '已存在基金 ' + parts[0] + ' 日期 ' + parts[1] + ' 的持仓记录' });
      }
    });
    return dups;
  }
  function stmtMergeTransactions(existing, incoming, replace) {
    existing = (existing || []).slice(); incoming = (incoming || []).slice();
    var dups = stmtFindDuplicates(existing, incoming);
    var dupKeys = {}, incomingKeys = {}, kept = [], added = [], removed = [];
    dups.forEach(function (d) { dupKeys[d.code + '|' + d.date] = true; });
    incoming.forEach(function (r) { incomingKeys[stmtTxKey(r)] = true; });
    if (replace) {
      existing.forEach(function (r) { var k = stmtTxKey(r); if (dupKeys[k] || incomingKeys[k]) removed.push(r); else kept.push(r); });
      added = incoming;
    } else {
      kept = existing;
      var seen = {};
      incoming.forEach(function (r) { var k = stmtTxKey(r); if (dupKeys[k] || seen[k]) return; seen[k] = true; added.push(r); });
    }
    return { transactions: kept.concat(added), added: added, removed: removed, duplicates: dups, replaced: !!(replace && (dups.length || removed.length)) };
  }
  if (typeof window !== 'undefined') {
    window.__STATEMENT_IMPORT__ = {
      parseStatementText: stmtParseStatement,
      detectStatementSource: stmtDetectSource,
      buildNetPositions: stmtBuildNetPositions,
      toHoldingsTransactions: stmtToHoldingsTransactions,
      mergeImportTransactions: stmtMergeTransactions,
      findDuplicateImports: stmtFindDuplicates
    };
  }
'''


IMPORT_UI_JS = r'''
  function stmtUiEsc(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }
  function stmtUiById(id) { return document.getElementById(id); }
  function stmtUiRound(v, d) { var p = Math.pow(10, d || 0); return Math.round((Number(v) || 0) * p) / p; }
  function stmtUiFmt(v, d) {
    if (v === null || v === undefined || !isFinite(Number(v))) return '-';
    var n = Number(v);
    var parts = Math.abs(n).toFixed(d === undefined ? 2 : d).split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (n < 0 ? '-' : '') + parts.join('.') + (parts.length < 2 && d > 0 ? '.' + Array(d + 1).join('0') : '');
  }
  function stmtUiStatus(message, isError) {
    var el = stmtUiById('stmt-status');
    if (!el) return;
    el.textContent = message || '';
    el.className = 'small stmt-status' + (isError ? ' stmt-error' : '');
  }
  function stmtUiFmtNum(v, d) {
    if (v === null || v === undefined || !isFinite(Number(v))) return '-';
    var n = Number(v);
    var p = Math.pow(10, d === undefined ? 2 : d);
    var r = Math.round(n * p) / p;
    var s = r.toFixed(d === undefined ? 2 : d);
    var parts = s.split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return parts.join('.');
  }
  function stmtUiLoadLocal() {
    try {
      var raw = localStorage.getItem(STMT_LS_KEY);
      if (!raw) return [];
      var p = JSON.parse(raw);
      if (Array.isArray(p)) return p;
      if (p && Array.isArray(p.transactions)) return p.transactions;
      return [];
    } catch (e) { return []; }
  }
  function stmtUiSaveLocal(txs) {
    try {
      localStorage.setItem(STMT_LS_KEY, JSON.stringify({ schema_version: 1, transactions: txs }));
      return true;
    } catch (e) { return false; }
  }
  function stmtUiDecodeBuffer(buffer) {
    var bytes = new Uint8Array(buffer);
    var encs = ['utf-8', 'gb18030', 'gbk'];
    for (var i = 0; i < encs.length; i++) {
      try {
        var dec = new TextDecoder(encs[i], { fatal: true });
        var text = dec.decode(bytes);
        return { text: text.replace(/^\ufeff/, ''), encoding: encs[i] };
      } catch (e) { /* try next */ }
    }
    try { return { text: new TextDecoder('utf-8').decode(bytes).replace(/^\ufeff/, ''), encoding: 'utf-8(replace)' }; }
    catch (e) { return { text: '', encoding: 'unknown' }; }
  }
  function stmtUiShowSource() {
    var ta = stmtUiById('stmt-input');
    var el = stmtUiById('stmt-source-detect');
    if (!ta || !el) return;
    var txt = ta.value || '';
    if (!txt.trim()) { el.textContent = '等待粘贴或选择文件'; return; }
    var src = stmtDetectSource(txt);
    el.textContent = STMT_SOURCE_LABELS[src] + '（' + src + '）';
  }
  function stmtUiRenderPreview(parsed) {
    var warnRows = {};
    (parsed.warnings || []).forEach(function (w) { warnRows[w.row] = true; });
    var warningLines = (parsed.warnings || []).map(function (w) { return w.row; });
    var txs = parsed.transactions || [];
    var rows = txs.slice(0, 30).map(function (tx) {
      var line = (tx.raw && tx.raw._line) || '';
      var actionLabels = { buy: '买入/申购', sell: '赎回/卖出', dividend: tx.dividend_type === 'reinvest' ? '红利再投资' : '现金分红', convert: '转换', other: '其他' };
      var lineWarn = warnRows[line] || tx.action === 'convert' || tx.action === 'other';
      return '<tr class="' + (lineWarn ? 'stmt-row-warn' : '') + '">' +
        '<td>' + stmtUiEsc(line) + '</td><td>' + stmtUiEsc(tx.date) + '</td><td>' + stmtUiEsc(tx.code) + '</td><td>' + stmtUiEsc(tx.name) + '</td>' +
        '<td>' + stmtUiEsc(actionLabels[tx.action] || tx.action) + '</td>' +
        '<td class="num">' + stmtUiEsc(stmtUiFmtNum(tx.amount, 2)) + '</td>' +
        '<td class="num">' + stmtUiEsc(stmtUiFmtNum(tx.shares, 4)) + '</td>' +
        '<td class="num">' + stmtUiEsc(stmtUiFmtNum(tx.nav, 4)) + '</td>' +
        '<td class="num">' + stmtUiEsc(stmtUiFmtNum(tx.fee, 2)) + '</td>' +
        '<td>' + stmtUiEsc(tx.raw_status || '') + '</td></tr>';
    }).join('');
    var more = txs.length > 30 ? '<p class="small muted">仅预览前 30 条，共解析 ' + txs.length + ' 条有效交易。</p>' : '';
    var table = rows ? ('<div class="stmt-table-wrap"><table class="stmt-table"><thead><tr><th>行</th><th>日期</th><th>代码</th><th>名称</th><th>业务</th><th class="num">金额</th><th class="num">份额</th><th class="num">净值</th><th class="num">手续费</th><th>状态</th></tr></thead><tbody>' + rows + '</tbody></table></div>' + more) : '<p class="small muted">没有可预览的交易行。</p>';
    var warnHtml = '';
    if (parsed.warnings && parsed.warnings.length) {
      warnHtml = '<div class="stmt-warn-box"><strong>异常 / 跳过提示（' + parsed.warnings.length + '）：</strong><ul>' +
        parsed.warnings.slice(0, 40).map(function (w) { return '<li>第 ' + stmtUiEsc(w.row) + ' 行：' + stmtUiEsc(w.reason) + '</li>'; }).join('') + '</ul>' +
        (parsed.warnings.length > 40 ? '<p class="small muted">仅显示前 40 条提示。</p>' : '') + '</div>';
    }
    var columns = parsed.detected_columns || {};
    var colText = Object.keys(columns).filter(function (k) { return columns[k]; }).map(function (k) { return k + '=' + columns[k]; }).join('，') || '未识别';
    var preview = stmtUiById('stmt-preview');
    if (preview) {
      preview.innerHTML = '<p class="small muted">来源：<strong>' + stmtUiEsc(STMT_SOURCE_LABELS[parsed.source] || parsed.source) +
        '</strong> · 编码：' + stmtUiEsc(parsed.encoding) + ' · 解析 ' + txs.length + ' 条 · 跳过 ' + (parsed.skipped_count || 0) +
        ' 行 · 识别列：' + stmtUiEsc(colText) + '</p>' + warnHtml + table;
    }
  }
  function stmtUiRenderNet(net) {
    var el = stmtUiById('stmt-net');
    if (!el) return;
    var posHtml = '';
    if (net.positions && net.positions.length) {
      posHtml = '<div class="stmt-table-wrap"><table class="stmt-table"><thead><tr><th>代码</th><th>名称</th><th class="num">净份额</th><th class="num">成本基准</th><th class="num">平均成本</th><th class="num">已实现盈亏</th><th class="num">累计分红</th><th>首笔 / 最近</th><th class="num">笔数</th></tr></thead><tbody>' +
        net.positions.map(function (p) {
          return '<tr><td>' + stmtUiEsc(p.code) + '</td><td>' + stmtUiEsc(p.name) + '</td><td class="num">' + stmtUiEsc(stmtUiFmtNum(p.shares, 6)) +
            '</td><td class="num">' + stmtUiEsc(stmtUiFmtNum(p.cost_basis, 2)) + '</td><td class="num">' + stmtUiEsc(stmtUiFmtNum(p.avg_cost, 4)) +
            '</td><td class="num">' + stmtUiEsc(stmtUiFmtNum(p.realized_pnl, 2)) + '</td><td class="num">' + stmtUiEsc(stmtUiFmtNum(p.dividends, 2)) +
            '</td><td>' + stmtUiEsc(p.first_date) + ' / ' + stmtUiEsc(p.last_date) + '</td><td class="num">' + stmtUiEsc(p.transactions_count) + '</td></tr>';
        }).join('') + '</tbody></table></div>';
    } else {
      posHtml = '<p class="small muted">没有净持仓（可能全部清仓或记录被排除）。</p>';
    }
    var ex = '';
    if (net.excluded && net.excluded.length) {
      ex = '<div class="stmt-warn-box"><strong>净持仓重建排除行（' + net.excluded.length + '）：</strong><ul>' +
        net.excluded.map(function (e) { return '<li>第 ' + stmtUiEsc(e.row) + ' 行 ' + stmtUiEsc(e.code) + ' ' + stmtUiEsc(e.date) + '：' + stmtUiEsc(e.reason) + '</li>'; }).join('') +
        '</ul></div>';
    }
    el.innerHTML = '<p class="small muted">成本口径：卖出用移动加权平均成本；红利再投资增加份额与成本；现金分红只累计不进市值；转换/拆分等异常行明确排除。</p>' + ex + posHtml;
  }
  function stmtUiRowAction(tx) {
    var labels = { buy: '买入/申购', sell: '赎回/卖出', dividend: '分红', convert: '转换', other: '其他' };
    return labels[tx.action] || tx.action;
  }
  function stmtUiParse() {
    var ta = stmtUiById('stmt-input');
    var srcSel = stmtUiById('stmt-source-select');
    if (!ta) return null;
    var text = ta.value || '';
    if (!text.trim()) { stmtUiStatus('请先粘贴对账单文本或选择 CSV/TSV 文件', true); return null; }
    var parsed = stmtParseStatement(text, srcSel ? srcSel.value : 'auto', 'utf-8');
    var net = stmtBuildNetPositions(parsed, null);
    var holdings = stmtToHoldingsTransactions(net, null);
    window.__stmtState = { parsed: parsed, net: net, holdings: holdings };
    stmtUiRenderPreview(parsed);
    stmtUiRenderNet(net);
    var out = stmtUiById('stmt-output');
    if (out) out.value = holdings.length ? JSON.stringify(holdings, null, 2) : '[]';
    var summary = stmtUiById('stmt-summary');
    if (summary) {
      summary.textContent = '解析 ' + parsed.transactions.length + ' 条交易 → 净持仓 ' + net.positions.length + ' 只基金 → 可生成 ' + holdings.length + ' 条期初持仓记录（已排除 ' + net.excluded.length + ' 行异常）。';
    }
    var dupEl = stmtUiById('stmt-dups');
    if (dupEl) dupEl.textContent = '';
    stmtUiStatus('解析完成（仅在当前浏览器内存中处理，不上传）', false);
    return window.__stmtState;
  }
  function stmtUiConvert() {
    var state = window.__stmtState || stmtUiParse();
    if (!state) return;
    var out = stmtUiById('stmt-output');
    if (out) out.value = JSON.stringify(state.holdings, null, 2);
    var dupEl = stmtUiById('stmt-dups');
    if (dupEl) {
      var existing = stmtUiLoadLocal();
      var dups = stmtFindDuplicates(existing, state.holdings);
      if (dups.length) {
        dupEl.textContent = '浏览器 localStorage 中已存在同基金/日期的记录：' + dups.map(function (d) { return d.code + '@' + d.date; }).join('，') + '。勾选「替换已存在的同基金/日期记录」后应用才会覆盖。';
      } else {
        dupEl.textContent = '浏览器 localStorage 中未发现同基金/日期重复记录。';
      }
    }
    stmtUiStatus('已生成兼容持仓记录的 JSON（期初净持仓快照，不是逐笔交易明细；请保留原始对账单）', false);
  }
  function stmtUiCopy() {
    var out = stmtUiById('stmt-output');
    if (!out || !out.value) { stmtUiStatus('没有可复制的 JSON，请先解析并转为持仓记录', true); return; }
    var done = function () { stmtUiStatus('已复制持仓记录 JSON（不含原始对账单内容）', false); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(out.value).then(done).catch(function () { out.select(); document.execCommand('copy'); done(); });
    } else {
      out.select();
      try { document.execCommand('copy'); done(); } catch (e) { stmtUiStatus('复制失败，请手动选择文本复制', true); }
    }
  }
  function stmtUiApply() {
    var state = window.__stmtState;
    if (!state || !state.holdings || !state.holdings.length) { state = stmtUiParse(); if (!state) return; }
    var replaceEl = stmtUiById('stmt-replace');
    var replace = !!(replaceEl && replaceEl.checked);
    var holdings = state.holdings;
    var finish = function (existing, mode) {
      var merged = stmtMergeTransactions(existing, holdings, replace);
      var info = '新增 ' + merged.added.length + ' 条，跳过重复 ' + (merged.duplicates.length - (replace ? merged.duplicates.length : 0)) + ' 条' + (replace ? '，替换 ' + merged.removed.length + ' 条' : '');
      if (mode === 'api') {
        fetch('/api/holdings', {
          method: 'PUT', headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
          body: JSON.stringify({ transactions: merged.transactions })
        }).then(function (resp) {
          return resp.json().catch(function () { return {}; }).then(function (body) {
            if (!resp.ok) throw new Error((body && body.error) || ('HTTP ' + resp.status));
            stmtUiSaveLocal(merged.transactions);
            stmtUiStatus('已写入本机私有持仓文件（' + info + '）；原始对账单未上传、未保存。', false);
          });
        }).catch(function (err) {
          var ok = stmtUiSaveLocal(merged.transactions);
          stmtUiStatus('本机接口不可用（' + (err && err.message ? err.message : err) + '），已写入当前浏览器 localStorage（' + info + '）' + (ok ? '' : '；保存失败'), !ok);
        });
      } else {
        var ok = stmtUiSaveLocal(merged.transactions);
        stmtUiStatus(ok ? ('已写入当前浏览器 localStorage（' + info + '），仅本机浏览器可见，不上传；请保留原始对账单。') : '浏览器 localStorage 写入失败（可能隐私模式/容量不足）', !ok);
      }
    };
    if (STATIC_MODE) {
      finish(stmtUiLoadLocal(), 'local');
      return;
    }
    fetch('/api/holdings', { headers: { 'Accept': 'application/json' } })
      .then(function (resp) { return resp.json().then(function (body) { if (!resp.ok) throw new Error((body && body.error) || ('HTTP ' + resp.status)); return body; }); })
      .then(function (body) { finish(Array.isArray(body.transactions) ? body.transactions : [], 'api'); })
      .catch(function () { finish(stmtUiLoadLocal(), 'local'); });
  }
  function stmtUiClear() {
    var ta = stmtUiById('stmt-input');
    if (ta) ta.value = '';
    var out = stmtUiById('stmt-output');
    if (out) out.value = '';
    ['stmt-preview', 'stmt-net', 'stmt-summary'].forEach(function (id) { var el = stmtUiById(id); if (el) el.innerHTML = ''; });
    var dup = stmtUiById('stmt-dups'); if (dup) dup.textContent = '';
    var src = stmtUiById('stmt-source-detect'); if (src) src.textContent = '等待粘贴或选择文件';
    window.__stmtState = null;
    stmtUiStatus('已清空当前输入（不会删除已保存的持仓）', false);
  }
  function stmtUiInit() {
    var parseBtn = stmtUiById('stmt-parse-btn');
    if (parseBtn) parseBtn.addEventListener('click', function () { try { stmtUiParse(); } catch (e) { stmtUiStatus('解析失败：' + (e && e.message ? e.message : e), true); } });
    var convertBtn = stmtUiById('stmt-convert-btn');
    if (convertBtn) convertBtn.addEventListener('click', function () { try { stmtUiConvert(); } catch (e) { stmtUiStatus('转换失败：' + (e && e.message ? e.message : e), true); } });
    var copyBtn = stmtUiById('stmt-copy-btn');
    if (copyBtn) copyBtn.addEventListener('click', stmtUiCopy);
    var applyBtn = stmtUiById('stmt-apply-local');
    if (applyBtn) applyBtn.addEventListener('click', function () { try { stmtUiApply(); } catch (e) { stmtUiStatus('应用失败：' + (e && e.message ? e.message : e), true); } });
    var clearBtn = stmtUiById('stmt-clear-btn');
    if (clearBtn) clearBtn.addEventListener('click', stmtUiClear);
    var ta = stmtUiById('stmt-input');
    if (ta) ta.addEventListener('input', stmtUiShowSource);
    var srcSel = stmtUiById('stmt-source-select');
    if (srcSel) srcSel.addEventListener('change', stmtUiShowSource);
    var fileInput = stmtUiById('stmt-file');
    if (fileInput) fileInput.addEventListener('change', function () {
      var file = fileInput.files && fileInput.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        try {
          var decoded = stmtUiDecodeBuffer(reader.result);
          if (ta) ta.value = decoded.text;
          var encEl = stmtUiById('stmt-encoding-note');
          if (encEl) encEl.textContent = '已读取文件（' + file.name + '，按 ' + decoded.encoding + ' 解码；仅在本浏览器处理，不上传）';
          stmtUiShowSource();
          var note = stmtUiById('stmt-encoding-note');
          if (note && !(decoded.text || '').trim()) note.textContent = '文件为空或无法解码';
        } catch (e) { stmtUiStatus('文件读取失败：' + (e && e.message ? e.message : e), true); }
        fileInput.value = '';
      };
      reader.onerror = function () { stmtUiStatus('文件读取失败', true); fileInput.value = ''; };
      reader.readAsArrayBuffer(file);
    });
    stmtUiShowSource();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', stmtUiInit);
  else stmtUiInit();
'''


IMPORT_CSS = r'''
.statement-import, .lookthrough-section {
  --stmt-text: var(--text, #1f2937);
  --stmt-muted: var(--muted, #6b7280);
  --stmt-bg: var(--card-bg, var(--card, #ffffff));
  --stmt-border: var(--border, #d8dee9);
  --stmt-accent: var(--accent, #2563eb);
  --stmt-warn-bg: var(--warn-bg, #fff7ed);
  --stmt-warn-border: var(--warn-border, #fdba74);
  color: var(--stmt-text);
  background: var(--stmt-bg);
  border: 1px solid var(--stmt-border);
  border-radius: 12px;
  padding: 16px;
  margin: 16px 0;
  max-width: 100%;
  box-sizing: border-box;
  overflow-wrap: anywhere;
}
.statement-import *, .lookthrough-section * { box-sizing: border-box; }
.statement-import h2, .lookthrough-section h2 { margin: 4px 0 8px; font-size: 1.2rem; }
.statement-import h3, .lookthrough-section h3 { margin: 14px 0 8px; font-size: 1rem; }
.statement-import .stmt-eyebrow, .lookthrough-section .lt-eyebrow { font-size: .75rem; letter-spacing: .06em; color: var(--stmt-muted); text-transform: uppercase; }
.statement-import .stmt-privacy, .lookthrough-section .lt-note {
  border: 1px dashed var(--stmt-border); border-radius: 8px; padding: 8px 10px; font-size: .85rem; color: var(--stmt-muted);
  margin: 8px 0;
}
.statement-import textarea, .statement-import select, .statement-import input[type="file"] {
  width: 100%; max-width: 100%; font: inherit; color: inherit; background: var(--stmt-bg);
  border: 1px solid var(--stmt-border); border-radius: 8px; padding: 8px;
}
.statement-import textarea { min-height: 120px; resize: vertical; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .85rem; }
.statement-import .stmt-controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; margin: 8px 0; }
.statement-import .stmt-controls label { display: flex; flex-direction: column; gap: 4px; font-size: .85rem; min-width: 150px; flex: 1 1 180px; }
.statement-import .stmt-btn-row { display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }
.statement-import .stmt-btn-row button {
  font: inherit; cursor: pointer; border: 1px solid var(--stmt-border); border-radius: 8px;
  padding: 7px 12px; background: var(--stmt-bg); color: var(--stmt-text);
}
.statement-import .stmt-btn-row button.stmt-primary { background: var(--stmt-accent, #2563eb); border-color: var(--stmt-accent, #2563eb); color: #fff; }
.statement-import .stmt-table-wrap, .lookthrough-section .lt-table-wrap { width: 100%; max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
.statement-import table, .lookthrough-section table { border-collapse: collapse; width: 100%; font-size: .85rem; }
.statement-import th, .statement-import td, .lookthrough-section th, .lookthrough-section td {
  border-bottom: 1px solid var(--stmt-border, var(--border, #d8dee9)); padding: 6px 8px; text-align: left; white-space: nowrap;
}
.statement-import th, .lookthrough-section th { font-weight: 600; color: var(--stmt-muted, var(--muted, #6b7280)); }
.statement-import .num, .lookthrough-section .num { text-align: right; font-variant-numeric: tabular-nums; }
.statement-import tr.stmt-row-warn td { background: var(--stmt-warn-bg, #fff7ed); }
.statement-import .stmt-warn-box {
  background: var(--stmt-warn-bg, #fff7ed); border: 1px solid var(--stmt-warn-border, #fdba74);
  border-radius: 8px; padding: 8px 10px; margin: 8px 0; font-size: .85rem;
}
.statement-import .stmt-warn-box ul { margin: 4px 0 0 18px; padding: 0; }
.statement-import .stmt-status { min-height: 1.2em; margin: 6px 0; color: var(--stmt-muted); }
.statement-import .stmt-error { color: #b91c1c; }
.statement-import .small, .lookthrough-section .small { font-size: .82rem; }
.statement-import .muted, .lookthrough-section .muted { color: var(--stmt-muted, var(--muted, #6b7280)); }
.statement-import details, .lookthrough-section details { margin-top: 10px; border: 1px solid var(--stmt-border); border-radius: 8px; padding: 8px 10px; }
.statement-import summary, .lookthrough-section summary { cursor: pointer; font-weight: 600; }
.statement-import .stmt-check { display: flex; align-items: center; gap: 6px; font-size: .85rem; }
.statement-import .stmt-check input { width: auto; }
@media (max-width: 520px) {
  .statement-import, .lookthrough-section { padding: 10px; border-radius: 10px; }
  .statement-import .stmt-controls label { min-width: 100%; flex-basis: 100%; }
  .statement-import .stmt-btn-row button { flex: 1 1 46%; }
  .statement-import th, .statement-import td, .lookthrough-section th, .lookthrough-section td { padding: 5px 6px; font-size: .78rem; }
}
'''


def render_import_section_html(*, static_mode: bool = False) -> str:
    """渲染对账单导入 HTML 段（自包含 CSS/JS，无外链；不嵌入任何个人数据）。

    浏览器端解析只读写当前浏览器 localStorage；本地仪表盘模式可调用现有
    ``/api/holdings`` 写入本机私有文件。``static_mode=True`` 时只写 localStorage。
    """
    static_note = (
        "当前为公开静态页：解析与写入都在当前浏览器 localStorage 中完成，仅当前浏览器可见、不上传；写回的持仓键与「我的持仓」页面一致。"
        if static_mode
        else "当前为本地仪表盘：默认只在本机浏览器解析；点击「写入持仓」会尝试通过本机 /api/holdings 保存到私有文件（0600，仅本机），失败则降级到当前浏览器 localStorage；不写入仓库/日志/公开页。"
    )
    config_json = json.dumps(
        {"staticMode": bool(static_mode), "lsKey": HOLDINGS_LS_KEY, "sourceLabels": SOURCE_LABELS},
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    html_out = """
<section class="card statement-import" id="statement-import-section" aria-labelledby="statement-import-title">
  <style>__IMPORT_CSS__</style>
  <div class="stmt-eyebrow">STATEMENT IMPORT · 本机解析</div>
  <h2 id="statement-import-title">对账单导入：支付宝 / 天天基金 / 通用 CSV</h2>
  <p class="small muted">粘贴或选择对账单文本 → 自动识别来源与列 → 预览交易与异常行 → 重建当前净持仓 → 转为持仓记录（JSON 可复制 / 本机或浏览器 localStorage 写入）。</p>
  <div class="stmt-privacy" role="note"><strong>隐私提示：</strong>解析只在当前浏览器/内存中完成，仅当前浏览器、不上传；不会把对账单原文写入仓库、日志或公开页。请保留好原始对账单文件。</div>
  <div class="stmt-controls">
    <label for="stmt-file"><span>选择 CSV / TSV / TXT 文件（可选，自动尝试 UTF-8/GB18030）</span><input id="stmt-file" type="file" accept=".csv,.tsv,.txt,text/csv,text/tab-separated-values,text/plain"></label>
    <label for="stmt-source-select"><span>来源（默认自动识别）</span>
      <select id="stmt-source-select">
        <option value="auto">自动识别</option>
        <option value="alipay">支付宝 / 蚂蚁财富</option>
        <option value="eastmoney">天天基金 / 东方财富</option>
        <option value="generic">通用 CSV / TSV / 粘贴文本</option>
      </select>
    </label>
  </div>
  <p class="small muted" id="stmt-encoding-note"></p>
  <label class="small muted" for="stmt-input">粘贴对账单文本（仅当前页面内存，不保存原文）</label>
  <textarea id="stmt-input" spellcheck="false" placeholder="在此粘贴 CSV/TSV 文本，例如表头：确认日期,基金代码,基金名称,业务类型,确认金额,确认份额,确认净值,手续费,交易状态"></textarea>
  <p class="small muted">自动识别结果：<strong id="stmt-source-detect">等待粘贴或选择文件</strong></p>
  <div class="stmt-btn-row">
    <button type="button" class="stmt-primary" id="stmt-parse-btn">解析预览</button>
    <button type="button" id="stmt-convert-btn">转为持仓记录</button>
    <button type="button" id="stmt-copy-btn">复制持仓 JSON</button>
    <button type="button" id="stmt-clear-btn">清空输入</button>
  </div>
  <p class="small muted stmt-status" id="stmt-status" role="status"></p>
  <h3>解析预览（前 30 条；异常行高亮）</h3>
  <div id="stmt-preview"><p class="small muted">尚未解析。</p></div>
  <h3>净持仓重建（移动加权平均成本法）</h3>
  <p class="small muted" id="stmt-summary"></p>
  <div id="stmt-net"></div>
  <h3>转为持仓记录（期初净持仓快照）</h3>
  <p class="small muted">导入的是当前净持仓快照，不是逐笔交易明细；每只基金生成一条「期初净持仓」记录：份额=净份额，金额=累计净投入成本，净值=对账单最近确认净值（缺失则由现有逻辑取最新公开净值，不伪造），备注「__NOTE__」。请保留好原始对账单。</p>
  <p class="small muted" id="stmt-dups"></p>
  <label class="small muted" for="stmt-output">持仓记录 JSON（可复制粘贴，或导出保存）</label>
  <textarea id="stmt-output" readonly spellcheck="false" placeholder="解析并点击「转为持仓记录」后显示兼容 holdings 的 JSON 数组"></textarea>
  <div class="stmt-btn-row">
    <label class="stmt-check"><input type="checkbox" id="stmt-replace"> 替换已存在的同基金/日期记录（默认跳过重复）</label>
    <button type="button" id="stmt-apply-local">写入持仓（__APPLY_NOTE__）</button>
  </div>
  <p class="small muted">__STATIC_NOTE__</p>
  <details>
    <summary>支持格式、隐私说明、导入的是净持仓快照</summary>
    <div class="small muted">
      <p><strong>支持来源：</strong>支付宝/蚂蚁财富基金对账单（常见列：确认日期、基金代码、基金名称、业务类型、确认金额、确认份额、确认净值、手续费、交易状态；可能含说明行、汇总行、¥/千分位金额、持有收益/累计收益等多余列，GBK/GB18030 编码）；天天基金交易记录/对账单（基金代码、基金名称/拼音、业务类型：买入/定投/赎回/分红/转换等）；通用 CSV/TSV/粘贴文本（支持 GBK/BOM、空行、说明行、汇总行、多日期格式）。</p>
      <p><strong>业务映射：</strong>买入/申购/认购/定投/转入 → buy；赎回/卖出 → sell；分红/红利（含再投资）→ dividend；转换 → convert（净持仓重建时明确排除并提示人工核对）；拆分/折算/未识别 → other（排除）。失败/撤单/待确认状态会跳过并提示。</p>
      <p><strong>成本口径：</strong>卖出用移动加权平均成本法；买入成本=确认金额+手续费；红利再投资增加份额并按分红金额增加成本；现金分红只累计「累计分红」，不增加份额、不计入持仓市值、不冲减成本；超卖/未持有卖出等异常行忽略并报警，不产生负份额。</p>
      <p><strong>隐私：</strong>本页没有外网脚本/CDN；解析仅在浏览器内存与 localStorage 中进行，不上传；不会把粘贴/上传的对账单内容写入仓库或公开页。localStorage 键与「我的持仓」页面一致，导出 JSON 可手动备份。</p>
      <p><strong>重要：</strong>导入的是当前净持仓快照，不是逐笔交易明细；原始对账单请自行妥善保存，后续核对/重新导入时使用。</p>
    </div>
  </details>
  <script>
window.__STATEMENT_IMPORT_CONFIG__ = __CONFIG_JSON__;
(function () {
  'use strict';
  var STMT_CONFIG = window.__STATEMENT_IMPORT_CONFIG__ || {};
  var STATIC_MODE = !!STMT_CONFIG.staticMode;
  var STMT_LS_KEY = STMT_CONFIG.lsKey || 'fund-investment-holdings-v1';
  var STMT_SOURCE_LABELS = STMT_CONFIG.sourceLabels || {};
__IMPORT_LOGIC__
__IMPORT_UI__
})();
  </script>
</section>
"""
    html_out = html_out.replace("__IMPORT_CSS__", IMPORT_CSS)
    html_out = html_out.replace("__NOTE__", html.escape(STATEMENT_HOLDINGS_NOTE))
    html_out = html_out.replace("__APPLY_NOTE__", "仅当前浏览器 localStorage" if static_mode else "本机私有文件 / localStorage")
    html_out = html_out.replace("__STATIC_NOTE__", html.escape(static_note))
    html_out = html_out.replace("__CONFIG_JSON__", config_json)
    html_out = html_out.replace("__IMPORT_LOGIC__", IMPORT_LOGIC_JS)
    html_out = html_out.replace("__IMPORT_UI__", IMPORT_UI_JS)
    return html_out


__all__.extend(["IMPORT_LOGIC_JS", "IMPORT_UI_JS", "IMPORT_CSS", "render_import_section_html"])
