# GitHub 基金组合相关项目调研

- 调研日期：2026-12-31
- 方法：使用 GitHub Search API 检索 `基金组合`、`基金 持仓 分析`、`fund portfolio allocation` 等关键词，按 Star 排序并筛选与「基金组合构建/分析/再平衡」直接相关的项目。
- 结论：中文社区项目多集中在 **持仓记账、净值爬取、基金筛选**；英文社区在 **组合优化与绩效分析** 上更成熟。我们的机会点是做一个**轻量、离线可用、指标口径清晰**的基金组合工具，把「组合配置 → 风险收益 → 再平衡」串成一条可复现的流水线。

## 一、直接相关项目

| 项目 | Stars | 语言 | 最近更新 | 简介 | 可借鉴 |
| --- | ---: | --- | --- | --- | --- |
| [MrDujing/FundCombination](https://github.com/MrDujing/FundCombination) | 59 | HTML/Python | 2020-12 | 基金组合研究：抓取天天基金网、晨星网数据，分析组合持仓、行业分布、基金参数特征 | 组合穿透分析维度：持仓、行业、基金特征 |
| [tuzaizi8/asset-allocation-management](https://github.com/tuzaizi8/asset-allocation-management) | 22 | Python | 2026-11 | 基金持仓管理与组合分析：买卖记录、收益计算、QuantStats 风险指标、支付宝/天天基金对账单导入 | 指标口径与对账单导入思路；技术栈偏重（React+FastAPI+PG） |
| [doongz/ChickenFarm](https://github.com/doongz/ChickenFarm) | 47 | Python | 2026-11 | 统计买卖操作、分析持仓收益、爬取基金净值、定投算法回测 | 定投与买卖记录模型 |
| [axiaoxin-com/investool](https://github.com/axiaoxin-com/investool) | 2311 | Go | 2025-06 | 财报分析、选股、4433 法则基金筛选与检测、基金持仓相似度、基金经理筛选 | 4433 筛选法；持仓相似度（组合重叠度） |
| [UFund-Me/Qbot](https://github.com/UFund-Me/Qbot) | 18977 | Jupyter | 2026-03 | AI 自动量化交易机器人与投资研究平台（本地部署） | 研究流程模块化、回测框架；但体量大、偏交易，不适合作为个人基金组合轻量工具 |
| [vnpy/vnpy](https://github.com/vnpy/vnpy) | 46941 | Python | 2026-12 | 开源量化交易平台 | 事件驱动架构；对基金组合场景过重 |
| [abhimanyu003/basket-lab](https://github.com/abhimanyu003/basket-lab) | 5 | HTML | 2025-12 | 交互式共同基金回测与配置分析 | 再平衡回测、配置可视化 |
| [wiseodd/two-funds-rebalancer](https://github.com/wiseodd/two-funds-rebalancer) | 2 | Python | 2020-12 | 给定当前组合总值、目标配置与现金，计算各基金买入比例 | 极简的再平衡算法，可直接借鉴到「新增资金分配」功能 |
| [j-tide/fund-pulse](https://github.com/j-tide/fund-pulse) | 11 | Swift | 2026-12 | 原生 macOS 菜单栏基金持仓管理：盘中估值、净值、收益分析、加减仓记录，本地优先 | 本地优先、简洁记账体验 |
| [lanseria/fund-investment-assistant](https://github.com/lanseria/fund-investment-assistant) | 17 | TypeScript | 2026-12 | 基于 Nuxt 的基金投资助手，持仓追踪与组合表现分析 | 产品形态与功能划分 |
| [UlyssesLx/fund-app](https://github.com/UlyssesLx/fund-app) | 34 | - | - | 开源基金实时估值查看工具，支持持仓管理、收益分析、走势图表 | 实时估值与图表展示 |
| [52lu/fund-analysis-system](https://github.com/52lu/fund-analysis-system) | 19 | Go | 2021-11 | 基金数据分析系统：基金概括、持仓、历史业绩、相似度对比 | 基金相似度对比思路（已停更） |
| [a-great-fund-valuation-system](https://github.com/follow-plane/a-great-fund-valuation-system) | 21 | Python | - | 行情监控、基金管理、持仓追踪、智能定投回测 | 功能面参考 |

## 二、基础设施类项目（可作依赖或方法论参考）

| 项目 | Stars | 语言 | 借鉴点 |
| --- | ---: | --- | --- |
| [PyPortfolio/PyPortfolioOpt](https://github.com/PyPortfolio/PyPortfolioOpt) | 6300 | Python | 有效前沿、Black-Litterman、层次风险平价（HRP） |
| [dcajasn/Riskfolio-Lib](https://github.com/dcajasn/Riskfolio-Lib) | 4737 | Python | 多风险度量下的组合优化 |
| [ranaroussi/quantstats](https://github.com/ranaroussi/quantstats) | 8194 | Python | 夏普、索提诺、最大回撤、卡玛等绩效指标定义与报告 |
| [vnpy/vnpy](https://github.com/vnpy/vnpy) | 46941 | Python | 量化平台架构 |

## 三、竞品分析与差异化

1. **数据获取是多数项目的痛点**：中文项目大量依赖爬虫抓取天天基金/晨星，易失效、难复现（如 FundCombination 已停更）。我们不把爬虫写进核心，先支持用户提供 CSV 净值数据，数据源可插拔。
2. **重架构不利于个人使用**：asset-allocation-management、lanseria 等项目采用前后端分离 + 数据库，部署成本高。我们坚持 **Python 标准库、本地优先、离线可跑**。
3. **缺少完整的「组合」闭环**：多数项目做的是「单基金估值/筛选」或「记账」，对「目标配置 → 风险收益 → 再平衡建议」覆盖不足。我们的 MVP 围绕这条主线设计。
4. **指标口径要透明**：收益率/波动/回撤/夏普采用业内通行定义（参考 quantstats），并在文档中写清楚，避免黑箱。

## 四、MVP 功能范围

- 组合配置：基金代码、名称、类别、目标权重；校验权重合计为 100%。
- 配置分析：按类别汇总配置比例，集中度提示（前 N 大基金占比）。
- 绩效分析（基于 CSV 净值序列，按日频/周频自动识别）：
  - 区间收益率、年化收益率
  - 年化波动率、最大回撤、夏普比率（无风险利率可配置）
  - 各基金与组合的贡献度
- 相关性：基金间日收益相关性矩阵，提示高相关/低分散组合。
- 再平衡：
  - 目标权重 vs 当前权重，输出各基金买入/卖出金额
  - 给定新增现金时，按偏离度分配买入金额
- 报告：输出 Markdown 投研报告。

## 五、非目标（MVP 不做）

- 实时行情/盘中估值抓取
- 自动交易或对接券商
- Web 前端与用户系统
- 复杂的组合优化（留作后续迭代）


## 六、10 年周期视角（2016-01 ~ 2026-12 真实复权净值，补充）

数据来自 `data/fund_universe_nav_10y.csv`（天天基金/东方财富，各基金从实际成立/可得日起；历史不代表未来，不构成投资建议）。核心结论：红利不是一直赢、美股也有熊市与大幅回撤、成长在低估买入后才体现弹性，2022–2026 顺风窗口不能线性外推到 10 年。

| 标的 | 长周期年化 | 长周期最大回撤 | 2022–2026 年化 | 2026 年 |
| --- | ---: | ---: | ---: | ---: |
| 上证红利 510880 | +5.07% | -20.2% | +5.73% | +10.3% |
| 创业板 159915 | -0.40% | -56.5% | -6.58% | -29.6% |
| 科创50 588000 | -1.48% | -59.7% | -1.56% | -7.3% |
| 纳指100 513100 | +17.58% | -30.0% | +11.57% | +3.6% |
| 标普500 513500 | +13.08% | -32.9% | +9.99% | +2.1% |
| 黄金 518880 | +11.30% | -39.4% | +15.04% | -21.7% |

- 周期分段：2019–2021 创业板累计 +173.2%、2022–2024 -33.3%、2025–2026 +11.0%；上证红利对应 +23.5% / +20.3% / +11.6%。
- 模型长/短窗口回测（2016 起或各基金成立以来）：10a 长年化 +8.48% vs 2022–2026 +6.76%；10c +13.92% vs +10.23%；10d +15.86% vs +11.12%，短窗口相对长窗口约低 1.7–4.7 个百分点（提示短窗口偏差）。
- 默认红利标的已改为博时中证红利低波动100ETF联接A / 博时红利低波100 A（021550.OF，场外联接，跟踪 930955.CSI，2024-07-19 成立，真实历史约 2.45 年；规模 29.78 亿，年运营费 0.20%，分红 8 次累计 0.1068 元/份按季，近 1 年 +6.69%、最大回撤 11.83%）；原场内 510880/512890/515080 保留备选/对比。021550 与 930955 的官方 10 年价格指数/全收益数据单独展示，不把 512890/H30269 数据冒充 021550。
- 真实估值：红利 000015/000922/H30269 综合分位 84.3%/76.2%/72.7% 高估；930955（021550 跟踪）官方 factsheet PE 9.36/PB 0.79/股息率 4.90%（as_of 2026-11-30），历史分位 pending_data，与 H30269 分开列示不混用；10 年预测已计入估值均值回归拖累；美股 NDX 46.7%/SP500 52.3% 中性但**不纳入机械估值均值回归**（`included_in_mean_reversion=false`，仅展示与风险提示），详见 docs/forward-looking.md。完整表格与黄金相关性见 dashboard/research.html 的「10 年周期视角」区块。
