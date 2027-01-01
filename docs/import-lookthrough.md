# 对账单导入 + 持仓穿透（item 28）

本文档说明 `fund_portfolio/statement_import.py`（对账单导入 / 净持仓重建 / HTML 导入段）与
`fund_portfolio/lookthrough.py`（基金前十大持仓抓取 / 重叠度 / 相关性 / 集中度 / HTML 穿透段）的格式支持、
口径、局限、隐私边界与数据刷新方式。

> 隐私提醒：本仓库不包含任何真实或合成个人对账单文件；测试 fixtures 均在测试文件中明确标注为
> 「测试用合成样例」。对账单解析只在内存/当前浏览器中完成，不会写入仓库、日志或公开页。

## 一、对账单导入

### 1. 支持的来源与列名

来源自动识别：`detect_statement_source(text) -> 'alipay' | 'eastmoney' | 'generic' | 'unknown'`
（可传 `str` 或 `bytes`；`encoding_hint` 用于显式指定 GBK/GB18030 等编码）。

| 来源 | 识别线索 | 常见表头（别名容错） |
| --- | --- | --- |
| 支付宝 / 蚂蚁财富 (`alipay`) | 文本含「支付宝 / 蚂蚁财富 / 蚂蚁基金 / 余额宝 / 支付宝交易号」等 | 确认日期、基金代码、基金名称、业务类型、确认金额、确认份额、确认净值、手续费、交易状态；可带说明行、汇总行「持有收益/累计收益」等多余列 |
| 天天基金 / 东方财富 (`eastmoney`) | 文本含「天天基金 / 东方财富 / 1234567 / 月度数据 / 拼音」等 | 基金代码（6 位）、基金名称/拼音、业务类型（买入/定投/赎回/分红/转换）、交易日期、确认金额、确认份额、确认净值、手续费、交易状态 |
| 通用 (`generic`) | 表头满足至少 2 个标准字段，且含日期/代码/名称之一 | 日期/确认日期/交易日期/成交时间/申请日期；基金代码/代码/产品代码；基金名称/名称；业务类型/交易类型/类型/业务；确认金额/金额/交易金额；确认份额/份额；确认净值/单位净值/净值；手续费/费用；交易状态/状态 |

格式容错：
- 编码：自动去除 UTF-8 BOM；`bytes` 输入按 `encoding_hint -> utf-8-sig -> gb18030 -> gbk -> utf-8` 依次严格解码；
- 分隔符：自动识别逗号 CSV、Tab TSV、分号；
- 杂行：跳过前导说明行（如支付宝抬头/账户信息/`说明：`）、空行、分隔线、`合计/总计/汇总/小计` 行、尾部注释行；
- 金额/份额/净值清洗：去除 `¥`/`￥`/`元`/`份`/千分位逗号/空格，支持括号负数与末尾负号；`--`/空值视为缺失；
- 日期多格式：`YYYY-MM-DD`、`YYYY/MM/DD`、`YYYY.MM.DD`、`YYYYMMDD`、带时间（如 `2026-01-05 15:00:00`）、`YYYY年M月D日`；
- 基金代码规范化：提取 6 位数字；`.OF` 后缀兼容并统一（基金池内 `021550` 与 `021550.OF` 归一为 `021550.OF`；其他未知 6 位代码保留数字，带 `.OF` 保留后缀）；
- 业务类型映射：买入/申购/认购/定投/定期定额/转入/追加 → `buy`；赎回/卖出/变现 → `sell`；分红/红利/股息/收益分配（含再投资）→ `dividend`（附 `dividend_type: reinvest|cash`）；转换 → `convert`；拆分/折算/未识别 → `other`；
- 交易状态：含「失败/撤单/撤销/无效/拒绝/关闭/未成交」或「待确认/处理中/确认中/未确认/在途」的行跳过并写入 `warnings`；空白/成功/已确认等视为有效。

### 2. 函数接口

```python
from fund_portfolio.statement_import import (
    detect_statement_source, parse_statement_text, build_net_positions,
    to_holdings_transactions, find_duplicate_imports, merge_import_transactions,
    preview_statement_import, render_import_section_html,
)
```

- `parse_statement_text(text, *, source=None, encoding_hint=None) -> dict`
  - 返回 `{source, encoding, transactions, warnings, skipped_count, detected_columns}`；
  - 每条 transaction 字段：`{date, code, name, action, amount, shares, nav, fee, raw_status, raw}`；
  - `warnings` 为 `[{row, reason}]`（`row` 为文件行号）；`detected_columns` 为 `{标准字段: 原始表头或 None}`。
- `build_net_positions(parsed, *, as_of=None) -> dict`
  - 返回 `{positions, warnings, excluded, closed_positions, method, as_of}`；
  - 每条 position：`{code, name, shares, cost_basis, avg_cost, realized_pnl, dividends, first_date, last_date, transactions_count, latest_nav, latest_nav_date}`；
  - `excluded` 为 `[{row, code, date, reason}]`；不抛异常、不产生负份额。
- `to_holdings_transactions(positions, *, date=None) -> list[dict]`
  - 每只基金生成一条「期初净持仓」记录：`date=首笔有效交易日期`（缺失时用 `date` 参数或当天）、`code`、`name`、`shares=净份额`、`amount=累计净投入成本`、`nav=对账单最近确认净值（无则 None）`、`fee_rate=0`、`note='由对账单导入（净持仓，已核对）'`；
  - 记录可直接被现有 `holdings.normalize_transactions` 接受：成本（`cost`）等于对账单累计净投入，不会被当前净值篡改；缺失净值时由现有逻辑使用最新公开净值（不伪造）。
- `find_duplicate_imports(existing_transactions, incoming_transactions) -> list[dict]`：按 `(基金代码, 日期)` 提示重复；
- `merge_import_transactions(existing, incoming, *, replace=False)`：默认跳过重复，`replace=True` 替换同基金/日期既有记录；
- `preview_statement_import(text, *, existing_transactions=None, source=None, encoding_hint=None, as_of=None, date=None, replace=False)`：一次完成解析→净持仓→转持仓→去重预览（均在内存中）。

### 3. 净持仓与成本口径

- 同一基金多次买入/定投/申购：份额累加，成本累加「确认金额 + 手续费」；
- **卖出采用移动加权平均成本法**：卖出时按当前 `cost_basis / shares` 结转成本，`realized_pnl += 卖出确认金额 - 手续费 - 结转成本`；部分赎回后剩余成本与份额按比例保留；
- 全部赎回后持仓清零，不进入当前 `positions`，其已实现盈亏/分红保存在 `closed_positions`；
- **红利再投资**：按分红金额增加份额与成本（`dividends` 同时累计分红毛额），净值/份额无法推算时报警或按 0 成本入账并提示；
- **现金分红**：只累计到 `dividends`，不增加份额、**不重复计入持仓市值**、不冲减成本；
- **超卖 / 未持有却卖出**：整行忽略并写入 `excluded` / `warnings`，不产生负份额；允许 1e-4 份以内的份额舍入误差（超过部分忽略）；
- **转换 / 拆分 / 折算 / 无法识别业务**：不做猜测性拆分，整行列入 `excluded` 并要求人工核对；若对账单给出转换的两条独立腿，可人工按卖出+买入核对后再导入；
- 精度：份额保留 6 位小数，金额/成本/盈亏/分红保留 2 位小数，平均成本保留 4 位小数；排序按日期稳定排序；
- `as_of`：晚于截止日的记录列入 `excluded`。

### 4. 去重与重复导入

同一份对账单重复导入时，`to_holdings_transactions` 对每只基金生成 `(code, 首笔日期)` 键；与既有记录
（本机私有 `holdings.json`、浏览器 localStorage 或页面导入的持仓）存在相同 `(code, date)` 时：
- 默认 `replace=False`：跳过重复并列出 `duplicates`（已存在基金/日期）；
- 勾选/传入 `replace=True`：用新导入的期初净持仓记录替换既有同键记录；
- 浏览器端「写入持仓」会读取 localStorage / `/api/holdings` 中已有记录，按同一规则合并。

### 5. 隐私边界

- Python 解析/重建只在内存中完成；模块不写文件、不打印原文、不记录对账单内容；
- HTML 导入段 `render_import_section_html(*, static_mode=False)` 自包含（内联 CSS/JS，无外链/CDN/远程脚本），不嵌入任何个人数据；
- 浏览器端解析/预览只在当前页面内存与 `localStorage`（键 `fund-investment-holdings-v1`，与「我的持仓」一致）中进行，只在当前浏览器可见、不上传；文件读取用浏览器 `TextDecoder` 尝试 UTF-8/GB18030；
- 本地仪表盘模式可选调用现有 `PUT /api/holdings` 写入本机私有文件（0600），失败则降级到 localStorage；公开静态 Pages 只写 localStorage；
- 不要将真实对账单提交到仓库；请自行保留原始对账单文件以便核对。

### 6. 已知局限

- 各销售机构对账单字段/业务命名存在差异，未列出的别名可能识别不到，会进入 `warnings` 供核对；
- 转换、拆分、份额折算、红利转投等无法仅凭单边记录可靠重建，明确排除而非猜测；
- 对账单可能只覆盖近 1 年，若买入早于对账单区间，仅导入对账单区间内的交易会低估份额/成本；请使用覆盖全部持仓历史的对账单，或核对后用「期初净持仓」方式补充；
- 现金分红与红利再投资的识别依赖业务类型文字及份额列；若机构只给汇总分红，请人工核对；
- 导入的是**当前净持仓快照**，不是逐笔交易明细；成本基准与已实现盈亏来自对账单重建，若对账单缺失早期记录请以券商/基金公司记录为准；
- QDII 净值/确认日可能滞后，对账单日期以确认日期为准。

## 二、持仓穿透与重叠度

### 1. 真实前十大持仓抓取

- 来源：天天基金 F10 基金持仓接口
  `https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=jjcc&code=<6位代码>&topline=10`，
  解析最新报告期「股票投资明细」表格（股票代码、名称、占净值比例、持股数、持仓市值），落盘
  `data/fund_top_holdings.json`（顶层含 `source`/`url_template`/`as_of`，每只基金含
  `status`/`report_date`/`report_label`/`holdings`/`top10_weight_pct`/`source_url`/`caliber`）；
- 当前基金池 20 只（`holdings.KNOWN_FUNDS`）：
  - 12 只有真实股票前十大持仓：红利/红利低波/创业板/科创50/纳指/标普500 等指数基金；
  - 8 只 `unavailable`：4 只债券指数（511010/511260/511360/511220）、3 只货币（511880/511990/511660）、
    1 只黄金（518880）——F10 无股票投资明细，如实标注原因，重叠度显示 N/A，绝不编造；
  - `021550.OF`（博时中证红利低波动100ETF联接A，跟踪 930955.CSI，场外联接）：其直接股票明细仅有少量
    打新个股（合计约 0.01%），不具代表性；改用其**目标 ETF 159307（红利低波100ETF博时）**最新报告期
    前十大持仓穿透，数据中标注 `caliber='target_etf_lookthrough'`、`via_code='159307'` 与说明，
    不冒充联接基金自身持仓（近似口径，未按联接基金持有 ETF 比例缩放权重）；
- 抓取失败（网络不可用/接口变更）会重试后如实标注 `unavailable` 与原因，不做任何编造；
  `data/fund_top_holdings.json` 当前 `as_of` 为抓取日期，持仓报告期以各基金 `report_date` 为准（最新可得季报，存在披露滞后）。

### 2. 重叠度、相关性与集中度定义

- **底层股票重叠度（pairwise）**：两只基金前十大持仓中，按股票代码匹配相同股票，取两者占净值比例较小值之和：
  `score(a,b) = Σ_stock min(weight_a, weight_b)`，单位为百分点（0-100 分）。
  同时输出共同标的列表（`shared`：`code/name/weight_a/weight_b/overlap`）与相对并集口径 `jaccard_weight`；
  **这是仅基于前十大持仓的下限近似**，不是全持仓真实重叠；
- **过高提示**：`score >= 15` 或日收益相关系数 `>= 0.80` 触发提示（阈值写入 `data/fund_overlap.json` 的 `thresholds`）；
  例如真实数据中科创50 同类 ETF 之间前十大重叠约 58.8-58.9 分、相关性≈1.00；
  纳指100 与标普500 前十大重叠约 33.8-35.4 分、相关性≈0.94（以实际计算为准）；
- **收益相关性**：复用仓库真实复权净值 CSV `data/fund_universe_nav.csv`，按最近 252 个共同交易日日收益计算
  Pearson 相关系数（至少 60 个观测；窗口/起止/观测数/来源写入每对结果），不引入外部行情；
- **组合层集中度**：给定组合权重（小数或百分比均可），穿透后单只股票合计权重 =
  `Σ_fund 组合权重_f × 该股票占基金净值比例`（仅统计已披露前十大）；
  输出 `coverage_pct`（有前十大数据的基金权重覆盖度）、`missing`（缺失基金与原因）、
  `disclosed_weight_pct`（已披露前十大穿透合计）、`undisclosed_weight_pct`（覆盖基金中未披露的前十大以外部分）、
  前 1/3/5/10 大集中度、HHI 与 Top 30 股票列表；
  `data/fund_overlap.json` 内置示例组合（`data/sample_portfolio.json` 目标权重）与等权可用池两个组合的集中度。

### 3. 函数接口

```python
from fund_portfolio.lookthrough import (
    fetch_fund_top_holdings, refresh_top_holdings_file, load_top_holdings,
    compute_return_correlations, compute_overlap, compute_concentration,
    build_overlap_dataset, refresh_overlap_file, load_overlap_data,
    render_lookthrough_html,
)
```

- `fetch_fund_top_holdings(codes=None, *, timeout=15, retries=2, sleep=0.4) -> dict`：真实抓取（默认基金池 20 只）；
- `refresh_top_holdings_file(path=None, ...)`：抓取并写 `data/fund_top_holdings.json`；
- `compute_overlap(top_holdings, *, correlations=None, portfolio_weights=None, concentration_name='') -> dict`：
  纯计算，返回 `funds/unavailable/pairs/matrix/high_overlap_warnings/concentration` 等；
  `portfolio_weights` 传入时附带 `concentration`；
- `compute_concentration(top_holdings, portfolio_weights, *, name='') -> dict`：组合层集中度；
- `build_overlap_dataset(top_holdings=None, *, root=None, nav_path=None, window=252)`：组装完整数据集；
- `refresh_overlap_file(path=None, ...)`：写 `data/fund_overlap.json`；
- `render_lookthrough_html(overlap=None, *, portfolios=None) -> str`：自包含 HTML 段（热力矩阵、集中度横条、
  过高提示、unavailable 说明、折叠方法与免责声明；无外链 CDN/脚本，移动端 360px 不溢出；`portfolios`
  可传入 `[{id/name, weights}]` 覆盖展示的组合集中度）。

### 4. 数据文件与刷新

- `data/fund_top_holdings.json`：真实抓取的基金前十大持仓（含 `source`/`url_template`/`as_of`/每基金 `report_date`/`holdings`；
  unavailable 有 `reason`）；
- `data/fund_overlap.json`：计算结果（`as_of`、`sources`、`method`、`funds`、`unavailable`、`pairs`、`matrix`、
  `high_overlap_warnings`、`correlations`、`concentrations`、`disclaimer`）；
- 刷新命令（仓库根目录，仅标准库）：

```bash
python3 -m fund_portfolio.lookthrough refresh   # 重新抓取真实前十大并重建 data/fund_overlap.json
python3 -m fund_portfolio.lookthrough fetch     # 仅抓取 data/fund_top_holdings.json
python3 -m fund_portfolio.lookthrough build     # 仅用已有 top_holdings 重建 data/fund_overlap.json
```

- 外部接口可能变更或有频率限制；抓取失败只会标 `unavailable`，不会用假数据填充。报告期随基金季报更新，
  重新运行 `refresh` 即可刷新。

### 5. HTML 集成说明（给集成 worker）

- 导入段：`render_import_section_html(static_mode=True|False)` 返回完整 `<section id="statement-import-section">` 片段，
  自包含 `<style>` 与 `<script>`；静态 Pages 传 `static_mode=True`（只写 localStorage），本地仪表盘传 `False`
  （可调用现有 `PUT /api/holdings`）。
- 穿透段：`render_lookthrough_html(overlap=None, portfolios=None)` 返回 `<section id="lookthrough-section">` 片段；
  `overlap=None` 时读取 `data/fund_overlap.json`；无需 JS，不修改 `templates.py` / `web.py` / `build_pages.py`。
- 两者均使用 CSS 变量 fallback（`var(--text, ...)` 等），不依赖外网字体/CDN/脚本。

### 6. 局限与免责声明

- 只有公开前十大持仓 → 重叠度、集中度均为**下限近似**，未披露持仓未穿透；
- 基金报告期存在滞后（当前为最新可得季报）；QDII 净值/持仓披露可能更慢；
- 债券/货币/黄金无股票前十大 → 重叠度 N/A，组合集中度覆盖度会扣除其权重；
- 021550.OF 为联接基金，使用目标 ETF 159307 前十大作为近似口径；
- 收益相关性来自历史真实净值，窗口有限（252 个共同交易日），历史相关不代表未来；
- 所有结果仅用于研究展示，不构成投资建议。
