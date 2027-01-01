"""同花顺 MCP 多端点客户端（hithink-finance-fund / a-share / meta）与真实快照刷新。

端点分工（经真实探测确认，见 docs/data-sources.md）：
- **fund**（``/mcp/fund``）：ETF/基金行情、净值、历史、资料等；本项目主行情来源。
  - ``get_fund_market_snapshot``（参数名 ``thscode``，逗号分隔最多 100 个）：19 只 ETF
    真实最新价/昨收/涨跌额/涨跌幅/开高低/成交量/成交额/换手率等。
  - ``get_fund_performance_nav_snapshot``（参数名 ``thscodes``，1-20 个）：最新单位净值/复权净值。
  - ``get_fund_market_historical`` / ``_batch``：ETF 日线（单只/批量，窗口最长 5 自然年）。
- **a-share**（``/mcp/a-share``）：A 股个股行情与估值；估值 ``get_a_share_valuations_snapshot``
  仅支持 A 股个股（PE/PB/PS/PCF），不支持指数代码；因此指数 PE/PB/历史分位仍用蛋卷基金公开 API。
- **meta**（``/mcp/meta``）：标的代码检索与名称消歧（``get_meta_tickers_search`` / ``_list``）。

安全约束：
- API key 只从环境变量 ``HITHINK_FINANCE_API_KEY`` 读取；可选 ``--key-file`` 指向
  本机私有文件（不在仓库内），绝不写入仓库/快照/日志。
- ``HithinkMCPClient`` 不打印请求头；所有错误信息会脱敏（redact）key。
- 纯 Python 标准库实现（urllib + json），支持 Streamable HTTP（JSON 或 SSE 响应）。

生成文件：
- data/hithink_market_snapshot.json：19 只 ETF 真实行情快照（fund 端点）。
- data/hithink_nav_snapshot.json：19 只 ETF 最新净值快照（fund 端点，用于交叉验证/展示）。
- data/hithink_valuation_snapshot.json：A 股个股估值真实样例 + 指数不支持探测记录（a-share 端点）。
"""

from __future__ import annotations

import contextlib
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
DEFAULT_BASE_URL = "https://fuyao.aicubes.cn/mcp"
ENDPOINT_PATHS: dict[str, str] = {"fund": "/fund", "a-share": "/a-share", "meta": "/meta"}
DEFAULT_ENDPOINTS: dict[str, str] = {
    provider: DEFAULT_BASE_URL + path for provider, path in ENDPOINT_PATHS.items()
}
DEFAULT_FUND_ENDPOINT = DEFAULT_ENDPOINTS["fund"]
DEFAULT_A_SHARE_ENDPOINT = DEFAULT_ENDPOINTS["a-share"]
DEFAULT_META_ENDPOINT = DEFAULT_ENDPOINTS["meta"]
DEFAULT_ENDPOINT = DEFAULT_FUND_ENDPOINT
ENV_KEY_NAME = "HITHINK_FINANCE_API_KEY"
ENV_ENDPOINT_NAME = "HITHINK_MCP_URL"
ENV_BASE_URL_NAME = "HITHINK_MCP_BASE_URL"
DEFAULT_MARKET_OUT = ROOT / "data" / "hithink_market_snapshot.json"
DEFAULT_NAV_OUT = ROOT / "data" / "hithink_nav_snapshot.json"
DEFAULT_VALUATION_OUT = ROOT / "data" / "hithink_valuation_snapshot.json"
DEFAULT_VALUATION_SNAPSHOT = ROOT / "data" / "valuation_snapshot.json"
DEFAULT_METADATA_PATH = ROOT / "data" / "fund_metadata.csv"
DEFAULT_NAV_10Y = ROOT / "data" / "fund_universe_nav_10y.csv"
DEFAULT_FETCH_REPORT_10Y = ROOT / "data" / "fetch_report_10y.json"
# 已知A股休市日（用于 market_state 启发式判断；可通过 --market-state 显式覆盖）
KNOWN_CN_MARKET_HOLIDAYS: frozenset[str] = frozenset({"2027-01-01"})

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
    """从本机 opencode.json 等配置中提取真实 API key（跳过 {env:...} 占位符）。"""
    candidates: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if isinstance(value, str):
                    text = value.strip()
                    if str(key).lower() in ("x-api-key", "api_key", "apikey"):
                        candidates.append(text)
                    elif str(key) == ENV_KEY_NAME:
                        candidates.append(text)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, str):
            text = node.strip()
            if text.startswith("sk-"):
                candidates.append(text)

    walk(obj)
    usable = [
        text
        for text in candidates
        if text
        and not text.startswith(("{", "$", "env:", "%"))
        and "env:" not in text.lower()
    ]
    for text in usable:
        if text.startswith("sk-"):
            return text
    return usable[0] if usable else None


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


def resolve_endpoint(
    endpoint: str | None = None,
    *,
    provider: str = "a-share",
    base_url: str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """解析同花顺 MCP 端点，支持 fund / a-share / meta 与可配置 base URL。

    优先级：显式 endpoint > base_url / HITHINK_MCP_BASE_URL >（a-share 兼容
    HITHINK_MCP_URL）> 默认 https://fuyao.aicubes.cn/mcp + provider 路径。
    """
    if endpoint and str(endpoint).strip():
        return str(endpoint).strip()
    environ = os.environ if env is None else env
    if provider not in ENDPOINT_PATHS:
        raise ValueError(f"未知同花顺 MCP 端点类型: {provider}")
    path = ENDPOINT_PATHS[provider]
    resolved_base = str(base_url or "").strip()
    if not resolved_base:
        resolved_base = str(environ.get(ENV_BASE_URL_NAME, "") or "").strip()
    if not resolved_base and provider == "a-share":
        resolved_base = str(environ.get(ENV_ENDPOINT_NAME, "") or "").strip()
    if not resolved_base:
        resolved_base = DEFAULT_BASE_URL
    base = resolved_base.rstrip("/")
    if base.endswith("/mcp"):
        return base + path
    if base.endswith(path) and "/mcp" in base:
        return base
    if "/mcp/" in base:
        return base[: base.index("/mcp/")] + "/mcp" + path
    if base.endswith(DEFAULT_BASE_URL.rstrip("/")):
        return base + path
    return base + "/mcp" + path


def resolve_base_url(*, env: Mapping[str, str] | None = None) -> str:
    environ = os.environ if env is None else env
    return str(environ.get(ENV_BASE_URL_NAME, "") or DEFAULT_BASE_URL).strip() or DEFAULT_BASE_URL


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


def _shanghai_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))


def _parse_iso_datetime(value: str | None) -> dt.datetime:
    if value:
        try:
            parsed = dt.datetime.fromisoformat(str(value))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone(dt.timedelta(hours=8)))
            return parsed
        except ValueError:
            pass
    return _shanghai_now()


def _is_trading_day(day: dt.date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in KNOWN_CN_MARKET_HOLIDAYS


def _previous_trading_day(day: dt.date) -> dt.date:
    cursor = day - dt.timedelta(days=1)
    for _ in range(30):
        if _is_trading_day(cursor):
            return cursor
        cursor -= dt.timedelta(days=1)
    return day


def infer_market_state(fetched_at: str | None = None, explicit: str | None = None) -> str:
    """推断 market_state（休市/盘中）；休市日/周末/非交易时段为休市。"""
    if explicit:
        state = str(explicit).strip()
        if state:
            return state
    moment = _parse_iso_datetime(fetched_at)
    day = moment.date()
    if not _is_trading_day(day):
        return "休市"
    minutes = moment.hour * 60 + moment.minute
    morning = 9 * 60 + 30 <= minutes <= 11 * 60 + 30
    afternoon = 13 * 60 <= minutes <= 15 * 60
    return "盘中" if (morning or afternoon) else "休市"


def _market_date_for(fetched_at: str | None, market_state: str) -> str:
    moment = _parse_iso_datetime(fetched_at)
    day = moment.date()
    if not _is_trading_day(day):
        return _previous_trading_day(day).isoformat()
    minutes = moment.hour * 60 + moment.minute
    if market_state == "盘中":
        return day.isoformat()
    if minutes >= 15 * 60:
        return day.isoformat()
    return _previous_trading_day(day).isoformat()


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
    market_state: str | None = None,
) -> dict[str, Any]:
    """调用同花顺 fund 端点 ETF 行情快照；缺失项如实标记 N/A，不编造。"""
    fetched = fetched_at or _now_iso()
    meta = fund_names_from_metadata(metadata)
    codes = [str(c).strip() for c in fund_codes]
    thscodes = [thscode_for_fund(code) for code in codes]
    joined = ",".join(thscodes)
    # 注意：get_fund_market_snapshot 的官方入参名是单数 thscode（逗号分隔 1-100 个）。
    batch = _call_tool_safe(
        client,
        "get_fund_market_snapshot",
        {"thscode": joined},
    )
    batch_status, batch_message, batch_data = _tool_block(
        batch, "get_fund_market_snapshot", {"thscode": joined}
    )
    by_thscode: dict[str, dict[str, Any]] = {}
    for row in _item_lookup(batch) if batch_status == "ok" else []:
        thscode = str(row.get("thscode") or "").upper()
        if thscode:
            by_thscode[thscode] = row
    batch_success = batch_status == "ok"
    batch_timestamp = None
    if batch_success and isinstance(batch_data, Mapping):
        batch_timestamp = batch_data.get("timestamp")

    state = infer_market_state(fetched, market_state)
    market_date = _market_date_for(fetched, state)
    items: list[dict[str, Any]] = []
    available = 0
    for code, thscode in zip(codes, thscodes):
        info = meta.get(code, {"name": code, "category": "", "sub_type": ""})
        row = by_thscode.get(thscode)
        status = "ok" if row is not None else "not_found"
        message = "success" if row is not None else (
            batch_message if not batch_success else "不在返回列表中"
        )
        row_timestamp = batch_timestamp
        if row is None and not batch_success and batch_status != "ok":
            # 批量失败时逐只回退，尽量拿到部分可用行情并记录每只真实错误。
            single = _call_tool_safe(client, "get_fund_market_snapshot", {"thscode": thscode})
            s_status, s_message, s_data = _tool_block(
                single, "get_fund_market_snapshot", {"thscode": thscode}
            )
            status = "ok" if s_status == "ok" else s_status
            message = s_message
            rows = _item_lookup(single) if s_status == "ok" else []
            if rows:
                row = rows[0]
                row_timestamp = row.get("timestamp", row_timestamp)
            if s_status == "ok" and isinstance(s_data, Mapping) and row_timestamp is None:
                row_timestamp = s_data.get("timestamp")
        if row is not None:
            status = "ok"
            available += 1
            timestamp = row.get("timestamp", row_timestamp) or row_timestamp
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
                "turnover_ratio_pct": row.get("turnover_ratio_pct"),
                "price_amplitude_ratio_pct": row.get("price_amplitude_ratio_pct"),
                "timestamp": timestamp,
                "quote_time": _datetime_from_ms(timestamp),
                "status": "ok",
                "error": None,
                "source": "hithink-finance-fund MCP · get_fund_market_snapshot",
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
                "turnover_ratio_pct": None,
                "price_amplitude_ratio_pct": None,
                "timestamp": None,
                "quote_time": None,
                "status": status,
                "error": message,
                "source": "hithink-finance-fund MCP · get_fund_market_snapshot",
                "note": (
                    f"同花顺 fund 端点返回 {message or '无数据'}；页面如实显示 N/A，不编造。"
                ),
            }
        items.append(item)

    quote_times = [item["quote_time"] for item in items if item.get("quote_time")]
    fetched_date = fetched[:10]
    as_of = market_date or fetched_date
    return {
        "schema_version": "2.0",
        "provider": "hithink-finance-fund",
        "source": "同花顺 MCP（fuyao.aicubes.cn/mcp/fund）get_fund_market_snapshot",
        "endpoint": client.endpoint,
        "fetched_at": fetched,
        "as_of": as_of,
        "market_state": state,
        "market_date": market_date,
        "as_of_basis": (
            f"行情状态={state}；market_date 为最近交易日（休市显示最近收盘）"
        ),
        "timestamp": batch_timestamp,
        "latest_quote_time": max(quote_times) if quote_times else None,
        "summary": {
            "total": len(items),
            "available": available,
            "missing": len(items) - available,
        },
        "delay_note": (
            "同花顺 fund 端点行情为请求时点最新快照；盘中/网络延迟可能有滞后，"
            "休市时显示最近交易日收盘价（见 market_date / market_state）；"
            "QDII 与场内 ETF 价格受折溢价、汇率与交易时段影响，与基金净值存在差异，不编造行情。"
        ),
        "disclaimer": (
            "数据来自同花顺 MCP fund 端点（API key 仅本机环境变量配置，不写入仓库/快照）；"
            "行情可能延迟，休市为最近收盘，非投资建议；仅供研究演示。"
        ),
        "items": items,
    }


def _load_eastmoney_latest_nav(csv_path: str | Path | None = None) -> dict[str, tuple[str, float]]:
    path = Path(csv_path) if csv_path is not None else DEFAULT_NAV_10Y
    if not path.exists():
        alt = ROOT / "data" / "fund_universe_nav_10y.csv"
        path = alt if alt.exists() else path
    result: dict[str, tuple[str, float]] = {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                code = str(row.get("fund_code") or "").strip()
                nav_raw = row.get("nav")
                date = str(row.get("date") or "").strip()
                if not code or nav_raw in (None, "") or not date:
                    continue
                try:
                    nav = float(nav_raw)
                except (TypeError, ValueError):
                    continue
                prev = result.get(code)
                if prev is None or date >= prev[0]:
                    result[code] = (date, nav)
    except OSError:
        return {}
    return result


def build_nav_snapshot(
    client: HithinkMCPClient,
    *,
    fund_codes: Sequence[str] = FUND_CODES,
    metadata: Mapping[str, Mapping[str, str]] | None = None,
    fetched_at: str | None = None,
    eastmoney_csv: str | Path | None = None,
) -> dict[str, Any]:
    """调用 fund 端点最新净值快照（单位净值/复权净值），并与本地天天基金最新净值交叉校验。"""
    fetched = fetched_at or _now_iso()
    meta = fund_names_from_metadata(metadata)
    codes = [str(c).strip() for c in fund_codes]
    thscodes = [thscode_for_fund(code) for code in codes]
    joined = ",".join(thscodes)
    batch = _call_tool_safe(
        client,
        "get_fund_performance_nav_snapshot",
        {"thscodes": joined},
    )
    batch_status, batch_message, _ = _tool_block(
        batch, "get_fund_performance_nav_snapshot", {"thscodes": joined}
    )
    by_thscode: dict[str, dict[str, Any]] = {}
    for row in _item_lookup(batch) if batch_status == "ok" else []:
        thscode = str(row.get("thscode") or "").upper()
        if thscode:
            by_thscode[thscode] = row
    batch_success = batch_status == "ok"
    eastmoney = _load_eastmoney_latest_nav(eastmoney_csv)
    items: list[dict[str, Any]] = []
    available = 0
    for code, thscode in zip(codes, thscodes):
        info = meta.get(code, {"name": code, "category": "", "sub_type": ""})
        row = by_thscode.get(thscode)
        status = "ok" if row is not None else "not_found"
        message = "success" if row is not None else (
            batch_message if not batch_success else "不在返回列表中"
        )
        if row is None and not batch_success and batch_status != "ok":
            single = _call_tool_safe(
                client, "get_fund_performance_nav_snapshot", {"thscodes": thscode}
            )
            s_status, s_message, _ = _tool_block(
                single, "get_fund_performance_nav_snapshot", {"thscodes": thscode}
            )
            status = "ok" if s_status == "ok" else s_status
            message = s_message
            rows = _item_lookup(single) if s_status == "ok" else []
            if rows:
                row = rows[0]
        em_date, em_nav = eastmoney.get(code, ("", None))
        if row is not None:
            status = "ok"
            available += 1
            nav_date = row.get("nav_date")
            adj_nav = row.get("adj_nav")
            diff_pct = None
            if isinstance(adj_nav, (int, float)) and em_nav:
                diff_pct = round((float(adj_nav) / em_nav - 1.0) * 100.0, 4)
            item = {
                "fund_code": code,
                "thscode": thscode,
                "name": info["name"],
                "category": info["category"],
                "sub_type": info["sub_type"],
                "unit_nav": row.get("unit_nav"),
                "adj_nav": adj_nav,
                "nav_date": nav_date,
                "nav_date_iso": _date_from_ms(nav_date),
                "chg_pct": row.get("chg_pct"),
                "chg_pct_date": row.get("chg_pct_date"),
                "eastmoney_latest_date": em_date or None,
                "eastmoney_latest_nav": em_nav,
                "adj_vs_eastmoney_pct": diff_pct,
                "status": "ok",
                "error": None,
                "source": "hithink-finance-fund MCP · get_fund_performance_nav_snapshot",
            }
        else:
            item = {
                "fund_code": code,
                "thscode": thscode,
                "name": info["name"],
                "category": info["category"],
                "sub_type": info["sub_type"],
                "unit_nav": None,
                "adj_nav": None,
                "nav_date": None,
                "nav_date_iso": None,
                "chg_pct": None,
                "chg_pct_date": None,
                "eastmoney_latest_date": em_date or None,
                "eastmoney_latest_nav": em_nav,
                "adj_vs_eastmoney_pct": None,
                "status": status,
                "error": message,
                "source": "hithink-finance-fund MCP · get_fund_performance_nav_snapshot",
            }
        items.append(item)
    nav_dates = [item["nav_date_iso"] for item in items if item.get("nav_date_iso")]
    as_of = max(nav_dates) if nav_dates else fetched[:10]
    return {
        "schema_version": "1.0",
        "provider": "hithink-finance-fund",
        "source": "同花顺 MCP（fuyao.aicubes.cn/mcp/fund）get_fund_performance_nav_snapshot",
        "endpoint": client.endpoint,
        "fetched_at": fetched,
        "as_of": as_of,
        "summary": {
            "total": len(items),
            "available": available,
            "missing": len(items) - available,
        },
        "cross_check_note": (
            "eastmoney_latest_nav 为本地 data/fund_universe_nav_10y.csv 最新复权净值；"
            "多数指数 ETF 与同花顺 adj_nav 一致，红利/城投债/货币 ETF 因分红再投资与份额折算口径差异较大，"
            "仅作交叉校验，不替换 10 年 NAV CSV，也不直接混算。"
        ),
        "disclaimer": (
            "净值数据来自同花顺 MCP fund 端点（API key 仅本机配置，不写入仓库/快照）；"
            "仅供研究演示，非投资建议。"
        ),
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
        "scope": "A股个股估值（PE/PB/PS/PCF）；a-share 端点不支持指数 PE/PB/历史分位",
        "supported_scope_note": (
            "同花顺 a-share 端点估值接口仅支持 A 股个股（经真实探测指数代码返回 Target not found / Invalid thscode）；"
            "基金/ETF 行情、净值与历史由 fund 端点提供，名称/代码消歧由 meta 端点提供；"
            "指数 PE/PB/历史分位仍来自蛋卷基金公开 API（data/valuation_snapshot.json），"
            "本文件仅作个股估值真实样例与能力边界记录，不参与估值分位/条件卫星计算。"
        ),
        "index_valuation_supported": False,
        "index_probes": probes,
        "stock_valuation_codes_requested": [str(c) for c in stock_codes],
        "stock_valuation_message": message,
        "items": items,
        "disclaimer": "同花顺 a-share 端点个股估值仅作数据能力样例与研究演示，不构成投资建议，不用于指数估值分位。",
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
        "schema_version": "2.0",
        "provider": "hithink-finance-fund",
        "fetched_at": None,
        "as_of": None,
        "market_state": None,
        "market_date": None,
        "source": "同花顺 MCP fund 快照尚未生成",
        "summary": {"total": 0, "available": 0, "missing": 0},
        "delay_note": "尚未生成本地快照，运行 python3 -m fund_portfolio refresh-market --provider hithink-fund 后显示；不编造行情。",
        "disclaimer": "仅供研究演示，不构成投资建议。",
        "items": [],
    }


def load_nav_snapshot(path: str | Path | None = None) -> dict[str, Any]:
    file_path = Path(path) if path is not None else DEFAULT_NAV_OUT
    if not file_path.exists():
        file_path = ROOT / "data" / "hithink_nav_snapshot.json"
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {
        "schema_version": "1.0",
        "provider": "hithink-finance-fund",
        "fetched_at": None,
        "as_of": None,
        "source": "同花顺 MCP fund 净值快照尚未生成",
        "summary": {"total": 0, "available": 0, "missing": 0},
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
    nav_path: str | Path | None = None,
    hithink_valuation_path: str | Path | None = None,
    valuation_path: str | Path | None = None,
    fetch_report_path: str | Path | None = None,
) -> dict[str, Any]:
    """汇总页面/文档展示的数据源状态与 as_of。"""
    market = load_market_snapshot(market_path)
    nav = load_nav_snapshot(nav_path)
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
            "provider": "同花顺 MCP（hithink-finance-fund / hithink-finance-a-share / hithink-finance-meta）",
            "role": "fund 端点：ETF/基金行情、净值、历史与资料；a-share 端点：A股个股估值样例；meta 端点：代码检索与名称消歧",
            "endpoints": dict(DEFAULT_ENDPOINTS),
            "market_provider": market.get("provider"),
            "market_endpoint": market.get("endpoint"),
            "market_source": market.get("source"),
            "market_as_of": market.get("as_of"),
            "market_fetched_at": market.get("fetched_at"),
            "market_state": market.get("market_state"),
            "market_date": market.get("market_date"),
            "market_available": (market.get("summary") or {}).get("available"),
            "market_total": (market.get("summary") or {}).get("total"),
            "nav_provider": nav.get("provider"),
            "nav_source": nav.get("source"),
            "nav_as_of": nav.get("as_of"),
            "nav_fetched_at": nav.get("fetched_at"),
            "nav_available": (nav.get("summary") or {}).get("available"),
            "nav_total": (nav.get("summary") or {}).get("total"),
            "valuation_scope": hithink_val.get("scope"),
            "index_valuation_supported": bool(hithink_val.get("index_valuation_supported")),
            "valuation_fetched_at": hithink_val.get("fetched_at"),
            "note": (
                "指数估值来自蛋卷API；同花顺 fund 端点提供 ETF 行情/净值（hithink-finance-fund），"
                "a-share 端点仅提供个股估值样例（不支持指数分位），meta 端点用于代码检索/名称消歧。"
            ),
        },
        "danjuan": {
            "provider": "蛋卷基金指数估值公开 API",
            "role": "指数 PE/PB/历史分位（条件卫星与估值均值回归）",
            "source": danjuan.get("source"),
            "as_of": danjuan.get("as_of"),
            "fetched_at": danjuan.get("fetched_at"),
            "source_url": "https://danjuanfunds.com/djapi/index_eva/dj",
            "note": "指数估值来自蛋卷API；同花顺 a-share 端点仅个股估值样例，不用于指数分位。",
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


DEFAULT_SINA_LINKS = ROOT / "data" / "index_sina_links.json"
SINA_QUOTE_LINKS: dict[str, dict[str, str]] = {
    "000015": {"name": "上证红利", "url": "https://finance.sina.com.cn/realstock/company/sh000015/nc.shtml"},
    "000922": {"name": "中证红利", "url": "https://finance.sina.com.cn/realstock/company/sh000922/nc.shtml"},
    "H30269": {"name": "红利低波", "url": "https://finance.sina.com.cn/fund/quotes/512890/bc.shtml"},
    "930955": {"name": "红利低波100（021550.OF 跟踪）", "url": "https://finance.sina.com.cn/fund/quotes/021550/bc.shtml"},
    "399006": {"name": "创业板指", "url": "https://finance.sina.com.cn/realstock/company/sz399006/nc.shtml"},
    "000688": {"name": "科创50", "url": "https://finance.sina.com.cn/realstock/company/sh000688/nc.shtml"},
    "NDX": {"name": "纳斯达克100", "url": "https://stock.finance.sina.com.cn/usstock/quotes/.NDX.html"},
    "SP500": {"name": "标普500", "url": "https://stock.finance.sina.com.cn/usstock/quotes/.INX.html"},
    "518880": {"name": "黄金", "url": "https://finance.sina.com.cn/fund/quotes/518880/bc.shtml"},
}
VALUATION_ASSET_ORDER: tuple[str, ...] = (
    "000015", "000922", "H30269", "930955", "399006", "000688", "NDX", "SP500", "518880",
)
KIND_LABELS: dict[str, str] = {
    "dividend": "红利指数",
    "growth_conditional": "成长指数",
    "us": "美股指数",
    "gold": "商品黄金",
}


def load_sina_links(path: str | Path | None = None) -> dict[str, dict[str, str]]:
    """加载新浪财经行情页链接（data/index_sina_links.json，缺失时回退内置映射）。"""
    file_path = Path(path) if path is not None else DEFAULT_SINA_LINKS
    if not file_path.exists():
        file_path = ROOT / "data" / "index_sina_links.json"
    links: dict[str, dict[str, str]] = {
        code: dict(info) for code, info in SINA_QUOTE_LINKS.items()
    }
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
        configured = raw.get("links") if isinstance(raw, Mapping) else None
        if isinstance(configured, Mapping):
            for code, entry in configured.items():
                if not isinstance(entry, Mapping):
                    continue
                url = str(entry.get("url") or "").strip()
                if not url:
                    continue
                links[str(code)] = {
                    "name": str(entry.get("name") or ""),
                    "url": url,
                    "note": str(entry.get("note") or ""),
                }
    except (OSError, json.JSONDecodeError):
        pass
    return links


def _load_danjuan_valuation_snapshot() -> dict[str, Any]:
    return _load_json_if_exists(ROOT / "data" / "valuation_snapshot.json")


def _fmt_valuation_percentile(value: Any) -> str:
    if value is None or value == "":
        return ""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return ""
    return f"{round(num * 100)}%分位"


def _fmt_dividend_yield_text(item: Mapping[str, Any]) -> str:
    kind = str(item.get("kind") or "")
    status = str(item.get("status") or "")
    if kind == "gold" or status == "not_applicable":
        return "无股息（商品无分红）"
    if kind in ("bond", "money"):
        return "非股息（票息/利息收益）"
    value = item.get("dividend_yield")
    if value is None or value == "":
        return "分红/股息率 N/A（来源无数据）"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "分红/股息率 N/A（来源无数据）"
    if num <= 0:
        return "无股息（股息率 0.00%）"
    return f"有分红 · 股息率 {num * 100:.2f}%"


def _fmt_pe_pb_text(item: Mapping[str, Any]) -> str:
    pe = item.get("pe")
    pb = item.get("pb")
    if pe is None and pb is None:
        return "—（不适用）"
    pe_text = _fmt_num(pe, 2) if pe is not None else "N/A"
    pb_text = _fmt_num(pb, 2) if pb is not None else "N/A"
    return f"PE {pe_text} · PB {pb_text}"


def render_hithink_section_html(
    market: Mapping[str, Any] | None = None,
    hithink_valuation: Mapping[str, Any] | None = None,
    data_sources: Mapping[str, Any] | None = None,
    *,
    nav_snapshot: Mapping[str, Any] | None = None,
    valuation_snapshot: Mapping[str, Any] | None = None,
    section_id: str = "hithink-market-section",
    exclude_codes: Iterable[str] = (),
) -> str:
    """渲染「指数估值与分红」区块（页面与静态站点复用）。

    主表按资产展示估值状态/历史分位、PE/PB、是否分红与股息率、新浪财经行情页链接；
    数据均来自 data/valuation_snapshot.json。同花顺行情/净值快照仅作为后台交叉校验数据，
    不在主页面罗列 19 只 ETF 净值涨跌列表。``market`` / ``hithink_valuation`` /
    ``nav_snapshot`` 保留以兼容既有调用方。
    """
    snapshot = (
        dict(valuation_snapshot)
        if isinstance(valuation_snapshot, Mapping)
        else _load_danjuan_valuation_snapshot()
    )
    indices = snapshot.get("indices") if isinstance(snapshot.get("indices"), Mapping) else {}
    as_of = str(snapshot.get("as_of") or "N/A")
    sina_links = load_sina_links()
    hidden_codes = {str(code) for code in exclude_codes}
    ordered_codes = [
        code for code in VALUATION_ASSET_ORDER if code in indices and code not in hidden_codes
    ] + [
        code for code in indices
        if code not in VALUATION_ASSET_ORDER and code not in hidden_codes
    ]

    rows: list[str] = []
    viz_rows: list[str] = []
    max_yield = 0.0
    for code in ordered_codes:
        item = indices.get(code)
        if not isinstance(item, Mapping):
            continue
        try:
            y = float(item.get("dividend_yield"))
            if y > max_yield:
                max_yield = y
        except (TypeError, ValueError):
            pass
    if max_yield <= 0:
        max_yield = 0.05
    for code in ordered_codes:
        item = indices.get(code)
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get("kind") or "")
        status = str(item.get("status") or "")
        name = str(item.get("name") or code)
        state = str(item.get("state") or "待数据")
        percentile = item.get("percentile")
        if kind == "gold" or status == "not_applicable":
            valuation_text = "不适用 PE/PB（商品无盈利）"
            state_attr = "not_applicable"
        else:
            percentile_text = _fmt_valuation_percentile(percentile)
            valuation_text = (
                f"{state} · {percentile_text}" if percentile_text else state
            )
            state_attr = state
        link_info = sina_links.get(code) or {}
        url = str(link_info.get("url") or "")
        if url:
            link_html = (
                f'<a class="sina-link" href="{html.escape(url)}" '
                'target="_blank" rel="noopener">新浪财经 ↗</a>'
            )
        else:
            link_html = '<span class="muted">暂无链接</span>'
        kind_label = KIND_LABELS.get(kind, kind or "资产")
        rows.append(
            f'<tr data-code="{html.escape(code)}">'
            f'<td><strong>{html.escape(name)}</strong>'
            f'<div class="small muted">{html.escape(code)} · {html.escape(kind_label)}</div></td>'
            f'<td><span class="valuation-state" data-state="{html.escape(state_attr)}">'
            f'{html.escape(valuation_text)}</span></td>'
            f'<td class="num">{html.escape(_fmt_pe_pb_text(item))}</td>'
            f'<td>{html.escape(_fmt_dividend_yield_text(item))}</td>'
            f'<td>{link_html}</td>'
            "</tr>"
        )
        # 估值分位刻度 + 股息率柱状（图表优先；数值与表格完全一致）
        if percentile is not None and kind != "gold" and status != "not_applicable":
            try:
                pct_value = max(0.0, min(1.0, float(percentile)))
                gauge_html = (
                    '<div class="gauge-track" role="img" aria-label="'
                    f'{html.escape(name)} 历史估值分位 {pct_value * 100:.1f}%">'
                    '<span class="gauge-marker" style="left:30%"></span>'
                    '<span class="gauge-marker" style="left:70%"></span>'
                    f'<span class="gauge-pointer" style="left:{pct_value * 100:.2f}%"></span>'
                    '</div>'
                    '<div class="gauge-scale"><span>低估 ≤30%</span><span>中性</span><span>高估 ≥70%</span></div>'
                )
            except (TypeError, ValueError):
                gauge_html = '<div class="gauge-na">分位数据待补充</div>'
        elif status == "pending_data":
            gauge_html = '<div class="gauge-na">历史分位 pending_data（不编造）</div>'
        else:
            gauge_html = '<div class="gauge-na">不适用 PE/PB（商品 / 非权益资产）</div>'
        try:
            yv = float(item.get("dividend_yield")) if item.get("dividend_yield") is not None else None
        except (TypeError, ValueError):
            yv = None
        if yv is not None and yv > 0:
            div_width = max(3.0, min(100.0, yv / max_yield * 100.0))
            div_html = (
                '<div class="gauge-dividend"><span class="gauge-divbar">'
                f'<i style="width:{div_width:.1f}%"></i></span>股息率 {yv * 100:.2f}%</div>'
            )
        else:
            div_html = f'<div class="gauge-dividend">{html.escape(_fmt_dividend_yield_text(item))}</div>'
        viz_rows.append(
            '<div class="gauge-row">'
            f'<div class="gauge-name">{html.escape(name)}<small>{html.escape(code)} · {html.escape(kind_label)}</small></div>'
            f'<div>{gauge_html}</div>'
            f'<div class="gauge-tags"><span class="valuation-state" data-state="{html.escape(state_attr)}">'
            f'{html.escape(valuation_text)}</span>{div_html}</div>'
            "</div>"
        )
    if not rows:
        rows.append(
            '<tr><td colspan="5" class="muted">暂无指数估值快照；页面不编造数据。</td></tr>'
        )

    sources = dict(data_sources) if isinstance(data_sources, Mapping) else {}
    danjuan = sources.get("danjuan") or {}
    danjuan_as_of = str(danjuan.get("as_of") or as_of)

    return f"""
<section class="card hithink-section" id="{html.escape(section_id)}" aria-labelledby="hithink-title">
  <div class="section-head">
    <div>
      <h2 id="hithink-title">指数估值与分红</h2>
      <p>估值分位刻度（低估 ≤30% / 中性 / 高估 ≥70%）与股息率柱状速览；快照 as_of {html.escape(as_of)}。历史分位不代表未来，不构成投资建议。</p>
    </div>
  </div>
  <div class="read-guide"><strong>怎么读：</strong>指针越靠右=历史估值分位越高；≥70% 高估别追高，≤30% 低估可按规则小仓；绿色柱长=股息率相对值。<span class="conclusion-tag">结论：红利高估 · 创业板低估 · 科创50 中性</span></div>
  <div class="chart-card valuation-viz">
    <div class="chart-head">
      <h4>估值分位与股息率速览</h4>
      <span>指针 = 当前历史分位 · 绿色区低估 / 蓝色区中性 / 红色区高估 · 柱长 = 股息率相对值</span>
    </div>
    <div class="gauge-list">{''.join(viz_rows)}</div>
  </div>
  <details class="more-details">
    <summary>查看估值与分红明细表（PE/PB、股息率与新浪财经链接）</summary>
    <div class="table-wrap">
      <table class="hithink-table valuation-dividend-table">
        <thead><tr>
          <th>资产 / 指数</th><th>估值状态（历史分位）</th><th class="num">PE / PB</th><th>分红与股息率</th><th>新浪财经</th>
        </tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
    </div>
  </details>
  <details class="more-details">
    <summary>查看数据来源与免责声明</summary>
    <p class="small muted hithink-disclaimer">
      债券类（如 511010/511260/511360/511220）与货币类（如 511880/511990/511660）属非权益资产，不适用 PE/PB 权益指数估值、不按股息率口径展示（债券收益来自票息与资本利得，货币基金收益来自利息/短久期资产，均非股息）；黄金为商品，无分红/无股息，不适用 PE/PB 估值。
    </p>
    <p class="small muted hithink-disclaimer">
      数据来源：指数估值/股息率来自蛋卷基金 API（as_of {html.escape(danjuan_as_of)}；美股 2026-12-30，A 股 2026-12-31）；口径：指数估值来自蛋卷API；同花顺 fund MCP（hithink-finance-fund 行情/净值、hithink-finance-a-share 个股估值样例、hithink-finance-meta 代码消歧）仅作交叉校验/后台数据（主页面不再罗列 19 只 ETF 净值涨跌列表）。
      免责声明：历史分位不代表未来，不构成投资建议。
    </p>
  </details>
</section>
"""


def render_data_sources_summary_html(data_sources: Mapping[str, Any] | None = None) -> str:
    sources = dict(data_sources) if isinstance(data_sources, Mapping) else build_data_sources()
    hithink = sources.get("hithink") or {}
    danjuan = sources.get("danjuan") or {}
    eastmoney = sources.get("eastmoney") or {}
    return (
        '<div class="note data-sources-note"><strong>数据源状态：</strong>'
        f"同花顺 MCP（hithink-finance-fund 行情/净值，market as_of {html.escape(str(hithink.get('market_as_of') or 'N/A'))}，"
        f"行情状态 {html.escape(str(hithink.get('market_state') or 'N/A'))}，"
        f"抓取 {html.escape(str(hithink.get('market_fetched_at') or 'N/A'))}，"
        f"行情可用 {html.escape(str(hithink.get('market_available') if hithink.get('market_available') is not None else 'N/A'))}/"
        f"{html.escape(str(hithink.get('market_total') if hithink.get('market_total') is not None else 'N/A'))}，"
        f"净值可用 {html.escape(str(hithink.get('nav_available') if hithink.get('nav_available') is not None else 'N/A'))}/"
        f"{html.escape(str(hithink.get('nav_total') if hithink.get('nav_total') is not None else 'N/A'))}；hithink-finance-a-share 个股估值样例；hithink-finance-meta 代码消歧）"
        f" + 蛋卷 API（指数估值分位，as_of {html.escape(str(danjuan.get('as_of') or 'N/A'))}，来源：{html.escape(str(danjuan.get('source') or '蛋卷基金指数估值公开 API'))}）"
        f" + 天天基金（历史净值，截至 {html.escape(str(eastmoney.get('as_of') or 'N/A'))}）。"
        "指数估值来自蛋卷API；同花顺 fund 端点提供 ETF 行情/净值，a-share 端点仅个股估值样例，不用于指数分位。仅供研究演示，不构成投资建议。"
        "</div>"
    )


def refresh_snapshots(
    *,
    api_key: str | None = None,
    key_file: str | Path | None = None,
    endpoint: str | None = None,
    base_url: str | None = None,
    fund_endpoint: str | None = None,
    a_share_endpoint: str | None = None,
    meta_endpoint: str | None = None,
    timeout: float = 30.0,
    retries: int = 2,
    market_out: str | Path | None = None,
    nav_out: str | Path | None = None,
    valuation_out: str | Path | None = None,
    include_market: bool = True,
    include_nav: bool = True,
    include_valuation: bool = True,
    stock_codes: Sequence[str] = STOCK_VALUATION_CODES,
    fund_codes: Sequence[str] = FUND_CODES,
    market_state: str | None = None,
    eastmoney_csv: str | Path | None = None,
    market: bool | None = None,
) -> dict[str, Any]:
    """刷新并写出真实同花顺快照；返回摘要（绝不含 key）。

    ``endpoint`` 为全局覆盖（单端点 mock/兼容旧用法）；未提供时按 provider 分别解析
    fund / a-share / meta 端点。``market`` 为旧参数别名（等价 include_market）。
    """
    key = api_key if api_key is not None else load_api_key(key_file=key_file)
    include_market = bool(market) if market is not None else bool(include_market)
    def _endpoint_for(provider: str, specific: str | None) -> str:
        if specific:
            return str(specific)
        if endpoint:
            return str(endpoint)
        return resolve_endpoint(None, provider=provider, base_url=base_url)

    resolved_fund = _endpoint_for("fund", fund_endpoint)
    resolved_a_share = _endpoint_for("a-share", a_share_endpoint)
    resolved_meta = str(meta_endpoint) if meta_endpoint else resolve_endpoint(
        None, provider="meta", base_url=base_url
    )
    market_snapshot: dict[str, Any] | None = None
    nav_snapshot: dict[str, Any] | None = None
    valuation_snapshot: dict[str, Any] | None = None
    with contextlib.ExitStack() as stack:
        fund_client: HithinkMCPClient | None = None
        if include_market or include_nav:
            fund_client = stack.enter_context(
                HithinkMCPClient(key, endpoint=resolved_fund, timeout=timeout, retries=retries)
            )
        if include_market and fund_client is not None:
            market_snapshot = build_market_snapshot(
                fund_client, fund_codes=fund_codes, market_state=market_state
            )
            out_path = Path(market_out) if market_out is not None else DEFAULT_MARKET_OUT
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(market_snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        if include_nav and fund_client is not None:
            nav_snapshot = build_nav_snapshot(
                fund_client, fund_codes=fund_codes, eastmoney_csv=eastmoney_csv
            )
            out_path = Path(nav_out) if nav_out is not None else DEFAULT_NAV_OUT
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(nav_snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        if include_valuation:
            if endpoint is not None and a_share_endpoint is None and resolved_a_share == resolved_fund and fund_client is not None:
                a_client = fund_client
            else:
                a_client = stack.enter_context(
                    HithinkMCPClient(
                        key, endpoint=resolved_a_share, timeout=timeout, retries=retries
                    )
                )
            valuation_snapshot = build_valuation_snapshot(a_client, stock_codes=stock_codes)
            out_path = Path(valuation_out) if valuation_out is not None else DEFAULT_VALUATION_OUT
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(valuation_snapshot, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    primary_endpoint = resolved_fund if (include_market or include_nav) else resolved_a_share
    return {
        "endpoint": primary_endpoint,
        "endpoints": {
            "fund": resolved_fund,
            "a-share": resolved_a_share,
            "meta": resolved_meta,
        },
        "market": market_snapshot,
        "nav": nav_snapshot,
        "valuation": valuation_snapshot,
    }
