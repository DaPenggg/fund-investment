# fund-investment · 基金组合研究

面向个人投资者的**纯指数基金组合构建与研究工具**：只配置被动指数基金/ETF/指数联接/QDII 指数/债券指数/货币或同业存单指数（可选黄金 ETF），覆盖「资产配置 → 指数基金筛选/基金池 → 组合分析与再平衡 → 可审计的自我进化研究」；全部使用 Python 3.10 标准库，本地离线可运行。

> **数据来源与声明**：真实数据来自天天基金/东方财富（指数基金复权净值与元数据；跟踪误差辅助使用腾讯行情/基准指数），截至 **2026-12-31**；仅研究演示，不构成投资建议；历史业绩不代表未来。

## 在线演示（GitHub Pages）

- 首页：<https://dapenggg.github.io/fund-investment/>
- 静态交互仪表盘：<https://dapenggg.github.io/fund-investment/dashboard.html>（内联真实指数基金数据，纯指数基金组合/7 套指数模型/持仓/走势/相关性/再平衡/指数基金池筛选结果，以及内联 evolution_demo 数据的「自我进化（RSI）」可视化面板：<https://dapenggg.github.io/fund-investment/dashboard.html#evolution-section>）
- 竞品调研：<https://dapenggg.github.io/fund-investment/research.html>
- RSI 自我进化调研：<https://dapenggg.github.io/fund-investment/rsi-research.html>

本地从仓库数据重新构建静态站点：

```bash
python3 scripts/build_pages.py --out site_dist
```

静态站点由 `scripts/build_pages.py` 纯标准库生成（`index.html`、`dashboard.html`、`research.html`、`rsi-research.html`、`.nojekyll`），所有页面显著位置标注：**真实数据来源：天天基金/东方财富 · 截至 2026-12-31 · 仅研究演示，不构成投资建议**；历史业绩不代表未来。

## 调研

动手前先调研了 GitHub 上同类优秀项目，详见 [docs/research.md](docs/research.md)；自我进化（RSI, Recursive Self-Improvement）方向的调研见 [docs/rsi-research.md](docs/rsi-research.md)，架构与算法说明见 [docs/rsi-architecture.md](docs/rsi-architecture.md)；指数基金筛选方法论见 [docs/fund-selection.md](docs/fund-selection.md)。核心结论：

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

## 已实现功能

- **组合配置校验**：基金代码唯一、目标权重为小数且合计 100%、持仓方式为 `shares` 或 `amount` 二选一。
- **组合分析 `analyze`**：配置与当前权重、偏差、类别分布、组合与单基金绩效、相关性矩阵、分散度提示。
- **再平衡 `rebalance`**：按目标权重输出每只基金买入/卖出金额；`--cash` 模式只买不卖，按正缺口分配新增现金。
- **投研报告 `report`**：一键生成 Markdown 报告（配置、类别分布、绩效、相关性、分散度提示、再平衡建议）。
- **Web 仪表盘 `serve`**：标准库 `ThreadingHTTPServer` 提供本地单页仪表盘与 JSON/Markdown 接口，内联 CSS/JS、无外部 CDN、离线可用。
- **纯指数基金模型组合 `models`**：7 套仅使用被动指数基金/ETF/指数联接/QDII 指数/债券指数/货币或同业存单指数的模型（6a/6b/8a/10a/10b/10c/10d），展示指数类别权重、子类权重、预期区间与风险提示，支持筛选、导出与基金池优选。
- **指数基金筛选/基金池 `screen`**：只筛选被动指数基金；成立/规模/费率/跟踪误差（按真实数据分布配置、缺失不误杀）/折溢价（异常口径值忽略）/可选流动性硬门槛，可选 4433 同类相对排名、综合打分与相关性去重，导出 `fund_pool.json`。
- **自我进化 `evolve`**：可审计决策账本、5/20/60 交易日前瞻评分、regime 识别、lessons 隔离区与证据门控、策略基因遗传进化、Meta-evolution（进化机制自身进化）、版本晋升/回滚与 Markdown 报告。
- **零第三方依赖**：仅使用 Python 3.10+ 标准库，可离线运行。

## 真实数据来源与文件

- `scripts/fetch_eastmoney.py`：真实数据抓取脚本（可复现，注明来源：天天基金/东方财富复权净值与元数据；跟踪误差辅助使用腾讯行情基准指数；仅标准库）。
- `data/fund_metadata.csv`：**21 只真实被动指数基金/ETF 元数据**（由上游 22 只真实样本移除旧占位代码后得到；覆盖 A股宽基指数 / 红利指数 / 海外指数 / 债券指数 / 货币指数 / 黄金指数）。
- `data/fund_universe_nav.csv`：**24,816 行真实复权净值**，2022-01-04 至 2026-12-31（部分基金如 563360 成立较晚，仅 543 行）。
- `data/fetch_report.json`：抓取诊断与来源说明。
- `data/sample_portfolio.json` 与 `data/sample_nav.csv`：由真实数据生成的**核心指数示例组合（真实数据）**，5 只基金、2022-01-04 至 2026-12-31 共 **1,214 个共同交易日 × 5 只 = 6,070 行**，由 `scripts/generate_sample_data.py` 从真实基金池确定性提取。
  - 510300 沪深300ETF华泰柏瑞（A股宽基指数）30%
  - 510500 中证500ETF南方（A股宽基指数）15%
  - 512890 红利低波ETF华泰柏瑞（红利指数）20%
  - 511010 国债ETF国泰（债券指数）25%
  - 511880 银华日利ETF（货币指数）10%
  - 按 2022-01-04 起始净值和 100,000 元初始资金计算份额；截至 2026-12-31 当前总市值 **112,009.85 CNY**。

> 真实数据来自天天基金/东方财富，截至 2026-12-31；仅研究演示，不构成投资建议；历史业绩不代表未来。

## 真实数据下 2026 年表现与风险提示

以下为根据仓库内真实复权净值计算的 2026 年（2025 年末至 2026-12-31）涨跌幅（不同日期/复权口径下数值可能略有差异，以仓库 CSV 与运行结果为准）：

| 基金 | 类别 | 2026 年涨跌幅 |
| --- | --- | ---: |
| 510300 沪深300ETF华泰柏瑞 | A股宽基指数 | -10.27% |
| 510500 中证500ETF南方 | A股宽基指数 | -11.44% |
| 512100 中证1000ETF南方 | A股宽基指数 | -18.81% |
| 159915 创业板ETF易方达 | A股宽基指数 | -29.65% |
| 510880 红利ETF华泰柏瑞 | 红利指数 | +10.32% |
| 512890 红利低波ETF华泰柏瑞 | 红利指数 | +7.14% |
| 515080 中证红利ETF招商 | 红利指数 | +5.26% |
| 513100 纳指ETF国泰 | 海外指数 | +3.63% |
| 513500 标普500ETF博时 | 海外指数 | +2.08% |
| 511010 国债ETF国泰 | 债券指数 | +2.72% |
| 511260 十年国债ETF国泰 | 债券指数 | +4.26% |
| 511880 银华日利ETF | 货币指数 | +0.79% |
| 518880 黄金ETF华安 | 黄金指数 | -21.70% |

**风险提示**：2026 年 A 股宽基与成长指数、黄金出现明显下跌，红利、海外、债券相对抗跌；指数基金同样会有较大回撤（如样本中 159915 最大回撤超过 50%、510500 超过 37%、518880 接近 40%），并非“低风险”。历史业绩不代表未来；分散配置、长期持有与再平衡不能消除亏损风险，也不保证收益。本仓库仅用于研究演示，不构成投资建议。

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

# 重新生成示例组合与真实净值（仅读取仓库内真实数据，不联网）
python3 scripts/generate_sample_data.py

# 前瞻预测 / 情景与概率规划（2027-01-01 前瞻假设，不是预测或承诺）
python3 -m fund_portfolio forecast --model 10c --years 5 --target 0.10 --runs 2000
python3 -m fund_portfolio forecast --all --years 5
python3 -m fund_portfolio plan --model 10c --goal 1000000 --years 10 --monthly 3000

# 自我进化（RSI）演示流程（产物写入 evolution_demo/）
python3 -m fund_portfolio evolve init --root evolution_demo --portfolio data/sample_portfolio.json --nav data/sample_nav.csv
python3 -m fund_portfolio evolve score --root evolution_demo
python3 -m fund_portfolio evolve review --root evolution_demo
python3 -m fund_portfolio evolve approve lesson_equal_weight_all --root evolution_demo --reviewer user --note '门控通过'
python3 -m fund_portfolio evolve run --root evolution_demo --generations 20 --population 30 --seed 42 --auto-promote
python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md
```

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

```bash
python3 -m fund_portfolio analyze --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --risk-free-rate 0.02
```

输出（真实数据，截至 2026-12-31）：

```text
=== 基金组合分析：核心指数示例组合（真实数据） ===
数据区间: 2022-01-04 ~ 2026-12-31 | 频率: 日频 (年化因子 252) | 无风险利率: 2.00%
当前总市值: 112,009.85 CNY

[组合配置]
代码    名称                 类别         目标权重  当前权重  偏差    最新净值  当前市值
------  -------------------  -----------  --------  --------  ------  --------  ---------
510300  沪深300ETF华泰柏瑞   A股宽基指数    30.00%    24.28%  -5.72%    1.8342  27,196.16
510500  中证500ETF南方       A股宽基指数    15.00%    12.77%  -2.23%    2.2086  14,303.17
512890  红利低波ETF华泰柏瑞  红利指数       20.00%    27.81%  +7.81%    2.5168  31,152.37
511010  国债ETF国泰          债券指数       25.00%    25.70%  +0.70%    1.4730  28,792.03
511880  银华日利ETF          货币指数       10.00%     9.43%  -0.57%  134.3757  10,566.12

[类别分布]
类别         目标权重  当前权重  偏差    当前市值
-----------  --------  --------  ------  ---------
A股宽基指数    45.00%    37.05%  -7.95%  41,499.33
红利指数       20.00%    27.81%  +7.81%  31,152.37
债券指数       25.00%    25.70%  +0.70%  28,792.03
货币指数       10.00%     9.43%  -0.57%  10,566.12

[绩效]
对象                        区间收益  年化收益  年化波动  最大回撤  夏普比率
--------------------------  --------  --------  --------  --------  --------
组合                          12.61%     2.50%     9.58%    11.31%      0.05
510300 沪深300ETF华泰柏瑞     -9.35%    -2.02%    15.37%    29.51%     -0.26
510500 中证500ETF南方         -4.65%    -0.98%    23.06%    37.14%     -0.13
512890 红利低波ETF华泰柏瑞    55.76%     9.64%    15.57%    13.98%      0.49
511010 国债ETF国泰            15.17%     2.98%     1.34%     1.54%      0.73
511880 银华日利ETF             5.66%     1.15%     0.06%     0.00%    -13.55

[相关性矩阵]
        510300  510500  512890  511010  511880
------  ------  ------  ------  ------  ------
510300    1.00    0.87    0.51   -0.16    0.01
510500    0.87    1.00    0.35   -0.13    0.01
512890    0.51    0.35    1.00   -0.06    0.03
511010   -0.16   -0.13   -0.06    1.00    0.06
511880    0.01    0.01    0.03    0.06    1.00

[分散度提示]
- 基金 510300 与 510500 相关性 0.87，分散效果有限。
```

`--json` 会输出同样内容的 JSON 对象，顶层键为 `portfolio`、`allocation`、`performance`、`correlation`、`diversification`。

### 输出样例：`rebalance`

无新增现金（标准再平衡）：

```text
=== 组合再平衡：核心指数示例组合（真实数据） ===
当前总市值: 112,009.85 CNY
按目标权重再平衡：卖出高配、买入低配。

代码    名称                 当前权重  目标权重  当前市值   目标市值   操作  金额
------  -------------------  --------  --------  ---------  ---------  ----  --------
510300  沪深300ETF华泰柏瑞     24.28%    30.00%  27,196.16  33,602.96  买入  6,406.80
510500  中证500ETF南方         12.77%    15.00%  14,303.17  16,801.48  买入  2,498.31
512890  红利低波ETF华泰柏瑞    27.81%    20.00%  31,152.37  22,401.97  卖出  8,750.40
511010  国债ETF国泰            25.70%    25.00%  28,792.03  28,002.46  卖出    789.57
511880  银华日利ETF             9.43%    10.00%  10,566.12  11,200.98  买入    634.86

买入合计: 9,539.97
卖出合计: 9,539.97
净投入: 0.00
```

新增现金 10000 元（只买不卖）：

```text
=== 新增现金分配：核心指数示例组合（真实数据） ===
当前总市值: 112,009.85 CNY
新增现金: 10,000.00（按正缺口比例分配，只买不卖，卖出金额为 0）

代码    名称                 当前权重  目标权重  当前市值   目标市值   操作  金额
------  -------------------  --------  --------  ---------  ---------  ----  --------
510300  沪深300ETF华泰柏瑞     24.28%    30.00%  27,196.16  36,602.96  买入  5,615.86
510500  中证500ETF南方         12.77%    15.00%  14,303.17  18,301.48  买入  2,386.99
512890  红利低波ETF华泰柏瑞    27.81%    20.00%  31,152.37  24,401.97  持有      0.00
511010  国债ETF国泰            25.70%    25.00%  28,792.03  30,502.46  买入  1,021.13
511880  银华日利ETF             9.43%    10.00%  10,566.12  12,200.99  买入    976.02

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
# 基金组合投研报告：核心指数示例组合（真实数据）

- 数据区间：2022-01-04 至 2026-12-31（1214 个观测点，日频，年化因子 252）
- 无风险利率：2.00%
- 组合当前总市值：112,009.85 CNY
```

## Web 界面

启动命令：

```bash
python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765
```

启动后终端打印 `基金组合仪表盘已启动: http://127.0.0.1:8765`，浏览器访问 <http://127.0.0.1:8765>，按 `Ctrl+C` 正常关闭服务。页面 HTML 内联 CSS/JS，无任何外部 CDN 或额外文件依赖，首屏数据通过 `window.__INITIAL_DATA__` 内嵌；跟随系统 `prefers-color-scheme` 切换浅色/深色主题，适配桌面与窄屏。

### 界面功能说明（文字版截图描述）

- **顶栏**：标题「基金组合仪表盘」、组合名称、数据区间（真实数据，截至 2026-12-31）、数据频率、当前总市值、无风险利率。
- **KPI 卡片**：区间收益率、年化收益率、年化波动率、最大回撤、夏普比率（注明当前无风险利率）。
- **配置区**：目标权重 vs 当前权重水平条形图；右侧指数类别分布堆叠条。
- **净值走势图**：纯 SVG 折线图，组合净值曲线 + 可切换指数基金。
- **纯指数模型组合推荐**：7 套纯指数基金模型（6a/6b/8a/10a/10b/10c/10d），可筛选、可勾选指数基金池优选并载入分析/再平衡。
- **选基 / 指数基金池**：真实 21 只指数基金筛选结果，展示通过/被拒原因、指标、得分、跟踪误差 N/A 与异常折溢价说明。
- **自我进化（RSI）可视化面板**：位于「选基 / 指数基金池」之后（锚点 `#evolution-section`），数据全部来自 `evolution_demo/` 真实产物：概览卡片（生产版本 v1、父版本 v0、事件 277 条与哈希链校验、决策 55 / outcomes 165、lessons 14 = 1 approved + 13 quarantined、被拒候选 19 条）、20 代适应度 SVG 折线图与本次 run 配置、v0→v1 版本演进表（如实展示留出集夏普为负 -0.389 → -0.327）、被拒候选及原因、Meta-evolution 逐代参数表、approved lesson 证据卡与 13 条隔离区候选、可复现命令与文档链接；明确标注「回测/模拟推演，不代表未来收益，不构成投资建议」。
- **持仓明细表、相关性热力图、再平衡面板、分散度与风险提示、下载 Markdown 报告**。

### 接口列表

| 方法与路径 | 说明 |
| --- | --- |
| `GET /` | 返回完整单页 HTML（内联 CSS/JS 与初始数据 `window.__INITIAL_DATA__`，含 7 套纯指数模型与真实指数基金池筛选结果） |
| `GET /api/dashboard?risk_free_rate=0.02&cash=0` | 返回 JSON：组合分析、类别分布、绩效、相关性、分散度提示、nav_series 净值曲线与再平衡；可选 `model_id=6a&pool=1` 按指数模型/基金池计算 |
| `GET /api/report?risk_free_rate=0.02&cash=0` | 返回 `text/markdown` 投研报告；追加 `download=1` 时带 `Content-Disposition: attachment` 下载 |
| `GET /api/evolution` | 汇总读取 `evolution_demo/`（默认）并返回结构化 JSON：概览/哈希链校验结果、run 配置、20 代 fitness 与 meta_genome、版本演进、被拒候选、lessons 隔离区与证据门控、复现命令与链接；支持 `?root=PATH` 指定其他进化根目录 |
| `GET /api/models?target=6&risk=稳健` | 返回纯指数模型组合列表（可按目标年化/风险筛选）、指数类别权重、子类参考、预期区间、指数基金类型提示、风险提示与免责声明 |
| `GET /api/models/export?id=10c` | 返回由纯指数模型生成的 portfolio JSON；`&format=dashboard` 返回可直接载入仪表盘的数据；`&pool=1` 时从指数基金池按指数类别/子类匹配（缺失时按权益指数类别回退并给 warnings） |
| `GET /api/screen?category=海外指数&rule=index_strict` | 读取真实指数基金数据并筛选（仅指数基金），返回分类通过/被拒基金、指标、原因、得分、相关性矩阵与配置；规则支持 `index`/`index_strict`/`4433`/`4433_strict`/`all` |
| 其它路径 / 非 GET 方法 | 返回 JSON 错误（404 / 405）；参数非法（如 `cash<0`、风险利率非数字、模型 id/指数类别/规则不存在）返回 400/404 JSON `{"error": "..."}` |

```bash
curl 'http://127.0.0.1:8765/api/dashboard?risk_free_rate=0.02&cash=10000'
curl -OJ 'http://127.0.0.1:8765/api/report?risk_free_rate=0.02&cash=0&download=1'
curl 'http://127.0.0.1:8765/api/models?target=10'
curl 'http://127.0.0.1:8765/api/models/export?id=10c&pool=1'
curl 'http://127.0.0.1:8765/api/screen?category=海外指数&rule=index_strict'
curl 'http://127.0.0.1:8765/api/evolution'
curl 'http://127.0.0.1:8765/api/evolution?root=evolution_demo'
```

查看自我进化面板：本地运行 `serve` 后打开 <http://127.0.0.1:8765/#evolution-section>；静态 Pages 版直接打开 <https://dapenggg.github.io/fund-investment/dashboard.html#evolution-section>（静态数据已内联 `window.__EVOLUTION_DATA__`，不依赖后端 API；若本地 serve 页面请求 `/api/evolution` 失败会回退使用内联数据）。

## 基金池与选基（仅指数基金）

完整方法论、字段说明、规则配置与复核纪律见 [docs/fund-selection.md](docs/fund-selection.md)。核心链路是**先定指数资产配置（模型组合）→ 再在同类指数基金中筛选（硬门槛 + 可选 4433 相对排名 + 综合打分）→ 组合层相关性去重 → 指数模型按基金池生成配置**。

- **真实指数基金池**：`data/fund_metadata.csv`（21 只真实被动指数基金：A股宽基 6 / 红利 3 / 海外 3 / 债券 4 / 货币 3 / 黄金 1；其中 1 只旧占位代码已移除）与 `data/fund_universe_nav.csv`（2022-01-04 至 2026-12-31，24,816 行真实复权净值）；抓取脚本 `scripts/fetch_eastmoney.py`。**真实数据来自天天基金/东方财富，截至 2026-12-31；仅研究演示，不构成投资建议；历史业绩不代表未来。**
- **真实数据阈值（`data/screening_config.json` 可配置并附理由）**：
  - 规模：真实指数 ETF 规模常 > 50 亿（如 510300 约 1068.79 亿），故上限调整为 5000 亿；一般下限 2 亿、货币指数 20 亿。
  - 费率上限：A股宽基 0.60% / 红利 0.60% / 海外 0.80% / 债券 0.50% / 货币 0.50% / 黄金 0.60%（严格规则 A股宽基 0.50% / 红利 0.60% / 海外 0.80% / 债券 0.40% / 货币 0.50% / 黄金 0.60%）。
  - 跟踪误差：仅 A股宽基（≤3.0%）与红利（≤5.5%）有真实值；海外/债券/货币/黄金暂无数据时标注 N/A，不因空值误杀。
  - 折溢价：硬阈值绝对值为 6%；真实样本中部分折溢价因价格/复权净值口径异常偏大（>10%），视为数据异常忽略，不参与硬门槛和打分。
  - 相关性去重阈值：真实同类指数 ETF 相关性约 0.88–0.97，默认阈值调整为 `0.98`，仅剔除近乎同一指数的重复产品（如 513300 与 513100 相关性 1.00）。
- **规则**：`index_strict`（默认）= 严格指数门槛 + 综合打分 + 去重；`index` = 基础指数门槛 + 打分 + 去重；`4433` / `4433_strict` 额外可选 4433 窗口同类指数相对排名；`all` = 仅基础硬门槛 + 打分 + 去重。
- **综合打分**：夏普、Calmar、近1年收益、最大回撤、稳定性、跟踪误差、费率、折溢价、规模、换手率按同类指数百分位加权；同指数类别内相关系数超过阈值时保留综合得分更高者并记录原因。
- **与模型组合集成**：`models --export <id> --pool data/fund_pool.json --out <path>` 按模型 `index_category_weights` / `sub_allocation` 匹配指数类别与子类；同类别/子类内按综合得分加权；缺失类别/子类时按可用权益指数类别回退并在 `warnings` 提示。`10c`/`10d` 可精确映射到 513100 纳指ETF国泰、513500 标普500ETF博时、512890 红利低波ETF华泰柏瑞及债券/货币指数基金。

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

`index_strict` 真实结果（截至 2026-12-31，共 21 只：**16 通过 / 5 被拒**）：

| 指数类别 | 通过（按得分排序） | 被拒及原因 |
| --- | --- | --- |
| A股宽基指数 | 510500 中证500ETF南方、510300 沪深300ETF华泰柏瑞、512100 中证1000ETF南方、159915 创业板ETF易方达 | 510050 上证50ETF华夏（跟踪误差 3.34% > 3.0%）；563360 A500ETF华泰柏瑞（成立 2.26 年 < 3 年、历史 543 天 < 750 天） |
| 红利指数 | 512890 红利低波ETF华泰柏瑞、510880 红利ETF华泰柏瑞、515080 中证红利ETF招商 | 无 |
| 海外指数 | 513500 标普500ETF博时、513100 纳指ETF国泰 | 159941 纳指ETF广发（费率 1.00% > 0.80%）；513300 纳斯达克ETF华夏（与 513100 相关性 1.00 > 0.98 去重） |
| 债券指数 | 511010 国债ETF国泰、511260 十年国债ETF国泰、511360 短融ETF海富通、511220 城投债ETF海富通 | 无 |
| 货币指数 | 511990 华宝添益ETF、511880 银华日利ETF | 511660 货币ETF建信（费率 0.58% > 0.50%） |
| 黄金指数 | 518880 黄金ETF华安 | 无 |

> 真实数据来自天天基金/东方财富，截至 2026-12-31；仅研究演示，不构成投资建议；历史业绩不代表未来。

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

子类参考：

- `6a`：A股宽基指数 20% / 红利指数 10% / 债券指数 60% / 货币指数 10%。
- `6b`：A股宽基指数 15% / 红利指数 5% / 债券指数 65% / 货币指数 15%。
- `8a`：A股宽基指数 35% / 红利指数 10% / 海外指数 15% / 债券指数 35% / 货币指数 5%。
- `10a`：A股宽基指数 40% / 红利指数 15% / 海外指数 25%（标普500 15% + 纳指100 10%）/ 债券指数 15% / 货币指数 5%。
- `10b`：A股宽基指数 30% / 海外指数 30%（标普500 15% + 纳指100 15%）/ 红利指数 20% / 债券指数 15% / 货币指数 5%。
- `10c`：纳斯达克100 25% / 标普500 35% / 红利低波 25% / 债券指数 10% / 货币指数 5%。
- `10d`：纳斯达克100 30% / 标普500 40% / 红利低波 30%。

> 以上预期年化/波动/最大回撤均为长期假设区间或情景参考，不保证未来表现，不构成投资建议；真实数据下 2026 年表现另见上文，不与模型假设混淆。

### CLI 用法

```bash
python3 -m fund_portfolio models
python3 -m fund_portfolio models --target 10 --risk 进取 --json
python3 -m fund_portfolio models --export 6a --nav data/sample_nav.csv --out data/models/6a.json
python3 -m fund_portfolio models --export 10d --pool data/fund_pool.json --out data/models/10d_pool.json
python3 -m fund_portfolio analyze --portfolio data/models/10c_pool.json --nav data/fund_universe_nav.csv
```

Web 界面：`GET /api/models?target=10`、`GET /api/models/export?id=10c`、`GET /api/models/export?id=10c&pool=1&format=dashboard`。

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

- **决策账本**：`events.jsonl` 追加式 SHA-256 哈希链、`decisions.jsonl`、`outcomes.jsonl`（5/20/60 交易日前瞻）。
- **经验隔离区**：候选 `quarantined → approved / rejected`，只有 approved 能影响后续决策；门控要求独立信号 ≥20、覆盖 ≥2 种 regime、扣费后风险调整收益提升 >0、最大回撤不恶化、样本外确认。
- **策略基因与版本**：`genes.json` / `production.json` / `versions/vN.json`；Meta-evolution 同时进化 `meta_genome`（mutation_scale、crossover_rate、selection_pressure、elitism、exploration_rate）。
- **接受与回滚**：候选在验证集风险调整收益严格高于生产、最大回撤不恶化且留出集不恶化时才可晋升；`run` 默认不自动晋升，`--auto-promote` 才自动更新，也可人工 `promote` / `rollback`。

### 新版真实数据演示结果（`evolution_demo/`）

使用真实 `data/sample_portfolio.json` 与 `data/sample_nav.csv`（2022-01-04 至 2026-12-31，1214 个观测点）重新初始化、评分、复核、审批、进化与生成报告；结果如实保留，未为好看调参：

- 初始化：在 `as_of` 截断下生成 **55 条历史决策**；基线 v0 验证集夏普 **1.1769**（回撤 7.27%）、留出集夏普 **-0.3890**（回撤 9.38%）。
- 评分：**165 条可用 outcomes**，归纳 **14 条 lesson 候选**。
- 复核与审批：`lesson_equal_weight_all` 通过门控（55 信号、覆盖 6 种 regime、扣费后提升 0.0409、回撤未恶化、样本外确认），人工批准 1 条；其余 13 条未通过门控保持 quarantined。
- 进化：20 代 × 种群 30 × seed 42 × `--auto-promote`；训练 fitness 从 -0.1763 提升到 0.3855；第 1 代候选晋升为 **v1**（`rsi_window 14→12; rsi_weight 0.0→0.1396`），验证集夏普 1.2093、回撤 6.73%，留出集夏普 -0.3270、回撤 9.37%；其余 19 个候选被拒绝。
- 账本：277 条事件哈希链校验通过；决策 55、outcomes 165。

> 真实数据下留出集夏普仍为负，说明策略在样本外并不稳定；RSI 结果仅用于研究演示，不构成投资建议，历史业绩不代表未来。

## 数据格式

### 组合配置 `data/sample_portfolio.json`

```json
{
  "name": "核心指数示例组合（真实数据）",
  "base_currency": "CNY",
  "data_source": "天天基金/东方财富（复权净值）",
  "as_of": "2026-12-31",
  "funds": [
    {
      "code": "510300",
      "name": "沪深300ETF华泰柏瑞",
      "category": "A股宽基指数",
      "target_weight": 0.30,
      "shares": 14827.262393
    }
  ]
}
```

- `target_weight` 使用**小数**表示，单只基金在 `[0, 1]`，合计必须为 `1.0`（允许 `1e-6` 浮点误差）。
- 每只基金必须且只能提供 `shares` 或 `amount` 之一，且不能为负。
- `code` 在组合内唯一；`category` 使用指数类别（A股宽基指数/红利指数/海外指数/债券指数/货币指数/黄金指数）。

### 净值数据 `data/sample_nav.csv`

```csv
date,fund_code,nav
2022-01-04,510300,2.0233
2022-01-04,510500,2.3162
...
2026-12-31,511880,134.3757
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
│   ├── fund-selection.md            # 指数基金池与选基方法论、字段、规则与用法
│   └── forward-looking.md           # 前瞻预测框架、假设来源、蒙特卡洛与模型局限
├── data/
│   ├── sample_portfolio.json        # 核心指数示例组合（真实数据，5 只指数基金）
│   ├── sample_nav.csv               # 真实样本净值（2022-01-04 ~ 2026-12-31，1214 交易日）
│   ├── model_portfolios.json        # 6%/8%/10% 纯指数模型组合库（7 套）
│   ├── fund_metadata.csv            # 21 只真实指数基金元数据
│   ├── fund_universe_nav.csv        # 真实指数基金池复权净值（2022-01-04 ~ 2026-12-31）
│   ├── fetch_report.json            # 抓取诊断与来源说明
│   ├── screening_config.json        # 真实数据筛选阈值、打分权重与相关性配置
│   └── fund_pool.json               # 真实指数严选基金池（由 screen --out 生成）
├── evolution_demo/                  # 真实数据 RSI 演示运行产物（账本、lessons、版本、报告）
├── scripts/
│   ├── fetch_eastmoney.py           # 天天基金/东方财富真实数据抓取脚本
│   ├── generate_sample_data.py      # 从真实基金池提取示例组合与示例净值（离线）
│   ├── build_pages.py               # GitHub Pages 静态站点构建脚本
│   └── build_forecast_page.py       # 生成前瞻预测静态页 forecast.html / forecast.json
├── fund_portfolio/
│   ├── ...                          # 分析/再平衡/报告/模型/筛选/自我进化/前瞻预测/Web/CLI
│   └── evolution/                   # 自我进化（RSI）研究引擎
└── tests/
    └── ...                          # 146 项单元与集成测试
```

## 指标口径说明

- **分析区间与对齐**：取组合内所有基金净值的共同交易日（交集），按日期升序对齐。
- **日收益率**：`r_t = NAV_t / NAV_{t-1} - 1`；**区间收益率**：`NAV_end / NAV_start - 1`。
- **年化收益率**：几何年化 `(NAV_end / NAV_start) ** (年化因子 / (N - 1)) - 1`；日频年化因子 252。
- **年化波动率**：逐期收益率样本标准差（ddof=1）× sqrt(252)。
- **最大回撤**：`max(1 - NAV_t / running_max(NAV))`。
- **夏普比率**：`(年化收益率 - 无风险利率) / 年化波动率`，波动为 0 时输出 `-`（JSON 为 null）。
- **组合净值口径**：按初始目标权重加权的固定权重口径。
- **当前权重**：按每只基金最新净值计算当前市值；`偏差 = 当前权重 - 目标权重`。
- **相关性矩阵**：共同交易日日收益率皮尔逊相关系数。
- **再平衡精度与守恒**：金额以分为最小单位，最大余数法分配，`Σ 买入 == Σ 卖出`。
- **新增现金分配**：只买不卖，按正缺口比例分配，保证 `买入合计 <= 现金`。
- **指数基金筛选口径**：仅被动指数基金，详见 `docs/fund-selection.md` 与 `data/screening_config.json`。

## 状态

纯指数基金组合研究系统已实现：真实数据截至 **2026-12-31**，支持组合配置校验、组合分析、再平衡、Markdown 投研报告、`--json` 输出、`serve` 本地 Web 仪表盘、7 套纯指数模型组合、真实指数基金池筛选（21 只样本，16 通过 / 5 被拒）、`forecast`/`plan` 前瞻预测与目标规划（2027-01-01 前瞻假设，与历史真实数据分开表述）、以及 `evolve` 可审计自我进化引擎；纯 Python 3.10 标准库实现，无第三方依赖。

- 在线演示：<https://dapenggg.github.io/fund-investment/>（`dashboard.html` / `forecast.html` / `research.html` / `rsi-research.html` 由 `scripts/build_pages.py` 与 `scripts/build_forecast_page.py` 从仓库内容生成）
- 数据来源：真实数据来自天天基金/东方财富，截至 2026-12-31；仅研究演示，不构成投资建议；历史业绩不代表未来。
- RSI 演示产物：`evolution_demo/`（55 条决策、165 条 outcomes、14 条候选 lesson 中 1 条批准、v1 生产版本、`evolution_report.md`）
- 测试：`python3 -m unittest discover -s tests -v`，共 146 项全部通过。
- 入口：`python3 -m fund_portfolio {analyze,rebalance,report,serve,evolve,models,screen,forecast,plan} ...`
