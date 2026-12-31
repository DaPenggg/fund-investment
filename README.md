# fund-investment · 基金组合研究

面向个人投资者的**纯指数基金组合构建与研究工具**：只配置被动指数基金/ETF/指数联接/QDII 指数/债券指数/货币或同业存单指数（可选黄金 ETF），覆盖「资产配置 → 指数基金筛选/基金池 → 组合分析与再平衡 → 可审计的自我进化研究」；全部使用 Python 3.10 标准库，本地离线可运行。

> 定位：轻量、本地优先、零外部服务依赖（Python 标准库即可运行），数据和计算逻辑可审计。当前示例数据为**合成演示数据（截至 2026-12-31，2027 视角）**；真实行情数据仍需接入同花顺 MCP key（当前未配置）。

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
- **组合分析 `analyze`**：配置与当前权重、偏差、类别分布、组合与单基金绩效、相关性矩阵、分散度提示。
- **再平衡 `rebalance`**：按目标权重输出每只基金买入/卖出金额；`--cash` 模式只买不卖，按正缺口分配新增现金。
- **投研报告 `report`**：一键生成 Markdown 报告（配置、类别分布、绩效、相关性、分散度提示、再平衡建议）。
- **Web 仪表盘 `serve`**：标准库 `ThreadingHTTPServer` 提供本地单页仪表盘与 JSON/Markdown 接口，内联 CSS/JS、无外部 CDN、离线可用。
- **纯指数基金模型组合 `models`**：7 套仅使用被动指数基金/ETF/指数联接/QDII 指数/债券指数/货币或同业存单指数的模型（6a/6b/8a/10a/10b/10c/10d），展示指数类别权重、子类权重、预期区间与风险提示，支持筛选、导出与基金池优选。
- **指数基金筛选/基金池 `screen`**：只筛选被动指数基金；成立/规模/费率/跟踪误差（QDII 放宽）/折溢价/可选流动性硬门槛，可选 4433 同类相对排名、综合打分与相关性去重，导出 `fund_pool.json`。
- **自我进化 `evolve`**：可审计决策账本、5/20/60 交易日前瞻评分、regime 识别、lessons 隔离区与证据门控、策略基因遗传进化、Meta-evolution（进化机制自身进化）、版本晋升/回滚与 Markdown 报告。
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

# 纯指数模型组合：查看 6%/10%（默认）、8% 平衡档、导出（可叠加指数基金池）
python3 -m fund_portfolio models --target 10
python3 -m fund_portfolio models --export 10c --nav data/sample_nav.csv --out data/models/10c.json
python3 -m fund_portfolio models --export 10d --pool data/fund_pool.json --out data/models/10d_pool.json

# 指数基金筛选 / 基金池（默认 index_strict）：导出后可被 models --pool 使用
python3 -m fund_portfolio screen --nav data/fund_universe_nav.csv --meta data/fund_metadata.csv --rule index_strict --top 5 --show-rejected --out data/fund_pool.json
python3 -m fund_portfolio analyze --portfolio data/models/10c.json --nav data/sample_nav.csv

# 前瞻预测 / 情景与概率规划（2027-01-01 前瞻假设，不是预测或承诺）
python3 -m fund_portfolio forecast --model 10c --years 5 --target 0.10 --runs 2000
python3 -m fund_portfolio forecast --all --years 5
python3 -m fund_portfolio plan --model 10c --goal 1000000 --years 10 --monthly 3000

# 自我进化（RSI）演示流程（产物写入 evolution_demo/）
python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
python3 -m fund_portfolio evolve score --root evolution_demo
python3 -m fund_portfolio evolve review --root evolution_demo
python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote
python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md
```

示例数据说明：

- `data/sample_portfolio.json` 与 `data/sample_nav.csv`：**合成示例数据**，5 只指数基金、2024-01-02 至 2026-12-31 工作日日频，共 783 个交易日 × 5 只 = 3,915 行，覆盖 A股宽基指数/红利指数/债券指数/货币指数，由 `scripts/generate_sample_data.py` 固定随机种子生成，重复运行结果一致；`as_of` 为 **2026-12-31**。
- `data/fund_metadata.csv` 与 `data/fund_universe_nav.csv`：**合成指数基金池示例数据**，20 只被动指数基金（A股宽基 / 红利 / 海外 / 债券 / 货币 / 黄金），净值覆盖 2022-01-04 至 2026-12-31（约 5 年日频，24,627 行，约 626KB），由 `scripts/generate_fund_universe.py` 固定种子生成。**非真实基金净值，不构成投资建议**；真实行情数据仍需接入同花顺 MCP key（当前未配置）。

## CLI 用法

```text
python3 -m fund_portfolio <command> [options]

命令：
  analyze    分析组合配置、类别分布、绩效、相关性与分散度
  rebalance  生成再平衡或新增现金分配建议
  report     生成 Markdown 投研报告
  serve      启动本地 Web 仪表盘
  models     查看/筛选纯指数基金模型组合并导出组合配置
  screen     指数基金筛选 / 基金池：硬性门槛、可选相对排名、打分与去重
  forecast   前瞻预测：透明收益假设 + 历史/假设波动率 + 肥尾蒙特卡洛情景分析
  plan       目标规划：反推所需每月定投或估算给定定投下的达标概率
  evolve     自我进化（RSI）研究引擎（init/score/review/approve/reject/run/promote/rollback/report/status）
```

| 子命令 | 参数 | 说明 |
| --- | --- | --- |
| `analyze` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--risk-free-rate FLOAT`（默认 0.02）、`--json` | 输出组合配置、类别分布、绩效、相关性矩阵、分散度提示 |
| `rebalance` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--cash FLOAT`（默认 0）、`--json` | 输出每只基金买入/卖出金额；金额保留 2 位小数 |
| `report` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--out PATH`（必填）、`--risk-free-rate FLOAT`（默认 0.02）、`--cash FLOAT`（默认 0）、`--json` | 生成 Markdown 报告并写入 `--out` 路径 |
| `serve` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--host HOST`（默认 127.0.0.1）、`--port PORT`（默认 8765） | 启动本地 Web 仪表盘，Ctrl+C 正常退出 |
| `models` | `--target FLOAT`、`--risk 保守/稳健/平衡/进取`、`--all`、`--json`、`--export MODEL_ID`、`--pool PATH`、`--out PATH`、`--nav PATH`、`--total-assets FLOAT` | 查看/筛选纯指数模型组合，或导出可被 `analyze`/`rebalance` 使用的组合 JSON；带 `--pool` 时按指数类别/子类从基金池优选 |
| `screen` | `--nav PATH`、`--meta PATH`、`--category A股宽基指数/红利指数/海外指数/债券指数/货币指数/黄金指数`、`--rule index/index_strict/4433/4433_strict/all`、`--top N`、`--show-rejected`、`--out PATH`、`--json`、`--config PATH` | 仅筛选被动指数基金，输出每类 Top 通过基金与被拒原因 |
| `forecast` | `--model MODEL_ID` 或 `--all`、`--years N [N ...]`（默认 1 3 5）、`--target FLOAT`（小数如 0.10）、`--runs N`（默认 2000）、`--seed N`（默认 42）、`--assumptions PATH`、`--override PATH=VALUE`（可重复）、`--nav PATH`、`--metadata PATH`、`--no-historical`、`--json` | 前瞻收益区间、预期波动、持有期分位、6%/10% 达标概率、亏损/回撤分布与 bull/base/bear 三情景结果 |
| `plan` | `--model MODEL_ID`（必填）、`--goal FLOAT`（必填）、`--years N`（必填）、`--monthly FLOAT`（可选）、`--initial FLOAT`（默认 0）、`--target-return FLOAT`（可选）、`--runs N`、`--seed N`、`--assumptions PATH`、`--override PATH=VALUE`、`--nav PATH`、`--metadata PATH`、`--no-historical`、`--json` | 反推所需每月定投；给定定投时估算达成目标概率、期末资产分位与风险提示 |
| `evolve` | 子命令 `init/score/review/approve/reject/run/promote/rollback/report/status`，公共 `--root PATH`（默认 `evolution`） | 自我进化（RSI）研究引擎，详见「自我进化（RSI）」章节 |

错误输入（文件缺失、权重合计不为 1、净值缺失、非指数类别等）会返回非零退出码并在 stderr 输出中文错误信息。

### 输出样例：`analyze`

命令：

```bash
python3 -m fund_portfolio analyze --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --risk-free-rate 0.02
```

输出（截至 2026-12-31 的合成示例数据）：

```text
=== 基金组合分析：稳健增长示例组合 ===
数据区间: 2024-01-02 ~ 2026-12-31 | 频率: 日频 (年化因子 252) | 无风险利率: 2.00%
当前总市值: 91,057.60 CNY

[组合配置]
代码    名称                 类别         目标权重  当前权重  偏差     最新净值  当前市值
------  -------------------  -----------  --------  --------  -------  --------  ---------
110020  示例沪深300ETF联接A  A股宽基指数    35.00%    27.50%   -7.50%    1.2521  25,042.00
161725  示例红利低波ETF      红利指数       20.00%    10.48%   -9.52%    1.1927   9,541.60
000171  示例国债ETF          债券指数       25.00%    42.94%  +17.94%    1.3033  39,099.00
000198  示例货币ETF          货币指数       10.00%    11.69%   +1.69%    1.0643  10,643.00
163402  示例中证A500ETF      A股宽基指数    10.00%     7.39%   -2.61%    1.1220   6,732.00

[类别分布]
类别         目标权重  当前权重  偏差     当前市值
-----------  --------  --------  -------  ---------
A股宽基指数    45.00%    34.89%  -10.11%  31,774.00
红利指数       20.00%    10.48%   -9.52%   9,541.60
债券指数       25.00%    42.94%  +17.94%  39,099.00
货币指数       10.00%    11.69%   +1.69%  10,643.00

[绩效]
对象                        区间收益  年化收益  年化波动  最大回撤  夏普比率
--------------------------  --------  --------  --------  --------  --------
组合                          24.96%     7.44%    12.51%    20.21%      0.44
110020 示例沪深300ETF联接A    25.73%     7.66%    22.34%    27.35%      0.25
161725 示例红利低波ETF        16.00%     4.90%    27.64%    44.81%      0.10
000171 示例国债ETF            29.60%     8.72%     3.52%     5.26%      1.91
000198 示例货币ETF             6.42%     2.03%     0.06%     0.00%      0.42
163402 示例中证A500ETF        12.56%     3.89%    14.25%    22.40%      0.13

[相关性矩阵]
        110020  161725  000171  000198  163402
------  ------  ------  ------  ------  ------
110020    1.00    0.50    0.12   -0.01    0.44
161725    0.50    1.00    0.12   -0.06    0.37
000171    0.12    0.12    1.00    0.01    0.01
000198   -0.01   -0.06    0.01    1.00   -0.04
163402    0.44    0.37    0.01   -0.04    1.00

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
当前总市值: 91,057.60 CNY
按目标权重再平衡：卖出高配、买入低配。

代码    名称                 当前权重  目标权重  当前市值   目标市值   操作  金额
------  -------------------  --------  --------  ---------  ---------  ----  ---------
110020  示例沪深300ETF联接A    27.50%    35.00%  25,042.00  31,870.16  买入   6,828.16
161725  示例红利低波ETF        10.48%    20.00%   9,541.60  18,211.52  买入   8,669.92
000171  示例国债ETF            42.94%    25.00%  39,099.00  22,764.40  卖出  16,334.60
000198  示例货币ETF            11.69%    10.00%  10,643.00   9,105.76  卖出   1,537.24
163402  示例中证A500ETF         7.39%    10.00%   6,732.00   9,105.76  买入   2,373.76

买入合计: 17,871.84
卖出合计: 17,871.84
净投入: 0.00
```

新增现金 10000 元（只买不卖）：

```bash
python3 -m fund_portfolio rebalance --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --cash 10000
```

```text
=== 新增现金分配：稳健增长示例组合 ===
当前总市值: 91,057.60 CNY
新增现金: 10,000.00（按正缺口比例分配，只买不卖，卖出金额为 0）

代码    名称                 当前权重  目标权重  当前市值   目标市值   操作  金额
------  -------------------  --------  --------  ---------  ---------  ----  --------
110020  示例沪深300ETF联接A    27.50%    35.00%  25,042.00  35,370.16  买入  4,237.74
161725  示例红利低波ETF        10.48%    20.00%   9,541.60  20,211.52  买入  4,377.97
000171  示例国债ETF            42.94%    25.00%  39,099.00  25,264.40  持有      0.00
000198  示例货币ETF            11.69%    10.00%  10,643.00  10,105.76  持有      0.00
163402  示例中证A500ETF         7.39%    10.00%   6,732.00  10,105.76  买入  1,384.29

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

`report.md` 包含：组合配置表、类别分布、绩效表（组合 + 各基金）、相关性矩阵、分散度提示、再平衡建议。节选：

```markdown
# 基金组合投研报告：稳健增长示例组合

- 数据区间：2024-01-02 至 2026-12-31（783 个观测点，日频，年化因子 252）
- 无风险利率：2.00%
- 组合当前总市值：91,057.60 CNY

## 1. 组合配置

| 代码 | 名称 | 类别 | 目标权重 | 当前权重 | 权重偏差 | 最新净值 | 当前市值 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 110020 | 示例沪深300ETF联接A | A股宽基指数 | 35.00% | 27.50% | -7.50% | 1.2521 | 25,042.00 |
...
```

## Web 界面

启动命令：

```bash
python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765
```

启动后终端打印 `基金组合仪表盘已启动: http://127.0.0.1:8765`，浏览器访问 <http://127.0.0.1:8765>，按 `Ctrl+C` 正常关闭服务。页面 HTML 内联 CSS/JS，无任何外部 CDN 或额外文件依赖，首屏数据通过 `window.__INITIAL_DATA__` 内嵌；跟随系统 `prefers-color-scheme` 切换浅色/深色主题，适配桌面与窄屏。

### 界面功能说明（文字版截图描述）

- **顶栏**：标题「基金组合仪表盘」、组合名称、数据区间（截至 2026-12-31 示例数据）、数据频率、当前总市值、无风险利率。
- **KPI 卡片**：区间收益率、年化收益率、年化波动率、最大回撤、夏普比率（注明当前无风险利率）。
- **配置区**：目标权重 vs 当前权重水平条形图（图例、百分比标签、偏差徽标）；右侧指数类别分布堆叠条。
- **净值走势图**：纯 SVG 折线图，组合净值曲线 + 可切换指数基金；悬停显示日期、原始净值与区间涨跌幅。
- **纯指数模型组合推荐**：卡片展示 6a/6b/8a/10a/10b/10c/10d 七套**纯指数基金模型**，含指数类别堆叠条（A股宽基指数/红利指数/海外指数/债券指数/货币指数/黄金指数）、子类参考（纳指100/标普500/红利低波等）、预期年化/波动/回撤、风险等级、持有期、指数基金类型提示与风险提示；支持按 6%/8%/10% 筛选，可勾选「使用指数基金池优选」，点击「载入此组合」直接切换分析/再平衡视图。
- **选基 / 指数基金池**：仅被动指数基金；按指数类别与规则（指数筛选/指数严选/4433 排名/仅硬门槛）展示通过基金表格（综合得分、近1年收益、最大回撤、夏普、Calmar、规模、跟踪误差、折溢价、费率、通过原因）及可折叠被拒基金列表与原因。
- **持仓明细表**：代码、名称、指数类别、目标/当前权重、偏差、最新净值、当前市值、区间收益、年化收益、年化波动、最大回撤、夏普比率；窄屏可横向滚动。
- **相关性热力图**：矩阵网格展示相关系数，红色正相关、蓝色负相关、颜色越深绝对值越大，附颜色图例。
- **再平衡面板**：输入「可用现金（元）」「无风险利率（%）」，防抖调用 `/api/dashboard` 实时刷新再平衡表、买入/卖出合计、净投入、现金使用与剩余；非法输入给出友好提示；加载模型组合后刷新仍保持当前指数模型组合。
- **分散度与风险提示**：info/warn 不同颜色图标列表。
- **下载 Markdown 报告**：`/api/report?...&download=1` 下载 `fund_portfolio_report.md`。

### 接口列表

| 方法与路径 | 说明 |
| --- | --- |
| `GET /` | 返回完整单页 HTML（内联 CSS/JS 与初始数据 `window.__INITIAL_DATA__`，含 7 套纯指数模型与默认指数基金池筛选结果） |
| `GET /api/dashboard?risk_free_rate=0.02&cash=0` | 返回 JSON：组合分析、类别分布、绩效、相关性、分散度提示、nav_series 净值曲线与再平衡；可选 `model_id=6a&pool=1` 按指数模型/基金池计算 |
| `GET /api/report?risk_free_rate=0.02&cash=0` | 返回 `text/markdown` 投研报告；追加 `download=1` 时带 `Content-Disposition: attachment` 下载 |
| `GET /api/models?target=6&risk=稳健` | 返回纯指数模型组合列表（可按目标年化/风险筛选）、指数类别权重、子类参考、预期区间、指数基金类型提示、风险提示与免责声明 |
| `GET /api/models/export?id=10c` | 返回由纯指数模型生成的 portfolio JSON；`&format=dashboard` 返回可直接载入仪表盘的数据；`&pool=1` 时从指数基金池按指数类别/子类匹配（缺失时按权益指数类别回退并给 warnings） |
| `GET /api/screen?category=海外指数&rule=index_strict` | 读取默认合成指数基金池并筛选（仅指数基金），返回分类通过/被拒基金、指标、原因、得分、相关性矩阵与配置；规则支持 `index`/`index_strict`/`4433`/`4433_strict`/`all` |
| 其它路径 / 非 GET 方法 | 返回 JSON 错误（404 / 405）；参数非法（如 `cash<0`、风险利率非数字、模型 id/指数类别/规则不存在）返回 400/404 JSON `{"error": "..."}` |

示例：

```bash
curl 'http://127.0.0.1:8765/api/dashboard?risk_free_rate=0.02&cash=10000'
curl -OJ 'http://127.0.0.1:8765/api/report?risk_free_rate=0.02&cash=0&download=1'
curl 'http://127.0.0.1:8765/api/models?target=10'
curl 'http://127.0.0.1:8765/api/models/export?id=10c&pool=1'
curl 'http://127.0.0.1:8765/api/screen?category=海外指数&rule=index_strict'
```

## 基金池与选基（仅指数基金）

完整方法论、字段说明、规则配置与复核纪律见 [docs/fund-selection.md](docs/fund-selection.md)。核心链路是**先定指数资产配置（模型组合）→ 再在同类指数基金中筛选（硬门槛 + 可选 4433 相对排名 + 综合打分）→ 组合层相关性去重 → 指数模型按基金池生成配置**。

- **合成示例指数基金池**：`data/fund_metadata.csv`（20 只被动指数基金：A股宽基 6 / 红利 3 / 海外 3 / 债券 4 / 货币 3 / 黄金 1；含故意淘汰样本）与 `data/fund_universe_nav.csv`（2022-01-04 至 2026-12-31，约 5 年日频 24,627 行，约 626KB，随机种子固定）；脚本 `scripts/generate_fund_universe.py`。**合成示例数据，非真实指数基金净值，不构成投资建议；真实行情数据仍需同花顺 MCP key（当前未配置）。**
- **硬性门槛（`data/screening_config.json` 可配置）**：必须为被动指数基金；成立 ≥3 年、历史净值 ≥750 个交易日；一般规模 2–50 亿（货币指数 20–500 亿；严格规则货币 20–50 亿）；跟踪误差一般 ≤2%（QDII/海外指数放宽 ≤3%，严格规则 ≤1.5%/≤2.5%）；费率按指数类别上限（严格规则更严）；折溢价绝对值 ≤3%（严格 ≤2%）；可选流动性换手率下限。**不使用经理任职年限/在管基金数等主动基金条件**。
- **规则**：`index_strict`（默认）= 严格指数门槛 + 综合打分 + 去重；`index` = 基础指数门槛 + 打分 + 去重；`4433` / `4433_strict` 额外可选 4433 窗口同类指数相对排名（1y/2y/3y/5y/YTD 前 1/4，6m/3m 前 1/3，缺窗口跳过并记录）；`all` = 仅基础硬门槛 + 打分 + 去重。
- **综合打分与去重**：夏普、Calmar、近1年收益、最大回撤、稳定性、跟踪误差、费率、折溢价、规模、换手率按同类指数百分位加权（权重可配置）；同指数类别内相关系数 >0.85 时保留综合得分更高者并记录原因。
- **输出**：`--out` 导出按指数类别分组的 `fund_pool.json`（含 `scope: index_only`、`as_of: 2026-12-31`、指标、得分、通过/被拒原因、配置、去重记录与免责声明）。
- **与模型组合集成**：`models --export <id> --pool data/fund_pool.json --out <path>` 按模型 `index_category_weights` / `sub_allocation` 匹配指数类别与子类（纳指100/标普500/红利低波等）；同类别/子类内按综合得分加权（一般单一基金建议 ≤35%，模型明确指定的子类权重如 10d 标普500 40% 除外）；缺失指数类别/子类时按可用权益指数类别回退并在 `warnings` 提示。`10c`/`10d` 可精确映射到 513100 纳指100ETF、513500 标普500ETF、515080 红利低波ETF 及债券/货币指数基金。

```bash
# 指数严选（默认），展示每类 Top 5 与被拒原因，并导出指数基金池
python3 -m fund_portfolio screen \
  --nav data/fund_universe_nav.csv --meta data/fund_metadata.csv \
  --rule index_strict --top 5 --show-rejected --out data/fund_pool.json

# 按指数基金池生成模型组合并分析（使用基金池对应 NAV）
python3 -m fund_portfolio models --export 6a --pool data/fund_pool.json --out data/models/6a_pool.json
python3 -m fund_portfolio models --export 10c --pool data/fund_pool.json --out data/models/10c_pool.json
python3 -m fund_portfolio analyze --portfolio data/models/10c_pool.json --nav data/fund_universe_nav.csv
```

`index_strict` 示例结果（合成数据，截至 2026-12-31）：A股宽基指数通过 510300 沪深300ETF、510500 中证500ETF、512100 中证1000ETF、159919 沪深300ETF（深市），被拒 563360/159338 成立不足3年（159338 跟踪误差 2.60%>2%）；红利指数通过 515080 红利低波ETF、510880 红利ETF，被拒 515180 规模 1.5 亿<2 亿且费率 0.95% 过高；海外指数通过 513100 纳指100ETF、513500 标普500ETF，被拒 159941 折溢价 3.80%>3%；债券指数通过 511010 国债ETF、511260 十年国债ETF、511360 短融ETF，被拒 511220 规模 60 亿>50 亿；货币指数通过 511880 银华日利、511990 华宝添益，被拒 511620 规模 8 亿<20 亿；黄金指数通过 518880 黄金ETF。

## 模型组合推荐（纯指数基金）

模型组合库位于 `data/model_portfolios.json`，由 `fund_portfolio/model_portfolios.py` 加载并严格校验：每套模型只使用被动指数基金/ETF/指数联接/QDII 指数/债券指数/货币或同业存单指数（可选黄金 ETF），**不配置主动管理型基金**；指数类别权重合计 100%、子类参考占比合计 100%、目标 6/8/10% 全覆盖、风险等级映射合理，并禁止出现旧主动基金类别字眼。

| 目标年化 | ID | 名称 | 风险等级 | A股宽基指数 | 红利指数 | 海外指数 | 债券指数 | 货币指数 | 黄金指数 | 预期年化 | 预期波动 | 预期最大回撤 | 建议持有 |
| ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| 6% | `6a` | 稳健固收+（指数版） | 稳健 | 20% | 10% | 0% | 60% | 10% | 0% | 5.5%-6.5% | 6%-8% | 8%-10% | 1-3 年 |
| 6% | `6b` | 偏债防守（指数版） | 保守 | 15% | 5% | 0% | 65% | 15% | 0% | 5%-6% | 4%-6% | 5%-7% | 1-3 年 |
| 8% | `8a` | 平衡配置（指数版） | 平衡 | 35% | 10% | 15% | 35% | 5% | 0% | 7%-8.5% | 11%-13% | 12%-16% | 3-5 年 |
| 10% | `10a` | 核心卫星（指数版） | 进取 | 40% | 15% | 25% | 15% | 5% | 0% | 8.5%-11% | 15%-18% | 20%-25% | 5 年以上 |
| 10% | `10b` | 全球指数分散 | 进取 | 30% | 20% | 30% | 15% | 5% | 0% | 8%-10% | 13%-16% | 15%-20% | 5 年以上 |
| 10% | `10c` | 美股红利·压舱石 | 进取 | 0% | 25% | 60% | 10% | 5% | 0% | 8%-10% | 15%-18% | 20%-28% | 3-5 年 |
| 10% | `10d` | 纯三指数进取 | 进取 | 0% | 30% | 70% | 0% | 0% | 0% | 9%-12% | 18%-22% | 30%-40% | 5 年以上 |

子类参考（完整见 `data/model_portfolios.json`）：

- `6a`：A股宽基指数 20% / 红利指数 10% / 债券指数 60% / 货币指数 10%。
- `6b`：A股宽基指数 15% / 红利指数 5% / 债券指数 65% / 货币指数 15%。
- `8a`：A股宽基指数 35% / 红利指数 10% / 海外指数 15%（标普500/纳指100 等 QDII 指数）/ 债券指数 35% / 货币指数 5%。
- `10a`：A股宽基指数 40% / 红利指数 15% / 海外指数 25%（标普500 15% + 纳指100 10%）/ 债券指数 15% / 货币指数 5%。
- `10b`：A股宽基指数 30% / 海外指数 30%（标普500 15% + 纳指100 15%）/ 红利指数 20% / 债券指数 15% / 货币指数 5%。
- `10c`：纳斯达克100 25% / 标普500 35% / 红利低波 25% / 债券指数 10% / 货币指数 5%；纳指与标普500 高重叠、均为美元资产，存在汇率、QDII 溢价/限购、估值与跟踪误差风险。
- `10d`：纳斯达克100 30% / 标普500 40% / 红利低波 30%，纯权益三指数组合；长期收益潜力高但波动/回撤大，需能承受 30%+ 回撤并长期持有；纳指与标普500 重叠度高，建议按年再平衡。

### 设计思路

- **只配置指数基金**：所有模型只写指数类别（A股宽基指数/红利指数/海外指数/债券指数/货币指数/黄金指数）与指数子类（纳斯达克100/标普500/红利低波等），具体基金类型仅写沪深300ETF、中证A500ETF、中证500ETF、红利低波ETF、红利ETF、纳指100ETF(QDII)、标普500ETF(QDII)、国债ETF/信用债ETF/债券指数基金、同业存单指数基金/货币ETF、黄金ETF 等指数工具。
- **目标收益倒推 + 风险预算**：先按目标年化收益（6%/8%/10%）与可承受回撤确定指数类别权重，再用子类参考细化风险来源；模型层面单一类别权重上限视模型意图设定（10a/10d 等进取模型允许较高权益指数占比）。
- **美股与红利的历史与风险**：美股与红利低波长期历史年化收益较高，但高估值阶段回撤可能很大，且存在美元汇率、QDII 溢价/限购、纳指与标普500 高重叠、估值回落、跟踪误差与费率拖累；历史收益不代表未来，所有预期年化/波动/最大回撤均为长期假设区间，不保证实现，不构成投资建议。
- **子类映射与回退**：`models --export <id> --pool data/fund_pool.json` 按指数类别/子类匹配指数基金池；缺失类别/子类时按可用权益指数类别回退并在 `warnings` 提示；无基金池时按 NAV 数据中指数类别等权映射并给出 warning。
- **再平衡纪律**：导出配置可直接用 `analyze`/`rebalance` 计算偏差与买卖金额；10c/10d 建议按年再平衡，控制汇率与单一市场权重漂移。

### CLI 用法

```bash
# 列表（默认展示 6% 与 10%；--all 可显示 8% 平衡档）
python3 -m fund_portfolio models
python3 -m fund_portfolio models --target 6
python3 -m fund_portfolio models --target 8
python3 -m fund_portfolio models --target 10
python3 -m fund_portfolio models --target 10 --risk 进取 --json

# 导出纯指数模型为可被 analyze/rebalance 直接使用的 portfolio JSON
python3 -m fund_portfolio models --export 6a --nav data/sample_nav.csv --out data/models/6a.json
python3 -m fund_portfolio models --export 10c --nav data/sample_nav.csv --out data/models/10c.json
python3 -m fund_portfolio models --export 10d --pool data/fund_pool.json --out data/models/10d_pool.json

# 用现有命令分析/再平衡导出的组合
python3 -m fund_portfolio analyze --portfolio data/models/6a.json --nav data/sample_nav.csv
python3 -m fund_portfolio rebalance --portfolio data/models/6a.json --nav data/sample_nav.csv --cash 10000
```

Web 界面：仪表盘「模型组合推荐（纯指数基金）」区块展示 7 套纯指数模型，支持按 6%/8%/10% 筛选、查看指数类别堆叠条/子类权重/风险提示，并可选择「使用指数基金池优选」后点击「载入此组合」。接口：`GET /api/models?target=10`、`GET /api/models/export?id=10c`、`GET /api/models/export?id=10c&pool=1&format=dashboard`。

## 前瞻预测与目标规划

> 视角：**2027-01-01 前瞻假设**，与真实 NAV 的 2026 及历史表现**分开表述、不混淆**。前瞻结果是基于透明假设与蒙特卡洛的概率推演，**不是预测或承诺，不构成投资建议**。详细方法论、全部假设来源与局限见 [docs/forward-looking.md](docs/forward-looking.md)。

### 为什么需要前瞻模块

只看历史回测无法回答“未来收益由什么驱动、达成目标概率多大、最坏回撤多痛”，因为历史收益受估值扩张、利率周期与特定区间影响，不能简单外推；但也不能假装能精准预测未来，因此模块只输出**情景与概率区间**，所有假设公开、可配置、可覆盖。

### 前瞻收益假设（`data/forward_assumptions.json`）

- 股票指数：`股息率 + 盈利增长 + 估值变化（均值回归/情景） + 风险折价`；示例基准：A股宽基 5.5%–8%、红利 6.5%–9%、标普500 5.0%–7.5%、纳指100 6.0%–9.0%；
- 债券指数：`YTM + 利率/估值变化`（2.5%–3.5%）；货币指数：货币市场收益率（1.5%–2.0%）；
- 黄金：`实际收益 3% + 通胀 2% + 实际利率/估值变化`（名义约 4%–6%，即 2%–4% + 通胀口径）；
- 每个资产含 `building_blocks`（`dividend_yield` / `earnings_growth` / `valuation_change` / `yield_to_maturity` 等，能填则填，不能填留 `null` 并在 `notes` 说明）、`scenarios`（bear/base/bull 的 `expected_return` 与理由）、`expected_return_range`、`source`、`as_of`、`notes`；
- 估值偏高时取区间下沿、低估时取上沿；已计入老龄化、地缘与汇率风险折价；可用 `--assumptions FILE` 深合并或 `--override PATH=VALUE` 覆盖，便于以后接入实时估值/利率/宏观数据（同花顺 MCP/天天基金）。

### 方法

- 输入模型组合（6a/6b/8a/10a/10b/10c/10d）或自定义类别/基金权重；
- 用本地 NAV 数据（默认 `data/fund_universe_nav.csv` + `data/fund_metadata.csv`；真实数据接入后自动复用）估计波动率与相关性，数据不足（默认 <40 个观测）回退到假设波动率/相关性；
- 月度步长的 **Student-t 肥尾蒙特卡洛**（自由度 5），固定 `--seed` 可复现；主分布按 bear 25% / base 50% / bull 25% 情景权重混合，同时分别输出三情景；
- 输出：前瞻预期年化区间与预期波动；持有 1/3/5 年累计/年化收益中位数与 5%/25%/75%/95% 分位；达成 6%/10% 目标年化概率；亏损概率；最大回撤 5%/50%/95% 分位；bull/base/bear 三情景；清晰免责声明。

### CLI 示例

```bash
python3 -m fund_portfolio forecast --model 10c --years 5 --target 0.10 --runs 2000
python3 -m fund_portfolio forecast --model 10c --years 5 --target 0.10 --runs 2000 --json
python3 -m fund_portfolio forecast --all --years 5 [--json]
python3 -m fund_portfolio plan --model 10c --goal 1000000 --years 10 --monthly 3000
python3 -m fund_portfolio plan --model 10c --goal 1000000 --years 10 --json
```

`forecast` 示例输出（2027-01-01 视角；数值随假设与 NAV 数据变化，仅供参考）：

```text
=== 前瞻预测 / 情景概率：10c · 美股红利·压舱石 ===
假设视角: 2027-01-01 | 模拟次数: 2000 | seed: 42 | 方法: Student-t 肥尾蒙特卡洛（月度步长，三情景加权）
[前瞻收益与波动]
  预期年化（情景加权）: 6.22% | 情景区间: 5.25% ~ 7.45%
  bear/base/bull: 5.25% / 6.09% / 7.45% | 预期波动: 9.32%
  历史 NAV 波动/相关性估计: 已使用
[持有期收益分布（年化与累计，主分布=三情景加权）]
  持有 5 年: 年化 p5 -1.1% | p25 2.9% | 中位 5.8% | p75 8.8% | p95 13.5%
           累计 p5 -5.4% | 中位 32.6% | p95 88.2%
           达成目标概率: P(年化≥6%)=48.1% | P(年化≥10%)=17.7% | 亏损概率: 8.3%
           最大回撤分位: p5 5.9% | p50 11.9% | p95 24.4%
[bull / base / bear 三情景（持有 5 年）]
  bull(乐观) 权重 25%: 预期年化 7.45% | 年化中位 7.0% | P(≥6%)=58.9% | P(≥10%)=24.8%
  base(基准) 权重 50%: 预期年化 6.09% | 年化中位 5.7% | P(≥6%)=47.2% | P(≥10%)=16.8%
  bear(保守) 权重 25%: 预期年化 5.25% | 年化中位 4.8% | P(≥6%)=39.2% | P(≥10%)=12.4%
免责声明: 本前瞻假设……不是对未来收益的预测或承诺，也不构成任何投资建议……实际收益可能为负。
```

`plan` 示例（节选）：

```text
=== 目标规划：10c · 美股红利·压舱石 ===
目标金额: 1,000,000 元 | 期限: 10 年 | 目标年化假设(中枢): 6.22%
[所需每月定投]
  中枢/加权: 6,085 元 | 保守(bear): 6,396 元 | 基准(base): 6,126 元 | 乐观(bull): 5,712 元
  模拟采用每月定投: 3,000 元 | 达成目标概率: 0.0%
[建议]
  - 当前每月定投 3,000 元，低于中枢假设所需 6,085 元，每月缺口约 3,085 元；可提高定投、延长期限或降低目标金额。
[风险提示]
  - 概率推演不是预测或承诺，不构成投资建议。
```

> 注意：`forecast` 中使用的是前瞻假设（2027-01-01），而 `analyze`/`models`/`screen` 展示的是真实 NAV 的历史表现（截至最新数据日）；两者在 CLI、Web 与文档中分开标注，不把历史收益当作未来收益，也不把前瞻假设当成已实现业绩。

### Web / API 与 GitHub Pages

- Web 仪表盘新增「前瞻预测 / 情景与概率」区块：可选模型（6a–10d）、期限（1/3/5 年）、目标年化（默认 10%），展示预期年化区间、预期波动、6%/10% 达标概率、收益分位、亏损/回撤分布、三情景结果、假设来源与免责声明；
- 接口：`GET /api/forecast?model=10c&years=5&target=0.10`，可选 `&runs=2000&seed=42&historical=0`；返回单个模型的完整 JSON；
- 静态站点：`python3 scripts/build_forecast_page.py --out-dir <pages_dir>` 生成 2027-01-01 视角的 `forecast.html` 与 `forecast.json`（真实 NAV 接入后自动复用）；也可用 `fund_portfolio.forecast_pages.render_forecast_section_html(payload)` 将「预测/情景」板块嵌入现有页面。

## 自我进化（RSI）

> 这里的 **RSI = Recursive Self-Improvement（递归自我进化）**，不是技术指标 RSI（相对强弱指标）。模块把研究工具升级为**可审计、可回滚、带证据门控**的基金组合研究系统，全部使用 Python 3.10 标准库，固定 `--seed` 离线可复现，不调外部 API、不自动下单。详细架构见 [docs/rsi-architecture.md](docs/rsi-architecture.md)。

### 核心概念

- **决策账本（ledger）**：`events.jsonl`（append-only + SHA-256 哈希链）、`decisions.jsonl`（每轮决策的组合快照、regime、condition/action/confidence、hold/等权基线、规则版本、已批准 lessons、`data_cutoff` 与 `data_digest`）、`outcomes.jsonl`（5/20/60 交易日前瞻评分：actual / hold / equal_weight 的收益、年化波动、最大回撤、风险调整收益与相对基线胜负）。
- **市场状态（regime）**：基于组合净值 20/60 日均线趋势与 20 日滚动波动率历史分位数，输出 `bull_lowvol` / `bull_highvol` / `bear_lowvol` / `bear_highvol` / `sideways_lowvol` / `sideways_highvol` 等确定性标签。
- **经验隔离区（lessons）**：`lessons.json` 中候选状态 `quarantined → approved / rejected`；证据含独立信号数、覆盖 regime 列表、扣费后风险调整收益提升、最大回撤是否恶化、样本外确认。默认门控：独立信号 ≥20、覆盖 ≥2 种 regime、扣费后风险调整收益提升 >0、最大回撤不恶化、样本外确认。**只有 `approved` 能影响后续决策**。
- **策略基因与版本**：`genes.json` / `production.json` 保存当前生产基因；基线基因含战略配置权重、再平衡带宽 `rebalance_threshold`、动量窗口/权重、RSI 窗口/阈值/权重（可选特征而非硬编码规则）、风险预算/风险厌恶参数。`versions/vN.json` 是每次晋升/基线的不可变快照（父版本、变更点、train/validation/holdout 指标、谱系、时间戳）。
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
python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
python3 -m fund_portfolio evolve score --root evolution_demo
python3 -m fund_portfolio evolve review --root evolution_demo
python3 -m fund_portfolio evolve approve lesson_equal_weight_all --root evolution_demo --reviewer user --note 'gate check'
python3 -m fund_portfolio evolve reject <lesson_id> --root evolution_demo --reason '...'
python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote
python3 -m fund_portfolio evolve promote <version|candidate_id> --root evolution_demo
python3 -m fund_portfolio evolve rollback v0 --root evolution_demo --reason '回滚示例'
python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md
python3 -m fund_portfolio evolve status --root evolution_demo --json
```

示例输出（`evolution_demo/` 中基于 2024-01-02 至 2026-12-31 延长后示例数据的真实运行结果，时间戳与 `run_id` 后缀每次运行会变化，固定 seed 下指标与结果可复现）：

```text
$ python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
已初始化进化根目录: evolution_demo
组合: 稳健增长示例组合 | 数据区间: 2024-01-02 ~ 2026-12-31
生产版本: v0 | 已记录历史决策: 34 条
基线验证集: 夏普 0.7784 | 留出集: 夏普 0.0249

$ python3 -m fund_portfolio evolve score --root evolution_demo
评分完成: 新增可用 outcomes 102 条，数据不足 0 条，跳过已存在 0 条；outcomes 总计 102 条
新归纳 lesson 候选: lesson_equal_weight_all、...（共 10 条）

$ python3 -m fund_portfolio evolve review --root evolution_demo
[lesson_equal_weight_all] quarantined | 在全部市场状态下向等权基准靠拢可提升风险调整收益
  门控: 未通过 | 信号数=34 | 覆盖状态=bear_highvol,bear_lowvol,bull_lowvol,sideways_highvol,sideways_lowvol | 扣费后提升=-0.3152 | 回撤恶化=否 | 样本外确认=否
  未通过原因: 扣费后风险调整收益提升 -0.3152 未大于阈值 0.0000；缺少样本外确认（out_of_sample_confirmed=false）
  （其余 9 条候选也未通过门控，`evolve approve` 会明确拒绝并展示原因）

$ python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote
=== 进化运行完成: run_s42_g20_p30_6a5b71 ===
seed=42 generations=20 population=30 auto_promote=True
最优训练 fitness: 初始 1.1583 → 最终 2.2429
本次运行没有版本被自动晋升。
被拒绝候选: 20 个；当前生产版本: v0
```

示例产物在仓库 `evolution_demo/`：`events.jsonl`、`decisions.jsonl`、`outcomes.jsonl`、`lessons.json`、`genes.json`、`production.json`、`versions/v0.json`、`meta.json`、`inputs/` 与 `evolution_report.md`。该演示真实展示了：34 条历史决策、102 条前瞻 outcome、10 个 lesson 候选（均未通过门控，原因如实展示，未强行批准）、20 代进化中训练 fitness 从 1.1583 提升到 2.2429，但 20 个候选因验证/留出集未通过或回撤恶化被拒绝，生产版本保持 v0；留出集指标（v0 夏普 0.0249 / 最大回撤 18.23%）如实展示，没有修饰。

### 指标口径与防过拟合

- **无前视**：`make_decision` 先用 `as_of` 截断净值再计算任何特征/持仓/regime，并记录 `data_cutoff` 与 `data_digest`；`outcomes` 只使用 `as_of` 之后固定窗口（`as_of` 收盘至 `as_of+h` 交易日收盘）。`h` 超过可得未来数据时记录 `available=false`，不参与门控。
- **风险调整收益**：outcomes 与回测使用夏普比率（`(年化收益 - 无风险利率) / 年化波动`，波动为 0 时记 0）；交易成本默认单边 0.1%（可 `--cost-rate` 配置）。
- **回测时间口径**：T 日收盘使用 `<= T` 的数据计算信号并调仓（成本计入 T 日收盘净值），T+1 交易日按新权重获得收益；未调仓时持仓权重随净值自然漂移；基准为静态战略配置 + 每 20 个交易日定期再平衡，同等成本。
- **数据切分**：默认 train 50% / validation 25% / holdout 25%，按时间顺序切分，相邻区间 purge 5 个交易日防泄漏（`--data-split 0.5,0.25,0.25`、`--purge 5` 可配置）。哈希链事件流可 `verify_event_chain` / `replay_events` 重放校验。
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
      "name": "示例沪深300ETF联接A",
      "category": "A股宽基指数",
      "target_weight": 0.35,
      "shares": 20000
    }
  ]
}
```

- `target_weight` 使用**小数**表示，单只基金在 `[0, 1]`，合计必须为 `1.0`（允许 `1e-6` 浮点误差）。
- 每只基金必须且只能提供 `shares`（持有份额，当前市值 = 最新净值 × 份额）或 `amount`（持有金额，当前市值直接取该金额）之一，且不能为负。
- `code` 在组合内唯一；`category` 为自由文本（示例组合使用指数类别：A股宽基指数/红利指数/债券指数/货币指数）。

### 净值数据 `data/sample_nav.csv`

```csv
date,fund_code,nav
2024-01-02,110020,0.9959
2024-01-02,161725,1.0282
...
2026-12-31,000198,1.0643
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
│   └── fund-selection.md            # 指数基金池与选基方法论、字段、规则与用法
├── data/
│   ├── sample_portfolio.json        # 示例纯指数组合（5 只指数基金，权重合计 100%）
│   ├── sample_nav.csv               # 合成的 3 年日频样本净值（2024-01-02 ~ 2026-12-31）
│   ├── model_portfolios.json        # 6%/8%/10% 纯指数模型组合库（7 套，仅指数类别）
│   ├── fund_metadata.csv            # 20 只合成指数基金元数据（含淘汰样本）
│   ├── fund_universe_nav.csv        # 合成的 5 年日频指数基金池净值（2022-01-04 ~ 2026-12-31）
│   ├── screening_config.json        # 指数筛选项、严格阈值、打分权重与相关性配置
│   └── fund_pool.json               # 指数严选示例基金池（由 screen --out 生成）
├── evolution_demo/                  # RSI 演示运行产物（账本、lessons、v0 版本、报告）
│   ├── events.jsonl / decisions.jsonl / outcomes.jsonl
│   ├── lessons.json / genes.json / production.json / meta.json
│   ├── versions/v0.json
│   ├── inputs/portfolio.json / inputs/nav.csv
│   └── evolution_report.md
├── scripts/
│   ├── generate_sample_data.py      # 确定性示例净值生成脚本
│   └── generate_fund_universe.py    # 确定性合成指数基金池数据生成脚本
├── fund_portfolio/
│   ├── __init__.py                  # 包导出
│   ├── __main__.py                  # python3 -m fund_portfolio 入口
│   ├── categories.py                # 指数类别常量（仅 A股宽基/红利/海外/债券/货币/黄金指数）
│   ├── models.py                    # Fund / Portfolio / 绩效结果等数据模型
│   ├── data.py                      # 组合 JSON、净值 CSV 加载与校验、对齐、频率识别
│   ├── metrics.py                   # 收益、波动、回撤、夏普、相关性
│   ├── analysis.py                  # 组合分析：配置、类别、绩效、相关性、分散度
│   ├── rebalance.py                 # 再平衡与新增现金分配（分级精度守恒）
│   ├── report.py                    # Markdown 投研报告生成
│   ├── model_portfolios.py          # 纯指数模型库校验、筛选、导出（指数类别/子类映射）
│   ├── screening.py                 # 指数基金筛选：硬门槛、可选 4433、打分、相关性去重、基金池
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
│   └── cli.py                       # argparse CLI（analyze / rebalance / report / serve / evolve / models / screen）
└── tests/
    ├── test_metrics.py              # 指标手算样例
    ├── test_data.py                 # 加载与配置校验、频率识别
    ├── test_analysis.py             # 组合分析逻辑
    ├── test_rebalance.py            # 再平衡守恒与边界、现金分配
    ├── test_cli.py                  # CLI 端到端 smoke test
    ├── test_web.py                  # Web 仪表盘接口与页面端到端测试
    ├── test_models.py               # 纯指数模型组合库、导出与 Web 接口测试
    ├── test_screening.py            # 指数筛选/基金池、硬门槛、相对排名、去重、CLI 与 Web 测试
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
- **新增现金分配（`--cash`）**：只买不卖，`卖出金额 = 0`。计算每只基金正缺口 `max(0, (当前总市值 + 现金) × 目标权重 - 当前市值)`，将全部现金按正缺口比例分配；按分计算并四舍五入到分，保证 `买入合计 <= 现金`，现金通常全部用完且 `剩余现金 = 0`。
- **指数基金筛选口径**：`index`/`index_strict` 规则只筛选被动指数基金，不使用主动基金经理任职年限/在管基金数等条件；跟踪误差、费率、规模、折溢价、可选流动性阈值均可在 `data/screening_config.json` 配置；4433 仅作为可选同类指数排名规则保留。

## 状态

纯指数基金组合研究系统已实现并提交（2027 视角，示例数据截至 **2026-12-31**）：支持组合配置校验、组合分析、再平衡、Markdown 投研报告、`--json` 输出、`serve` 本地 Web 仪表盘、7 套**仅使用被动指数基金**的模型组合 `models`（含 6a/6b/8a/10a/10b/10c/10d）、只筛选指数基金的 `screen` / `fund_pool.json`（硬门槛、可选 4433 同类排名、综合打分、相关性去重）、以及 `evolve` 可审计自我进化引擎；纯 Python 3.10 标准库实现，无第三方依赖。

- 示例数据：`data/sample_portfolio.json`、`data/sample_nav.csv`（确定性合成，2024-01-02 ~ 2026-12-31，783 个交易日）；`data/fund_metadata.csv` + `data/fund_universe_nav.csv`（20 只合成指数基金，2022-01-04 ~ 2026-12-31，约 5 年日频）。**真实行情数据仍需同花顺 MCP key（当前未配置）。**
- RSI 演示产物：`evolution_demo/`（34 条决策、102 条 outcomes、10 条候选 lesson、v0 生产版本、`evolution_report.md`）
- 文档：[docs/research.md](docs/research.md)、[docs/fund-selection.md](docs/fund-selection.md)、[docs/rsi-research.md](docs/rsi-research.md)、[docs/rsi-architecture.md](docs/rsi-architecture.md)
- 模型组合：`data/model_portfolios.json`（7 套纯指数模型：6a/6b/8a/10a/10b/10c/10d），支持 CLI 筛选/导出、指数基金池优选、指数子类映射与 Web 筛选/载入
- 指数基金池：`fund_portfolio/screening.py` + `data/fund_metadata.csv`（20 只合成指数基金）+ `data/fund_universe_nav.csv` + `data/screening_config.json`，支持 `index`/`index_strict`/可选 4433、相关性去重、`models --export --pool` 与 Web `/api/screen`
- 测试：`python3 -m unittest discover -s tests -v`，共 124 项测试全部通过（含 56 项原有测试、34 项进化引擎测试、14 项模型组合测试与 20 项指数筛选测试）
- 入口：`python3 -m fund_portfolio {analyze,rebalance,report,serve,evolve,models,screen} ...`
- 后续可迭代：持仓穿透与行业分布、定投/再平衡回测、真实行情数据源接入（同花顺 MCP key）、把选基规则参数接入 RSI 证据门控进化。
