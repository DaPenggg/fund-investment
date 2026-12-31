# fund-investment · 基金组合研究

面向个人投资者的**纯指数基金组合构建与研究工具**：覆盖「资产配置 → 指数基金筛选/基金池 → 组合分析与再平衡 → 前瞻预测/目标规划 → 可审计的自我进化研究」；全部使用 Python 3.10 标准库，本地离线可运行。

> **数据来源与声明**：真实数据来自天天基金/东方财富（指数基金复权净值与元数据；跟踪误差辅助使用腾讯行情/基准指数），截至 **2026-12-31**；仅研究演示，不构成投资建议；历史业绩不代表未来。
>
> **用户偏好范围**：A股只认可**红利指数**与「**低估时的创业板/科创50**」；不配置沪深300/中证500/中证1000/中证A500/上证50等A股宽基；美股只认可**纳斯达克100 与 标普500**；防守仓位保留**债券指数与货币指数**；**不配置黄金、不配置主动股票/混合基金**。

## 在线演示（GitHub Pages）

- 首页：<https://dapenggg.github.io/fund-investment/>
- 静态交互仪表盘：<https://dapenggg.github.io/fund-investment/dashboard.html>（真实数据、5 套模型、条件仓位状态、真实数据结论表、前瞻预测、指数基金池、自我进化面板 `#evolution-section`）
- 前瞻预测 / 情景与概率：<https://dapenggg.github.io/fund-investment/forecast.html>
- 竞品调研：<https://dapenggg.github.io/fund-investment/research.html>
- RSI 自我进化调研：<https://dapenggg.github.io/fund-investment/rsi-research.html>

本地构建静态站点：

```bash
python3 scripts/build_pages.py --out site_dist
```

生成 `index.html`、`dashboard.html`、`forecast.html`、`forecast.json`、`research.html`、`rsi-research.html` 与 `.nojekyll`；所有页面显著位置标注：**真实数据来源：天天基金/东方财富 · 截至 2026-12-31 · 仅研究演示，不构成投资建议**。

## 投资范围与数据文件

允许的真实指数基金（仅 `data/fund_metadata.csv` / `data/fund_universe_nav.csv` 中的 18 只，全部来自真实天天基金/东方财富数据，不伪造）：

| 指数类别 | 基金 | 说明 |
| --- | --- | --- |
| 红利指数 | 512890 红利低波ETF华泰柏瑞、510880 红利ETF华泰柏瑞、515080 中证红利ETF招商 | A股核心生息资产 |
| 创业板指数 | 159915 创业板ETF易方达 | **仅估值低估时条件卫星** |
| 科创板指数 | 588000 科创50ETF华夏、588080 科创50ETF易方达、588090 科创50ETF华泰柏瑞 | **仅估值低估时条件卫星** |
| 海外指数 | 513100 纳指ETF国泰、513300 纳斯达克ETF华夏、159941 纳指ETF广发、513500 标普500ETF博时 | 美股纳指100/标普500 |
| 债券指数 | 511010 国债ETF国泰、511260 十年国债ETF国泰、511360 短融ETF海富通、511220 城投债ETF海富通 | 防守压舱石 |
| 货币指数 | 511880 银华日利ETF、511990 华宝添益ETF、511660 货币ETF建信 | 流动性与条件 fallback |

- `data/fund_metadata.csv`：18 只真实被动指数基金元数据（已移除全部 A股宽基与黄金）。
- `data/fund_universe_nav.csv`：21,845 行真实复权净值，2022-01-04 至 2026-12-31。
- `data/fetch_report.json`、`scripts/fetch_eastmoney.py`：真实数据抓取诊断与可复现脚本。
- `data/valuation_snapshot.json` / `data/valuation_config.json`：估值条件快照与阈值配置（当前未接入真实估值数据，`percentile=null`、`status=pending_data`，不编造数字）。
- `data/sample_portfolio.json` / `data/sample_nav.csv`：示例组合 **「红利+低估创业板+美股 指数示例组合」**，6 只基金、2022-01-04 至 2026-12-30 共 **1,210 个共同交易日 × 6 只 = 7,260 行**，按共同最新净值与 100,000 元总资产计算份额，当前总市值 **100,000.00 CNY**。
  - 512890 红利低波 25% / 510880 红利ETF 15% / 513100 纳指100 15% / 513500 标普500 20% / 511010 国债ETF 15% / 511880 银华日利 10%
  - 创业板/科创50 当前估值待接入未触发，不放入示例组合；触发后由模型按条件权重自动配置。

## 条件卫星：创业板指 / 科创50 仅低估时配置

- **规则**：历史估值分位（PE/PB，0–1）≤ `buy_percentile_threshold`（默认 **0.30**）视为低估并触发；高估、数据缺失或 `status=pending_data` 均按未触发处理。
- **Fallback**：未触发时创业板/科创50 目标权重设为 **0**，原权重转入**货币指数**（等待低估机会），有效权重合计仍为 100%。
- **上限**：`10a 红利+低估成长+美股` 的条件成长卫星合计上限 15%（创业板指上限 10% + 科创50 上限 5%）；未触发时货币由 10% 增加到 25%。其他模型（6a/8a/10c/10d）不配置条件卫星。
- **当前状态**（`data/valuation_snapshot.json`，as_of 2026-12-31）：
  - 创业板指（399006）：PE/PB/percentile = null，status=pending_data → **待估值数据→未触发**，实际 0%，转入货币
  - 科创50（000688）：PE/PB/percentile = null，status=pending_data → **待估值数据→未触发**，实际 0%，转入货币
- **查看与更新**：
  ```bash
  python3 -m fund_portfolio valuation
  python3 -m fund_portfolio valuation --json
  ```
  未来接入同花顺 MCP/天天基金真实估值数据后，编辑 `data/valuation_snapshot.json` 对应指数的 `pe/pb/percentile/status`（`percentile` 为 0-1 历史分位）；`percentile <= 阈值` 时条件卫星自动生效。`data/valuation_config.json` 可调整阈值与 fallback。

## 真实数据结论与风险提示（历史不代表未来）

以下为真实复权净值统计（上游真实数据 2021-12 ~ 2026-12；不同起止日/复权口径会略有差异）：

| 标的 | 年化收益 | 年化波动 | 最大回撤 | 2026 年 | 夏普 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 科创50（588000/588080/588090） | 约 -2.9% ~ -3.4% | 34.1% | 约 55.5% | 约 -11.3% | 约 -0.14 |
| 创业板指（159915） | -7.9% | 31.6% | 55.7% | -31.6% | -0.31 |
| 红利低波（512890） | +10.8% | 15.6% | 14.0% | +7.2% | 0.57 |
| 红利ETF（510880） | +6.4% | 11.4% | 10.0% | +10.4% | - |
| 纳指100（513100） | +12.4% | 23.8% | 29.8% | +3.1% | - |
| 标普500（513500） | +11.6% | 17.5% | 19.5% | +1.3% | - |
| 国债ETF（511010） | +3.1% | 1.3% | 1.5% | - | - |
| 货币（511880） | +1.2% | 0.1% | - | - | - |

**结论**：科创板/创业板是「高波动、高回撤、长期从高点买入可能亏钱」的高 Beta 资产，只能作为**严格低估才买的小仓位卫星**，不能与红利/美股同等长期重仓；创业板与科创50 相关性约 **0.85**，高度同步、不互为分散。**红利 + 美股（+债券/货币压舱石）是数据支持的核心**。指数基金同样会有 30%–55% 级别回撤；历史业绩不代表未来，分散配置与长期持有不能消除亏损风险，也不保证收益；本仓库仅用于研究演示，不构成投资建议。

## 模型组合推荐（纯指数基金，精简为 5 套）

模型库 `data/model_portfolios.json` 仅保留 5 套（6a/8a/10a/10c/10d），只使用被动指数基金；不配置沪深300等A股宽基、不配置主动股票/混合基金、不配黄金。

| 目标年化 | ID | 名称 | 风险 | 有效指数类别权重（当前估值未触发） | 预期年化 | 预期波动 | 预期最大回撤 | 建议持有 |
| ---: | --- | --- | --- | --- | --- | --- | --- | --- |
| 6% | `6a` | 稳健红利固收+ | 稳健 | 红利 30% / 债券 60% / 货币 10% | 5.5%-6.5% | 6%-8% | 8%-10% | 1-3年 |
| 8% | `8a` | 红利+美股平衡 | 平衡 | 红利 25% / 海外 20%（纳指100 10% + 标普500 10%）/ 债券 45% / 货币 10% | 7%-8.5% | 11%-13% | 12%-16% | 1-3年 |
| 10% | `10a` | 红利+低估成长+美股 | 进取 | 红利 25% / 海外 35%（纳指100 15% + 标普500 20%）/ 债券 15% / 货币 25%（条件卫星 15% 未触发转入货币；名义含创业板指 10% + 科创50 5%） | 8.5%-11% | 15%-18% | 20%-25% | 3-5年 |
| 10% | `10c` | 美股红利·压舱石 | 进取 | 纳指100 25% / 标普500 35% / 红利低波 25% / 债券 10% / 货币 5% | 8%-10% | 15%-18% | 20%-28% | 3-5年 |
| 10% | `10d` | 纯三指数进取 | 进取 | 纳指100 30% / 标普500 40% / 红利低波 30% | 9%-12% | 18%-22% | 30%-40% | 5年以上 |

- `10a` 条件仓位展示（`models` CLI、`/api/models`、Web 卡片、`models --export` 一致）：
  - 创业板指（仅低估时）目标 10%（当前状态：待估值数据→未触发，实际 0%，转入货币；阈值：历史分位≤30%）
  - 科创50（仅低估时）目标 5%（当前状态：待估值数据→未触发，实际 0%，转入货币；阈值：历史分位≤30%）
- 风险提示：红利风格集中；创业板/科创50 高波动、高回撤（历史最大回撤约55%）且相关性约0.85，仅低估时小仓位配置；纳指与标普500高重叠、均为美元资产，存在汇率、QDII溢价/限购风险；历史收益与前瞻假设均不保证未来表现。

## 基金池与选基（仅指数基金）

完整方法论、字段、阈值与复核纪律见 [docs/fund-selection.md](docs/fund-selection.md)。18 只真实样本按 `index_strict` 筛选（截至 2026-12-31）结果：**13 通过 / 5 被拒**。

| 指数类别 | 通过基金 | 被拒基金（原因） |
| --- | --- | --- |
| 红利指数 | 512890、510880、515080 | 无 |
| 创业板指数 | 159915 | 无（但仅在估值低估时由模型配置） |
| 科创板指数 | 588000 | 588080、588090（同类相关性 1.00 > 0.98 去重，保留得分更高者） |
| 海外指数 | 513500、513100 | 159941（费率 1.00% > 0.80%）；513300（与 513100 相关性 1.00 > 0.98 去重） |
| 债券指数 | 511010、511260、511360、511220 | 无 |
| 货币指数 | 511990、511880 | 511660（费率 0.58% > 0.50%） |

- 规模 2–5000 亿（货币指数下限 20 亿）；费率上限：红利/创业板/科创板 0.60%、海外 0.80%、债券 0.50%、货币 0.50%（严格债券 0.40%）。
- 跟踪误差：红利 ≤5.5%、创业板/科创板 ≤3.0%；海外/债券/货币暂无数据时标注 N/A，不因空值误杀。
- 折溢价硬阈值 6%，真实异常口径值（>10%）忽略；相关性去重阈值 0.98（真实同类 ETF 相关性天然较高，仅剔除近乎同一指数的重复产品）。
- 模型导出与基金池映射：`models --export <id> --pool data/fund_pool.json`；10a 未触发时不会分配 159915/588000，全部转入货币基金；触发后自动包含。

## 快速开始与 CLI

```bash
python3 -m unittest discover -s tests -v

# 组合分析 / 再平衡 / 报告
python3 -m fund_portfolio analyze --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --risk-free-rate 0.02
python3 -m fund_portfolio rebalance --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --cash 10000
python3 -m fund_portfolio report --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --out report.md

# Web 仪表盘（http://127.0.0.1:8765）
python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765

# 模型与条件仓位 / 估值状态
python3 -m fund_portfolio models --target 10
python3 -m fund_portfolio models --export 10a --pool data/fund_pool.json --out data/models/10a_pool.json
python3 -m fund_portfolio valuation

# 选基 / 基金池
python3 -m fund_portfolio screen --nav data/fund_universe_nav.csv --meta data/fund_metadata.csv --rule index_strict --top 5 --show-rejected --out data/fund_pool.json

# 前瞻预测 / 目标规划
python3 -m fund_portfolio forecast --model 10a --years 5 --target 0.10 --runs 2000
python3 -m fund_portfolio forecast --all --years 5
python3 -m fund_portfolio plan --model 10c --goal 1000000 --years 10 --monthly 3000

# 自我进化（RSI）演示
python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
python3 -m fund_portfolio evolve score --root evolution_demo
python3 -m fund_portfolio evolve review --root evolution_demo
python3 -m fund_portfolio evolve approve lesson_equal_weight_all --root evolution_demo --reviewer user --note '门控通过'
python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote
python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md
```

主要子命令：`analyze`、`rebalance`、`report`、`serve`、`models`、`valuation`、`screen`、`forecast`、`plan`、`evolve`（`--json` 均支持机器可读输出；错误输入返回非零退出码与中文 stderr）。

### 示例组合输出（真实数据，截至 2026-12-30）

```text
=== 基金组合分析：红利+低估创业板+美股 指数示例组合 ===
数据区间: 2022-01-04 ~ 2026-12-30 | 频率: 日频 (年化因子 252) | 无风险利率: 2.00%
当前总市值: 100,000.00 CNY

[组合配置]
512890 红利低波ETF华泰柏瑞 红利指数 25.00% / 510880 红利ETF华泰柏瑞 红利指数 15.00%
513100 纳指ETF国泰 海外指数 15.00% / 513500 标普500ETF博时 海外指数 20.00%
511010 国债ETF国泰 债券指数 15.00% / 511880 银华日利ETF 货币指数 10.00%

[类别分布] 红利 40.00% / 海外 35.00% / 债券 15.00% / 货币 10.00%

[绩效] 组合区间收益 48.47% | 年化 8.59% | 年化波动 8.89% | 最大回撤 8.49% | 夏普 0.74
      512890 年化 9.92% / 510880 6.09% / 513100 12.05% / 513500 10.40% / 511010 3.00% / 511880 1.15%
```

## 前瞻预测与目标规划（2027-01-01 视角）

> **与真实历史数据严格分开**：`forecast`/`plan` 使用 `data/forward_assumptions.json` 的长期情景假设（2027-01-01），`analyze`/`models`/`screen` 展示 2026 及之前真实 NAV 历史；前瞻结果是基于假设与历史波动的概率推演，**不是预测或承诺，不构成投资建议**。详见 [docs/forward-looking.md](docs/forward-looking.md)。

- 假设范围已按偏好重构：保留/新增 **红利指数、红利低波、创业板指（仅低估期）、科创50（仅低估期）、标普500、纳斯达克100、海外指数、债券指数、货币指数**；**移除 A股宽基（沪深300等）与黄金假设**。创业板/科创50 假设波动 32%/34%，并明确其历史高回撤与仅低估时小仓位配置。
- `10a` 使用 **effective weights**：当前估值快照待接入 → 创业板/科创50 未触发，权重转入货币（货币 25%）；forecast 结果同时输出 `requested_allocation`、`valuation_conditions` 与 `conditional_display`。
- 使用月度 Student-t 肥尾蒙特卡洛（默认 2000 次、seed=42），历史 NAV 估计波动/相关性，数据不足回退假设；输出 1/3/5 年累计/年化分位、6%/10% 达标概率、亏损概率、最大回撤分位与 bull/base/bear 三情景；`plan` 反推月定投或给定定投下达标概率。

5 年预测对比（2027-01-01 视角，2000 次模拟，seed=42；`python3 -m fund_portfolio forecast --all --years 5` 实际输出）：

| 模型 | 预期年化(bear~bull) | 波动 | 年化中位 | 年化 p5~p95 | P(≥6%) | P(≥10%) | 亏损概率 | 回撤 p50/p95 |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| 6a 稳健红利固收+ | 3.6%~5.0% | 4.0% | 4.2% | 1.2%~7.4% | 17.3% | 0.2% | 1.2% | 4.1%/8.9% |
| 8a 红利+美股平衡 | 4.0%~5.7% | 5.2% | 4.6% | 0.7%~8.9% | 29.0% | 2.0% | 2.7% | 5.9%/12.6% |
| 10a 红利+低估成长+美股 | 4.3%~6.1% | 7.7% | 4.8% | -0.9%~11.1% | 37.1% | 8.7% | 8.2% | 10.0%/20.7% |
| 10c 美股红利·压舱石 | 5.3%~7.5% | 12.5% | 5.4% | -3.7%~15.7% | 45.9% | 22.4% | 16.3% | 17.6%/34.6% |
| 10d 纯三指数进取 | 5.8%~8.2% | 14.7% | 5.8% | -4.9%~18.0% | 48.9% | 27.3% | 18.7% | 20.9%/40.4% |

> 上表为当前假设下的真实模拟输出；6a/8a 等目标年化标签为模型长期目标区间，但当前前瞻假设下模拟中位低于目标，说明目标并非保证，需结合安全边际与自身风险承受能力规划。

- CLI 覆盖：`--assumptions PATH` 深合并覆盖文件、`--override dot.path=value`、`--no-historical`。
- Web 仪表盘「前瞻预测 / 情景与概率」区块与 `GET /api/forecast?model=10a&years=5&target=0.10`；静态页 `forecast.html`/`forecast.json` 由 `scripts/build_pages.py`（或 `scripts/build_forecast_page.py --out-dir ...`）生成，包含条件卫星状态、真实数据结论表、假设来源与免责声明。

## Web 仪表盘与接口

启动 `serve` 后访问 <http://127.0.0.1:8765>；页面包含：
- 组合 KPI、配置/类别分布、净值走势、持仓明细、相关性热力图、再平衡面板、分散度提示；
- **模型组合推荐**：5 套模型卡片，展示名义/有效权重、条件仓位状态（10a 当前待估值→未触发，实际 0%，转入货币）；
- **前瞻预测 / 情景与概率**：模型/期限/目标年化选择，运行 `api/forecast`；
- **投资偏好、条件卫星与真实数据结论**：真实数据表与结论；
- **选基 / 指数基金池**：6 个指数类别（含创业板/科创板条件）；
- **自我进化（RSI）面板**：真实 `evolution_demo/` 的概览、20 代适应度曲线、版本演进、被拒候选、Meta-evolution、lessons 证据门控、复现命令与文档链接；
- 深色/浅色主题与移动端适配；无外部 CDN/脚本依赖。

| 接口 | 说明 |
| --- | --- |
| `GET /api/dashboard?risk_free_rate=0.02&cash=0` | 组合分析、绩效、相关性、净值曲线、再平衡；可选 `model_id=10a&pool=1` |
| `GET /api/report?...&download=1` | Markdown 投研报告 |
| `GET /api/models?target=10` | 模型列表（5 套；target=10 仅 10a/10c/10d），每套含 `effective_index_category_weights`、`effective_sub_allocation`、`valuation_conditions`、`conditional_display` 与 `valuation` 当前状态 |
| `GET /api/models/export?id=10a` | 导出模型组合 JSON（使用 effective weights；未触发条件卫星不占权重并转入货币）；`&pool=1` 按基金池映射；`&format=dashboard` 载入仪表盘 |
| `GET /api/valuation` | 估值快照与创业板/科创50 条件触发状态（阈值、percentile、fallback） |
| `GET /api/screen?category=科创板指数&rule=index_strict` | 真实 18 只指数基金筛选结果（6 类别） |
| `GET /api/forecast?model=10a&years=5&target=0.10` | 前瞻预测（含 effective 权重、条件状态、三情景与免责声明） |
| `GET /api/evolution?root=evolution_demo` | 自我进化面板数据（哈希链重算校验） |

## 自我进化（RSI）

> RSI = Recursive Self-Improvement（递归自我进化），不是技术指标 RSI。详细架构见 [docs/rsi-architecture.md](docs/rsi-architecture.md)。

- 决策账本 `events.jsonl` 带 SHA-256 哈希链；`decisions.jsonl` 严格无前视；`outcomes.jsonl` 5/20/60 交易日前瞻评分；`lessons.json` 隔离区 + 证据门控；`versions/` 版本快照，支持晋升/回滚；`meta_genome` 随种群一起进化（机制层自进化）。
- **本次基于新偏好示例组合真实重跑结果（`evolution_demo/`）**：数据 2022-01-04 ~ 2026-12-30（1,210 观测）；55 条决策、165 条 outcomes、10 条 lesson 候选（`lesson_equal_weight_all` 通过门控并人工批准，其余 9 条 quarantined）；20 代 × 种群 30 × seed 42 × `--auto-promote`：训练 fitness `1.0954 → 1.9043`，**本次没有候选被晋升，生产版本保持 v0**，被拒候选 20 条；273 条事件哈希链校验通过。v0 训练夏普 1.0896、验证集夏普 0.6452（最大回撤 8.55%）、留出集夏普 0.3968（最大回撤 4.72%）。结果如实保留，未为好看调参；回测/模拟推演不代表未来收益，不构成投资建议。

## 数据格式

### 示例组合 `data/sample_portfolio.json`

```json
{
  "name": "红利+低估创业板+美股 指数示例组合",
  "base_currency": "CNY",
  "data_source": "天天基金/东方财富（复权净值）",
  "as_of": "2026-12-30",
  "funds": [
    {"code": "512890", "name": "红利低波ETF华泰柏瑞", "category": "红利指数", "target_weight": 0.25, "shares": 9829.362271},
    {"code": "510880", "name": "红利ETF华泰柏瑞", "category": "红利指数", "target_weight": 0.15, "shares": 4472.938721}
  ]
}
```

- `target_weight` 为小数且合计 1.0；每只基金提供 `shares` 或 `amount` 之一；`code` 唯一；`category` 为六类指数类别之一。

### 净值数据 `data/sample_nav.csv`

```csv
date,fund_code,nav
2022-01-04,512890,1.6158
2022-01-04,510880,2.5258
...
2026-12-30,511880,134.3656
```

- `date,fund_code,nav`；同一 `(date,fund_code)` 不重复；组合基金至少 2 个共同交易日；绩效/相关性使用共同交易日交集。

## 项目结构

```text
fund-investment/
├── README.md
├── docs/
│   ├── research.md / rsi-research.md
│   ├── fund-selection.md            # 指数基金池、阈值与条件规则
│   ├── forward-looking.md           # 前瞻假设、方法、局限
│   └── rsi-architecture.md          # RSI 架构、Web 面板与门控
├── data/
│   ├── sample_portfolio.json / sample_nav.csv
│   ├── fund_metadata.csv / fund_universe_nav.csv / fund_pool.json
│   ├── screening_config.json
│   ├── valuation_snapshot.json / valuation_config.json
│   ├── model_portfolios.json
│   ├── forward_assumptions.json
│   ├── fetch_report.json
├── evolution_demo/                  # 真实数据 RSI 演示产物（v0，无晋升）
├── scripts/
│   ├── fetch_eastmoney.py / generate_sample_data.py
│   ├── build_forecast_page.py / build_pages.py
├── fund_portfolio/
│   ├── ...（分析/再平衡/报告/模型/筛选/估值/预测/自我进化/Web/CLI）
│   ├── valuation.py                 # 创业板/科创50 估值条件与 fallback
│   ├── forecast.py / forecast_pages.py
│   ├── evolution_dashboard.py
│   └── preference.py                # 偏好范围与真实数据结论
└── tests/                           # 158 项单元与集成测试
```

## 状态

- 真实数据截至 **2026-12-31**；示例组合共同交易日截至 2026-12-30；全部标注「真实数据来源：天天基金/东方财富 · 截至 2026-12-31 · 仅研究演示，不构成投资建议」。
- 5 套模型（6a/8a/10a/10c/10d）、18 只真实基金（13 通过/5 被拒）、创业板/科创50 低估条件机制与 fallback、前瞻预测与目标规划、自我进化面板与静态 Pages 已同步。
- 测试：`python3 -m unittest discover -s tests -v` 全部通过。
