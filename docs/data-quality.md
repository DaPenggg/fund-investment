# 数据质量中心（Data Quality Center）

> 离线、纯 Python 标准库的数据质量检查引擎。只读取仓库本地数据文件并做结构/值域/新鲜度/来源/跨源一致性校验，不联网、不读取环境变量值、不修改业务数据文件。报告用于研究演示与稳定性监控，**不替代人工核对原始数据**。

## 1. 快速开始

```bash
# 生成 JSON 报告并写入默认路径 data/data_quality_report.json
python3 -m fund_portfolio.data_quality --write

# 打印 JSON / 自包含 HTML 片段到标准输出
python3 -m fund_portfolio.data_quality --json
python3 -m fund_portfolio.data_quality --html
python3 -m fund_portfolio.data_quality --html --fragment   # 非 standalone 片段，便于嵌入

# 指定参考日期与仓库根目录（测试/回溯）
python3 -m fund_portfolio.data_quality --today 2027-01-01 --root "$HOME/fund-investment" --json

# 定时告警：overall 达到 warn 或 error 时返回非零退出码
python3 -m fund_portfolio.data_quality --write --fail-on warn
python3 -m fund_portfolio.data_quality --write --fail-on error
```

- 不带 `--json/--html/--write/--out` 时默认执行 `--write`（写 `data/data_quality_report.json`）。
- `--out PATH` 可配合 `--write` 指定输出路径；`--fragment` 配合 `--html` 输出嵌入片段。
- 非法 `--today` 返回退出码 `2`；`--fail-on` 触发返回退出码 `1`。

## 2. 数据集注册表

注册表定义在 `fund_portfolio/data_quality.py` 的 `REGISTRY` 中（无需额外 JSON 文件）。每条记录包含：名称、相对路径、类型（json/csv）、是否必需、新鲜度阈值（天）、日期字段（`as_of_fields` 或 CSV `date_column`）、来源/docs 引用、以及校验器。当前覆盖 **24 个数据集**：

| 类别 | 数据集 id | 路径 | 类型 | 必需 | 新鲜度阈值 |
| --- | --- | --- | --- | --- | --- |
| 抓取报告 | `fetch_report` / `fetch_report_10y` | `data/fetch_report*.json` | json | 是 | 3 天 |
| 估值 | `valuation_snapshot` | `data/valuation_snapshot.json` | json | 是 | 7 天 |
| 估值样例 | `hithink_valuation_snapshot` | `data/hithink_valuation_snapshot.json` | json | 是 | 7 天 |
| 行情/净值快照 | `hithink_market_snapshot` / `hithink_nav_snapshot` | `data/hithink_*_snapshot.json` | json | 是 | 3 天 |
| 021550 资料 | `fund_021550_profile` / `fund_021550_comparison` | `data/fund_021550_*.json` | json | 是 | 7 天 |
| 官方资料 | `index_930955_factsheet` | `data/index_930955_factsheet.json` | json | 是 | 120 天（季度） |
| 外部链接 | `index_sina_links` | `data/index_sina_links.json` | json | 是 | 120 天 |
| 模型/基金池 | `model_portfolios` / `fund_pool` | `data/model_portfolios.json`、`data/fund_pool.json` | json | 是 | 120 天 / 7 天 |
| 元数据 | `fund_metadata` | `data/fund_metadata.csv` | csv | 是 | 400 天（静态，缺日期仅提示） |
| 净值历史 | `fund_universe_nav` / `fund_universe_nav_10y` / `fund_021550_nav` / `sample_nav` | `data/*nav*.csv` | csv | 是（`sample_nav` 可选） | 3 天 |
| 指数历史 | `index_930955_price` / `index_930955_total_return` / `index_930955_proxy_008114_nav` | `data/index_930955_*.csv` | csv | 是 | 3 天 |
| 研究/配置 | `forward_assumptions` / `valuation_config` / `screening_config` / `sample_portfolio` | `data/*.json` | json | 是（`sample_portfolio` 可选） | 120/400/400/120 天 |

阈值按数据性质设定并注释在 `FRESHNESS_NOTES`：行情/净值 3 天（覆盖周末/节假日），估值与快照 7 天，季度资料 120 天，年度/静态资料 400 天（无日期字段时只给 `info` 不降分）。

## 3. 检查项与状态语义

### 3.1 状态与评分

| 状态 | 图标 | 含义 |
| --- | --- | --- |
| `ok` | ✓ | 通过 |
| `info` | i | 口径/折溢价等提示，不影响数据集状态与分数（`counts.info` 统计） |
| `warn` | ! | 需要关注：过期、来源缺失、跳变、跨源容差外差异等 |
| `error` | ✕ | 阻断性数据问题：文件缺失（必需）、解析失败、schema 破坏、NaN/非正/越界、权重和不为 1、严重过期、校验器异常等 |

- 数据集状态 = 其检查项中最严重的非 `info` 状态；数据集得分 = `max(0, 100 - 35×error 数 - 10×warn 数)`。
- 总体状态 = 所有数据集状态与跨源校验状态（`warn/error`）中的最严重级别（`ok|warn|error`）。
- 总分 = 各数据集得分均值 − `5×跨源 warn 数` − `15×跨源 error 数`，裁剪到 `0-100`；`ok` 时下限 60。
- 告警 `alerts` 仅汇总 `warn/error` 检查项与跨源校验，按严重级别（`error > warn`）、数据集 id、消息确定性排序。

### 3.2 通用检查

1. **存在性与解析**：文件缺失时必需数据集 `error`、可选数据集 `warn`；空文件、CSV 空/无数据行、非 UTF-8 编码、JSON 损坏均 `error`。
2. **Schema/值域**：必需字段/列缺失、行宽不一致、重复代码/日期、日期乱序（`error`）、日期无法解析；数值 NaN/Infinity（JSON 额外有 `numeric_finite` 扫描）、非正、比例越界、权重和不为 1、模型/组合权重范围；CSV 空行/字段类型校验。
3. **跳变异常**（净值/价格时间序列）：单日涨跌幅超过阈值（默认 `±25%`，可在注册表 `jump_threshold` 调整）→ `warn`；若跳变日期落在 021550 分红除息日（来自 `fund_021550_profile.json`）附近则标记为“疑似分红/拆分除权”并降为 `info`（仅提示，不误报）。
4. **新鲜度**：解析 `as_of`/`fetched_at`/`verified_at` 或 CSV 最大 `date`，对比 `today`（默认系统今天，可注入 `YYYY-MM-DD`）：
   - `age_days = (today - as_of).days`；
   - `age_days <= 阈值` → `ok` / `fresh`；
   - `阈值 < age_days <= 2×阈值` → `warn` / `stale`；
   - `age_days > 2×阈值` → `error` / `very_stale`；
   - `age_days < 0`（数据日期晚于参考日）→ `warn` / `future`；
   - 无日期字段：静态/规则类数据集（`freshness_optional`）→ `info` / `unknown`；其余 → `warn`。
5. **来源标注**：递归检测 `source/data_source/provider/sources` 等来源字段、`disclaimer/note/docs` 等免责/说明字段，以及注册表声明的 `docs_refs`（要求 `docs/` 文件存在且包含文件名）和 `provenance_from` 伴生数据集；全部缺失 → `warn`，部分缺失 → `ok` 并在 detail 标注缺失项。
6. **敏感字段安全模式**：仅检测字段名（`api_key/secret/token/password/...`）与常见令牌文本模式，报告只记录字段路径/数量，**绝不记录字段值**，也不读取环境变量。

### 3.3 结构化校验与跨源校验（12 项）

结构化校验按数据集定制：估值分位范围（快照为 0-1 约定，综合分位 = PE/PB 分位均值，偏差 >0.01 给 `warn`）；同花顺行情/净值 summary 一致性；021550 分红记录条数/合计/日期；模型组合 `index_category_weights` 与 `sub_allocation` 权重和为 1（容差 0.005）；`fund_metadata.csv` 元数据值域；`index_930955_factsheet` 股息率 0-1 等。

跨源校验（`cross_checks`，按 id 确定性排序，输出 `left/right/diff`）：

| id | 校验 | 容差/口径 |
| --- | --- | --- |
| `valuation_930955_factsheet_vs_snapshot` | 估值快照 930955 PE/PB vs 中证官方 factsheet | 相对差 ≤ 5%（`CROSS_TOLERANCES["valuation_pe_pb_rel_pct"]`）；日期不同注明 |
| `valuation_hithink_vs_snapshot` | 同花顺 a-share 个股估值 vs 指数估值快照 | 无重叠代码 → `info`（口径不同不硬比）；有重叠则 PE/PB 容差 10% |
| `comparison_embedded_factsheet_vs_factsheet` | 021550 对比文件内嵌 factsheet vs 独立 factsheet | PE/PB 容差 5% 且 as_of 一致 |
| `nav_hithink_vs_csv_latest` | 同花顺净值快照 `eastmoney_latest_nav` vs 10 年 NAV CSV 最新值 | 绝对差 ≤ 0.5%，并校验日期一致 |
| `nav_hithink_adj_vs_csv_caliber` | 同花顺 `adj_nav` vs NAV CSV 最新值 | 差异 >1% 仅 `info` 提示（分红再投资/份额折算口径） |
| `market_price_vs_nav` | 场内价格 vs 单位净值 | 仅 `info` 提示折溢价（QDII/交易时点），极端 >100% 才 `warn` |
| `market_vs_pool_coverage` | 行情快照基金数 vs 基金池覆盖数 | 场外 `.OF` 代码无场内行情不误报；缺失池内场内代码才 `warn` |
| `metadata_vs_pool_codes` | `fund_metadata.csv` 代码 vs 基金池代码 | 基金池代码必须都在元数据；元数据可有多余备选 |
| `index_930955_price_vs_total_return` | 930955 价格指数 vs 全收益指数（H20955） | 计算累计收益差并注明价格指数不含分红，`info`；日期不对齐 `warn` |
| `nav_021550_profile_vs_csv` | 021550 档案最新净值 vs NAV CSV 末行 | 日期一致且单位/复权净值相对差 ≤ 0.1% |
| `fetch_report_vs_nav_csv` | 2 年/10 年抓取报告 vs NAV CSV | 基金代码集合与 `nav_rows`/行数一致 |
| `valuation_config_vs_snapshot_coverage` | 估值配置引用代码 vs 估值快照 | 配置代码必须都有快照覆盖 |

跨源检查任何异常都会被隔离为 `warn`，不会让整体报告崩溃；单个数据集校验器异常记录 `validator_error`（`error`），其余数据集与跨源检查继续执行。

## 4. 报告结构（稳定接口）

`build_quality_report(root=None, *, today=None) -> dict`：

```text
{
  "generated_at": "ISO8601 时间（每次运行变化）",
  "as_of_reference_date": "YYYY-MM-DD",
  "overall": {"status": "ok|warn|error", "score": 0..100,
              "counts": {"ok": n, "warn": n, "error": n, "info": n}},
  "datasets": [{
      "id", "name", "path", "kind", "status", "score",
      "checks": [{"id", "status", "message", "detail"?}],
      "age_days": int|null, "source": str|null, "as_of": "YYYY-MM-DD"|null
  }],  # 按 id 升序
  "cross_checks": [{"id", "name", "status", "message", "left", "right", "diff"?}],
  "alerts": [{"severity": "warn|error", "dataset", "message", "action"}],
  "ledger": {"algorithm": "sha256", "files": {"data/xxx": "hex sha256"}},
  "disclaimer": "..."
}
```

- **确定性**：所有列表按键/id 排序，浮点统一四舍五入；仅 `generated_at` 为运行时间（测试可忽略该字段比较）。
- **哈希账本**：对 `data/` 下所有常规文件（跳过隐藏文件与报告自身 `data/data_quality_report.json`，避免自引用）计算 sha256，便于发现数据悄悄变化与复现；账本不包含任何环境变量或密钥值。
- **HTML 渲染**：`render_quality_html(report, *, standalone=True) -> str`。输出自包含片段（内联 CSS/JS/SVG，无外链、无 `http(s)://` 字符串、无外链脚本/样式），包含：
  - 顶部总分环形 SVG + 状态徽章（正常/注意/告警）+ 检查项计数；
  - 各数据集状态矩阵（颜色 + 图标 + 文字 + 分数条）与可折叠检查项详情；
  - 新鲜度时间线（as_of、过期天数条、fresh/stale/very_stale/future/unknown 图标与文字）；
  - 跨源校验表（结论/检查/左/右/差异，横向滚动不撑破 360px 视口）；
  - 问题列表（按严重级别排序，错误默认展开，可折叠处理建议）；
  - 折叠说明「怎么读 / 出了什么问题该怎么办 / 免责声明」；
  - CSS 变量复用 `--bg/--surface/--surface-2/--text/--text-2/--border/--accent/--positive/--warn/--negative/--info` 并带 fallback，`standalone=False` 时仅返回 `<section class="dq-root">...</section>` 供仪表盘/静态 Pages 嵌入。

嵌入示例：

```python
from fund_portfolio.data_quality import build_quality_report, render_quality_html

report = build_quality_report()                      # 或传入 root / today
html_fragment = render_quality_html(report, standalone=False)
```

## 5. 定时告警用法

- 本地 cron / CI 示例：

```cron
# 每日 08:30 生成报告并写文件；出现 warn/error 时任务失败触发告警
# 集成后默认仓库路径：$HOME/fund-investment（worktree/其他目录请替换为实际仓库根）
30 8 * * * cd "$HOME/fund-investment" && python3 -m fund_portfolio.data_quality --write --fail-on warn
```

集成后在本地仪表盘「总览」Tab 的 `#quality-section` 只读展示 `data/data_quality_report.json` 与最近刷新状态，并提供命令说明；`GET /api/quality` 返回同一 JSON 报告；`python3 scripts/run_refresh_jobs.py --group quick --json` 的 `quality_report` 任务会调用 `python3 -m fund_portfolio.data_quality --write`。

- 仅对阻断性错误告警用 `--fail-on error`；告警状态可通过读取 `data/data_quality_report.json` 的 `overall.status` 与 `alerts` 做通知内容。
- 也可直接调用 `build_quality_report`，检查 `report["overall"]["status"]` 或 `report["alerts"]`。

## 6. 当前真实数据摘要（2027-01-01 生成）

- 数据集合计 24 个，检查项 `ok=164, warn=2, error=0, info=7`，`overall.status=warn`，总分 99，跨源校验 12 项全部 `ok/info`。
- 真实告警（如实保留，未修改业务数据文件）：
  1. `hithink_nav_snapshot.as_of=2027-01-03` 晚于参考日 2027-01-01（未来 2 天）→ 新鲜度 `warn`，需核对来源日期；
  2. `fund_metadata.csv` 中债券/货币 ETF 的 `premium_discount_pct` 绝对值远超 100%（如 511010=9462.05、511990=7057.826），系场内价格与复权净值口径差异（`screening_config.json` 已注明这些异常值需人工忽略/核对）→ 值域 `warn`，非数据文件损坏。
- 跨源提示（`info`）：930955 价格指数不含分红 vs 全收益指数累计收益差约 85.95 个百分点；场内价格 vs 单位净值最大偏离 18.67%（513100 QDII 折溢价）；同花顺 `adj_nav` 与 NAV CSV 有 5 只差异 >1%（分红再投资/份额折算口径）；同花顺 a-share 估值仅个股样例，与指数估值口径无重叠。

## 7. 已知局限

1. **不替代人工核对**：自动检查只能发现结构、范围、日期和已知跨源口径问题，无法判断上游数据本身是否准确。
2. **历史分位口径差异**：`valuation_snapshot.json` 的 `percentile` 是 0-1 的 PE/PB 分位均值（蛋卷口径），`valuation_config.json` 阈值同口径；`index_930955_factsheet.json` 只有 PE/PB 无历史分位，930955 在快照中为 `pending_data`。不同来源/不同日期（A 股 vs 美股、factsheet 月末 vs 快照交易日）的估值不会强行拉平。
3. **复权与全收益口径**：同花顺 `adj_nav`、东财复权净值 CSV、单位净值之间因分红再投资/份额折算存在差异，跨源校验按已知口径用 `info` 提示，默认不做替换或混算。
4. **新鲜度阈值是启发式**：周末/节假日、QDII 延迟、季度资料的更新节奏不同；阈值可在 `REGISTRY` 中调整并已注明设定依据，未来真实日期（`future`）仅提示核对来源日期。
5. **无日期/静态数据集**：`fund_metadata.csv` 与规则配置文件没有 `as_of`，只给 `info`，不判断过期。
6. **哈希账本范围**：仅覆盖 `data/` 下本地文件（排除报告自身与隐藏文件），不覆盖 `scripts/`、`docs/` 或远端来源；账本用于发现意外变化，不提供签名/防篡改保证。
7. **敏感字段检测**：仅为模式级安全提示（字段名/常见令牌格式），不会也无法证明仓库中不存在其他形式密钥；任何情况下不要把 key 写入仓库。
8. **HTML 为静态渲染**：折叠/展开仅用原生 `<details>` 与少量内联 JS，不依赖网络；嵌入宿主页面时如宿主 CSS 覆盖 `.dq-root` 变量，将按键名自动适配。
