"""数据质量中心测试：离线 fixtures 覆盖 ok/warn/error、跨源、隔离、确定性、HTML、CLI。"""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fund_portfolio import data_quality
from fund_portfolio.data_quality import build_quality_report, render_quality_html

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_SRC = REPO_ROOT / "data"
DOCS_SRC = REPO_ROOT / "docs"


def make_root(tmp: str, *, copy_docs: bool = True) -> Path:
    root = Path(tmp)
    shutil.copytree(DATA_SRC, root / "data")
    report_path = root / "data" / "data_quality_report.json"
    if report_path.exists():
        report_path.unlink()
    if copy_docs and DOCS_SRC.is_dir():
        shutil.copytree(DOCS_SRC, root / "docs")
    return root


def make_ok_root(tmp: str) -> Path:
    """以真实数据为底，修复两处已知告警，得到全 ok/info 的稳定夹具。"""
    root = make_root(tmp)
    nav_path = root / "data" / "hithink_nav_snapshot.json"
    payload = json.loads(nav_path.read_text(encoding="utf-8"))
    payload["as_of"] = "2027-01-01"
    nav_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    meta_path = root / "data" / "fund_metadata.csv"
    with meta_path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    for row in rows:
        value = row.get("premium_discount_pct", "")
        if value not in ("", None):
            try:
                if abs(float(value)) > 100:
                    row["premium_discount_pct"] = "0"
            except ValueError:
                row["premium_discount_pct"] = "0"
    with meta_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return root


def load_json(root: Path, rel: str) -> dict:
    return json.loads((root / rel).read_text(encoding="utf-8"))


def write_json(root: Path, rel: str, payload: dict) -> None:
    (root / rel).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def dataset_by_id(report: dict, did: str) -> dict:
    for ds in report["datasets"]:
        if ds["id"] == did:
            return ds
    raise AssertionError(f"dataset not found: {did}")


def cross_by_id(report: dict, cid: str) -> dict:
    for cc in report["cross_checks"]:
        if cc["id"] == cid:
            return cc
    raise AssertionError(f"cross check not found: {cid}")


def check_by_id(ds: dict, cid: str) -> dict | None:
    for chk in ds["checks"]:
        if chk["id"] == cid:
            return chk
    return None


class RealDataReportTest(unittest.TestCase):
    def test_structure_and_real_cross_checks(self):
        report = build_quality_report(today="2027-01-01")
        self.assertEqual(
            set(report.keys()),
            {"generated_at", "as_of_reference_date", "overall", "datasets", "cross_checks",
             "alerts", "ledger", "disclaimer"},
        )
        self.assertEqual(report["as_of_reference_date"], "2027-01-01")
        self.assertGreaterEqual(len(report["datasets"]), 12)
        ids = [ds["id"] for ds in report["datasets"]]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))
        for ds in report["datasets"]:
            self.assertEqual(
                set(ds.keys()),
                {"id", "name", "path", "kind", "status", "score", "checks",
                 "age_days", "source", "as_of"},
            )
            self.assertIn(ds["status"], {"ok", "warn", "error", "info"})
            self.assertGreaterEqual(ds["score"], 0)
            self.assertLessEqual(ds["score"], 100)
            self.assertTrue(ds["path"].startswith("data/"))
            self.assertIsInstance(ds["checks"], list)
            self.assertTrue(ds["checks"])
        self.assertEqual(report["overall"]["status"], "warn")
        self.assertIn(report["overall"]["score"], range(0, 101))
        counts = report["overall"]["counts"]
        self.assertEqual(set(counts.keys()), {"ok", "warn", "error", "info"})
        summed = {"ok": 0, "warn": 0, "error": 0, "info": 0}
        for ds in report["datasets"]:
            for chk in ds["checks"]:
                summed[chk["status"]] += 1
        self.assertEqual(counts, summed)

        cc_ids = [cc["id"] for cc in report["cross_checks"]]
        self.assertEqual(cc_ids, sorted(cc_ids))
        for cc in report["cross_checks"]:
            self.assertIn("left", cc)
            self.assertIn("right", cc)
            self.assertIn(cc["status"], {"ok", "warn", "error", "info"})

        self.assertEqual(cross_by_id(report, "valuation_930955_factsheet_vs_snapshot")["status"], "ok")
        self.assertEqual(cross_by_id(report, "nav_hithink_vs_csv_latest")["status"], "ok")
        self.assertEqual(cross_by_id(report, "nav_021550_profile_vs_csv")["status"], "ok")
        self.assertEqual(cross_by_id(report, "index_930955_price_vs_total_return")["status"], "info")
        self.assertEqual(cross_by_id(report, "market_price_vs_nav")["status"], "info")
        self.assertEqual(cross_by_id(report, "valuation_hithink_vs_snapshot")["status"], "info")

        # 告警按严重级别排序
        sev_rank = {"error": 3, "warn": 2, "info": 1, "ok": 0}
        ranks = [sev_rank[a["severity"]] for a in report["alerts"]]
        self.assertEqual(ranks, sorted(ranks, reverse=True))
        for alert in report["alerts"]:
            self.assertEqual(set(alert.keys()), {"severity", "dataset", "message", "action"})

        # 真实告警如实保留（不修改业务数据）
        alert_datasets = {a["dataset"] for a in report["alerts"]}
        self.assertIn("hithink_nav_snapshot", alert_datasets)
        self.assertIn("fund_metadata", alert_datasets)

    def test_determinism_and_ledger(self):
        r1 = build_quality_report(today="2027-01-01")
        r2 = build_quality_report(today="2027-01-01")
        c1 = copy.deepcopy(r1)
        c2 = copy.deepcopy(r2)
        c1.pop("generated_at")
        c2.pop("generated_at")
        self.assertEqual(c1, c2)

        ledger = r1["ledger"]
        self.assertEqual(ledger["algorithm"], "sha256")
        files = ledger["files"]
        self.assertEqual(list(files.keys()), sorted(files.keys()))
        self.assertGreaterEqual(len(files), 20)
        for path, digest in files.items():
            self.assertTrue(path.startswith("data/"))
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
        expected = hashlib.sha256((REPO_ROOT / "data" / "valuation_snapshot.json").read_bytes()).hexdigest()
        self.assertEqual(files["data/valuation_snapshot.json"], expected)
        self.assertNotIn("data/data_quality_report.json", files)

    def test_custom_root_ledger_changes_on_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            shutil.copytree(DOCS_SRC, root / "docs", dirs_exist_ok=True)
            before = build_quality_report(root, today="2027-01-01")
            target = root / "data" / "sample_portfolio.json"
            payload = json.loads(target.read_text(encoding="utf-8"))
            payload["note"] = "changed"
            target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            after = build_quality_report(root, today="2027-01-01")
            self.assertNotEqual(
                before["ledger"]["files"]["data/sample_portfolio.json"],
                after["ledger"]["files"]["data/sample_portfolio.json"],
            )
            # 报告自身不进入账本，即使已存在
            (root / "data" / "data_quality_report.json").write_text("{}", encoding="utf-8")
            again = build_quality_report(root, today="2027-01-01")
            self.assertNotIn("data/data_quality_report.json", again["ledger"]["files"])


class FixtureStatusTest(unittest.TestCase):
    def _tmp_root(self) -> tuple[tempfile.TemporaryDirectory, Path]:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = make_root(td.name)
        return td, root

    def test_ok_report_with_fixed_today(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = make_ok_root(td.name)
        report = build_quality_report(root, today="2027-01-01")
        self.assertEqual(report["overall"]["status"], "ok")
        self.assertEqual(report["overall"]["counts"]["error"], 0)
        self.assertEqual(report["overall"]["counts"]["warn"], 0)
        self.assertEqual(report["alerts"], [])
        for ds in report["datasets"]:
            self.assertIn(ds["status"], {"ok", "info"}, msg=ds["id"])
            self.assertEqual(ds["score"], 100)

    def test_required_missing_error_and_optional_missing_warn(self):
        _td, root = self._tmp_root()
        (root / "data" / "valuation_snapshot.json").unlink()
        (root / "data" / "sample_nav.csv").unlink()
        report = build_quality_report(root, today="2027-01-01")
        val = dataset_by_id(report, "valuation_snapshot")
        self.assertEqual(val["status"], "error")
        exists = check_by_id(val, "exists")
        self.assertIsNotNone(exists)
        self.assertEqual(exists["status"], "error")
        self.assertEqual(val["score"], 65)
        sample = dataset_by_id(report, "sample_nav")
        self.assertEqual(sample["status"], "warn")
        self.assertEqual(check_by_id(sample, "exists")["status"], "warn")
        self.assertEqual(report["overall"]["status"], "error")
        severities = {a["severity"] for a in report["alerts"]}
        self.assertIn("error", severities)
        self.assertIn("warn", severities)

    def test_corrupt_json_and_empty_csv(self):
        _td, root = self._tmp_root()
        (root / "data" / "valuation_snapshot.json").write_text("{broken json", encoding="utf-8")
        (root / "data" / "fund_universe_nav.csv").write_text("", encoding="utf-8")
        (root / "data" / "fund_universe_nav_10y.csv").write_text("date,fund_code,nav\n", encoding="utf-8")
        report = build_quality_report(root, today="2027-01-01")
        for did in ("valuation_snapshot", "fund_universe_nav", "fund_universe_nav_10y"):
            ds = dataset_by_id(report, did)
            self.assertEqual(ds["status"], "error", msg=did)
            parse_chk = check_by_id(ds, "parse")
            self.assertIsNotNone(parse_chk)
            self.assertEqual(parse_chk["status"], "error")

    def test_encoding_error_is_parse_error(self):
        _td, root = self._tmp_root()
        (root / "data" / "fund_pool.json").write_bytes(b"\xff\xfe\x00\x00not utf8")
        report = build_quality_report(root, today="2027-01-01")
        ds = dataset_by_id(report, "fund_pool")
        self.assertEqual(ds["status"], "error")
        self.assertEqual(check_by_id(ds, "parse")["status"], "error")

    def test_schema_missing_fields(self):
        _td, root = self._tmp_root()
        pool = load_json(root, "data/fund_pool.json")
        pool.pop("categories", None)
        write_json(root, "data/fund_pool.json", pool)
        # CSV 缺列
        nav_path = root / "data/fund_universe_nav.csv"
        with nav_path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["date", "fund_code"])
            w.writerow(["2026-12-31", "510880"])
        report = build_quality_report(root, today="2027-01-01")
        pool_ds = dataset_by_id(report, "fund_pool")
        self.assertEqual(pool_ds["status"], "error")
        self.assertEqual(check_by_id(pool_ds, "schema")["status"], "error")
        nav_ds = dataset_by_id(report, "fund_universe_nav")
        self.assertEqual(nav_ds["status"], "error")
        self.assertEqual(check_by_id(nav_ds, "schema")["status"], "error")

    def test_nan_non_positive_and_ratio_bounds(self):
        _td, root = self._tmp_root()
        path = root / "data" / "valuation_snapshot.json"
        text = path.read_text(encoding="utf-8")
        # 注入 NaN（Python json.loads 接受，但应被数值有限性检查捕获）
        text = text.replace('"pe": 9.6064', '"pe": NaN', 1)
        path.write_text(text, encoding="utf-8")
        val = load_json(root, "data/valuation_snapshot.json")
        val["indices"]["000922"]["pe"] = -3.0
        val["indices"]["000922"]["percentile"] = 1.5
        write_json(root, "data/valuation_snapshot.json", val)

        index_path = root / "data" / "index_930955_factsheet.json"
        fs = load_json(root, "data/index_930955_factsheet.json")
        fs["valuation"]["dividend_yield"] = 1.5  # 比例越界
        write_json(root, "data/index_930955_factsheet.json", fs)

        report = build_quality_report(root, today="2027-01-01")
        ds = dataset_by_id(report, "valuation_snapshot")
        self.assertEqual(ds["status"], "error")
        self.assertEqual(check_by_id(ds, "numeric_finite")["status"], "error")
        vals = check_by_id(ds, "values")
        self.assertEqual(vals["status"], "error")
        self.assertIn("应为正数", json.dumps(vals, ensure_ascii=False))
        self.assertIn("越界", json.dumps(vals, ensure_ascii=False))
        fs_ds = dataset_by_id(report, "index_930955_factsheet")
        self.assertEqual(fs_ds["status"], "error")
        self.assertIn("dividend_yield", json.dumps(check_by_id(fs_ds, "values"), ensure_ascii=False))

    def test_weights_sum_and_negative(self):
        _td, root = self._tmp_root()
        mp = load_json(root, "data/model_portfolios.json")
        mp["models"][0]["index_category_weights"]["红利指数"] = 0.2
        mp["models"][1]["sub_allocation"]["债券指数"] = -0.1
        write_json(root, "data/model_portfolios.json", mp)
        sc = load_json(root, "data/screening_config.json")
        sc["score_weights"]["sharpe"] = 0.5
        write_json(root, "data/screening_config.json", sc)
        report = build_quality_report(root, today="2027-01-01")
        mp_ds = dataset_by_id(report, "model_portfolios")
        self.assertEqual(mp_ds["status"], "error")
        weights = check_by_id(mp_ds, "weights")
        self.assertEqual(weights["status"], "error")
        self.assertIn("权重和", json.dumps(weights, ensure_ascii=False))
        sc_ds = dataset_by_id(report, "screening_config")
        self.assertEqual(sc_ds["status"], "error")
        self.assertEqual(check_by_id(sc_ds, "weights")["status"], "error")

    def test_freshness_fresh_stale_very_stale_and_future(self):
        _td, root = self._tmp_root()
        val = load_json(root, "data/valuation_snapshot.json")
        # valuation_snapshot 阈值 7 天：age 7 新鲜，age 8 过期，age 15 严重过期
        val["as_of"] = "2027-01-01"
        write_json(root, "data/valuation_snapshot.json", val)
        fresh = build_quality_report(root, today="2027-01-08")
        ds = dataset_by_id(fresh, "valuation_snapshot")
        chk = check_by_id(ds, "freshness")
        self.assertEqual(chk["status"], "ok")
        self.assertEqual(chk["detail"]["state"], "fresh")
        self.assertEqual(ds["age_days"], 7)

        stale = build_quality_report(root, today="2027-01-09")
        ds = dataset_by_id(stale, "valuation_snapshot")
        chk = check_by_id(ds, "freshness")
        self.assertEqual(chk["status"], "warn")
        self.assertEqual(chk["detail"]["state"], "stale")
        self.assertEqual(ds["age_days"], 8)

        very_stale = build_quality_report(root, today="2027-01-16")
        ds = dataset_by_id(very_stale, "valuation_snapshot")
        chk = check_by_id(ds, "freshness")
        self.assertEqual(chk["status"], "error")
        self.assertEqual(chk["detail"]["state"], "very_stale")
        self.assertEqual(ds["age_days"], 15)

        val["as_of"] = "2027-02-01"
        write_json(root, "data/valuation_snapshot.json", val)
        future = build_quality_report(root, today="2027-01-01")
        ds = dataset_by_id(future, "valuation_snapshot")
        chk = check_by_id(ds, "freshness")
        self.assertEqual(chk["status"], "warn")
        self.assertEqual(chk["detail"]["state"], "future")
        self.assertEqual(ds["age_days"], -31)

    def test_duplicates_date_order_and_metadata_duplicates(self):
        _td, root = self._tmp_root()
        # 重复日期 + 日期乱序
        nav_path = root / "data" / "index_930955_price.csv"
        with nav_path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["date", "close", "pe_ttm"])
            w.writerow(["2026-12-30", "12000", "9.2"])
            w.writerow(["2026-12-31", "12100", "9.2"])
            w.writerow(["2026-12-31", "12200", "9.2"])
            w.writerow(["2026-12-29", "11900", "9.2"])
        # 重复 fund_code
        meta_path = root / "data" / "fund_metadata.csv"
        with meta_path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            fields = list(reader.fieldnames or [])
            rows = list(reader)
        dup = dict(rows[0])
        rows.append(dup)
        with meta_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

        report = build_quality_report(root, today="2027-01-01")
        ds = dataset_by_id(report, "index_930955_price")
        self.assertEqual(ds["status"], "error")
        self.assertEqual(check_by_id(ds, "duplicates")["status"], "error")
        self.assertEqual(check_by_id(ds, "date_order")["status"], "error")
        meta = dataset_by_id(report, "fund_metadata")
        self.assertEqual(meta["status"], "error")
        self.assertIn("重复", json.dumps(check_by_id(meta, "values"), ensure_ascii=False))

    def test_jump_anomaly_and_dividend_marker(self):
        _td, root = self._tmp_root()
        # 价格指数单日 +60% -> jumps warn
        price_path = root / "data" / "index_930955_price.csv"
        with price_path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["date", "close", "pe_ttm"])
            w.writerow(["2026-12-29", "100", "9.2"])
            w.writerow(["2026-12-30", "105", "9.2"])
            w.writerow(["2026-12-31", "168", "9.2"])
        # 021550 在分红除息日跳变 -> 标记为分红提示（info，不误报为数据错误）
        nav_path = root / "data" / "fund_021550_nav.csv"
        with nav_path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["date", "unit_nav", "adj_nav"])
            w.writerow(["2025-03-07", "1.0", "1.0"])
            w.writerow(["2025-03-11", "1.35", "1.35"])  # profile 中 2025-03-11 为除息日
            w.writerow(["2025-03-12", "1.35", "1.35"])
            w.writerow(["2025-03-13", "1.35", "1.35"])
        report = build_quality_report(root, today="2026-04-01")
        price_ds = dataset_by_id(report, "index_930955_price")
        jump = check_by_id(price_ds, "jumps")
        self.assertEqual(jump["status"], "warn")
        self.assertIn("+60.00%", json.dumps(jump, ensure_ascii=False))
        nav_ds = dataset_by_id(report, "fund_021550_nav")
        nav_jump = check_by_id(nav_ds, "jumps")
        self.assertEqual(nav_jump["status"], "info")
        self.assertIn("分红", nav_jump["message"])

    def test_provenance_missing_and_secret_pattern(self):
        _td, root = self._tmp_root()
        # 去掉 forward_assumptions 的所有来源/免责声明字段
        fa = {
            "as_of": "2027-01-01",
            "scenario_weights": {"base": 1.0},
            "assets": {"红利指数": {"volatility": 0.16}},
        }
        write_json(root, "data/forward_assumptions.json", fa)
        # 注入疑似密钥字段（值不应出现在报告中）
        sp = load_json(root, "data/sample_portfolio.json")
        secret_value = "sk-THIS_IS_A_FAKE_SECRET_VALUE_123456"
        sp["api_key"] = secret_value
        write_json(root, "data/sample_portfolio.json", sp)

        report = build_quality_report(root, today="2027-01-01")
        fa_ds = dataset_by_id(report, "forward_assumptions")
        prov = check_by_id(fa_ds, "provenance")
        self.assertEqual(prov["status"], "warn")
        self.assertIn("缺少来源标注", prov["message"])
        sp_ds = dataset_by_id(report, "sample_portfolio")
        leak = check_by_id(sp_ds, "key_leak")
        self.assertEqual(leak["status"], "warn")
        self.assertIn("不记录其值", leak["message"])
        self.assertEqual(leak["detail"]["suspicious_field_count"], 1)
        self.assertIn("api_key", leak["detail"]["fields"][0])
        dumped = json.dumps(report, ensure_ascii=False)
        self.assertNotIn(secret_value, dumped)
        self.assertNotIn("THIS_IS_A_FAKE_SECRET", dumped)

    def test_cross_source_tolerance_and_mismatch(self):
        _td, root = self._tmp_root()
        # 1) 930955 factsheet PE 与估值快照在 5% 容差内 -> ok；超出 -> warn
        fs_path = root / "data" / "index_930955_factsheet.json"
        fs = load_json(root, "data/index_930955_factsheet.json")
        fs["valuation"]["pe_ttm"] = 9.50
        fs["valuation"]["pb"] = 0.80
        write_json(root, "data/index_930955_factsheet.json", fs)
        ok_report = build_quality_report(root, today="2027-01-01")
        self.assertEqual(
            cross_by_id(ok_report, "valuation_930955_factsheet_vs_snapshot")["status"], "ok"
        )
        fs["valuation"]["pe_ttm"] = 12.0
        write_json(root, "data/index_930955_factsheet.json", fs)
        bad_report = build_quality_report(root, today="2027-01-01")
        bad = cross_by_id(bad_report, "valuation_930955_factsheet_vs_snapshot")
        self.assertEqual(bad["status"], "warn")
        self.assertGreater(bad["diff"]["pe_rel_pct"], 5.0)

        # 2) 同花顺净值快照 eastmoney_latest_nav 与 NAV CSV 最新差异 -> warn
        hn_path = root / "data" / "hithink_nav_snapshot.json"
        hn = load_json(root, "data/hithink_nav_snapshot.json")
        for item in hn["items"]:
            if item["fund_code"] == "512890":
                item["eastmoney_latest_nav"] = 2.60
                break
        write_json(root, "data/hithink_nav_snapshot.json", hn)
        nav_report = build_quality_report(root, today="2027-01-01")
        nav_cross = cross_by_id(nav_report, "nav_hithink_vs_csv_latest")
        self.assertEqual(nav_cross["status"], "warn")
        self.assertIn("512890", json.dumps(nav_cross["diff"], ensure_ascii=False))

        # 3) 同花顺个股估值与指数估值代码重叠：容差内 ok，超出 warn
        hv_path = root / "data" / "hithink_valuation_snapshot.json"
        hv = load_json(root, "data/hithink_valuation_snapshot.json")
        hv["items"][0]["ticker"] = "000922"
        hv["items"][0]["thscode"] = "000922.SH"
        hv["items"][0]["pe_ttm"] = 9.36
        hv["items"][0]["pb_mrq"] = 0.9065
        write_json(root, "data/hithink_valuation_snapshot.json", hv)
        overlap_ok = build_quality_report(root, today="2027-01-01")
        self.assertEqual(cross_by_id(overlap_ok, "valuation_hithink_vs_snapshot")["status"], "ok")
        hv["items"][0]["pe_ttm"] = 20.0
        write_json(root, "data/hithink_valuation_snapshot.json", hv)
        overlap_bad = build_quality_report(root, today="2027-01-01")
        self.assertEqual(cross_by_id(overlap_bad, "valuation_hithink_vs_snapshot")["status"], "warn")

        # 4) 基金池出现元数据/行情都没有的代码 -> 跨源 warn
        pool = load_json(root, "data/fund_pool.json")
        pool["categories"]["红利指数"].append({
            "fund_code": "999999", "code": "999999", "name": "虚构基金", "category": "红利指数",
        })
        write_json(root, "data/fund_pool.json", pool)
        pool_report = build_quality_report(root, today="2027-01-01")
        self.assertEqual(cross_by_id(pool_report, "metadata_vs_pool_codes")["status"], "warn")
        self.assertEqual(cross_by_id(pool_report, "market_vs_pool_coverage")["status"], "warn")

    def test_validator_exception_isolation(self):
        _td, root = self._tmp_root()

        def boom(_data, _spec, _ctx):
            raise RuntimeError("boom-checker")

        with mock.patch.dict(data_quality.VALIDATORS, {"sample_portfolio": boom}):
            report = build_quality_report(root, today="2027-01-01")
        sp_ds = dataset_by_id(report, "sample_portfolio")
        self.assertEqual(sp_ds["status"], "error")
        chk = check_by_id(sp_ds, "validator_error")
        self.assertIsNotNone(chk)
        self.assertEqual(chk["status"], "error")
        self.assertIn("boom-checker", chk["message"])
        # 其他数据集不受影响
        self.assertEqual(dataset_by_id(report, "valuation_snapshot")["status"], "ok")
        self.assertGreaterEqual(len(report["datasets"]), 12)


class HtmlTest(unittest.TestCase):
    def test_html_structure_and_no_external_links(self):
        report = build_quality_report(today="2027-01-01")
        html = render_quality_html(report, standalone=True)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('name="viewport"', html)
        self.assertIn("<svg", html)
        self.assertIn("dq-ring", html)
        self.assertIn("dq-badge", html)
        self.assertIn("data-status=", html)
        for section_id in ("dq-datasets", "dq-freshness", "dq-cross", "dq-alerts",
                           "dq-how-to-read", "dq-actions-guide", "dq-disclaimer"):
            self.assertIn(f'id="{section_id}"', html)
        self.assertIn("<details", html)
        self.assertIn("<table", html)
        self.assertIn("<script>", html)
        # CSS 变量 fallback
        self.assertIn("var(--bg,", html)
        self.assertIn("var(--surface,", html)
        self.assertIn("var(--text,", html)
        self.assertIn("var(--border,", html)
        self.assertIn("var(--accent,", html)
        self.assertIn("@media (max-width:400px)", html)
        # 无外网依赖/外链
        self.assertNotIn("<link", html)
        self.assertNotRegex(html, r"<script[^>]+src=")
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("@import", html)
        self.assertNotIn("url(", html)
        # 非 standalone 片段
        fragment = render_quality_html(report, standalone=False)
        self.assertFalse(fragment.startswith("<!doctype"))
        self.assertNotIn("<html", fragment)
        self.assertIn('class="dq-root"', fragment)
        self.assertIn("<style>", fragment)

    def test_html_escapes_content_and_strips_urls(self):
        report = build_quality_report(today="2027-01-01")
        mutated = copy.deepcopy(report)
        mutated["datasets"][0]["source"] = '<script>alert("x")</script> https://evil.example/x'
        mutated["datasets"][0]["checks"].append({
            "id": "xss", "status": "warn",
            "message": '<img src=x onerror="alert(1)"> http://evil.example/y',
            "detail": {"u": "https://evil.example/z"},
        })
        html = render_quality_html(mutated, standalone=True)
        self.assertNotIn('<script>alert(', html)
        self.assertNotIn('<img src=x', html)
        self.assertIn("&lt;img src=x", html)
        self.assertNotIn("evil.example", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    @unittest.skipUnless(shutil.which("node"), "node 不可用，跳过内联 JS 语法检查")
    def test_inline_js_passes_node_check(self):
        report = build_quality_report(today="2027-01-01")
        html = render_quality_html(report, standalone=True)
        scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
        self.assertGreaterEqual(len(scripts), 1)
        with tempfile.TemporaryDirectory() as tmp:
            js_path = Path(tmp) / "inline.js"
            js_path.write_text("\n".join(scripts), encoding="utf-8")
            proc = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)


class CliTest(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        return subprocess.run(
            [sys.executable, "-m", "fund_portfolio.data_quality", *args],
            cwd=str(REPO_ROOT), capture_output=True, text=True, env=env,
        )

    def test_cli_json_html_write_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_ok_root(tmp)
            # --json，overall=ok，fail-on warn 应返回 0
            proc = self._run("--root", str(root), "--today", "2027-01-01", "--json", "--fail-on", "warn")
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["overall"]["status"], "ok")

            # --html 自包含且无外链
            proc_html = self._run("--root", str(root), "--today", "2027-01-01", "--html")
            self.assertEqual(proc_html.returncode, 0, msg=proc_html.stderr)
            self.assertIn('class="dq-root"', proc_html.stdout)
            self.assertNotIn("https://", proc_html.stdout)

            # --write 默认写到 root/data/data_quality_report.json
            proc_write = self._run("--root", str(root), "--today", "2027-01-01", "--write")
            self.assertEqual(proc_write.returncode, 0, msg=proc_write.stderr)
            out_path = root / "data" / "data_quality_report.json"
            self.assertTrue(out_path.is_file())
            written = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(written["overall"]["status"], "ok")
            self.assertNotIn("data/data_quality_report.json", written["ledger"]["files"])

            # --out 指定输出路径
            custom = root / "custom_report.json"
            proc_out = self._run("--root", str(root), "--today", "2027-01-01", "--out", str(custom))
            self.assertEqual(proc_out.returncode, 0, msg=proc_out.stderr)
            self.assertTrue(custom.is_file())

    def test_cli_fail_on_warn_and_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            # 真实数据在 2027-01-01 有 warn 无 error
            proc_warn = self._run("--root", str(root), "--today", "2027-01-01", "--json", "--fail-on", "warn")
            self.assertEqual(proc_warn.returncode, 1)
            payload = json.loads(proc_warn.stdout)
            self.assertEqual(payload["overall"]["status"], "warn")
            proc_error_ok = self._run("--root", str(root), "--today", "2027-01-01", "--json", "--fail-on", "error")
            self.assertEqual(proc_error_ok.returncode, 0)

            # 制造 error
            (root / "data" / "valuation_snapshot.json").unlink()
            proc_err = self._run("--root", str(root), "--today", "2027-01-01", "--json", "--fail-on", "error")
            self.assertEqual(proc_err.returncode, 1)
            proc_err_warn = self._run("--root", str(root), "--today", "2027-01-01", "--json", "--fail-on", "warn")
            self.assertEqual(proc_err_warn.returncode, 1)

            # 非法日期返回 2
            proc_bad_date = self._run("--root", str(root), "--today", "not-a-date", "--json")
            self.assertEqual(proc_bad_date.returncode, 2)


if __name__ == "__main__":
    unittest.main()
