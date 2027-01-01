"""定期刷新任务编排（item 27）与每周「该不该动」复盘。

两大部分：

1. ``run_jobs`` / CLI：按注册表顺序执行刷新任务，支持 quick/full/all 组、单任务选择、
   dry-run、超时隔离、有限重试、依赖跳过、取消、单实例锁、私有日志/状态与脱敏。
   不把 git push 放入默认无人值守流程；``deploy`` 是显式 opt-in 且需环境变量保护。
2. ``build_weekly_review`` / ``render_weekly_review_html``：读取仓库公开数据、本机私有
   持仓（只读）、估值快照、数据质量报告与最近刷新状态，给出纪律化的「本周该不该动」
   结论和自包含 HTML（内联 CSS/SVG/JS）。不写仓库，不预测短期，不构成投资建议。

可选依赖（不存在时优雅降级/跳过，不报错）：
- ``fund_portfolio.data_quality``（item 26）：CLI ``python3 -m fund_portfolio.data_quality --write``；
  预期写入 ``data/data_quality_report.json`` 或本机私有目录同名文件，报告建议含
  ``status``/``warnings``/``errors``/``as_of``。
- ``fund_portfolio.rebalance_rules``（item 25）：预期提供
  ``evaluate_rebalance_rules(transactions, *, model_id="10a", models=None, nav_catalog=None,
  valuation=None, min_deviation=0.01, min_amount=100.0, evaluation=None) -> dict``，
  返回至少 ``action`` (``no_action``/``review``/``rebalance``)、``headline``、``reasons``、
  可选 ``trades``。调用失败或缺失时自动回退到 ``holdings.evaluate_holdings`` 的粗略偏离。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import html
import importlib
import importlib.util
import inspect
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable or "python3"

APP_DIR_NAME = "fund-investment"
DEFAULT_STATE_RELATIVE = Path(".local/share") / APP_DIR_NAME
STATE_DIR_ENV = "FUND_INVESTMENT_STATE_DIR"
HOLDINGS_ENV_VAR = "FUND_INVESTMENT_HOLDINGS_FILE"
LOCK_FILENAME = "refresh.lock"
STATUS_FILENAME = "refresh_status.json"
LOGS_DIRNAME = "logs"
WEEKLY_DIRNAME = "weekly"

DEFAULT_LOCK_STALE_SECONDS = 3600.0
DEFAULT_STALE_DAYS = 14.0
DEFAULT_REFRESH_STALE_DAYS = 10.0
DEFAULT_MIN_DEVIATION = 0.01
DEFAULT_MIN_AMOUNT = 100.0
DEFAULT_MODEL_ID = "10a"

DISCLAIMER = (
    "本复盘仅基于本机私有持仓、仓库公开数据与固定纪律规则做提示，不预测短期涨跌、"
    "不承诺收益，不构成投资建议；所有决策与风险由本人承担。"
)

SECRET_ENV_TOKENS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "AUTH")
_SECRET_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9_\-]{6,}"), "sk-***"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"), r"\1***"),
    (
        re.compile(
            r"(?i)((?:api[_-]?key|token|secret|password|passwd|authorization|x-api-key)"
            r"\s*[=:]\s*)([\"']?)([A-Za-z0-9._\-+/=]{6,})\2"
        ),
        r"\1\2***\2",
    ),
)

_FAILED_STATUSES = {"failed", "timeout", "error"}
_BLOCKING_DEP_STATUSES = {"failed", "timeout", "error", "cancelled"}


# ---------------------------------------------------------------------------
# 通用工具：时间、脱敏、原子写、私有目录
# ---------------------------------------------------------------------------


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def redact_text(
    text: Any,
    *,
    env: Mapping[str, str] | None = None,
    secrets: Sequence[str] | None = None,
) -> str:
    """脱敏疑似密钥/token；同时替换已知密钥环境变量的值。"""
    value = _to_text(text)
    environ = os.environ if env is None else env
    candidates: set[str] = set()
    for item in secrets or ():
        if item and len(str(item)) >= 6:
            candidates.add(str(item))
    for name, raw in environ.items():
        if not isinstance(raw, str) or len(raw.strip()) < 6:
            continue
        upper = str(name).upper()
        if any(tok in upper for tok in SECRET_ENV_TOKENS):
            candidates.add(raw)
            stripped = raw.strip()
            if stripped:
                candidates.add(stripped)
    for secret in sorted(candidates, key=len, reverse=True):
        value = value.replace(secret, "***")
    for pattern, replacement in _SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def _redact_command(
    command: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    secrets: Sequence[str] | None = None,
) -> list[str]:
    return [redact_text(part, env=env, secrets=secrets) for part in command]


def _coerce_aware_datetime(value: Any) -> _dt.datetime:
    if isinstance(value, _dt.datetime):
        result = value
    elif isinstance(value, _dt.date):
        result = _dt.datetime.combine(value, _dt.time.min)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError("时间字符串为空")
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            result = _dt.datetime.fromisoformat(text)
        except ValueError:
            result = _dt.datetime.combine(_dt.date.fromisoformat(text[:10]), _dt.time.min)
    elif isinstance(value, (int, float)):
        result = _dt.datetime.fromtimestamp(float(value))
    else:
        raise ValueError(f"无法解析时间: {value!r}")
    if result.tzinfo is None:
        result = result.astimezone()
    return result


def _resolve_now(now: Any) -> Callable[[], _dt.datetime]:
    if callable(now):
        return lambda: _coerce_aware_datetime(now())
    if now is not None:
        fixed = _coerce_aware_datetime(now)
        return lambda: fixed
    return lambda: _dt.datetime.now().astimezone()


def _parse_datetime_if_possible(value: Any) -> _dt.datetime | None:
    if value in (None, ""):
        return None
    try:
        return _coerce_aware_datetime(value)
    except (ValueError, TypeError, OverflowError):
        return None


def _age_days(value: Any, now: _dt.datetime) -> float | None:
    parsed = _parse_datetime_if_possible(value)
    if parsed is None:
        return None
    if isinstance(value, str) and len(value.strip()) <= 10:
        # 纯日期按当天 00:00 计算；与 now 比较时保留日期差
        pass
    return max(0.0, (now - parsed).total_seconds() / 86400.0)


def _atomic_write_text(path: Path, text: str, *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        try:
            os.chmod(tmp_name, mode)
        except OSError:
            pass
        os.replace(tmp_name, path)
        try:
            os.chmod(path, mode)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _ensure_private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def resolve_private_dir(
    private_dir: str | Path | None = None,
    *,
    root: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """解析本机私有状态目录。

    优先级：显式 ``private_dir`` > 环境变量 ``FUND_INVESTMENT_STATE_DIR`` >
    显式传入 ``root`` 时落在 ``<root>/.local/share/fund-investment``（测试隔离，不写真实 home）>
    默认 ``~/.local/share/fund-investment``。
    """
    environ = os.environ if env is None else env
    if private_dir is not None:
        return Path(private_dir).expanduser()
    env_value = str(environ.get(STATE_DIR_ENV) or "").strip()
    if env_value:
        return Path(env_value).expanduser()
    if root is not None:
        return Path(root).expanduser().resolve() / DEFAULT_STATE_RELATIVE
    return Path.home() / DEFAULT_STATE_RELATIVE


# ---------------------------------------------------------------------------
# 任务注册表
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class JobSpec:
    id: str
    description: str
    command: tuple[str, ...]
    timeout: float = 120.0
    retries: int = 1
    deps: tuple[str, ...] = ()
    groups: tuple[str, ...] = ("quick", "full", "all")
    requires_network: bool = False
    requires_key: bool = False
    required_env: tuple[str, ...] = ()
    env_values: tuple[tuple[str, str], ...] = ()
    outputs: tuple[str, ...] = ()
    module: str | None = None
    opt_in: bool = False
    retry_backoff: float = 0.5
    note: str = ""

    def to_dict(self, *, env: Mapping[str, str] | None = None) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "command": _redact_command(self.command, env=env),
            "timeout": self.timeout,
            "retries": self.retries,
            "deps": list(self.deps),
            "groups": list(self.groups),
            "requires_network": self.requires_network,
            "requires_key": self.requires_key,
            "required_env": list(self.required_env),
            "env_values": [{"name": n, "value": v} for n, v in self.env_values],
            "outputs": list(self.outputs),
            "module": self.module,
            "opt_in": self.opt_in,
            "retry_backoff": self.retry_backoff,
            "note": self.note,
        }


JOB_REGISTRY: dict[str, JobSpec] = {
    "valuation": JobSpec(
        id="valuation",
        description="蛋卷公开指数估值快照（PE/PB/历史分位）→ data/valuation_snapshot.json",
        command=(PYTHON, "scripts/fetch_valuation.py"),
        timeout=90.0,
        retries=1,
        groups=("quick", "full", "all"),
        requires_network=True,
        outputs=("data/valuation_snapshot.json",),
        retry_backoff=0.5,
        note="公开 HTTP API；失败时脚本自身会写 pending_data，不编造估值。",
    ),
    "hithink_fund": JobSpec(
        id="hithink_fund",
        description="同花顺 MCP fund 端点：19 只 ETF 行情与最新净值快照",
        command=(PYTHON, "scripts/refresh_hithink.py", "--provider", "hithink-fund", "--json"),
        timeout=120.0,
        retries=1,
        groups=("quick", "full", "all"),
        requires_network=True,
        requires_key=True,
        required_env=("HITHINK_FINANCE_API_KEY",),
        outputs=("data/hithink_market_snapshot.json", "data/hithink_nav_snapshot.json"),
        retry_backoff=1.0,
        note="缺少 HITHINK_FINANCE_API_KEY 时明确 skipped；key 绝不写入日志/状态/仓库。",
    ),
    "eastmoney_nav": JobSpec(
        id="eastmoney_nav",
        description="天天基金（东方财富）指数基金历史复权净值/元数据（较慢重任务）",
        command=(PYTHON, "scripts/fetch_eastmoney.py"),
        timeout=900.0,
        retries=1,
        groups=("full", "all"),
        requires_network=True,
        outputs=(
            "data/fund_universe_nav.csv",
            "data/fund_metadata.csv",
            "data/fetch_report.json",
        ),
        retry_backoff=2.0,
        note="默认不放入 quick 组；多基金并发抓取，耗时可达数分钟。",
    ),
    "fund_021550": JobSpec(
        id="fund_021550",
        description="021550.OF 真实资料/净值/分红/对比数据（同花顺 MCP + 天天基金 F10 校验）",
        command=(PYTHON, "scripts/fetch_fund_021550.py"),
        timeout=240.0,
        retries=1,
        groups=("full", "all"),
        requires_network=True,
        requires_key=True,
        required_env=("HITHINK_FINANCE_API_KEY",),
        outputs=(
            "data/fund_021550_nav.csv",
            "data/fund_021550_profile.json",
            "data/fund_021550_comparison.json",
        ),
        retry_backoff=1.0,
        note="需要本机 HITHINK_FINANCE_API_KEY；缺 key 时 skipped。",
    ),
    "model_forecasts": JobSpec(
        id="model_forecasts",
        description="同步 5 套模型当前前瞻预测与 10 年真实回测字段 → data/model_portfolios.json",
        command=(PYTHON, "scripts/update_model_forecasts.py"),
        timeout=240.0,
        retries=0,
        deps=("valuation",),
        groups=("quick", "full", "all"),
        outputs=("data/model_portfolios.json",),
        note="依赖 valuation；失败时不覆盖旧模型库（脚本先校验后写）。",
    ),
    "quality_report": JobSpec(
        id="quality_report",
        description="数据质量报告（可选，依赖 item 26 的 fund_portfolio.data_quality）",
        command=(PYTHON, "-m", "fund_portfolio.data_quality", "--write"),
        timeout=120.0,
        retries=0,
        groups=("quick", "full", "all"),
        module="fund_portfolio.data_quality",
        outputs=("data/data_quality_report.json",),
        note="模块不存在时自动 skipped，不视为失败。",
    ),
    "build_pages": JobSpec(
        id="build_pages",
        description="构建 GitHub Pages 静态站点到 site_dist（默认只构建，不推送）",
        command=(PYTHON, "scripts/build_pages.py", "--out", "site_dist"),
        timeout=180.0,
        retries=0,
        deps=("valuation", "model_forecasts"),
        groups=("quick", "full", "all"),
        outputs=("site_dist/index.html",),
        note="只生成本地 site_dist；不修改 git 历史，不 push。",
    ),
    "deploy": JobSpec(
        id="deploy",
        description="[opt-in] 将本地 gh-pages 分支推送到 origin（高风险，默认不运行）",
        command=("git", "push", "origin", "gh-pages"),
        timeout=120.0,
        retries=0,
        deps=("build_pages",),
        groups=("all",),
        requires_network=True,
        env_values=(("FUND_INVESTMENT_ALLOW_DEPLOY", "1"),),
        opt_in=True,
        note=(
            "仅在显式 --jobs deploy 且设置 FUND_INVESTMENT_ALLOW_DEPLOY=1 时执行；"
            "默认无人值守流程只构建不推送。执行前请确认本地 gh-pages/site_dist 内容与远端分支状态。"
        ),
    ),
}

# 兼容别名
JOBS = JOB_REGISTRY
JOB_ORDER: tuple[str, ...] = tuple(JOB_REGISTRY.keys())
GROUP_CHOICES: tuple[str, ...] = ("quick", "full", "all")


def list_jobs(*, env: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    return [spec.to_dict(env=env) for spec in JOB_REGISTRY.values()]


def select_job_ids(
    job_ids: Sequence[str] | str | None = None,
    *,
    group: str = "quick",
) -> list[str]:
    """校验并选择任务 id；显式 job_ids 保持注册表顺序并去重。"""
    if job_ids is not None:
        if isinstance(job_ids, str):
            raw_items = [part.strip() for part in job_ids.split(",")]
        else:
            raw_items = []
            for item in job_ids:
                raw_items.extend(str(item).split(","))
        requested = [item.strip() for item in raw_items if item.strip()]
        if not requested:
            raise ValueError("job_ids 不能为空")
        unknown = [item for item in requested if item not in JOB_REGISTRY]
        if unknown:
            raise ValueError(
                f"未知任务 id: {', '.join(unknown)}；可选: {', '.join(JOB_REGISTRY)}"
            )
        wanted = set(requested)
        return [jid for jid in JOB_REGISTRY if jid in wanted]
    if group not in GROUP_CHOICES:
        raise ValueError(f"未知任务组: {group}；可选: {', '.join(GROUP_CHOICES)}")
    return [
        jid
        for jid, spec in JOB_REGISTRY.items()
        if not spec.opt_in and group in spec.groups
    ]


def module_available(name: str) -> bool:
    """检查可选模块是否存在（不执行模块导入副作用）。"""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


# ---------------------------------------------------------------------------
# 单实例锁
# ---------------------------------------------------------------------------


class LockBusyError(RuntimeError):
    """已有另一个刷新任务持有锁。"""

    def __init__(self, message: str, info: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.info = dict(info or {})


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class SingleInstanceLock:
    """基于 O_CREAT|O_EXCL 的私有目录单实例锁，支持陈旧锁回收。"""

    def __init__(
        self,
        path: str | Path,
        *,
        stale_seconds: float = DEFAULT_LOCK_STALE_SECONDS,
        now_fn: Callable[[], _dt.datetime] | None = None,
    ):
        self.path = Path(path)
        self.stale_seconds = float(stale_seconds)
        self.now_fn = now_fn or (lambda: _dt.datetime.now().astimezone())
        self.token = ""
        self.recovered_reason: str | None = None
        self.holder: dict[str, Any] | None = None

    def _read_info(self) -> dict[str, Any] | None:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def _is_stale(self, info: Mapping[str, Any] | None, now: _dt.datetime) -> tuple[bool, str]:
        if info is None:
            return True, "锁文件损坏或无法解析"
        pid_raw = info.get("pid")
        try:
            pid = int(pid_raw)
        except (TypeError, ValueError):
            pid = -1
        if pid > 0 and not _pid_alive(pid):
            return True, f"原进程 {pid} 已不存在"
        started_at = info.get("started_ts")
        started_dt: _dt.datetime | None = None
        if isinstance(started_at, (int, float)):
            started_dt = _dt.datetime.fromtimestamp(float(started_at)).astimezone()
        elif started_at:
            started_dt = _parse_datetime_if_possible(started_at)
        if started_dt is None:
            started_dt = _parse_datetime_if_possible(info.get("started_at"))
        if started_dt is not None:
            age = (now - started_dt).total_seconds()
            if age > self.stale_seconds:
                return True, f"锁已持有 {age:.0f}s，超过阈值 {self.stale_seconds:g}s"
        if started_dt is None and pid <= 0:
            return True, "锁信息不完整"
        return False, ""

    def _write_lock(self, now: _dt.datetime) -> None:
        self.token = uuid.uuid4().hex
        payload = {
            "pid": os.getpid(),
            "token": self.token,
            "host": socket.gethostname(),
            "started_at": now.isoformat(timespec="seconds"),
            "started_ts": now.timestamp(),
            "app": APP_DIR_NAME,
        }
        _ensure_private_dir(self.path.parent)
        fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
                handle.write("\n")
        except Exception:
            try:
                self.path.unlink()
            except OSError:
                pass
            raise

    def acquire(self) -> "SingleInstanceLock":
        _ensure_private_dir(self.path.parent)
        now = self.now_fn()
        for attempt in range(2):
            try:
                self._write_lock(now)
                return self
            except FileExistsError:
                info = self._read_info()
                stale, reason = self._is_stale(info, now)
                if stale and attempt == 0:
                    self.recovered_reason = reason
                    try:
                        self.path.unlink()
                    except FileNotFoundError:
                        pass
                    continue
                self.holder = info
                holder_pid = info.get("pid") if info else "?"
                started = info.get("started_at") if info else "?"
                raise LockBusyError(
                    f"另一个刷新任务正在运行（pid={holder_pid}, started_at={started}）：{self.path}",
                    info,
                )
        raise LockBusyError(f"无法获取刷新锁：{self.path}")

    def release(self) -> None:
        if not self.token:
            return
        info = self._read_info()
        try:
            if info is None or info.get("token") == self.token:
                self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
        self.token = ""

    def __enter__(self) -> "SingleInstanceLock":
        return self.acquire()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


# ---------------------------------------------------------------------------
# 日志/状态与任务执行
# ---------------------------------------------------------------------------


def _append_log(
    log_path: Path,
    lines: Sequence[str],
    *,
    now_fn: Callable[[], _dt.datetime],
    env: Mapping[str, str] | None = None,
    secrets: Sequence[str] | None = None,
) -> None:
    _ensure_private_dir(log_path.parent)
    stamp = now_fn().isoformat(timespec="seconds")
    body = "".join(
        f"[{stamp}] {redact_text(line, env=env, secrets=secrets)}\n" for line in lines
    )
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(body)
    try:
        os.chmod(log_path, 0o600)
    except OSError:
        pass


def _check_skip(
    spec: JobSpec,
    *,
    environ: Mapping[str, str],
) -> tuple[str | None, str | None]:
    if spec.module and not module_available(spec.module):
        return (
            f"可选模块 {spec.module} 尚未提供（合入后自动启用），已跳过",
            "module_missing",
        )
    for name in spec.required_env:
        if not str(environ.get(name) or "").strip():
            suffix = "（需要本机密钥的刷新任务已跳过，不视为失败）" if spec.requires_key else ""
            return f"缺少环境变量 {name}（本机配置，不写入仓库/日志）{suffix}", "missing_env"
    for name, expected in spec.env_values:
        if str(environ.get(name) or "").strip() != expected:
            return f"未设置 {name}={expected}（opt-in 保护），已跳过", "opt_in_not_enabled"
    return None, None


def _result_entry(
    spec: JobSpec,
    *,
    status: str,
    started_at: str | None,
    finished_at: str | None,
    duration_seconds: float,
    exit_code: int | None = None,
    attempts: int = 0,
    error: str = "",
    skip_reason: str = "",
    skip_code: str = "",
    command: Sequence[str] | None = None,
    output_tail: str = "",
    would_skip: str = "",
) -> dict[str, Any]:
    return {
        "id": spec.id,
        "description": spec.description,
        "command": list(command or spec.command),
        "status": status,
        "exit_code": exit_code,
        "attempts": attempts,
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_seconds": round(max(0.0, duration_seconds), 4),
        "error": error,
        "skip_reason": skip_reason,
        "skip_code": skip_code,
        "would_skip": would_skip,
        "output_tail": output_tail,
        "deps": list(spec.deps),
        "outputs": list(spec.outputs),
        "requires_network": spec.requires_network,
        "requires_key": spec.requires_key,
        "opt_in": spec.opt_in,
        "timeout": spec.timeout,
        "retries": spec.retries,
    }


def _summarize_results(results: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    summary = {
        "total": len(results),
        "ok": 0,
        "failed": 0,
        "timeout": 0,
        "error": 0,
        "skipped": 0,
        "cancelled": 0,
        "dry_run": 0,
    }
    for item in results:
        status = str(item.get("status") or "")
        if status in summary:
            summary[status] += 1
        elif status in ("failed", "timeout", "error"):
            summary["failed"] += 1
    return summary


def _tail_text(stdout: Any, stderr: Any, *, limit: int = 600) -> str:
    parts = []
    out = _to_text(stdout).strip()
    err = _to_text(stderr).strip()
    if out:
        parts.append(out)
    if err:
        parts.append(err)
    combined = "\n".join(parts)
    if len(combined) > limit:
        return combined[-limit:]
    return combined


def _status_payload(
    *,
    results: Sequence[Mapping[str, Any]],
    summary: Mapping[str, Any],
    started_at: str,
    finished_at: str,
    duration_seconds: float,
    group: str,
    selected: Sequence[str],
    ok: bool,
    exit_code: int,
    cancelled: bool,
    lock_recovered: str | None,
) -> dict[str, Any]:
    jobs_map: dict[str, Any] = {}
    jobs_detail: list[dict[str, Any]] = []
    for item in results:
        jid = str(item.get("id"))
        compact = {
            "status": item.get("status"),
            "exit_code": item.get("exit_code"),
            "attempts": item.get("attempts"),
            "started_at": item.get("started_at"),
            "finished_at": item.get("finished_at"),
            "duration_seconds": item.get("duration_seconds"),
            "error": item.get("error") or "",
            "skip_reason": item.get("skip_reason") or "",
            "output_tail": item.get("output_tail") or "",
        }
        jobs_map[jid] = compact
        jobs_detail.append({"id": jid, **compact})
    failed_jobs = [
        str(item.get("id"))
        for item in results
        if str(item.get("status")) in _FAILED_STATUSES
    ]
    return {
        "schema_version": 1,
        "updated_at": finished_at,
        "last_run": {
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_seconds": round(max(0.0, duration_seconds), 4),
            "group": group,
            "job_ids": list(selected),
            "ok": ok,
            "exit_code": exit_code,
            "cancelled": cancelled,
            "lock_recovered": lock_recovered,
            "summary": dict(summary),
            "failed_jobs": failed_jobs,
            "jobs": jobs_detail,
        },
        "jobs": jobs_map,
    }


def run_jobs(
    job_ids: Sequence[str] | str | None = None,
    *,
    group: str = "quick",
    dry_run: bool = False,
    timeout_override: float | None = None,
    root: str | Path | None = None,
    runner: Callable[..., Any] = subprocess.run,
    now: Any = None,
    env: Mapping[str, str] | None = None,
    private_dir: str | Path | None = None,
    no_retry: bool = False,
    backoff: float | None = None,
    lock_stale_seconds: float = DEFAULT_LOCK_STALE_SECONDS,
    cancel_event: Any = None,
    secrets: Sequence[str] | None = None,
) -> dict[str, Any]:
    """顺序执行刷新任务并返回结构化结果（不自动联网；由 runner 决定实际执行）。"""
    environ: Mapping[str, str] = os.environ if env is None else env
    now_fn = _resolve_now(now)
    repo_root = Path(root).expanduser().resolve() if root is not None else ROOT
    state_dir = resolve_private_dir(private_dir, root=root, env=environ)
    log_path = state_dir / LOGS_DIRNAME / f"refresh-{now_fn().strftime('%Y%m%d')}.log"
    status_path = state_dir / STATUS_FILENAME
    lock_path = state_dir / LOCK_FILENAME
    selected = select_job_ids(job_ids, group=group)

    started_dt = now_fn()
    started_at = started_dt.isoformat(timespec="seconds")

    if dry_run:
        results: list[dict[str, Any]] = []
        for jid in selected:
            spec = JOB_REGISTRY[jid]
            reason, _code = _check_skip(spec, environ=environ)
            results.append(
                _result_entry(
                    spec,
                    status="dry_run",
                    started_at=None,
                    finished_at=None,
                    duration_seconds=0.0,
                    command=_redact_command(spec.command, env=environ, secrets=secrets),
                    would_skip=reason or "",
                )
            )
        summary = _summarize_results(results)
        finished_dt = now_fn()
        return {
            "ok": True,
            "dry_run": True,
            "locked": False,
            "group": group if job_ids is None else None,
            "job_ids": selected,
            "root": str(repo_root),
            "private_dir": str(state_dir),
            "lock_path": str(lock_path),
            "log_path": str(log_path),
            "status_path": str(status_path),
            "started_at": started_at,
            "finished_at": finished_dt.isoformat(timespec="seconds"),
            "duration_seconds": round(max(0.0, (finished_dt - started_dt).total_seconds()), 4),
            "summary": summary,
            "failed_jobs": [],
            "skipped_jobs": [],
            "jobs": results,
            "exit_code": 0,
            "cancelled": False,
            "lock_recovered": None,
        }

    lock = SingleInstanceLock(lock_path, stale_seconds=lock_stale_seconds, now_fn=now_fn)
    try:
        lock.acquire()
    except LockBusyError as exc:
        finished_dt = now_fn()
        reason = redact_text(f"已有刷新任务占用锁：{exc}", env=environ, secrets=secrets)
        return {
            "ok": False,
            "dry_run": False,
            "locked": True,
            "lock_holder": lock.holder,
            "group": group if job_ids is None else None,
            "job_ids": selected,
            "root": str(repo_root),
            "private_dir": str(state_dir),
            "lock_path": str(lock_path),
            "log_path": str(log_path),
            "status_path": str(status_path),
            "started_at": started_at,
            "finished_at": finished_dt.isoformat(timespec="seconds"),
            "duration_seconds": round(max(0.0, (finished_dt - started_dt).total_seconds()), 4),
            "summary": {"total": 0, "ok": 0, "failed": 0, "timeout": 0, "error": 0,
                        "skipped": 0, "cancelled": 0, "dry_run": 0},
            "failed_jobs": [],
            "skipped_jobs": [],
            "jobs": [],
            "error": reason,
            "exit_code": 1,
            "cancelled": False,
            "lock_recovered": None,
        }

    results = []
    results_by_id: dict[str, dict[str, Any]] = {}
    cancelled = False
    interruption = False
    try:
        _append_log(
            log_path,
            [
                f"=== 刷新任务开始：{','.join(selected)} (group={group if job_ids is None else 'explicit'}) ===",
                f"root={repo_root} private_dir={state_dir}",
            ]
            + ([f"回收陈旧锁：{lock.recovered_reason}"] if lock.recovered_reason else []),
            now_fn=now_fn,
            env=environ,
            secrets=secrets,
        )
        for jid in selected:
            spec = JOB_REGISTRY[jid]
            if interruption or (cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)()):
                cancelled = True
                results.append(
                    _result_entry(
                        spec,
                        status="cancelled",
                        started_at=None,
                        finished_at=None,
                        duration_seconds=0.0,
                        error="任务已取消/中断",
                        skip_reason="任务已取消/中断",
                        command=_redact_command(spec.command, env=environ, secrets=secrets),
                    )
                )
                continue

            skip_reason = ""
            skip_code = ""
            # 依赖失败/超时/取消时跳过并说明；依赖 skipped（如缺 key）不阻塞后续
            for dep in spec.deps:
                if dep not in selected:
                    continue
                dep_result = results_by_id.get(dep)
                if dep_result and str(dep_result.get("status")) in _BLOCKING_DEP_STATUSES:
                    skip_reason = (
                        f"依赖任务 {dep} 未成功（status={dep_result.get('status')}），已跳过"
                    )
                    skip_code = "dependency_failed"
                    break
            if not skip_reason:
                skip_reason, skip_code = _check_skip(spec, environ=environ) or ("", "")
            if skip_reason:
                finished_job = now_fn()
                entry = _result_entry(
                    spec,
                    status="skipped",
                    started_at=finished_job.isoformat(timespec="seconds"),
                    finished_at=finished_job.isoformat(timespec="seconds"),
                    duration_seconds=0.0,
                    skip_reason=skip_reason,
                    skip_code=skip_code,
                    command=_redact_command(spec.command, env=environ, secrets=secrets),
                )
                results.append(entry)
                results_by_id[jid] = entry
                _append_log(
                    log_path,
                    [f"[skip] {jid}: {skip_reason}"],
                    now_fn=now_fn,
                    env=environ,
                    secrets=secrets,
                )
                continue

            command_redacted = _redact_command(spec.command, env=environ, secrets=secrets)
            timeout = (
                float(timeout_override)
                if timeout_override is not None and float(timeout_override) > 0
                else float(spec.timeout)
            )
            max_attempts = 1 if no_retry or spec.retries <= 0 else int(spec.retries) + 1
            job_started = now_fn()
            attempts = 0
            status = "failed"
            exit_code: int | None = None
            error = ""
            output_tail = ""
            last_wait = 0.0

            for attempt in range(1, max_attempts + 1):
                if interruption or (
                    cancel_event is not None
                    and getattr(cancel_event, "is_set", lambda: False)()
                ):
                    cancelled = True
                    status = "cancelled"
                    error = "任务已取消/中断"
                    break
                attempts = attempt
                _append_log(
                    log_path,
                    [
                        f"[start] {jid} attempt {attempt}/{max_attempts} timeout={timeout:g}s cmd={' '.join(command_redacted)}"
                    ],
                    now_fn=now_fn,
                    env=environ,
                    secrets=secrets,
                )
                try:
                    proc = runner(
                        list(spec.command),
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                        cwd=str(repo_root),
                        env=dict(environ),
                    )
                except subprocess.TimeoutExpired as exc:
                    stdout = _to_text(getattr(exc, "stdout", ""))
                    stderr = _to_text(getattr(exc, "stderr", ""))
                    raw_tail = _tail_text(stdout, stderr)
                    output_tail = redact_text(raw_tail, env=environ, secrets=secrets)
                    status = "timeout"
                    exit_code = None
                    error = f"超时（>{timeout:g}s）"
                    if output_tail:
                        error += f": {output_tail[:200]}"
                    _append_log(
                        log_path,
                        [
                            f"[timeout] {jid} attempt {attempt}/{max_attempts}: {error}",
                            f"--- {jid} stdout/stderr ---\n{stdout}\n{stderr}--- end ---",
                        ],
                        now_fn=now_fn,
                        env=environ,
                        secrets=secrets,
                    )
                except KeyboardInterrupt:
                    interruption = True
                    cancelled = True
                    status = "cancelled"
                    exit_code = None
                    error = "收到中断信号，任务已取消"
                    _append_log(
                        log_path,
                        [f"[cancel] {jid}: {error}"],
                        now_fn=now_fn,
                        env=environ,
                        secrets=secrets,
                    )
                    break
                except OSError as exc:
                    status = "error"
                    exit_code = None
                    error = redact_text(f"启动失败: {type(exc).__name__}: {exc}", env=environ, secrets=secrets)
                    output_tail = ""
                    _append_log(
                        log_path,
                        [f"[error] {jid} attempt {attempt}/{max_attempts}: {error}"],
                        now_fn=now_fn,
                        env=environ,
                        secrets=secrets,
                    )
                    break
                except Exception as exc:  # noqa: BLE001
                    status = "error"
                    exit_code = None
                    error = redact_text(
                        f"运行异常: {type(exc).__name__}: {exc}", env=environ, secrets=secrets
                    )
                    output_tail = ""
                    _append_log(
                        log_path,
                        [f"[error] {jid} attempt {attempt}/{max_attempts}: {error}"],
                        now_fn=now_fn,
                        env=environ,
                        secrets=secrets,
                    )
                    break
                else:
                    returncode = getattr(proc, "returncode", None)
                    stdout = _to_text(getattr(proc, "stdout", ""))
                    stderr = _to_text(getattr(proc, "stderr", ""))
                    output_tail = redact_text(_tail_text(stdout, stderr), env=environ, secrets=secrets)
                    _append_log(
                        log_path,
                        [
                            f"[output] {jid} attempt {attempt}/{max_attempts} rc={returncode}",
                            f"--- {jid} stdout/stderr ---\n{stdout}\n{stderr}--- end ---",
                        ],
                        now_fn=now_fn,
                        env=environ,
                        secrets=secrets,
                    )
                    if returncode == 0:
                        status = "ok"
                        exit_code = 0
                        error = ""
                        break
                    status = "failed"
                    try:
                        exit_code = int(returncode) if returncode is not None else 1
                    except (TypeError, ValueError):
                        exit_code = 1
                    error = f"退出码 {exit_code}"
                    if output_tail:
                        error += f": {output_tail[:200]}"
                if attempt < max_attempts:
                    wait = spec.retry_backoff if backoff is None else backoff
                    wait = max(0.0, min(float(wait), 5.0))
                    last_wait = wait
                    if wait > 0:
                        time.sleep(wait)

            job_finished = now_fn()
            entry = _result_entry(
                spec,
                status=status,
                started_at=job_started.isoformat(timespec="seconds"),
                finished_at=job_finished.isoformat(timespec="seconds"),
                duration_seconds=(job_finished - job_started).total_seconds(),
                exit_code=exit_code,
                attempts=attempts,
                error=redact_text(error, env=environ, secrets=secrets),
                command=command_redacted,
                output_tail=redact_text(output_tail, env=environ, secrets=secrets),
            )
            entry["retry_wait_seconds"] = last_wait if last_wait and attempts > 1 else 0.0
            results.append(entry)
            results_by_id[jid] = entry
            _append_log(
                log_path,
                [f"[end] {jid} status={status} attempts={attempts} exit_code={exit_code}"],
                now_fn=now_fn,
                env=environ,
                secrets=secrets,
            )
            if interruption:
                cancelled = True

        finished_dt = now_fn()
        summary = _summarize_results(results)
        failed_like = summary["failed"] + summary["timeout"] + summary["error"]
        if cancelled:
            exit_code_total = 130
        elif failed_like > 0:
            exit_code_total = 1
        else:
            exit_code_total = 0
        ok = exit_code_total == 0
        failed_jobs = [
            str(item.get("id"))
            for item in results
            if str(item.get("status")) in _FAILED_STATUSES
        ]
        skipped_jobs = [
            str(item.get("id")) for item in results if str(item.get("status")) == "skipped"
        ]
        duration_total = max(0.0, (finished_dt - started_dt).total_seconds())
        finished_at = finished_dt.isoformat(timespec="seconds")

        payload = _status_payload(
            results=results,
            summary=summary,
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=duration_total,
            group=group if job_ids is None else "explicit",
            selected=selected,
            ok=ok,
            exit_code=exit_code_total,
            cancelled=cancelled,
            lock_recovered=lock.recovered_reason,
        )
        status_text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        status_text = redact_text(status_text, env=environ, secrets=secrets)
        _atomic_write_text(status_path, status_text, mode=0o600)
        _append_log(
            log_path,
            [
                f"=== 刷新任务结束：ok={ok} exit_code={exit_code_total} "
                f"summary={json.dumps(summary, ensure_ascii=False)} ==="
            ],
            now_fn=now_fn,
            env=environ,
            secrets=secrets,
        )

        return {
            "ok": ok,
            "dry_run": False,
            "locked": False,
            "group": group if job_ids is None else None,
            "job_ids": selected,
            "root": str(repo_root),
            "private_dir": str(state_dir),
            "lock_path": str(lock_path),
            "log_path": str(log_path),
            "status_path": str(status_path),
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_seconds": round(duration_total, 4),
            "summary": summary,
            "failed_jobs": failed_jobs,
            "skipped_jobs": skipped_jobs,
            "jobs": results,
            "exit_code": exit_code_total,
            "cancelled": cancelled,
            "lock_recovered": lock.recovered_reason,
        }
    finally:
        lock.release()


# ---------------------------------------------------------------------------
# 每周「该不该动」复盘
# ---------------------------------------------------------------------------

VALUATION_INDEX_SPECS: tuple[dict[str, Any], ...] = (
    {"code": "000015", "name": "上证红利", "kind": "dividend"},
    {"code": "000922", "name": "中证红利", "kind": "dividend"},
    {"code": "H30269", "name": "红利低波", "kind": "dividend"},
    {"code": "399006", "name": "创业板指", "kind": "growth"},
    {"code": "000688", "name": "科创50", "kind": "growth"},
    {"code": "NDX", "name": "纳斯达克100", "kind": "us"},
    {"code": "SP500", "name": "标普500", "kind": "us"},
    {"code": "930955", "name": "红利低波100", "kind": "pending"},
)


def _load_json_if_exists(path: Path) -> tuple[Any, str | None]:
    if not path.exists():
        return None, None
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _valuation_indices(snapshot: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    if not isinstance(snapshot, Mapping):
        return {}
    raw = snapshot.get("indices")
    if isinstance(raw, Mapping):
        return {str(k): v for k, v in raw.items() if isinstance(v, Mapping)}
    return {}


def _valuation_implied_percentile(item: Mapping[str, Any] | None, *, low: float, high: float) -> tuple[float | None, str]:
    if not isinstance(item, Mapping):
        return None, "待数据"
    status = str(item.get("status") or "").lower()
    raw = item.get("percentile")
    if status in ("pending_data", "not_applicable", "missing") or raw is None:
        state = str(item.get("state") or ("待数据" if status in ("pending_data", "missing") else "不适用"))
        return None, state
    try:
        pct = float(raw)
    except (TypeError, ValueError):
        return None, str(item.get("state") or "待数据")
    if not (0.0 <= pct <= 1.0):
        return None, "待数据"
    if pct <= low:
        state = "低估"
    elif pct >= high:
        state = "高估"
    else:
        state = "中性"
    return pct, state


def _valuation_implication(spec: Mapping[str, Any], pct: float | None, state: str) -> str:
    kind = spec.get("kind")
    if pct is None:
        if spec.get("code") == "930955":
            return "仅有 PE/PB/股息率，无历史分位（pending_data），不参与条件触发，不编造分位。"
        return "暂无可用估值数据（待数据），不触发任何买卖或条件仓位规则；先刷新核对。"
    if kind == "dividend":
        if pct >= 0.70:
            return "高估：持有不追高、不因高估机械卖出，按目标权重/规则再平衡。"
        if pct <= 0.30:
            return "低估：可按模型分批配置，不预测短期，不追涨杀跌。"
        return "中性：按目标权重定投，不追涨杀跌。"
    if spec.get("code") == "399006":
        if pct <= 0.30:
            return "低估：条件卫星已触发（≤30%），仅小仓按模型规则配置，不预测短期。"
        return "未触发（>30%）：条件卫星不配置，权重按模型规则转入货币。"
    if spec.get("code") == "000688":
        if pct <= 0.30:
            return "低估：条件卫星已触发（≤30%），仅小仓按模型规则配置，不预测短期。"
        return "未触发（>30%）：条件卫星不配置，权重按模型规则转入货币。"
    if kind == "us":
        return "美股不机械触发：不纳入机械估值均值回归，仅信息展示，按目标权重定投。"
    return "仅信息展示，不单独触发买卖。"


def _build_valuation_clues(
    snapshot: Mapping[str, Any] | None,
    *,
    low: float,
    high: float,
) -> list[dict[str, Any]]:
    indices = _valuation_indices(snapshot)
    clues: list[dict[str, Any]] = []
    for spec in VALUATION_INDEX_SPECS:
        code = str(spec["code"])
        item = indices.get(code)
        pct, state = _valuation_implied_percentile(item, low=low, high=high)
        clues.append(
            {
                "code": code,
                "index": str((item or {}).get("name") or spec["name"]),
                "kind": spec["kind"],
                "percentile": round(pct, 4) if pct is not None else None,
                "percentile_pct": round(pct * 100, 1) if pct is not None else None,
                "state": state,
                "implication": _valuation_implication(spec, pct, state),
                "as_of": (item or {}).get("as_of"),
                "threshold_low": low,
                "threshold_high": high,
                "triggered": bool(
                    spec.get("kind") == "growth" and pct is not None and pct <= low
                ),
                "mechanical": spec.get("kind") != "us" and pct is not None,
            }
        )
    return clues


def _summarize_valuation(
    snapshot: Mapping[str, Any] | None,
    *,
    now: _dt.datetime,
    stale_days: float,
) -> dict[str, Any]:
    if not isinstance(snapshot, Mapping) or not _valuation_indices(snapshot):
        return {
            "status": "missing",
            "alert": True,
            "as_of": None,
            "age_days": None,
            "message": "缺少估值快照：先运行刷新任务（valuation）",
        }
    as_of = snapshot.get("as_of")
    if not as_of:
        dates = [
            item.get("as_of")
            for item in _valuation_indices(snapshot).values()
            if isinstance(item, Mapping) and item.get("as_of")
        ]
        as_of = max(dates) if dates else snapshot.get("fetched_at")
    age = _age_days(as_of, now)
    if age is not None and age > stale_days:
        return {
            "status": "stale",
            "alert": True,
            "as_of": as_of,
            "age_days": round(age, 1),
            "message": f"估值快照截至 {as_of}，已约 {age:.0f} 天未更新，先刷新核对",
        }
    return {
        "status": "ok",
        "alert": False,
        "as_of": as_of,
        "age_days": round(age, 1) if age is not None else None,
        "message": f"估值快照截至 {as_of or '未知日期'}",
    }


def _string_list(value: Any, *, limit: int = 12) -> list[str]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        items = [f"{k}: {v}" for k, v in value.items()]
    elif isinstance(value, (list, tuple, set)):
        items = []
        for entry in value:
            if isinstance(entry, Mapping):
                text = entry.get("message") or entry.get("detail") or entry.get("name") or entry.get("code") or json.dumps(entry, ensure_ascii=False)
                status = entry.get("status") or entry.get("severity")
                if status and str(status) not in str(text):
                    text = f"{status}: {text}"
                items.append(str(text))
            else:
                items.append(str(entry))
    else:
        items = [str(value)]
    cleaned = []
    for item in items:
        text = " ".join(str(item).split())
        if text:
            cleaned.append(text[:200])
        if len(cleaned) >= limit:
            break
    return cleaned


def _summarize_data_quality(
    raw: Any,
    *,
    now: _dt.datetime,
    stale_days: float,
    error: str | None = None,
) -> dict[str, Any]:
    if error:
        return {
            "status": "warn",
            "alert": True,
            "alerts": [f"数据质量报告无法读取：{error}"],
            "message": f"数据质量报告无法读取：{error}",
            "as_of": None,
        }
    if raw is None:
        return {
            "status": "missing",
            "alert": False,
            "alerts": [],
            "message": "未找到数据质量报告（可选，运行 --jobs quality_report 生成）",
            "as_of": None,
        }
    if not isinstance(raw, Mapping):
        return {
            "status": "warn",
            "alert": True,
            "alerts": ["数据质量报告格式无法识别（非对象）"],
            "message": "数据质量报告格式无法识别",
            "as_of": None,
        }
    alerts: list[str] = []
    raw_status = str(raw.get("status") or raw.get("result") or raw.get("level") or "").strip().lower()
    if raw.get("ok") is False:
        alerts.append("质量报告 ok=false")
    if raw_status in ("warn", "warning", "degraded", "error", "fail", "failed", "critical"):
        alerts.append(f"质量报告状态={raw_status}")
    for key in ("errors", "error", "failed_checks", "failures"):
        if raw.get(key):
            alerts.extend(f"{key}: {item}" for item in _string_list(raw.get(key), limit=5))
    for key in ("warnings", "issues", "alerts"):
        if raw.get(key):
            alerts.extend(f"告警: {item}" for item in _string_list(raw.get(key), limit=6))
    checks = raw.get("checks")
    check_items = checks.values() if isinstance(checks, Mapping) else checks if isinstance(checks, (list, tuple)) else []
    for check in check_items:
        if not isinstance(check, Mapping):
            continue
        status = str(check.get("status") or "").strip().lower()
        if check.get("ok") is False or status in ("warn", "warning", "error", "fail", "failed"):
            name = check.get("name") or check.get("id") or check.get("label") or "check"
            detail = check.get("message") or check.get("detail") or status or "未通过"
            alerts.append(f"{name}: {detail}")
    ts = raw.get("as_of") or raw.get("generated_at") or raw.get("fetched_at") or raw.get("updated_at")
    age = _age_days(ts, now)
    if age is not None and age > stale_days:
        alerts.append(f"质量报告已过期（约 {age:.0f} 天前）")
    # 去重保持顺序
    deduped: list[str] = []
    for item in alerts:
        text = str(item)[:200]
        if text and text not in deduped:
            deduped.append(text)
    alert = bool(deduped)
    return {
        "status": "warn" if alert else "ok",
        "alert": alert,
        "alerts": deduped[:10],
        "message": "；".join(deduped[:3]) if deduped else "数据质量报告正常",
        "as_of": ts,
    }


def _summarize_refresh_status(
    raw: Any,
    *,
    now: _dt.datetime,
    stale_days: float,
    error: str | None = None,
) -> dict[str, Any]:
    if error:
        return {
            "status": "warn",
            "alert": True,
            "message": f"刷新状态文件无法读取：{error}",
            "finished_at": None,
            "age_days": None,
            "failed_jobs": [],
            "last_run": {},
        }
    if raw is None:
        return {
            "status": "missing",
            "alert": False,
            "message": "尚未运行刷新任务（可运行 scripts/run_refresh_jobs.py --group quick）",
            "finished_at": None,
            "age_days": None,
            "failed_jobs": [],
            "last_run": {},
        }
    if not isinstance(raw, Mapping):
        return {
            "status": "warn",
            "alert": True,
            "message": "刷新状态文件格式无法识别",
            "finished_at": None,
            "age_days": None,
            "failed_jobs": [],
            "last_run": {},
        }
    last_run_raw = raw.get("last_run")
    last_run: Mapping[str, Any] = last_run_raw if isinstance(last_run_raw, Mapping) else raw
    finished_at = last_run.get("finished_at") or raw.get("updated_at") or raw.get("finished_at")
    age = _age_days(finished_at, now)
    failed: list[str] = []
    jobs_map = raw.get("jobs")
    if isinstance(jobs_map, Mapping):
        for jid, info in jobs_map.items():
            if isinstance(info, Mapping) and str(info.get("status")) in ("failed", "timeout", "error", "cancelled"):
                failed.append(str(jid))
    jobs_list = last_run.get("jobs")
    if isinstance(jobs_list, (list, tuple)):
        for item in jobs_list:
            if isinstance(item, Mapping) and str(item.get("status")) in ("failed", "timeout", "error", "cancelled"):
                jid = str(item.get("id") or "")
                if jid and jid not in failed:
                    failed.append(jid)
    alerts: list[str] = []
    if failed:
        alerts.append(f"最近刷新有未成功任务：{', '.join(failed)}")
    if last_run.get("ok") is False and not failed:
        alerts.append("最近刷新未全部成功")
    if age is not None and age > stale_days:
        alerts.append(f"最近刷新已约 {age:.0f} 天未运行，先刷新核对")
    alert = bool(alerts)
    return {
        "status": "warn" if alert else "ok",
        "alert": alert,
        "message": "；".join(alerts) if alerts else "最近刷新正常",
        "finished_at": finished_at,
        "age_days": round(age, 1) if age is not None else None,
        "failed_jobs": failed,
        "last_run": {
            "started_at": last_run.get("started_at"),
            "finished_at": finished_at,
            "ok": last_run.get("ok"),
            "exit_code": last_run.get("exit_code"),
            "summary": last_run.get("summary"),
            "job_ids": last_run.get("job_ids"),
        },
    }


def _select_model_meta(
    model_id: str,
    models: Sequence[Mapping[str, Any]] | None,
    *,
    root: Path,
) -> tuple[dict[str, Any], list[Mapping[str, Any]]]:
    prepared = list(models) if models is not None else []
    if models is None:
        path = root / "data" / "model_portfolios.json"
        if path.exists():
            raw, _err = _load_json_if_exists(path)
            if isinstance(raw, Mapping) and isinstance(raw.get("models"), list):
                prepared = [m for m in raw["models"] if isinstance(m, Mapping)]
        else:
            try:
                from .model_portfolios import load_model_library

                prepared = list(load_model_library().get("models", []))
            except Exception:
                prepared = []
    selected = next((m for m in prepared if str(m.get("id")) == str(model_id)), None)
    if selected is None and prepared:
        selected = prepared[0]
    if selected is None:
        return {"id": model_id, "name": model_id, "target": None, "risk": "", "targets": {}, "conditions": []}, prepared
    sub = selected.get("effective_sub_allocation") or selected.get("sub_allocation") or {}
    try:
        from .holdings import CANONICAL_ALIAS
    except Exception:
        CANONICAL_ALIAS = {}
    targets: dict[str, float] = {}
    if isinstance(sub, Mapping):
        for key, weight in sub.items():
            try:
                w = float(weight)
            except (TypeError, ValueError):
                continue
            if w <= 1e-12:
                continue
            bucket = str(CANONICAL_ALIAS.get(str(key), str(key)))
            targets[bucket] = targets.get(bucket, 0.0) + w
    return (
        {
            "id": str(selected.get("id") or model_id),
            "name": str(selected.get("name") or selected.get("id") or model_id),
            "target": selected.get("target_annual_return"),
            "risk": str(selected.get("risk_level") or ""),
            "targets": targets,
            "conditions": [
                str(c.get("index_name") or c.get("sub_key") or "")
                for c in (selected.get("valuation_conditions") or [])
                if isinstance(c, Mapping)
            ],
        },
        prepared,
    )


def _resolve_rebalance_rules_fn() -> Callable[..., Any] | None:
    try:
        if importlib.util.find_spec("fund_portfolio.rebalance_rules") is None:
            return None
        module = importlib.import_module("fund_portfolio.rebalance_rules")
    except (ImportError, ModuleNotFoundError, ValueError):
        return None
    except Exception:
        return None
    fn = getattr(module, "evaluate_rebalance_rules", None)
    return fn if callable(fn) else None


def _call_external_rebalance_rules(
    fn: Callable[..., Any],
    *,
    transactions: Sequence[Mapping[str, Any]],
    evaluation: Mapping[str, Any] | None,
    model_id: str,
    models: Sequence[Mapping[str, Any]] | None,
    nav_catalog: Mapping[str, Any] | None,
    valuation: Mapping[str, Any] | None,
    min_deviation: float,
    min_amount: float,
) -> Any:
    payload: dict[str, Any] = {
        "transactions": list(transactions),
        "evaluation": evaluation,
        "model_id": model_id,
        "models": models,
        "nav_catalog": nav_catalog,
        "valuation": valuation,
        "min_deviation": min_deviation,
        "min_amount": min_amount,
    }
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(list(transactions), model_id=model_id)
    params = list(signature.parameters.values())
    positional = [
        p for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    kwargs: dict[str, Any] = {}
    for p in params:
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.VAR_POSITIONAL):
            continue
        if p.name in payload:
            kwargs[p.name] = payload[p.name]
    args: list[Any] = []
    if positional:
        first = positional[0]
        first_name = first.name
        kwargs.pop(first_name, None)
        if first_name in ("evaluation", "evaluated", "holdings_evaluation"):
            first_arg: Any = evaluation
        elif first_name in ("holdings", "holdings_data", "data", "payload"):
            merged: dict[str, Any] = dict(evaluation or {})
            merged["transactions"] = list(transactions)
            merged["model_id"] = model_id
            first_arg = merged
        elif first_name == "model_id":
            first_arg = model_id
        else:
            first_arg = list(transactions)
        args.append(first_arg)
        for p in positional[1:]:
            if p.name in payload and p.name not in kwargs:
                kwargs[p.name] = payload[p.name]
    return fn(*args, **kwargs)


def _normalize_action(raw_action: Any) -> str:
    text = str(raw_action or "").strip().lower().replace("-", "_").replace(" ", "_")
    if text in ("no_action", "hold", "stay", "none", "keep", "within_band", "pass"):
        return "no_action"
    if text in ("rebalance", "trade", "trades", "buy_sell", "adjust"):
        return "rebalance"
    if text in ("review", "check", "manual_review", "wait_data"):
        return "review"
    if text in ("setup_needed", "setup"):
        return "setup_needed"
    return ""


def _trades_from_deviations(devs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    trades: list[dict[str, Any]] = []
    for dev in devs:
        action = str(dev.get("action") or "").strip().lower()
        if action not in ("buy", "sell"):
            continue
        amount = dev.get("diff")
        if amount is None:
            amount = dev.get("raw_diff")
        try:
            value = abs(float(amount or 0.0))
        except (TypeError, ValueError):
            value = 0.0
        if value <= 0:
            continue
        trades.append(
            {
                "bucket": str(dev.get("bucket") or dev.get("name") or ""),
                "action": action,
                "action_label": "买入" if action == "buy" else "卖出",
                "amount": round(value, 2),
                "fund_hint": str(dev.get("fund_hint") or ""),
                "reason": str(dev.get("reason") or ""),
            }
        )
    return trades


def _normalize_external_trades(raw_trades: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_trades, (list, tuple)):
        return []
    out: list[dict[str, Any]] = []
    for item in raw_trades:
        if not isinstance(item, Mapping):
            continue
        action = str(item.get("action") or item.get("side") or item.get("direction") or "").strip().lower()
        if action in ("buy", "买入", "add", "purchase"):
            action = "buy"
        elif action in ("sell", "卖出", "reduce"):
            action = "sell"
        else:
            continue
        amount = item.get("amount")
        if amount is None:
            amount = item.get("value") or item.get("diff") or item.get("estimated_amount")
        try:
            value = abs(float(amount or 0.0))
        except (TypeError, ValueError):
            value = 0.0
        bucket = item.get("bucket") or item.get("name") or item.get("label") or item.get("asset") or item.get("code") or ""
        out.append(
            {
                "bucket": str(bucket),
                "action": action,
                "action_label": "买入" if action == "buy" else "卖出",
                "amount": round(value, 2),
                "fund_hint": str(item.get("fund_hint") or item.get("fund") or ""),
                "reason": str(item.get("reason") or item.get("reason_text") or ""),
            }
        )
    return out


def _valuation_brief(clues: Sequence[Mapping[str, Any]]) -> str:
    by_code = {str(c.get("code")): c for c in clues}
    parts: list[str] = []
    div = next((by_code[c] for c in ("000015", "000922", "H30269") if c in by_code), None)
    if div:
        state = str(div.get("state") or "")
        if state == "高估":
            parts.append("红利高估不追高")
        elif state == "低估":
            parts.append("红利低估可按规则分批")
        elif state == "中性":
            parts.append("红利中性按权重定投")
    growth = by_code.get("399006")
    if growth:
        if growth.get("triggered"):
            parts.append("创业板低估已触发")
        elif growth.get("percentile") is not None:
            parts.append("创业板未触发")
    us = by_code.get("NDX") or by_code.get("SP500")
    if us:
        parts.append("美股不机械触发")
    return "估值线索：" + "；".join(parts) if parts else ""


def _build_checklist(
    *,
    action: str,
    trades: Sequence[Mapping[str, Any]],
    data_alerts: Sequence[str],
    next_review_date: str,
    data_quality: Mapping[str, Any],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    def add(item_id: str, text: str) -> None:
        items.append({"id": item_id, "text": text, "done": False})

    if action == "setup_needed":
        add("enter_holdings", "在本机仪表盘「我的持仓」录入买入记录（只保存在本机私有文件，不上传 GitHub Pages）")
        add("verify_model", "确认复盘使用的模型（默认 10a，可切换 6a/8a/10a/10c/10d）")
        if data_alerts:
            add("refresh_data", "运行 python3 scripts/run_refresh_jobs.py --group quick 刷新估值/刷新状态")
        add("next_week", f"录入后下周一（{next_review_date}）再复盘一次")
        return items
    if action == "review":
        if data_alerts:
            add("refresh_data", "运行 python3 scripts/run_refresh_jobs.py --group quick --json 刷新数据并重跑质量报告")
            add("check_alerts", "核对告警/过期项（估值日期、最近刷新失败任务、数据质量告警）")
        else:
            add("manual_review", "按规则复核触发项，再决定是否操作（不预测短期）")
        if data_quality.get("status") == "missing":
            add("quality_report", "可选：运行 --jobs quality_report 生成数据质量报告（若模块已提供）")
        add("rerun_review", "数据恢复/刷新完成后重新生成本周复盘；核对前不操作")
        return items
    if action == "rebalance":
        for idx, trade in enumerate(trades[:10], start=1):
            label = trade.get("bucket") or trade.get("code") or "标的"
            add(
                f"trade_{idx}",
                f"按规则{trade.get('action_label') or ('买入' if trade.get('action') == 'buy' else '卖出')} "
                f"{label} 约 {float(trade.get('amount') or 0.0):,.2f} 元（先核对净值/费率；系统不会自动下单）",
            )
        add("update_holdings", "成交后在本机持仓记录中更新交易（仅保存在本机）")
        add("next_week", f"下周一（{next_review_date}）再复盘")
        return items
    add("no_trade", "本周无需操作：偏离在带宽内，不追涨杀跌、不预测短期")
    add("next_week", f"下周一（{next_review_date}）再复盘一次")
    if data_quality.get("status") == "missing":
        add("quality_report", "可选：运行 --jobs quality_report 生成数据质量报告（若模块已提供）")
    return items


def save_weekly_review(
    review: Mapping[str, Any],
    *,
    private_dir: str | Path | None = None,
    root: str | Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    state_dir = resolve_private_dir(private_dir, root=root, env=env)
    week = str(review.get("week_of") or "unknown")
    path = state_dir / WEEKLY_DIRNAME / f"{week}.json"
    payload = json.dumps(review, ensure_ascii=False, indent=2) + "\n"
    _ensure_private_dir(path.parent)
    _atomic_write_text(path, payload, mode=0o600)
    return path


def build_weekly_review(
    *,
    model_id: str = DEFAULT_MODEL_ID,
    now: Any = None,
    root: str | Path | None = None,
    private_dir: str | Path | None = None,
    holdings_path: str | Path | None = None,
    holdings: Any = None,
    models: Sequence[Mapping[str, Any]] | None = None,
    nav_catalog: Mapping[str, Mapping[str, Any]] | None = None,
    valuation: Mapping[str, Any] | None = None,
    data_quality: Any = None,
    refresh_status: Any = None,
    save_review: bool = False,
    stale_days: float = DEFAULT_STALE_DAYS,
    refresh_stale_days: float = DEFAULT_REFRESH_STALE_DAYS,
    min_deviation: float = DEFAULT_MIN_DEVIATION,
    min_amount: float = DEFAULT_MIN_AMOUNT,
    rebalance_rules_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """生成每周「该不该动」复盘结论（纯只读；可选写入本机私有 weekly JSON）。"""
    now_dt = _resolve_now(now)()
    base = Path(root).expanduser().resolve() if root is not None else ROOT
    state_dir = resolve_private_dir(private_dir, root=root, env=os.environ)
    iso = now_dt.isocalendar()
    week_of = f"{iso[0]}-W{iso[1]:02d}"
    week_start = _dt.date.fromisocalendar(iso[0], iso[1], 1)
    week_end = week_start + _dt.timedelta(days=6)
    next_review_date = (week_start + _dt.timedelta(days=7)).isoformat()
    generated_at = now_dt.isoformat(timespec="seconds")

    # ---- 估值阈值与快照 ----
    low_threshold, high_threshold = 0.30, 0.70
    config_path = base / "data" / "valuation_config.json"
    if config_path.exists():
        config_raw, _err = _load_json_if_exists(config_path)
        if isinstance(config_raw, Mapping):
            try:
                low_threshold = float(config_raw.get("buy_percentile_threshold", low_threshold))
                high_threshold = float(config_raw.get("high_percentile_threshold", high_threshold))
            except (TypeError, ValueError):
                pass
    valuation_raw: Mapping[str, Any] | None = valuation
    if valuation_raw is None:
        snap_path = base / "data" / "valuation_snapshot.json"
        loaded, _err = _load_json_if_exists(snap_path)
        if isinstance(loaded, Mapping):
            valuation_raw = loaded

    # ---- 数据质量报告 ----
    dq_raw = data_quality
    dq_error: str | None = None
    if dq_raw is None:
        candidates = (
            base / "data" / "data_quality_report.json",
            base / "data" / "data_quality.json",
            state_dir / "data_quality_report.json",
            state_dir / "data_quality.json",
        )
        for path in candidates:
            if path.exists():
                loaded, dq_error = _load_json_if_exists(path)
                if dq_error is None:
                    dq_raw = loaded
                break

    # ---- 最近刷新状态 ----
    refresh_raw = refresh_status
    refresh_error: str | None = None
    if refresh_raw is None:
        loaded, refresh_error = _load_json_if_exists(state_dir / STATUS_FILENAME)
        refresh_raw = loaded

    valuation_env = _summarize_valuation(valuation_raw, now=now_dt, stale_days=stale_days)
    dq_env = _summarize_data_quality(dq_raw, now=now_dt, stale_days=stale_days, error=dq_error)
    refresh_env = _summarize_refresh_status(
        refresh_raw, now=now_dt, stale_days=refresh_stale_days, error=refresh_error
    )
    valuation_clues = _build_valuation_clues(
        valuation_raw, low=low_threshold, high=high_threshold
    )
    env_status = {
        "data_quality": dq_env,
        "last_refresh": refresh_env,
        "valuation": valuation_env,
    }

    # ---- 读取本机私有持仓（只读） ----
    if holdings_path is not None:
        resolved_holdings_path = Path(holdings_path).expanduser()
    elif holdings is not None:
        resolved_holdings_path = None
    else:
        env_path = str(os.environ.get(HOLDINGS_ENV_VAR) or "").strip()
        if env_path:
            resolved_holdings_path = Path(env_path).expanduser()
        elif root is not None or private_dir is not None:
            resolved_holdings_path = state_dir / "holdings.json"
        else:
            resolved_holdings_path = Path.home() / DEFAULT_STATE_RELATIVE / "holdings.json"

    transactions: list[Mapping[str, Any]] = []
    holdings_status: dict[str, Any] = {
        "status": "missing",
        "configured": False,
        "position_count": 0,
        "message": "",
    }
    holdings_raw = holdings
    holdings_error: str | None = None
    if holdings_raw is None and resolved_holdings_path is not None and resolved_holdings_path.exists():
        try:
            from . import holdings as holdings_mod

            holdings_raw = holdings_mod.load_holdings(resolved_holdings_path)
        except Exception as exc:  # noqa: BLE001
            holdings_error = f"{type(exc).__name__}: {exc}"
            holdings_status = {
                "status": "error",
                "configured": False,
                "position_count": 0,
                "path": str(resolved_holdings_path),
                "message": f"本机持仓文件读取失败：{holdings_error}（仅本机文件，请检查格式）",
            }
    if holdings_status["status"] != "error":
        if isinstance(holdings_raw, Mapping):
            tx_raw = holdings_raw.get("transactions")
            transactions = [t for t in tx_raw if isinstance(t, Mapping)] if isinstance(tx_raw, list) else []
        elif isinstance(holdings_raw, (list, tuple)):
            transactions = [t for t in holdings_raw if isinstance(t, Mapping)]
        if not transactions:
            holdings_status = {
                "status": "empty" if holdings_raw is not None else "missing",
                "configured": False,
                "position_count": 0,
                "path": str(resolved_holdings_path) if resolved_holdings_path else None,
                "message": "尚未录入持仓：请在本机仪表盘「我的持仓」录入买入记录（只保存在本机，不上传 GitHub）。",
            }
        else:
            holdings_status = {
                "status": "ok",
                "configured": True,
                "position_count": 0,
                "path": str(resolved_holdings_path) if resolved_holdings_path else None,
                "message": "已读取本机私有持仓",
            }

    # ---- 模型元信息 ----
    model_info, prepared_models = _select_model_meta(model_id, models, root=base)
    model_info.setdefault("requested_id", model_id)

    # ---- 评估持仓与偏离 ----
    evaluation: dict[str, Any] | None = None
    positions: list[dict[str, Any]] = []
    deviations: list[dict[str, Any]] = []
    holdings_warnings: list[str] = []
    if holdings_status["status"] == "ok":
        try:
            from . import holdings as holdings_mod

            nav_input = nav_catalog if nav_catalog is not None else holdings_mod.load_nav_catalog(root=base)
            evaluation = holdings_mod.evaluate_holdings(
                transactions,
                model_id=model_id,
                models=prepared_models if prepared_models else None,
                nav_catalog=nav_input,
                min_deviation=min_deviation,
                min_amount=min_amount,
            )
            holdings_status["position_count"] = int(
                (evaluation.get("summary") or {}).get("position_count") or len(evaluation.get("positions") or [])
            )
            if evaluation.get("model"):
                model_info = dict(evaluation["model"])
                model_info["requested_id"] = model_id
            for pos in evaluation.get("positions") or []:
                if isinstance(pos, Mapping):
                    positions.append(
                        {
                            "code": pos.get("code"),
                            "name": pos.get("name"),
                            "bucket": pos.get("bucket"),
                            "shares": pos.get("shares"),
                            "market_value": pos.get("market_value"),
                            "cost": pos.get("cost"),
                            "pnl": pos.get("pnl"),
                            "pnl_pct": pos.get("pnl_pct"),
                            "current_weight": pos.get("current_weight"),
                            "nav_date": pos.get("nav_date"),
                            "nav_source": pos.get("nav_source"),
                        }
                    )
            for bucket in evaluation.get("buckets") or []:
                if not isinstance(bucket, Mapping):
                    continue
                target_w = float(bucket.get("target_weight") or 0.0)
                current_w = float(bucket.get("current_weight") or 0.0)
                deviations.append(
                    {
                        "bucket": bucket.get("bucket"),
                        "target_weight": target_w,
                        "current_weight": current_w,
                        "target_pct": round(target_w * 100, 2),
                        "current_pct": round(current_w * 100, 2),
                        "deviation": float(bucket.get("deviation") or 0.0),
                        "deviation_pct_points": float(bucket.get("deviation_pct_points") or 0.0),
                        "diff": float(bucket.get("diff") or 0.0),
                        "raw_diff": float(bucket.get("raw_diff") or 0.0),
                        "action": str(bucket.get("action") or "hold"),
                        "action_label": str(bucket.get("action_label") or "不动"),
                        "reason": str(bucket.get("reason") or ""),
                        "fund_hint": str(bucket.get("fund_hint") or ""),
                        "held_codes": list(bucket.get("held_codes") or []),
                    }
                )
            holdings_warnings = [str(w) for w in (evaluation.get("warnings") or [])]
        except Exception as exc:  # noqa: BLE001
            holdings_status["status"] = "error"
            holdings_status["message"] = f"持仓计算失败：{type(exc).__name__}: {exc}（请检查本机持仓记录）"
            evaluation = None

    # ---- 可选 rebalance_rules 模块 / 降级 ----
    rules_engine: dict[str, Any] = {
        "used": False,
        "status": "fallback",
        "error": None,
    }
    rules_result: Mapping[str, Any] | None = None
    if holdings_status["status"] == "ok":
        fn = rebalance_rules_fn if rebalance_rules_fn is not None else _resolve_rebalance_rules_fn()
        if fn is None:
            rules_engine["status"] = "unavailable"
        else:
            try:
                raw_result = _call_external_rebalance_rules(
                    fn,
                    transactions=transactions,
                    evaluation=evaluation,
                    model_id=model_id,
                    models=prepared_models if prepared_models else None,
                    nav_catalog=nav_catalog,
                    valuation=valuation_raw,
                    min_deviation=min_deviation,
                    min_amount=min_amount,
                )
                if isinstance(raw_result, Mapping):
                    rules_result = raw_result
                    rules_engine["used"] = True
                    rules_engine["status"] = "used"
                else:
                    rules_engine["status"] = "fallback"
                    rules_engine["error"] = "rebalance_rules 返回值不是对象"
            except Exception as exc:  # noqa: BLE001
                rules_engine["status"] = "fallback"
                rules_engine["error"] = redact_text(f"{type(exc).__name__}: {exc}")

    valuation_brief = _valuation_brief(valuation_clues)
    data_alerts: list[str] = []
    if valuation_env.get("alert"):
        data_alerts.append(str(valuation_env.get("message") or "估值快照需要刷新"))
    if dq_env.get("alert"):
        for item in dq_env.get("alerts") or [dq_env.get("message")]:
            if item:
                data_alerts.append(f"数据质量告警：{item}")
    if refresh_env.get("alert"):
        data_alerts.append(str(refresh_env.get("message") or "最近刷新需要检查"))
    for warning in holdings_warnings:
        data_alerts.append(f"持仓核对：{warning}")

    trades: list[dict[str, Any]] = []
    summary_reasons: list[str] = []
    headline = ""
    action = "no_action"

    if holdings_status["status"] in ("missing", "empty"):
        action = "setup_needed"
        headline = "尚未录入持仓：先录入本机持仓，再按周复盘"
        summary_reasons = [holdings_status["message"]]
        if data_alerts:
            summary_reasons.append(data_alerts[0])
    elif holdings_status["status"] == "error":
        action = "review"
        headline = str(holdings_status["message"])
        summary_reasons = [headline]
    else:
        fallback_action = "rebalance" if any(d.get("action") in ("buy", "sell") for d in deviations) else "no_action"
        fallback_trades = _trades_from_deviations(deviations)
        external_action = ""
        external_reasons: list[str] = []
        external_headline = ""
        external_trades: list[dict[str, Any]] = []
        if isinstance(rules_result, Mapping):
            summary_obj = rules_result.get("summary") if isinstance(rules_result.get("summary"), Mapping) else {}
            external_action = _normalize_action(
                rules_result.get("action") or rules_result.get("decision") or summary_obj.get("action")
            )
            raw_headline = rules_result.get("headline") or rules_result.get("title")
            if not raw_headline and isinstance(rules_result.get("summary"), str):
                raw_headline = rules_result.get("summary")
            if not raw_headline:
                raw_headline = summary_obj.get("headline")
            external_headline = str(raw_headline or "").strip()
            external_reasons = _string_list(
                rules_result.get("reasons") or rules_result.get("reason") or summary_obj.get("reasons"),
                limit=8,
            )
            external_trades = _normalize_external_trades(
                rules_result.get("trades")
                or rules_result.get("orders")
                or rules_result.get("instructions")
            )
        chosen_action = external_action or fallback_action
        trades = external_trades if external_trades else fallback_trades
        if chosen_action == "rebalance" and not trades:
            trades = fallback_trades
        if data_alerts:
            action = "review"
            if external_action == "review" and external_headline:
                headline = external_headline
            else:
                headline = "先刷新核对：数据过期/有告警，本周暂不按旧数据操作"
            summary_reasons = list(data_alerts[:4]) + ([valuation_brief] if valuation_brief else [])
            if external_reasons and external_action == "review":
                summary_reasons = external_reasons[:2] + summary_reasons
        elif chosen_action == "review":
            action = "review"
            headline = external_headline or "本周需人工复核：按规则检查后再决定"
            summary_reasons = external_reasons or ["规则引擎要求人工复核；不预测短期"]
            if valuation_brief:
                summary_reasons.append(valuation_brief)
        elif chosen_action == "rebalance":
            action = "rebalance"
            buy_total = sum(t["amount"] for t in trades if t.get("action") == "buy")
            sell_total = sum(t["amount"] for t in trades if t.get("action") == "sell")
            if not external_headline:
                if buy_total > 0 and sell_total > 0:
                    headline = f"本周触发再平衡：按规则买入约 {buy_total:,.2f} 元 / 卖出约 {sell_total:,.2f} 元"
                elif buy_total > 0:
                    headline = f"本周触发再平衡：按规则买入约 {buy_total:,.2f} 元"
                elif sell_total > 0:
                    headline = f"本周触发再平衡：按规则卖出约 {sell_total:,.2f} 元"
                else:
                    headline = "本周触发再平衡：按规则执行买卖"
            else:
                headline = external_headline
            if external_reasons:
                summary_reasons.extend(external_reasons[:4])
            else:
                for t in trades[:4]:
                    summary_reasons.append(
                        f"{t.get('bucket') or '资产'}：{t.get('action_label')}约 {t.get('amount', 0.0):,.2f} 元"
                        + (f"（{t.get('reason')}）" if t.get("reason") else "")
                    )
            if valuation_brief:
                summary_reasons.append(valuation_brief)
        else:
            action = "no_action"
            headline = external_headline or "偏离在带宽内：本周不动"
            if external_reasons:
                summary_reasons.extend(external_reasons[:4])
            else:
                summary_reasons.append(
                    f"全部资产桶偏离在带宽内（|偏离| < {min_deviation * 100:.1f}% 或差额 < {min_amount:,.0f} 元）→ 本周不动"
                )
            if valuation_brief:
                summary_reasons.append(valuation_brief)
        # 外部规则返回 rebalance 但 trades 为空且 fallback 也无：仍按 review 提示人工核对
        if action == "rebalance" and not trades:
            action = "review"
            headline = "规则提示再平衡但未返回具体金额：请人工核对"
            if headline not in summary_reasons:
                summary_reasons.insert(0, headline)

    if not summary_reasons:
        summary_reasons = [headline]

    checklist = _build_checklist(
        action=action,
        trades=trades,
        data_alerts=data_alerts,
        next_review_date=next_review_date,
        data_quality=dq_env,
    )

    chart_data = {
        "deviations": [
            {
                "bucket": d.get("bucket"),
                "target_pct": d.get("target_pct"),
                "current_pct": d.get("current_pct"),
                "deviation_pct_points": d.get("deviation_pct_points"),
                "band_pct": round(min_deviation * 100, 2),
                "action": d.get("action"),
            }
            for d in deviations
        ],
        "valuation": [
            {
                "code": c.get("code"),
                "index": c.get("index"),
                "kind": c.get("kind"),
                "percentile": c.get("percentile"),
                "state": c.get("state"),
                "triggered": c.get("triggered"),
            }
            for c in valuation_clues
        ],
    }

    review: dict[str, Any] = {
        "week_of": week_of,
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "generated_at": generated_at,
        "model": model_info,
        "holdings_status": holdings_status,
        "env_status": env_status,
        "summary": {
            "action": action,
            "headline": headline,
            "reasons": summary_reasons[:8],
        },
        "positions": positions,
        "deviations": deviations,
        "trades": trades,
        "band": {
            "min_deviation": min_deviation,
            "min_amount": min_amount,
            "min_deviation_pct": round(min_deviation * 100, 2),
        },
        "valuation_clues": valuation_clues,
        "checklist": checklist,
        "next_review_date": next_review_date,
        "chart_data": chart_data,
        "rules_engine": rules_engine,
        "warnings": holdings_warnings,
        "data_alerts": data_alerts,
        "data_sources": {
            "valuation_as_of": valuation_env.get("as_of"),
            "data_quality_status": dq_env.get("status"),
            "last_refresh_at": refresh_env.get("finished_at"),
        },
        "disclaimer": DISCLAIMER,
    }
    if save_review:
        review["saved_path"] = str(save_weekly_review(review, private_dir=private_dir, root=root, env=os.environ))
    return review


# ---------------------------------------------------------------------------
# 每周复盘自包含 HTML
# ---------------------------------------------------------------------------

_ACTION_META: dict[str, dict[str, str]] = {
    "no_action": {"label": "本周不动", "cls": "no-action", "color": "#15803d", "bg": "#ecfdf3"},
    "review": {"label": "先刷新核对", "cls": "review", "color": "#b45309", "bg": "#fff7e6"},
    "rebalance": {"label": "按规则再平衡", "cls": "rebalance", "color": "#1d4ed8", "bg": "#eff6ff"},
    "setup_needed": {"label": "先录入持仓", "cls": "setup", "color": "#4b5563", "bg": "#f3f4f6"},
}


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _safe_json(data: Any) -> str:
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _fmt_pct(value: Any, digits: int = 1, signed: bool = False) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if not signed:
        return f"{num:.{digits}f}%"
    return f"{num:+.{digits}f}%"


def _fmt_money(value: Any) -> str:
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return "0.00"


def _weekly_css(standalone: bool) -> str:
    body_rule = "html,body{margin:0;padding:0;background:#f5f7fa;}" if standalone else ""
    return f"""
{body_rule}
#weekly-review {{
  --wr-bg: var(--bg, #f5f7fa);
  --wr-card: var(--card-bg, #ffffff);
  --wr-text: var(--text, #111827);
  --wr-muted: var(--muted, #6b7280);
  --wr-border: var(--border, #e5e7eb);
  --wr-accent: var(--accent, #1d4ed8);
  --wr-ok: var(--success, #15803d);
  --wr-warn: var(--warning, #b45309);
  --wr-danger: var(--danger, #b91c1c);
  max-width: 960px;
  margin: 0 auto;
  padding: 16px;
  color: var(--wr-text, #111827);
  background: var(--wr-bg, #f5f7fa);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.55;
  overflow-wrap: anywhere;
  word-break: break-word;
}}
#weekly-review *, #weekly-review *::before, #weekly-review *::after {{ box-sizing: border-box; }}
#weekly-review .wr-card {{
  background: var(--wr-card, #ffffff);
  border: 1px solid var(--wr-border, #e5e7eb);
  border-radius: 14px;
  padding: 14px;
  margin: 0 0 12px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}}
#weekly-review .wr-eyebrow {{ font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--wr-muted, #6b7280); font-weight: 700; }}
#weekly-review h1 {{ font-size: 22px; line-height: 1.25; margin: 4px 0 2px; }}
#weekly-review h2 {{ font-size: 16px; margin: 0 0 8px; }}
#weekly-review h3 {{ font-size: 14px; margin: 0 0 6px; }}
#weekly-review p {{ margin: 4px 0; font-size: 13px; }}
#weekly-review .wr-small {{ font-size: 12px; color: var(--wr-muted, #6b7280); }}
#weekly-review .wr-meta {{ display: flex; flex-wrap: wrap; gap: 6px 12px; font-size: 12px; color: var(--wr-muted, #6b7280); margin-top: 4px; }}
#weekly-review .wr-hero {{ display: flex; flex-wrap: wrap; gap: 14px; align-items: stretch; }}
#weekly-review .wr-badge {{
  flex: 1 1 230px;
  min-width: 0;
  border-radius: 14px;
  padding: 14px 16px;
  border: 1px solid var(--wr-border, #e5e7eb);
}}
#weekly-review .wr-badge.no-action {{ background: #ecfdf3; border-color: #bbf7d0; color: #14532d; }}
#weekly-review .wr-badge.review {{ background: #fff7e6; border-color: #fde68a; color: #78350f; }}
#weekly-review .wr-badge.rebalance {{ background: #eff6ff; border-color: #bfdbfe; color: #1e3a8a; }}
#weekly-review .wr-badge.setup {{ background: #f3f4f6; border-color: #d1d5db; color: #374151; }}
#weekly-review .wr-badge-label {{ font-size: 12px; font-weight: 700; letter-spacing: .06em; opacity: .85; }}
#weekly-review .wr-badge-main {{ font-size: 20px; font-weight: 800; line-height: 1.35; margin-top: 4px; }}
#weekly-review .wr-badge-reason {{ font-size: 13px; margin-top: 6px; opacity: .95; }}
#weekly-review .wr-side {{ flex: 1 1 220px; min-width: 0; }}
#weekly-review .wr-pills {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }}
#weekly-review .wr-pill {{
  display: inline-flex; align-items: center; gap: 4px;
  padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 600;
  border: 1px solid var(--wr-border, #e5e7eb); background: #fff; color: var(--wr-text, #111827);
}}
#weekly-review .wr-pill.ok {{ background: #ecfdf3; color: #166534; border-color: #bbf7d0; }}
#weekly-review .wr-pill.warn {{ background: #fff7e6; color: #92400e; border-color: #fde68a; }}
#weekly-review .wr-pill.missing {{ background: #f3f4f6; color: #4b5563; border-color: #d1d5db; }}
#weekly-review .wr-pill.high {{ background: #fef2f2; color: #991b1b; border-color: #fecaca; }}
#weekly-review .wr-pill.low {{ background: #ecfdf3; color: #166534; border-color: #bbf7d0; }}
#weekly-review .wr-pill.neutral {{ background: #eff6ff; color: #1e40af; border-color: #bfdbfe; }}
#weekly-review .wr-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(250px, 100%), 1fr)); gap: 12px; }}
#weekly-review .wr-bar-row {{ padding: 8px 0; border-bottom: 1px dashed var(--wr-border, #e5e7eb); }}
#weekly-review .wr-bar-row:last-child {{ border-bottom: 0; }}
#weekly-review .wr-bar-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 10px; font-size: 13px; }}
#weekly-review .wr-bar-head strong {{ font-size: 13px; }}
#weekly-review .wr-bar-track {{
  position: relative; height: 12px; margin: 6px 0 5px;
  background: #eef2f7; border-radius: 999px; overflow: hidden;
}}
#weekly-review .wr-bar-band {{ position: absolute; top: 0; bottom: 0; background: rgba(22, 163, 74, 0.18); }}
#weekly-review .wr-bar-fill {{ position: absolute; left: 0; top: 0; bottom: 0; border-radius: 999px; }}\n#weekly-review .wr-bar-fill.hold {{ background: #94a3b8; }}
#weekly-review .wr-bar-fill.buy {{ background: #2563eb; }}
#weekly-review .wr-bar-fill.sell {{ background: #dc2626; }}
#weekly-review .wr-bar-target {{ position: absolute; top: -2px; bottom: -2px; width: 2px; background: #111827; }}
#weekly-review .wr-clue {{ border: 1px solid var(--wr-border, #e5e7eb); border-radius: 10px; padding: 10px; background: var(--wr-card, #fff); }}
#weekly-review .wr-clue-head {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; font-size: 13px; }}
#weekly-review .wr-clue-head strong {{ font-size: 14px; }}
#weekly-review .wr-clue svg {{ display: block; width: 100%; height: auto; max-height: 26px; margin: 8px 0 4px; }}
#weekly-review .wr-clue p {{ font-size: 12px; color: var(--wr-muted, #6b7280); margin: 2px 0 0; }}
#weekly-review .wr-legend {{ display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 11px; color: var(--wr-muted, #6b7280); margin: 4px 0 8px; }}
#weekly-review .wr-alerts {{ margin: 6px 0 0; padding-left: 18px; font-size: 12px; color: #92400e; }}
#weekly-review .wr-checklist {{ list-style: none; margin: 0; padding: 0; }}
#weekly-review .wr-checklist li {{ display: flex; gap: 8px; align-items: flex-start; padding: 6px 0; font-size: 13px; border-bottom: 1px dashed var(--wr-border, #e5e7eb); }}
#weekly-review .wr-checklist li:last-child {{ border-bottom: 0; }}
#weekly-review .wr-check-box {{ flex: 0 0 auto; width: 16px; height: 16px; border: 1.5px solid #9ca3af; border-radius: 4px; margin-top: 2px; }}
#weekly-review .wr-trades {{ list-style: none; margin: 6px 0 0; padding: 0; }}
#weekly-review .wr-trades li {{ display: flex; flex-wrap: wrap; gap: 4px 10px; justify-content: space-between; padding: 6px 0; border-bottom: 1px dashed var(--wr-border, #e5e7eb); font-size: 13px; }}
#weekly-review .wr-trades li:last-child {{ border-bottom: 0; }}
#weekly-review .wr-btn {{
  appearance: none; border: 1px solid var(--wr-border, #e5e7eb); background: var(--wr-card, #fff);
  color: var(--wr-text, #111827); border-radius: 8px; padding: 7px 11px; font-size: 13px; font-weight: 600; cursor: pointer;
}}
#weekly-review .wr-more {{ margin-top: 8px; }}
#weekly-review .wr-more ul {{ margin: 4px 0 0; padding-left: 18px; font-size: 12px; color: var(--wr-muted, #6b7280); }}
#weekly-review .wr-disclaimer {{ font-size: 12px; color: var(--wr-muted, #6b7280); border-top: 1px solid var(--wr-border, #e5e7eb); padding-top: 10px; }}
@media (max-width: 460px) {{
  #weekly-review {{ padding: 10px; }}
  #weekly-review h1 {{ font-size: 19px; }}
  #weekly-review .wr-card {{ padding: 11px; }}
  #weekly-review .wr-badge-main {{ font-size: 18px; }}
  #weekly-review .wr-badge, #weekly-review .wr-side {{ flex-basis: 100%; }}
}}
""".strip()


_WEEKLY_JS = """
(function () {
  'use strict';
  var btn = document.getElementById('weekly-more-toggle');
  var panel = document.getElementById('weekly-more');
  if (btn && panel) {
    btn.addEventListener('click', function () {
      var isHidden = panel.hasAttribute('hidden');
      if (isHidden) {
        panel.removeAttribute('hidden');
      } else {
        panel.setAttribute('hidden', '');
      }
      btn.setAttribute('aria-expanded', isHidden ? 'true' : 'false');
      btn.textContent = isHidden ? '收起说明与数据来源' : '展开说明与数据来源';
    });
  }
})();
""".strip()


def _render_valuation_svg(clue: Mapping[str, Any]) -> str:
    pct = clue.get("percentile")
    if pct is None:
        return (
            '<svg viewBox="0 0 300 20" role="img" aria-label="暂无可比历史分位">'
            '<rect x="0" y="6" width="300" height="8" rx="4" fill="#e5e7eb"/>'
            '<text x="150" y="17" text-anchor="middle" font-size="9" fill="#6b7280">待数据 / 不适用历史分位</text>'
            '</svg>'
        )
    try:
        value = max(0.0, min(1.0, float(pct)))
    except (TypeError, ValueError):
        value = 0.0
    x = value * 300.0
    state = str(clue.get("state") or "")
    kind = str(clue.get("kind") or "")
    if kind == "us":
        color = "#2563eb"
    elif state == "高估":
        color = "#dc2626"
    elif state == "低估":
        color = "#15803d"
    else:
        color = "#6b7280"
    label = f"{clue.get('index') or clue.get('code')} 历史分位 {value * 100:.1f}% {state}"
    return (
        f'<svg viewBox="0 0 300 20" role="img" aria-label="{_esc(label)}">'
        '<rect x="0" y="6" width="300" height="8" rx="4" fill="#e5e7eb"/>'
        '<rect x="0" y="6" width="90" height="8" fill="#cdebd9"/>'
        '<rect x="90" y="6" width="120" height="8" fill="#eef1f5"/>'
        '<rect x="210" y="6" width="90" height="8" fill="#f7d9d9"/>'
        '<line x1="90" y1="3" x2="90" y2="17" stroke="#9ca3af" stroke-width="1"/>'
        '<line x1="210" y1="3" x2="210" y2="17" stroke="#9ca3af" stroke-width="1"/>'
        f'<circle cx="{x:.1f}" cy="10" r="5" fill="{color}" stroke="#ffffff" stroke-width="1.5"/>'
        '</svg>'
    )


def _render_weekly_body(review: Mapping[str, Any], *, standalone: bool = True) -> str:
    summary = review.get("summary") if isinstance(review.get("summary"), Mapping) else {}
    action = str(summary.get("action") or "no_action")
    meta = _ACTION_META.get(action, _ACTION_META["no_action"])
    headline = str(summary.get("headline") or "")
    reasons = [str(r) for r in (summary.get("reasons") or []) if str(r).strip()]
    primary_reason = reasons[0] if reasons else ""
    env_status = review.get("env_status") if isinstance(review.get("env_status"), Mapping) else {}
    dq_env = env_status.get("data_quality") if isinstance(env_status.get("data_quality"), Mapping) else {}
    refresh_env = env_status.get("last_refresh") if isinstance(env_status.get("last_refresh"), Mapping) else {}
    valuation_env = env_status.get("valuation") if isinstance(env_status.get("valuation"), Mapping) else {}
    holdings_status = review.get("holdings_status") if isinstance(review.get("holdings_status"), Mapping) else {}
    model = review.get("model") if isinstance(review.get("model"), Mapping) else {}
    band = review.get("band") if isinstance(review.get("band"), Mapping) else {}
    band_pct = float(band.get("min_deviation_pct") or 1.0)
    deviations = review.get("deviations") if isinstance(review.get("deviations"), list) else []
    trades = review.get("trades") if isinstance(review.get("trades"), list) else []
    clues = review.get("valuation_clues") if isinstance(review.get("valuation_clues"), list) else []
    checklist = review.get("checklist") if isinstance(review.get("checklist"), list) else []

    model_label = f"{model.get('id') or '10a'} {model.get('name') or ''}".strip()
    data_alerts = review.get("data_alerts") if isinstance(review.get("data_alerts"), list) else []

    def env_pill(label: str, env_map: Mapping[str, Any], extra: str = "") -> str:
        status = str(env_map.get("status") or "missing")
        cls = status if status in ("ok", "warn", "missing") else "missing"
        status_text = {"ok": "正常", "warn": "告警", "missing": "未生成"}.get(status, status)
        detail = extra or str(env_map.get("message") or "")
        title = f"{label}：{detail}" if detail else label
        return (
            f'<span class="wr-pill {cls}" title="{_esc(title)}">'
            f'{_esc(label)} · {_esc(status_text)}'
            f'{" · " + _esc(extra) if extra else ""}</span>'
        )

    # 数据健康 pills
    dq_extra = ""
    if dq_env.get("alerts"):
        dq_extra = f"{len(dq_env.get('alerts') or [])} 项"
    refresh_extra = ""
    if refresh_env.get("finished_at"):
        refresh_extra = str(refresh_env.get("finished_at"))[:10]
    valuation_extra = ""
    if valuation_env.get("as_of"):
        valuation_extra = f"as_of {valuation_env.get('as_of')}"

    # 偏离条 HTML
    if deviations:
        max_scale = 100.0
        dev_rows: list[str] = []
        for d in deviations:
            bucket = _esc(d.get("bucket") or "资产")
            target = float(d.get("target_pct") or 0.0)
            current = float(d.get("current_pct") or 0.0)
            dev_pp = float(d.get("deviation_pct_points") or 0.0)
            d_action = str(d.get("action") or "hold")
            d_label = str(d.get("action_label") or {"hold": "不动", "buy": "买入", "sell": "卖出"}.get(d_action, d_action))
            target_pos = max(0.0, min(max_scale, target)) / max_scale * 100.0
            current_width = max(0.0, min(max_scale, current)) / max_scale * 100.0
            band_left = max(0.0, target - band_pct)
            band_right = min(max_scale, target + band_pct)
            band_width = max(0.0, band_right - band_left) / max_scale * 100.0
            band_left_pct = band_left / max_scale * 100.0
            reason = str(d.get("reason") or "")
            dev_rows.append(
                f'<div class="wr-bar-row" data-bucket="{bucket}" data-action="{_esc(d_action)}">'
                f'<div class="wr-bar-head"><span><strong>{bucket}</strong> '
                f'<span class="wr-small">当前 {_fmt_pct(current)} / 目标 {_fmt_pct(target)}</span></span>'
                f'<span><span class="wr-pill {"high" if d_action == "sell" else "low" if d_action == "buy" else "missing"}">'
                f'{_esc(d_label)} · {_fmt_pct(dev_pp, 1, signed=True)} pp</span></span></div>'
                f'<div class="wr-bar-track" role="img" aria-label="{bucket} 当前 {_fmt_pct(current)} 目标 {_fmt_pct(target)}">'
                f'<span class="wr-bar-band" style="left:{band_left_pct:.1f}%;width:{band_width:.1f}%"></span>'
                f'<span class="wr-bar-fill {_esc(d_action if d_action in ("buy", "sell") else "hold")}" style="width:{current_width:.1f}%"></span>'
                f'<span class="wr-bar-target" style="left:{target_pos:.1f}%"></span>'
                f'</div>'
                f'<div class="wr-small">{_esc(reason)}</div>'
                f'</div>'
            )
        deviations_html = (
            f'<div class="wr-grid"><div>{ "".join(dev_rows) }</div>'
            f'<div><p class="wr-small">带宽：|偏离| &lt; {band_pct:.1f}% 或差额 &lt; '
            f'{_fmt_money(band.get("min_amount", 100))} 元 → 不动；触发后按规则给出买卖金额。</p>'
            + (
                '<h3>按规则买卖金额</h3><ul class="wr-trades">'
                + "".join(
                    f'<li><span><strong>{_esc(t.get("action_label") or t.get("action"))}</strong> '
                    f'{_esc(t.get("bucket") or "")}</span>'
                    f'<span>{_esc(_fmt_money(t.get("amount")))} 元</span></li>'
                    for t in trades
                )
                + "</ul>"
                if trades
                else '<p class="wr-small">本周无触发交易。</p>'
            )
            + "</div></div>"
        )
    else:
        deviations_html = (
            f'<div class="wr-empty"><p>尚未录入持仓或暂无偏离数据。</p>'
            f'<p class="wr-small">{_esc(holdings_status.get("message") or "")}</p></div>'
        )

    # 估值线索 HTML
    if clues:
        clue_cards = []
        for c in clues:
            state = str(c.get("state") or "待数据")
            kind = str(c.get("kind") or "")
            if kind == "us":
                pill_cls = "neutral"
            elif state == "高估":
                pill_cls = "high"
            elif state == "低估":
                pill_cls = "low"
            else:
                pill_cls = "missing" if state in ("待数据", "不适用") else "neutral"
            pct = c.get("percentile")
            pct_text = f"{_fmt_pct(float(pct) * 100)}" if pct is not None else "无分位"
            triggered = " · 条件卫星已触发" if c.get("triggered") else ""
            clue_cards.append(
                f'<div class="wr-clue" data-code="{_esc(c.get("code"))}" data-kind="{_esc(kind)}">'
                f'<div class="wr-clue-head"><strong>{_esc(c.get("index") or c.get("code"))}</strong>'
                f'<span class="wr-small">{_esc(c.get("code"))}</span>'
                f'<span class="wr-pill {pill_cls}">{_esc(state)} · {_esc(pct_text)}{_esc(triggered)}</span></div>'
                f'{_render_valuation_svg(c)}'
                f'<p>{_esc(c.get("implication") or "")}</p>'
                f'</div>'
            )
        clues_html = (
            '<div class="wr-legend"><span>低估 ≤30%</span><span>中性 30%-70%</span>'
            '<span>高估 ≥70%</span><span>美股仅信息展示、不机械触发</span></div>'
            f'<div class="wr-grid">{"".join(clue_cards)}</div>'
        )
    else:
        clues_html = '<p class="wr-small">暂无估值数据，先刷新估值快照。</p>'

    # Checklist
    checklist_html = "".join(
        f'<li data-check="{_esc(item.get("id"))}"><span class="wr-check-box" aria-hidden="true"></span>'
        f'<span>{_esc(item.get("text"))}</span></li>'
        for item in checklist
        if isinstance(item, Mapping)
    ) or '<li><span class="wr-check-box" aria-hidden="true"></span><span>暂无待办</span></li>'

    # 折叠说明
    holdings_status_label = {
        "ok": "已录入",
        "missing": "未录入",
        "empty": "未录入",
        "error": "读取异常",
    }.get(str(holdings_status.get("status") or ""), str(holdings_status.get("status") or ""))
    more_items = [
        f"模型：{model_label}",
        f"结论规则：再平衡带宽 |偏离| < {band_pct:.1f}% 或差额 < {_fmt_money(band.get('min_amount', 100))} 元；数据过期/质量告警优先刷新核对。",
        f"数据质量：{dq_env.get('message') or '—'}",
        f"最近刷新：{refresh_env.get('message') or '—'}"
        + (f"（{refresh_env.get('finished_at')}）" if refresh_env.get("finished_at") else ""),
        f"估值快照：{valuation_env.get('message') or '—'}",
        "隐私：个人持仓只从本机私有文件只读，不进入仓库或静态站点；本页不包含真实密钥。",
    ]
    more_alerts = ""
    if data_alerts:
        more_alerts = '<ul class="wr-alerts">' + "".join(
            f"<li>{_esc(a)}</li>" for a in data_alerts[:8]
        ) + "</ul>"
    more_html = (
        '<ul class="wr-small">' + "".join(f"<li>{_esc(item)}</li>" for item in more_items) + "</ul>"
        + more_alerts
    )

    data_json = _safe_json(
        {
            "week_of": review.get("week_of"),
            "generated_at": review.get("generated_at"),
            "action": action,
            "summary": summary,
            "chart_data": review.get("chart_data"),
        }
    )

    return f"""
<section id="weekly-review" data-action="{_esc(action)}" aria-labelledby="wr-title">
  <style>{_weekly_css(standalone)}</style>
  <header class="wr-card">
    <div class="wr-eyebrow">WEEKLY REVIEW · 该不该动 · {_esc(review.get("week_of"))}</div>
    <h1 id="wr-title">本周「该不该动」复盘</h1>
    <div class="wr-meta">
      <span>模型：{_esc(model_label)}</span>
      <span>生成：{_esc(review.get("generated_at"))}</span>
      <span>下次复盘：{_esc(review.get("next_review_date"))}</span>
    </div>
  </header>

  <div class="wr-card">
    <div class="wr-hero">
      <div class="wr-badge {meta['cls']}" id="weekly-badge" data-action="{_esc(action)}">
        <div class="wr-badge-label">本周结论 · {_esc(meta['label'])}</div>
        <div class="wr-badge-main">{_esc(headline)}</div>
        <div class="wr-badge-reason">{_esc(primary_reason)}</div>
      </div>
      <div class="wr-side">
        <div class="wr-eyebrow">数据健康</div>
        <div class="wr-pills" id="weekly-health">
          {env_pill("数据质量", dq_env, dq_extra)}
          {env_pill("最近刷新", refresh_env, refresh_extra)}
          {env_pill("估值快照", valuation_env, valuation_extra)}
        </div>
        <p class="wr-small" style="margin-top:8px">持仓状态：{_esc(holdings_status_label)} · {_esc(holdings_status.get("message"))}</p>
      </div>
    </div>
  </div>

  <div class="wr-card" id="weekly-deviations">
    <h2>偏离与带宽</h2>
    {deviations_html}
  </div>

  <div class="wr-card" id="weekly-valuation">
    <h2>估值线索（仅按规则，不预测短期）</h2>
    {clues_html}
  </div>

  <div class="wr-card" id="weekly-checklist-card">
    <h2>下一步 checklist</h2>
    <ul class="wr-checklist" id="weekly-checklist">{checklist_html}</ul>
    <p class="wr-small" style="margin-top:8px">下次复盘日期：{_esc(review.get("next_review_date"))}（每周一次，纪律优先）。</p>
  </div>

  <div class="wr-card">
    <button type="button" class="wr-btn" id="weekly-more-toggle" aria-expanded="false" aria-controls="weekly-more">展开说明与数据来源</button>
    <div id="weekly-more" class="wr-more" hidden>
      {more_html}
    </div>
    <p class="wr-disclaimer" id="weekly-disclaimer">{_esc(review.get("disclaimer") or DISCLAIMER)}</p>
  </div>

  <script>
window.__WEEKLY_REVIEW__ = {data_json};
{_WEEKLY_JS}
  </script>
</section>
"""


def render_weekly_review_html(review: Mapping[str, Any], *, standalone: bool = True) -> str:
    """渲染自包含每周复盘 HTML（无外链；内联 CSS/SVG/JS；移动端适配）。"""
    body = _render_weekly_body(review, standalone=standalone)
    if not standalone:
        return body
    title = f"每周「该不该动」复盘 · {review.get('week_of') or ''}"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        "</head>\n<body>\n"
        f"{body}\n"
        "</body>\n</html>\n"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="基金投资定期刷新任务编排（顺序执行/超时/重试/锁/脱敏日志/状态）"
    )
    parser.add_argument("--list", action="store_true", help="列出注册任务（不执行）")
    parser.add_argument("--dry-run", action="store_true", help="只打印将执行的任务，不运行/不写状态")
    parser.add_argument(
        "--jobs",
        action="append",
        default=None,
        help="指定任务 id（逗号分隔或重复传入，如 valuation,hithink_fund；可单独选择 deploy）",
    )
    parser.add_argument(
        "--group",
        choices=GROUP_CHOICES,
        default=None,
        help="任务组：quick（默认）/full/all（all 不含 opt-in deploy）",
    )
    parser.add_argument("--json", dest="json_output", action="store_true", help="输出机器可读 JSON")
    parser.add_argument(
        "--root",
        default=None,
        help="隔离根目录（测试/隔离用：脚本相对它运行，私有状态落在 <root>/.local/share/fund-investment）",
    )
    parser.add_argument("--state-dir", default=None, help="显式覆盖本机私有状态目录（默认 ~/.local/share/fund-investment）")
    parser.add_argument("--no-retry", action="store_true", help="禁用重试（每任务只尝试一次）")
    parser.add_argument("--timeout", type=float, default=None, help="覆盖所有任务的超时秒数")
    return parser


def _parse_job_args(values: Sequence[str] | None) -> list[str] | None:
    if values is None:
        return None
    items: list[str] = []
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if part:
                items.append(part)
    return items or None


def _print_human(result: Mapping[str, Any], *, env: Mapping[str, str] | None = None) -> None:
    if result.get("locked"):
        print(redact_text(result.get("error") or "已有刷新任务正在运行", env=env), file=sys.stderr)
        return
    mode = "DRY-RUN" if result.get("dry_run") else "RUN"
    print(
        f"[{mode}] ok={result.get('ok')} exit_code={result.get('exit_code')} "
        f"summary={json.dumps(result.get('summary') or {}, ensure_ascii=False)}"
    )
    if result.get("log_path"):
        print(f"日志: {result.get('log_path')}")
    if result.get("status_path") and not result.get("dry_run"):
        print(f"状态: {result.get('status_path')}")
    if result.get("lock_recovered"):
        print(f"已回收陈旧锁: {result.get('lock_recovered')}")
    for job in result.get("jobs") or []:
        status = str(job.get("status") or "")
        detail = ""
        if status == "dry_run":
            detail = f"will_skip={job.get('would_skip') or '-'}"
        elif status == "skipped":
            detail = f"reason={job.get('skip_reason') or ''}"
        else:
            detail = f"attempts={job.get('attempts')} exit={job.get('exit_code')} error={job.get('error') or '-'}"
        print(f"  - {job.get('id')}: {status} ({detail})")
    if result.get("error") and not result.get("locked"):
        print(f"错误: {result.get('error')}", file=sys.stderr)


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Callable[..., Any] = subprocess.run,
    env: Mapping[str, str] | None = None,
    now: Any = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    environ: Mapping[str, str] = os.environ if env is None else env

    if args.list:
        jobs = list_jobs(env=environ)
        if args.json_output:
            print(json.dumps(jobs, ensure_ascii=False, indent=2))
        else:
            for job in jobs:
                flags = []
                if job.get("requires_network"):
                    flags.append("network")
                if job.get("requires_key"):
                    flags.append("key")
                if job.get("opt_in"):
                    flags.append("opt-in")
                print(
                    f"{job['id']} [{'/'.join(job.get('groups') or [])}] "
                    f"timeout={job.get('timeout')}s retries={job.get('retries')} "
                    f"deps={','.join(job.get('deps') or []) or '-'} flags={','.join(flags) or '-'}"
                )
                print(f"  {job.get('description')}")
                print(f"  cmd: {' '.join(job.get('command') or [])}")
                if job.get("outputs"):
                    print(f"  outputs: {', '.join(job.get('outputs') or [])}")
        return 0

    job_ids = _parse_job_args(args.jobs)
    if args.jobs is not None and job_ids is None:
        print("错误: --jobs 不能为空", file=sys.stderr)
        return 2
    try:
        result = run_jobs(
            job_ids=job_ids,
            group=args.group or "quick",
            dry_run=bool(args.dry_run),
            timeout_override=args.timeout,
            root=args.root,
            runner=runner,
            now=now,
            env=environ,
            private_dir=args.state_dir,
            no_retry=bool(args.no_retry),
        )
    except ValueError as exc:
        print(f"错误: {redact_text(exc, env=environ)}", file=sys.stderr)
        return 2
    if args.json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_human(result, env=environ)
    return int(result.get("exit_code") or 0)


if __name__ == "__main__":  # pragma: no cover - 由 scripts/run_refresh_jobs.py 调用
    raise SystemExit(main())
