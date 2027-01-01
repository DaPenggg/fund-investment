# 定期刷新任务编排与每周「该不该动」复盘（item 27）

本文档说明 `fund_portfolio/refresh_jobs.py`、`scripts/run_refresh_jobs.py` 的任务编排、每周复盘接口、隐私边界，以及 Orca automation / 本地 crontab 的定时接入方式。

> 定位：可信数据 + 简单稳健配置规则 + 强制纪律闭环。默认只做**本地构建**，不自动 `git push`、不预测短期、不承诺收益；所有复盘仅作纪律提示，不构成投资建议。

## 1. 任务注册表

注册表在 `fund_portfolio/refresh_jobs.py` 的 `JOB_REGISTRY`（`python3 scripts/run_refresh_jobs.py --list` / `--list --json` 可查看）。

| id | 组 | 命令（`python3` 以当前解释器 `sys.executable` 执行） | 超时 | 重试 | 网络 | 密钥 | 依赖 | 预期产物 |
| --- | --- | --- | ---: | ---: | --- | --- | --- | --- |
| `valuation` | quick/full/all | `scripts/fetch_valuation.py` | 90s | 1 | 是（蛋卷公开 API） | 否 | - | `data/valuation_snapshot.json` |
| `hithink_fund` | quick/full/all | `scripts/refresh_hithink.py --provider hithink-fund --json` | 120s | 1 | 是（同花顺 MCP fund） | 是：`HITHINK_FINANCE_API_KEY` | - | `data/hithink_market_snapshot.json`、`data/hithink_nav_snapshot.json` |
| `eastmoney_nav` | full/all（**不在 quick**） | `scripts/fetch_eastmoney.py` | 900s | 1 | 是（天天基金） | 否 | - | `data/fund_universe_nav.csv`、`data/fund_metadata.csv`、`data/fetch_report.json` |
| `fund_021550` | full/all（不在 quick） | `scripts/fetch_fund_021550.py` | 240s | 1 | 是（同花顺 fund + 天天基金 F10） | 是：`HITHINK_FINANCE_API_KEY` | - | `data/fund_021550_nav.csv`、`data/fund_021550_profile.json`、`data/fund_021550_comparison.json` |
| `model_forecasts` | quick/full/all | `scripts/update_model_forecasts.py` | 240s | 0 | 否 | 否 | `valuation` | `data/model_portfolios.json` |
| `quality_report` | quick/full/all | `python3 -m fund_portfolio.data_quality --write`（可选模块） | 120s | 0 | 取决于模块 | 否 | - | `data/data_quality_report.json`（若模块存在） |
| `build_pages` | quick/full/all | `scripts/build_pages.py --out site_dist` | 180s | 0 | 否 | 否 | `valuation`、`model_forecasts` | `site_dist/index.html` 等 |
| `deploy` | **opt-in**（默认组均不含） | `git push origin gh-pages` | 120s | 0 | 是 | 环境变量开关 `FUND_INVESTMENT_ALLOW_DEPLOY=1` | `build_pages` | 远端 `gh-pages`（高风险，默认不运行） |

约定：
- `eastmoney_nav` 较慢，只在 `full` / `all` 组；`deploy` 必须显式 `--jobs deploy` 且设置 `FUND_INVESTMENT_ALLOW_DEPLOY=1` 才会执行，避免无人值守误推送。
- `hithink_fund` / `fund_021550` 缺少 `HITHINK_FINANCE_API_KEY` 时状态为 `skipped`（附明确原因），不视为失败，不读取/打印 key 值；`/api` 日志与状态均做脱敏。
- `quality_report` 通过 `importlib.util.find_spec("fund_portfolio.data_quality")` 检测，可选模块尚未合入时自动 `skipped`，不报错。
- `deploy` 当前命令只推送本地已有 `gh-pages` 分支；若集成方需要「构建并同步 gh-pages」流程，请先确认部署脚本/工作树策略后再启用，切勿把 `git push` 塞回默认 `build_pages`。
- 执行顺序始终按注册表顺序（`valuation` → `hithink_fund` → `eastmoney_nav` → `fund_021550` → `model_forecasts` → `quality_report` → `build_pages` → `deploy`），显式 `--jobs` 也保持该顺序并去重。
- 依赖语义：依赖任务结果为 `failed`/`timeout`/`error`/`cancelled` 时，后续依赖它的任务 `skipped` 并写入原因；依赖为 `skipped`（如缺 key）不阻塞（例如下周复盘可继续用旧快照，但质量告警会提示先刷新）。依赖不在本次选择范围内时忽略。

## 2. CLI 与退出码

```bash
python3 scripts/run_refresh_jobs.py --list
python3 scripts/run_refresh_jobs.py --list --json
python3 scripts/run_refresh_jobs.py --dry-run --group quick --json
python3 scripts/run_refresh_jobs.py --group quick --json
python3 scripts/run_refresh_jobs.py --jobs valuation,hithink_fund --no-retry
python3 scripts/run_refresh_jobs.py --group full --json
python3 scripts/run_refresh_jobs.py --jobs deploy --json   # opt-in，需 FUND_INVESTMENT_ALLOW_DEPLOY=1
```

参数：
- `--list`：只列注册任务（不联网、不写状态）。
- `--dry-run`：校验选择与跳过条件，打印将执行命令与 `would_skip`，**不调用 runner、不创建锁/日志/状态目录**。
- `--jobs a,b`（可重复）：显式任务 id，非法 id 退出码 2。
- `--group quick|full|all`：默认 `quick`；`all` 不包含 opt-in 的 `deploy`。
- `--json`：输出机器可读 JSON（已脱敏）。
- `--no-retry`：每任务只尝试一次。
- `--timeout`：覆盖所有任务超时秒数。
- `--root <dir>`：隔离根目录（测试/隔离用）；脚本相对该目录运行，私有状态落在 `<dir>/.local/share/fund-investment/`，**测试不会写真实 home**。
- `--state-dir <dir>`：显式覆盖私有状态目录（也可用环境变量 `FUND_INVESTMENT_STATE_DIR`）。

退出码：
- `0`：全部 `ok` 或 `skipped`（`--dry-run` 也为 0）。
- `1`：有 `failed` / `timeout` / `error`，或单实例锁被占用（`locked: true`，不覆盖状态文件）。
- `2`：参数/任务 id 非法。
- `130`：被取消/收到中断（`KeyboardInterrupt` 或 `cancel_event`）。

`run_jobs(job_ids=None, *, group="quick", dry_run=False, timeout_override=None, root=None, runner=subprocess.run, now=None, env=None, private_dir=None, no_retry=False, backoff=None, lock_stale_seconds=3600, cancel_event=None, secrets=None) -> dict` 可编程调用；测试注入 fake `runner`（需接受 `cmd, capture_output=True, text=True, timeout=..., cwd=..., env=...`）、固定 `now` 和 `backoff=0.0`。

结果字典关键字段：`ok`、`exit_code`、`dry_run`、`locked`、`group`、`job_ids`、`jobs[]`（每项含 `id`、`status`、`exit_code`、`attempts`、`started_at`、`finished_at`、`duration_seconds`、`error`、`skip_reason`、`output_tail`、`command`、`would_skip`）、`summary`（各状态计数）、`failed_jobs`、`skipped_jobs`、`lock_recovered`、`log_path`、`status_path`。

## 3. 锁、日志、状态与失败处理

本机私有目录默认 `~/.local/share/fund-investment/`（权限尽量 0700，文件 0600），**不进入仓库/静态站点**：
- 单实例锁：`refresh.lock`，内容含 `pid`、`token`、`started_at`、`started_ts`、`host`。并发运行第二个 `run_jobs` 会返回 `locked: true`、`exit_code: 1`，不执行任务、不覆盖状态。
- 陈旧锁回收：锁文件损坏、持有 pid 已不存在、或持锁超过 `lock_stale_seconds`（默认 3600s，可传参覆盖）时自动回收并在日志/结果 `lock_recovered` 记录原因。
- 日志：`logs/refresh-YYYYMMDD.log`（追加写入），含每次尝试开始/结束、命令（脱敏）、stdout/stderr（截断/脱敏）、跳过/失败原因。
- 状态：`refresh_status.json`，每次非 dry-run 运行结束时**原子替换**（同目录临时文件 + `os.replace`），记录 `last_run`（起止时间、耗时、`ok`、`exit_code`、摘要、失败任务）与 `jobs`（本次各任务状态、耗时、尝试次数、exit_code、失败摘要、输出尾部）。
- 脱敏：所有命令行/输出/异常/状态/日志在落盘前统一 `redact_text`：替换已知密钥环境变量值（变量名含 KEY/TOKEN/SECRET/PASSWORD 等且值长度 ≥6），并匹配 `sk-*`、`Bearer *`、`api_key/token/secret/password=...` 等模式为 `***`。绝不写入 key 到仓库、日志、状态或报告。
- 超时隔离：每个任务用 `subprocess.run(timeout=...)` 单独超时；超时/非零退出按任务 `retries` 重试（默认最多 `retries+1` 次，`backoff` 默认按任务配置 0.5~2s，可传 `backoff=0` 禁睡），最终状态记 `timeout` / `failed`；启动失败/异常不重试。取消/中断会标记当前与剩余任务为 `cancelled` 并尽量释放锁、写入状态。

## 4. 每周「该不该动」复盘

### 4.1 接口

```python
from fund_portfolio.refresh_jobs import build_weekly_review, render_weekly_review_html

review = build_weekly_review(
    model_id="10a",          # 默认 10a
    now=None,                # 可注入固定时间用于测试
    root=None,               # 仓库根，默认项目根
    private_dir=None,        # 本机私有目录，默认 ~/.local/share/fund-investment
    holdings_path=None,      # 默认读本机私有 holdings.json（只读；不存在不报错）
    holdings=None,           # 测试/调用方可直接注入 {"transactions": [...]} 或 list
    models=None, nav_catalog=None, valuation=None,
    data_quality=None, refresh_status=None,   # 可注入离线数据
    save_review=False,       # True 时原子写入 private_dir/weekly/YYYY-Wxx.json
    stale_days=14, refresh_stale_days=10,
    min_deviation=0.01, min_amount=100.0,
    rebalance_rules_fn=None, # 可注入/测试外部规则函数
)
html = render_weekly_review_html(review, standalone=True)   # 自包含 HTML 字符串
```

真实读取（只读）：模型库 `data/model_portfolios.json`；本机私有持仓 `~/.local/share/fund-investment/holdings.json`（或 `FUND_INVESTMENT_HOLDINGS_FILE`）；估值快照 `data/valuation_snapshot.json`；数据质量报告（查找顺序：`data/data_quality_report.json`、`data/data_quality.json`、私有目录同名文件）；最近刷新状态 `private_dir/refresh_status.json`；可选 `fund_portfolio.rebalance_rules.evaluate_rebalance_rules`。

### 4.2 输出结构（dict）

```python
{
  "week_of": "2027-W01", "week_start": "2027-01-04", "week_end": "2027-01-10",
  "generated_at": "...",
  "model": {"id": "10a", "name": "...", "target": 10, "risk": "...", "targets": {...}, "conditions": [...]},
  "holdings_status": {"status": "ok|missing|empty|error", "configured": bool, "position_count": int, "path": str|None, "message": str},
  "env_status": {
    "data_quality": {"status": "ok|warn|missing", "alert": bool, "alerts": [...], "message": str, "as_of": ...},
    "last_refresh": {"status": "ok|warn|missing", "alert": bool, "failed_jobs": [...], "finished_at": ..., "age_days": ..., "message": str, "last_run": {...}},
    "valuation": {"status": "ok|stale|missing", "alert": bool, "as_of": ..., "age_days": ..., "message": str}
  },
  "summary": {"action": "no_action|review|rebalance|setup_needed", "headline": str, "reasons": [str, ...]},
  "positions": [...], "deviations": [{bucket, target_weight, current_weight, target_pct, current_pct, deviation_pct_points, diff, action, action_label, reason, ...}],
  "trades": [{bucket, action: "buy|sell", action_label, amount, fund_hint, reason}],
  "band": {"min_deviation": 0.01, "min_amount": 100.0, "min_deviation_pct": 1.0},
  "valuation_clues": [{code, index, kind, percentile, percentile_pct, state, implication, as_of, threshold_low, threshold_high, triggered, mechanical}],
  "checklist": [{"id": str, "text": str, "done": False}],
  "next_review_date": "YYYY-MM-DD",
  "chart_data": {"deviations": [...], "valuation": [...]},
  "rules_engine": {"used": bool, "status": "used|unavailable|fallback", "error": str|None},
  "warnings": [...], "data_alerts": [...],
  "data_sources": {"valuation_as_of": ..., "data_quality_status": ..., "last_refresh_at": ...},
  "disclaimer": "..."
}
```

结论优先级（纪律化、简短）：
1. 无持仓 / 持仓文件缺失或为空 → `setup_needed`（温和提示「尚未录入持仓」，不报错；不写仓库）。
2. 估值快照过期/缺失、候选质量报告告警、最近刷新过期/有失败任务、持仓核对告警 → `review`（先刷新核对，不按旧数据操作）。
3. 按规则触发偏离 → `rebalance`（给出按规则买卖金额；系统不会自动下单）。
4. 偏离都在带宽内（默认 `|偏离| < 1%` 或差额 `< 100 元` 视为不动）→ `no_action`。

估值线索口径：红利 `>=70%` 高估提示「持有不追高、不因高估机械卖出」；创业板/科创50 `<=30%` 才触发条件卫星；美股（NDX/SP500）仅信息展示、**不纳入机械估值均值回归、不机械触发**；`930955` 无历史分位时标记待数据、不编造。

### 4.3 可选模块预期接口（缺失时自动降级）

- `fund_portfolio.data_quality`（item 26）：
  - 存在性用 `importlib.util.find_spec` 判断；
  - 编排任务执行 `python3 -m fund_portfolio.data_quality --write`；
  - 报告建议写入 `data/data_quality_report.json`（或本机私有目录同名文件），包含 `status`（`ok`/`warn`/`error`）、`warnings` / `errors` / `checks` 与 `as_of`/`generated_at`。模块不存在时 `quality_report` 任务 `skipped`，复盘 `env_status.data_quality.status = "missing"` 不阻塞。
- `fund_portfolio.rebalance_rules`（item 25）：
  - 预期提供 `evaluate_rebalance_rules(transactions, *, model_id="10a", models=None, nav_catalog=None, valuation=None, min_deviation=0.01, min_amount=100.0, evaluation=None) -> dict`；
  - 返回 dict 可含 `action`（`no_action`/`review`/`rebalance`）、`headline`、`reasons`、可选 `trades`（`[{bucket/name, action: buy|sell, amount}]`）；
  - 复盘调用时做签名适配（也兼容首个位置参数命名为 `holdings`/`evaluation`）；模块不存在、函数缺失或抛错时自动降级为 `holdings.evaluate_holdings` 的粗略偏离，`rules_engine.status` 标 `unavailable`/`fallback`，并在 `error` 记录（脱敏）。

### 4.4 自包含 HTML

`render_weekly_review_html(review, standalone=True)` 输出单文件 HTML（`standalone=False` 返回可嵌入片段）：
- 无外链（无外部 CSS/JS/字体/图片/链接），内联 CSS 变量均带 fallback（`var(--bg, #f5f7fa)` 等）、内联 SVG 估值分位条、内联 JS 折叠说明与数据 JSON（`window.__WEEKLY_REVIEW__`）。
- 模块：本周结论大徽章 + 一句理由、数据健康小徽章（数据质量/最近刷新/估值快照）、偏离条与带宽（含按规则买卖金额）、估值线索条（低估/中性/高估区 + 指针）、下一步 checklist、折叠说明与免责声明。
- 移动端 360px 适配（flex/grid 换行、`overflow-wrap:anywhere`、无固定宽表格）。
- 测试会提取内联 JS 用 `node --check` 校验；HTML 仅包含复盘所需字段，不嵌入原始交易列表与密钥，仍属本机私有产物。

生成示例（不写仓库）：

```bash
python3 - <<'PY'
from pathlib import Path
from fund_portfolio.refresh_jobs import build_weekly_review, render_weekly_review_html

review = build_weekly_review(save_review=True)  # 保存 ~/.local/share/fund-investment/weekly/YYYY-Wxx.json
out = Path("~/.local/share/fund-investment/weekly/latest.html").expanduser()
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(render_weekly_review_html(review), encoding="utf-8")
print(review["summary"]["action"], review["summary"]["headline"])
PY
```

## 5. 定时接入（本任务不创建 automation / 不改系统 crontab）

推荐由 Orca automation 触发（在 Orca 中配置 automation 时使用如下命令/prompt，由协调者统一下发）：

```bash
# 集成后默认主工作区路径：$HOME/fund-investment
# 如在 worktree/其他目录运行，先 cd 到该仓库根目录（git rev-parse --show-toplevel）
cd "$HOME/fund-investment" && python3 scripts/run_refresh_jobs.py --group quick --json
```

本地仪表盘集成说明：`python3 -m fund_portfolio serve ...` 启动的 8765 服务会把每周复盘区块（`#weekly-review`）与数据质量区块（`#quality-section`）直接嵌入总览；数据质量区块只读展示本机私有 `~/.local/share/fund-investment/refresh_status.json`（若存在，不存在不报错），不会写回仓库。静态 Pages 不读取私有状态，`scripts/build_pages.py` 只使用公开 `data/` 与通用空持仓复盘。

建议节奏：
- 每个交易日收盘后或每日固定时间（如 18:30 Asia/Shanghai）跑 `--group quick`；
- 每周一次（如周日）跑 `--group full` 更新 `eastmoney_nav` / `fund_021550`；
- 每周一生成复盘（`build_weekly_review(save_review=True)`）并渲染 HTML；
- `deploy` 永远人工显式触发，不纳入定时任务。

本地 crontab 示例（若不用 Orca automation；注意 cron 不继承交互 shell 环境，key 放仓库外 0600 私有文件，不写仓库）：

```cron
# 私有环境：~/.config/fund-investment/env（chmod 600），内容示例：
#   export HITHINK_FINANCE_API_KEY='<本机 key>'
SHELL=/bin/bash
REPO="$HOME/fund-investment"
30 18 * * 1-5 cd "$REPO" && set -a && . "$HOME/.config/fund-investment/env" && set +a && python3 scripts/run_refresh_jobs.py --group quick --json >> "$HOME/.local/share/fund-investment/logs/cron.log" 2>&1
0 10 * * 6   cd "$REPO" && set -a && . "$HOME/.config/fund-investment/env" && set +a && python3 scripts/run_refresh_jobs.py --group full --json >> "$HOME/.local/share/fund-investment/logs/cron.log" 2>&1
# 每周一 08:30 生成复盘（示例；本地仪表盘总览也会只读展示）
30 8 * * 1   cd "$REPO" && set -a && . "$HOME/.config/fund-investment/env" && set +a && python3 -c "from fund_portfolio.refresh_jobs import build_weekly_review, render_weekly_review_html, resolve_private_dir; r=build_weekly_review(save_review=True); d=resolve_private_dir(); (d/'weekly').mkdir(parents=True, exist_ok=True); (d/'weekly'/'latest.html').write_text(render_weekly_review_html(r), encoding='utf-8')" >> "$HOME/.local/share/fund-investment/logs/cron.log" 2>&1
```

失败处理：查看 `refresh_status.json` 的 `last_run.failed_jobs` 与 `jobs` 失败摘要、`logs/refresh-YYYYMMDD.log`；缺 key/failed 任务在下次运行自动重试。有失败退出码非 0，Orca/cron 可按退出码告警；不要把 key 写进 crontab 行内或仓库。

## 6. 隐私边界

- 个人持仓只读自本机私有文件（默认 `~/.local/share/fund-investment/holdings.json`，可用 `FUND_INVESTMENT_HOLDINGS_FILE` 覆盖），不写入仓库、不进入静态站点、不进入 HTML 的外部资源。
- 每周复盘 JSON/HTML 属于本机私有产物，默认写入 `~/.local/share/fund-investment/weekly/`，权限 0600；不要 `git add` 私有目录。
- 刷新锁/日志/状态均在私有目录；日志与状态落盘前脱敏，不包含 API key；`deploy` 默认关闭且需要显式环境变量开关。
- 测试全部通过 `root`/`private_dir`/临时目录与 fake runner 注入，不访问真实网络、不写真实 home。
