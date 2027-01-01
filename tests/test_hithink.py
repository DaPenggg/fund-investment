"""同花顺 MCP 多端点客户端、快照刷新与页面展示测试（mock HTTP/MCP，不访问真实网络）。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from fund_portfolio.cli import main as cli_main
from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.forecast_pages import build_forecast_payload, render_forecast_page
from fund_portfolio.hithink import (
    DEFAULT_A_SHARE_ENDPOINT,
    DEFAULT_ENDPOINTS,
    DEFAULT_FUND_ENDPOINT,
    DEFAULT_MARKET_OUT,
    DEFAULT_META_ENDPOINT,
    DEFAULT_NAV_OUT,
    DEFAULT_VALUATION_OUT,
    ENV_BASE_URL_NAME,
    ENV_KEY_NAME,
    FUND_CODES,
    HithinkError,
    HithinkKeyError,
    HithinkMCPClient,
    build_data_sources,
    build_market_snapshot,
    build_nav_snapshot,
    build_valuation_snapshot,
    load_api_key,
    load_market_snapshot,
    load_nav_snapshot,
    parse_sse_json,
    redact_secret,
    refresh_snapshots,
    resolve_endpoint,
    thscode_for_fund,
)
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.web import build_dashboard_data

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


def _mock_quotes() -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for idx, code in enumerate(FUND_CODES):
        thscode = thscode_for_fund(code)
        last = 3.519 if code == "510880" else round(1.0 + idx * 0.25, 3)
        rows[thscode] = {
            "thscode": thscode,
            "ticker": code,
            "last_price": last,
            "prev_price": round(last - 0.012, 3),
            "price_change": 0.012,
            "price_change_ratio_pct": 0.42,
            "open_price": round(last - 0.01, 3),
            "high_price": round(last + 0.02, 3),
            "low_price": round(last - 0.03, 3),
            "volume": 1000000 + idx,
            "turnover": 5000000.5 + idx,
            "turnover_ratio_pct": 1.25,
            "price_amplitude_ratio_pct": 1.5,
        }
    return rows


def _mock_navs() -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for idx, code in enumerate(FUND_CODES):
        thscode = thscode_for_fund(code)
        rows[thscode] = {
            "thscode": thscode,
            "unit_nav": 3.5143 if code == "510880" else round(1.0 + idx * 0.1, 4),
            "adj_nav": 4.1796 if code == "510880" else round(2.0 + idx * 0.1, 4),
            "nav_date": 1798646400000,
            "chg_pct": -0.77 if code == "510880" else 0.5,
            "chg_pct_date": 1798646400000,
        }
    return rows


MOCK_QUOTES = _mock_quotes()
MOCK_NAVS = _mock_navs()


class MockMCPState:
    def __init__(self) -> None:
        self.session_id = "mock-session-1"
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.sse = False
        self.echo_secret_in_error = False
        self.expected_key = ""
        self.fail_batch_market = False
        self.partial_market = False
        self.fail_codes_market: set[str] = set()
        self.partial_nav = False
        self.fail_batch_nav = False


class MockMCPHandler(BaseHTTPRequestHandler):
    server: "MockMCPServer"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_tool_result(self, req_id, result: dict) -> None:
        self._send(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "structuredContent": result,
                    "content": [{"type": "text", "text": json.dumps(result)}],
                },
            }
        )

    def _send(self, payload: dict, status: int = 200, extra: dict | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if self.server.state.sse:
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            raw = ("event: message\n" + "data: " + body.decode("utf-8") + "\n\n").encode("utf-8")
            self.send_header("Content-Length", str(len(raw)))
            if extra:
                for k, v in extra.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self) -> None:  # noqa: N802
        self.send_response(204)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        payload = json.loads(raw)
        headers = {k.lower(): v for k, v in self.headers.items()}
        self.server.state.requests.append(payload)
        self.server.state.headers.append(headers)
        if headers.get("x-api-key") != self.server.state.expected_key:
            self._send({"error": {"message": "unauthorized"}}, status=401)
            return
        method = payload.get("method")
        req_id = payload.get("id")
        if method == "initialize":
            self._send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "serverInfo": {"name": "mock-hithink-mcp", "version": "1.0"},
                        "capabilities": {"tools": {"listChanged": False}},
                        "protocolVersion": "2025-03-26",
                    },
                },
                extra={"Mcp-Session-Id": self.server.state.session_id},
            )
            return
        if method == "notifications/initialized":
            self._send({"result": {"_notification_handled": True}, "id": req_id})
            return
        if method == "tools/list":
            self._send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {"name": "get_a_share_prices_snapshot"},
                            {"name": "get_a_share_valuations_snapshot"},
                            {"name": "get_a_share_prices_historical"},
                            {"name": "get_fund_market_snapshot"},
                            {"name": "get_fund_performance_nav_snapshot"},
                            {"name": "get_fund_market_historical"},
                            {"name": "get_meta_tickers_search"},
                        ]
                    },
                }
            )
            return
        if method == "tools/call":
            params = payload.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}
            if self.server.state.echo_secret_in_error:
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {
                            "code": -32000,
                            "message": "server error echo " + self.headers.get("X-api-key", ""),
                        },
                    }
                )
                return
            if name == "get_fund_market_snapshot":
                if "thscode" not in args:
                    self._send_tool_result(req_id, {"code": 1002, "message": "Invalid arguments: missing thscode", "data": None})
                    return
                codes = [c.strip() for c in str(args.get("thscode") or "").split(",") if c.strip()]
                if self.server.state.fail_batch_market and len(codes) > 1:
                    self._send_tool_result(req_id, {"code": 3001, "message": "Target not found", "data": None})
                    return
                rows = []
                for code in codes:
                    if code in self.server.state.fail_codes_market:
                        continue
                    if code in MOCK_QUOTES:
                        rows.append(MOCK_QUOTES[code])
                if self.server.state.partial_market and len(rows) > 1:
                    rows = rows[:-1]
                if not rows:
                    result = {"code": 3001, "message": "Target not found", "data": None}
                else:
                    result = {
                        "code": 0,
                        "message": "success",
                        "data": {"timestamp": 1798784703000, "item": rows},
                    }
                self._send_tool_result(req_id, result)
                return
            if name == "get_fund_performance_nav_snapshot":
                codes = [c.strip() for c in str(args.get("thscodes") or "").split(",") if c.strip()]
                if self.server.state.fail_batch_nav and len(codes) > 1:
                    self._send_tool_result(req_id, {"code": 3001, "message": "Target not found", "data": None})
                    return
                rows = [MOCK_NAVS[c] for c in codes if c in MOCK_NAVS]
                if self.server.state.partial_nav and len(rows) > 1:
                    rows = rows[:-1]
                result = {"code": 0, "message": "success", "data": {"item": rows}}
                self._send_tool_result(req_id, result)
                return
            if name == "get_a_share_prices_snapshot":
                thscodes = str(args.get("thscodes") or "")
                codes = [c for c in thscodes.split(",") if c]
                if len(codes) > 1:
                    result = {"code": 3001, "message": "Target not found", "data": None}
                elif codes == ["510880.SH"]:
                    result = {
                        "code": 0,
                        "message": "success",
                        "data": {"timestamp": 1798646400000, "total": 1, "item": [{"thscode": "510880.SH", "ticker": "510880", "last_price": 3.456}]},
                    }
                else:
                    result = {"code": 3001, "message": "Target not found", "data": None}
                self._send_tool_result(req_id, result)
                return
            if name == "get_a_share_valuations_snapshot":
                thscodes = str(args.get("thscodes") or "")
                stock_rows = {
                    "600519.SH": {
                        "thscode": "600519.SH", "ticker": "600519", "name": "贵州茅台",
                        "pe_ttm": 23.85, "pe_mrq": 22.80, "pb_mrq": 7.23, "ps_ttm": 11.24, "pcf_ttm": 18.25,
                    },
                    "000001.SZ": {
                        "thscode": "000001.SZ", "ticker": "000001", "name": "平安银行",
                        "pe_ttm": 5.42, "pe_mrq": 4.51, "pb_mrq": 0.49, "ps_ttm": 1.76, "pcf_ttm": 0.45,
                    },
                }
                if thscodes in stock_rows:
                    result = {
                        "code": 0,
                        "message": "success",
                        "data": {"timestamp": 1798646400000, "total": 1, "item": [stock_rows[thscodes]]},
                    }
                elif thscodes in ("000922.SH", "000015.SH", "399006.SZ", "000688.SH"):
                    result = {"code": 3001, "message": "Target not found", "data": None}
                elif thscodes == "H30269":
                    result = {"code": 1002, "message": "Invalid thscode: H30269", "data": None}
                else:
                    result = {"code": 3001, "message": "Target not found", "data": None}
                self._send_tool_result(req_id, result)
                return
            if name == "get_meta_tickers_search":
                self._send_tool_result(
                    req_id,
                    {
                        "code": 0,
                        "message": "success",
                        "data": {
                            "timestamp": 1798783220802,
                            "item": [
                                {
                                    "thscode": "510880.SH", "ticker": "510880",
                                    "name": "红利ETF华泰柏瑞", "asset_type": "fund-etf", "exchange": "SH",
                                }
                            ],
                        },
                    },
                )
                return
        self._send({"jsonrpc": "2.0", "id": req_id, "error": {"message": "method not found"}}, status=404)


class MockMCPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, state: MockMCPState) -> None:
        self.state = state
        super().__init__(("127.0.0.1", 0), MockMCPHandler)

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}/mcp"


class TestHithinkClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.state = MockMCPState()
        cls.state.expected_key = "unit-test-api-key"
        cls.server = MockMCPServer(cls.state)
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self) -> None:
        self.state.requests.clear()
        self.state.headers.clear()
        self.state.sse = False
        self.state.echo_secret_in_error = False
        self.state.fail_batch_market = False
        self.state.partial_market = False
        self.state.fail_codes_market = set()
        self.state.partial_nav = False
        self.state.fail_batch_nav = False

    def test_resolve_endpoints_multi_provider_and_base_url(self) -> None:
        self.assertEqual(resolve_endpoint(provider="fund", env={}), DEFAULT_FUND_ENDPOINT)
        self.assertEqual(resolve_endpoint(provider="a-share", env={}), DEFAULT_A_SHARE_ENDPOINT)
        self.assertEqual(resolve_endpoint(provider="meta", env={}), DEFAULT_META_ENDPOINT)
        self.assertEqual(DEFAULT_ENDPOINTS["fund"], "https://fuyao.aicubes.cn/mcp/fund")
        self.assertEqual(
            resolve_endpoint(provider="fund", base_url="https://example.test/mcp"),
            "https://example.test/mcp/fund",
        )
        self.assertEqual(
            resolve_endpoint(provider="a-share", env={ENV_BASE_URL_NAME: "https://example.test/mcp"}),
            "https://example.test/mcp/a-share",
        )
        self.assertEqual(
            resolve_endpoint(provider="meta", env={ENV_BASE_URL_NAME: "https://example.test"}),
            "https://example.test/mcp/meta",
        )
        self.assertEqual(
            resolve_endpoint(provider="a-share", env={"HITHINK_MCP_URL": "https://legacy.test/mcp/a-share"}),
            "https://legacy.test/mcp/a-share",
        )
        self.assertEqual(resolve_endpoint("https://explicit.test/x", provider="fund"), "https://explicit.test/x")
        with self.assertRaises(ValueError):
            resolve_endpoint(provider="unknown", env={})

    def test_client_initialize_tools_and_sse_parsing(self) -> None:
        self.assertIn({"jsonrpc": "2.0"}, parse_sse_json('data: {"jsonrpc":"2.0"}\n\n'))
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client:
            tools = client.list_tools()
            names = {t.get("name") for t in tools}
            self.assertIn("get_fund_market_snapshot", names)
            self.assertIn("get_fund_performance_nav_snapshot", names)
            self.assertEqual(client.session_id, "mock-session-1")
            self.assertIn("mock-session-1", repr(client))
            self.assertNotIn("unit-test-api-key", repr(client))
            self.assertEqual(self.state.headers[0].get("x-api-key"), "unit-test-api-key")
            self.assertTrue(all(h.get("mcp-session-id") == "mock-session-1" for h in self.state.headers[1:]))
        self.state.sse = True
        client2 = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client2:
            result = client2.call_tool("get_fund_market_snapshot", {"thscode": "510880.SH"})
            self.assertEqual(result.get("code"), 0)
            self.assertEqual(result["data"]["item"][0]["last_price"], 3.519)

    def test_missing_key_and_key_file_loading_skips_placeholders(self) -> None:
        with self.assertRaises(HithinkKeyError) as ctx:
            load_api_key(env={})
        self.assertIn(ENV_KEY_NAME, str(ctx.exception))
        self.assertNotIn("unit-test-api-key", str(ctx.exception))
        self.assertEqual(load_api_key(env={ENV_KEY_NAME: "abc-key"}), "abc-key")
        with tempfile.TemporaryDirectory() as tmp:
            plain = Path(tmp) / "key.txt"
            plain.write_text("file-key-123\n", encoding="utf-8")
            self.assertEqual(load_api_key(env={}, key_file=plain), "file-key-123")
            cfg = Path(tmp) / "opencode.json"
            cfg.write_text(
                json.dumps(
                    {
                        "mcp": {
                            "servers": {
                                "first-placeholder": {"headers": {"X-api-key": "{env:HITHINK_FINANCE_API_KEY}"}},
                                "hithink": {"headers": {"X-api-key": "sk-" + "json-key-456"}},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(load_api_key(env={}, key_file=cfg), "sk-" + "json-key-456")
            with self.assertRaises(HithinkKeyError):
                load_api_key(env={}, key_file=Path(tmp) / "missing.json")

    def test_error_redacts_secret(self) -> None:
        secret = "sk-" + "unit-secret-value"
        self.assertEqual(redact_secret("failed " + secret, secret), "failed ***")
        self.state.echo_secret_in_error = True
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with self.assertRaises(HithinkError) as ctx:
            with client:
                client.call_tool("get_fund_market_snapshot", {"thscode": "510880.SH"})
        self.assertNotIn("unit-test-api-key", str(ctx.exception))
        self.assertNotIn("unit-test-api-key", redact_secret("x unit-test-api-key", "unit-test-api-key"))

    def test_market_snapshot_builds_19_real_quotes(self) -> None:
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client:
            snap = build_market_snapshot(client, fetched_at="2027-01-01T14:00:00+08:00")
        self.assertEqual(len(snap["items"]), 19)
        self.assertEqual(snap["provider"], "hithink-finance-fund")
        self.assertEqual(snap["summary"], {"total": 19, "available": 19, "missing": 0})
        self.assertEqual(snap["market_state"], "休市")
        self.assertEqual(snap["as_of"], "2026-12-31")
        self.assertEqual(snap["market_date"], "2026-12-31")
        by_code = {item["fund_code"]: item for item in snap["items"]}
        ok = by_code["510880"]
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["last_price"], 3.519)
        self.assertEqual(ok["price_change"], 0.012)
        self.assertEqual(ok["price_change_ratio_pct"], 0.42)
        self.assertEqual(ok["volume"], 1000000)
        self.assertEqual(ok["turnover"], 5000000.5)
        self.assertEqual(ok["turnover_ratio_pct"], 1.25)
        self.assertIn("hithink-finance-fund", ok["source"])
        self.assertIn("2027-01-01T14:25:03+08:00", ok["quote_time"])
        self.assertTrue(all(item["status"] == "ok" for item in snap["items"]))
        self.assertTrue(all(item["last_price"] is not None for item in snap["items"]))
        self.assertNotIn("unit-test-api-key", json.dumps(snap, ensure_ascii=False))

    def test_market_snapshot_partial_failure_and_batch_fallback(self) -> None:
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        self.state.partial_market = True
        with client:
            snap = build_market_snapshot(client, fetched_at="2027-01-01T14:00:00+08:00")
        self.assertEqual(snap["summary"], {"total": 19, "available": 18, "missing": 1})
        missing = [item for item in snap["items"] if item["status"] != "ok"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["fund_code"], "518880")
        self.assertIsNone(missing[0]["last_price"])
        self.assertIn("N/A", missing[0]["note"])

        # 批量失败时逐只回退；仍有一个代码 Target not found，其余 18 只有真实行情
        self.state.partial_market = False
        self.state.fail_batch_market = True
        self.state.fail_codes_market = {"518880.SH"}
        client2 = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client2:
            snap2 = build_market_snapshot(client2, fetched_at="2027-01-01T14:00:00+08:00")
        self.assertEqual(snap2["summary"], {"total": 19, "available": 18, "missing": 1})
        missing2 = {i["fund_code"]: i for i in snap2["items"] if i["status"] != "ok"}
        self.assertEqual(list(missing2), ["518880"])
        self.assertEqual(missing2["518880"]["status"], "not_found")

    def test_nav_snapshot_builds_19_and_cross_check(self) -> None:
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client:
            snap = build_nav_snapshot(client, fetched_at="2027-01-01T14:00:00+08:00")
        self.assertEqual(snap["provider"], "hithink-finance-fund")
        self.assertEqual(snap["summary"], {"total": 19, "available": 19, "missing": 0})
        self.assertEqual(len(snap["items"]), 19)
        by_code = {item["fund_code"]: item for item in snap["items"]}
        ok = by_code["510880"]
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["unit_nav"], 3.5143)
        self.assertEqual(ok["adj_nav"], 4.1796)
        self.assertEqual(ok["nav_date_iso"], "2026-12-31")
        self.assertEqual(ok["chg_pct"], -0.77)
        self.assertIsNotNone(ok["eastmoney_latest_nav"])
        self.assertIsNotNone(ok["adj_vs_eastmoney_pct"])
        self.assertNotIn("unit-test-api-key", json.dumps(snap, ensure_ascii=False))

        self.state.partial_nav = True
        client2 = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client2:
            partial = build_nav_snapshot(client2, fetched_at="2027-01-01T14:00:00+08:00")
        self.assertEqual(partial["summary"], {"total": 19, "available": 18, "missing": 1})
        self.assertEqual([i["fund_code"] for i in partial["items"] if i["status"] != "ok"], ["518880"])

    def test_valuation_snapshot_scope_and_index_probes(self) -> None:
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client:
            snap = build_valuation_snapshot(
                client,
                stock_codes=("600519.SH", "000001.SZ"),
                fetched_at="2027-01-01T14:00:00+08:00",
            )
        self.assertFalse(snap["index_valuation_supported"])
        self.assertEqual([item["thscode"] for item in snap["items"]], ["600519.SH", "000001.SZ"])
        self.assertEqual(snap["items"][0]["pe_ttm"], 23.85)
        probes = {p["thscode"]: p for p in snap["index_probes"]}
        self.assertEqual(probes["000922.SH"]["status"], "not_found")
        self.assertEqual(probes["H30269"]["status"], "invalid")
        self.assertTrue(all(p["supported"] is False for p in probes.values()))
        self.assertIn("a-share", snap["scope"])
        self.assertIn("fund", snap["supported_scope_note"])
        self.assertNotIn("unit-test-api-key", json.dumps(snap, ensure_ascii=False))

    def test_refresh_snapshots_writes_all_files_without_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            market_out = Path(tmp) / "market.json"
            nav_out = Path(tmp) / "nav.json"
            val_out = Path(tmp) / "val.json"
            result = refresh_snapshots(
                api_key="unit-test-api-key",
                endpoint=self.server.url,
                retries=0,
                market_out=market_out,
                nav_out=nav_out,
                valuation_out=val_out,
            )
            self.assertEqual(result["endpoints"]["fund"], self.server.url)
            self.assertEqual(result["endpoints"]["a-share"], self.server.url)
            self.assertEqual(result["endpoints"]["meta"], DEFAULT_META_ENDPOINT)
            for path in (market_out, nav_out, val_out):
                self.assertNotIn("unit-test-api-key", path.read_text(encoding="utf-8"))
            market = json.loads(market_out.read_text(encoding="utf-8"))
            nav = json.loads(nav_out.read_text(encoding="utf-8"))
            val = json.loads(val_out.read_text(encoding="utf-8"))
            self.assertEqual(market["summary"]["total"], 19)
            self.assertEqual(market["summary"]["available"], 19)
            self.assertEqual(nav["summary"]["available"], 19)
            self.assertFalse(val["index_valuation_supported"])
            self.assertTrue(val["items"])


class TestHithinkCliAndPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.state = MockMCPState()
        cls.state.expected_key = "cli-test-api-key"
        cls.server = MockMCPServer(cls.state)
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self) -> None:
        self.state.fail_batch_market = False
        self.state.partial_market = False
        self.state.fail_codes_market = set()
        self.state.partial_nav = False
        self.state.fail_batch_nav = False

    def test_cli_refresh_market_hithink_fund_with_mock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            market_out = Path(tmp) / "market.json"
            nav_out = Path(tmp) / "nav.json"
            val_out = Path(tmp) / "val.json"
            proc = subprocess.run(
                [
                    sys.executable, "-m", "fund_portfolio", "refresh-market",
                    "--provider", "hithink-fund", "--endpoint", self.server.url,
                    "--market-out", str(market_out), "--nav-out", str(nav_out),
                    "--valuation-out", str(val_out), "--retries", "0", "--json",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                env={**os.environ, ENV_KEY_NAME: "cli-test-api-key"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("cli-test-api-key", proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["provider"], "hithink-fund")
            self.assertEqual(payload["market"]["summary"]["total"], 19)
            self.assertEqual(payload["market"]["summary"]["available"], 19)
            self.assertEqual(payload["nav"]["summary"]["available"], 19)
            self.assertNotIn("valuation", payload)
            self.assertTrue(market_out.exists())
            self.assertTrue(nav_out.exists())
            self.assertFalse(val_out.exists())

    def test_cli_refresh_market_hithink_default_writes_all(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            market_out = Path(tmp) / "market.json"
            nav_out = Path(tmp) / "nav.json"
            val_out = Path(tmp) / "val.json"
            proc = subprocess.run(
                [
                    sys.executable, "-m", "fund_portfolio", "refresh-market",
                    "--provider", "hithink", "--endpoint", self.server.url,
                    "--market-out", str(market_out), "--nav-out", str(nav_out),
                    "--valuation-out", str(val_out), "--retries", "0", "--json",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                env={**os.environ, ENV_KEY_NAME: "cli-test-api-key"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["provider"], "hithink")
            self.assertEqual(payload["market"]["summary"]["total"], 19)
            self.assertEqual(payload["nav"]["summary"]["total"], 19)
            self.assertTrue(market_out.exists())
            self.assertTrue(nav_out.exists())
            self.assertTrue(val_out.exists())

    def test_cli_refresh_market_a_share_only_valuation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            market_out = Path(tmp) / "market.json"
            nav_out = Path(tmp) / "nav.json"
            val_out = Path(tmp) / "val.json"
            proc = subprocess.run(
                [
                    sys.executable, "-m", "fund_portfolio", "refresh-market",
                    "--provider", "hithink-a-share", "--endpoint", self.server.url,
                    "--market-out", str(market_out), "--nav-out", str(nav_out),
                    "--valuation-out", str(val_out), "--retries", "0", "--json",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                env={**os.environ, ENV_KEY_NAME: "cli-test-api-key"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertNotIn("market", payload)
            self.assertNotIn("nav", payload)
            self.assertTrue(val_out.exists())
            self.assertFalse(market_out.exists())

    def test_cli_refresh_market_missing_key_clear_error(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in (ENV_KEY_NAME, ENV_BASE_URL_NAME)}
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [
                    sys.executable, "-m", "fund_portfolio", "refresh-market",
                    "--provider", "hithink-fund",
                    "--market-out", str(Path(tmp) / "m.json"),
                    "--nav-out", str(Path(tmp) / "n.json"),
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("缺少同花顺 MCP API key", proc.stderr)
            self.assertIn(ENV_KEY_NAME, proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_cli_main_refresh_market_direct(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            env = {ENV_KEY_NAME: "cli-test-api-key"}
            with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stdout(out):
                rc = cli_main([
                    "refresh-market", "--provider", "hithink-fund",
                    "--endpoint", self.server.url,
                    "--market-out", str(Path(tmp) / "m.json"),
                    "--nav-out", str(Path(tmp) / "n.json"),
                    "--retries", "0",
                ])
            self.assertEqual(rc, 0)
            self.assertIn("同花顺 MCP 刷新完成", out.getvalue())
            self.assertIn("ETF 行情快照", out.getvalue())
            self.assertIn("ETF 净值快照", out.getvalue())
            self.assertNotIn("cli-test-api-key", out.getvalue())

    def test_dashboard_and_forecast_pages_include_valuation_dividend_block(self) -> None:
        market = load_market_snapshot()
        nav = load_nav_snapshot()
        hithink_val = json.loads(DEFAULT_VALUATION_OUT.read_text(encoding="utf-8"))
        data = build_dashboard_data(load_portfolio(PORTFOLIO), load_nav_csv(NAV), 0.02, 0.0)
        data["hithink_market"] = market
        data["hithink_nav"] = nav
        data["hithink_valuation"] = hithink_val
        data["data_sources"] = build_data_sources()
        html = render_dashboard_html(data, static_mode=True, model_dashboards={})
        sina_links = json.loads(
            (ROOT / "data" / "index_sina_links.json").read_text(encoding="utf-8")
        )["links"]
        for expected in (
            "指数估值与分红",
            "高估 · 84%分位",
            "有分红 · 股息率 4.07%",
            "低估 · 9%分位",
            "有分红 · 股息率 1.37%",
            "中性 · 44%分位",
            "有分红 · 股息率 0.18%",
            "中性 · 47%分位",
            "有分红 · 股息率 0.52%",
            "中性 · 52%分位",
            "有分红 · 股息率 1.11%",
            "有分红 · 股息率 4.39%",
            "无股息（商品无分红）",
            "不适用 PE/PB",
            "新浪财经 ↗",
            'target="_blank" rel="noopener"',
            "历史分位不代表未来",
            "不构成投资建议",
            "hithink-market-section",
            'id="bottom-tab-nav"',
            "蛋卷基金",
            "同花顺 fund MCP",
            "交叉校验",
            "债券",
            "货币",
        ):
            self.assertIn(expected, html)
        for code, info in sina_links.items():
            self.assertEqual(info["verified_status"], 200)
            if code == "930955":
                self.assertNotIn(f'href="{info["url"]}"', html)
                continue
            self.assertIn(f'href="{info["url"]}"', html)
        # 主区块不再罗列 19 只 ETF 净值涨跌列表
        for removed in (
            "同花顺实时行情 / 数据源",
            "最新净值交叉验证",
        ):
            self.assertNotIn(removed, html)
        self.assertNotIn("当前不支持 ETF", html)
        self.assertNotIn("仅支持个股", html)
        self.assertEqual(html.count('class="sina-link"'), len(sina_links) - 1)
        section = html[html.index('id="hithink-market-section"'):]
        section = section[: section.index("</section>")]
        self.assertEqual(section.count("<tr data-code="), len(sina_links) - 1)
        for removed in ("930955", "红利低波100", "有分红 · 股息率 4.90%", "PE 9.36 · PB 0.79", "待分位数据"):
            self.assertNotIn(removed, section)
        for removed in (
            "涨跌幅",
            "涨跌额",
            "成交额",
            "昨收",
            "行情时间",
            "换手率",
            "510880",
            "3.519",
        ):
            self.assertNotIn(removed, section)

        payload = build_forecast_payload(
            years=[1, 10], runs=30, valuation_scenario_runs=20, seed=42, model_ids=["10c"]
        )
        page = render_forecast_page(payload)
        for expected in (
            "指数估值与分红",
            "高估 · 84%分位",
            "有分红 · 股息率 4.07%",
            "有分红 · 股息率 1.37%",
            "无股息（商品无分红）",
            "新浪财经 ↗",
            'target="_blank" rel="noopener"',
            "历史分位不代表未来",
            "不构成投资建议",
        ):
            self.assertIn(expected, page)
        for code, info in sina_links.items():
            self.assertIn(f'href="{info["url"]}"', page)
        self.assertNotIn("同花顺实时行情 / 数据源", page)
        self.assertNotIn("最新净值交叉验证", page)
        self.assertNotIn("涨跌幅", page)

    def test_sina_quote_links_config_and_table_rows(self) -> None:
        from fund_portfolio.hithink import load_sina_links, render_hithink_section_html

        links = load_sina_links()
        self.assertEqual(
            set(links),
            {"000015", "000922", "H30269", "930955", "399006", "000688", "NDX", "SP500", "518880"},
        )
        for code, info in links.items():
            self.assertTrue(info["url"].startswith("https://"))
            self.assertIn("sina.com.cn", info["url"])
        html = render_hithink_section_html()
        for title in ("指数估值与分红", "上证红利", "中证红利", "红利低波", "红利低波100", "创业板指", "科创50", "纳斯达克100", "标普500", "黄金"):
            self.assertIn(title, html)
        self.assertEqual(html.count("<tr data-code="), 9)
        for expected in ("高估", "低估", "中性", "4.07%", "1.37%", "4.39%", "0.18%", "0.52%", "1.11%"):
            self.assertIn(expected, html)

    def test_real_snapshot_files_are_fund_quotes_and_nav(self) -> None:
        market = json.loads(DEFAULT_MARKET_OUT.read_text(encoding="utf-8"))
        nav = json.loads(DEFAULT_NAV_OUT.read_text(encoding="utf-8"))
        val = json.loads(DEFAULT_VALUATION_OUT.read_text(encoding="utf-8"))
        self.assertEqual(len(market["items"]), 19)
        self.assertEqual(market["provider"], "hithink-finance-fund")
        self.assertIn("/mcp/fund", market["endpoint"])
        self.assertIn("get_fund_market_snapshot", market["source"])
        self.assertEqual(market["summary"], {"total": 19, "available": 19, "missing": 0})
        self.assertIn(market["market_state"], ("休市", "盘中"))
        self.assertTrue(market["market_date"])
        for item in market["items"]:
            self.assertEqual(item["status"], "ok")
            self.assertIsNotNone(item["last_price"])
            self.assertIn("hithink-finance-fund", item["source"])
            self.assertIn("quote_time", item)
        self.assertEqual(len(nav["items"]), 19)
        self.assertEqual(nav["provider"], "hithink-finance-fund")
        self.assertEqual(nav["summary"], {"total": 19, "available": 19, "missing": 0})
        for item in nav["items"]:
            self.assertEqual(item["status"], "ok")
            self.assertIsNotNone(item["unit_nav"])
            self.assertIsNotNone(item["adj_nav"])
        self.assertEqual(val["provider"], "hithink-finance-a-share")
        self.assertEqual(len(val["items"]), 4)
        self.assertFalse(val["index_valuation_supported"])
        self.assertIn("fund", val["supported_scope_note"])
        sources = build_data_sources()
        self.assertIn("hithink-finance-fund", sources["hithink"]["provider"])
        self.assertEqual(sources["hithink"]["market_available"], 19)
        self.assertEqual(sources["hithink"]["nav_available"], 19)
        valuation_snapshot = json.loads((ROOT / "data" / "valuation_snapshot.json").read_text(encoding="utf-8"))
        self.assertIn("蛋卷基金指数估值公开 API", valuation_snapshot["source"])
        self.assertEqual(valuation_snapshot["as_of"], "2026-12-31")
        key_pattern = "sk-" + "fuyao"
        for path in (DEFAULT_MARKET_OUT, DEFAULT_NAV_OUT, DEFAULT_VALUATION_OUT):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(key_pattern, text)
            self.assertNotIn("X-api-key", text)

    def test_repo_has_no_hithink_key_pattern(self) -> None:
        pattern = "sk-" + "fuyao"
        skip_dirs = {".git", "site_dist", "__pycache__", "node_modules"}
        matches: list[str] = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or any(part in skip_dirs for part in path.parts):
                continue
            if path.suffix in {".pyc", ".png", ".jpg", ".gif", ".woff", ".woff2"}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if pattern in text:
                matches.append(str(path.relative_to(ROOT)))
        self.assertEqual(matches, [])


if __name__ == "__main__":
    unittest.main()
