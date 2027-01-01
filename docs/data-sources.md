# 数据源说明与同花顺 MCP 多端点接入

> 本页记录真实探测结论、数据接入方式、数据质量边界与免责声明。所有结论来自 2027-01-01 对本机配置的同花顺 MCP 三个端点（Streamable HTTP，header `X-api-key`，同一 key）真实调用：
> - `hithink-finance-fund`：`https://fuyao.aicubes.cn/mcp/fund`（ETF/基金行情、净值、历史、资料）
> - `hithink-finance-a-share`：`https://fuyao.aicubes.cn/mcp/a-share`（A 股个股行情/估值）
> - `hithink-finance-meta`：`https://fuyao.aicubes.cn/mcp/meta`（代码检索/名称消歧）
>
> API key 仅存本机环境变量/本机私有配置，**不写入仓库、文档、日志或快照**（提交前须检查仓库无 key 前缀匹配）。

## 1. 数据源分工（最终来源逻辑）

| 数据 | 来源 | 文件 / 入口 | as_of / 更新方式 |
| --- | --- | --- | --- |
| 指数 PE/PB/历史分位（条件卫星与 10 年估值均值回归） | **蛋卷基金公开指数估值 API**（`https://danjuanfunds.com/djapi/index_eva/dj`） | `data/valuation_snapshot.json`、`scripts/fetch_valuation.py` | 截至 2026-12-31（美股 2026-12-30）；`python3 scripts/fetch_valuation.py` 刷新 |
| 基金历史复权净值（10 年收益/波动/相关性/回测） | **天天基金/东方财富** | `data/fund_universe_nav_10y.csv`、`data/fund_metadata.csv`、`scripts/fetch_eastmoney.py` | 截至 2026-12-31/30；见 `data/fetch_report_10y.json` |
| 021550.OF 资料/净值/费率/分红/回撤（场外联接默认红利标的） | **同花顺 MCP fund 端点** `hithink-finance-fund` 多工具 + 天天基金 F10 费率页交叉校验 | `data/fund_021550_profile.json`、`data/fund_021550_nav.csv`、`data/fund_021550_comparison.json`、`scripts/fetch_fund_021550.py` | 真实调用；净值 2024-07-19~2026-12-31（590 行，约 2.45 年短历史）；as_of 2026-12-31 |
| 930955 红利低波100 估值/10年指数历史 | **中证指数官方 factsheet PDF（2026-11-30）** + **中证指数官方历史行情 API** `index-perf`（930955 价格 / H20955 全收益） | `data/index_930955_factsheet.json`、`data/index_930955_price.csv`、`data/index_930955_total_return.csv`、`data/index_930955_proxy_008114_nav.csv` | factsheet as_of 2026-11-30；官方 10 年 2016-01-04~2026-12-31 共 2,673 交易日；930955 历史估值分位 pending_data |
| 19 只 ETF 最新行情快照 | **同花顺 MCP fund 端点** `hithink-finance-fund` · `get_fund_market_snapshot` | `data/hithink_market_snapshot.json`、`scripts/refresh_hithink.py`、`python3 -m fund_portfolio refresh-market --provider hithink-fund` | 抓取 `2027-01-01T14:27:35+08:00`；`market_state=休市`、最近交易日 `2026-12-31`；19/19 真实行情 |
| 19 只 ETF 最新净值（交叉验证/展示） | **同花顺 MCP fund 端点** `hithink-finance-fund` · `get_fund_performance_nav_snapshot` | `data/hithink_nav_snapshot.json`、同一刷新命令 | 抓取 `2027-01-01T14:27:35+08:00`；19/19 真实单位净值/复权净值 |
| A 股个股估值样例（仅记录能力边界，**不参与指数估值/条件卫星**） | **同花顺 MCP a-share 端点** `hithink-finance-a-share` · `get_a_share_valuations_snapshot` | `data/hithink_valuation_snapshot.json` | 抓取 `2027-01-01T14:27:35+08:00`；4 只个股样例 + 5 个指数探测 |
| 代码检索与名称消歧 | **同花顺 MCP meta 端点** `hithink-finance-meta` · `get_meta_tickers_search` | 本页探测记录；`fund_portfolio/hithink.py` 支持 `provider="meta"` / `--meta-endpoint` | 真实探测 `q=510880, asset_type=fund-etf` 返回 `510880.SH 红利ETF华泰柏瑞` |
| 新浪财经行情页链接（页面跳转） | **新浪财经公开页面**（逐条 HTTP 校验 200） | `data/index_sina_links.json`、`fund_portfolio/hithink.py` `load_sina_links()` | 2027-01-01 校验，详见第 5 节 |

**关键口径：指数估值来自蛋卷 API；同花顺 fund 端点提供 ETF/基金行情与净值；同花顺 a-share 端点仅个股估值样例，不支持指数分位；meta 端点用于代码检索/名称消歧。** 不替换、不混用 `data/valuation_snapshot.json`，不伪造指数分位。

> 修正说明：上一轮只探测了 `hithink-finance-a-share` 端点，因此错误得出「同花顺 MCP 仅支持个股」的结论。该结论已更正：**a-share 端点仅个股；fund 端点提供 ETF/基金行情、净值、历史等；meta 提供元数据/代码消歧**。

## 2. 真实探测结论（2027-01-01）

### 2.1 fund 端点 `get_fund_market_snapshot`（19/19 真实 ETF 行情）

- **入参注意**：官方 schema 参数名为单数 `thscode`（逗号分隔完整代码，1-100 个）；传 `thscodes` 会被忽略并使用默认 `510300.SH`。客户端已按 `{"thscode": "510880.SH,...,518880.SH"}` 调用。
- **19/19 返回真实行情**（`code=0, message=success`，响应 timestamp `1798784961000` = `2027-01-01T14:29:21+08:00`，实际为 2026-12-31 收盘数据；今日休市）：

| 代码 | 名称 | 现价 | 昨收 | 涨跌额 | 涨跌幅 | 成交量 | 成交额 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 510880.SH | 红利ETF华泰柏瑞 | 3.519 | 3.541 | -0.022 | -0.621% | 162,359,360 | 571,238,710 |
| 512890.SH | 红利低波ETF华泰柏瑞 | 1.259 | 1.273 | -0.014 | -1.100% | 873,925,900 | 1,102,168,350 |
| 515080.SH | 中证红利ETF招商 | 1.580 | 1.585 | -0.005 | -0.315% | 244,504,200 | 386,211,690 |
| 159915.SZ | 创业板ETF易方达 | 2.243 | 2.212 | +0.031 | +1.401% | 3,593,159,900 | 7,994,801,500 |
| 588000.SH | 科创50ETF华夏 | 1.311 | 1.290 | +0.021 | +1.628% | 5,259,256,200 | 6,833,489,900 |
| 588080.SH | 科创50ETF易方达 | 1.267 | 1.246 | +0.021 | +1.685% | 2,392,046,500 | 3,000,117,200 |
| 588090.SH | 科创50ETF华泰柏瑞 | 1.275 | 1.254 | +0.021 | +1.675% | 146,190,470 | 184,448,940 |
| 513100.SH | 纳指ETF国泰 | 2.181 | 2.207 | -0.026 | -1.178% | 117,069,046 | 255,568,100 |
| 513300.SH | 纳斯达克ETF华夏 | 2.679 | 2.710 | -0.031 | -1.144% | 82,796,218 | 221,899,080 |
| 159941.SZ | 纳指ETF广发 | 1.620 | 1.641 | -0.021 | -1.280% | 394,811,470 | 640,025,820 |
| 513500.SH | 标普500ETF博时 | 2.554 | 2.581 | -0.027 | -1.046% | 92,495,596 | 235,975,900 |
| 511010.SH | 国债ETF国泰 | 140.849 | 140.905 | -0.056 | -0.040% | 8,749,900 | 1,232,460,950 |
| 511260.SH | 十年国债ETF国泰 | 134.704 | 134.894 | -0.190 | -0.141% | 22,543,800 | 3,036,906,700 |
| 511360.SH | 短融ETF海富通 | 114.372 | 114.357 | +0.015 | +0.013% | 512,335,660 | 58,595,604,000 |
| 511220.SH | 城投债ETF海富通 | 10.142 | 10.162 | -0.020 | -0.197% | 96,526,466 | 979,102,580 |
| 511880.SH | 银华日利ETF | 100.056 | 100.045 | +0.011 | +0.011% | 275,065,950 | 27,523,608,000 |
| 511990.SH | 华宝添益ETF | 100.005 | 99.995 | +0.010 | +0.010% | 229,297,000 | 22,931,216,000 |
| 511660.SH | 货币ETF建信 | 100.008 | 100.000 | +0.008 | +0.008% | 8,636,201 | 863,701,960 |
| 518880.SH | 黄金ETF华安 | 7.297 | 7.277 | +0.020 | +0.275% | 545,408,600 | 3,958,377,300 |

- 返回字段另含 `open_price/high_price/low_price/turnover_ratio_pct/price_amplitude_ratio_pct`。快照保留 `provider=hithink-finance-fund`、`endpoint=https://fuyao.aicubes.cn/mcp/fund`、`fetched_at`、`as_of=2026-12-31`、`market_state=休市`、`market_date=2026-12-31`、`timestamp`、延迟提示与免责声明；响应 timestamp 为调用响应时间，休市时行情为最近收盘。
- 降级策略：批量调用失败时逐只回退并记录每只真实错误；个别代码缺失/返回错误时该行如实 `status!=ok`、`N/A`，不编造；`summary` 反映实际可用数量。
- `market_state` 由交易时段/已知休市日启发式推断（2027-01-01 元旦为休市），CLI 可用 `--market-state` 显式覆盖。

### 2.2 fund 端点 `get_fund_performance_nav_snapshot`（19/19 最新净值）

- 入参 `thscodes`（1-20 个完整代码，逗号分隔）；19/19 返回 `unit_nav/adj_nav/nav_date/chg_pct`，写入 `data/hithink_nav_snapshot.json`。
- 典型值：`021550.OF` 为场外联接基金，单独由 `get_fund_profile_detail` / 公开资料获取（见 2.6）；`510880.SH` 单位净值 `3.5143`、复权净值 `4.1796`（2026-12-31，日涨跌 `-0.77%`）；`518880.SH` 单位净值 `7.2943`、复权净值 `2.7554`（2026-12-31，`+0.37%`）；`512890.SH` 单位净值 `1.2584`、复权净值 `2.5168`。
- 与本地天天基金最新复权净值交叉验证（`data/hithink_nav_snapshot.json` 字段 `eastmoney_latest_nav` / `adj_vs_eastmoney_pct`）：
  - **完全一致（0.00%）**：512890、159915、588000、588090、513100、513300、159941、513500、511360 等；
  - **接近（≤0.4%）**：511010（+0.36%）、511260（+0.13%）、511660（+0.09%）、518880（+0.04%）、588080（-0.13%）；
  - **口径差异较大（仅作校验，不直接混算）**：515080（+6.06%）、511220（+8.97%）、510880（+25.30%）、511880（-98.95%）、511990（+9895%，货币基金单位净值 100 元与复权净值/份额折算口径不同）。
  - 结论：净值快照用于页面展示与交叉验证；10 年收益/风险/相关性/回测仍统一使用 `data/fund_universe_nav_10y.csv`（天天基金），不替换、不混算。

### 2.3 fund 端点 `get_fund_market_historical`（ETF 日线，抽样 510880/518880）

- 窗口最长 5 个自然年（超过返回 `code=1003 Parameter value out of range`）；`interval=1d`；成功返回 `date_ms/open/high/low/close/volume/turnover`，`adjust` 为空（原始日线价格，未复权）。批量工具 `get_fund_market_historical_batch` 最多 10 只/批，描述称前复权但实测 `adjust` 同样为空。
- 2022-01-04 ~ 2026-12-31 与天天基金复权净值对比（1,211 个交易日逐日对齐）：

| 基金 | 区间 | 同花顺历史首/末收盘 | 同花顺区间涨跌 | 天天基金首/末复权净值 | 天天基金区间涨跌 | 差异与说明 |
| --- | --- | --- | ---: | --- | ---: | --- |
| 510880.SH | 2022-01-04 ~ 2026-12-31 | 2.278 → 3.519 | **+54.48%** | 2.5258 → 3.3356 | **+32.06%** | 累计收益差约 **22.42 个百分点**；点位比由 0.9019 变为 1.055，红利 ETF 分红除权与天天基金复权净值再投资口径不同；同花顺净值快照 `adj_nav=4.1796` 亦与 CSV `3.3356` 差 +25.30% |
| 518880.SH | 2022-01-04 ~ 2026-12-31 | 3.620 → 7.297 | **+101.57%** | 1.369 → 2.7544 | **+101.20%** | 累计收益仅差 **0.37 个百分点**；点位比稳定约 2.65x（场内价格/不同份额折算基准差异），趋势一致；价格受折溢价/交易时段影响，净值按基金口径 |

- 口径差异原因：① 同花顺历史为场内交易价格/成交口径，天天基金 CSV 为复权净值，ETF 价格受折溢价、流动性、交易时段影响，QDII 还受汇率与净值披露时滞影响；② 复权方式不同：同花顺 `get_fund_market_historical` 实测未做前/后复权（`adjust=None`），天天基金“复权净值”按分红再投资假设，分红时点/再投资价格假设不同，红利类差异最明显；③ 黄金 ETF 存在份额/价格基准差异，点位不可直接相等但收益率可比（差 0.37pp）。
- 本轮未用同花顺历史替换 10 年 NAV CSV，仅作为交叉验证记录写入本页。

### 2.4 a-share 端点 `get_a_share_valuations_snapshot`（保留个股样例）

- **支持 A 股个股**（PE/PB/PS/PCF）：真实样例（写入 `data/hithink_valuation_snapshot.json`）：
  - `600519.SH` 贵州茅台：`pe_ttm=23.857232`、`pb_mrq=7.227484`、`ps_ttm=11.237079`、`pcf_ttm=18.25338`
  - `000001.SZ` 平安银行：`pe_ttm=5.418304`、`pb_mrq=0.494205`
  - `300033.SZ` 同花顺：`pe_ttm=35.919214`、`pb_mrq=16.863047`
  - `601318.SH` 中国平安：`pe_ttm=10.40895`、`pb_mrq=0.982394`
- **不支持指数**：`000922.SH`、`000015.SH`、`399006.SZ`、`000688.SH` 等返回 `Target not found`；`H30269` 返回 `Invalid thscode`。`data/hithink_valuation_snapshot.json` 明确 `index_valuation_supported=false` 并保留指数探测记录；`data/valuation_snapshot.json` 继续使用蛋卷 API（`as_of=2026-12-31`）。
- a-share 端点的 `get_a_share_prices_snapshot` 仅支持 A 股个股，不用于 19 只 ETF 行情（ETF 行情/净值统一由 fund 端点提供）。

### 2.5 meta 端点 `get_meta_tickers_search`（代码消歧）

- 真实调用 `q=510880, asset_type=fund-etf` 返回 `thscode=510880.SH, ticker=510880, name=红利ETF华泰柏瑞, asset_type=fund-etf, exchange=SH`；`q=平安` 可返回跨市场多结果（A股/场外基金），用于不确定代码/名称时先消歧再取数。
- 另提供 `get_meta_tickers_list`（按资产类别分页代码表）。客户端 `resolve_endpoint(provider="meta")` 默认指向 `/mcp/meta`，可通过 `--meta-endpoint` / `HITHINK_MCP_BASE_URL` 配置。


### 2.6 021550.OF（博时中证红利低波动100ETF联接A）真实调用与 930955 公开数据

**同花顺 fund 端点真实调用（`data/fund_021550_profile.json`）**：

- `get_fund_profile_detail`：fund_name「低波动A」、公司「博时基金管理有限公司」、经理杨振建、成立日 2024-07-19、规模 29.78 亿元（2026-09-30）、跟踪指数 `930955.CSI` 红利低波100、最新单位净值 1.1467；费率：管理 0.15%/年、托管 0.05%/年、销售服务 0.00%/年（合计 0.20%），申购标准 1.00%/优惠 0.10%（<100 万，1 折），赎回 <7 天 1.50%、≥7 天 0.00%（与天天基金 F10 当前一致）。
- `get_fund_performance_nav`（`range=fyear`, `nav_type=unit,adj`）：2024-07-19~2026-12-31 共 **590 个净值日**（约 2.45 年）；首日单位/复权净值 1.0000，末日 1.1467/1.2608 → 写入 `data/fund_021550_nav.csv`。
- `get_fund_performance_returns`：近 1 月 +3.76%、近 3 月 +7.49%、近 6 月 +15.85%、近 1 年 **+6.69%**、近 2 年 +10.78%、成立以来 +26.08%（3 年无，因成立不足 3 年）。
- `get_fund_performance_drawdowns`：近 1 年最大回撤 **11.8271%**、近 2 年/成立以来 12.0629%、近 6 月 5.1506%。
- `get_fund_corporate_actions_dividends`：**8 次分红，累计 0.1068 元/份**，除息日 2025-03-11、2025-06-16、2025-09-08、2025-12-08、2026-03-10、2026-06-08、2026-09-08、2026-12-08（按季）；记录写入 profile JSON。
- `get_fund_portfolio_holdings`：2026-09-30 持有 159307.SZ「博时中证红利低波动100ETF」占净值 94.53%；`get_fund_portfolio_asset_allocation` 等一并存 profile JSON。
- `get_fund_performance_indicators_historical`：`track_index_pe_ttm_five_year_percentile` 序列在 2026-12 出现 99.89→0.00→0.11 跳变，口径不稳定，**不采用为估值分位**，profile JSON 中明确记录并说明。
- **截图差异（真实校验）**：规模 29.78 亿、年运营费 0.20%、申购 1.00%/常见 1 折 0.10%、近 1 年 +6.69%、近 1 年最大回撤 11.83%、分红 8 次累计 0.1068 元/份按季均与真实来源一致；但用户截图中的赎回「7-30 天 0.30%、≥30 天 0.05%」与同花顺 MCP、天天基金 F10 当前展示的「≥7 天 0.00%」不一致，页面/文档如实标注差异，实际以基金合同/销售机构最新公告为准。
- 场外基金特性：申购 T+1 确认、赎回确认 T+1、到账时间以销售机构为准；无场内折溢价/换手率，基金池用场外联接专属通道（不套用 ETF 3 年成立/750 日门槛）。

**天天基金 F10 费率页交叉校验**：`https://fundf10.eastmoney.com/jjfl_021550.html`（2027-01-01 实际抓取 HTTP 200）：管理 0.15%、托管 0.05%、销售服务 0.00%；申购 <100 万 1.00%/优惠 0.10%、100-500 万 0.80%/0.08%、≥500 万 1000 元/笔；赎回 <7 天 1.50%、≥7 天 0.00%；确认 T+1。

**930955 官方数据（中证指数官方，非蛋卷）**：

- `data/index_930955_factsheet.json`：官方 factsheet PDF（`https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/930955factsheet.pdf`，as_of 2026-11-30）：PE 9.36、PB 0.79、股息率 4.90%；价格指数 1年 -3.07%、3年年化 2.80%、5年年化 4.61%、2022 -3.92%、2023 8.74%、2024 12.70%、2025 -0.71%；全收益指数代码 H20955。
- `data/index_930955_price.csv` / `index_930955_total_return.csv`：中证指数官方 `https://www.csindex.com.cn/csindex-home/perf/index-perf` 真实抓取 2016-01-04~2026-12-31（2,673 交易日；按年抓取后去除年初非交易日合成行）：
  - 价格指数 930955（不含分红）：10 年年化 +3.61%、波动 15.65%、最大回撤 28.63%；
  - 全收益 H20955（含分红再投）：10 年年化 +8.03%、波动 15.60%、最大回撤 26.17%；重叠区间 2024-07-19~2026-12-31 年化 +9.73%、最大回撤 13.41%（021550 同期年化 +9.92%、最大回撤 12.06%，相对 H20955 年化跟踪误差 1.74%、累计差 +0.54%）。
- `data/index_930955_proxy_008114_nav.csv`：008114 天弘中证红利低波动100A（同一 930955，2019-12-10 成立）真实复权净值代理，2019-12-10~2026-12-31 共 1702 行，年化 +9.30%、波动 14.49%、最大回撤 14.06%；明确标注为另一只基金（非 021550），仅作同指数较长历史参考，不冒充 021550。
- `data/valuation_snapshot.json` 中新增 `930955`：PE 9.36 / PB 0.79 / 股息率 4.90%（factsheet 2026-11-30；官方 API 2026-12-31 PE 9.20），历史分位 `percentile=null`、`status=pending_data`（蛋卷未覆盖 930955），**不把 H30269 的 72.68% 分位当成 930955 分位**。

## 3. 客户端与刷新命令

### 3.1 环境变量（本机配置，不入仓库）

```bash
export HITHINK_FINANCE_API_KEY='<本机 key>'
# 可选：统一配置 base URL（默认 https://fuyao.aicubes.cn/mcp，自动拼接 /fund /a-share /meta）
export HITHINK_MCP_BASE_URL='https://fuyao.aicubes.cn/mcp'
# 兼容旧配置：仅覆盖 a-share 端点
export HITHINK_MCP_URL='https://fuyao.aicubes.cn/mcp/a-share'
```

- 客户端只从环境变量 `HITHINK_FINANCE_API_KEY` 读取 key；也可显式传 `--key-file` 指向**仓库外**本机私有文件（纯文本或本机 JSON，解析 `X-api-key` / `HITHINK_FINANCE_API_KEY` 字段，自动跳过 `{env:...}` 占位符）。
- 缺 key 时脚本返回退出码 2 并清晰提示设置环境变量，不崩溃、不发起网络请求。
- 不打印/记录请求头；异常信息与快照写入前脱敏（`sk-...` 不落盘）。快照只含行情/净值/估值数据与公开 endpoint，不含 key。

### 3.2 刷新命令

```bash
# 推荐：刷新 fund 端点 ETF 行情 + 最新净值（19 只）
python3 -m fund_portfolio refresh-market --provider hithink-fund

# 刷新 a-share 端点个股估值样例（仅能力边界样例）
python3 -m fund_portfolio refresh-market --provider hithink-a-share

# 默认 hithink：同时刷新 fund 行情/净值 + a-share 个股估值样例
python3 -m fund_portfolio refresh-market --provider hithink

# 或独立脚本
python3 scripts/refresh_hithink.py --provider hithink-fund

# 可选参数
python3 scripts/refresh_hithink.py \
  --provider hithink \
  --base-url https://fuyao.aicubes.cn/mcp \
  --timeout 30 --retries 2 \
  --market-out data/hithink_market_snapshot.json \
  --nav-out data/hithink_nav_snapshot.json \
  --valuation-out data/hithink_valuation_snapshot.json
```

- 实现：`fund_portfolio/hithink.py`（标准库 Streamable HTTP JSON-RPC：`initialize` → `notifications/initialized` → `tools/call`，支持 JSON 与 SSE 响应解析、`Mcp-Session-Id` 会话、超时/重试/HTTP 与 JSON-RPC 错误处理、key 脱敏、多端点解析）；`scripts/refresh_hithink.py`；CLI `refresh-market`。
- 仅标准库（`urllib`/`json`），不新增依赖。

## 4. 页面展示与限制

- 本地仪表盘（`/`，`#hithink-market-section`）、静态 `dashboard.html`、`index.html`、`forecast.html`、`research.html`、`rsi-research.html` 均展示「指数估值与分红」区块（替换原「同花顺实时行情 / 数据源」19 只 ETF 净值涨跌列表）：
  - 主表按资产逐行展示：资产/指数名称、估值状态（高估/低估/中性 + 历史分位，如「高估 · 84%分位」）、PE/PB、是否分红与股息率（如「有分红 · 股息率 4.07%」）、新浪财经行情页链接（`target="_blank" rel="noopener"`）。
  - 覆盖 9 项资产：上证红利 000015、中证红利 000922、红利低波 H30269、红利低波100 930955（021550.OF 跟踪，PE/PB/股息率来自官方 factsheet，历史分位 pending_data）、创业板指 399006、科创50 000688、纳斯达克100 NDX、标普500 SP500、黄金 518880；数值全部来自 `data/valuation_snapshot.json`（as_of 2026-12-31；美股 2026-12-30），不编造。
  - 黄金 518880 如实标注「不适用 PE/PB（商品无盈利）」「无股息（商品无分红）」；债券类（511010/511260/511360/511220 等）与货币类（511880/511990/511660 等）在表下注明属非权益资产、不适用 PE/PB 权益指数估值、非股息（票息/利息收益）。
  - 数据源小字：指数估值/股息率来自蛋卷基金 API；同花顺 fund MCP 行情/净值/个股估值仅作交叉校验/后台数据（数据文件 `data/hithink_*_snapshot.json` 与刷新脚本保留）；免责声明：历史分位不代表未来，不构成投资建议。
  - 缺失数据如实 **N/A**，不编造。
- 本地 API：`GET /api/hithink` 返回行情快照、净值快照、个股估值样例与数据源状态。
- 限制与风险：
  - 实时行情可能延迟（盘前/休市/网络延迟）；2027-01-01 为元旦休市，快照为 2026-12-31 最近收盘数据；`market_state` 为交易时段/已知休市日启发式推断，节假日请以交易所公告为准并可 `--market-state` 覆盖。
  - QDII/ETF 场内价格与基金净值存在折溢价与滞后差异；同花顺最新净值与天天基金 10 年复权净值在红利/城投债/货币 ETF 上口径差异较大，交叉验证字段仅作提示，不直接混算。
  - 同花顺历史日线实测为未复权价格，且窗口最长 5 年，不替换天天基金 10 年复权净值 CSV。
  - 同花顺 a-share 端点个股估值仅为样例与能力展示，不用于指数估值分位、条件卫星或 10 年估值均值回归；指数估值统一来自蛋卷 API。
  - 所有数据与页面仅研究演示，**不构成投资建议**；历史业绩不代表未来。

## 5. 新浪财经链接校验（2027-01-01）

- 配置：`data/index_sina_links.json`（每项记录 `url`、`verified_status`、`verified_title`、`note`），模板渲染时本地读取，不依赖运行时外网；`fund_portfolio/hithink.py::load_sina_links()` 在文件缺失时回退内置映射。
- 校验方式：对每个最终 URL 执行 `curl -sL -o /dev/null -w "%{http_code} %{url_effective}" --max-time 20 <url>`，并检查最终页面标题与标的对应，要求 HTTP 200 且非错误页/死链。
- 结果（9/9 通过；新增 930955 红利低波100 → 新浪无指数页，改用跟踪场外基金 021550 的新浪基金页，实测 HTTP 200）：

| 资产 | 代码 | 最终链接 | HTTP | 页面标题（校验） |
| --- | --- | --- | ---: | --- |
| 上证红利 | 000015 | https://finance.sina.com.cn/realstock/company/sh000015/nc.shtml | 200 | 红利指数(000015)大盘走势图,大盘指数实时行情_新浪财经_新浪网 |
| 中证红利 | 000922 | https://finance.sina.com.cn/realstock/company/sh000922/nc.shtml | 200 | 中证红利(000922)大盘走势图,大盘指数实时行情_新浪财经_新浪网 |
| 红利低波 | H30269 | https://finance.sina.com.cn/fund/quotes/512890/bc.shtml | 200 | 华泰柏瑞_华泰柏瑞中证红利低波动ETF(512890)_基金行情_新浪财经_新浪网（新浪无 H30269 指数页，改用跟踪 ETF 512890 基金页） |
| 创业板指 | 399006 | https://finance.sina.com.cn/realstock/company/sz399006/nc.shtml | 200 | 创业板指(399006)大盘走势图,大盘指数实时行情_新浪财经_新浪网 |
| 科创50 | 000688 | https://finance.sina.com.cn/realstock/company/sh000688/nc.shtml | 200 | 科创50(000688)大盘走势图,大盘指数实时行情_新浪财经_新浪网 |
| 纳斯达克100 | NDX | https://stock.finance.sina.com.cn/usstock/quotes/.NDX.html | 200 | 纳斯达克100指数(.NDX)股票股价,实时行情,新闻,财报,研报评级_新浪财经_新浪网 |
| 标普500 | SP500 | https://stock.finance.sina.com.cn/usstock/quotes/.INX.html | 200 | 标普500指数(.INX)股票股价,实时行情,新闻,财报,研报评级_新浪财经_新浪网 |
| 黄金 | 518880 | https://finance.sina.com.cn/fund/quotes/518880/bc.shtml | 200 | 华安黄金_华安黄金ETF(518880)_基金行情_新浪财经_新浪网（realstock sh518880 为 404，改用基金页） |
| 红利低波100 | 930955 | https://finance.sina.com.cn/fund/quotes/021550/bc.shtml | 200 | 博时中证红利低波动100ETF联接A(021550)_基金行情_新浪财经_新浪网（新浪无 930955 指数页，改用跟踪基金 021550 页面） |

- 说明：`https://finance.sina.com.cn/realstock/company/sh512890/nc.shtml`、`sh513100/nc.shtml`、`sh513500/nc.shtml`、`sh518880/nc.shtml`、`H30269/nc.shtml`、`ndx/nc.shtml` 实测均为 404，不采用；`https://stock.finance.sina.com.cn/usstock/quotes/SPX.html` 会跳转错误页（sorry.php），不采用；标普500 使用可访问的 `.INX` 页面。
