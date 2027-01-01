# 数据源说明与同花顺 MCP 接入

> 本页记录真实探测结论、数据接入方式、数据质量边界与免责声明。所有结论来自 2027-01-01 对本机配置的同花顺 MCP `hithink-finance-a-share`（endpoint `https://fuyao.aicubes.cn/mcp/a-share`，Streamable HTTP，header `X-api-key`）的真实调用；API key 仅存本机环境变量/本机私有配置，**不写入仓库、文档、日志或快照**（提交前须检查 key 前缀无匹配）。

## 1. 数据源分工（最终来源逻辑）

| 数据 | 来源 | 文件 / 入口 | as_of / 更新方式 |
| --- | --- | --- | --- |
| 指数 PE/PB/历史分位（条件卫星与 10 年估值均值回归） | **蛋卷基金公开指数估值 API**（`https://danjuanfunds.com/djapi/index_eva/dj`） | `data/valuation_snapshot.json`、`scripts/fetch_valuation.py` | 截至 2026-12-31（美股 2026-12-30）；`python3 scripts/fetch_valuation.py` 刷新 |
| 基金历史复权净值（10 年收益/波动/相关性/回测） | **天天基金/东方财富** | `data/fund_universe_nav_10y.csv`、`data/fund_metadata.csv`、`scripts/fetch_eastmoney.py` | 截至 2026-12-31/30；见 `data/fetch_report_10y.json` |
| 基金最新行情快照（19 只基金） | **同花顺 MCP** `get_a_share_prices_snapshot` | `data/hithink_market_snapshot.json`、`scripts/refresh_hithink.py`、`python3 -m fund_portfolio refresh-market --provider hithink` | 抓取时间见 `fetched_at`；本轮真实抓取 `2027-01-01T14:12:08+08:00` |
| A 股个股估值样例（仅记录能力边界，**不参与指数估值/条件卫星**） | **同花顺 MCP** `get_a_share_valuations_snapshot` | `data/hithink_valuation_snapshot.json` | 抓取时间见 `fetched_at`；本轮 4 只个股样例 + 5 个指数探测 |

**关键口径：指数估值来自蛋卷 API，同花顺 MCP 仅用于行情/个股估值。** 同花顺 MCP 的估值接口是 A 股个股估值，经真实探测不支持指数代码，不能提供指数 PE/PB/历史分位，因此不替换、不混用 `data/valuation_snapshot.json`，也不伪造指数分位。页面与文档同步标注该边界。

## 2. 真实探测结论（2027-01-01）

### 2.1 `get_a_share_prices_snapshot`（行情快照）

- **支持 A 股个股**：`600519.SH` 成功返回 `thscode/ticker/last_price/prev_price/price_change/price_change_ratio_pct/open_price/high_price/low_price/volume/turnover` 等字段，例如贵州茅台 `last_price=1568`、`prev_price=1568`、`price_change_ratio_pct=0`、`volume=2882499`、`turnover=4513419400`（2026-12-31 收盘口径，响应时间戳 2027-01-01 盘前/休市）。
- **代码后缀**：必须为 `6 位数字 + .SH/.SZ`（如 `600519.SH`、`000001.SZ`）；省略后缀或使用 `.OF/.XSHG/.SS` 等返回 `Invalid parameter format: thscodes`。
- **19 只基金（ETF/QDII/债券/货币/黄金）均不可查**：按 `.SH`/`.SZ` 逐只调用 19 个代码（`510880.SH 512890.SH 515080.SH 159915.SZ 588000.SH 588080.SH 588090.SH 513100.SH 513300.SH 159941.SZ 513500.SH 511010.SH 511260.SH 511360.SH 511220.SH 511880.SH 511990.SH 511660.SH 518880.SH`）全部返回 `code=3001, message="Target not found"`。其中 QDII（513100/513300/159941/513500）与黄金 ETF（518880）同样不可查。
- 因此 `data/hithink_market_snapshot.json` 中 19 只基金行情字段均为 `null`、`status="not_found"`、`error="Target not found"`，页面如实显示 **N/A**，不编造价格；`summary={"total":19,"available":0,"missing":19}`。
- 批量传多个代码时，只要包含不支持的 ETF，服务端整体返回 `Target not found`；刷新脚本会回退为逐只调用以记录每只真实错误。

### 2.2 `get_a_share_valuations_snapshot`（估值快照）

- **支持 A 股个股**（PE/PB/PS/PCF）：真实样例（写入 `data/hithink_valuation_snapshot.json`）：
  - `600519.SH` 贵州茅台：`pe_ttm=23.857232`、`pb_mrq=7.227484`、`ps_ttm=11.237079`、`pcf_ttm=18.25338`
  - `000001.SZ` 平安银行：`pe_ttm=5.418304`、`pb_mrq=0.494205`
  - `300033.SZ` 同花顺：`pe_ttm=35.919214`、`pb_mrq=16.863047`
  - `601318.SH` 中国平安：`pe_ttm=10.40895`、`pb_mrq=0.982394`
- **不支持指数**：实测 `000922.SH`、`000015.SH`、`399006.SZ`、`000688.SH`、`000300.SH`、`000001.SH`、`399001.SZ` 均返回 `Target not found`；`000922/000015/399006/000688` 等无后缀或 `H30269`/`CSIH30269`/`H30269.SH` 返回 `Invalid thscode`（`H30269` 非该接口合法 thscode 格式）。
- 结论：同花顺 MCP **不提供指数 PE/PB/分位**。`data/hithink_valuation_snapshot.json` 明确 `index_valuation_supported=false` 并保存指数探测记录；`data/valuation_snapshot.json` 继续使用蛋卷 API 的真实指数估值，`as_of=2026-12-31`（美股 2026-12-30）。

### 2.3 `get_a_share_prices_historical`（历史 K 线）

- **A 股个股可用**：`600519.SH` 日线 `adjust=backward` 成功返回 OHLC、成交量/额与 `date_ms`（窗口最长 10 年）。
- **A 股 ETF 不可用**：`510880.SH`、`518880.SH`（以及 `510880.OF`）返回 `code=1002, message="Unknown thscode: ..."`。因此**无法用同花顺历史 K 线与天天基金 ETF 复权净值做直接数值对比**，本仓库不编造对比结果。
- 口径差异说明（若未来支持 ETF，对比时需注意）：
  1. **价格 vs 净值**：同花顺历史 K 线为场内交易价格/成交口径；天天基金 CSV 为基金复权净值。ETF 场内价格受折溢价、流动性、交易时段与涨跌停影响，QDII 还有汇率、境外市场时差与净值 T+1/T+2 披露滞后，黄金 ETF 跟踪金价且存在溢价波动；两者不会逐日相等。
  2. **复权方式**：同花顺 `backward`（后复权）按分红/送股/配股因子调整历史价格；天天基金“复权净值”采用分红再投资假设的单位净值序列，分红时点、税费与再投资价格假设不同，累计收益也会有差异；比较前应统一复权方向与日期对齐。
  3. 替代交叉校验：当前仅能对个股（如 600519.SH）验证 K 线接口可用；ETF 历史净值仍以天天基金 CSV 为准，页面/预测明确标注来源。
- 本轮未将同花顺历史 K 线写入 `data/`（避免与现有真实净值数据混淆），仅作为能力探测记录。

## 3. 客户端与刷新命令

### 3.1 环境变量（本机配置，不入仓库）

```bash
export HITHINK_FINANCE_API_KEY='<本机 key>'
# 可选：覆盖 endpoint
export HITHINK_MCP_URL='https://fuyao.aicubes.cn/mcp/a-share'
```

- 客户端只从环境变量 `HITHINK_FINANCE_API_KEY` 读取 key；也可显式传 `--key-file` 指向**仓库外**本机私有文件（纯文本或本机 JSON，解析 `X-api-key` / `HITHINK_FINANCE_API_KEY` 字段）。
- 缺 key 时脚本返回退出码 2 并清晰提示设置环境变量，不崩溃、不发起网络请求。
- 不打印/记录请求头；异常信息与快照写入前脱敏（`sk-...` 不落盘）。快照只含行情/估值数据与公开 endpoint，不含 key。

### 3.2 刷新命令

```bash
# 推荐：模块 CLI
python3 -m fund_portfolio refresh-market --provider hithink

# 或独立脚本
python3 scripts/refresh_hithink.py

# 可选参数
python3 scripts/refresh_hithink.py \
  --endpoint https://fuyao.aicubes.cn/mcp/a-share \
  --timeout 30 --retries 2 \
  --market-out data/hithink_market_snapshot.json \
  --valuation-out data/hithink_valuation_snapshot.json
```

- 实现：`fund_portfolio/hithink.py`（MCP Streamable HTTP JSON-RPC：`initialize` → `notifications/initialized` → `tools/call`，支持 JSON 与 SSE 响应解析、`Mcp-Session-Id` 会话、超时/重试/HTTP 与 JSON-RPC 错误处理、key 脱敏）；`scripts/refresh_hithink.py`；CLI `refresh-market`。
- 仅标准库（`urllib`/`json`），不新增依赖。

## 4. 页面展示与限制

- 本地仪表盘（`/`，`#hithink-market-section`）、静态 `dashboard.html`、`index.html`、`forecast.html` 均展示「同花顺实时行情 / 数据源」区块：19 只基金代码/名称/类别/thscode/现价/昨收/涨跌幅/成交量/成交额/行情时间/状态，以及数据源状态（同花顺 MCP + 蛋卷 API + 天天基金）、指数估值 as_of 与来源、免责声明。无数据如实 **N/A**。
- 本地 API：`GET /api/hithink` 返回行情快照、个股估值样例与数据源状态。
- 限制与风险：
  - 实时行情可能延迟（盘前/休市/网络延迟）；当前同花顺 MCP 不支持 ETF/指数行情，19 只基金全部为 N/A，**不能作为交易依据**。
  - QDII/ETF 场内价格与基金净值存在折溢价与滞后差异；历史净值来自天天基金，指数估值来自蛋卷，三者口径不同，不直接混算。
  - 同花顺 MCP 个股估值仅为样例与能力展示，不用于指数估值分位、条件卫星或 10 年估值均值回归。
  - 所有数据与页面仅研究演示，**不构成投资建议**；历史业绩不代表未来。
