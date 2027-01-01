"""数据加载、配置校验与频率识别测试。"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from fund_portfolio.data import (
    PortfolioValidationError,
    align_nav_series,
    detect_frequency,
    latest_navs,
    load_nav_csv,
    load_portfolio,
)

ROOT = Path(__file__).resolve().parent.parent


def write_json(directory: Path, data: object) -> Path:
    path = directory / "portfolio.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def valid_portfolio() -> dict:
    return {
        "name": "测试组合",
        "funds": [
            {"code": "A", "name": "基金A", "category": "股票型", "target_weight": 0.6, "shares": 100},
            {"code": "B", "name": "基金B", "category": "债券型", "target_weight": 0.4, "amount": 5000},
        ],
    }


class TestPortfolioValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_load_sample_portfolio(self) -> None:
        portfolio = load_portfolio(ROOT / "data" / "sample_portfolio.json")
        self.assertEqual(len(portfolio.funds), 6)
        self.assertAlmostEqual(sum(f.target_weight for f in portfolio.funds), 1.0)
        self.assertGreaterEqual(len({f.category for f in portfolio.funds}), 3)

    def test_valid_shares_and_amount(self) -> None:
        portfolio = load_portfolio(write_json(self.dir, valid_portfolio()))
        self.assertEqual(portfolio.name, "测试组合")
        self.assertEqual(portfolio.funds[0].shares, 100.0)
        self.assertEqual(portfolio.funds[1].amount, 5000.0)

    def test_weights_must_sum_to_one(self) -> None:
        data = valid_portfolio()
        data["funds"][0]["target_weight"] = 0.5
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))

    def test_duplicate_code_rejected(self) -> None:
        data = valid_portfolio()
        data["funds"][1]["code"] = "A"
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))

    def test_negative_shares_rejected(self) -> None:
        data = valid_portfolio()
        data["funds"][0]["shares"] = -1
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))

    def test_missing_holdings_rejected(self) -> None:
        data = valid_portfolio()
        del data["funds"][0]["shares"]
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))

    def test_both_shares_and_amount_rejected(self) -> None:
        data = valid_portfolio()
        data["funds"][0]["amount"] = 100
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))

    def test_weight_out_of_range_rejected(self) -> None:
        data = valid_portfolio()
        data["funds"][0]["target_weight"] = 1.2
        data["funds"][1]["target_weight"] = -0.2
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))

    def test_empty_funds_rejected(self) -> None:
        data = {"name": "空组合", "funds": []}
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))

    def test_non_numeric_weight_rejected(self) -> None:
        data = valid_portfolio()
        data["funds"][0]["target_weight"] = "0.6"
        with self.assertRaises(PortfolioValidationError):
            load_portfolio(write_json(self.dir, data))


class TestNavLoading(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_csv(self, content: str) -> Path:
        path = self.dir / "nav.csv"
        path.write_text(content, encoding="utf-8")
        return path

    def test_load_sample_nav(self) -> None:
        nav = load_nav_csv(ROOT / "data" / "sample_nav.csv")
        self.assertEqual(set(nav.keys()), {"021550.OF", "512890", "513100", "513500", "511010", "511880"})
        for series in nav.values():
            self.assertGreater(len(series.dates), 400)
            self.assertEqual(series.dates, sorted(series.dates))

    def test_invalid_nav_rejected(self) -> None:
        path = self.write_csv("date,fund_code,nav\n2024-01-01,A,abc\n")
        with self.assertRaises(PortfolioValidationError):
            load_nav_csv(path)

    def test_non_positive_nav_rejected(self) -> None:
        path = self.write_csv("date,fund_code,nav\n2024-01-01,A,0\n")
        with self.assertRaises(PortfolioValidationError):
            load_nav_csv(path)

    def test_duplicate_entry_rejected(self) -> None:
        path = self.write_csv(
            "date,fund_code,nav\n2024-01-01,A,1.0\n2024-01-01,A,1.1\n"
        )
        with self.assertRaises(PortfolioValidationError):
            load_nav_csv(path)

    def test_bad_header_rejected(self) -> None:
        path = self.write_csv("date,code,nav\n2024-01-01,A,1.0\n")
        with self.assertRaises(PortfolioValidationError):
            load_nav_csv(path)

    def test_align_uses_common_dates(self) -> None:
        path = self.write_csv(
            "date,fund_code,nav\n"
            "2024-01-01,A,1.0\n2024-01-02,A,1.1\n2024-01-03,A,1.2\n"
            "2024-01-02,B,2.0\n2024-01-03,B,2.2\n"
        )
        nav = load_nav_csv(path)
        dates, aligned = align_nav_series(nav, ["A", "B"])
        self.assertEqual(dates, [date(2024, 1, 2), date(2024, 1, 3)])
        self.assertEqual(aligned["A"], [1.1, 1.2])
        self.assertEqual(aligned["B"], [2.0, 2.2])
        self.assertEqual(latest_navs(nav, ["A", "B"]), {"A": 1.2, "B": 2.2})

    def test_missing_fund_in_nav_rejected(self) -> None:
        path = self.write_csv("date,fund_code,nav\n2024-01-01,A,1.0\n2024-01-02,A,1.1\n")
        nav = load_nav_csv(path)
        with self.assertRaises(PortfolioValidationError):
            align_nav_series(nav, ["A", "B"])


class TestFrequencyDetection(unittest.TestCase):
    def test_daily(self) -> None:
        start = date(2024, 1, 1)
        dates = [start + timedelta(days=i) for i in range(20)]
        # 跳过周末：间隔 1 与 3 天，中位数 1
        weekdays = [d for d in dates if d.weekday() < 5]
        self.assertEqual(detect_frequency(weekdays), ("daily", 252))

    def test_weekly(self) -> None:
        start = date(2024, 1, 1)
        dates = [start + timedelta(days=7 * i) for i in range(10)]
        self.assertEqual(detect_frequency(dates), ("weekly", 52))

    def test_unsupported_low_frequency(self) -> None:
        dates = [date(2024, 1, 1), date(2024, 2, 1), date(2024, 3, 1)]
        with self.assertRaises(PortfolioValidationError):
            detect_frequency(dates)

    def test_too_few_dates(self) -> None:
        with self.assertRaises(PortfolioValidationError):
            detect_frequency([date(2024, 1, 1)])


if __name__ == "__main__":
    unittest.main()
