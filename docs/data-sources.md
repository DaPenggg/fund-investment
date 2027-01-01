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
| 19 只 ETF 最新行情快照 | **同花顺 MCP fund 端点** `hithink-finance-fund` · `get_fund_market_snapshot` | `data/hithink_market_snapshot.json`、`scripts/refresh_hithink.py`、`python3 -m fund_portfolio refresh-market --provider hithink-fund` | 抓取 `2027-01-01T14:27:35+08:00`；`market_state=休市`、最近交易日 `2026-12-31`；19/19 真实行情 |
| 19 只 ETF 最新净值（交叉验证/展示） | **同花顺 MCP fund 端点** `hithink-finance-fund` · `get_fund_performance_nav_snapshot` | `data/hithink_nav_snapshot.json`、同一刷新命令 | 抓取 `2027-01-01T14:27:35+08:00`；19/19 真实单位净值/复权净值 |
| A 股个股估值样例（仅记录能力边界，**不参与指数估值/条件卫星**） | **同花顺 MCP a-share 端点** `hithink-finance-a-share` · `get_a_share_valuations_snapshot` | `data/hithink_valuation_snapshot.json` | 抓取 `2027-01-01T14:27:35+08:00`；4 只个股样例 + 5 个指数探测 |
| 代码检索与名称消歧 | **同花顺 MCP meta 端点** `hithink-finance-meta` · `get_meta_tickers_search` | 本页探测记录；`fund_portfolio/hithink.py` 支持 `provider="meta"` / `--meta-endpoint` | 真实探测 `q=510880, asset_type=fund-etf` 返回 `510880.SH 红利ETF华泰柏瑞` |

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
- 典型值：`510880.SH` 单位净值 `3.5143`、复权净值 `4.1796`（2026-12-31，日涨跌 `-0.77%`）；`518880.SH` 单位净值 `7.2943`、复权净值 `2.7554`（2026-12-31，`+0.37%`）；`512890.SH` 单位净值 `1.2584`、复权净值 `2.5168`。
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

- 本地仪表盘（`/`，`#hithink-market-section`）、静态 `dashboard.html`、`index.html`、`forecast.html` 均展示「同花顺实时行情 / 数据源」区块：19 只 ETF 真实最新价/昨收/涨跌额/涨跌幅/成交量/成交额/换手率/行情时间/状态与来源 `hithink-finance-fund`；最新净值交叉验证表（单位净值/复权净值/净值日期/日涨跌/与天天基金差异）；数据源状态（fund + a-share + meta + 蛋卷 API + 天天基金）与免责声明。缺失数据如实 **N/A**，不编造。
- 本地 API：`GET /api/hithink` 返回行情快照、净值快照、个股估值样例与数据源状态。
- 限制与风险：
  - 实时行情可能延迟（盘前/休市/网络延迟）；2027-01-01 为元旦休市，快照为 2026-12-31 最近收盘数据；`market_state` 为交易时段/已知休市日启发式推断，节假日请以交易所公告为准并可 `--market-state` 覆盖。
  - QDII/ETF 场内价格与基金净值存在折溢价与滞后差异；同花顺最新净值与天天基金 10 年复权净值在红利/城投债/货币 ETF 上口径差异较大，交叉验证字段仅作提示，不直接混算。
  - 同花顺历史日线实测为未复权价格，且窗口最长 5 年，不替换天天基金 10 年复权净值 CSV。
  - 同花顺 a-share 端点个股估值仅为样例与能力展示，不用于指数估值分位、条件卫星或 10 年估值均值回归；指数估值统一来自蛋卷 API。
  - 所有数据与页面仅研究演示，**不构成投资建议**；历史业绩不代表未来。
