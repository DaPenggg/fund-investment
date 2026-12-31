# fund-investment · 基金组合研究

面向个人投资者的**基金组合构建与分析工具**：定义组合 → 穿透持仓与行业 → 计算收益与风险指标 → 输出再平衡建议与投研报告。

> 定位：轻量、本地优先、零外部服务依赖（Python 标准库即可运行），数据和计算逻辑可审计。

## 调研

动手前先调研了 GitHub 上同类优秀项目，详见 [docs/research.md](docs/research.md)；自我进化（RSI, Recursive Self-Improvement）方向的调研见 [docs/rsi-research.md](docs/rsi-research.md)，架构与算法说明见 [docs/rsi-architecture.md](docs/rsi-architecture.md)。核心结论：

| 参考项目 | Stars | 借鉴点 |
| --- | ---: | --- |
| [axiaoxin-com/investool](https://github.com/axiaoxin-com/investool) | 2.3k | 4433 基金筛选法、基金持仓相似度 |
| [UFund-Me/Qbot](https://github.com/UFund-Me/Qbot) | 18.9k | 量化研究平台模块划分、回测流程 |
| [MrDujing/FundCombination](https://github.com/MrDujing/FundCombination) | 59 | 组合持仓穿透、行业分布与基金特征分析 |
| [tuzaizi8/asset-allocation-management](https://github.com/tuzaizi8/asset-allocation-management) | 22 | 收益/风险指标口径、对账单导入 |
| [doongz/ChickenFarm](https://github.com/doongz/ChickenFarm) | 47 | 买卖记录、定投回测 |
| [abhimanyu003/basket-lab](https://github.com/abhimanyu003/basket-lab) | 5 | 组合再平衡回测 |
| [wiseodd/two-funds-rebalancer](https://github.com/wiseodd/two-funds-rebalancer) | 2 | 给定现金的再平衡分配算法 |
| [PyPortfolio/PyPortfolioOpt](https://github.com/PyPortfolio/PyPortfolioOpt) | 6.3k | 经典组合优化（有效前沿、风险平价） |
| [ranaroussi/quantstats](https://github.com/ranaroussi/quantstats) | 8.2k | 组合绩效指标定义 |
| [j-tide/fund-pulse](https://github.com/j-tide/fund-pulse) | 11 | 本地优先、简洁的持仓管理体验 |

## 项目规划（MVP）

- `fund_portfolio/` — 纯 Python 标准库实现的组合分析核心库
  - 组合配置与校验（基金代码、目标权重、金额）
  - 配置分布 / 类别分布
  - 区间收益、年化收益、年化波动、最大回撤、夏普比率
  - 基金相关性矩阵、持仓重叠度提示
  - 再平衡建议（含新增现金分配）
- `cli.py` / `python -m fund_portfolio` — 命令行入口
- `data/` — 示例组合配置与样本净值数据
- `tests/` — 单元测试
- `docs/` — 调研报告与设计说明

## 已实现功能

- **组合配置校验**：基金代码唯一、目标权重为小数且合计 100%、持仓方式为 `shares` 或 `amount` 二选一。
- **组合分析 `analyze`**：配置与当前权重、偏差、类别分布、组合与单基金绩效、相关性矩阵、分散度提示（基金数 < 3、单一基金 > 50%、类别 > 80%、高相关基金对）。
- **再平衡 `rebalance`**：按目标权重输出每只基金买入/卖出金额；`--cash` 模式只买不卖，按正缺口分配新增现金。
- **投研报告 `report`**：一键生成 Markdown 报告（配置、类别分布、绩效、相关性、分散度提示、再平衡建议）。
- **Web 仪表盘 `serve`**：标准库 `ThreadingHTTPServer` 提供本地单页仪表盘与 JSON/Markdown 接口，内联 CSS/JS、无外部 CDN、离线可用。
- **自我进化 `evolve`**：可审计决策账本、5/20/60 交易日前瞻评分、regime 识别、lessons 隔离区与证据门控、策略基因遗传进化、Meta-evolution（进化机制自身进化）、版本晋升/回滚与 Markdown 报告。
- **模型组合推荐 `models`**：内置目标年化 6%（6a/6b）、8%（8a 平衡档）、10%（10a/10b/10c/10d，含美股红利与纯三标的进取）共 7 套模型，支持按目标收益/风险筛选、导出可直接分析/再平衡的组合配置；Web 仪表盘可直接载入模型组合。
- **基金筛选 / 基金池 `screen`**：硬性门槛、4433 / 4433 严选同类排名、综合打分、相关性去重与 `fund_pool.json` 导出；支持 `models --export --pool` 与 Web「选基 / 基金池」界面。
- **机器可读输出**：所有子命令支持 `--json`（`evolve` 部分子命令支持）。
- **零第三方依赖**：仅使用 Python 3.10+ 标准库，可离线运行。

## 快速开始

环境要求：Python 3.10 及以上，无需安装任何第三方依赖。

```bash
# 运行全部单元测试
python3 -m unittest discover -s tests -v

# 组合分析（人读文本 / JSON）
python3 -m fund_portfolio analyze --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --risk-free-rate 0.02
python3 -m fund_portfolio analyze --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --risk-free-rate 0.02 --json

# 再平衡（无新增现金 / 新增 10000 元现金）
python3 -m fund_portfolio rebalance --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
python3 -m fund_portfolio rebalance --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --cash 10000

# 生成 Markdown 投研报告
python3 -m fund_portfolio report --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --out report.md

# 启动本地 Web 仪表盘（浏览器访问 http://127.0.0.1:8765）
python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765

# 模型组合推荐：查看 6% 与 10%（默认）、筛选 8% 平衡档、导出可分析组合
python3 -m fund_portfolio models
python3 -m fund_portfolio models --target 8
python3 -m fund_portfolio models --export 6a --nav data/sample_nav.csv --out data/models/6a.json

# 基金筛选 / 基金池：4433 严选并导出基金池，再按基金池生成模型组合
python3 -m fund_portfolio screen --nav data/fund_universe_nav.csv --meta data/fund_metadata.csv --rule 4433_strict --top 5 --show-rejected --out data/fund_pool.json
python3 -m fund_portfolio models --export 6a --pool data/fund_pool.json --out data/models/6a_pool.json

# 自我进化（RSI）完整演示流程（产物可写入 evolution_demo/）
python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
python3 -m fund_portfolio evolve score --root evolution_demo
python3 -m fund_portfolio evolve review --root evolution_demo
python3 -m fund_portfolio evolve approve lesson_equal_weight_all --root evolution_demo
python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote
python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md
```

示例数据说明：`data/sample_nav.csv` 为**合成样本数据**（5 只基金、2024-01-02 至 2025-12-31 工作日日频，共 522 个交易日 × 5 只 = 2610 行），由 `scripts/generate_sample_data.py` 以固定随机种子生成，重复运行结果一致。股票型波动较大、混合型居中、债券型平稳、货币型低波动近似单调递增，不同类别走势存在明显差异。

## CLI 用法

```text
python3 -m fund_portfolio <command> [options]

命令：
  analyze    分析组合配置、类别分布、绩效、相关性与分散度
  rebalance  生成再平衡或新增现金分配建议
  report     生成 Markdown 投研报告
  serve      启动本地 Web 仪表盘
  evolve     自我进化（RSI）研究引擎（init/score/review/approve/reject/run/promote/rollback/report/status）
  models     查看模型组合推荐并导出为组合配置
  screen     基金筛选 / 基金池：硬门槛、4433、综合打分与相关性去重
```

| 子命令 | 参数 | 说明 |
| --- | --- | --- |
| `analyze` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--risk-free-rate FLOAT`（默认 0.02）、`--json` | 输出组合配置、类别分布、绩效、相关性矩阵、分散度提示 |
| `rebalance` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--cash FLOAT`（默认 0）、`--json` | 输出每只基金买入/卖出金额；金额保留 2 位小数 |
| `report` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--out PATH`（必填）、`--risk-free-rate FLOAT`（默认 0.02）、`--cash FLOAT`（默认 0）、`--json` | 生成 Markdown 报告并写入 `--out` 路径 |
| `serve` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--host HOST`（默认 127.0.0.1）、`--port PORT`（默认 8765） | 启动本地 Web 仪表盘，Ctrl+C 正常退出 |
| `evolve` | 子命令 `init/score/review/approve/reject/run/promote/rollback/report/status`，公共 `--root PATH`（默认 `evolution`） | 自我进化（RSI）研究引擎，详见「自我进化（RSI）」章节 |
| `models` | `--target FLOAT`、`--risk 保守/稳健/平衡/进取`、`--all`、`--json`、`--export MODEL_ID`、`--pool PATH`、`--out PATH`、`--nav PATH`、`--total-assets FLOAT` | 查看/筛选模型组合，或导出可被 `analyze`/`rebalance` 使用的组合 JSON；带 `--pool` 时从基金池优选基金按得分加权生成 |
| `screen` | `--nav PATH`、`--meta PATH`、`--category 股票型/混合型/债券型/货币型`、`--rule 4433/4433_strict/all`、`--top N`、`--show-rejected`、`--out PATH`、`--json`、`--config PATH` | 基金筛选 / 基金池：输出每类 Top 通过基金与被拒原因 |

错误输入（文件缺失、权重合计不为 1、净值缺失等）会返回非零退出码并在 stderr 输出中文错误信息。

### 输出样例：`analyze`

命令：

```bash
python3 -m fund_portfolio analyze --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --risk-free-rate 0.02
```

输出：

```text
=== 基金组合分析：稳健增长示例组合 ===
数据区间: 2024-01-02 ~ 2025-12-31 | 频率: 日频 (年化因子 252) | 无风险利率: 2.00%
当前总市值: 85,610.60 CNY

[组合配置]
代码    名称                   类别    目标权重  当前权重  偏差     最新净值  当前市值
------  ---------------------  ------  --------  --------  -------  --------  ---------
110020  易方达沪深300ETF联接A  股票型    35.00%    23.31%  -11.69%    0.9979  19,958.00
161725  招商中证白酒指数A      股票型    20.00%    11.47%   -8.53%    1.2276   9,820.80
000171  易方达裕丰回报债券     债券型    25.00%    44.85%  +19.85%    1.2799  38,397.00
000198  天弘余额宝货币         货币型    10.00%    12.18%   +2.18%    1.0425  10,425.00
163402  兴全趋势投资混合       混合型    10.00%     8.19%   -1.81%    1.1683   7,009.80

[类别分布]
类别    目标权重  当前权重  偏差     当前市值
------  --------  --------  -------  ---------
股票型    55.00%    34.78%  -20.22%  29,778.80
债券型    25.00%    44.85%  +19.85%  38,397.00
货币型    10.00%    12.18%   +2.18%  10,425.00
混合型    10.00%     8.19%   -1.81%   7,009.80

[绩效]
对象                          区间收益  年化收益  年化波动  最大回撤  夏普比率
----------------------------  --------  --------  --------  --------  --------
组合                            14.59%     6.81%    12.39%    12.60%      0.39
110020 易方达沪深300ETF联接A     0.20%     0.10%    22.30%    24.29%     -0.09
161725 招商中证白酒指数A        19.39%     8.95%    27.07%    24.91%      0.26
000171 易方达裕丰回报债券       27.28%    12.37%     3.49%     1.53%      2.97
000198 天弘余额宝货币            4.24%     2.03%     0.06%     0.00%      0.46
163402 兴全趋势投资混合         17.21%     7.98%    14.42%    13.11%      0.41

[相关性矩阵]
        110020  161725  000171  000198  163402
------  ------  ------  ------  ------  ------
110020    1.00    0.51    0.10   -0.03    0.43
161725    0.51    1.00    0.12   -0.06    0.35
000171    0.10    0.12    1.00    0.01   -0.04
000198   -0.03   -0.06    0.01    1.00   -0.02
163402    0.43    0.35   -0.04   -0.02    1.00

[分散度提示]
- 组合分散度良好：基金数量、单一基金/类别集中度与相关性均处于合理区间。
```

`--json` 会输出同样内容的 JSON 对象，顶层键为 `portfolio`、`allocation`、`performance`、`correlation`、`diversification`。

### 输出样例：`rebalance`

无新增现金（标准再平衡）：

```bash
python3 -m fund_portfolio rebalance --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
```

```text
=== 组合再平衡：稳健增长示例组合 ===
当前总市值: 85,610.60 CNY
按目标权重再平衡：卖出高配、买入低配。

代码    名称                   当前权重  目标权重  当前市值   目标市值   操作  金额
------  ---------------------  --------  --------  ---------  ---------  ----  ---------
110020  易方达沪深300ETF联接A    23.31%    35.00%  19,958.00  29,963.71  买入  10,005.71
161725  招商中证白酒指数A        11.47%    20.00%   9,820.80  17,122.12  买入   7,301.32
000171  易方达裕丰回报债券       44.85%    25.00%  38,397.00  21,402.65  卖出  16,994.35
000198  天弘余额宝货币           12.18%    10.00%  10,425.00   8,561.06  卖出   1,863.94
163402  兴全趋势投资混合          8.19%    10.00%   7,009.80   8,561.06  买入   1,551.26

买入合计: 18,858.29
卖出合计: 18,858.29
净投入: 0.00
```

新增现金 10000 元（只买不卖）：

```bash
python3 -m fund_portfolio rebalance --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --cash 10000
```

```text
=== 新增现金分配：稳健增长示例组合 ===
当前总市值: 85,610.60 CNY
新增现金: 10,000.00（按正缺口比例分配，只买不卖，卖出金额为 0）

代码    名称                   当前权重  目标权重  当前市值   目标市值   操作  金额
------  ---------------------  --------  --------  ---------  ---------  ----  --------
110020  易方达沪深300ETF联接A    23.31%    35.00%  19,958.00  33,463.71  买入  5,325.95
161725  招商中证白酒指数A        11.47%    20.00%   9,820.80  19,122.12  买入  3,667.96
000171  易方达裕丰回报债券       44.85%    25.00%  38,397.00  23,902.65  持有      0.00
000198  天弘余额宝货币           12.18%    10.00%  10,425.00   9,561.06  持有      0.00
163402  兴全趋势投资混合          8.19%    10.00%   7,009.80   9,561.06  买入  1,006.09

买入合计: 10,000.00
卖出合计: 0.00
净投入: 10,000.00
现金使用: 10,000.00 | 剩余现金: 0.00
```

### 输出样例：`report`

```bash
python3 -m fund_portfolio report --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --out report.md
# 输出：报告已生成: report.md
```

`report.md` 包含：组合配置表、类别分布、绩效表（组合 + 各基金）、相关性矩阵、分散度提示、再平衡建议（若传入 `--cash` 则按新增现金模式给出只买不卖建议）。节选：

```markdown
# 基金组合投研报告：稳健增长示例组合

- 数据区间：2024-01-02 至 2025-12-31（522 个观测点，日频，年化因子 252）
- 无风险利率：2.00%
- 组合当前总市值：85,610.60 CNY

## 1. 组合配置

| 代码 | 名称 | 类别 | 目标权重 | 当前权重 | 权重偏差 | 最新净值 | 当前市值 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 110020 | 易方达沪深300ETF联接A | 股票型 | 35.00% | 23.31% | -11.69% | 0.9979 | 19,958.00 |
...
```

## Web 界面

启动命令：

```bash
python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765
```

启动后终端打印：

```text
基金组合仪表盘已启动: http://127.0.0.1:8765 (绑定 127.0.0.1:8765)
按 Ctrl+C 停止服务
```

浏览器访问 <http://127.0.0.1:8765> 即可查看完整单页仪表盘；按 `Ctrl+C` 正常关闭服务。页面 HTML 内联 CSS/JS，无任何外部 CDN 或额外文件依赖，可离线使用；首屏数据通过 `window.__INITIAL_DATA__` 内嵌，无需额外请求即可渲染。页面跟随系统 `prefers-color-scheme` 自动切换浅色/深色主题，并适配桌面与窄屏。

### 界面功能说明（文字版截图描述）

- **顶栏**：左侧标题「基金组合仪表盘」与组合名称；右侧展示数据区间、数据频率（日频/周频与年化因子）、当前总市值与无风险利率。
- **KPI 卡片**：一排 5 张卡片展示组合区间收益率、年化收益率、年化波动率、最大回撤、夏普比率，夏普卡片注明当前无风险利率。
- **配置区**：左侧为每只基金的目标权重 vs 当前权重水平条形图（带图例、百分比标签与权重偏差徽标）；右侧为类别分布的水平堆叠条，分别展示目标与当前权重并按类别着色，下方附图例与数值。
- **净值走势图**：纯 SVG 折线图，组合净值曲线加粗显示，图例标签可点击切换各基金；起点归一化为 1.000，悬停显示日期、各曲线原始净值与区间涨跌幅，坐标轴刻度自适应。
- **持仓明细表**：代码、名称、类别、目标/当前权重、偏差、最新净值、当前市值、区间收益、年化收益、年化波动、最大回撤、夏普比率，窄屏可横向滚动。
- **相关性热力图**：矩阵网格展示基金间相关系数，红色表示正相关、蓝色表示负相关、颜色越深绝对值越大，单元格显示两位小数并附颜色图例。
- **再平衡面板**：可输入「可用现金（元）」与「无风险利率（%）」，输入变化后防抖调用 `/api/dashboard` 实时刷新再平衡表（当前市值、目标市值、买入/卖出/持有、金额）以及买入合计、卖出合计、净投入、现金使用与剩余现金；输入非法时展示友好错误提示。
- **模型组合推荐**：卡片展示 6%/8%/10% 模型（ID、风险等级、目标年化、建议持有期、四类权重堆叠条、子类参考、预期年化/波动/回撤、基金类型提示与免责声明），支持按目标收益筛选；可勾选「使用基金池优选」；点击「载入此组合」调用导出接口并把该模型组合的分析与再平衡结果载入仪表盘（后续输入现金/无风险利率刷新也保持当前模型组合）。
- **选基 / 基金池**：按类别与筛选规则（4433 法则 / 4433 严选 / 仅硬门槛）展示各类通过基金表格（综合得分、近 1 年收益、最大回撤、夏普、Calmar、规模、经理年限、跟踪误差、通过原因）及可折叠的被拒基金列表与原因；默认加载 4433 严选结果。
- **分散度与风险提示**：列表展示提示，info 与 warn 使用不同颜色图标区分。
- **下载 Markdown 报告**：右上角按钮携带当前参数请求 `/api/report?...&download=1` 下载 `fund_portfolio_report.md`。

### 接口列表

| 方法与路径 | 说明 |
| --- | --- |
| `GET /` | 返回完整单页 HTML（内联 CSS/JS 与初始数据 `window.__INITIAL_DATA__`） |
| `GET /api/dashboard?risk_free_rate=0.02&cash=0` | 返回 JSON：`portfolio`、`allocation`（配置与类别分布）、`performance`（组合与各基金绩效）、`correlation`、`diversification`、`nav_series`（日期、组合与各基金净值曲线）、`rebalance`（给定 `cash` 的再平衡结果）与 `query` |
| `GET /api/report?risk_free_rate=0.02&cash=0` | 返回 `text/markdown` 投研报告文本（复用 `report` 逻辑）；追加 `download=1` 时带 `Content-Disposition: attachment` 下载 |
| `GET /api/models?target=6&risk=稳健` | 返回模型组合列表（可按目标年化/风险等级筛选）、类别权重、子类参考、预期区间、基金类型提示与免责声明 |
| `GET /api/models/export?id=6a` | 返回由模型生成的 portfolio JSON（同类别等权映射，按最新净值与 100000 元总资产计算份额）；`&format=dashboard` 返回可直接载入仪表盘的分析+再平衡数据；加 `&pool=1` 时从基金池通过基金按得分加权（单一基金 ≤35%）生成 |
| `GET /api/screen?category=股票型&rule=4433_strict` | 读取默认合成基金池数据并执行筛选，返回分类通过/被拒基金、指标、原因、得分、相关性矩阵与配置；规则支持 `4433` / `4433_strict` / `all` |
| `GET /api/dashboard?model_id=6a&pool=1&risk_free_rate=0.02&cash=10000` | 可选按模型组合（可叠加基金池优选）计算分析+再平衡数据 |
| 其它路径 / 非 GET 方法 | 返回 JSON 错误（404 / 405）；参数非法（如 `cash<0`、风险利率非数字或超出范围、模型 id/类别/规则不存在）返回 400/404 JSON `{"error": "..."}` |

示例：

```bash
curl 'http://127.0.0.1:8765/api/dashboard?risk_free_rate=0.02&cash=10000'
curl -OJ 'http://127.0.0.1:8765/api/report?risk_free_rate=0.02&cash=0&download=1'
curl 'http://127.0.0.1:8765/api/models?target=6'
curl 'http://127.0.0.1:8765/api/models/export?id=6a'
curl 'http://127.0.0.1:8765/api/screen?category=股票型&rule=4433_strict'
curl 'http://127.0.0.1:8765/api/models/export?id=6a&pool=1'
```

## 基金池与选基

完整方法论、字段说明、规则配置与复核纪律见 [docs/fund-selection.md](docs/fund-selection.md)。核心链路是**先资产配置（模型组合）→ 再同类选基（4433 排名 + 硬性门槛 + 综合打分）→ 组合层相关性去重 → 模型组合按基金池生成配置**。

- **合成示例基金池**：`data/fund_metadata.csv`（28 只合成基金，四类：股票型 12 / 混合型 4 / 债券型 8 / 货币型 4；含故意淘汰样本：规模过小/过大、成立不足 3 年、经理年限短、在管基金过多、跟踪误差大、高费率、机构持有过高、回撤大等，以及 10c/10d 对应的合成示例标的 513100 纳指100ETF、513500 标普500ETF、515080 红利低波ETF）与 `data/fund_universe_nav.csv`（约 5 年日频 35,856 行，约 911KB，随机种子固定，可重复生成）；脚本为 `scripts/generate_fund_universe.py`。**数据为合成示例，非真实基金净值，不构成投资建议。**
- **硬性门槛（`data/screening_config.json` 可配置）**：成立满 3 年、历史净值 ≥ 750 个交易日；一般规模 2–50 亿（货币 20–500 亿）；指数基金跟踪误差 ≤ 2%、费率 ≤ 0.8%、折溢价约束（字段存在时）；主动权益/混合经理任职 ≥ 5 年、在管 ≤ 10 只、最大回撤/夏普不差于同类中位数或阈值；债券优先纯债/中短债、最大回撤 ≤ 8%、机构持有 ≤ 80%、费率 ≤ 0.8%；货币规模 ≥ 20 亿、费率 ≤ 0.5%、回撤约束。
- **4433 法则 / 4433 严选**：先通过硬门槛的同类别基金池内排名；`1y/2y/3y/5y/YTD` 前 1/4，`6m/3m` 前 1/3（名次截止 `ceil(peer_count × fraction)`，至少 1）；缺窗口数据时跳过该窗口并记录说明，不崩溃。`4433_strict` 额外要求经理任职 ≥ 5 年、规模 2–50 亿；`all` 仅做硬门槛。
- **综合打分与去重**：夏普、Calmar、近 1 年收益、最大回撤、稳定性、费率、经理年限、规模、跟踪误差按同类百分位加权（权重可配置，债券子类型偏好有加分）；同类别内相关系数 > 0.85 时保留综合得分更高者并记录原因。
- **输出**：`--out` 导出按类别分组的 `fund_pool.json`（含指标、得分、通过/被拒原因、配置、相关性矩阵与免责声明）。
- **与模型组合集成**：`models --export <id> --pool data/fund_pool.json --out <path>` 从基金池每类通过基金按综合得分加权生成组合（单一基金权重上限 35%，类别基金不足时给出提示），生成结果可直接用对应 NAV 执行 `analyze`/`rebalance`。

```bash
# 筛选（4433 严选），展示每类 Top 5 与被拒原因，并导出基金池
python3 -m fund_portfolio screen \
  --nav data/fund_universe_nav.csv --meta data/fund_metadata.csv \
  --rule 4433_strict --top 5 --show-rejected --out data/fund_pool.json

# 按基金池生成模型组合并分析（使用基金池对应 NAV）
python3 -m fund_portfolio models --export 6a --pool data/fund_pool.json --out data/models/6a_pool.json
python3 -m fund_portfolio analyze --portfolio data/models/6a_pool.json --nav data/fund_universe_nav.csv
```

`4433_strict` 示例结果（合成数据）：股票型通过 510300、900102（被拒示例：512100 跟踪误差 2.80% > 2%，900101 经理任职 3.2 年/在管 12 只，900103 成立不足 3 年）；混合型通过 600001（600003 规模 60 亿超限，600004 经理任职 2.5 年）；债券型通过 700001、700002（700003 机构持有 85% > 80%，700004 费率/回撤超限，700005 规模 1.2 亿）；货币型通过 800001（800003 规模 8 亿 < 20 亿，800004 费率 0.90% > 0.5%）。

Web 入口：仪表盘新增「选基 / 基金池」区块，可按类别与规则筛选、查看通过基金表格与通过原因、展开被拒基金原因；`GET /api/screen?category=股票型&rule=4433_strict` 返回筛选 JSON，`GET /api/models/export?id=6a&pool=1&format=dashboard` 支持按基金池生成模型组合并载入分析。

## 模型组合推荐

模型组合库位于 `data/model_portfolios.json`，由 `fund_portfolio/model_portfolios.py` 加载并严格校验（四类权重合计 100%、类别仅限股票型/混合型/债券型/货币型、目标 6/8/10% 全覆盖、风险等级映射合理、子类参考占比合计 100%）。**模型只给出资产类别与子类参考占比，不推荐具体基金**；具体基金需由基金池/选基模块按类别与指标筛选后填入。

| 目标年化 | ID | 名称 | 风险等级 | 股票型 | 混合型 | 债券型 | 货币型 | 预期年化 | 预期波动 | 预期最大回撤 | 建议持有 |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| 6% | `6a` | 稳健固收+ | 稳健 | 20% | 10% | 60% | 10% | 5.5%-6.5% | 6%-8% | 8%-10% | 1-3 年 |
| 6% | `6b` | 偏债防守 | 保守 | 15% | 5% | 65% | 15% | 5%-6% | 4%-6% | 5%-7% | 1-3 年 |
| 8% | `8a` | 平衡配置 | 平衡 | 45% | 10% | 40% | 5% | 7%-8.5% | 11%-13% | 12%-16% | 3-5 年 |
| 10% | `10a` | 核心卫星（A股为主） | 进取 | 70% | 10% | 15% | 5% | 8.5%-11% | 15%-18% | 20%-25% | 5 年以上 |
| 10% | `10b` | 全球分散 | 进取 | 65% | 10% | 20% | 5% | 8%-10% | 13%-16% | 15%-20% | 5 年以上 |
| 10% | `10c` | 美股红利·压舱石 | 进取 | 85% | 0% | 10% | 5% | 8%-10% | 15%-18% | 20%-28% | 3-5 年 |
| 10% | `10d` | 纯三标的进取 | 进取 | 100% | 0% | 0% | 0% | 9%-12% | 18%-22% | 30%-40% | 5 年以上 |

说明（子类参考占比见 `data/model_portfolios.json`）：

- `6a` 稳健固收+：宽基指数打底、纯债/中短债为主、偏债混合增强、货币做流动性垫。
- `6b` 偏债防守：更高债券与货币仓位、较低权益暴露，以控制回撤和波动为首要目标。
- `8a` 平衡配置：股债相对均衡，权益端宽基为主并加入少量行业/主题与海外 QDII 分散。
- `10a` 核心卫星（A股为主）：股票型 70% 内部参考为 A 股宽基 40%、行业/主题 15%、海外 QDII 15%。
- `10b` 全球分散：股票型 65% 内部参考为 A 股宽基 35%、海外 20%、行业/主题 10%。
- `10c` 美股红利·压舱石：纳斯达克100 25% + 标普500 35% + 红利低波 25% 为权益核心，另配 10% 债券 + 5% 货币压舱石降低回撤；纳指与标普500 高重叠，均为美元资产，存在汇率与 QDII 溢价/限购风险。
- `10d` 纯三标的进取：纳斯达克100 30% + 标普500 40% + 红利低波 30%，纯权益三标的组合，长期收益潜力高但波动/回撤大，需能承受 30%+ 回撤并长期持有；纳指与标普500 重叠度高，需按年再平衡。

### 设计思路

- **目标收益倒推 + 风险预算**：先按目标年化收益（6%/8%/10%）与可承受回撤确定股/混/债/货的类别权重，再用子类参考占比（宽基/行业主题/海外/纯债/中短债/偏债混合/货币，以及 10c/10d 的纳指100/标普500/红利低波）细化风险来源。
- **分散约束**：模型层面单一类别权重 ≤70%（如 10a 股票型 70%）；具体选基时单一基金目标权重建议 ≤35%，同一类别内多只基金等权或按基金池评分分配，避免单只基金主导组合。`10c` 标普500 35% 与 `10d` 标普500 40% 为三标的模型的明确子类设计；基金池按子类匹配（纳指100/标普500/红利低波）时按模型子类权重分配，缺失对应标的时按股票型类别回退并给出提示。
- **美股 + 红利的历史与风险**：美股与红利低波长期历史年化收益较高，但估值处于高位时回撤可能很大，且存在汇率波动、QDII 溢价/限购、纳指与标普500 高重叠等问题；10c/10d 预期收益/波动/回撤均为基于长期假设的区间估计，不保证未来表现；建议至少每年检查并按目标再平衡。
- **再平衡纪律**：模型导出后可直接用 `analyze` / `rebalance` 计算当前权重偏差与买卖金额；建议定期检查并按目标权重再平衡，控制交易成本与风格漂移。
- **免责声明**：模型仅用于研究与资产配置参考，不构成投资建议；预期收益/波动/回撤是基于长期假设的区间估计，不保证未来表现。

### CLI 用法

```bash
# 列表（默认展示 6% 与 10%；--all 可显示 8% 平衡档）
python3 -m fund_portfolio models
python3 -m fund_portfolio models --target 6
python3 -m fund_portfolio models --target 8
python3 -m fund_portfolio models --target 10 --risk 进取
python3 -m fund_portfolio models --target 6 --json

# 导出模型为可被 analyze/rebalance 直接使用的 portfolio JSON
python3 -m fund_portfolio models --export 6a --nav data/sample_nav.csv --out data/models/6a.json
python3 -m fund_portfolio models --export 10a --nav data/sample_nav.csv --out data/models/10a.json --json
python3 -m fund_portfolio models --export 10c --nav data/sample_nav.csv --out data/models/10c.json
python3 -m fund_portfolio models --export 10d --pool data/fund_pool.json --out data/models/10d_pool.json

# 用现有命令分析/再平衡导出的组合
python3 -m fund_portfolio analyze --portfolio data/models/6a.json --nav data/sample_nav.csv
python3 -m fund_portfolio rebalance --portfolio data/models/6a.json --nav data/sample_nav.csv --cash 10000
```

导出规则：按模型类别权重，从给定 NAV 基金池中取同一类别基金；**同一类别内等权分配**（每只目标权重 = 类别权重 / 该类别基金数），按最新净值与总资产（默认 100000 元）计算份额，目标权重合计 100%。若 NAV 中缺少某类别的基金，会返回清晰错误。示例 `data/sample_nav.csv` 中股票型有 2 只、其余类别各 1 只，因此 `6a` 导出后股票型两只各 10%，混合/债券/货币分别为 10%/60%/10%。

Web 界面：仪表盘「模型组合推荐」区块（见「Web 界面」章节），支持按 6%/8%/10% 筛选、查看类别堆叠条与预期区间，并可点击「载入此组合」直接切换分析/再平衡视图。接口：

- `GET /api/models?target=6&risk=稳健`：返回筛选后的模型组合、类别权重、子类参考、预期区间、基金类型提示与免责声明。
- `GET /api/models/export?id=6a`：返回生成后的 portfolio JSON；`GET /api/models/export?id=6a&format=dashboard` 返回可直接渲染的组合分析+再平衡数据。

## 自我进化（RSI）

> 这里的 **RSI = Recursive Self-Improvement（递归自我进化）**，不是技术指标 RSI（相对强弱指标）。模块把现有分析工具升级为**可审计、可回滚、带证据门控**的基金组合研究系统，全部使用 Python 3.10 标准库，固定 `--seed` 离线可复现，不调外部 API、不自动下单。详细架构、数据流、门控/进化算法以及与 EvoStock/ATLAS/Evolver/ARSI 的对应关系见 [docs/rsi-architecture.md](docs/rsi-architecture.md)。

### 核心概念

- **决策账本（ledger）**：`events.jsonl`（append-only + SHA-256 哈希链）、`decisions.jsonl`（每轮决策的组合快照、regime、condition/action/confidence、hold/等权基线、规则版本、已批准 lessons、`data_cutoff` 与 `data_digest`）、`outcomes.jsonl`（5/20/60 交易日前瞻评分：actual / hold / equal_weight 的收益、年化波动、最大回撤、风险调整收益与相对基线胜负）。
- **市场状态（regime）**：基于组合净值 20/60 日均线趋势与 20 日滚动波动率历史分位数，输出 `bull_lowvol` / `bull_highvol` / `bear_lowvol` / `bear_highvol` / `sideways_lowvol` / `sideways_highvol` 等确定性标签，用于证据门控的跨状态检验。
- **经验隔离区（lessons）**：`lessons.json` 中的候选状态为 `quarantined → approved / rejected`；证据包含独立信号数、覆盖 regime 列表、扣费后风险调整收益提升、最大回撤是否恶化、样本外确认。默认门控：独立信号 ≥ 20、覆盖 ≥ 2 种 regime、扣费后风险调整收益提升 > 0、最大回撤不恶化、样本外确认。**只有 `approved` 能影响后续决策**，`quarantined/rejected` 只展示、不能约束行动。
- **策略基因与版本**：`genes.json` / `production.json` 保存当前生产基因；基线基因包含战略配置权重、再平衡带宽 `rebalance_threshold`、动量窗口/权重、RSI 窗口/阈值/权重（作为可选特征而非硬编码规则）、风险预算/风险厌恶参数。`versions/vN.json` 是每次晋升/基线的不可变快照（父版本、变更点、train/validation/holdout 指标、谱系、时间戳）。
- **进化与 Meta-evolution**：`run` 维护种群（基线 + 随机变异），在训练集评估 fitness（风险调整收益/夏普）→ 精英保留 + 锦标赛选择 → 交叉 + 变异 → 下一代；每个个体还携带 `meta_genome`（`mutation_scale`、`crossover_rate`、`selection_pressure`、`elitism`、`exploration_rate`），它随个体一起继承/变异/选择，并控制下一代的变异幅度、交叉率、选择强度、精英比例与探索比例——即“进化机制本身也被进化”。
- **接受与回滚**：候选在验证集风险调整收益严格高于当前生产且最大回撤不恶化、同时留出集不恶化时才允许晋升。`evolve run` **默认不自动晋升**（仅保存候选与建议），显式 `--auto-promote` 才更新 `production.json`；否则保留原版本并记录 `candidate_rejected` 及原因。`evolve promote <version|candidate>` 可人工晋升，`evolve rollback <version>` 可回滚并追加事件。

### 流程

```text
portfolio.json + nav.csv
        │
        ▼
  evolve init ──► meta.json / production.json(v0) / versions/v0.json
        │          decisions.jsonl（as_of 截断数据，严格无前视）
        ▼
  evolve score ──► outcomes.jsonl（5/20/60 交易日前瞻）
        │          lessons.json（quarantined + 证据 + 门控）
        ▼
  evolve review ──► evolve approve / reject（人工审批，追加事件）
        │
        ▼
  evolve run ──► 种群评估(train) → 选择/交叉/变异 → 验证/留出检查
        │          ├─ 通过 + --auto-promote → versions/vN.json + production.json
        │          └─ 未通过/未自动晋升 → candidate_rejected / candidate_recommended
        ▼
  evolve report ──► evolution_report.md（版本历史、meta 演化、适应度曲线、lesson 证据、局限）
```

### 命令与示例

```bash
# 1. 初始化：复制输入、记录基线版本与多轮历史决策
python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv

# 2. 对历史决策做 5/20/60 交易日前瞻评分，并归纳 quarantined lessons
python3 -m fund_portfolio evolve score --root evolution_demo

# 3. 查看候选及门控证据；approve/reject 进行人工审批
python3 -m fund_portfolio evolve review --root evolution_demo
python3 -m fund_portfolio evolve approve lesson_equal_weight_all --root evolution_demo --reviewer user --note 'gate passed'
python3 -m fund_portfolio evolve reject <lesson_id> --root evolution_demo --reason '...'

# 4. 运行进化（默认不自动晋升；demo 显式开启 --auto-promote）
python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote

# 5. 人工晋升/回滚与报告
python3 -m fund_portfolio evolve promote <version|candidate_id> --root evolution_demo
python3 -m fund_portfolio evolve rollback v0 --root evolution_demo --reason '回滚示例'
python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md
python3 -m fund_portfolio evolve status --root evolution_demo --json
```

示例输出（`evolution_demo/` 中的真实运行结果，时间戳与 `run_id` 后缀每次运行会变化，固定 seed 下指标与晋升结果可复现）：

```text
$ python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
已初始化进化根目录: evolution_demo
组合: 稳健增长示例组合 | 数据区间: 2024-01-02 ~ 2025-12-31
生产版本: v0 | 已记录历史决策: 21 条

$ python3 -m fund_portfolio evolve score --root evolution_demo
评分完成: 新增可用 outcomes 63 条，数据不足 0 条，跳过已存在 0 条；outcomes 总计 63 条
新归纳 lesson 候选: lesson_equal_weight_all、...（共 10 条）

$ python3 -m fund_portfolio evolve review --root evolution_demo
[lesson_equal_weight_all] quarantined | 在全部市场状态下向等权基准靠拢可提升风险调整收益
  门控: 通过 | 信号数=21 | 覆盖状态=bear_lowvol,bull_lowvol,sideways_highvol,sideways_lowvol | 扣费后提升=0.0947 | 回撤恶化=否 | 样本外确认=是

$ python3 -m fund_portfolio evolve approve lesson_equal_weight_all --root evolution_demo
已批准 lesson: lesson_equal_weight_all（状态: approved）

$ python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote
=== 进化运行完成: run_s42_g20_p30_5a3269 ===
seed=42 generations=20 population=30 auto_promote=True
最优训练 fitness: 初始 0.8524 → 最终 1.5822
自动晋升 1 个版本:
  - v1（generation 6，父版本 v0）: momentum_lookback 60→61; rsi_weight 0.0→0.1597; ...
被拒绝候选: 19 个；当前生产版本: v1
```

示例产物在仓库 `evolution_demo/`：`events.jsonl`、`decisions.jsonl`、`outcomes.jsonl`、`lessons.json`、`genes.json`、`production.json`、`versions/v0.json`、`versions/v1.json`、`meta.json`、`inputs/` 与 `evolution_report.md`。该演示真实展示了：21 条历史决策、63 条前瞻 outcome、10 个 lesson 候选（2 个通过门控、1 个经人工批准）、20 代进化中训练 fitness 从 0.8524 提升到 1.5822、1 个版本自动晋升（v1，holdout 最大回撤从 7.08% 降至 6.56%），以及 19 个候选因验证/留出集未通过或回撤恶化被拒绝；留出集指标（v0 -0.1564 / v1 -0.1254）如实展示，没有修饰。

### 指标口径与防过拟合

- **无前视**：`make_decision` 先用 `as_of` 截断净值再计算任何特征/持仓/regime，并记录 `data_cutoff` 与 `data_digest`；`outcomes` 只使用 `as_of` 之后固定窗口（`as_of` 收盘至 `as_of+h` 交易日收盘）。`h` 超过可得未来数据时记录 `available=false`，不参与门控。
- **风险调整收益**：outcomes 与回测使用夏普比率（`(年化收益 - 无风险利率) / 年化波动`，波动为 0 时记 0）；交易成本默认单边 0.1%（可 `--cost-rate` 配置）。
- **回测时间口径**：T 日收盘使用 `<= T` 的数据计算信号并调仓（成本计入 T 日收盘净值），T+1 交易日按新权重获得收益；未调仓时持仓权重随净值自然漂移；基准为静态战略配置 + 每 20 个交易日定期再平衡，同等成本。
- **数据切分**：默认 train 50% / validation 25% / holdout 25%，按时间顺序切分，相邻区间 purge 5 个交易日防泄漏（`--data-split 0.5,0.25,0.25`、`--purge 5` 可配置）。密码学/哈希链事件流可 `verify_event_chain` / `replay_events` 重放校验。
- **局限声明**：示例数据为合成数据，进化在小样本/短历史上容易过拟合，报告与 holdout 指标可能为负或弱于基线；Meta-evolution 在小种群下可能仅温和变化。本项目仅用于研究与模拟，**不构成投资建议，不自动下单，不连接券商或外部行情 API**。

## 数据格式

### 组合配置 `data/sample_portfolio.json`

```json
{
  "name": "稳健增长示例组合",
  "base_currency": "CNY",
  "funds": [
    {
      "code": "110020",
      "name": "易方达沪深300ETF联接A",
      "category": "股票型",
      "target_weight": 0.35,
      "shares": 20000
    }
  ]
}
```

- `target_weight` 使用**小数**表示，单只基金在 `[0, 1]`，合计必须为 `1.0`（允许 `1e-6` 浮点误差）。
- 每只基金必须且只能提供 `shares`（持有份额，当前市值 = 最新净值 × 份额）或 `amount`（持有金额，当前市值直接取该金额）之一，且不能为负。
- `code` 在组合内唯一；`category` 为自由文本（如 股票型/混合型/债券型/货币型）。

### 净值数据 `data/sample_nav.csv`

```csv
date,fund_code,nav
2024-01-02,110020,0.9959
2024-01-02,161725,1.0282
...
```

- 必填列：`date`（`YYYY-MM-DD`）、`fund_code`、`nav`（正数）。
- 同一 `(date, fund_code)` 不能重复；组合中的每只基金都必须在 CSV 中存在且至少有 2 个共同交易日。
- 分析时按日期升序对齐，绩效与相关性使用**所有基金共同交易日**的交集区间；当前权重使用每只基金各自最新一条净值。

## 项目结构

```text
fund-investment/
├── README.md
├── docs/
│   ├── research.md                  # 竞品调研与 MVP 范围
│   ├── rsi-research.md              # 自我进化（RSI）调研与升级方案
│   ├── rsi-architecture.md          # RSI 模块、数据流、门控与 meta-evolution 架构
│   └── fund-selection.md            # 基金池与选基方法论、字段、规则与用法
├── data/
│   ├── sample_portfolio.json        # 示例组合（5 只基金，权重合计 100%）
│   ├── sample_nav.csv               # 合成的 2 年日频样本净值
│   ├── model_portfolios.json        # 6%/8%/10% 模型组合库（7 套资产配置模板）
│   ├── fund_metadata.csv            # 28 只合成基金元数据（四类，含淘汰样本与 10c/10d 标的）
│   ├── fund_universe_nav.csv        # 合成的 5 年日频基金池净值
│   ├── screening_config.json        # 选基规则、门控阈值、打分权重与相关性配置
│   └── fund_pool.json               # 4433 严选示例基金池（由 screen --out 生成）
├── evolution_demo/                  # RSI 演示运行产物（账本、lesson、版本、报告）
│   ├── events.jsonl / decisions.jsonl / outcomes.jsonl
│   ├── lessons.json / genes.json / production.json / meta.json
│   ├── versions/v0.json / versions/v1.json
│   ├── inputs/portfolio.json / inputs/nav.csv
│   └── evolution_report.md
├── scripts/
│   ├── generate_sample_data.py      # 确定性样本数据生成脚本
│   └── generate_fund_universe.py    # 确定性合成基金池数据生成脚本
├── fund_portfolio/
│   ├── __init__.py                  # 包导出
│   ├── __main__.py                  # python3 -m fund_portfolio 入口
│   ├── models.py                    # Fund / Portfolio / 绩效结果等数据模型
│   ├── data.py                      # 组合 JSON、净值 CSV 加载与校验、对齐、频率识别
│   ├── metrics.py                   # 收益、波动、回撤、夏普、相关性
│   ├── analysis.py                  # 组合分析：配置、类别、绩效、相关性、分散度
│   ├── rebalance.py                 # 再平衡与新增现金分配（分级精度守恒）
│   ├── report.py                    # Markdown 投研报告生成
│   ├── model_portfolios.py          # 模型组合库校验、筛选、CLI 与导出（支持基金池）
│   ├── screening.py                 # 基金筛选：硬门槛、4433、综合打分、相关性去重与基金池
│   ├── web.py                       # 标准库 HTTP 服务与 /api/dashboard、/api/report、/api/models、/api/screen 接口
│   ├── templates.py                 # 内联 CSS/JS 的单页仪表盘 HTML 模板
│   ├── evolution/                   # 自我进化（RSI）研究引擎
│   │   ├── storage.py               # JSON/JSONL、事件哈希链、校验与重放
│   │   ├── regime.py                # 市场状态（regime）识别
│   │   ├── genes.py                 # 策略基因、变异/交叉、meta_genome
│   │   ├── backtest.py              # 无前视回测、交易成本、切分与 purge
│   │   ├── gate.py                  # lesson 隔离区、证据门控、审批与规则应用
│   │   ├── ledger.py                # 决策/前瞻评分与 lesson 归纳
│   │   ├── engine.py                # 初始化、进化循环、晋升/回滚
│   │   ├── report.py                # evolution_report.md 生成
│   │   └── cli.py                   # evolve 子命令
│   └── cli.py                       # argparse CLI（analyze / rebalance / report / serve / evolve）
└── tests/
    ├── test_metrics.py              # 指标手算样例
    ├── test_data.py                 # 加载与配置校验、频率识别
    ├── test_analysis.py             # 组合分析逻辑
    ├── test_rebalance.py            # 再平衡守恒与边界、现金分配
    ├── test_cli.py                  # CLI 端到端 smoke test
    ├── test_web.py                  # Web 仪表盘接口与页面端到端测试
    ├── test_models.py               # 模型组合库、CLI 导出与 Web 接口测试
    ├── test_screening.py            # 4433、硬门槛、缺数据、去重、打分、CLI 与 Web 测试
    └── test_evolution_*.py          # 账本/regime/回测/基因/门控/进化与 CLI 测试
```

## 指标口径说明

- **分析区间与对齐**：取组合内所有基金净值的共同交易日（交集），按日期升序对齐。设共有 N 个净值点，则对应 N-1 个收益率区间。
- **日收益率**：`r_t = NAV_t / NAV_{t-1} - 1`。
- **区间收益率**：`NAV_end / NAV_start - 1`。
- **数据频率检测与年化因子**：计算相邻日期间隔（自然日）的中位数。中位数 `<= 4` 天判定为日频，年化因子 `252`；中位数在 `5 ~ 10` 天判定为周频，年化因子 `52`；其余频率不支持并报错。
- **年化收益率**：几何年化，`(NAV_end / NAV_start) ** (年化因子 / (N - 1)) - 1`。
- **年化波动率**：逐期收益率的样本标准差（`ddof=1`）乘以 `sqrt(年化因子)`。
- **最大回撤**：`max(1 - NAV_t / running_max(NAV))`，其中 `running_max` 为截至 t 的历史最高净值。
- **夏普比率**：`(年化收益率 - 无风险利率) / 年化波动率`；无风险利率通过 `--risk-free-rate` 传入（默认 0.02，年化小数）。年化波动率为 0 时夏普比率无定义，输出 `-`（JSON 中为 `null`）。
- **组合净值口径**：按初始目标权重加权的固定权重口径。组合日收益率 `r_p,t = Σ_i target_weight_i * r_i,t`，组合净值由日收益率累乘得到（初始净值 1.0）；组合区间收益/年化收益/波动/回撤/夏普均基于该组合净值与组合日收益率计算。
- **当前权重**：按每只基金最新净值计算当前市值（`shares × 最新净值` 或 `amount`），`当前权重_i = 当前市值_i / Σ 当前市值`；`偏差 = 当前权重 - 目标权重`。
- **相关性矩阵**：基金间共同交易日日收益率的皮尔逊相关系数；某基金收益率方差为 0 时输出 `-`（JSON 中为 `null`）。
- **分散度提示**：基金数量 < 3；单一基金目标权重 > 50%（或当前权重 > 50%）；单一类别目标权重 > 80%；任意两只基金相关系数绝对值 >= 0.85。
- **再平衡精度与守恒**：所有金额以“分”为最小单位，使用最大余数法（Hamilton 法）把当前总市值按目标权重分配到各基金，因此 `Σ 买入金额 == Σ 卖出金额` 且金额保留 2 位小数，净投入为 0。
- **新增现金分配（`--cash`）**：只买不卖，`卖出金额 = 0`。计算每只基金正缺口 `max(0, (当前总市值 + 现金) × 目标权重 - 当前市值)`，将全部现金按正缺口比例分配（若缺口总额小于现金则按缺口买入并留存剩余现金，理论上由于权重合计 100% 缺口总额不会小于现金）。输出中的目标市值为含新增现金后的理论目标市值 `(当前总市值 + 现金) × 目标权重`；分配同样以分计算并四舍五入到分，保证 `买入合计 <= 现金`，现金通常全部用完且 `剩余现金 = 0`。

## 状态

MVP、Web 仪表盘、自我进化（RSI）研究引擎、模型组合推荐与基金池选基已实现并提交：支持组合配置校验、组合分析（配置/类别分布/绩效/相关性/分散度提示）、再平衡（含新增现金只买不卖分配）、Markdown 投研报告、`--json` 输出、`serve` 本地 Web 仪表盘、`evolve` 决策账本/前瞻评分/lesson 证据门控/遗传进化/Meta-evolution/版本晋升回滚与报告、`models` 模型组合（6%/8%/10%）筛选导出与 `screen` 4433/严选/硬门槛/去重基金池；纯 Python 3.10 标准库实现，无第三方依赖。

- 示例数据：`data/sample_portfolio.json`、`data/sample_nav.csv`（确定性合成，2 年日频）
- RSI 演示产物：`evolution_demo/`（含账本、lessons、v0/v1 版本、`evolution_report.md`）
- 文档：[docs/rsi-research.md](docs/rsi-research.md)、[docs/rsi-architecture.md](docs/rsi-architecture.md)
- 模型组合：`data/model_portfolios.json`（7 套模型：6a/6b/8a/10a/10b/10c/10d），支持 CLI 筛选/导出、基金池优选、子类目标映射与 Web 筛选/载入
- 基金池与选基：`fund_portfolio/screening.py` + `data/fund_metadata.csv`（28 只合成基金）+ `data/fund_universe_nav.csv`（5 年日频）+ `data/screening_config.json`，支持 4433/4433 严选、相关性去重、`models --export --pool` 与 Web `/api/screen`
- 测试：`python3 -m unittest discover -s tests -v`，共 122 项测试全部通过（含 56 项原有测试、34 项进化引擎测试、12 项模型组合测试与 20 项基金筛选测试）
- 入口：`python3 -m fund_portfolio {analyze,rebalance,report,serve,evolve,models,screen} ...`
- 后续可迭代：持仓穿透与行业分布、定投/再平衡回测、数据源插件、把选基规则参数接入 RSI 证据门控进化。
