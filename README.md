# fund-investment · 基金组合研究

面向个人投资者的**纯指数基金组合构建与研究工具**：覆盖「资产配置 → 指数基金筛选/基金池 → 组合分析与再平衡 → 前瞻预测（1/3/5/10 年）/估值周期/目标规划 → 可审计的自我进化研究」；全部使用 **Python 3.10 标准库**，本地离线可运行。

> **数据来源与声明**：真实数据来自天天基金/东方财富（指数基金复权净值与元数据；截至 **2026-12-31**，部分美股净值截至 2026-12-30）、蛋卷基金公开指数估值 API（真实指数 PE/PB/历史分位，截至 2026-12-31/30）与同花顺 MCP 多端点（`hithink-finance-fund`：19 只 ETF 真实行情/最新净值 + 021550.OF 真实资料/净值/分红/费率；`hithink-finance-a-share`：A 股个股估值样例，不支持指数分位；`hithink-finance-meta`：代码检索/名称消歧）。**指数估值来自蛋卷 API；同花顺 fund 端点提供 ETF 行情/净值，a-share 端点仅个股估值样例**；仅研究演示，不构成投资建议；历史业绩不代表未来。详见 [docs/data-sources.md](docs/data-sources.md)。
>
> **用户偏好范围**：A股只认可**红利指数**与「**低估时的创业板/科创50**」；不配置沪深300/中证500/中证1000/中证A500/上证50等A股宽基；美股只认可**纳斯达克100 与 标普500**；防守仓位保留**债券指数与货币指数**；**黄金 518880 仅作为 10a/10c 各 5% 的小仓位避险卫星（不加入 6a/8a/10d，不重仓、不追高）**；不配置主动股票/混合基金。

## 在线演示（GitHub Pages）

- 首页：<https://dapenggg.github.io/fund-investment/>
- 静态交互仪表盘：<https://dapenggg.github.io/fund-investment/dashboard.html>（真实数据、5 套模型、真实估值与红利高估提示、黄金 5% 卫星、前瞻预测、指数基金池、10 年周期视角、自我进化面板 `#evolution-section`；以及新模块：每周复盘 `#weekly-review`、数据质量中心 `#quality-section`、对账单导入 `#statement-import-section`、持仓穿透 `#lookthrough-section`、再平衡规则引擎 `#rebalance-rules`）
- 前瞻预测 / 情景与概率（1/3/5/10 年）：<https://dapenggg.github.io/fund-investment/forecast.html>
- 竞品调研 + 10 年周期视角：<https://dapenggg.github.io/fund-investment/research.html>
- RSI 自我进化调研：<https://dapenggg.github.io/fund-investment/rsi-research.html>

本地构建静态站点：

```bash
python3 scripts/build_pages.py --out site_dist
```

生成 `index.html`、`dashboard.html`、`forecast.html`、`forecast.json`、`research.html`、`rsi-research.html` 与 `.nojekyll`；所有页面显著位置标注真实数据来源、日期、历史不代表未来与不构成投资建议。

## 本轮更新摘要（10 年预测 + 周期/估值 + 黄金 5% 卫星）

1. **前瞻预测扩展到 1/3/5/10 年**：`forecast` 引擎默认 `[1,3,5,10]` 年、4000 次模拟、`seed=42`；每个期限输出累计/年化 p5–p95、终值分布 `terminal_wealth`（本金=1）、`below_principal_probability`（10 年末低于本金概率）、P(年化≥6%/8%/10%)、亏损概率、最大回撤 p5/p50/p95（p95 为最差尾部）。CLI、`/api/forecast`、`forecast.html`、`forecast.json` 全部支持 10 年并明确标注「10 年预测对假设高度敏感，不是承诺」。
2. **真实估值与周期均值回归**：
   - 新增 `scripts/fetch_valuation.py` 从蛋卷基金公开指数估值 API 抓取真实 PE/PB/历史分位，写入 `data/valuation_snapshot.json`（保留来源 URL、as_of、原始 pe/pb/pe_percentile/pb_percentile/eva_type；统一 percentile 0-1 = PE分位与PB分位均值；`<=0.30` 低估、`>=0.70` 高估、缺失 `pending_data` 不编造）。
   - 覆盖红利（000015 上证红利 / 000922 中证红利 / H30269 红利低波）、成长（399006 创业板指 / 000688 科创50）、美股（NDX / SP500）；黄金 518880 标注 `not_applicable`（无盈利、不适用 PE/PB，不编估值）。
   - **真实数据核实**：上证红利/中证红利/红利低波综合分位分别 **84.26% / 76.22% / 72.68%**，均为高估；创业板指 9.10% 低估→条件卫星触发 10%，科创50 43.59% 中性→未触发 5% 转货币；NDX 46.72%、SP500 52.30% 中性。页面据此提示「红利估值分位较高，新增资金可分批/降低红利追高比例，等待回归；不擅自改 5 套模型目标权重」。
   - `data/forward_assumptions.json` 增加资产级可配置 `valuation_adjustment` 规则：`估值调整_h = -full_reversion_impact × deviation × horizon_sensitivity[h]`，`年化调整_h = (1+估值调整_h)^(1/h)-1`，截断 ±max；高估为负、低估为正，期限敏感度 `{1:0.05, 3:0.20, 5:0.45, 10:1.0}`。无真实估值/不适用资产按中性 0.50 或透明长期假设处理并标注。
   - **美股不纳入机械估值均值回归**：按用户明确要求，纳斯达克100（NDX）与标普500（SP500）从估值均值回归调整/三情景（`base` / `mean_reversion` / `undervalued`）中剔除，标记 `included_in_mean_reversion: false`；三情景下美股预期收益只用 building-block 基础假设并保持一致（股息/盈利增长/估值变化情景/风险折价），不再按估值分位加减项。理由：美股长期盈利增长与估值中枢可能漂移、历史分位样本窗口较短，机械均值回归会系统性偏离。`valuation_snapshot.json` 仍保留 NDX/SP500 PE/分位（当前 NDX PE 28.07/分位 46.7%、SP500 PE 22.22/分位 52.3%，中性）仅作信息展示与风险提示；forecast 输出的 `valuation_adjustment`、`valuation_reversion`、`assumptions_meta`、页面与表格均明确标注 `included_in_mean_reversion=false`，压力测试数值不进入主分布。其余资产（红利 000015/000922/H30269、创业板 399006、科创50 000688）保留现有估值均值回归规则与情景。
   - 页面与 `/api/forecast` 同时展示**估值三情景**：`base` 基准（仅 building blocks）、`mean_reversion` 估值回归（仅红利/创业板/科创50 按当前真实分位回归 50% 中位，默认主结果）、`undervalued` 低估（仅上述资产假设分位 25%，敏感性情景非预测）对 5 套模型 10 年 P(≥6%/8%/10%) 的影响；美股在三种情景下预期收益一致。
   - 手动填写/更新：`data/valuation_config.json` 的 `manual_overrides`（0-1 校验、必须带 source/as_of、缺失/非法报错），或 CLI `valuation --set 000922=0.85 --source manual --as-of 2026-12-31 --write`；`pending` 可标记待数据。
3. **历史拉长到 10 年 + 周期分段**：
   - 新增 `data/fund_universe_nav_10y.csv`（2016-01-04 ~ 2026-12-31，43,271 行真实复权净值，20 只（含 021550.OF 2024-07-19 起 590 行真实净值），各基金从实际成立/可得日起；诊断 `data/fetch_report_10y.json` 记录 fetched_at 与每只基金起止日/行数）；`fetch_eastmoney.py` 支持 `--start/--end/--nav-name/--report-name/--no-trading-day-filter/--skip-metadata` 复现；原 `data/fund_universe_nav.csv`（2022–2026，23,649 行）保留兼容与短窗口对比。
   - 新增 `fund_portfolio/history_cycle.py` 用真实 10 年数据输出：单指数长周期 vs 2022–2026 短窗口、周期分段（2016–2018 / 2019–2021 / 2022–2024 / 2025–2026）累计收益、5 套模型长/短窗口真实回测与偏差、黄金真实指标与相关性；嵌入 index/dashboard/research/forecast 页面「10 年周期视角」区块，并写入 docs/forward-looking.md、docs/fund-selection.md、docs/research.md。
   - 前瞻模拟默认用 10 年真实 NAV 估计波动率/相关性（不足 <40 观测回退假设），docs/页面明确说明窗口。
4. **黄金 518880 作为 10a/10c 各 5% 避险卫星**：
   - 真实数据 20 只（19 只 ETF + 默认红利场外联接 021550.OF；黄金 518880 真实抓取；021550.OF 仅 2024-07-19 起短历史）；筛选 20 只样本 **15 通过 / 5 被拒**（021550.OF 走场外联接专属通道），518880 通过并如实展示指标，不编造。
   - 模型：10a 红利 25% / 创业板 10% / 科创50 5%（条件，未触发转货币）/ 纳指100 15% / 标普500 20% / 债券 15% / **黄金 5%** / 货币 5%；10c 纳指100 25% / 标普500 30% / 红利低波 25% / 债券 10% / **黄金 5%** / 货币 5%。6a/8a/10d 不变且不配黄金。
   - 黄金透明假设：无股息/利息、无 PE 估值，长期名义年化 1.5%/2.5%/3.5%（base 2.5%），明确标注假设非预测；波动/相关性用真实数据。
   - 黄金真实指标（518880）：2022–2026 年化 +15.04%、波动 18.48%、最大回撤 39.40%、2026 年 -21.70%；长周期 2016–2026 年化 +11.30%、波动 15.5%、最大回撤 39.4%。日收益相关性 2016–2026：上证红利 0.03 / 创业板 0.06 / 纳指100 0.01 / 标普500 0.01 / 国债 0.08 / 货币 0.00（2022–2026 分别 0.12/0.12/0.02/0.02/0.02/-0.01）；低相关但不保证危机中有效，仅 5% 小仓位不重仓不追高。

5. **模型目标档位与当前估值预期统一（非承诺）**：
   - `data/model_portfolios.json` 新增每模型 `current_forecast`（当前估值下 10 年预期中位、p5~p95、P(≥目标档位)、10 年末低于本金概率、预期波动、最大回撤 p50/p95、`summary_text`）与 `backtest_10y`（10 年真实回测年化/波动/最大回撤），并同步 `expected_annual_return` / `expected_annual_return_range` / `expected_volatility` / `expected_max_drawdown`，移除过时的静态区间；由 `scripts/update_model_forecasts.py` 自动生成，`python3 scripts/update_model_forecasts.py --check` 校验。
   - 本地仪表盘 / 静态 `dashboard.html` / `index.html` / `forecast.html` / README / docs 全部统一展示：**目标档位（6%/8%/10%，命名/目标非承诺）+ 当前估值 10 年中位与 p5~p95 + P(≥目标档位) + 10 年末低于本金概率 + 10 年真实回测年化/波动/回撤**，并写明「目标档位是命名/目标而非承诺，当前估值下更可能落在 X% 附近；仅顺风/低估情景下才接近目标」。测试断言 `model_portfolios.current_forecast` 与重新计算的 forecast 一致，且页面包含上述信息。

## 同花顺 MCP 数据源接入（真实探测）

- **真实探测结论（2027-01-01，2027-01-01 元旦休市，行情为 2026-12-31 最近收盘）**：
  - `hithink-finance-fund`（`https://fuyao.aicubes.cn/mcp/fund`）：
    - `get_fund_market_snapshot`（入参名 `thscode`，逗号分隔 1-100 个）：**19/19 只 ETF 返回真实行情**（现价/昨收/涨跌额/涨跌幅/开高低/成交量/成交额/换手率等，`code=0 success`），写入 `data/hithink_market_snapshot.json`（`provider=hithink-finance-fund`、`market_state=休市`、`as_of/market_date=2026-12-31`）；例如 510880.SH 现价 3.519/涨跌幅 -0.621%、518880.SH 现价 7.297/涨跌幅 +0.275%。批量失败时逐只回退，缺失项如实 N/A，不编造。
    - `get_fund_performance_nav_snapshot`（入参 `thscodes`，1-20 个）：**19/19 只 ETF 最新单位净值/复权净值**，写入 `data/hithink_nav_snapshot.json` 并附带与天天基金最新复权净值的交叉校验字段；多数指数 ETF 一致（0.00%~0.4%），红利/城投债/货币 ETF 因分红再投资/份额折算口径差异较大，仅作校验不替换 10 年 NAV CSV。
    - `get_fund_market_historical`：ETF 日线可用（窗口最长 5 年，实测 `adjust` 为空即未复权）；对 510880.SH、518880.SH 抽样对比天天基金复权净值：510880 五年累计 +54.48% vs +32.06%（差约 22.42pp，红利分红复权口径差异），518880 +101.57% vs +101.20%（差 0.37pp，点位受份额/价格基准影响）；详见 docs/data-sources.md。
  - `hithink-finance-a-share`（`https://fuyao.aicubes.cn/mcp/a-share`）：
    - `get_a_share_valuations_snapshot`：支持 A 股个股（PE/PB/PS/PCF，如 600519.SH 贵州茅台 `pe_ttm=23.86/pb_mrq=7.23`、000001.SZ 平安银行等 4 只真实样例）；指数代码 `000922.SH/000015.SH/399006.SZ/000688.SH` 返回 `Target not found`、`H30269` 返回 `Invalid thscode`，**a-share 端点不支持指数 PE/PB/分位**。`data/hithink_valuation_snapshot.json` 保留个股样例与指数探测，`data/valuation_snapshot.json` 继续使用蛋卷指数估值（`as_of=2026-12-31`）。
    - a-share 行情 `get_a_share_prices_snapshot` 仅支持 A 股个股，不用于 19 只 ETF。
  - `hithink-finance-meta`（`https://fuyao.aicubes.cn/mcp/meta`）：`get_meta_tickers_search` 真实探测 `q=510880, asset_type=fund-etf` 返回 `510880.SH 红利ETF华泰柏瑞`，用于代码/名称消歧；客户端支持 `provider="meta"` 与端点配置。
- **客户端与刷新**：`fund_portfolio/hithink.py`（标准库 Streamable HTTP MCP：initialize + notifications/initialized + tools/call，解析 JSON/SSE，支持会话、超时/重试/错误处理与 key 脱敏；多端点 fund/a-share/meta + 可配置 `HITHINK_MCP_BASE_URL` 或 `--base-url`/各端点参数）+ `scripts/refresh_hithink.py` + CLI `python3 -m fund_portfolio refresh-market --provider hithink-fund | hithink-a-share | hithink`；API key 只从本机环境变量 `HITHINK_FINANCE_API_KEY` 读取（可选 `--key-file` 指向仓库外私有文件，自动跳过 `{env:...}` 占位符），缺 key 清晰报错；不打印/写入 header/key，提交前检查仓库无 key 前缀。
- **页面展示**：本地仪表盘（`#hithink-market-section`）、静态 `dashboard.html`、`index.html`、`forecast.html`、`research.html`、`rsi-research.html` 的「指数估值与分红」区块按资产逐行展示估值状态（高估/低估/中性 + 历史分位，数值来自 `data/valuation_snapshot.json`）、PE/PB、是否分红与股息率、以及新浪财经行情页链接（`target="_blank" rel="noopener"`，链接配置见 `data/index_sina_links.json`）；黄金 518880 如实标注「无股息（商品无分红）/不适用 PE/PB」，债券/货币类注明不适用权益估值、非股息；主页面不再罗列 19 只 ETF 行情/净值涨跌表（同花顺快照仅作后台交叉校验，数据文件与刷新脚本保留）；`GET /api/hithink` 返回行情/净值/估值与数据源状态。


## 红利默认标的：博时中证红利低波动100ETF联接A / 博时红利低波100 A（021550.OF）

用户要求把项目红利标的改为 **021550.OF（博时中证红利低波动100ETF联接A，场外联接）**，跟踪 **930955.CSI 中证红利低波动100指数**（100 只样本），与 512890 跟踪的 **H30269 中证红利低波动**（50 只样本）**不是同一指数**。原场内 510880/512890/515080 保留在基金池作为备选/对比，不删除真实历史。

- **真实资料（同花顺 fund MCP + 天天基金 F10 交叉校验，as_of 2026-12-31）**：
  - 成立日 **2024-07-19**，真实净值区间 2024-07-19~2026-12-31，共 **590 个净值日（约 2.45 年，短历史，不伪造更早数据）**；最新单位净值 1.1467、累计净值约 1.2535（单位净值+累计分红）。
  - 规模 **29.78 亿元**（2026-09-30，同花顺 MCP/天天基金 F10，与用户截图一致；新浪页面另显示 31.63 亿，日期/口径不同已标注）。
  - 年运营费 **0.20%** = 管理费 0.15% + 托管费 0.05% + 销售服务费 0.00%（低于 512890/510880 的 0.60%、515080 的 0.30%）。
  - 申购费：<100 万元标准 **1.00%** / 天天基金常见 **1 折 0.10%**（100-500 万元 0.80%/0.08%，≥500 万 1000 元/笔）；同花顺时点显示买入确认 T+1。
  - 赎回费：同花顺 fund MCP 与天天基金 F10 均为 **<7 天 1.50%、≥7 天 0.00%**；用户截图中的「7-30 天 0.30%、≥30 天 0.05%」未在真实来源核实到，页面/文档如实标注差异，实际以基金合同/销售机构为准。场外赎回确认 T+1，到账时间以销售机构为准（通常 T+1~T+3 或更长）。
  - 分红：**8 次累计 0.1068 元/份（按季，约每 3 个月一次；2025-03~2026-12）**；与截图一致。
  - 真实区间收益/回撤（同花顺 MCP）：近 3 月 +7.49%、近 6 月 +15.85%、近 1 年 **+6.69%**、近 2 年 +10.78%、成立以来 +26.08%；近 1 年最大回撤 **11.83%**、成立以来最大回撤 12.06%（与截图一致）。
  - 底层持有 **159307.SZ 博时中证红利低波动100ETF** 约 94.53%（2026-09-30 持仓）；021550 与 159307 重叠区间相关性 0.9947、年化跟踪误差 1.60%、累计差 -0.08%。
- **真实数据文件**：`data/fund_021550_profile.json`、`data/fund_021550_nav.csv`（590 行真实单位/复权净值）、`data/fund_021550_comparison.json`、`data/index_930955_price.csv` / `data/index_930955_total_return.csv`（中证指数官方 930955/H20955 2016-01-04~2026-12-31 真实 10 年，2673 交易日）、`data/index_930955_proxy_008114_nav.csv`（008114 同指数较长历史代理，非 021550）、`data/index_930955_factsheet.json`（官方 factsheet，as_of 2026-11-30）。复现脚本：`python3 scripts/fetch_fund_021550.py --key-file <本机私有key文件>`（key 不入库/不打印）。
- **与 512890/510880/515080 真实重叠区间对比（2024-07-19~2026-12-31，590 个共同净值日）**：
  - 021550.OF：年化 **+9.92%**、波动 14.11%、最大回撤 **12.06%**、2026 年 +6.68%、综合费率 0.20%、分红 8 次/0.1068 元。
  - 512890（原场内红利低波，H30269）：年化 +7.95%、波动 14.99%、最大回撤 13.98%、2026 年 +7.2%、费率 0.60%；与 021550 相关性 0.9061、累计差 +5.46pp。
  - 510880（上证红利）：年化 +5.74%、最大回撤 9.53%、费率 0.60%；与 021550 相关性 0.8617。
  - 515080（中证红利）：年化 +5.87%、最大回撤 11.61%、费率 0.30%；与 021550 相关性 0.9208。
  - 930955 官方指数 10 年真实历史（2016-01-04~2026-12-31）：价格指数 930955 年化 +3.61%、波动 15.65%、最大回撤 28.63%（不含分红）；全收益指数 H20955 年化 +8.03%、波动 15.60%、最大回撤 26.17%（含分红再投）。重叠区间 H20955 年化 +9.73%、最大回撤 13.41%；021550 相对 H20955 年化跟踪误差 1.74%、累计差 +0.54%。
- **模型映射（权重不变）**：5 套模型的红利/红利低波配置全部默认映射到 021550.OF——6a 红利 30%、8a 红利 25%、10a 红利 25%、10c 红利低波 25%、10d 红利低波 30%；原 510880/512890/515080 保留基金池备选/对比。10c 的「红利低波 25%」即 021550.OF（930955）。
- **10 年预测/回测口径**：021550 仅约 2.45 年真实历史，不能算 10 年回测；5 套模型 `current_forecast` 10 年预测/回测仍沿用原长历史代表基金（红利 510880/515080/512890）与 H30269/原红利指数估值假设近似，页面/文档明确标注差异，**不把 512890/H30269 数据冒充 021550/930955**。
- **估值严格区分**：`data/valuation_snapshot.json` 新增 `930955`：PE 9.36 / PB 0.79 / 股息率 4.90%（中证指数官方 factsheet，as_of 2026-11-30；官方 index-perf API 2026-12-31 PE 9.20），蛋卷无 930955 历史分位 → `percentile=null`、`status=pending_data`；与 H30269（512890 跟踪）分开列示，**不把 H30269 的 72.68% 高估分位当成 930955 的分位**。H30269 高估提示保留。
- **页面/文档**：仪表盘、静态 `dashboard.html`、`index.html`、`forecast.html`、`research.html` 均展示 021550.OF 真实资料/费率/分红/区间收益/回撤/对比与 930955 官方 10 年历史、新浪财经/天天基金/中证 factsheet 链接；新增 `GET /api/...` 数据仍兼容既有接口；底部 Tab 导航、item 19 指数估值与分红区块、模型/预测/周期/进化全部保留。
- **风险提示**：021550.OF 为场外联接基金，存在申赎确认/赎回到账时间（T+1 确认，到账通常 T+1~T+3 或更长，以销售机构为准）、无场内折溢价但存在跟踪误差/费率/申赎风险；成立 2024-07 历史仅约 2.45 年；与 512890 跟踪指数不同（930955 vs H30269）；历史业绩不代表未来，不构成投资建议。

## 数据文件

| 文件 | 说明 |
| --- | --- |
| `data/fund_metadata.csv` | 20 只真实被动指数基金元数据（含 021550.OF 场外联接；红利/创业板/科创50/海外/债券/货币/黄金） |
| `data/fund_021550_profile.json` / `fund_021550_nav.csv` / `fund_021550_comparison.json` | 021550.OF 真实资料/费率/分红/590 行净值/重叠区间对比/930955 官方历史指标（同花顺 fund MCP + 天天基金 F10 + 中证官方 API/factsheet） |
| `data/index_930955_price.csv` / `index_930955_total_return.csv` | 中证指数官方 930955/H20955 2016-01-04~2026-12-31 真实 10 年历史（2,673 交易日） |
| `data/index_930955_factsheet.json` / `index_930955_proxy_008114_nav.csv` | 930955 官方 factsheet（2026-11-30 PE/PB/股息率）与 008114 同指数较长历史代理（非 021550） |
| `data/fund_universe_nav.csv` | 2022-01-04 ~ 2026-12-31，23,649 行真实复权净值（20 只，含 518880 1,214 行、021550.OF 590 行） |
| `data/fund_universe_nav_10y.csv` | 2016-01-04 ~ 2026-12-31，43,271 行真实复权净值（20 只，各基金实际成立/可得日起） |
| `data/fetch_report.json` / `data/fetch_report_10y.json` | 抓取诊断：来源、fetched_at、区间、每只基金起止日/行数、失败列表 |
| `data/valuation_snapshot.json` | 真实指数估值快照（蛋卷 API）：红利/成长/美股 PE/PB/0-1 综合分位/as_of/来源 URL/原始字段；黄金 not_applicable；缺失 pending_data |
| `data/hithink_market_snapshot.json` | 同花顺 MCP `hithink-finance-fund` 19 只 ETF 真实行情快照（真实调用；现价/昨收/涨跌额/涨跌幅/成交量/成交额/换手率/响应时间/来源/`market_state`/`market_date`/延迟提示与免责声明） |
| `data/hithink_nav_snapshot.json` | 同花顺 MCP `hithink-finance-fund` 19 只 ETF 最新单位净值/复权净值（与天天基金最新复权净值交叉校验字段；不替换 10 年 NAV CSV） |
| `data/hithink_valuation_snapshot.json` | 同花顺 MCP `hithink-finance-a-share` A 股个股估值真实样例（4 只）+ 指数代码不支持探测记录；明确不用于指数分位 |
| `data/index_sina_links.json` | 8 个资产对应的新浪财经行情页链接与 HTTP 200 校验记录（详见 docs/data-sources.md） |
| `data/valuation_config.json` | 低估阈值 0.30、高估展示阈值 0.70、fallback 货币指数、manual_overrides 校验与示例 |
| `data/forward_assumptions.json` | 10 资产长期假设（含黄金）、估值调整公式/期限敏感度、估值三情景配置、风险提示 |
| `data/model_portfolios.json` | 5 套模型库（6a/8a/10a/10c/10d；10a/10c 含 5% 黄金） |
| `data/fund_pool.json` | 真实筛选基金池（20 只样本，15 通过 / 5 被拒，7 类含黄金；021550.OF 为红利默认首选，510880/512890/515080 保留备选/对比） |
| `data/sample_portfolio.json` / `sample_nav.csv` | 6 只基金示例组合（未加黄金），1,210 共同交易日 × 6 = 7,260 行，用于分析/再平衡/RSI 演示 |
| `data/models/` | 导出模型示例（含 10c/10d） |

复现抓取：

```bash
python3 scripts/fetch_eastmoney.py --start 2016-01-01 --end 2026-12-31 \
  --nav-name fund_universe_nav_10y.csv --report-name fetch_report_10y.json \
  --no-trading-day-filter --skip-metadata
python3 scripts/fetch_valuation.py

# 同花顺 MCP 行情/净值/个股估值快照（key 只从本机环境变量读取，勿写入仓库）
export HITHINK_FINANCE_API_KEY='<本机 key>'
python3 -m fund_portfolio refresh-market --provider hithink-fund   # fund 端点：ETF 行情 + 最新净值
python3 -m fund_portfolio refresh-market --provider hithink        # fund + a-share 个股估值样例
# 或：python3 scripts/refresh_hithink.py --provider hithink
```

## 估值状态与条件卫星

- 规则：历史估值综合分位（0-1，PE/PB 均值）`<= buy_percentile_threshold`（默认 0.30）视为低估触发；高估/未知/pending 不触发；未触发时创业板/科创50 权重为 0 并转入**货币指数**（等待机会）。
- 当前状态（`as_of` 2026-12-31，蛋卷基金公开 API 真实抓取）：
  - 创业板指 399006：PE 25.95 / PB 3.72 / 综合分位 **9.10%** → 低估→已触发 10%；
  - 科创50 000688：PE 40.25 / PB 6.99 / 综合分位 **43.59%** → 中性→未触发，5% 转入货币；
  - 红利：上证红利 000015 **84.26%**、中证红利 000922 **76.22%**、红利低波 H30269 **72.68%** → 高估（页面事实提示 + 10 年预测估值拖累）；
  - 美股：NDX 46.72%、SP500 52.30% → 中性；
  - 黄金 518880：不适用 PE/PB（无盈利），不编造估值。
- 红利/创业板/科创50 估值用于 10 年预测的估值均值回归调整与页面提示；**美股 NDX/SP500 不纳入机械估值均值回归（`included_in_mean_reversion=false`）**，PE/分位仅作信息展示与风险提示；以上均**不改变 5 套模型目标权重**，创业板/科创50 低估条件规则保持不变。
- 查看/手动更新：

```bash
python3 -m fund_portfolio valuation
python3 -m fund_portfolio valuation --json
python3 -m fund_portfolio valuation --set 000922=0.85 --source manual --as-of 2026-12-31 --write
python3 -m fund_portfolio valuation --set 399006=pending --source manual --write
```

## 模型组合推荐（纯指数基金，5 套）

| 目标档位（命名/非承诺） | ID | 名称 | 风险 | 目标权重（名称口径） | 当前估值下 10 年预期（中位，p5~p95） | P(≥目标档位) / 10 年末低于本金 | 10 年真实回测（年化 / 波动 / 最大回撤） | 目标档位说明 | 建议持有 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 6% | `6a` | 稳健红利固收+ | 稳健 | 红利 30% / 债券 60% / 货币 10% | 3.49%（0.25%~6.77%） | 10.3% / 3.7% | +3.42% / 3.9% / -5.4%（2016-01-04~2026-12-31） | 目标档位 6% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 3.5% 附近；仅顺风/低估情景下才接近目标。 | 1-3年 |
| 8% | `8a` | 红利+美股平衡 | 平衡 | 红利 25% / 纳指100 10% / 标普500 10% / 债券 45% / 货币 10% | 3.98%（-0.22%~8.23%） | 6.0% / 6.0% | +6.08% / 5.4% / -8.3%（2016-01-04~2026-12-30） | 目标档位 8% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 4.0% 附近；仅顺风/低估情景下才接近目标。 | 1-3年 |
| 10% | `10a` | 红利+低估成长+美股 | 进取 | 红利 25% / 创业板指 10% / 科创50 5%（条件，未触发转货币）/ 纳指100 15% / 标普500 20% / 债券 15% / **黄金 5%** / 货币 5% | 4.62%（-1.76%~11.21%） | 8.8% / 11.5% | +8.48% / 9.4% / -15.1%（2016-01-04~2026-12-30） | 目标档位 10% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 4.6% 附近；仅顺风/低估情景下才接近目标。 | 3-5年 |
| 10% | `10c` | 美股红利·压舱石 | 进取 | 纳指100 25% / 标普500 30% / 红利低波 25% / 债券 10% / **黄金 5%** / 货币 5% | 4.74%（-2.47%~12.20%） | 12.1% / 13.7% | +13.92% / 12.9% / -19.7%（2018-12-19~2026-12-30） | 目标档位 10% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 4.7% 附近；仅顺风/低估情景下才接近目标。 | 3-5年 |
| 10% | `10d` | 纯三指数进取 | 进取 | 纳指100 30% / 标普500 40% / 红利低波 30% | 5.01%（-3.88%~14.31%） | 18.5% / 17.3% | +15.86% / 16.2% / -24.4%（2018-12-19~2026-12-30） | 目标档位 10% 只是命名/目标而非承诺，当前估值下 10 年更可能落在 5.0% 附近；仅顺风/低估情景下才接近目标。 | 5年以上 |

当前真实估值下 10a 有效权重：红利 25% / 创业板指 10% / 纳指100 15% / 标普500 20% / 债券 15% / 黄金 5% / 货币 10%（科创50 5% 未触发转货币 + 基础货币 5%）。6a/8a/10d 不配置黄金。

> **目标档位 ≠ 承诺收益**：模型名中的 6%/8%/10% 只是命名/目标档位；当前估值下 10 年预期更可能落在上表中位附近，只有顺风/低估情景下才接近目标档位。上表当前估值预期与 10 年真实回测由 `scripts/update_model_forecasts.py` 从 10 年前瞻（4000 次 seed=42；仅红利/创业板/科创50 纳入估值均值回归，美股不纳入）与 10 年真实回测自动生成并测试校验，写入 `data/model_portfolios.json` 的 `current_forecast`（`forecast.html`/`forecast.json`/仪表盘/首页同步展示）；历史回测不代表未来。

## 前瞻预测摘要（10 年，2027-01-01 视角，4000 次，seed=42，含估值均值回归；美股不纳入）

| 模型 | 10 年 building-block 区间 | 含估值调整预期年化 | 年化中位 | 年化 p5~p95 | P(≥6%) | P(≥8%) | P(≥10%) | 10 年末低于本金 | 回撤 p50/p95 |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | --- |
| 6a | 3.6%~5.0% | 3.66% | 3.49% | 0.25%~6.77% | 10.3% | 1.2% | 0.1% | 3.7% | 10.2%/19.6% |
| 8a | 4.0%~5.7% | 4.26% | 3.98% | -0.22%~8.23% | 21.5% | 6.0% | 1.1% | 6.0% | 13.7%/26.2% |
| 10a | 4.5%~6.9% | 5.30% | 4.62% | -1.76%~11.21% | 36.0% | 19.6% | 8.8% | 11.5% | 22.2%/41.1% |
| 10c | 5.1%~7.3% | 5.62% | 4.74% | -2.47%~12.20% | 38.5% | 23.0% | 12.1% | 13.7% | 25.6%/46.7% |
| 10d | 5.8%~8.2% | 6.37% | 5.01% | -3.88%~14.31% | 42.6% | 29.1% | 18.5% | 17.3% | 31.8%/56.0% |

估值三情景（10 年，2000 次，seed=42）对 P(≥6%/8%/10%) 影响：基准 → 估值回归 → 低估（仅红利/创业板/科创50 调整；**美股不纳入均值回归**，三情景下美股预期收益一致；低估情景不再假设美股分位降至 25%）；完整表见 `docs/forward-looking.md` 第 7.1 节与 `forecast.html`。**10 年预测对假设/估值/盈利/利率高度敏感，不是承诺。**

## 10 年周期视角（真实复权净值 2016-01 ~ 2026-12）

| 标的 | 长周期年化 | 长周期最大回撤 | 2022–2026 年化 | 2026 年 |
| --- | ---: | ---: | ---: | ---: |
| 上证红利 510880 | +5.07% | -20.2% | +5.73% | +10.3% |
| 中证红利 515080 | +10.53% | -16.9% | +5.07% | +5.3% |
| 红利低波 512890 | +12.18% | -16.5% | +9.29% | +7.1% |
| 创业板 159915 | -0.40% | -56.5% | -6.58% | -29.6% |
| 科创50 588000 | -1.48% | -59.7% | -1.56% | -7.3% |
| 纳指100 513100 | +17.58% | -30.0% | +11.57% | +3.6% |
| 标普500 513500 | +13.08% | -32.9% | +9.99% | +2.1% |
| 国债 511010 | +2.58% | -4.4% | +2.87% | +2.7% |
| 货币 511880 | +1.76% | -0.0% | +1.11% | +0.8% |
| 黄金 518880 | +11.30% | -39.4% | +15.04% | -21.7% |

- 周期分段：2019–2021 创业板累计 +173.2%、2022–2024 -33.3%、2025–2026 +11.0%；上证红利 +23.5% / +20.3% / +11.6%；纳指100 2022–2024 +42.4%（美股并非没有熊市，长周期最大回撤 -30%）。
- 模型长/短窗口真实回测：6a 长 +3.42% vs 短 +3.69%；8a +6.08% vs +5.47%；10a +8.48% vs +6.76%；10c（2018-12 起）+13.92% vs +10.23%；10d +15.86% vs +11.12%——短窗口相对长窗口差 -0.62% ~ -4.74%（10c/10d），提示不能外推 2022–2026。
- 完整周期表、模型回测、黄金相关性见 `docs/forward-looking.md` 第 8 节，以及 dashboard/index/research/forecast 页面「10 年周期视角」区块。

## 基金池与选基（仅指数基金）

20 只真实样本按 `index_strict` 筛选（截至 2026-12-31）：**15 通过 / 5 被拒**（红利默认 021550.OF + 备选 512890/510880/515080；创业板 159915；科创板 588000；海外 513500/513100；债券 511010/511260/511360/511220；货币 511990/511880；黄金 518880。被拒：588080、588090 相关性去重；159941 费率；513300 相关性去重；511660 费率）。详见 [docs/fund-selection.md](docs/fund-selection.md)。

## Web 仪表盘与接口

启动 `python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv` 后访问 <http://127.0.0.1:8765>：

- 组合 KPI、配置/类别分布、净值走势、持仓明细、相关性热力图、再平衡面板、分散度提示；
- 模型组合推荐（5 套，有效权重、真实估值条件状态、黄金 5% 卫星）；
- 前瞻预测 / 情景与概率（模型、1/3/5/10 年、目标年化，`/api/forecast`）；
- 指数估值与分红区块（9 项资产：上证红利/中证红利/红利低波 H30269/红利低波100 930955（pending 分位）/创业板指/科创50/纳斯达克100/标普500/黄金，展示估值状态与历史分位、PE/PB、是否分红与股息率、新浪财经行情页链接；黄金/债券/货币如实标注不适用或无股息；不再罗列 19 只 ETF 净值涨跌列表）与数据源说明（蛋卷指数估值 API + 同花顺 MCP 后台交叉校验 + 天天基金历史净值）；
- 投资偏好、条件卫星、真实估值与黄金、真实数据结论；10 年周期视角；
- **总览 / 仪表盘**：本周「该不该动」每周复盘（本地只读本机私有持仓；静态页为通用空持仓提示且明确「仅当前浏览器、不上传」）与数据质量中心（总分/状态/告警/新鲜度/跨源校验，含本机最近刷新状态只读展示与命令说明）；
- **持仓 Tab**：对账单导入（支付宝 / 天天基金 / 通用 CSV，解析预览→净持仓重建→写入本机私有 `holdings.json` 或浏览器 localStorage；页面明示隐私提示）与持仓穿透/重叠度（真实 `data/fund_overlap.json` 热力矩阵、集中度、N/A 说明、折叠方法与免责声明）；
- **再平衡 Tab**：现有再平衡面板旁新增再平衡规则引擎（真实私有持仓只读 evaluation + 当前估值快照运行 `evaluate_rebalance_rules`；规则 chips、动作卡、偏离条、新增现金只买不卖试算、真实历史回测净值/回撤 SVG 与指标表；无持仓时给温和提示不报错）；
- 选基 / 指数基金池（7 类含黄金）；自我进化（RSI）面板；保留底部 6 个 Tab（总览/趋势/持仓/相关性/再平衡/更多）；深色/浅色主题，无外部 CDN/脚本。

### 集成模块入口与隐私边界（item 25–28）

| 模块 | 本地仪表盘入口 | 静态 Pages | CLI / 命令 |
| --- | --- | --- | --- |
| item 25 再平衡规则引擎 | 再平衡 Tab `#rebalance-rules`；`GET /api/rebalance-rules` | 静态展示演示组合规则评估 + 真实回测（不依赖本地 API） | `python3 -m fund_portfolio.rebalance_rules --demo`（或 `--json` / `--html`） |
| item 26 数据质量中心 | 总览 `#quality-section`；`GET /api/quality` | 内嵌公开报告 `data/data_quality_report.json` | `python3 -m fund_portfolio.data_quality --write --fail-on error` |
| item 27 定期刷新 + 每周复盘 | 总览 `#weekly-review`（只读本机私有持仓）；`GET /api/weekly-review` | 通用空持仓提示（不读取本机私有持仓） | `python3 scripts/run_refresh_jobs.py --group quick --json` |
| item 28 对账单导入 + 持仓穿透 | 持仓 Tab `#statement-import-section` / `#lookthrough-section`；`POST /api/import-preview` | 对账单纯浏览器解析（仅 localStorage）；穿透真实数据 | `python3 -m fund_portfolio.lookthrough refresh`（或 `fetch` / `build`） |

**隐私边界**：
- 个人持仓只保存在本机私有文件 `~/.local/share/fund-investment/holdings.json`（可用 `FUND_INVESTMENT_HOLDINGS_FILE` 覆盖）或当前浏览器 `localStorage`，不进入 public 仓库、静态构建或日志；静态 `scripts/build_pages.py` 不读取该文件、本机私有每周复盘或 `refresh_status.json`。
- 对账单解析只在内存 / 当前浏览器中进行，不保存原文；本地仪表盘写入 `PUT /api/holdings`（0600 私有文件），公开静态页只写当前浏览器 localStorage，不上传；`POST /api/import-preview` 只在内存解析，不落盘。
- 定期刷新锁/日志/状态/每周复盘均写入本机私有目录 `~/.local/share/fund-investment/`（默认 0600/0700），日志与状态落盘前脱敏；API key 只从本机环境变量或仓库外私有文件读取，仓库与静态页 grep 无 key/token/真实个人数据。
- 全部新模块自包含内联 CSS/JS/SVG，无外链 CDN/脚本/字体；移动端 360–430px 不横向溢出，关键触控目标 ≥44px；明暗主题均通过设计系统 CSS 变量兼容。

| 接口 | 说明 |
| --- | --- |
| `GET /api/dashboard?...` | 组合分析、绩效、相关性、净值、再平衡；可选 `model_id=10a&pool=1` |
| `GET /api/models` | 5 套模型（含有效权重、`valuation_conditions`、`conditional_display`、`valuation`、`current_forecast` 目标档位/当前估值预期与 10 年回测） |
| `GET /api/models/export?id=10a&pool=1&format=dashboard` | 导出/载入模型（含黄金 518880；缺失分类防御回退货币） |
| `GET /api/valuation` | 全部估值指数状态（红利/成长/美股/黄金 not_applicable、阈值、manual_overrides） |
| `GET /api/forecast?model=10a&years=1,3,5,10&target=0.10&runs=4000&valuation_mode=mean_reversion` | 前瞻预测（10 年、估值三情景、终值/低于本金概率、免责声明） |
| `GET /api/screen` | 20 只真实指数基金筛选结果（7 类别；021550.OF 场外联接专属通道） |
| `GET /api/hithink` | 同花顺 MCP fund 端点 ETF 行情/净值快照、a-share 个股估值样例与数据源状态 |
| `GET /api/evolution?root=evolution_demo` | 自我进化面板数据（哈希链重算校验） |
| `GET /api/quality` | 数据质量中心报告（`overall`/`datasets`/`cross_checks`/`alerts`） |
| `GET /api/weekly-review` | 每周复盘（只读本机私有持仓；可传 `model_id`） |
| `GET /api/rebalance-rules?model_id=10a&new_cash=0&backtest=1` | 真实持仓规则评估与历史回测（只读本机私有持仓） |
| `POST /api/import-preview` | 对账单导入内存预览（`{text, source?, existing_transactions?, replace?}`，不落盘） |
| `GET /api/report?...&download=1` | Markdown 投研报告 |

## 快速开始与 CLI

```bash
python3 -m unittest discover -s tests -v       # 372 项测试全部通过

# 组合分析 / 再平衡 / 报告
python3 -m fund_portfolio analyze --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --risk-free-rate 0.02
python3 -m fund_portfolio rebalance --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --cash 10000
python3 -m fund_portfolio report --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --out report.md

# 模型 / 估值 / 筛选 / 预测 / 规划
python3 -m fund_portfolio models --target 10
python3 -m fund_portfolio models --export 10a --pool data/fund_pool.json --out data/models/10a_pool.json
python3 -m fund_portfolio valuation
python3 -m fund_portfolio refresh-market --provider hithink-fund   # 需先 export HITHINK_FINANCE_API_KEY；或 python3 scripts/refresh_hithink.py
python3 -m fund_portfolio screen --nav data/fund_universe_nav.csv --meta data/fund_metadata.csv --rule index_strict --top 5 --show-rejected --out data/fund_pool.json
python3 -m fund_portfolio forecast --all --years 1 3 5 10 --runs 4000
python3 -m fund_portfolio forecast --model 10c --years 10 --valuation-mode base
python3 -m fund_portfolio forecast --model 10c --years 10 --valuation-mode undervalued
python3 -m fund_portfolio plan --model 10c --goal 1000000 --years 10 --monthly 3000
python3 scripts/update_model_forecasts.py --check   # 校验模型目标档位/当前估值预期与 forecast 一致

# 新模块：再平衡规则 / 数据质量 / 定期刷新与周复盘 / 对账单与穿透
python3 -m fund_portfolio.rebalance_rules --demo
python3 -m fund_portfolio.data_quality --write --fail-on error
python3 scripts/run_refresh_jobs.py --group quick --json
python3 -m fund_portfolio.lookthrough refresh
python3 -m fund_portfolio.lookthrough build   # 仅用已有 data/fund_top_holdings.json 重建重叠数据

# 静态页面
python3 scripts/build_pages.py --out site_dist
python3 scripts/build_forecast_page.py --out-dir site_dist

# 自我进化（RSI）演示
python3 -m fund_portfolio evolve review --root evolution_demo
python3 -m fund_portfolio evolve report --root evolution_demo --out evolution_demo/evolution_report.md
```

## 自我进化（RSI）

> RSI = Recursive Self-Improvement（递归自我进化），不是技术指标 RSI。详见 [docs/rsi-architecture.md](docs/rsi-architecture.md)。

`evolution_demo/` 为真实数据（2022-01-04 ~ 2026-12-30，示例组合未加黄金）运行产物：55 条决策、165 条 outcomes、10 条 lesson 候选（1 条批准、9 条隔离）、20 代 × 种群 30 × seed 42、生产版本保持 v0（无候选晋升）、273 条事件哈希链校验通过；回测/模拟推演不代表未来收益，不构成投资建议。

## 测试与项目结构

```text
fund-investment/
├── README.md
├── docs/ (data-sources.md / forward-looking.md / fund-selection.md / research.md / rsi-architecture.md / rsi-research.md)
├── data/
│   ├── fund_metadata.csv / fund_universe_nav.csv / fund_universe_nav_10y.csv
│   ├── fund_021550_profile.json / fund_021550_nav.csv / fund_021550_comparison.json
│   ├── index_930955_price.csv / index_930955_total_return.csv / index_930955_factsheet.json / index_930955_proxy_008114_nav.csv
│   ├── fetch_report.json / fetch_report_10y.json / fund_pool.json / screening_config.json
│   ├── hithink_market_snapshot.json / hithink_nav_snapshot.json / hithink_valuation_snapshot.json / index_sina_links.json
│   ├── valuation_snapshot.json / valuation_config.json
│   ├── forward_assumptions.json / model_portfolios.json / rebalance_rules.json
│   ├── data_quality_report.json
│   ├── fund_top_holdings.json / fund_overlap.json
│   ├── sample_portfolio.json / sample_nav.csv / models/
├── scripts/
│   ├── fetch_eastmoney.py / fetch_valuation.py / refresh_hithink.py / generate_sample_data.py
│   ├── build_forecast_page.py / build_pages.py / run_refresh_jobs.py
├── fund_portfolio/
│   ├── analysis.py / rebalance.py / report.py / metrics.py / models.py / data.py
│   ├── screening.py / model_portfolios.py / valuation.py / preference.py
│   ├── forecast.py / forecast_pages.py / history_cycle.py
│   ├── web.py / templates.py / cli.py / categories.py / hithink.py
│   ├── rebalance_rules.py / data_quality.py / refresh_jobs.py
│   ├── statement_import.py / lookthrough.py / integration_sections.py
│   ├── evolution/ 与 evolution_dashboard.py
├── docs/ (data-sources.md / forward-looking.md / fund-selection.md / research.md / rsi-architecture.md / rsi-research.md / rebalance-rules.md / data-quality.md / refresh-jobs.md / import-lookthrough.md)
├── evolution_demo/
└── tests/ (含新增 test_rebalance_rules.py / test_data_quality.py / test_refresh_jobs.py / test_statement_import.py / test_lookthrough.py / test_integration_tools.py；覆盖集成入口、隐私隔离、静态构建不泄漏私有持仓、API、无外链与移动端兼容)
```

## 重要风险提示

- 真实数据来自公开接口（天天基金/东方财富、蛋卷基金），可能存在滞后、口径差异、抓取失败或停服；抓取失败时估值保持 `pending_data`，不编造；
- 历史 10 年周期不代表未来；红利当前高估可能持续很久，估值均值回归时点与幅度不确定；美股 NDX/SP500 不纳入机械估值均值回归（长期盈利增长/估值中枢漂移、历史分位样本窗口短），PE/分位仅作信息展示与风险提示；
- 创业板/科创50 高波动高回撤（历史最大回撤约 55%–60%），只做严格低估时的小仓位卫星；黄金无现金流、高波动（2022–2026 最大回撤 39.4%），仅 5% 小仓位避险卫星；
- 所有前瞻概率均为基于假设的模拟推演，不是预测或承诺，不构成投资建议。

## 「怎么用 / 我的持仓」：3 步行动指南与本机私有持仓（新增）

- 仪表盘总览顶部新增「怎么用 / 我现在该做什么」3 步行动指南：选模型（用钱年限 + 可接受最大回撤即时推荐 5 套模型之一；也可直接点选）→ 当前估值行动卡与买入清单（输入计划投入金额/分批月数，按模型有效目标权重算术分配，可复制/打印）→ 每月跟投 5 步流程（链接到再平衡/自我进化/前瞻预测）。
- 「持仓」Tab 新增「我的持仓」：录入买入记录（日期、基金代码/名称、金额或份额+净值、申购费率、备注），自动计算成本/市值/盈亏与当前权重；选择 6a/8a/10a/10c/10d 模型后给出当前 vs 目标权重对比、资产桶归并、偏离和买入/卖出/不动建议（阈值：偏离 <1% 或金额 <100 元 → 不动；可填追加资金；条件卫星按 `data/valuation_snapshot.json` 当前分位规则计算）。
- **个人持仓隐私**：本地 `python3 -m fund_portfolio serve` 仅通过 127.0.0.1 的 `GET/PUT /api/holdings` 读写本机私有文件，默认路径 `~/.local/share/fund-investment/holdings.json`（可用环境变量 `FUND_INVESTMENT_HOLDINGS_FILE` 覆盖）；文件不进 public 仓库、不进入 GitHub Pages 静态构建。静态 Pages 无本机接口时降级为当前浏览器 `localStorage`（仅保存在当前浏览器，不上传），可导出/导入 JSON/CSV 或复制持仓摘要手动发给助手。
- 持仓与建议仅为按公开净值/模型规则的算术展示，不构成投资建议；系统不会自动下单/不接入券商，需用户确认后自行下单；费用、税、场外申赎（如 021550.OF 申购/赎回 T+1 确认、管理+托管 0.20%）、QDII 溢价/限购、黄金仅 5% 卫星等风险提示已列出。
