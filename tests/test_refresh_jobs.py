"""Item 27 测试：定期刷新任务编排 + 每周「该不该动」复盘。

全部离线：注入 fake runner / temp 私有目录 / 显式 now，不访问外网、不写真实 home。
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fund_portfolio import refresh_jobs
from fund_portfolio.refresh_jobs import (
    DISCLAIMER,
    JOB_REGISTRY,
    LockBusyError,
    SingleInstanceLock,
    build_weekly_review,
    list_jobs,
    main as cli_main,
    redact_text,
    render_weekly_review_html,
    resolve_private_dir,
    run_jobs,
    select_job_ids,
)

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
FAKE_KEY = "sk-unit-test-secret-9876543210abcdef"
TZ = dt.timezone(dt.timedelta(hours=8))


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _job_key(cmd: list[str]) -> str:
    joined = " ".join(str(part) for part in cmd)
    if "fetch_valuation.py" in joined:
        return "valuation"
    if "refresh_hithink.py" in joined:
        return "hithink_fund"
    if "fetch_eastmoney.py" in joined:
        return "eastmoney_nav"
    if "fetch_fund_021550.py" in joined:
        return "fund_021550"
    if "update_model_forecasts.py" in joined:
        return "model_forecasts"
    if "fund_portfolio.data_quality" in joined:
        return "quality_report"
    if "build_pages.py" in joined:
        return "build_pages"
    if "git" in joined and "push" in joined:
        return "deploy"
    return joined


class _FakeRunner:
    def __init__(self, handler=None):
        self.calls: list[tuple[list[str], dict]] = []
        self.handler = handler or (lambda key, cmd, kwargs, idx: _Proc(0, "ok", ""))

    def __call__(self, cmd, **kwargs):
        cmd_list = [str(c) for c in cmd]
        self.calls.append((cmd_list, dict(kwargs)))
        key = _job_key(cmd_list)
        idx = len(self.calls)
        return self.handler(key, cmd_list, kwargs, idx)

    def keys(self) -> list[str]:
        return [_job_key(cmd) for cmd, _ in self.calls]


class TestRegistryAndSelection(unittest.TestCase):
    def test_required_jobs_and_groups(self) -> None:
        required = {
            "hithink_fund",
            "valuation",
            "eastmoney_nav",
            "fund_021550",
            "model_forecasts",
            "quality_report",
            "build_pages",
            "deploy",
        }
        self.assertTrue(required.issubset(set(JOB_REGISTRY)))
        quick = select_job_ids(group="quick")
        full = select_job_ids(group="full")
        all_ids = select_job_ids(group="all")
        self.assertIn("valuation", quick)
        self.assertIn("hithink_fund", quick)
        self.assertIn("quality_report", quick)
        self.assertIn("build_pages", quick)
        self.assertNotIn("eastmoney_nav", quick)
        self.assertNotIn("fund_021550", quick)
        self.assertIn("eastmoney_nav", full)
        self.assertIn("fund_021550", full)
        # deploy 为 opt-in，任何默认组都不应包含
        for ids in (quick, full, all_ids):
            self.assertNotIn("deploy", ids)
        self.assertTrue(JOB_REGISTRY["deploy"].opt_in)
        self.assertEqual(
            JOB_REGISTRY["deploy"].env_values, (("FUND_INVESTMENT_ALLOW_DEPLOY", "1"),)
        )
        self.assertTrue(JOB_REGISTRY["hithink_fund"].requires_key)
        self.assertEqual(
            JOB_REGISTRY["hithink_fund"].required_env, ("HITHINK_FINANCE_API_KEY",)
        )
        self.assertEqual(JOB_REGISTRY["quality_report"].module, "fund_portfolio.data_quality")
        self.assertIn("valuation", JOB_REGISTRY["model_forecasts"].deps)
        self.assertIn("build_pages", JOB_REGISTRY["deploy"].deps)

    def test_explicit_job_ids_order_dedupe_and_invalid(self) -> None:
        self.assertEqual(
            select_job_ids(["build_pages", "valuation", "valuation"]),
            ["valuation", "build_pages"],
        )
        self.assertEqual(
            select_job_ids("build_pages,valuation"), ["valuation", "build_pages"]
        )
        with self.assertRaises(ValueError) as ctx:
            select_job_ids(["not_a_job"])
        self.assertIn("not_a_job", str(ctx.exception))
        with self.assertRaises(ValueError):
            select_job_ids("")
        with self.assertRaises(ValueError):
            select_job_ids(group="unknown")

    def test_list_jobs_metadata(self) -> None:
        jobs = {job["id"]: job for job in list_jobs()}
        self.assertTrue(jobs["deploy"]["opt_in"])
        self.assertTrue(jobs["valuation"]["requires_network"])
        self.assertEqual(jobs["hithink_fund"]["groups"], ["quick", "full", "all"])
        self.assertTrue(jobs["build_pages"]["description"])
        self.assertIn("site_dist/index.html", jobs["build_pages"]["outputs"])


class TestRunJobs(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_obj.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.priv = self.tmp / "state"
        self.env = {
            "PATH": os.environ.get("PATH", ""),
            "HITHINK_FINANCE_API_KEY": FAKE_KEY,
        }
        self.now = dt.datetime(2027, 1, 4, 9, 0, tzinfo=TZ)

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def _run(self, job_ids=None, **kwargs):
        params = dict(
            root=self.repo,
            private_dir=self.priv,
            env=self.env,
            now=self.now,
            backoff=0.0,
        )
        params.update(kwargs)
        return run_jobs(job_ids=job_ids, **params)

    def test_dry_run_does_not_execute_or_write(self) -> None:
        runner = _FakeRunner()
        with mock.patch.object(refresh_jobs, "module_available", return_value=False):
            result = run_jobs(
                group="quick",
                dry_run=True,
                root=self.repo,
                private_dir=self.priv,
                env={"PATH": os.environ.get("PATH", "")},
                runner=runner,
                now=self.now,
            )
        self.assertEqual(runner.calls, [])
        self.assertTrue(result["dry_run"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["summary"]["dry_run"], len(select_job_ids(group="quick")))
        self.assertTrue(all(job["status"] == "dry_run" for job in result["jobs"]))
        by_id = {job["id"]: job for job in result["jobs"]}
        self.assertIn("HITHINK_FINANCE_API_KEY", by_id["hithink_fund"]["would_skip"])
        self.assertIn("fund_portfolio.data_quality", by_id["quality_report"]["would_skip"])
        self.assertFalse(self.priv.exists())
        self.assertFalse((self.repo / ".local").exists())

    def test_success_order_logs_status_and_redaction(self) -> None:
        def handler(key, cmd, kwargs, idx):
            if key == "hithink_fund":
                return _Proc(
                    0,
                    f"ok leaked {FAKE_KEY} and token=abc123456789",
                    f"stderr sk-anotherSecret999999",
                )
            return _Proc(0, f"{key} ok", "")

        runner = _FakeRunner(handler)
        with mock.patch.object(refresh_jobs, "module_available", return_value=True):
            result = self._run(group="quick", runner=runner)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual([j["id"] for j in result["jobs"]], select_job_ids(group="quick"))
        self.assertEqual(runner.keys(), select_job_ids(group="quick"))
        self.assertTrue(all(job["status"] == "ok" for job in result["jobs"]))
        self.assertEqual(result["summary"]["ok"], len(result["jobs"]))
        # 锁已释放
        self.assertFalse((self.priv / "refresh.lock").exists())
        # 状态文件与日志存在且私有权限
        status_path = self.priv / "refresh_status.json"
        log_path = Path(result["log_path"])
        self.assertTrue(status_path.exists())
        self.assertTrue(log_path.exists())
        self.assertEqual(status_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(log_path.stat().st_mode & 0o777, 0o600)
        status = json.loads(status_path.read_text(encoding="utf-8"))
        self.assertTrue(status["last_run"]["ok"])
        self.assertEqual(status["last_run"]["exit_code"], 0)
        self.assertEqual(status["jobs"]["valuation"]["status"], "ok")
        self.assertIn("duration_seconds", status["jobs"]["valuation"])
        self.assertIn("started_at", status["jobs"]["valuation"])
        self.assertIn("finished_at", status["jobs"]["valuation"])
        # 任何落盘文件（状态/日志）都不能泄漏假 key 或 token
        all_text = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in self.priv.rglob("*")
            if p.is_file()
        )
        self.assertNotIn(FAKE_KEY, all_text)
        self.assertNotIn("abc123456789", all_text)
        self.assertNotIn("sk-anotherSecret999999", all_text)
        self.assertNotIn(FAKE_KEY, json.dumps(result, ensure_ascii=False))
        self.assertIn("***", all_text)

    def test_failure_isolation_and_dependency_skip(self) -> None:
        def handler(key, cmd, kwargs, idx):
            if key == "valuation":
                return _Proc(2, "", "valuation boom")
            return _Proc(0, "ok", "")

        runner = _FakeRunner(handler)
        result = self._run(
            ["valuation", "hithink_fund", "model_forecasts", "build_pages"],
            runner=runner,
        )
        by_id = {job["id"]: job for job in result["jobs"]}
        self.assertFalse(result["ok"])
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(result["failed_jobs"], ["valuation"])
        self.assertEqual(by_id["valuation"]["status"], "failed")
        self.assertEqual(by_id["valuation"]["exit_code"], 2)
        self.assertEqual(by_id["valuation"]["attempts"], 2)  # retries=1
        self.assertEqual(by_id["hithink_fund"]["status"], "ok")
        self.assertEqual(by_id["model_forecasts"]["status"], "skipped")
        self.assertEqual(by_id["model_forecasts"]["skip_code"], "dependency_failed")
        self.assertIn("valuation", by_id["model_forecasts"]["skip_reason"])
        self.assertEqual(by_id["build_pages"]["status"], "skipped")
        self.assertIn("依赖任务", by_id["build_pages"]["skip_reason"])
        self.assertNotIn("model_forecasts", runner.keys())
        self.assertNotIn("build_pages", runner.keys())

    def test_missing_key_and_missing_module_skip_not_fail(self) -> None:
        runner = _FakeRunner()
        env_no_key = {"PATH": os.environ.get("PATH", "")}
        result = self._run(["hithink_fund", "fund_021550"], runner=runner, env=env_no_key)
        self.assertTrue(result["ok"])
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(runner.calls, [])
        for job in result["jobs"]:
            self.assertEqual(job["status"], "skipped")
            self.assertIn("HITHINK_FINANCE_API_KEY", job["skip_reason"])
            self.assertEqual(job["skip_code"], "missing_env")
        self.assertEqual(result["summary"]["skipped"], 2)
        text = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(FAKE_KEY, text)

        with mock.patch.object(refresh_jobs, "module_available", return_value=False):
            result2 = self._run(["quality_report"], runner=runner)
        self.assertTrue(result2["ok"])
        self.assertEqual(result2["jobs"][0]["status"], "skipped")
        self.assertIn("fund_portfolio.data_quality", result2["jobs"][0]["skip_reason"])

        with mock.patch.object(refresh_jobs, "module_available", return_value=True):
            runner2 = _FakeRunner()
            result3 = self._run(["quality_report"], runner=runner2)
        self.assertEqual(result3["jobs"][0]["status"], "ok")
        self.assertIn("-m", runner2.calls[0][0])
        self.assertIn("fund_portfolio.data_quality", runner2.calls[0][0])
        self.assertIn("--write", runner2.calls[0][0])

    def test_deploy_requires_opt_in_env_and_explicit_job(self) -> None:
        runner = _FakeRunner()
        result = self._run(["deploy"], runner=runner, env={"PATH": "x"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["jobs"][0]["status"], "skipped")
        self.assertEqual(result["jobs"][0]["skip_code"], "opt_in_not_enabled")
        self.assertEqual(runner.calls, [])
        # 缺少 build_pages 依赖文件也不阻塞显式任务（deploy 依赖不在 selected 时忽略）
        result2 = self._run(
            ["deploy"],
            runner=_FakeRunner(),
            env={"PATH": "x", "FUND_INVESTMENT_ALLOW_DEPLOY": "1"},
        )
        self.assertEqual(result2["jobs"][0]["status"], "ok")

    def test_retry_then_success_and_no_retry_and_timeout(self) -> None:
        attempts = {"valuation": 0}

        def flaky(key, cmd, kwargs, idx):
            if key == "valuation":
                attempts["valuation"] += 1
                if attempts["valuation"] == 1:
                    return _Proc(1, "", "temporary error")
            return _Proc(0, "ok", "")

        result = self._run(["valuation"], runner=_FakeRunner(flaky))
        self.assertEqual(result["jobs"][0]["status"], "ok")
        self.assertEqual(result["jobs"][0]["attempts"], 2)
        self.assertTrue(result["ok"])

        attempts["valuation"] = 0
        result_nr = self._run(["valuation"], runner=_FakeRunner(flaky), no_retry=True)
        self.assertEqual(result_nr["jobs"][0]["status"], "failed")
        self.assertEqual(result_nr["jobs"][0]["attempts"], 1)
        self.assertEqual(result_nr["exit_code"], 1)

        seen_timeouts = []

        def timeout_runner(key, cmd, kwargs, idx):
            seen_timeouts.append(kwargs.get("timeout"))
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1), output="partial", stderr="slow")

        result_to = self._run(
            ["valuation"], runner=_FakeRunner(timeout_runner), timeout_override=7.5
        )
        self.assertEqual(result_to["jobs"][0]["status"], "timeout")
        self.assertEqual(result_to["jobs"][0]["attempts"], 2)
        self.assertEqual(result_to["exit_code"], 1)
        self.assertTrue(all(t == 7.5 for t in seen_timeouts))
        self.assertIn("超时", result_to["jobs"][0]["error"])
        self.assertIn("超时", result_to["jobs"][0]["error"] + result_to["jobs"][0]["output_tail"] or "超时")

    def test_runner_start_error_and_retry_backoff_zero(self) -> None:
        def raising(key, cmd, kwargs, idx):
            raise OSError("no such script")

        result = self._run(["valuation"], runner=_FakeRunner(raising))
        self.assertEqual(result["jobs"][0]["status"], "error")
        self.assertEqual(result["jobs"][0]["attempts"], 1)  # OSError 不重试
        self.assertEqual(result["exit_code"], 1)
        self.assertIn("启动失败", result["jobs"][0]["error"])

    def test_cancel_event_and_keyboard_interrupt(self) -> None:
        class _Event:
            def __init__(self, is_set=False):
                self._set = is_set

            def is_set(self):
                return self._set

        runner = _FakeRunner()
        result = self._run(
            ["valuation", "hithink_fund"],
            runner=runner,
            cancel_event=_Event(True),
        )
        self.assertTrue(result["cancelled"])
        self.assertEqual(result["exit_code"], 130)
        self.assertEqual(runner.calls, [])
        self.assertTrue(all(job["status"] == "cancelled" for job in result["jobs"]))

        def interrupt(key, cmd, kwargs, idx):
            raise KeyboardInterrupt()

        result2 = self._run(
            ["valuation", "hithink_fund"], runner=_FakeRunner(interrupt)
        )
        self.assertTrue(result2["cancelled"])
        self.assertEqual(result2["exit_code"], 130)
        self.assertEqual([j["status"] for j in result2["jobs"]], ["cancelled", "cancelled"])
        self.assertFalse((self.priv / "refresh.lock").exists())

    def test_lock_mutual_exclusion_and_stale_recovery(self) -> None:
        self.priv.mkdir(parents=True, exist_ok=True)
        lock_path = self.priv / "refresh.lock"
        now_ts = self.now.timestamp()
        lock_path.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "token": "other-token",
                    "started_at": self.now.isoformat(timespec="seconds"),
                    "started_ts": now_ts,
                }
            ),
            encoding="utf-8",
        )
        runner = _FakeRunner()
        result = self._run(["valuation"], runner=runner)
        self.assertTrue(result["locked"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(runner.calls, [])
        self.assertTrue(lock_path.exists())
        # 占用锁时不覆盖既有状态文件
        self.assertFalse((self.priv / "refresh_status.json").exists())

        # 进程不存在的陈旧锁可回收
        dead_pid = 999999
        while refresh_jobs._pid_alive(dead_pid):
            dead_pid -= 1
        lock_path.write_text(
            json.dumps(
                {
                    "pid": dead_pid,
                    "token": "dead",
                    "started_at": self.now.isoformat(timespec="seconds"),
                    "started_ts": now_ts,
                }
            ),
            encoding="utf-8",
        )
        runner2 = _FakeRunner()
        result2 = self._run(["valuation"], runner=runner2)
        self.assertTrue(result2["ok"], result2)
        self.assertIn("不存在", result2["lock_recovered"] or "")
        self.assertFalse(lock_path.exists())
        self.assertEqual(len(runner2.calls), 1)

        # 超时陈旧锁（即使 pid 仍存活）可回收
        lock_path.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "token": "old",
                    "started_at": "2027-01-04T06:00:00+08:00",
                    "started_ts": now_ts - 7200,
                }
            ),
            encoding="utf-8",
        )
        result3 = self._run(["valuation"], runner=_FakeRunner(), lock_stale_seconds=3600)
        self.assertTrue(result3["ok"], result3)
        self.assertIn("超过阈值", result3["lock_recovered"] or "")
        self.assertFalse(lock_path.exists())

    def test_lock_corrupt_file_recovered(self) -> None:
        self.priv.mkdir(parents=True, exist_ok=True)
        (self.priv / "refresh.lock").write_text("not-json", encoding="utf-8")
        result = self._run(["valuation"], runner=_FakeRunner())
        self.assertTrue(result["ok"])
        self.assertIn("损坏", result["lock_recovered"] or "")

    def test_status_atomic_write_leaves_no_temp_files_and_redacts(self) -> None:
        # 连续两次运行都原子替换状态文件，且不残留临时文件
        runner = _FakeRunner(lambda key, cmd, kw, idx: _Proc(0, "ok", ""))
        self._run(["valuation"], runner=runner)
        status_path = self.priv / "refresh_status.json"
        first = status_path.read_text(encoding="utf-8")
        runner_fail = _FakeRunner(lambda key, cmd, kw, idx: _Proc(3, "", f"failed with {FAKE_KEY}"))
        res = self._run(["valuation"], runner=runner_fail, no_retry=True)
        self.assertEqual(res["exit_code"], 1)
        second = status_path.read_text(encoding="utf-8")
        self.assertNotEqual(first, second)
        payload = json.loads(second)
        self.assertEqual(payload["jobs"]["valuation"]["status"], "failed")
        self.assertNotIn(FAKE_KEY, second)
        self.assertIn("***", second)
        leftovers = [
            p.name
            for p in self.priv.iterdir()
            if p.is_file() and p.name not in {"refresh_status.json"}
        ]
        self.assertEqual(leftovers, [])
        for p in self.priv.rglob("*"):
            if p.is_file() and p.name.startswith(".refresh_status"):
                self.fail(f"残留临时文件: {p}")

    def test_redact_text_patterns(self) -> None:
        text = redact_text(
            f"key={FAKE_KEY} sk-abcdef123456 token=supersecret123 HITHINK_FINANCE_API_KEY=othersecret456",
            env={"HITHINK_FINANCE_API_KEY": FAKE_KEY},
        )
        self.assertNotIn(FAKE_KEY, text)
        self.assertNotIn("sk-abcdef123456", text)
        self.assertNotIn("supersecret123", text)
        self.assertNotIn("othersecret456", text)
        self.assertIn("***", text)
        # 普通短值/路径不被误伤
        self.assertEqual(redact_text("PATH=/usr/bin", env={"PATH": "/usr/bin"}), "PATH=/usr/bin")


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_obj.name)
        self.script = ROOT / "scripts" / "run_refresh_jobs.py"

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def test_cli_list_and_invalid_job_exit_codes(self) -> None:
        env = dict(os.environ)
        proc = subprocess.run(
            [sys.executable, str(self.script), "--list", "--json"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        ids = {job["id"] for job in payload}
        self.assertIn("valuation", ids)
        self.assertIn("deploy", ids)

        proc_bad = subprocess.run(
            [sys.executable, str(self.script), "--jobs", "no_such_job", "--root", str(self.tmp), "--json"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(proc_bad.returncode, 2)
        self.assertIn("no_such_job", proc_bad.stderr)

        proc_dry = subprocess.run(
            [sys.executable, str(self.script), "--dry-run", "--group", "quick", "--root", str(self.tmp), "--json"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(proc_dry.returncode, 0, proc_dry.stderr)
        dry = json.loads(proc_dry.stdout)
        self.assertTrue(dry["dry_run"])
        # dry-run 不创建任何私有状态
        self.assertFalse((self.tmp / ".local").exists())

    def test_cli_main_exit_codes_with_fake_runner(self) -> None:
        env = {"PATH": os.environ.get("PATH", ""), "HITHINK_FINANCE_API_KEY": FAKE_KEY}
        runner_ok = _FakeRunner()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = cli_main(
                ["--jobs", "valuation", "--json", "--root", str(self.tmp), "--state-dir", str(self.tmp / "s1")],
                runner=runner_ok,
                env=env,
            )
        self.assertEqual(rc, 0)
        out = json.loads(buf.getvalue())
        self.assertTrue(out["ok"])
        self.assertEqual(out["jobs"][0]["status"], "ok")

        runner_fail = _FakeRunner(lambda key, cmd, kw, idx: _Proc(5, "", "boom"))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_fail = cli_main(
                ["--jobs", "valuation", "--no-retry", "--json", "--root", str(self.tmp), "--state-dir", str(self.tmp / "s2")],
                runner=runner_fail,
                env=env,
            )
        self.assertEqual(rc_fail, 1)

        # 缺 key -> skipped -> 0
        runner_none = _FakeRunner()
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(io.StringIO()):
            rc_skip = cli_main(
                ["--jobs", "hithink_fund", "--json", "--root", str(self.tmp), "--state-dir", str(self.tmp / "s3")],
                runner=runner_none,
                env={"PATH": os.environ.get("PATH", "")},
            )
        self.assertEqual(rc_skip, 0)
        self.assertEqual(json.loads(buf2.getvalue())["jobs"][0]["status"], "skipped")
        self.assertEqual(runner_none.calls, [])

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            rc_empty = cli_main(["--jobs", ",", "--json", "--root", str(self.tmp)], runner=runner_ok, env=env)
        self.assertEqual(rc_empty, 2)


class TestWeeklyReview(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_obj = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmp_obj.name)
        self.priv = self.tmp / "state"
        self.now = dt.datetime(2027, 1, 4, 9, 0, tzinfo=TZ)
        self.models = [
            {
                "id": "10a",
                "name": "红利+低估成长+美股",
                "target_annual_return": 10,
                "risk_level": "进取",
                "sub_allocation": {"红利指数": 0.5, "债券指数": 0.5},
                "effective_sub_allocation": {"红利指数": 0.5, "债券指数": 0.5},
                "valuation_conditions": [],
            }
        ]
        self.nav = {
            "021550.OF": {"nav": 1.0, "date": "2026-12-31", "source": "test"},
            "511010": {"nav": 100.0, "date": "2026-12-31", "source": "test"},
        }
        self.valuation = {
            "as_of": "2026-12-31",
            "indices": {
                "000015": {"name": "上证红利", "percentile": 0.85, "state": "高估", "status": "ok", "as_of": "2026-12-31"},
                "000922": {"name": "中证红利", "percentile": 0.80, "state": "高估", "status": "ok", "as_of": "2026-12-31"},
                "H30269": {"name": "红利低波", "percentile": 0.75, "state": "高估", "status": "ok", "as_of": "2026-12-31"},
                "399006": {"name": "创业板指", "percentile": 0.12, "state": "低估", "status": "ok", "as_of": "2026-12-31"},
                "000688": {"name": "科创50", "percentile": 0.45, "state": "中性", "status": "ok", "as_of": "2026-12-31"},
                "NDX": {"name": "纳斯达克100", "percentile": 0.50, "state": "中性", "status": "ok", "as_of": "2026-12-31"},
                "SP500": {"name": "标普500", "percentile": 0.52, "state": "中性", "status": "ok", "as_of": "2026-12-31"},
                "930955": {"name": "红利低波100", "percentile": None, "state": "待数据", "status": "pending_data", "as_of": "2026-11-30"},
            },
        }
        self.fresh_refresh = {
            "last_run": {"finished_at": "2027-01-04T08:00:00+08:00", "ok": True, "exit_code": 0},
            "jobs": {"valuation": {"status": "ok"}, "hithink_fund": {"status": "ok"}},
        }

    def tearDown(self) -> None:
        self.tmp_obj.cleanup()

    def _balanced_tx(self):
        return [
            {"date": "2026-12-01", "code": "021550.OF", "amount": 50000, "nav": 1.0, "shares": 50000},
            {"date": "2026-12-01", "code": "511010", "amount": 50000, "nav": 100.0, "shares": 500},
        ]

    def _off_band_tx(self):
        return [
            {"date": "2026-12-01", "code": "021550.OF", "amount": 70000, "nav": 1.0, "shares": 70000},
            {"date": "2026-12-01", "code": "511010", "amount": 30000, "nav": 100.0, "shares": 300},
        ]

    def _write_holdings(self, transactions):
        self.priv.mkdir(parents=True, exist_ok=True)
        path = self.priv / "holdings.json"
        path.write_text(
            json.dumps({"schema_version": 1, "transactions": transactions}, ensure_ascii=False),
            encoding="utf-8",
        )
        return path

    def _review(self, transactions=None, **kwargs):
        if transactions is not None:
            self._write_holdings(transactions)
        params = dict(
            root=self.tmp,
            private_dir=self.priv,
            now=self.now,
            models=self.models,
            nav_catalog=self.nav,
            valuation=self.valuation,
            data_quality={"status": "ok", "as_of": "2027-01-04"},
            refresh_status=self.fresh_refresh,
        )
        params.update(kwargs)
        return build_weekly_review(**params)

    def test_no_holdings_gentle_setup_needed_and_save(self) -> None:
        rev = self._review(None, save_review=True)
        self.assertEqual(rev["week_of"], "2027-W01")
        self.assertEqual(rev["week_start"], "2027-01-04")
        self.assertEqual(rev["next_review_date"], "2027-01-11")
        self.assertEqual(rev["summary"]["action"], "setup_needed")
        self.assertIn("尚未录入持仓", rev["holdings_status"]["message"])
        self.assertIn("尚未录入持仓", rev["summary"]["headline"])
        self.assertTrue(rev["checklist"])
        self.assertTrue(rev["checklist"][0]["text"])
        # 私有 weekly JSON 写入 private_dir，不写仓库/临时 root 下 data
        saved = Path(rev["saved_path"])
        self.assertEqual(saved, self.priv / "weekly" / "2027-W01.json")
        self.assertTrue(saved.exists())
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        payload = json.loads(saved.read_text(encoding="utf-8"))
        self.assertEqual(payload["summary"]["action"], "setup_needed")
        self.assertEqual(payload["disclaimer"], DISCLAIMER)
        self.assertFalse((self.tmp / "data").exists())
        # env_status 必须包含数据质量与最近刷新
        self.assertIn("data_quality", rev["env_status"])
        self.assertIn("last_refresh", rev["env_status"])
        self.assertGreaterEqual(len(rev["valuation_clues"]), 7)
        self.assertIn("chart_data", rev)

    def test_within_band_no_action(self) -> None:
        rev = self._review(self._balanced_tx())
        self.assertEqual(rev["holdings_status"]["status"], "ok")
        self.assertEqual(rev["summary"]["action"], "no_action")
        self.assertIn("不动", rev["summary"]["headline"])
        self.assertTrue(any("带宽" in r for r in rev["summary"]["reasons"]))
        self.assertEqual(rev["trades"], [])
        self.assertTrue(all(d["action"] == "hold" for d in rev["deviations"]))
        self.assertEqual(len(rev["positions"]), 2)
        self.assertTrue(any("下周一" in item["text"] or "无需操作" in item["text"] for item in rev["checklist"]))
        # 无保存请求时不写 weekly 文件
        self.assertFalse((self.priv / "weekly").exists())

    def test_over_band_triggers_rebalance_with_amounts(self) -> None:
        rev = self._review(self._off_band_tx())
        self.assertEqual(rev["summary"]["action"], "rebalance")
        self.assertIn("再平衡", rev["summary"]["headline"])
        self.assertIn("20,000.00", rev["summary"]["headline"])
        self.assertEqual(len(rev["trades"]), 2)
        by_bucket = {t["bucket"]: t for t in rev["trades"]}
        self.assertEqual(by_bucket["红利"]["action"], "sell")
        self.assertAlmostEqual(by_bucket["红利"]["amount"], 20000.0, places=2)
        self.assertEqual(by_bucket["债券"]["action"], "buy")
        self.assertAlmostEqual(by_bucket["债券"]["amount"], 20000.0, places=2)
        self.assertTrue(any("按规则" in item["text"] for item in rev["checklist"]))
        dev_by_bucket = {d["bucket"]: d for d in rev["deviations"]}
        self.assertEqual(dev_by_bucket["红利"]["action"], "sell")
        self.assertEqual(dev_by_bucket["债券"]["action"], "buy")
        self.assertEqual(rev["chart_data"]["deviations"][0]["band_pct"], 1.0)

    def test_stale_val_quality_and_refresh_trigger_review(self) -> None:
        stale_val = {
            "as_of": "2026-11-01",
            "indices": self.valuation["indices"],
        }
        rev_stale = self._review(self._balanced_tx(), valuation=stale_val)
        self.assertEqual(rev_stale["summary"]["action"], "review")
        self.assertIn("刷新", rev_stale["summary"]["headline"])
        self.assertTrue(any("估值快照" in r and "刷新" in r for r in rev_stale["summary"]["reasons"]))
        self.assertTrue(any("run_refresh_jobs" in item["text"] for item in rev_stale["checklist"]))
        self.assertEqual(rev_stale["env_status"]["valuation"]["status"], "stale")
        self.assertEqual(rev_stale["env_status"]["valuation"]["alert"], True)

        rev_dq = self._review(
            self._balanced_tx(),
            data_quality={"status": "warn", "warnings": ["净值日期不一致"]},
        )
        self.assertEqual(rev_dq["summary"]["action"], "review")
        self.assertTrue(any("数据质量告警" in r for r in rev_dq["summary"]["reasons"]))
        self.assertEqual(rev_dq["env_status"]["data_quality"]["status"], "warn")

        stale_refresh = {
            "last_run": {"finished_at": "2026-12-01T08:00:00+08:00", "ok": True},
            "jobs": {"valuation": {"status": "ok"}},
        }
        rev_refresh = self._review(self._balanced_tx(), refresh_status=stale_refresh)
        self.assertEqual(rev_refresh["summary"]["action"], "review")
        self.assertEqual(rev_refresh["env_status"]["last_refresh"]["status"], "warn")
        self.assertTrue(any("最近刷新" in r for r in rev_refresh["summary"]["reasons"]))

        failed_refresh = {
            "last_run": {"finished_at": "2027-01-04T08:00:00+08:00", "ok": False},
            "jobs": {"valuation": {"status": "ok"}, "hithink_fund": {"status": "failed"}},
        }
        rev_failed = self._review(self._balanced_tx(), refresh_status=failed_refresh)
        self.assertEqual(rev_failed["summary"]["action"], "review")
        self.assertTrue(any("hithink_fund" in r for r in rev_failed["summary"]["reasons"]))

    def test_valuation_clues_high_dividend_low_chinext_us_no_mechanical(self) -> None:
        rev = self._review(None)
        clues = {c["code"]: c for c in rev["valuation_clues"]}
        div = clues["000015"]
        self.assertEqual(div["state"], "高估")
        self.assertAlmostEqual(div["percentile"], 0.85)
        self.assertIn("不追高", div["implication"])
        self.assertIn("不因高估机械卖出", div["implication"])
        growth = clues["399006"]
        self.assertEqual(growth["state"], "低估")
        self.assertTrue(growth["triggered"])
        self.assertIn("已触发", growth["implication"])
        kc = clues["000688"]
        self.assertEqual(kc["state"], "中性")
        self.assertFalse(kc["triggered"])
        self.assertIn("未触发", kc["implication"])
        us = clues["NDX"]
        self.assertEqual(us["state"], "中性")
        self.assertIn("不机械触发", us["implication"])
        self.assertFalse(us["triggered"])
        pending = clues["930955"]
        self.assertIsNone(pending["percentile"])
        self.assertEqual(pending["state"], "待数据")
        self.assertIn("不参与条件触发", pending["implication"])

    def test_missing_rebalance_rules_module_fallback_and_external_override(self) -> None:
        # 模块缺失：降级用 evaluate_holdings 粗略偏离
        with mock.patch.object(refresh_jobs, "_resolve_rebalance_rules_fn", return_value=None):
            rev = self._review(self._balanced_tx())
        self.assertEqual(rev["summary"]["action"], "no_action")
        self.assertFalse(rev["rules_engine"]["used"])
        self.assertEqual(rev["rules_engine"]["status"], "unavailable")

        with mock.patch.object(refresh_jobs, "_resolve_rebalance_rules_fn", return_value=None):
            rev_off = self._review(self._off_band_tx())
        self.assertEqual(rev_off["summary"]["action"], "rebalance")
        self.assertEqual(len(rev_off["trades"]), 2)

        # 注入外部规则：action/headline/reasons/trades 生效
        def fake_rules(transactions, *, model_id="10a", evaluation=None):
            self.assertEqual(model_id, "10a")
            self.assertTrue(transactions)
            return {
                "action": "rebalance",
                "headline": "外部规则：按再平衡带宽触发",
                "reasons": ["外部规则说明"],
                "trades": [{"bucket": "红利", "action": "sell", "amount": 1234.5}],
            }

        rev_ext = self._review(self._balanced_tx(), rebalance_rules_fn=fake_rules)
        self.assertEqual(rev_ext["summary"]["action"], "rebalance")
        self.assertIn("外部规则", rev_ext["summary"]["headline"])
        self.assertIn("外部规则说明", rev_ext["summary"]["reasons"])
        self.assertTrue(rev_ext["rules_engine"]["used"])
        self.assertEqual(rev_ext["rules_engine"]["status"], "used")
        self.assertEqual(rev_ext["trades"][0]["amount"], 1234.5)

        # 兼容第一个位置参数为 holdings 的外部函数
        def holdings_rules(holdings, model_id="10a"):
            self.assertIn("transactions", holdings)
            return {"action": "no_action", "headline": "持仓规则：不动", "reasons": ["ok"]}

        rev_h = self._review(self._balanced_tx(), rebalance_rules_fn=holdings_rules)
        self.assertEqual(rev_h["summary"]["action"], "no_action")
        self.assertIn("持仓规则", rev_h["summary"]["headline"])

        # 外部规则抛错：优雅降级，不影响复盘生成
        def broken_rules(*args, **kwargs):
            raise RuntimeError("rules boom")

        rev_broken = self._review(self._off_band_tx(), rebalance_rules_fn=broken_rules)
        self.assertEqual(rev_broken["summary"]["action"], "rebalance")
        self.assertFalse(rev_broken["rules_engine"]["used"])
        self.assertEqual(rev_broken["rules_engine"]["status"], "fallback")
        self.assertIn("RuntimeError", rev_broken["rules_engine"]["error"])

    def test_html_self_contained_svg_no_external_mobile_and_node_check(self) -> None:
        rev = self._review(self._off_band_tx())
        html = render_weekly_review_html(rev)
        for expected in (
            "<!DOCTYPE html>",
            'lang="zh-CN"',
            "viewport",
            'id="weekly-review"',
            'id="weekly-badge"',
            'id="weekly-deviations"',
            'id="weekly-valuation"',
            'id="weekly-checklist"',
            'id="weekly-more-toggle"',
            'id="weekly-more"',
            'id="weekly-disclaimer"',
            "var(--",
            "#f5f7fa",
            "<svg",
            "<script>",
            "不构成投资建议",
            "带宽",
            "再平衡",
            "@media (max-width: 460px)",
            rev["next_review_date"],
        ):
            self.assertIn(expected, html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertIsNone(re.search(r'(?:src|href)\s*=\s*["\']https?://', html))
        self.assertNotIn("<link", html)
        self.assertNotIn("width: 1200px", html)
        frag = render_weekly_review_html(rev, standalone=False)
        self.assertNotIn("<!DOCTYPE", frag)
        self.assertIn('id="weekly-review"', frag)
        # 内联 JS 通过 node --check
        if NODE:
            scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
            self.assertTrue(scripts)
            self.assertTrue(any("window.__WEEKLY_REVIEW__" in s for s in scripts))
            with tempfile.TemporaryDirectory() as td:
                js_path = Path(td) / "weekly.js"
                js_path.write_text("\n".join(scripts), encoding="utf-8")
                proc = subprocess.run(
                    [NODE, "--check", str(js_path)], capture_output=True, text=True, timeout=30
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_html_escapes_untrusted_and_renders_no_holdings(self) -> None:
        rev_no = self._review(None)
        html_no = render_weekly_review_html(rev_no)
        self.assertIn("尚未录入持仓", html_no)
        self.assertIn("先录入持仓", html_no)

        def malicious_rules(*args, **kwargs):
            return {
                "action": "review",
                "headline": '<script>alert("x")</script>',
                "reasons": ["<img src=x onerror=alert(1)>"],
            }

        rev_x = self._review(self._balanced_tx(), rebalance_rules_fn=malicious_rules)
        html_x = render_weekly_review_html(rev_x)
        self.assertNotIn('<script>alert("x")</script>', html_x)
        self.assertNotIn("<img src=x", html_x)
        self.assertIn("&lt;script&gt;", html_x)

    def test_stale_valuation_missing_file_env_alert(self) -> None:
        rev = self._review(self._balanced_tx(), valuation=None)
        # valuation=None 且临时 root 无 data/valuation_snapshot.json -> missing -> 先刷新核对
        self.assertEqual(rev["env_status"]["valuation"]["status"], "missing")
        self.assertEqual(rev["summary"]["action"], "review")

    def test_malformed_holdings_file_returns_review_not_crash(self) -> None:
        self.priv.mkdir(parents=True, exist_ok=True)
        (self.priv / "holdings.json").write_text("{not-json", encoding="utf-8")
        rev = build_weekly_review(
            root=self.tmp,
            private_dir=self.priv,
            now=self.now,
            models=self.models,
            nav_catalog=self.nav,
            valuation=self.valuation,
            data_quality={"status": "ok"},
            refresh_status=self.fresh_refresh,
        )
        self.assertEqual(rev["holdings_status"]["status"], "error")
        self.assertIn("读取失败", rev["holdings_status"]["message"])
        self.assertEqual(rev["summary"]["action"], "review")


if __name__ == "__main__":
    unittest.main()
