# fund-investment · 基金组合研究

面向个人投资者的**基金组合构建与分析工具**：定义组合 → 穿透持仓与行业 → 计算收益与风险指标 → 输出再平衡建议与投研报告。

> 定位：轻量、本地优先、零外部服务依赖（Python 标准库即可运行），数据和计算逻辑可审计。

## 调研

动手前先调研了 GitHub 上同类优秀项目，详见 [docs/research.md](docs/research.md)。核心结论：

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
- **机器可读输出**：所有子命令支持 `--json`。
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
```

| 子命令 | 参数 | 说明 |
| --- | --- | --- |
| `analyze` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--risk-free-rate FLOAT`（默认 0.02）、`--json` | 输出组合配置、类别分布、绩效、相关性矩阵、分散度提示 |
| `rebalance` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--cash FLOAT`（默认 0）、`--json` | 输出每只基金买入/卖出金额；金额保留 2 位小数 |
| `report` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--out PATH`（必填）、`--risk-free-rate FLOAT`（默认 0.02）、`--cash FLOAT`（默认 0）、`--json` | 生成 Markdown 报告并写入 `--out` 路径 |
| `serve` | `--portfolio PATH`（必填）、`--nav PATH`（必填）、`--host HOST`（默认 127.0.0.1）、`--port PORT`（默认 8765） | 启动本地 Web 仪表盘，Ctrl+C 正常退出 |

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
- **分散度与风险提示**：列表展示提示，info 与 warn 使用不同颜色图标区分。
- **下载 Markdown 报告**：右上角按钮携带当前参数请求 `/api/report?...&download=1` 下载 `fund_portfolio_report.md`。

### 接口列表

| 方法与路径 | 说明 |
| --- | --- |
| `GET /` | 返回完整单页 HTML（内联 CSS/JS 与初始数据 `window.__INITIAL_DATA__`） |
| `GET /api/dashboard?risk_free_rate=0.02&cash=0` | 返回 JSON：`portfolio`、`allocation`（配置与类别分布）、`performance`（组合与各基金绩效）、`correlation`、`diversification`、`nav_series`（日期、组合与各基金净值曲线）、`rebalance`（给定 `cash` 的再平衡结果）与 `query` |
| `GET /api/report?risk_free_rate=0.02&cash=0` | 返回 `text/markdown` 投研报告文本（复用 `report` 逻辑）；追加 `download=1` 时带 `Content-Disposition: attachment` 下载 |
| 其它路径 / 非 GET 方法 | 返回 JSON 错误（404 / 405）；参数非法（如 `cash<0`、风险利率非数字或超出范围）返回 400 JSON `{"error": "..."}` |

示例：

```bash
curl 'http://127.0.0.1:8765/api/dashboard?risk_free_rate=0.02&cash=10000'
curl -OJ 'http://127.0.0.1:8765/api/report?risk_free_rate=0.02&cash=0&download=1'
```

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
│   └── research.md                  # 竞品调研与 MVP 范围
├── data/
│   ├── sample_portfolio.json        # 示例组合（5 只基金，权重合计 100%）
│   └── sample_nav.csv               # 合成的 2 年日频样本净值
├── scripts/
│   └── generate_sample_data.py      # 确定性样本数据生成脚本
├── fund_portfolio/
│   ├── __init__.py                  # 包导出
│   ├── __main__.py                  # python3 -m fund_portfolio 入口
│   ├── models.py                    # Fund / Portfolio / 绩效结果等数据模型
│   ├── data.py                      # 组合 JSON、净值 CSV 加载与校验、对齐、频率识别
│   ├── metrics.py                   # 收益、波动、回撤、夏普、相关性
│   ├── analysis.py                  # 组合分析：配置、类别、绩效、相关性、分散度
│   ├── rebalance.py                 # 再平衡与新增现金分配（分级精度守恒）
│   ├── report.py                    # Markdown 投研报告生成
│   ├── web.py                       # 标准库 HTTP 服务与 /api/dashboard、/api/report 接口
│   ├── templates.py                 # 内联 CSS/JS 的单页仪表盘 HTML 模板
│   └── cli.py                       # argparse CLI（analyze / rebalance / report / serve）
└── tests/
    ├── test_metrics.py              # 指标手算样例
    ├── test_data.py                 # 加载与配置校验、频率识别
    ├── test_analysis.py             # 组合分析逻辑
    ├── test_rebalance.py            # 再平衡守恒与边界、现金分配
    ├── test_cli.py                  # CLI 端到端 smoke test
    └── test_web.py                  # Web 仪表盘接口与页面端到端测试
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

MVP 与 Web 仪表盘已实现并提交：支持组合配置校验、组合分析（配置/类别分布/绩效/相关性/分散度提示）、再平衡（含新增现金只买不卖分配）、Markdown 投研报告、`--json` 输出以及 `serve` 本地 Web 仪表盘（纯 SVG 图表、再平衡实时刷新、下载报告）；纯 Python 3.10 标准库实现，无第三方依赖。

- 示例数据：`data/sample_portfolio.json`、`data/sample_nav.csv`（确定性合成，2 年日频）
- 测试：`python3 -m unittest discover -s tests -v`，共 56 项测试全部通过（含 7 项 Web 端到端测试）
- 入口：`python3 -m fund_portfolio {analyze,rebalance,report,serve} ...`
- 后续可迭代：持仓穿透与行业分布、定投/再平衡回测、更多风险指标（索提诺、卡玛）、数据源插件。
