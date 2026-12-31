"""CLI 端到端 smoke test。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "fund_portfolio", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )


class TestCliSmoke(unittest.TestCase):
    def test_analyze_json(self) -> None:
        proc = run_cli(
            "analyze",
            "--portfolio",
            str(PORTFOLIO),
            "--nav",
            str(NAV),
            "--risk-free-rate",
            "0.02",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["portfolio"]["name"], "红利+低估创业板+美股 指数示例组合")
        self.assertEqual(data["portfolio"]["frequency"], "daily")
        self.assertEqual(len(data["allocation"]["funds"]), 6)
        self.assertEqual(len(data["performance"]["funds"]), 6)
        self.assertEqual(len(data["correlation"]["matrix"]), 6)

    def test_analyze_text(self) -> None:
        proc = run_cli(
            "analyze", "--portfolio", str(PORTFOLIO), "--nav", str(NAV)
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for expected in ("[组合配置]", "[类别分布]", "[绩效]", "[相关性矩阵]", "[分散度提示]"):
            self.assertIn(expected, proc.stdout)

    def test_rebalance_json_conservation(self) -> None:
        proc = run_cli(
            "rebalance",
            "--portfolio",
            str(PORTFOLIO),
            "--nav",
            str(NAV),
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "rebalance")
        buys = sum(row["amount"] for row in data["funds"] if row["action"] == "buy")
        sells = sum(row["amount"] for row in data["funds"] if row["action"] == "sell")
        self.assertAlmostEqual(buys, sells, places=2)
        self.assertAlmostEqual(data["summary"]["buy_total"], data["summary"]["sell_total"], places=2)

    def test_rebalance_cash_json(self) -> None:
        proc = run_cli(
            "rebalance",
            "--portfolio",
            str(PORTFOLIO),
            "--nav",
            str(NAV),
            "--cash",
            "10000",
            "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "cash")
        self.assertAlmostEqual(data["summary"]["sell_total"], 0.0)
        self.assertLessEqual(data["summary"]["buy_total"], 10000.0 + 1e-9)
        self.assertTrue(all(row["action"] != "sell" for row in data["funds"]))

    def test_report_writes_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "sub" / "report.md"
            proc = run_cli(
                "report",
                "--portfolio",
                str(PORTFOLIO),
                "--nav",
                str(NAV),
                "--out",
                str(out),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            content = out.read_text(encoding="utf-8")
            for heading in (
                "# 基金组合投研报告",
                "## 1. 组合配置",
                "## 2. 绩效分析",
                "## 3. 相关性矩阵",
                "## 4. 分散度提示",
                "## 5. 再平衡建议",
            ):
                self.assertIn(heading, content)

    def test_invalid_portfolio_returns_usage_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text('{"name": "x", "funds": []}', encoding="utf-8")
            proc = run_cli("analyze", "--portfolio", str(bad), "--nav", str(NAV))
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("错误", proc.stderr)


if __name__ == "__main__":
    unittest.main()
