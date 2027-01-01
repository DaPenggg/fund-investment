"""基金前十大持仓抓取、两两重叠度/相关性/组合集中度与 HTML 穿透段。

真实数据来源（不编造）：
- 基金前十大持仓：天天基金 F10 接口
  ``https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc&code=...&topline=10``
  解析最新报告期「股票投资明细」。债券/货币/黄金等无股票持仓的基金如实标为 unavailable。
- 021550.OF（场外联接，跟踪 930955.CSI）：其直接股票明细仅含少量打新个股，
  改用其目标 ETF 159307（红利低波100ETF博时）的前十大持仓穿透，并在数据中
  标注 ``caliber=target_etf_lookthrough``（近似口径，不冒充联接基金自身持仓）。
- 收益相关性：仓库真实复权净值 CSV（``data/fund_universe_nav.csv``）最近 252 个共同交易日
  日收益 Pearson 相关系数，数据文件与窗口均写入结果。

重要局限：公开披露只有前十大持仓，按前十大权重交集/最小权重和计算的重叠度是**下限近似**，
不是全持仓真实重叠；报告期存在滞后。详见 docs/import-lookthrough.md。
"""

from __future__ import annotations

import csv
import datetime as _dt
import html
import io
import json
import math
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Mapping

from .holdings import CODE_BUCKET, KNOWN_FUNDS

ROOT = Path(__file__).resolve().parent.parent
TOP_HOLDINGS_REL = Path("data/fund_top_holdings.json")
OVERLAP_REL = Path("data/fund_overlap.json")
NAV_UNIVERSE_REL = Path("data/fund_universe_nav.csv")
EASTMONEY_JJCC_URL = (
    "https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc&code={code}&topline=10"
)
FETCH_SOURCE = "天天基金 F10 基金持仓接口（fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc）"
FETCH_UA = "Mozilla/5.0 (X11; Linux x86_64) fund-investment-research/1.0"
DEFAULT_HIGH_OVERLAP = 15.0
DEFAULT_HIGH_CORR = 0.8
# 021550.OF 场外联接的目标 ETF（博时中证红利低波动100ETF / 红利低波100ETF博时）
TARGET_ETF_BY_FEEDER = {"021550.OF": "159307"}

UNAVAILABLE_REASONS = {
    "债券": "债券指数基金不披露股票前十大持仓（天天基金 F10 股票投资明细为空），重叠度按 N/A 处理",
    "货币": "货币基金无股票前十大持仓，重叠度按 N/A 处理",
    "黄金": "黄金 ETF 主要持有黄金现货/合约，无股票前十大持仓，重叠度按 N/A 处理",
}


def _today_iso() -> str:
    return _dt.date.today().isoformat()


def _strip_tags(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", "", fragment or "")
    text = html.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("%", "").replace("％", "")
    if not text or text in ("-", "--", "—"):
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def parse_eastmoney_holdings_html(raw: str) -> dict[str, Any]:
    """解析天天基金 F10 jjcc 返回内容，返回最新报告期前十大持仓。"""
    text = raw or ""
    boxes = re.findall(r"<div class='boxitem[^>]*>.*?</table>", text, flags=re.S)
    if not boxes:
        return {"ok": False, "reason": "接口未返回股票投资明细表格", "holdings": []}
    box = boxes[0]
    h4_match = re.search(r"<h4[^>]*>(.*?)</h4>", box, flags=re.S)
    h4_text = _strip_tags(h4_match.group(1)) if h4_match else ""
    report_label = ""
    m_label = re.search(r"(\d{4}年第?[1-4一二三四]季度[^ ]*)", h4_text)
    if m_label:
        report_label = m_label.group(1)
    report_date = ""
    m_date = re.search(r"截止至[：:]\s*(\d{4}-\d{2}-\d{2})", h4_text)
    if not m_date:
        m_date = re.search(r"截止至[^0-9]{0,20}(\d{4}-\d{2}-\d{2})", _strip_tags(box[:1500]))
    if m_date:
        report_date = m_date.group(1)
    # 表头列位置（按文本识别，兼容列顺序变化）
    thead = re.search(r"<thead[^>]*>(.*?)</thead>", box, flags=re.S)
    header_cells = re.findall(r"<th[^>]*>(.*?)</th>", thead.group(1), flags=re.S) if thead else []
    header_names = [_strip_tags(c).replace(" ", "") for c in header_cells]
    idx: dict[str, int] = {}
    for i, name in enumerate(header_names):
        if "股票代码" in name or name == "代码":
            idx.setdefault("code", i)
        elif "股票名称" in name or name == "名称":
            idx.setdefault("name", i)
        elif "占净值比例" in name:
            idx.setdefault("weight", i)
        elif "持股数" in name:
            idx.setdefault("shares", i)
        elif "持仓市值" in name:
            idx.setdefault("market", i)
    if not all(k in idx for k in ("code", "name", "weight")):
        idx = {"code": 1, "name": 2, "weight": 6, "shares": 7, "market": 8}
    tbody = re.search(r"<tbody[^>]*>(.*?)</tbody>", box, flags=re.S)
    rows_html = re.findall(r"<tr[^>]*>(.*?)</tr>", tbody.group(1), flags=re.S) if tbody else []
    holdings: list[dict[str, Any]] = []
    for row_html in rows_html:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row_html, flags=re.S)
        if not tds:
            continue

        def cell_at(key: str) -> str:
            i = idx.get(key)
            return _strip_tags(tds[i]) if i is not None and i < len(tds) else ""

        code = cell_at("code").replace(" ", "")
        name = cell_at("name")
        weight = _parse_float(cell_at("weight"))
        if not code or not name or weight is None:
            continue
        shares_wan = _parse_float(cell_at("shares"))
        market_wan = _parse_float(cell_at("market"))
        raw_code_html = tds[idx.get("code", 1)] if idx.get("code", 1) < len(tds) else ""
        market = ""
        m_link = re.search(r"unify/r/(\d+)\.", raw_code_html)
        if m_link:
            prefix = m_link.group(1)
            if prefix == "1":
                market = "SH"
            elif prefix == "0":
                market = "SZ"
            elif prefix == "116":
                market = "HK"
            else:
                market = "US" if re.search(r"[A-Za-z]", code) else "CN"
        elif re.search(r"[A-Za-z]", code):
            market = "US"
        elif re.fullmatch(r"\d{6}", code):
            market = "SH" if code.startswith(("6", "5")) else "SZ"
        else:
            market = "CN"
        item = {
            "rank": len(holdings) + 1,
            "code": code,
            "name": name,
            "weight": round(weight, 2),
            "shares_wan": shares_wan,
            "market_value_wan": market_wan,
            "market": market,
        }
        holdings.append(item)
        if len(holdings) >= 10:
            break
    if not holdings:
        return {"ok": False, "reason": "接口返回的股票投资明细为空", "holdings": [], "report_label": report_label, "report_date": report_date}
    holdings.sort(key=lambda h: (-float(h["weight"]), h["rank"]))
    for i, h in enumerate(holdings, 1):
        h["rank"] = i
    return {
        "ok": True,
        "report_label": report_label,
        "report_date": report_date,
        "holdings": holdings,
        "top10_weight_pct": round(sum(float(h["weight"]) for h in holdings), 2),
    }


def _http_get(url: str, *, timeout: float = 15.0, retries: int = 2, sleep: float = 0.4) -> str:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": FETCH_UA,
                    "Referer": "https://fundf10.eastmoney.com/",
                    "Accept": "*/*",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(sleep * (attempt + 1))
    raise RuntimeError(f"抓取失败（已重试 {retries} 次）：{last_err}")


def fetch_fund_top_holdings(
    codes: Iterable[str] | None = None,
    *,
    timeout: float = 15.0,
    retries: int = 2,
    sleep: float = 0.4,
) -> dict[str, Any]:
    """抓取基金池（默认 KNOWN_FUNDS 20 只）真实前十大持仓；失败/不支持如实标 unavailable。"""
    code_list = [str(c) for c in (codes if codes is not None else [c for c, _ in KNOWN_FUNDS])]
    names = dict(KNOWN_FUNDS)
    funds: dict[str, Any] = {}
    for code in code_list:
        clean = code.replace(".OF", "").split(".")[0]
        name = names.get(code, code)
        entry: dict[str, Any] = {
            "code": code,
            "name": name,
            "status": "unavailable",
            "holdings": [],
        }
        try:
            url = EASTMONEY_JJCC_URL.format(code=clean)
            raw = _http_get(url, timeout=timeout, retries=retries, sleep=sleep)
            parsed = parse_eastmoney_holdings_html(raw)
            if parsed.get("ok") and parsed.get("holdings"):
                # 联接基金：直接股票明细仅打新/权重极低时改用目标 ETF 穿透
                if code in TARGET_ETF_BY_FEEDER and float(parsed.get("top10_weight_pct") or 0.0) < 1.0:
                    target = TARGET_ETF_BY_FEEDER[code]
                    target_url = EASTMONEY_JJCC_URL.format(code=target)
                    target_raw = _http_get(target_url, timeout=timeout, retries=retries, sleep=sleep)
                    target_parsed = parse_eastmoney_holdings_html(target_raw)
                    if target_parsed.get("ok") and target_parsed.get("holdings"):
                        entry.update(
                            {
                                "status": "ok",
                                "report_label": target_parsed.get("report_label", ""),
                                "report_date": target_parsed.get("report_date", ""),
                                "holdings": target_parsed["holdings"],
                                "top10_weight_pct": target_parsed.get("top10_weight_pct"),
                                "source": FETCH_SOURCE + f"（经目标 ETF {target} 穿透）",
                                "source_url": target_url,
                                "caliber": "target_etf_lookthrough",
                                "via_code": target,
                                "note": (
                                    f"{code} 为场外联接基金，直接股票明细仅含少量打新个股"
                                    f"（合计约 {parsed.get('top10_weight_pct')}%），不具代表性；"
                                    f"改用目标 ETF {target} 的前十大持仓穿透。联接基金主要持有目标 ETF，"
                                    "此处为近似口径（权重按目标 ETF 净值占比，未按联接基金持有 ETF 比例缩放）。"
                                ),
                            }
                        )
                        funds[code] = entry
                        continue
                entry.update(
                    {
                        "status": "ok",
                        "report_label": parsed.get("report_label", ""),
                        "report_date": parsed.get("report_date", ""),
                        "holdings": parsed["holdings"],
                        "top10_weight_pct": parsed.get("top10_weight_pct"),
                        "source": FETCH_SOURCE,
                        "source_url": url,
                        "caliber": "fund_top10",
                    }
                )
            else:
                bucket = CODE_BUCKET.get(code, "其他")
                reason = UNAVAILABLE_REASONS.get(
                    bucket,
                    f"天天基金 F10 未返回股票投资明细或未披露（{parsed.get('reason') or '无数据'}），按 N/A 处理",
                )
                entry.update(
                    {
                        "status": "unavailable",
                        "reason": reason,
                        "source": FETCH_SOURCE,
                        "source_url": url,
                        "fetch_note": parsed.get("reason") or "无股票投资明细",
                    }
                )
        except Exception as exc:  # 网络失败如实标注 unavailable，绝不编造
            entry.update(
                {
                    "status": "unavailable",
                    "reason": f"抓取失败，未获取到真实持仓（{exc}），按 N/A 处理，未编造数据",
                    "source": FETCH_SOURCE,
                    "fetch_error": str(exc),
                }
            )
        funds[code] = entry
        if sleep:
            time.sleep(sleep)
    return {
        "schema_version": 1,
        "source": FETCH_SOURCE,
        "url_template": EASTMONEY_JJCC_URL,
        "as_of": _today_iso(),
        "note": (
            "真实抓取的天天基金 F10 最新报告期前十大股票持仓；仅股票型/指数型基金有数据，"
            "债券/货币/黄金等如实标 unavailable。021550.OF 通过目标 ETF 159307 穿透并注明口径。"
            "前十大持仓为公开披露下限近似，报告期存在滞后；不构成投资建议。"
        ),
        "funds": funds,
    }


def refresh_top_holdings_file(path: str | Path | None = None, *, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, Any]:
    out_path = Path(path) if path is not None else ROOT / TOP_HOLDINGS_REL
    data = fetch_fund_top_holdings(codes=codes, **kwargs)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def load_top_holdings(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path is not None else ROOT / TOP_HOLDINGS_REL
    if not p.exists():
        return {"schema_version": 1, "as_of": None, "source": None, "funds": {}}
    return json.loads(p.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 收益相关性（真实 NAV CSV）
# ---------------------------------------------------------------------------

def _read_nav_map(path: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            code = str(row.get("fund_code") or "").strip()
            date = str(row.get("date") or "").strip()[:10]
            nav = _parse_float(row.get("nav") or row.get("unit_nav") or row.get("adj_nav"))
            if code and date and nav is not None and nav > 0:
                out.setdefault(code, {})[date] = nav
    return out


def compute_return_correlations(
    nav_path: str | Path | None = None,
    *,
    codes: Iterable[str] | None = None,
    window: int = 252,
    min_common: int = 60,
) -> dict[str, dict[str, Any]]:
    """从真实复权净值 CSV 计算日收益 Pearson 相关系数（最近 window 个共同交易日）。"""
    p = Path(nav_path) if nav_path is not None else ROOT / NAV_UNIVERSE_REL
    nav_map = _read_nav_map(p)
    code_list = [str(c) for c in (codes if codes is not None else sorted(nav_map.keys()))]
    try:
        source_label = str(p.relative_to(ROOT))
    except ValueError:
        source_label = p.name
    result: dict[str, dict[str, Any]] = {}
    for i in range(len(code_list)):
        for j in range(i + 1, len(code_list)):
            a, b = sorted((code_list[i], code_list[j]))
            key = f"{a}|{b}"
            na, nb = nav_map.get(a, {}), nav_map.get(b, {})
            common = sorted(set(na.keys()) & set(nb.keys()))
            if len(common) > window:
                common = common[-window:]
            obs = len(common) - 1
            info: dict[str, Any] = {
                "a": a,
                "b": b,
                "window_days": window,
                "observations": max(0, obs),
                "start": common[0] if common else "",
                "end": common[-1] if common else "",
                "source": f"{source_label}（复权净值日收益，最近 {window} 个共同交易日）",
            }
            if obs < min_common:
                info["correlation"] = None
                info["reason"] = f"共同交易日不足（{max(0, obs)} < {min_common}），无法计算"
                result[key] = info
                continue
            ra = [na[common[k]] / na[common[k - 1]] - 1.0 for k in range(1, len(common))]
            rb = [nb[common[k]] / nb[common[k - 1]] - 1.0 for k in range(1, len(common))]
            ma = sum(ra) / len(ra)
            mb = sum(rb) / len(rb)
            cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
            va = sum((x - ma) ** 2 for x in ra)
            vb = sum((y - mb) ** 2 for y in rb)
            if va <= 1e-18 or vb <= 1e-18:
                info["correlation"] = None
                info["reason"] = "收益序列方差为 0，无法计算相关系数"
            else:
                info["correlation"] = round(cov / math.sqrt(va * vb), 4)
            result[key] = info
    return result


# ---------------------------------------------------------------------------
# 重叠度 / 集中度计算
# ---------------------------------------------------------------------------

def _normalize_funds(top_holdings: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not top_holdings:
        return {}
    if isinstance(top_holdings, Mapping) and isinstance(top_holdings.get("funds"), Mapping):
        raw_funds = top_holdings["funds"]
    elif isinstance(top_holdings, Mapping) and isinstance(top_holdings.get("funds"), list):
        raw_funds = {str(e.get("code")): e for e in top_holdings["funds"] if isinstance(e, Mapping)}
    elif isinstance(top_holdings, Mapping):
        raw_funds = top_holdings
    else:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for code, entry in raw_funds.items():
        if not isinstance(entry, Mapping):
            continue
        c = str(entry.get("code") or code)
        holdings_raw = entry.get("holdings") or []
        holdings: list[dict[str, Any]] = []
        for h in holdings_raw:
            if not isinstance(h, Mapping):
                continue
            w = _parse_float(h.get("weight"))
            if w is None or w < 0:
                continue
            key_code = str(h.get("code") or "").strip().upper()
            key_name = str(h.get("name") or "").strip()
            if not key_code and not key_name:
                continue
            holdings.append(
                {
                    "code": key_code,
                    "name": key_name or key_code,
                    "weight": w,
                    "_key": key_code or key_name.upper(),
                }
            )
        status = str(entry.get("status") or ("ok" if holdings else "unavailable"))
        available = status == "ok" and bool(holdings) and any(h["weight"] > 0 for h in holdings)
        reason = str(entry.get("reason") or "")
        if status == "ok" and not available:
            available = False
            reason = reason or "前十大权重为空/均为 0，按 N/A 处理"
        out[c] = {
            "code": c,
            "name": str(entry.get("name") or c),
            "status": "ok" if available else "unavailable",
            "report_date": str(entry.get("report_date") or ""),
            "report_label": str(entry.get("report_label") or ""),
            "source": str(entry.get("source") or ""),
            "caliber": str(entry.get("caliber") or "fund_top10"),
            "via_code": entry.get("via_code"),
            "note": str(entry.get("note") or ""),
            "reason": reason,
            "holdings": holdings,
            "holdings_count": len(holdings),
            "top10_weight_pct": round(sum(h["weight"] for h in holdings), 2) if holdings else 0.0,
            "available": available,
        }
    return out


def _corr_lookup(correlations: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    if not correlations:
        return lookup
    if isinstance(correlations, Mapping) and "correlations" in correlations and isinstance(correlations["correlations"], Mapping):
        correlations = correlations["correlations"]
    items: list[tuple[str, Any]] = []
    if isinstance(correlations, Mapping):
        items = list(correlations.items())
    else:
        for item in correlations:
            if isinstance(item, Mapping) and item.get("a") and item.get("b"):
                key = "|".join(sorted((str(item["a"]), str(item["b"]))))
                items.append((key, item))
    for key, value in items:
        if "|" in key:
            a, b = key.split("|", 1)
            norm = "|".join(sorted((a, b)))
        else:
            norm = key
        if isinstance(value, Mapping):
            corr = _parse_float(value.get("correlation"))
            meta = dict(value)
            meta["correlation"] = corr
        else:
            corr = _parse_float(value)
            meta = {"correlation": corr}
        lookup[norm] = meta
    return lookup


def _fund_overlap(fa: Mapping[str, Any], fb: Mapping[str, Any]) -> dict[str, Any]:
    ma = {h["_key"]: h for h in fa.get("holdings", [])}
    mb = {h["_key"]: h for h in fb.get("holdings", [])}
    shared: list[dict[str, Any]] = []
    score = 0.0
    union_minmax = 0.0
    common_keys = sorted(set(ma.keys()) & set(mb.keys()))
    for key in common_keys:
        wa = float(ma[key]["weight"])
        wb = float(mb[key]["weight"])
        mn = min(wa, wb)
        score += mn
        union_minmax += max(wa, wb)
        shared.append(
            {
                "code": ma[key]["code"] or mb[key]["code"],
                "name": ma[key]["name"] or mb[key]["name"],
                "weight_a": round(wa, 2),
                "weight_b": round(wb, 2),
                "overlap": round(mn, 2),
            }
        )
    shared.sort(key=lambda s: (-s["overlap"], s["code"]))
    # 并集权重和（仅 top10 内）：用于给出相对交集占比参考
    total_a = sum(h["weight"] for h in ma.values())
    total_b = sum(h["weight"] for h in mb.values())
    denom_union = total_a + total_b - score
    ratio = (score / denom_union) if denom_union > 0 else 0.0
    return {
        "score": round(score, 2),
        "common_weight_pct": round(score, 2),
        "jaccard_weight": round(ratio, 4),
        "shared": shared,
        "shared_count": len(shared),
    }


def compute_concentration(
    top_holdings: Mapping[str, Any] | None,
    portfolio_weights: Mapping[str, float],
    *,
    name: str = "",
) -> dict[str, Any]:
    """组合层穿透集中度：底层单只股票合计权重、前 N 大、缺失覆盖度提示。"""
    funds = _normalize_funds(top_holdings)
    raw_weights: dict[str, float] = {}
    for code, value in (portfolio_weights or {}).items():
        try:
            w = float(value)
        except (TypeError, ValueError):
            continue
        if w > 0:
            raw_weights[str(code)] = w
    total_input = sum(raw_weights.values())
    # 输入既可为小数权重（合计≈1），也可为百分比（合计≈100）
    if total_input > 1.5 and total_input <= 101.0:
        raw_weights = {k: v / 100.0 for k, v in raw_weights.items()}
        total_input = sum(raw_weights.values())
    weights = raw_weights
    stock_map: dict[str, dict[str, Any]] = {}
    covered_weight = 0.0
    missing: list[dict[str, Any]] = []
    for code, w in weights.items():
        entry = funds.get(code)
        if not entry or not entry.get("available"):
            reason = (entry or {}).get("reason") or "未在持仓数据中/无股票前十大明细"
            missing.append(
                {
                    "code": code,
                    "name": (entry or {}).get("name", code),
                    "weight_pct": round(w * 100.0, 2),
                    "reason": reason,
                }
            )
            continue
        covered_weight += w
        for h in entry["holdings"]:
            contrib_pct = w * float(h["weight"])  # w 为小数，h.weight 为占基金净值百分比 -> 组合百分比
            if contrib_pct <= 0:
                continue
            key = h["_key"]
            item = stock_map.get(key)
            if item is None:
                item = {
                    "code": h["code"],
                    "name": h["name"],
                    "weight_pct": 0.0,
                    "funds": [],
                }
                stock_map[key] = item
            item["weight_pct"] += contrib_pct
            item["funds"].append({"code": code, "weight": round(float(h["weight"]), 2), "contribution_pct": round(contrib_pct, 4)})
    stocks = sorted(stock_map.values(), key=lambda s: (-s["weight_pct"], s["code"]))
    for s in stocks:
        s["weight_pct"] = round(s["weight_pct"], 4)
    def top_sum(n: int) -> float:
        return round(sum(s["weight_pct"] for s in stocks[:n]), 4)
    disclosed = round(sum(s["weight_pct"] for s in stocks), 4)
    coverage_pct = round(covered_weight * 100.0, 2)
    hhi = round(sum((s["weight_pct"] / 100.0) ** 2 for s in stocks), 6)
    return {
        "name": name or "portfolio",
        "weights": {k: round(v, 6) for k, v in weights.items()},
        "weight_sum": round(sum(weights.values()), 6),
        "coverage_pct": coverage_pct,
        "missing": missing,
        "disclosed_weight_pct": disclosed,
        "undisclosed_weight_pct": round(max(0.0, coverage_pct - disclosed), 4),
        "stock_count": len(stocks),
        "stocks": stocks[:30],
        "top1_pct": top_sum(1),
        "top3_pct": top_sum(3),
        "top5_pct": top_sum(5),
        "top10_pct": top_sum(10),
        "hhi": hhi,
        "note": (
            "穿透仅覆盖已披露的前十大股票持仓；各基金未披露的其余持仓/现金/债券"
            "不计入单只股票权重（计入 undisclosed_weight_pct），因此集中度同样是已披露口径的下限近似。"
        ),
    }


def compute_overlap(
    top_holdings: Mapping[str, Any] | None,
    *,
    correlations: Mapping[str, Any] | Iterable[Mapping[str, Any]] | None = None,
    portfolio_weights: Mapping[str, float] | None = None,
    concentration_name: str = "",
    high_overlap_threshold: float = DEFAULT_HIGH_OVERLAP,
    high_corr_threshold: float = DEFAULT_HIGH_CORR,
) -> dict[str, Any]:
    """计算两两前十大股票重叠度、相关性摘要、可得性与（可选）组合层集中度。

    重叠度定义：两只基金前十大持仓中，同一股票取两者权重较小值之和（单位：百分点，0-100）。
    即 score(a,b) = Σ_stock min(weight_a, weight_b)，是真实全持仓重叠的**下限近似**。
    """
    funds = _normalize_funds(top_holdings)
    corr_map = _corr_lookup(correlations)
    codes = sorted(funds.keys())
    available_codes = [c for c in codes if funds[c]["available"]]
    unavailable = [
        {
            "code": c,
            "name": funds[c]["name"],
            "reason": funds[c]["reason"] or "无股票前十大持仓明细",
            "caliber": funds[c]["caliber"],
        }
        for c in codes
        if not funds[c]["available"]
    ]
    pair_rows: list[dict[str, Any]] = []
    pair_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    warnings: list[dict[str, Any]] = []
    for i in range(len(available_codes)):
        for j in range(i + 1, len(available_codes)):
            ca, cb = available_codes[i], available_codes[j]
            fa, fb = funds[ca], funds[cb]
            ov = _fund_overlap(fa, fb)
            ckey = "|".join(sorted((ca, cb)))
            cinfo = corr_map.get(ckey, {})
            corr = cinfo.get("correlation") if isinstance(cinfo, Mapping) else None
            if isinstance(cinfo, Mapping):
                corr = _parse_float(cinfo.get("correlation"))
            level = "low"
            if ov["score"] >= high_overlap_threshold:
                level = "high"
            elif ov["score"] >= high_overlap_threshold / 2.0:
                level = "medium"
            corr_high = corr is not None and corr >= high_corr_threshold
            row = {
                "a": ca,
                "b": cb,
                "name_a": fa["name"],
                "name_b": fb["name"],
                **ov,
                "correlation": corr,
                "correlation_meta": {
                    k: v for k, v in (cinfo.items() if isinstance(cinfo, Mapping) else [])
                    if k in ("window_days", "observations", "start", "end", "source", "reason")
                },
                "level": level,
                "correlation_high": corr_high,
            }
            pair_rows.append(row)
            pair_lookup[(ca, cb)] = row
            if level == "high" or corr_high:
                shared_names = "、".join(s["name"] or s["code"] for s in ov["shared"][:5]) or "无共同前十大"
                parts = []
                if level == "high":
                    parts.append(f"前十大重叠 {ov['score']:.2f} 分（共同标的：{shared_names}）")
                else:
                    parts.append(f"前十大重叠 {ov['score']:.2f} 分")
                if corr is not None:
                    obs = row["correlation_meta"].get("observations") or row["correlation_meta"].get("window_days") or ""
                    parts.append(f"日收益相关性 {corr:.2f}（{obs} 个交易日）")
                if level == "high" and corr_high:
                    conclusion = "底层持仓与走势高度重合，注意重复配置"
                elif level == "high":
                    conclusion = "底层前十大持仓重叠较高，注意重复配置"
                else:
                    conclusion = "日收益相关性高，注意风险分散不足"
                warnings.append(
                    {
                        "a": ca,
                        "b": cb,
                        "name_a": fa["name"],
                        "name_b": fb["name"],
                        "score": ov["score"],
                        "correlation": corr,
                        "level": level,
                        "correlation_high": corr_high,
                        "text": f"{ca} {fa['name']} × {cb} {fb['name']}：" + "；".join(parts) + f"——{conclusion}。",
                    }
                )
    warnings.sort(key=lambda w: (-w["score"], -(w["correlation"] or -1)))
    pair_rows.sort(key=lambda p: (-p["score"], p["a"], p["b"]))
    matrix: dict[str, dict[str, float | None]] = {}
    for a in codes:
        row: dict[str, float | None] = {}
        for b in codes:
            if a == b:
                row[b] = 100.0 if funds[a]["available"] else None
            elif not (funds[a]["available"] and funds[b]["available"]):
                row[b] = None
            else:
                key = (a, b) if (a, b) in pair_lookup else (b, a)
                row[b] = pair_lookup[key]["score"]
        matrix[a] = row
    compact_funds: dict[str, Any] = {}
    for c in codes:
        f = funds[c]
        compact_funds[c] = {
            "code": f["code"],
            "name": f["name"],
            "status": f["status"],
            "available": f["available"],
            "report_date": f["report_date"],
            "report_label": f["report_label"],
            "caliber": f["caliber"],
            "via_code": f["via_code"],
            "source": f["source"],
            "holdings_count": f["holdings_count"],
            "top10_weight_pct": f["top10_weight_pct"],
            "reason": f["reason"],
            "note": f["note"],
            "holdings": [
                {"code": h["code"], "name": h["name"], "weight": round(h["weight"], 2)}
                for h in f["holdings"]
            ],
        }
    result: dict[str, Any] = {
        "schema_version": 1,
        "method": "pairwise_top10_min_weight_sum",
        "method_note": (
            "重叠度 = 两只基金前十大持仓中相同股票（按股票代码匹配）取两者占净值比例较小值之和，"
            "单位百分点（0-100）；只基于公开前十大持仓，是真实全持仓重叠的下限近似。"
        ),
        "as_of": top_holdings.get("as_of") if isinstance(top_holdings, Mapping) else _today_iso(),
        "source": top_holdings.get("source") if isinstance(top_holdings, Mapping) else None,
        "thresholds": {"high_overlap_score": high_overlap_threshold, "high_correlation": high_corr_threshold},
        "funds": compact_funds,
        "available_codes": available_codes,
        "unavailable": unavailable,
        "pairs": pair_rows,
        "matrix": matrix,
        "high_overlap_warnings": warnings,
        "fund_count": len(codes),
        "available_count": len(available_codes),
        "unavailable_count": len(unavailable),
    }
    if portfolio_weights is not None:
        result["concentration"] = compute_concentration(
            top_holdings, portfolio_weights, name=concentration_name
        )
    return result


def build_overlap_dataset(
    top_holdings: Mapping[str, Any] | None = None,
    *,
    root: str | Path | None = None,
    nav_path: str | Path | None = None,
    window: int = 252,
) -> dict[str, Any]:
    """组装 ``data/fund_overlap.json``：真实重叠、相关性、不可得列表与组合集中度。"""
    base = Path(root) if root is not None else ROOT
    top = dict(top_holdings) if top_holdings is not None else load_top_holdings(base / TOP_HOLDINGS_REL)
    funds = _normalize_funds(top)
    codes = sorted(funds.keys())
    nav_file = Path(nav_path) if nav_path is not None else base / NAV_UNIVERSE_REL
    correlations = compute_return_correlations(nav_file, codes=codes, window=window)
    dataset = compute_overlap(top, correlations=correlations)
    dataset["correlations"] = correlations
    dataset["correlation_source"] = {
        "file": str(nav_file.relative_to(base)) if nav_file.is_relative_to(base) else str(nav_file),
        "method": "日收益率 Pearson 相关系数（复权净值）",
        "window_days": window,
        "min_common_days": 60,
        "note": "复用仓库真实 NAV CSV 计算，窗口为最近 252 个共同交易日；与基金前十大持仓口径独立。",
    }
    dataset["as_of"] = _today_iso()
    dataset["top_holdings_as_of"] = top.get("as_of")
    concentrations: list[dict[str, Any]] = []
    sample_weights: dict[str, float] = {}
    sample_file = base / "data" / "sample_portfolio.json"
    if sample_file.exists():
        try:
            sample = json.loads(sample_file.read_text(encoding="utf-8"))
            for item in sample.get("funds") or []:
                if isinstance(item, Mapping) and item.get("code"):
                    try:
                        w = float(item.get("target_weight") or 0)
                    except (TypeError, ValueError):
                        w = 0.0
                    if w > 0:
                        sample_weights[str(item["code"])] = w
            if sample_weights:
                conc = compute_concentration(top, sample_weights, name="示例组合（data/sample_portfolio.json 目标权重）")
                conc["id"] = "sample_portfolio"
                conc["label"] = "示例组合（目标权重）"
                concentrations.append(conc)
        except (OSError, json.JSONDecodeError):
            pass
    available_codes = dataset.get("available_codes") or []
    if available_codes:
        eq = {c: 1.0 / len(available_codes) for c in available_codes}
        conc = compute_concentration(top, eq, name="等权可用池（仅已披露前十大的基金）")
        conc["id"] = "equal_weight_available"
        conc["label"] = "等权可用池（仅可得前十大）"
        concentrations.append(conc)
    dataset["concentrations"] = concentrations
    dataset["sources"] = {
        "top_holdings": {
            "file": str(TOP_HOLDINGS_REL),
            "source": top.get("source") or FETCH_SOURCE,
            "as_of": top.get("as_of"),
            "report_dates": {
                c: funds[c]["report_date"] for c in codes if funds[c]["report_date"]
            },
            "url_template": EASTMONEY_JJCC_URL,
            "calibers": {
                "fund_top10": "基金自身最新报告期前十大股票持仓",
                "target_etf_lookthrough": "021550.OF 通过目标 ETF 159307 前十大持仓穿透（近似口径）",
            },
        },
        "correlations": dataset["correlation_source"],
    }
    dataset["disclaimer"] = (
        "数据来自公开披露（天天基金 F10 前十大持仓）与仓库真实净值；仅有前十大持仓，"
        "重叠度/集中度为已披露口径下限近似，报告期存在滞后；不构成投资建议。"
    )
    return dataset


def refresh_overlap_file(
    path: str | Path | None = None,
    *,
    top_holdings: Mapping[str, Any] | None = None,
    root: str | Path | None = None,
) -> dict[str, Any]:
    out_path = Path(path) if path is not None else ROOT / OVERLAP_REL
    dataset = build_overlap_dataset(top_holdings=top_holdings, root=root)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(dataset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dataset


def load_overlap_data(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path is not None else ROOT / OVERLAP_REL
    if not p.exists():
        return {"schema_version": 1, "funds": {}, "unavailable": [], "pairs": [], "matrix": {}}
    return json.loads(p.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# HTML 穿透段（自包含 CSS/HTML，无外链/无脚本）
# ---------------------------------------------------------------------------

LOOKTHROUGH_CSS = r'''
.lookthrough-section {
  --lt-text: var(--text, #1f2937);
  --lt-muted: var(--muted, #6b7280);
  --lt-bg: var(--card-bg, var(--card, #ffffff));
  --lt-border: var(--border, #d8dee9);
  --lt-accent: var(--accent, #2563eb);
  color: var(--lt-text);
  background: var(--lt-bg);
  border: 1px solid var(--lt-border);
  border-radius: 12px;
  padding: 16px;
  margin: 16px 0;
  max-width: 100%;
  box-sizing: border-box;
  overflow-wrap: anywhere;
}
.lookthrough-section *, .lookthrough-section *::before, .lookthrough-section *::after { box-sizing: border-box; }
.lookthrough-section h2 { margin: 4px 0 8px; font-size: 1.2rem; }
.lookthrough-section h3 { margin: 16px 0 8px; font-size: 1rem; }
.lookthrough-section h4 { margin: 10px 0 6px; font-size: .92rem; }
.lookthrough-section .lt-eyebrow { font-size: .75rem; letter-spacing: .06em; color: var(--lt-muted); text-transform: uppercase; }
.lookthrough-section .lt-note {
  border: 1px dashed var(--lt-border); border-radius: 8px; padding: 8px 10px;
  font-size: .85rem; color: var(--lt-muted); margin: 8px 0;
}
.lookthrough-section .lt-table-wrap { width: 100%; max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
.lookthrough-section table { border-collapse: collapse; font-size: .82rem; }
.lookthrough-section .lt-matrix { width: auto; min-width: 100%; }
.lookthrough-section .lt-matrix th, .lookthrough-section .lt-matrix td {
  border: 1px solid var(--lt-border); padding: 4px 6px; text-align: center; min-width: 42px; white-space: nowrap;
}
.lookthrough-section .lt-matrix th.lt-row-head { text-align: left; position: sticky; left: 0; background: var(--lt-bg); z-index: 1; min-width: 132px; }
.lookthrough-section .lt-matrix td.lt-na { color: var(--lt-muted); background: var(--lt-na-bg, #f3f4f6); }
.lookthrough-section .lt-matrix td.lt-diag { color: var(--lt-muted); background: var(--lt-na-bg, #f3f4f6); }
.lookthrough-section .lt-legend { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: .78rem; color: var(--lt-muted); margin: 6px 0; }
.lookthrough-section .lt-legend span.lt-swatch { display: inline-block; width: 26px; height: 12px; border-radius: 3px; border: 1px solid var(--lt-border); vertical-align: middle; }
.lookthrough-section .lt-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }
.lookthrough-section .lt-card { border: 1px solid var(--lt-border); border-radius: 10px; padding: 10px 12px; background: var(--lt-bg); min-width: 0; }
.lookthrough-section .lt-stats { display: flex; flex-wrap: wrap; gap: 8px; margin: 6px 0 8px; }
.lookthrough-section .lt-stat { border: 1px solid var(--lt-border); border-radius: 8px; padding: 6px 8px; font-size: .78rem; color: var(--lt-muted); }
.lookthrough-section .lt-stat strong { display: block; font-size: .95rem; color: var(--lt-text); font-variant-numeric: tabular-nums; }
.lookthrough-section .lt-bar-row { display: grid; grid-template-columns: minmax(70px, 34%) 1fr auto; gap: 6px; align-items: center; margin: 4px 0; font-size: .8rem; }
.lookthrough-section .lt-bar-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lookthrough-section .lt-bar-track { background: var(--lt-track-bg, #eef2f7); border-radius: 4px; height: 10px; overflow: hidden; min-width: 40px; }
.lookthrough-section .lt-bar-fill { display: block; height: 10px; border-radius: 4px; background: var(--lt-accent, #2563eb); }
.lookthrough-section .lt-bar-fill.lt-warn { background: var(--lt-warn, #ea580c); }
.lookthrough-section .lt-bar-value { font-variant-numeric: tabular-nums; white-space: nowrap; }
.lookthrough-section .lt-warn-list { margin: 4px 0 0 18px; padding: 0; font-size: .85rem; }
.lookthrough-section .lt-warn-list li { margin: 4px 0; }
.lookthrough-section .lt-badge { display: inline-block; font-size: .72rem; border: 1px solid var(--lt-border); border-radius: 999px; padding: 1px 7px; color: var(--lt-muted); }
.lookthrough-section .small { font-size: .82rem; }
.lookthrough-section .muted { color: var(--lt-muted); }
.lookthrough-section .num { text-align: right; font-variant-numeric: tabular-nums; }
.lookthrough-section .lt-table-wrap table th, .lookthrough-section .lt-table-wrap table td {
  border-bottom: 1px solid var(--lt-border); padding: 5px 8px; text-align: left; white-space: nowrap;
}
.lookthrough-section details { margin-top: 10px; border: 1px solid var(--lt-border); border-radius: 8px; padding: 8px 10px; }
.lookthrough-section summary { cursor: pointer; font-weight: 600; }
@media (max-width: 520px) {
  .lookthrough-section { padding: 10px; border-radius: 10px; }
  .lookthrough-section .lt-matrix th, .lookthrough-section .lt-matrix td { padding: 3px 4px; min-width: 36px; font-size: .74rem; }
  .lookthrough-section .lt-matrix th.lt-row-head { min-width: 104px; max-width: 118px; overflow: hidden; text-overflow: ellipsis; }
  .lookthrough-section .lt-bar-row { grid-template-columns: minmax(60px, 38%) 1fr auto; }
  .lookthrough-section .lt-table-wrap table th, .lookthrough-section .lt-table-wrap table td { padding: 4px 6px; font-size: .76rem; }
}
'''


def _heat_color(score: float | None) -> tuple[str, str]:
    """返回 (背景色, 文字色)。分数 0-100，越高越红/橙。"""
    if score is None:
        return "var(--lt-na-bg, #f3f4f6)", "var(--lt-muted, #6b7280)"
    if score <= 0.01:
        return "var(--lt-bg, #ffffff)", "var(--lt-muted, #6b7280)"
    alpha = min(0.82, 0.12 + (float(score) / 60.0) * 0.70)
    bg = f"rgba(220, 38, 38, {alpha:.2f})"
    fg = "#ffffff" if alpha >= 0.48 else "#7f1d1d"
    return bg, fg


def _bar_rows_html(items: list[tuple[str, float, bool]], *, unit: str = "%", digits: int = 2) -> str:
    if not items:
        return '<p class="small muted">暂无可展示数据。</p>'
    max_val = max((abs(v) for _, v, _ in items), default=0.0) or 1.0
    rows = []
    for label, value, warn in items:
        width = max(0.0, min(100.0, abs(value) / max_val * 100.0))
        cls = "lt-bar-fill lt-warn" if warn else "lt-bar-fill"
        rows.append(
            '<div class="lt-bar-row">'
            f'<span class="lt-bar-label" title="{html.escape(label)}">{html.escape(label)}</span>'
            f'<span class="lt-bar-track" role="img" aria-label="{html.escape(label)} {value:.{digits}f}{unit}">'
            f'<span class="{cls}" style="width:{width:.1f}%"></span></span>'
            f'<span class="lt-bar-value">{value:.{digits}f}{unit}</span>'
            "</div>"
        )
    return "".join(rows)


def render_lookthrough_html(
    overlap: Mapping[str, Any] | None = None,
    *,
    portfolios: Iterable[Mapping[str, Any]] | None = None,
) -> str:
    """渲染持仓穿透 HTML 段（自包含、无外链脚本/CDN、移动端 360px 不溢出）。

    - 热力矩阵：两两基金前十大重叠度（0-100 分）；不可得基金显示 N/A。
    - 集中度横条：每个组合穿透后前 N 大集中度与单只股票权重（已披露前十大口径）。
    - 重叠过高提示、unavailable 说明、折叠方法与免责声明。
    """
    data: dict[str, Any] = dict(overlap) if overlap is not None else load_overlap_data()
    funds = data.get("funds") if isinstance(data.get("funds"), Mapping) else {}
    matrix = data.get("matrix") if isinstance(data.get("matrix"), Mapping) else {}
    codes = list(matrix.keys()) if matrix else list(funds.keys())
    as_of = str(data.get("as_of") or "N/A")
    top_as_of = str(data.get("top_holdings_as_of") or data.get("as_of") or "N/A")
    available_count = data.get("available_count", sum(1 for c in funds.values() if c.get("available")))
    unavailable_count = data.get("unavailable_count", sum(1 for c in funds.values() if not c.get("available")))
    source = str(data.get("source") or (data.get("sources") or {}).get("top_holdings", {}).get("source") or FETCH_SOURCE)

    # 热力矩阵
    matrix_head = "".join(
        f'<th title="{html.escape(str((funds.get(c) or {}).get("name") or c))}">{html.escape(c)}</th>'
        for c in codes
    )
    matrix_rows = []
    for a in codes:
        fa = funds.get(a) or {}
        row_cells = []
        for b in codes:
            if a == b:
                if fa.get("available"):
                    row_cells.append('<td class="lt-diag" title="同一基金">—</td>')
                else:
                    row_cells.append('<td class="lt-na" title="无股票前十大持仓">N/A</td>')
                continue
            val = (matrix.get(a) or {}).get(b)
            if val is None:
                reason = str((funds.get(b) or {}).get("reason") or (fa.get("reason") or "无前十大持仓"))
                row_cells.append(f'<td class="lt-na" title="{html.escape(a)} × {html.escape(b)}：N/A（{html.escape(reason)}）">N/A</td>')
            else:
                bg, fg = _heat_color(float(val))
                title = f"{a} × {b} 前十大重叠 {float(val):.2f} 分"
                row_cells.append(
                    f'<td style="background:{bg};color:{fg}" title="{html.escape(title)}">{float(val):.1f}</td>'
                )
        matrix_rows.append(
            f'<tr><th class="lt-row-head" title="{html.escape(str(fa.get("name") or a))}">{html.escape(a)} '
            f'{html.escape(str(fa.get("name") or ""))}</th>{"".join(row_cells)}</tr>'
        )
    matrix_html = (
        '<div class="lt-table-wrap"><table class="lt-matrix" aria-label="基金前十大持仓重叠热力矩阵">'
        f"<thead><tr><th class=\"lt-row-head\">基金（代码 名称）</th>{matrix_head}</tr></thead>"
        f"<tbody>{''.join(matrix_rows)}</tbody></table></div>"
    ) if codes else '<p class="small muted">暂无穿透数据。</p>'

    # 重叠过高提示
    warns = data.get("high_overlap_warnings") or []
    if warns:
        warn_items = "".join(
            "<li>" + html.escape(str(w.get("text") or f"{w.get('a')} × {w.get('b')}")) + "</li>" for w in warns
        )
        warnings_html = f'<ul class="lt-warn-list">{warn_items}</ul>'
    else:
        warnings_html = '<p class="small muted">当前数据下未发现超过阈值的重叠/相关性组合。</p>'

    # 组合集中度
    concentration_entries: list[dict[str, Any]] = []
    if portfolios is not None:
        for i, pf in enumerate(portfolios):
            if not isinstance(pf, Mapping):
                continue
            weights = pf.get("weights") if isinstance(pf.get("weights"), Mapping) else pf
            name = str(pf.get("name") or pf.get("label") or pf.get("id") or f"组合 {i + 1}")
            try:
                conc = compute_concentration(data, {str(k): v for k, v in weights.items()}, name=name)
            except Exception:
                continue
            conc["id"] = str(pf.get("id") or f"portfolio_{i + 1}")
            conc["label"] = name
            concentration_entries.append(conc)
    else:
        concentration_entries = [c for c in (data.get("concentrations") or []) if isinstance(c, Mapping)]

    conc_cards: list[str] = []
    for conc in concentration_entries:
        label = str(conc.get("label") or conc.get("name") or conc.get("id") or "组合")
        coverage = float(conc.get("coverage_pct") or 0.0)
        top_items = [
            ("前1大", float(conc.get("top1_pct") or 0.0), False),
            ("前3大", float(conc.get("top3_pct") or 0.0), False),
            ("前5大", float(conc.get("top5_pct") or 0.0), False),
            ("前10大", float(conc.get("top10_pct") or 0.0), float(conc.get("top10_pct") or 0.0) >= 15.0),
        ]
        stocks = conc.get("stocks") or []
        stock_items = [
            (f"{s.get('name') or s.get('code')}（{s.get('code') or ''}）", float(s.get("weight_pct") or 0.0), float(s.get("weight_pct") or 0.0) >= 2.0)
            for s in stocks[:10]
        ]
        missing = conc.get("missing") or []
        missing_html = ""
        if missing:
            missing_html = '<p class="small muted">缺失覆盖：' + "；".join(
                f"{html.escape(str(m.get('code')))} {html.escape(str(m.get('name') or ''))}（{float(m.get('weight_pct') or 0):.2f}% 权重，{html.escape(str(m.get('reason') or '无股票前十大'))}）"
                for m in missing
            ) + "</p>"
        conc_cards.append(
            '<div class="lt-card">'
            f"<h4>{html.escape(label)}</h4>"
            '<div class="lt-stats">'
            f'<span class="lt-stat">覆盖度<strong>{coverage:.1f}%</strong></span>'
            f'<span class="lt-stat">已披露穿透<strong>{float(conc.get("disclosed_weight_pct") or 0):.2f}%</strong></span>'
            f'<span class="lt-stat">前1大<strong>{float(conc.get("top1_pct") or 0):.2f}%</strong></span>'
            f'<span class="lt-stat">前5大<strong>{float(conc.get("top5_pct") or 0):.2f}%</strong></span>'
            f'<span class="lt-stat">前10大<strong>{float(conc.get("top10_pct") or 0):.2f}%</strong></span>'
            f'<span class="lt-stat">HHI<strong>{float(conc.get("hhi") or 0):.4f}</strong></span>'
            "</div>"
            "<h4>集中度（已披露前十大口径，横条相对最大值）</h4>"
            + _bar_rows_html(top_items)
            + "<h4>穿透后单只股票合计权重 Top 10</h4>"
            + _bar_rows_html(stock_items)
            + '<p class="small muted">未披露的其余持仓/现金/债券合计 ' + f'{float(conc.get("undisclosed_weight_pct") or 0):.2f}%</p>'
            + missing_html
            + "</div>"
        )
    conc_html = f'<div class="lt-grid">{"".join(conc_cards)}</div>' if conc_cards else '<p class="small muted">暂无组合集中度数据。</p>'

    # unavailable 列表
    unavailable = data.get("unavailable") or []
    if unavailable:
        un_rows = "".join(
            f"<tr><td>{html.escape(str(u.get('code')))}</td><td>{html.escape(str(u.get('name') or ''))}</td>"
            f"<td>{html.escape(str(u.get('reason') or '无股票前十大持仓，按 N/A 处理'))}</td></tr>"
            for u in unavailable
        )
        unavailable_html = (
            '<div class="lt-table-wrap"><table><thead><tr><th>代码</th><th>名称</th><th>不可得原因（N/A）</th></tr></thead>'
            f"<tbody>{un_rows}</tbody></table></div>"
        )
    else:
        unavailable_html = '<p class="small muted">所有基金均有前十大持仓数据。</p>'

    # 基金报告期/口径
    fund_rows = []
    for code in codes:
        f = funds.get(code) or {}
        cal = str(f.get("caliber") or "fund_top10")
        cal_label = "目标 ETF 穿透（近似）" if cal == "target_etf_lookthrough" else "基金前十大"
        fund_rows.append(
            f"<tr><td>{html.escape(code)}</td><td>{html.escape(str(f.get('name') or ''))}</td>"
            f"<td>{html.escape(str(f.get('report_date') or '—'))}</td>"
            f"<td>{'可得' if f.get('available') else 'N/A'}</td>"
            f"<td>{html.escape(cal_label)}</td>"
            f"<td class=\"num\">{float(f.get('top10_weight_pct') or 0):.2f}%</td></tr>"
        )
    funds_table = (
        '<div class="lt-table-wrap"><table><thead><tr><th>代码</th><th>名称</th><th>报告期</th><th>前十大状态</th>'
        '<th>口径</th><th class="num">前十大合计占净值</th></tr></thead>'
        f"<tbody>{''.join(fund_rows)}</tbody></table></div>"
    )

    corr_source = data.get("correlation_source") or {}
    corr_note = ""
    if corr_source:
        corr_note = (
            f"收益相关性来源：{html.escape(str(corr_source.get('file') or 'data/fund_universe_nav.csv'))}"
            f"（{html.escape(str(corr_source.get('method') or '日收益 Pearson'))}，"
            f"窗口最近 {int(corr_source.get('window_days') or 252)} 个共同交易日，"
            f"至少 {int(corr_source.get('min_common_days') or 60)} 个观测）。"
        )
    top_source_note = (data.get("sources") or {}).get("top_holdings") if isinstance(data.get("sources"), Mapping) else {}
    source_as_of = str((top_source_note or {}).get("as_of") or top_as_of)

    return f"""
<section class="card lookthrough-section" id="lookthrough-section" aria-labelledby="lookthrough-title">
  <style>{LOOKTHROUGH_CSS}</style>
  <div class="lt-eyebrow">LOOK-THROUGH · 前十大持仓穿透</div>
  <h2 id="lookthrough-title">持仓穿透：底层重叠热力、相关性与集中度</h2>
  <p class="small muted">前十大股票重叠度 = 两只基金共同股票取权重较小值之和（0-100 分）；仅基于公开前十大持仓，是真实全持仓重叠的下限近似，报告期存在滞后。数据 as_of {html.escape(as_of)}（持仓抓取 {html.escape(source_as_of)}）。</p>
  <div class="lt-note" role="note"><strong>怎么读：</strong>矩阵颜色越红=底层前十大重叠越高；N/A=该基金无股票前十大持仓（债券/货币/黄金等）；下方横条为各组合穿透后的单只股票合计权重与前 N 大集中度。仅研究展示，不构成投资建议。</div>
  <div class="lt-stats">
    <span class="lt-stat">基金数<strong>{int(data.get('fund_count') or len(codes))}</strong></span>
    <span class="lt-stat">有真实前十大<strong>{int(available_count)}</strong></span>
    <span class="lt-stat">unavailable（N/A）<strong>{int(unavailable_count)}</strong></span>
    <span class="lt-stat">数据日期<strong>{html.escape(as_of)}</strong></span>
  </div>

  <h3>两两底层股票重叠矩阵（前十大，0-100 分）</h3>
  <div class="lt-legend"><span>0 分</span>
    <span class="lt-swatch" style="background:var(--lt-bg, #ffffff)"></span>
    <span class="lt-swatch" style="background:rgba(220,38,38,0.25)"></span>
    <span class="lt-swatch" style="background:rgba(220,38,38,0.50)"></span>
    <span class="lt-swatch" style="background:rgba(220,38,38,0.78)"></span>
    <span>≥60 分</span><span class="lt-badge">N/A = 无股票前十大持仓</span></div>
  {matrix_html}

  <h3>重叠 / 相关性过高提示</h3>
  {warnings_html}

  <h3>组合层集中度（穿透到单只股票）</h3>
  <p class="small muted">集中度 = 组合权重 × 基金前十大中该股票占净值比例；仅统计已披露前十大，未披露部分与 unavailable 基金不计入单只股票权重，覆盖度见各卡片。</p>
  {conc_html}

  <h3>Unavailable / N/A 说明</h3>
  {unavailable_html}

  <details>
    <summary>方法、数据来源、报告期与免责声明</summary>
    <div class="small muted">
      <p><strong>重叠度定义：</strong>{html.escape(str(data.get('method_note') or 'Σ_stock min(weight_a, weight_b)，仅前十大持仓'))}。阈值：前十大重叠 ≥ {float((data.get('thresholds') or {}).get('high_overlap_score', DEFAULT_HIGH_OVERLAP)):.1f} 分或日收益相关性 ≥ {float((data.get('thresholds') or {}).get('high_correlation', DEFAULT_HIGH_CORR)):.2f} 触发提示。</p>
      <p><strong>前十大持仓来源：</strong>{html.escape(source)}；数据文件 data/fund_top_holdings.json 与 data/fund_overlap.json。报告期见下表（最新可得报告期，存在披露滞后）。021550.OF 为场外联接，直接股票明细仅为打新个股，改用目标 ETF 159307 前十大持仓穿透，属近似口径。</p>
      <p>{corr_note}</p>
      <p><strong>局限：</strong>公开数据只有前十大持仓 → 重叠度/集中度是下限近似而非全持仓真实重叠；债券/货币/黄金无股票前十大 → 重叠度 N/A，集中度覆盖度扣除；QDII 净值与报告期可能滞后；基金转换/拆分/份额折算不在此模块处理。</p>
      <p><strong>如何刷新：</strong>在仓库根目录运行 <code>python3 -m fund_portfolio.lookthrough refresh</code>（重新抓取真实前十大并重建 data/fund_overlap.json），或分别运行 <code>fetch</code> / <code>build</code>。详见 docs/import-lookthrough.md。</p>
      <p><strong>免责声明：</strong>{html.escape(str(data.get('disclaimer') or '数据来自公开披露，仅用于研究演示，不构成投资建议；历史业绩不代表未来。'))}</p>
      <h4>各基金报告期与口径</h4>
      {funds_table}
    </div>
  </details>
</section>
"""


CLI_USAGE = """用法: python3 -m fund_portfolio.lookthrough [refresh|fetch|build]
  refresh  抓取真实前十大持仓并重建 data/fund_overlap.json（默认）
  fetch    仅抓取并写入 data/fund_top_holdings.json
  build    仅基于已有 data/fund_top_holdings.json 重建 data/fund_overlap.json
"""


def main(argv: list[str] | None = None) -> int:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "refresh"
    if cmd in ("-h", "--help", "help"):
        print(CLI_USAGE)
        return 0
    if cmd == "fetch":
        data = refresh_top_holdings_file()
        print(f"已抓取 {len(data['funds'])} 只基金前十大持仓 -> {ROOT / TOP_HOLDINGS_REL}")
        return 0
    if cmd == "build":
        data = refresh_overlap_file()
        print(f"已重建重叠数据 -> {ROOT / OVERLAP_REL}（可得 {data['available_count']}，N/A {data['unavailable_count']}）")
        return 0
    if cmd == "refresh":
        top = refresh_top_holdings_file()
        print(f"已抓取 {len(top['funds'])} 只基金前十大持仓 -> {ROOT / TOP_HOLDINGS_REL}")
        data = refresh_overlap_file(top_holdings=top)
        print(f"已重建重叠数据 -> {ROOT / OVERLAP_REL}（可得 {data['available_count']}，N/A {data['unavailable_count']}）")
        return 0
    print(CLI_USAGE)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["LOOKTHROUGH_CSS", "render_lookthrough_html", "parse_eastmoney_holdings_html", "fetch_fund_top_holdings", "refresh_top_holdings_file", "load_top_holdings", "compute_return_correlations", "compute_concentration", "compute_overlap", "build_overlap_dataset", "refresh_overlap_file", "load_overlap_data", "main"]
