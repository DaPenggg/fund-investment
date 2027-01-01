"""同花顺 MCP 客户端、快照刷新与页面展示测试（mock HTTP/MCP，不访问真实网络）。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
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
    DEFAULT_MARKET_OUT,
    DEFAULT_VALUATION_OUT,
    ENV_KEY_NAME,
    FUND_CODES,
    HithinkError,
    HithinkKeyError,
    HithinkMCPClient,
    build_market_snapshot,
    build_valuation_snapshot,
    build_data_sources,
    load_api_key,
    parse_sse_json,
    redact_secret,
    refresh_snapshots,
)
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.web import build_dashboard_data

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


class MockMCPState:
    def __init__(self) -> None:
        self.session_id = "mock-session-1"
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.sse = False
        self.echo_secret_in_error = False
        self.expected_key = ""


class MockMCPHandler(BaseHTTPRequestHandler):
    server: "MockMCPServer"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send(self, payload: dict, status: int = 200, extra: dict | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if self.server.state.sse:
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            chunks = ["event: message\n", "data: " + body.decode("utf-8") + "\n\n"]
            raw = "".join(chunks).encode("utf-8")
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
                        "serverInfo": {"name": "mock-a-share-mcp", "version": "1.0"},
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
            if name == "get_a_share_prices_snapshot":
                thscodes = str(args.get("thscodes") or "")
                codes = [c for c in thscodes.split(",") if c]
                if len(codes) > 1:
                    # 模拟真实服务端：批量包含不支持的 ETF 时整体 Target not found
                    result = {"code": 3001, "message": "Target not found", "data": None}
                elif codes == ["510880.SH"]:
                    result = {
                        "code": 0,
                        "message": "success",
                        "data": {
                            "timestamp": 1798646400000,
                            "total": 1,
                            "item": [
                                {
                                    "thscode": "510880.SH",
                                    "ticker": "510880",
                                    "last_price": 3.456,
                                    "prev_price": 3.4,
                                    "price_change": 0.056,
                                    "price_change_ratio_pct": 1.6471,
                                    "open_price": 3.41,
                                    "high_price": 3.47,
                                    "low_price": 3.39,
                                    "volume": 123456789,
                                    "turnover": 426000000.5,
                                }
                            ],
                        },
                    }
                elif codes == ["600519.SH"]:
                    result = {
                        "code": 0,
                        "message": "success",
                        "data": {
                            "timestamp": 1798646400000,
                            "total": 1,
                            "item": [
                                {
                                    "thscode": "600519.SH",
                                    "ticker": "600519",
                                    "last_price": 1568,
                                    "prev_price": 1568,
                                    "price_change_ratio_pct": 0,
                                    "volume": 2882499,
                                    "turnover": 4513419400,
                                }
                            ],
                        },
                    }
                else:
                    result = {"code": 3001, "message": "Target not found", "data": None}
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": result, "content": [{"type": "text", "text": json.dumps(result)}]},
                    }
                )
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
                self._send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": result, "content": [{"type": "text", "text": json.dumps(result)}]},
                    }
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

    def test_client_initialize_tools_and_sse_parsing(self) -> None:
        self.assertIn({"jsonrpc": "2.0"}, parse_sse_json('data: {"jsonrpc":"2.0"}\n\n'))
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client:
            tools = client.list_tools()
            self.assertEqual(len(tools), 3)
            self.assertEqual(client.session_id, "mock-session-1")
            # 后续请求带 Mcp-Session-Id，且从未打印 key 到 repr
            self.assertIn("mock-session-1", repr(client))
            self.assertNotIn("unit-test-api-key", repr(client))
            self.assertTrue(self.state.headers[0].get("x-api-key") == "unit-test-api-key")
            self.assertTrue(all(h.get("mcp-session-id") == "mock-session-1" for h in self.state.headers[1:]))
        # SSE 响应解析
        self.state.sse = True
        client2 = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client2:
            result = client2.call_tool("get_a_share_prices_snapshot", {"thscodes": "510880.SH"})
            self.assertEqual(result.get("code"), 0)
            self.assertEqual(result["data"]["item"][0]["last_price"], 3.456)

    def test_missing_key_and_key_file_loading(self) -> None:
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
                json.dumps({"mcp": {"servers": {"hithink": {"headers": {"X-api-key": "json-key-456"}}}}}),
                encoding="utf-8",
            )
            self.assertEqual(load_api_key(env={}, key_file=cfg), "json-key-456")
            with self.assertRaises(HithinkKeyError):
                load_api_key(env={}, key_file=Path(tmp) / "missing.json")

    def test_error_redacts_secret(self) -> None:
        secret = "sk-" + "unit-secret-value"
        self.assertEqual(redact_secret("failed " + secret, secret), "failed ***")
        self.state.echo_secret_in_error = True
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with self.assertRaises(HithinkError) as ctx:
            with client:
                client.call_tool("get_a_share_prices_snapshot", {"thscodes": "510880.SH"})
        self.assertNotIn("unit-test-api-key", str(ctx.exception))
        self.assertNotIn("unit-test-api-key", redact_secret("x unit-test-api-key", "unit-test-api-key"))

    def test_market_snapshot_builds_19_items_and_honest_na(self) -> None:
        client = HithinkMCPClient("unit-test-api-key", endpoint=self.server.url, retries=0)
        with client:
            snap = build_market_snapshot(client, fetched_at="2027-01-01T14:00:00+08:00")
        self.assertEqual(len(snap["items"]), len(FUND_CODES))
        self.assertEqual(len(snap["items"]), 19)
        self.assertEqual(snap["summary"], {"total": 19, "available": 1, "missing": 18})
        by_code = {item["fund_code"]: item for item in snap["items"]}
        ok = by_code["510880"]
        self.assertEqual(ok["status"], "ok")
        self.assertEqual(ok["last_price"], 3.456)
        self.assertEqual(ok["price_change_ratio_pct"], 1.6471)
        self.assertEqual(ok["volume"], 123456789)
        self.assertEqual(ok["quote_time"], "2026-12-31T00:00:00+08:00")
        for code in ("512890", "518880", "159915", "513100"):
            item = by_code[code]
            self.assertEqual(item["status"], "not_found")
            self.assertIsNone(item["last_price"])
            self.assertIsNone(item["volume"])
            self.assertIn("Target not found", item["error"])
        self.assertNotIn("unit-test-api-key", json.dumps(snap, ensure_ascii=False))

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
        self.assertIn("不支持指数", snap["scope"])
        self.assertNotIn("unit-test-api-key", json.dumps(snap, ensure_ascii=False))

    def test_refresh_snapshots_writes_files_without_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            market_out = Path(tmp) / "market.json"
            val_out = Path(tmp) / "val.json"
            refresh_snapshots(
                api_key="unit-test-api-key",
                endpoint=self.server.url,
                retries=0,
                market_out=market_out,
                valuation_out=val_out,
            )
            market_text = market_out.read_text(encoding="utf-8")
            val_text = val_out.read_text(encoding="utf-8")
            self.assertNotIn("unit-test-api-key", market_text)
            self.assertNotIn("unit-test-api-key", val_text)
            market = json.loads(market_text)
            val = json.loads(val_text)
            self.assertEqual(market["summary"]["total"], 19)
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

    def test_cli_refresh_market_with_mock_and_no_key_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            market_out = Path(tmp) / "market.json"
            val_out = Path(tmp) / "val.json"
            proc = subprocess.run(
                [
                    sys.executable, "-m", "fund_portfolio", "refresh-market",
                    "--provider", "hithink", "--endpoint", self.server.url,
                    "--market-out", str(market_out), "--valuation-out", str(val_out),
                    "--retries", "0", "--json",
                ],
                cwd=ROOT,
                text=True,
                capture_output=True,
                env={**os.environ, ENV_KEY_NAME: "cli-test-api-key"},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("cli-test-api-key", proc.stdout + proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["provider"], "hithink")
            self.assertEqual(payload["market"]["summary"]["total"], 19)
            self.assertTrue(market_out.exists())
            self.assertTrue(val_out.exists())

    def test_cli_refresh_market_missing_key_clear_error(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != ENV_KEY_NAME}
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [
                    sys.executable, "-m", "fund_portfolio", "refresh-market",
                    "--provider", "hithink",
                    "--market-out", str(Path(tmp) / "m.json"),
                    "--valuation-out", str(Path(tmp) / "v.json"),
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
                    "refresh-market", "--provider", "hithink",
                    "--endpoint", self.server.url,
                    "--market-out", str(Path(tmp) / "m.json"),
                    "--valuation-out", str(Path(tmp) / "v.json"),
                    "--retries", "0",
                ])
            self.assertEqual(rc, 0)
            self.assertIn("同花顺 MCP 刷新完成", out.getvalue())
            self.assertNotIn("cli-test-api-key", out.getvalue())

    def test_dashboard_and_forecast_pages_include_hithink_block(self) -> None:
        market = json.loads(DEFAULT_MARKET_OUT.read_text(encoding="utf-8"))
        hithink_val = json.loads(DEFAULT_VALUATION_OUT.read_text(encoding="utf-8"))
        data = build_dashboard_data(load_portfolio(PORTFOLIO), load_nav_csv(NAV), 0.02, 0.0)
        data["hithink_market"] = market
        data["hithink_valuation"] = hithink_val
        data["data_sources"] = build_data_sources()
        html = render_dashboard_html(data, static_mode=True, model_dashboards={})
        for expected in (
            "同花顺实时行情 / 数据源",
            "同花顺 MCP（行情/个股估值）",
            "蛋卷 API（指数估值分位）",
            "天天基金（历史净值）",
            "指数估值来自蛋卷API，同花顺MCP仅用于行情/个股估值",
            "成交额",
            "涨跌幅",
            "行情时间",
            "510880",
            "N/A",
            "不构成投资建议",
            "hithink-market-section",
            "id=\"bottom-tab-nav\"",
        ):
            self.assertIn(expected, html)

        payload = build_forecast_payload(
            years=[1, 10], runs=30, valuation_scenario_runs=20, seed=42, model_ids=["10c"]
        )
        page = render_forecast_page(payload)
        for expected in (
            "同花顺实时行情 / 数据源",
            "指数估值来自蛋卷API，同花顺MCP仅用于行情/个股估值",
            "天天基金（历史净值）",
            "蛋卷 API（指数估值分位）",
            "510880",
            "N/A",
            "不构成投资建议",
        ):
            self.assertIn(expected, page)

    def test_real_snapshot_files_and_source_scope(self) -> None:
        market = json.loads(DEFAULT_MARKET_OUT.read_text(encoding="utf-8"))
        val = json.loads(DEFAULT_VALUATION_OUT.read_text(encoding="utf-8"))
        self.assertEqual(len(market["items"]), 19)
        self.assertEqual(market["provider"], "hithink-finance-a-share")
        self.assertIn("source", market)
        self.assertTrue(all("source" in item for item in market["items"]))
        self.assertEqual(market["summary"]["total"], 19)
        # 真实探测结果：ETF 不支持；页面如实 N/A；绝不出现 key
        self.assertFalse(val["index_valuation_supported"])
        self.assertTrue(val["items"])
        self.assertIn("蛋卷", val["supported_scope_note"])
        valuation_snapshot = json.loads((ROOT / "data" / "valuation_snapshot.json").read_text(encoding="utf-8"))
        self.assertIn("蛋卷基金指数估值公开 API", valuation_snapshot["source"])
        self.assertEqual(valuation_snapshot["as_of"], "2026-12-31")
        key_pattern = "sk-" + "fuyao"
        for path in (DEFAULT_MARKET_OUT, DEFAULT_VALUATION_OUT):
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
