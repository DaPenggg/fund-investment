"""同花顺 MCP（hithink-finance-a-share）客户端与真实行情/估值快照刷新。

能力边界（经真实探测确认，见 docs/data-sources.md）：
- 行情快照 ``get_a_share_prices_snapshot``：支持 A 股个股（如 600519.SH、000001.SZ），
  当前服务端代码表不包含 ETF/LOF/指数；19 只指数基金代码返回 ``Target not found``。
- 估值快照 ``get_a_share_valuations_snapshot``：仅支持 A 股个股（PE/PB/PS/PCF），
  不支持指数代码（000922.SH/000015.SH/399006.SZ/000688.SH 等返回 Target not found）；
  因此指数 PE/PB/历史分位仍使用蛋卷基金公开 API（data/valuation_snapshot.json）。
- 历史 K 线 ``get_a_share_prices_historical``：支持 A 股个股（后复权可用），
  对 A 股 ETF 返回 ``Unknown thscode``。

安全约束：
- API key 只从环境变量 ``HITHINK_FINANCE_API_KEY`` 读取；可选 ``--key-file`` 指向
  本机私有文件（不在仓库内），绝不写入仓库/快照/日志。
- ``HithinkMCPClient`` 不打印请求头；所有错误信息会脱敏（redact）key。
- 纯 Python 标准库实现（urllib + json），支持 Streamable HTTP（JSON 或 SSE 响应）。

生成文件：
- data/hithink_market_snapshot.json：19 只基金最新行情快照（无数据如实 N/A）。
- data/hithink_valuation_snapshot.json：A 股个股估值真实样例 + 指数不支持探测记录。
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENDPOINT = "https://fuyao.aicubes.cn/mcp/a-share"
ENV_KEY_NAME = "HITHINK_FINANCE_API_KEY"
ENV_ENDPOINT_NAME = "HITHINK_MCP_URL"
DEFAULT_MARKET_OUT = ROOT / "data" / "hithink_market_snapshot.json"
DEFAULT_VALUATION_OUT = ROOT / "data" / "hithink_valuation_snapshot.json"
DEFAULT_VALUATION_SNAPSHOT = ROOT / "data" / "valuation_snapshot.json"
DEFAULT_METADATA_PATH = ROOT / "data" / "fund_metadata.csv"
DEFAULT_FETCH_REPORT_10Y = ROOT / "data" / "fetch_report_10y.json"

FUND_CODES: tuple[str, ...] = (
    "510880", "512890", "515080", "159915",
    "588000", "588080", "588090",
    "513100", "513300", "159941", "513500",
    "511010", "511260", "511360", "511220",
    "511880", "511990", "511660", "518880",
)
INDEX_VALUATION_PROBES: tuple[tuple[str, str], ...] = (
    ("000922.SH", "中证红利指数"),
    ("000015.SH", "上证红利指数"),
    ("399006.SZ", "创业板指"),
    ("000688.SH", "科创50指数"),
    ("H30269", "红利低波（非标准 thscode，用于验证格式拒绝）"),
)
STOCK_VALUATION_CODES: tuple[str, ...] = (
    "600519.SH", "000001.SZ", "300033.SZ", "601318.SH",
)

SECRET_PATTERN = re.compile(r"sk-[A-Za-z0-9_-]{6,}")


class HithinkError(RuntimeError):
    """同花顺 MCP 调用或解析失败。"""


class HithinkKeyError(HithinkError):
    """缺少或无法读取同花顺 MCP API key。"""


def redact_secret(text: Any, secret: str | None = None) -> str:
    """对任意文本脱敏，避免 API key 泄露到日志/异常/快照。"""
    value = str(text)
    if secret:
        value = value.replace(secret, "***")
    value = SECRET_PATTERN.sub("sk-***", value)
    return value


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _date_from_ms(ms: Any) -> str | None:
    try:
        value = float(ms)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    tz = dt.timezone(dt.timedelta(hours=8))
    return dt.datetime.fromtimestamp(value / 1000.0, tz=tz).date().isoformat()


def _datetime_from_ms(ms: Any) -> str | None:
    try:
        value = float(ms)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    tz = dt.timezone(dt.timedelta(hours=8))
    return dt.datetime.fromtimestamp(value / 1000.0, tz=tz).isoformat(timespec="seconds")


def _find_key_in_json(obj: Any) -> str | None:
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if isinstance(value, str):
                if str(key).lower() in ("x-api-key", "api_key", "apikey") and value.strip():
                    return value.strip()
                if str(key) == ENV_KEY_NAME and value.strip():
                    return value.strip()
            found = _find_key_in_json(value)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_key_in_json(item)
            if found:
                return found
    elif isinstance(obj, str) and obj.strip().startswith("sk-"):
        return obj.strip()
    return None


def load_api_key(
    *,
    env: Mapping[str, str] | None = None,
    key_file: str | Path | None = None,
) -> str:
    """从环境变量（或显式本机私有 key 文件）读取 API key；缺失时清晰报错。"""
    environ = os.environ if env is None else env
    key = str(environ.get(ENV_KEY_NAME, "") or "").strip()
    if key:
        return key
    if key_file:
        path = Path(key_file)
        if not path.exists():
            raise HithinkKeyError(
                f"读取 --key-file 失败：文件不存在（{path}）。请设置环境变量 {ENV_KEY_NAME}，"
                "或使用本机私有 key 文件；不要把 key 写入仓库。"
            )
        try:
            raw = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise HithinkKeyError(
                f"读取 --key-file 失败：{redact_secret(exc)}。请设置环境变量 {ENV_KEY_NAME}。"
            ) from exc
        if not raw:
            raise HithinkKeyError(f"--key-file 内容为空（{path}），请设置环境变量 {ENV_KEY_NAME}。")
        if raw.startswith("{") or raw.startswith("["):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = None
            if parsed is not None:
                found = _find_key_in_json(parsed)
                if found:
                    return found
        for line in raw.splitlines():
            text = line.strip().strip('"').strip("'")
            if text.startswith(ENV_KEY_NAME + "="):
                candidate = text.split("=", 1)[1].strip().strip('"').strip("'")
                if candidate:
                    return candidate
        return raw
    raise HithinkKeyError(
        f"缺少同花顺 MCP API key：请设置环境变量 {ENV_KEY_NAME}（本机配置，勿写入仓库），"
        "或使用 --key-file 指向本机私有 key 文件。"
    )


def resolve_endpoint(endpoint: str | None = None, *, env: Mapping[str, str] | None = None) -> str:
    if endpoint and endpoint.strip():
        return endpoint.strip()
    environ = os.environ if env is None else env
    return str(environ.get(ENV_ENDPOINT_NAME, "") or DEFAULT_ENDPOINT).strip() or DEFAULT_ENDPOINT


def parse_sse_json(text: str) -> list[Any]:
    """解析 SSE 文本中的 JSON data 事件（Streamable HTTP 响应）。"""
    messages: list[Any] = []
    data_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
        elif line.strip() == "":
            if data_lines:
                payload = "\n".join(data_lines)
                data_lines = []
                try:
                    messages.append(json.loads(payload))
                except json.JSONDecodeError:
                    continue
    if data_lines:
        payload = "\n".join(data_lines)
        try:
            messages.append(json.loads(payload))
        except json.JSONDecodeError:
            pass
    return messages


class HithinkMCPClient:
    """同花顺 MCP Streamable HTTP 客户端（initialize + notifications/initialized + tools/call）。"""

    def __init__(
        self,
        api_key: str,
        *,
        endpoint: str | None = None,
        timeout: float = 30.0,
        retries: int = 2,
        retry_backoff: float = 0.5,
        user_agent: str = "fund-portfolio-hithink-client/1.0",
    ) -> None:
        if not api_key or not str(api_key).strip():
            raise HithinkKeyError(
                f"缺少同花顺 MCP API key：请设置环境变量 {ENV_KEY_NAME}。"
            )
        self._api_key = str(api_key).strip()
        self.endpoint = resolve_endpoint(endpoint)
        self.timeout = float(timeout)
        self.retries = max(0, int(retries))
        self.retry_backoff = float(retry_backoff)
        self.user_agent = user_agent
        self.session_id: str | None = None
        self._next_id = 0

    def __repr__(self) -> str:  # 绝不暴露 key
        return (
            f"HithinkMCPClient(endpoint={self.endpoint!r}, "
            f"session_id={self.session_id!r}, api_key='***')"
        )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": self.user_agent,
            "X-api-key": self._api_key,
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _decode_response(self, text: str, content_type: str, request_id: Any = None) -> dict[str, Any]:
        stripped = text.strip()
        if not stripped:
            return {}
        payloads: list[Any]
        if "text/event-stream" in content_type.lower() or stripped.startswith(("event:", "data:")):
            payloads = parse_sse_json(text)
        else:
            try:
                payloads = [json.loads(text)]
            except json.JSONDecodeError:
                payloads = parse_sse_json(text)
        if not payloads:
            raise HithinkError("同花顺 MCP 返回为空或无法解析为 JSON/SSE")
        if request_id is not None:
            for item in payloads:
                if isinstance(item, Mapping) and item.get("id") == request_id:
                    return dict(item)
        for item in reversed(payloads):
            if isinstance(item, Mapping) and ("result" in item or "error" in item):
                return dict(item)
        last = payloads[-1]
        return dict(last) if isinstance(last, Mapping) else {"result": last}

    def _post(
        self,
        payload: Mapping[str, Any],
        *,
        expect_response: bool = True,
        secret: str | None = None,
    ) -> tuple[dict[str, str], dict[str, Any]]:
        body = json.dumps(payload).encode("utf-8")
        request_id = payload.get("id") if expect_response else None
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(
                self.endpoint, data=body, headers=self._headers(), method="POST"
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8", errors="replace")
                    headers = {k.lower(): v for k, v in response.headers.items()}
                    if headers.get("mcp-session-id"):
                        self.session_id = headers["mcp-session-id"]
                    if not expect_response:
                        try:
                            parsed = self._decode_response(
                                raw, headers.get("content-type", ""), request_id
                            )
                        except HithinkError:
                            parsed = {}
                        return headers, parsed
                    parsed = self._decode_response(
                        raw, headers.get("content-type", ""), request_id
                    )
                    if "error" in parsed and parsed.get("error") is not None:
                        err = parsed["error"]
                        message = err.get("message") if isinstance(err, Mapping) else str(err)
                        raise HithinkError(f"同花顺 MCP JSON-RPC 错误: {redact_secret(message, secret)}")
                    return headers, parsed
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", errors="replace")[:500]
                except Exception:  # noqa: BLE001
                    detail = ""
                last_error = HithinkError(
                    f"同花顺 MCP HTTP {exc.code}: {redact_secret(detail, secret)}"
                )
                if exc.code not in (429, 500, 502, 503, 504) or attempt >= self.retries:
                    raise last_error from exc
            except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
                last_error = HithinkError(
                    f"同花顺 MCP 网络错误: {redact_secret(exc, secret)}"
                )
                if attempt >= self.retries:
                    raise last_error from exc
            if attempt < self.retries and self.retry_backoff > 0:
                time.sleep(self.retry_backoff * (attempt + 1))
        if last_error:
            raise last_error
        raise HithinkError("同花顺 MCP 请求失败")

    def initialize(self) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        _, response = self._post(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "fund-portfolio", "version": "1.0"},
                },
            },
            secret=self._api_key,
        )
        result = response.get("result")
        if not isinstance(result, Mapping):
            raise HithinkError("同花顺 MCP initialize 返回缺少 result")
        self._post(
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            expect_response=False,
            secret=self._api_key,
        )
        return dict(result)

    def list_tools(self) -> list[dict[str, Any]]:
        self._next_id += 1
        _, response = self._post(
            {
                "jsonrpc": "2.0",
                "id": self._next_id,
                "method": "tools/list",
                "params": {},
            },
            secret=self._api_key,
        )
        result = response.get("result") or {}
        tools = result.get("tools")
        return list(tools) if isinstance(tools, list) else []

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """调用 MCP 工具并返回解析后的工具业务 JSON（含 code/message/data）。"""
        self._next_id += 1
        _, response = self._post(
            {
                "jsonrpc": "2.0",
                "id": self._next_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": dict(arguments or {})},
            },
            secret=self._api_key,
        )
        result = response.get("result")
        if not isinstance(result, Mapping):
            raise HithinkError(f"同花顺 MCP 工具 {name} 返回缺少 result")
        if result.get("isError"):
            raise HithinkError(
                redact_secret(
                    f"同花顺 MCP 工具 {name} 返回错误: {result.get('content')}", self._api_key
                )
            )
        structured = result.get("structuredContent")
        if isinstance(structured, Mapping) and structured:
            return dict(structured)
        content = result.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, Mapping) and block.get("type") == "text":
                    text = str(block.get("text") or "")
                    try:
                        parsed = json.loads(text)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(parsed, Mapping):
                        return dict(parsed)
        if isinstance(structured, Mapping):
            return dict(structured)
        raise HithinkError(f"同花顺 MCP 工具 {name} 返回无法解析")

    def close(self) -> None:
        """释放会话（尽力而为；服务端可能不支持 DELETE，忽略错误）。"""
        if not self.session_id:
            return
        try:
            request = urllib.request.Request(
                self.endpoint,
                headers={"Mcp-Session-Id": self.session_id, "User-Agent": self.user_agent},
                method="DELETE",
            )
            urllib.request.urlopen(request, timeout=min(self.timeout, 5.0)).close()
        except Exception:  # noqa: BLE001
            pass
        finally:
            self.session_id = None

    def __enter__(self) -> "HithinkMCPClient":
        self.initialize()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# 基金元数据与代码映射
# ---------------------------------------------------------------------------


def exchange_suffix_for_code(code: str) -> str:
    code = str(code).strip()
    if code.startswith(("15", "16", "18")):
        return ".SZ"
    return ".SH"


def thscode_for_fund(code: str) -> str:
    code = str(code).strip()
    if "." in code:
        return code.upper()
    return code + exchange_suffix_for_code(code)


def load_fund_metadata(path: str | Path | None = None) -> dict[str, dict[str, str]]:
    file_path = Path(path) if path is not None else DEFAULT_METADATA_PATH
    if not file_path.exists():
        file_path = ROOT / "data" / "fund_metadata.csv"
    result: dict[str, dict[str, str]] = {}
    try:
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                code = str(row.get("fund_code") or "").strip()
                if code:
                    result[code] = {str(k): str(v or "") for k, v in row.items()}
    except OSError:
        return {}
    return result


def fund_names_from_metadata(metadata: Mapping[str, Mapping[str, str]] | None = None) -> dict[str, dict[str, str]]:
    meta = metadata if metadata is not None else load_fund_metadata()
    names: dict[str, dict[str, str]] = {}
    for code in FUND_CODES:
        item = meta.get(code, {})
        names[code] = {
            "name": str(item.get("name") or code),
            "category": str(item.get("category") or ""),
            "sub_type": str(item.get("sub_type") or ""),
        }
    return names


def _tool_error_message(result: Mapping[str, Any]) -> str | None:
    code = result.get("code")
    message = result.get("message")
    if code in (None, 0, "0"):
        return None
    return str(message or f"code={code}")


def _item_lookup(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    data = result.get("data")
    if isinstance(data, Mapping):
        item = data.get("item")
        if isinstance(item, list):
            return [dict(row) for row in item if isinstance(row, Mapping)]
    return []


def _tool_block(result: Mapping[str, Any], name: str, args: Mapping[str, Any]) -> tuple[str, str, Any]:
    """返回工具可观测状态：ok/not_found/error，message，data。"""
    code = result.get("code")
    message = str(result.get("message") or "")
    if code in (None, 0, "0"):
        return "ok", message or "success", result.get("data")
    if message.lower() in ("target not found", "unknown thscode") or "not found" in message.lower():
        return "not_found", message, None
    if "invalid" in message.lower():
        return "invalid", message, None
    return "error", message or f"code={code}", None


def _call_tool_safe(client: HithinkMCPClient, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
    try:
        return client.call_tool(name, arguments)
    except HithinkError as exc:
        return {"code": -1, "message": str(exc), "data": None}


def build_market_snapshot(
    client: HithinkMCPClient,
    *,
    fund_codes: Sequence[str] = FUND_CODES,
    metadata: Mapping[str, Mapping[str, str]] | None = None,
    fetched_at: str | None = None,
) -> dict[str, Any]:
    """调用同花顺行情快照；不支持的代码如实标记 N/A/not_found。"""
    fetched = fetched_at or _now_iso()
    meta = fund_names_from_metadata(metadata)
    codes = [str(c).strip() for c in fund_codes]
    thscodes = [thscode_for_fund(code) for code in codes]
    batch = _call_tool_safe(
        client,
        "get_a_share_prices_snapshot",
        {"thscodes": ",".join(thscodes)},
    )
    batch_status, batch_message, batch_data = _tool_block(
        batch, "get_a_share_prices_snapshot", {"thscodes": ",".join(thscodes)}
    )
    by_thscode: dict[str, dict[str, Any]] = {}
    for row in _item_lookup(batch) if batch_status == "ok" else []:
        thscode = str(row.get("thscode") or "").upper()
        if thscode:
            by_thscode[thscode] = row
    batch_success = batch_status == "ok"
    batch_timestamp = None
    if batch_success and isinstance(batch.get("data"), Mapping):
        batch_timestamp = batch["data"].get("timestamp")

    items: list[dict[str, Any]] = []
    available = 0
    for code, thscode in zip(codes, thscodes):
        info = meta.get(code, {"name": code, "category": "", "sub_type": ""})
        row = by_thscode.get(thscode)
        status = "ok" if row is not None else "not_found"
        message = "success" if row is not None else (
            batch_message if not batch_success else "不在返回列表中"
        )
        raw: dict[str, Any] = {}
        if row is None and not batch_success:
            # 批量失败（例如 ETF 全部 Target not found）时逐只确认，记录每只真实错误。
            single = _call_tool_safe(client, "get_a_share_prices_snapshot", {"thscodes": thscode})
            s_status, s_message, s_data = _tool_block(
                single, "get_a_share_prices_snapshot", {"thscodes": thscode}
            )
            status = "ok" if s_status == "ok" else s_status
            message = s_message
            rows = _item_lookup(single) if s_status == "ok" else []
            if rows:
                row = rows[0]
            if status == "ok" and isinstance(s_data, Mapping):
                raw["timestamp"] = s_data.get("timestamp")
        if row is not None:
            status = "ok"
            available += 1
            timestamp = row.get("timestamp", raw.get("timestamp", batch_timestamp))
            item = {
                "fund_code": code,
                "thscode": thscode,
                "ticker": str(row.get("ticker") or code),
                "name": info["name"],
                "category": info["category"],
                "sub_type": info["sub_type"],
                "last_price": row.get("last_price"),
                "prev_price": row.get("prev_price"),
                "price_change": row.get("price_change"),
                "price_change_ratio_pct": row.get("price_change_ratio_pct"),
                "open_price": row.get("open_price"),
                "high_price": row.get("high_price"),
                "low_price": row.get("low_price"),
                "volume": row.get("volume"),
                "turnover": row.get("turnover"),
                "timestamp": timestamp,
                "quote_time": _datetime_from_ms(timestamp),
                "status": "ok",
                "error": None,
                "source": "hithink-finance-a-share MCP · get_a_share_prices_snapshot",
                "note": "",
            }
        else:
            item = {
                "fund_code": code,
                "thscode": thscode,
                "ticker": code,
                "name": info["name"],
                "category": info["category"],
                "sub_type": info["sub_type"],
                "last_price": None,
                "prev_price": None,
                "price_change": None,
                "price_change_ratio_pct": None,
                "open_price": None,
                "high_price": None,
                "low_price": None,
                "volume": None,
                "turnover": None,
                "timestamp": None,
                "quote_time": None,
                "status": status,
                "error": message,
                "source": "hithink-finance-a-share MCP · get_a_share_prices_snapshot",
                "note": (
                    f"同花顺 MCP 返回 {message or '无数据'}；当前服务端 A 股行情代码表不含该 ETF/基金，"
                    "页面如实显示 N/A，不编造。"
                ),
            }
        items.append(item)

    quote_times = [item["quote_time"] for item in items if item.get("quote_time")]
    as_of = max(_date_from_ms(item["timestamp"]) for item in items if item.get("timestamp")) if any(item.get("timestamp") for item in items) else _date_from_ms(fetched_at)
    if as_of is None:
        as_of = fetched[:10]
    return {
        "schema_version": "1.0",
        "provider": "hithink-finance-a-share",
        "source": "同花顺 MCP（fuyao.aicubes.cn/mcp/a-share）get_a_share_prices_snapshot",
        "endpoint": client.endpoint,
        "fetched_at": fetched,
        "as_of": as_of,
        "as_of_basis": "最新可用行情时间戳" if quote_times else "抓取日期（无可用 ETF 行情时间戳）",
        "latest_quote_time": max(quote_times) if quote_times else None,
        "summary": {
            "total": len(items),
            "available": available,
            "missing": len(items) - available,
        },
        "delay_note": (
            "同花顺 MCP 行情为请求时点最新快照，盘前/休市/延迟可能有滞后；"
            "当前 MCP 仅支持 A 股个股，510xxx/159xxx/588xxx/513xxx/511xxx/518xxx 等 ETF 代码返回 "
            "Target not found，故 19 只基金如实显示 N/A；不编造行情。"
        ),
        "disclaimer": "数据来自同花顺 MCP（仅本机配置 key，不写入仓库/快照）；仅供研究演示，不构成投资建议。",
        "items": items,
    }


def build_valuation_snapshot(
    client: HithinkMCPClient,
    *,
    stock_codes: Sequence[str] = STOCK_VALUATION_CODES,
    index_probes: Sequence[tuple[str, str]] = INDEX_VALUATION_PROBES,
    fetched_at: str | None = None,
) -> dict[str, Any]:
    """抓取同花顺个股估值真实样例，并记录指数代码不支持的真实探测结果。"""
    fetched = fetched_at or _now_iso()
    raw = _call_tool_safe(
        client,
        "get_a_share_valuations_snapshot",
        {"thscodes": ",".join(str(c) for c in stock_codes)},
    )
    status, message, data = _tool_block(raw, "get_a_share_valuations_snapshot", {})
    rows = _item_lookup(raw) if status == "ok" else []
    timestamp = data.get("timestamp") if isinstance(data, Mapping) else None
    # 批量失败或部分返回时，对缺失代码逐只探测（记录真实可用样例）。
    found = {str(r.get("thscode") or "").upper() for r in rows}
    for code in stock_codes:
        if str(code).upper() in found:
            continue
        single = _call_tool_safe(
            client, "get_a_share_valuations_snapshot", {"thscodes": str(code)}
        )
        s_status, _, s_data = _tool_block(single, "get_a_share_valuations_snapshot", {})
        if s_status == "ok":
            for row in _item_lookup(single):
                rows.append(row)
                found.add(str(row.get("thscode") or "").upper())
            if timestamp is None and isinstance(s_data, Mapping):
                timestamp = s_data.get("timestamp")
    items: list[dict[str, Any]] = []
    for row in rows:
        item_timestamp = row.get("timestamp", timestamp)
        items.append(
            {
                "thscode": row.get("thscode"),
                "ticker": row.get("ticker"),
                "name": row.get("name"),
                "pe_ttm": row.get("pe_ttm"),
                "pe_mrq": row.get("pe_mrq"),
                "pb_mrq": row.get("pb_mrq"),
                "ps_ttm": row.get("ps_ttm"),
                "pcf_ttm": row.get("pcf_ttm"),
                "timestamp": item_timestamp,
                "as_of": _date_from_ms(item_timestamp) or _date_from_ms(fetched),
                "source": "hithink-finance-a-share MCP · get_a_share_valuations_snapshot",
            }
        )
    probes: list[dict[str, Any]] = []
    for code, name in index_probes:
        probe_raw = _call_tool_safe(
            client, "get_a_share_valuations_snapshot", {"thscodes": code}
        )
        p_status, p_message, _ = _tool_block(probe_raw, "get_a_share_valuations_snapshot", {})
        probes.append(
            {
                "thscode": code,
                "name": name,
                "status": p_status,
                "message": p_message,
                "supported": False,
            }
        )
    latest = max((item.get("timestamp") for item in items if item.get("timestamp")), default=None)
    as_of = _date_from_ms(latest) if latest else _date_from_ms(fetched)
    return {
        "schema_version": "1.0",
        "provider": "hithink-finance-a-share",
        "source": "同花顺 MCP（fuyao.aicubes.cn/mcp/a-share）get_a_share_valuations_snapshot",
        "endpoint": client.endpoint,
        "fetched_at": fetched,
        "as_of": as_of or fetched[:10],
        "scope": "A股个股估值（PE/PB/PS/PCF）；不支持指数 PE/PB/历史分位",
        "supported_scope_note": (
            "同花顺 MCP 估值接口为 A 股个股估值，经真实探测不支持指数代码（返回 Target not found / Invalid thscode）；"
            "指数 PE/PB/历史分位仍来自蛋卷基金公开 API（data/valuation_snapshot.json），"
            "本文件仅作个股估值真实样例与能力边界记录，不参与估值分位/条件卫星计算。"
        ),
        "index_valuation_supported": False,
        "index_probes": probes,
        "stock_valuation_codes_requested": [str(c) for c in stock_codes],
        "stock_valuation_message": message,
        "items": items,
        "disclaimer": "同花顺 MCP 个股估值仅作数据能力样例与研究演示，不构成投资建议，不用于指数估值分位。",
    }


# ---------------------------------------------------------------------------
# 快照加载与数据源状态
# ---------------------------------------------------------------------------


def load_market_snapshot(path: str | Path | None = None) -> dict[str, Any]:
    file_path = Path(path) if path is not None else DEFAULT_MARKET_OUT
    if not file_path.exists():
        file_path = ROOT / "data" / "hithink_market_snapshot.json"
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {
        "schema_version": "1.0",
        "provider": "hithink-finance-a-share",
        "fetched_at": None,
        "as_of": None,
        "source": "同花顺 MCP 快照尚未生成",
        "summary": {"total": 0, "available": 0, "missing": 0},
        "delay_note": "尚未生成本地快照，运行 python3 -m fund_portfolio refresh-market --provider hithink 后显示；不编造行情。",
        "disclaimer": "仅供研究演示，不构成投资建议。",
        "items": [],
    }


def load_valuation_snapshot(path: str | Path | None = None) -> dict[str, Any]:
    file_path = Path(path) if path is not None else DEFAULT_VALUATION_OUT
    if not file_path.exists():
        file_path = ROOT / "data" / "hithink_valuation_snapshot.json"
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {
        "provider": "hithink-finance-a-share",
        "scope": "A股个股估值（未生成快照）",
        "index_valuation_supported": False,
        "items": [],
        "index_probes": [],
    }


def _load_json_if_exists(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def build_data_sources(
    *,
    market_path: str | Path | None = None,
    hithink_valuation_path: str | Path | None = None,
    valuation_path: str | Path | None = None,
    fetch_report_path: str | Path | None = None,
) -> dict[str, Any]:
    """汇总页面/文档展示的三类数据源状态与 as_of。"""
    market = load_market_snapshot(market_path)
    hithink_val = load_valuation_snapshot(hithink_valuation_path)
    danjuan = _load_json_if_exists(
        Path(valuation_path) if valuation_path is not None else DEFAULT_VALUATION_SNAPSHOT
    )
    fetch_report = _load_json_if_exists(
        Path(fetch_report_path) if fetch_report_path is not None else DEFAULT_FETCH_REPORT_10Y
    )
    nav_period = fetch_report.get("period") or []
    return {
        "hithink": {
            "provider": "同花顺 MCP（hithink-finance-a-share）",
            "role": "实时/最新行情 + A股个股估值样例；不支持 ETF/指数行情与指数估值分位",
            "market_source": market.get("source"),
            "market_as_of": market.get("as_of"),
            "market_fetched_at": market.get("fetched_at"),
            "market_available": (market.get("summary") or {}).get("available"),
            "market_total": (market.get("summary") or {}).get("total"),
            "valuation_scope": hithink_val.get("scope"),
            "index_valuation_supported": bool(hithink_val.get("index_valuation_supported")),
            "valuation_fetched_at": hithink_val.get("fetched_at"),
            "note": "同花顺 MCP 指数估值不支持；指数估值统一使用蛋卷 API，不混用。",
        },
        "danjuan": {
            "provider": "蛋卷基金指数估值公开 API",
            "role": "指数 PE/PB/历史分位（条件卫星与估值均值回归）",
            "source": danjuan.get("source"),
            "as_of": danjuan.get("as_of"),
            "fetched_at": danjuan.get("fetched_at"),
            "source_url": "https://danjuanfunds.com/djapi/index_eva/dj",
            "note": "指数估值来自蛋卷API，同花顺MCP仅用于行情/个股估值。",
        },
        "eastmoney": {
            "provider": "天天基金/东方财富",
            "role": "基金元数据与 10 年复权净值（历史收益/风险/相关性/回测）",
            "as_of": nav_period[-1] if isinstance(nav_period, list) and nav_period else "2026-12-31",
            "period": nav_period,
            "fetched_at": fetch_report.get("fetched_at"),
            "nav_rows": fetch_report.get("nav_rows"),
            "funds": fetch_report.get("funds"),
        },
    }


def _fmt_num(value: Any, digits: int = 3) -> str:
    if value is None or value == "":
        return "N/A"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(num) >= 1000:
        return f"{num:,.2f}"
    return f"{num:.{digits}f}"


def _fmt_int_or_float(value: Any) -> str:
    if value is None or value == "":
        return "N/A"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(num - round(num)) < 1e-6:
        return f"{int(round(num)):,}"
    return f"{num:,.2f}"


def _fmt_signed_pct(value: Any) -> str:
    if value is None or value == "":
        return "N/A"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{num:+.2f}%"


def render_hithink_section_html(
    market: Mapping[str, Any] | None = None,
    hithink_valuation: Mapping[str, Any] | None = None,
    data_sources: Mapping[str, Any] | None = None,
    *,
    section_id: str = "hithink-market-section",
) -> str:
    """渲染「同花顺实时行情 / 数据源」区块（页面与静态站点复用）。"""
    market_data = dict(market) if isinstance(market, Mapping) else load_market_snapshot()
    hithink_val = (
        dict(hithink_valuation)
        if isinstance(hithink_valuation, Mapping)
        else load_valuation_snapshot()
    )
    sources = dict(data_sources) if isinstance(data_sources, Mapping) else build_data_sources()
    items = list(market_data.get("items") or [])
    summary = market_data.get("summary") or {}
    available = summary.get("available")
    total = summary.get("total", len(items))
    fetched_at = market_data.get("fetched_at") or "N/A"
    market_as_of = market_data.get("as_of") or "N/A"
    danjuan = sources.get("danjuan") or {}
    eastmoney = sources.get("eastmoney") or {}
    hithink_src = sources.get("hithink") or {}
    val_items = list(hithink_val.get("items") or [])

    rows: list[str] = []
    if items:
        for item in items:
            status = str(item.get("status") or "")
            status_text = {
                "ok": "正常",
                "not_found": "N/A（接口无此代码）",
                "invalid": "N/A（代码格式不支持）",
                "error": "N/A（抓取失败）",
            }.get(status, status or "N/A")
            if status != "ok":
                status_text = f"N/A · {item.get('error') or status_text}"
            rows.append(
                "<tr>"
                f"<td>{html.escape(str(item.get('fund_code') or '-'))}</td>"
                f"<td>{html.escape(str(item.get('name') or '-'))}</td>"
                f"<td>{html.escape(str(item.get('category') or '-'))}</td>"
                f"<td>{html.escape(str(item.get('thscode') or '-'))}</td>"
                f"<td class=\"num\">{html.escape(_fmt_num(item.get('last_price')))}</td>"
                f"<td class=\"num\">{html.escape(_fmt_num(item.get('prev_price')))}</td>"
                f"<td class=\"num\">{html.escape(_fmt_signed_pct(item.get('price_change_ratio_pct')))}</td>"
                f"<td class=\"num\">{html.escape(_fmt_int_or_float(item.get('volume')))}</td>"
                f"<td class=\"num\">{html.escape(_fmt_int_or_float(item.get('turnover')))}</td>"
                f"<td>{html.escape(str(item.get('quote_time') or item.get('timestamp') or 'N/A'))}</td>"
                f"<td class=\"wrap\">{html.escape(status_text)}</td>"
                "</tr>"
            )
    else:
        rows.append('<tr><td colspan="11" class="muted">暂无同花顺行情快照；请运行刷新命令，页面不编造数据。</td></tr>')

    stock_rows = "".join(
        "<tr>"
        f"<td>{html.escape(str(item.get('thscode') or '-'))}</td>"
        f"<td>{html.escape(str(item.get('name') or '-'))}</td>"
        f"<td class=\"num\">{html.escape(_fmt_num(item.get('pe_ttm'), 2))}</td>"
        f"<td class=\"num\">{html.escape(_fmt_num(item.get('pb_mrq'), 2))}</td>"
        f"<td class=\"num\">{html.escape(_fmt_num(item.get('ps_ttm'), 2))}</td>"
        f"<td>{html.escape(str(item.get('as_of') or '-'))}</td>"
        "</tr>"
        for item in val_items
    ) or '<tr><td colspan="6" class="muted">暂无个股估值样例</td></tr>'

    return f"""
<section class="card hithink-section" id="{html.escape(section_id)}" aria-labelledby="hithink-title">
  <div class="section-head">
    <div>
      <h2 id="hithink-title">同花顺实时行情 / 数据源</h2>
      <p>同花顺 MCP（行情/个股估值）+ 蛋卷 API（指数估值分位）+ 天天基金（历史净值）；行情快照 {html.escape(str(market_as_of))} · 抓取 {html.escape(str(fetched_at))} · 可用 {html.escape(str(available if available is not None else 'N/A'))}/{html.escape(str(total))}</p>
    </div>
  </div>
  <div class="inline-note hithink-note" role="note">
    <strong>数据源状态：</strong>
    同花顺 MCP <code>hithink-finance-a-share</code>：{html.escape(str(hithink_src.get('role') or '实时/最新行情 + 个股估值'))}；
    蛋卷基金 API：指数 PE/PB/历史分位（as_of {html.escape(str(danjuan.get('as_of') or 'N/A'))}，{html.escape(str(danjuan.get('provider') or '蛋卷基金'))}）；
    天天基金/东方财富：10 年复权净值（截至 {html.escape(str(eastmoney.get('as_of') or 'N/A'))}）。
    <br>口径说明：指数估值来自蛋卷API，同花顺MCP仅用于行情/个股估值；同花顺 MCP 指数估值不支持（指数代码真实探测返回 Target not found），不使用其替代指数分位。
  </div>
  <div class="table-wrap">
    <table class="hithink-table">
      <thead><tr>
        <th>代码</th><th>基金</th><th>类别</th><th>thscode</th>
        <th class="right">现价</th><th class="right">昨收</th><th class="right">涨跌幅</th>
        <th class="right">成交量</th><th class="right">成交额</th><th>行情时间</th><th>状态/来源</th>
      </tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
  </div>
  <p class="small muted hithink-disclaimer">
    来源：{html.escape(str(market_data.get('source') or '同花顺 MCP'))}（endpoint {html.escape(str(market_data.get('endpoint') or 'https://fuyao.aicubes.cn/mcp/a-share'))}，key 仅本机环境变量配置，不写入仓库/快照）。
    {html.escape(str(market_data.get('delay_note') or '实时行情可能延迟；QDII/ETF 价格与净值存在差异。'))}
    {html.escape(str(market_data.get('disclaimer') or '不构成投资建议。'))}
  </p>
  <details class="hithink-details">
    <summary>同花顺 MCP 个股估值真实样例（仅 A 股个股，不用于指数分位；共 {len(val_items)} 只）</summary>
    <div class="table-wrap">
      <table class="hithink-table">
        <thead><tr><th>thscode</th><th>名称</th><th class="right">PE(TTM)</th><th class="right">PB(MRQ)</th><th class="right">PS(TTM)</th><th>as_of</th></tr></thead>
        <tbody>{stock_rows}</tbody>
      </table>
    </div>
    <p class="small muted">{html.escape(str(hithink_val.get('supported_scope_note') or hithink_val.get('scope') or '仅 A 股个股估值。'))}</p>
  </details>
  <p class="small muted">免责声明：实时行情可能延迟；QDII/ETF 价格与净值存在差异（价格受折溢价/汇率/交易时段影响，净值按基金估值口径）；同花顺 MCP 当前不支持 ETF 代码时页面如实显示 N/A，不编造；本页仅研究演示，不构成投资建议。</p>
</section>
"""


def render_data_sources_summary_html(data_sources: Mapping[str, Any] | None = None) -> str:
    sources = dict(data_sources) if isinstance(data_sources, Mapping) else build_data_sources()
    hithink = sources.get("hithink") or {}
    danjuan = sources.get("danjuan") or {}
    eastmoney = sources.get("eastmoney") or {}
    return (
        '<div class="note data-sources-note"><strong>数据源状态：</strong>'
        f"同花顺 MCP（行情/个股估值，market as_of {html.escape(str(hithink.get('market_as_of') or 'N/A'))}，"
        f"抓取 {html.escape(str(hithink.get('market_fetched_at') or 'N/A'))}，"
        f"可用 {html.escape(str(hithink.get('market_available') if hithink.get('market_available') is not None else 'N/A'))}/"
        f"{html.escape(str(hithink.get('market_total') if hithink.get('market_total') is not None else 'N/A'))}）"
        f" + 蛋卷 API（指数估值分位，as_of {html.escape(str(danjuan.get('as_of') or 'N/A'))}，来源：{html.escape(str(danjuan.get('source') or '蛋卷基金指数估值公开 API'))}）"
        f" + 天天基金（历史净值，截至 {html.escape(str(eastmoney.get('as_of') or 'N/A'))}）。"
        "指数估值来自蛋卷API，同花顺MCP仅用于行情/个股估值。仅供研究演示，不构成投资建议。"
        "</div>"
    )


def refresh_snapshots(
    *,
    api_key: str | None = None,
    key_file: str | Path | None = None,
    endpoint: str | None = None,
    timeout: float = 30.0,
    retries: int = 2,
    market_out: str | Path | None = None,
    valuation_out: str | Path | None = None,
    include_valuation: bool = True,
    stock_codes: Sequence[str] = STOCK_VALUATION_CODES,
    market: bool = True,
) -> dict[str, Any]:
    """刷新并写出真实同花顺快照；返回摘要（绝不含 key）。"""
    key = api_key if api_key is not None else load_api_key(key_file=key_file)
    client = HithinkMCPClient(
        key, endpoint=resolve_endpoint(endpoint), timeout=timeout, retries=retries
    )
    market_snapshot: dict[str, Any] | None = None
    valuation_snapshot: dict[str, Any] | None = None
    with client:
        if market:
            market_snapshot = build_market_snapshot(client)
            out_path = Path(market_out) if market_out is not None else DEFAULT_MARKET_OUT
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(market_snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        if include_valuation:
            valuation_snapshot = build_valuation_snapshot(client, stock_codes=stock_codes)
            out_path = Path(valuation_out) if valuation_out is not None else DEFAULT_VALUATION_OUT
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(valuation_snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    return {
        "endpoint": client.endpoint,
        "market": market_snapshot,
        "valuation": valuation_snapshot,
    }
