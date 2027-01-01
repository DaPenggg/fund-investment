# 再平衡规则引擎（item 25）

`fund_portfolio/rebalance_rules.py` 是一个**纯标准库、可配置、可审计、可回测**的再平衡规则引擎。
它消费 `holdings.evaluate_holdings(...)` 的评估结果与公开估值/净值数据，输出结构化动作、
带理由的检查项、真实历史回测和自包含 HTML。**不自动下单、不读取本机私有持仓、不预测短期。**

> 免责声明：本工具仅用于组合研究与纪律辅助，非投资建议；历史估值与回测不代表未来收益。
> 实际交易前请核对基金合同、最新费率与净值。

## 1. 公开接口

```python
from fund_portfolio.rebalance_rules import (
    DEFAULT_RULES,
    load_rebalance_rules,
    evaluate_rebalance_rules,
    backtest_rebalance_rules,
    render_rebalance_rules_html,
    build_demo_payload,
)
```

### `evaluate_rebalance_rules(evaluation, rules=None, valuation=None, new_cash=0.0, last_rebalance_date=None, today=None) -> dict`

- `evaluation`：`holdings.evaluate_holdings(...)` 的返回对象（读取 `model` / `buckets` / `positions` / `summary` / `warnings`）。
  权重口径与 holdings 一致：`deviation = current_weight - target_weight`，目标权重来自已应用估值条件仓的模型。
- `rules`：规则 dict（部分字段会与 `DEFAULT_RULES` 深合并）或 JSON 路径；`None` 时加载 `data/rebalance_rules.json`。
- `valuation`：估值快照原始 dict（`data/valuation_snapshot.json`）或 `valuation.evaluate_valuation(...)` 输出；
  `None` 时读取仓库默认快照；`{}` 表示无估值数据（不阻断买入，仅警告）。
- `new_cash`：新增现金（元）；`>0` 时进入“只买不卖”模式。
- `last_rebalance_date` / `today`：`YYYY-MM-DD` 或 `date`，用于冷却期判断。
- 输出字段：

```json
{
  "as_of": "2026-12-31",
  "model": {"id": "8a", "name": "红利+美股平衡", "risk": "平衡", "conditions": []},
  "rules_version": "1.0",
  "summary": {
    "action_required": true,
    "reason": "命中规则：买入 ...",
    "buy_total": 5000.0,
    "sell_total": 0.0,
    "turnover_rate": 0.05,
    "new_cash": 5000.0,
    "cash_used": 5000.0,
    "cash_reserved": 0.0,
    "cash_left": 0.0,
    "blocked_by_valuation": ["红利"],
    "cooldown_active": false,
    "cooldown_days_remaining": 0,
    "days_since_last_rebalance": null,
    "turnover_capped": false,
    "mode": "cash"
  },
  "actions": [
    {
      "bucket": "红利", "action": "blocked", "action_label": "估值阻止",
      "current_weight": 0.4, "target_weight": 0.5, "deviation": -0.1,
      "deviation_pct_points": -10.0, "current_value": 4000.0, "target_value": 5000.0,
      "amount": 0.0, "estimated_shares": null, "estimated_fund_code": null,
      "lot_note": "...", "reason": "...", "checks": ["..."],
      "valuation": {"state": "high", "blocked_buy": true, "text": "..."}
    }
  ],
  "checks": ["bands: ...", "min_trade: ...", "valuation: ...", "turnover_cap: ...", "cooldown: ..."],
  "warnings": ["..."],
  "disclaimer": "...",
  "rules": { "...规范化后的规则快照..." },
  "meta": {"total_value": 10000.0, "...": "..."}
}
```

金额全部为两位小数（内部以整数分计算），标准再平衡满足 `buy_total == sell_total` 且与动作合计一致；
新增现金模式 `sell_total == 0`、`buy_total <= new_cash`、`cash_left = new_cash - buy_total`（含保留现金）。
空持仓/总市值 0/缺失估值/未知桶/异常输入都会返回 `warnings` 而不崩溃。

### `backtest_rebalance_rules(model_id="8a", *, rules=None, start=None, end=None, cost_rate=0.001, risk_free_rate=0.02, initial_capital=100000.0, periods_per_year=252, nav_path=None, model_library_path=None, chart_points=120) -> dict`

用 `data/fund_universe_nav_10y.csv` 真实复权净值与 `data/model_portfolios.json` 中的模型
`sub_allocation` 名义权重比较：`buy_and_hold`（买入持有）、`monthly`（月度）、`quarterly`（季度）、
`band`（带宽规则）。输出 `strategies` / `metrics` 指标表与 `benchmark` 结构：

```json
{
  "model": {"id": "8a", "name": "...", "weights": {...}, "proxy_funds": {...}},
  "window": {"start": "2016-01-04", "end": "2026-12-30", "trading_days": 2679, "years": 10.99},
  "assumptions": {"cost_rate": 0.001, "proxy_funds": {...}, "limitations": [...]},
  "strategies": {"buy_and_hold": {"cagr": ..., "max_drawdown": ..., "annualized_volatility": ...,
                 "sharpe": ..., "total_turnover": ..., "trade_count": ..., "total_cost": ...,
                 "cost_drag": ..., "ending_nav": ...}, "...": {}},
  "benchmark": {
    "dates": ["2016-01-04", "..."],
    "series": {"buy_and_hold": {"label": "买入持有", "nav": [...], "drawdown": [...]}, "...": {}},
    "metrics": {"...": {}},
    "strategy_order": ["buy_and_hold", "monthly", "quarterly", "band"]
  },
  "warnings": ["..."],
  "disclaimer": "..."
}
```

`benchmark.dates` 与各策略 `nav`/`drawdown` 等长（默认下采样至约 120 点，指标按全部交易日计算），
可直接交给集成 worker 画 SVG 净值/回撤图。

### `render_rebalance_rules_html(payload, *, standalone=True) -> str`

- `standalone=True` 返回完整 HTML 文档；`False` 返回 `<section class="rbr" id="rebalance-rules">` 片段。
- `payload` 传 `evaluate_rebalance_rules(...)` 的结果；把 `backtest_rebalance_rules(...)` 放到
  `payload["backtest"]` 即渲染回测 SVG/指标表（也可传 `{"evaluation": ..., "backtest": ...}` 包装）。
- 所有 CSS/JS/SVG 内联，无外部脚本/字体/图片 URL；CSS 变量复用 `--bg/--surface/--text/--border/--accent/--positive/--negative/--warn` 并提供 fallback。
- 包含：规则摘要 chips、当前偏离横条（当前 vs 目标 + 带宽带）、动作卡（买/卖/被估值阻止/不动 + 理由 + 可展开检查）、
  新增现金滑块/输入框浏览器端实时试算、回测净值/回撤 SVG 与指标表、折叠的「查看规则说明与免责声明」。
  浏览器端新增现金试算是对服务端同规则的近似，精确结果以服务端返回为准。

### CLI

```bash
python3 -m fund_portfolio.rebalance_rules --demo
python3 -m fund_portfolio.rebalance_rules --json
python3 -m fund_portfolio.rebalance_rules --html
python3 -m fund_portfolio.rebalance_rules --demo --model 10a --new-cash 3000 --no-backtest
```

所有模式都使用公开演示组合（`510880/513100/513500/511010/511880` + 公开净值/估值/模型数据），
不读取本机私有持仓文件。

## 2. 规则语义与参数（`data/rebalance_rules.json`）

### `bands`：带宽

- `absolute`（默认 `0.05` = 5 个百分点）：`|current_weight - target_weight| >= absolute`。
- `relative`（默认 `0.25` = 25%）：`|deviation| / target_weight >= relative`；目标权重为 0 时相对阈值无定义，只用绝对阈值。
- `mode`：`either`（默认，任一满足即触发）/ `both`（同时满足）/ `absolute` / `relative`。
- 未命中带宽 -> `hold`，检查项记录绝对/相对偏离与命中与否。

### 最小交易额与最小交易权重

- `min_trade_amount`（默认 200 元）与 `min_trade_weight`（默认 0.005 = 0.5% 组合市值）**同时满足**才执行。
- 不满足 -> `hold`，并在 `reason`/`checks` 中说明金额或权重门槛。
- 换手上限或守恒缩减后若单笔低于门槛，会剔除并重新配对（标准再平衡）或留存现金（新增现金）。

### `new_cash_policy`：新增现金（只买不卖）

- 触发条件：`new_cash > 0` 且 `enabled=true`。此时**绝不卖出**，即使有超配桶。
- `reserve_ratio`（默认 0）：从新增现金中保留的比例，不参与买入。
- 按 `总市值 + 可投现金` 计算每桶目标与正缺口 `max(0, target_after - current_value)`，
  估值阻止买入的桶不计入可买缺口。
- `allocation_method`：
  - `deficit_proportional`（默认）：按正缺口比例，复用 `rebalance.allocate_cents(...)` 做分级别最大余数分配；
  - `lowest_underweight_first`：按 `deviation` 从最负（最低配）开始依次补缺口。
- `apply_min_trade`（默认 true）：过滤低于最小额/最小权重的买入并尽量把余款再分给剩余可交易桶；
  分不出去的部分留在 `cash_left`。
- 现金不足时按比例缩减，买入合计不超过预算；`summary.cash_left = new_cash - buy_total`（含保留现金）。

### `valuation_rules`：估值分位动作

- 估值口径：`percentile` 0-1（0 极低估、1 极高估），来自 `data/valuation_snapshot.json` 真实数据或 `evaluate_valuation` 输出；
  同时兼容原始快照与评估结果；缺字段/`pending_data`/`not_applicable` 如实标注，不编造。
- 指数代码到桶映射与 `holdings.CODE_BUCKET` / `valuation.py` 一致：
  - `000015/000922/H30269/930955` -> 红利
  - `399006` -> 创业板指，`000688` -> 科创50
  - `NDX` -> 纳斯达克100，`SP500` -> 标普500
  - `518880` -> 黄金（N/A）
- 阈值：低估 `<= low_percentile`（默认 20%）；高估 `>= high_percentile`（默认 80%）；
  `respect_snapshot_state=true` 时也尊重快照自带的 `state`（例如快照展示口径 70% 已标“高估”的红利指数）。
- 高估动作（默认 `high_action="block_buy"`）：对 `block_high_buckets`（默认 A 股红利/创业板指/科创50）
  **暂停买入 / 不追高** -> 动作 `blocked` 并写入 `summary.blocked_by_valuation`；允许再平衡减仓（卖出超配）。
- 低估动作（默认 `low_action="allow_buy"`）：允许买入/条件仓；`low_percentile_boost` 可临时提高低估值条件桶目标权重
  （默认 0，不改变模型权重；启用时优先从货币桶腾出权重）。
- 美股 `纳斯达克100/标普500`：不纳入机械估值均值回归，仅风险提示（`warn_only_buckets`），
  `included_in_mean_reversion=false` / `kind="us"` 均不阻止买入；若高估只写入 `warnings`。
- 黄金/债券/货币：不适用 PE/PB 分位（`not_applicable_buckets`，N/A），不触发估值阻止。
- 估值规则禁用（`enabled=false`）时不做任何估值拦截。

### `turnover_cap`：换手上限

- 定义：`turnover_rate = (buy_total + sell_total) / 组合市值`（标准再平衡时卖出=买入，因此一次全额再平衡为 2×单边比例）。
- `max_turnover_rate`（默认 0.30）与 `max_trade_amount`（默认 null，买入+卖出合计最大金额，元），两者可同时配置取更严者。
- 超出时按比例缩减买卖两侧（保持分级别守恒），动作仍保留但 `summary.turnover_capped=true`，
  `checks`/`warnings`/`reason` 注明“受换手上限缩减”与原/缩减后金额。
- 新增现金模式下只有买入，交易额上限同样适用。

### `cooldown`：冷却期

- `days`（默认 30）：`today - last_rebalance_date < days` 时进入冷却期。
- 冷却中仅允许：极端偏离 `|deviation| >= extreme_deviation`（默认 10%）、极端估值触发（A 股低/高估状态，美股仅风险提示不算）、
  或新增现金买入（`allow_new_cash=true` 默认允许）。
- 其余动作降级为 `hold`，`summary.cooldown_active=true` 并给出剩余天数与检查项。
- 未传 `last_rebalance_date` 或日期非法 -> 不启用冷却（非法日期仅警告）；未来日期警告并忽略。

### 费用、最小交易单位与分散提示（只提示不强制）

- `fee_notes`：来自真实费率资料的提示；其中 `021550.OF` 场外联接（`data/fund_021550_profile.json`）：
  申购优惠费率约 0.10%（<100 万），管理+托管 0.20%/年；赎回持有 `<7 天 1.50%`、`>=7 天 0.00%`；
  T+1 确认，赎回到账通常 T+1~T+3 或更长。一般基金 7 天内赎回费通常较高；QDII 到账慢、可能限购/溢价。
- `lot_notes`：场外份额可小数；场内 ETF 约 100 份/手，`estimated_shares` 仅为按现有持仓最新净值估算的参考值（可能为 null）。
- `max_single_fund_weight`（默认 0.35）：单只基金当前权重超过上限仅写入 `warnings`。
- 同桶多只基金（如多只科创50/纳指 ETF）仅提示可能存在重复/重叠暴露与去重建议。

## 3. 回测口径、局限与已知偏差

1. **真实数据**：净值来自 `data/fund_universe_nav_10y.csv`；模型权重来自 `data/model_portfolios.json` 的
   `sub_allocation`（名义权重，不做历史估值择时，避免用当前估值快照产生前视偏差）。
2. **代理基金**：每桶取一只长历史真实基金（红利 510880、纳指 513100、标普500 513500、创业板 159915、
   科创50 588000、债券 511010、货币 511880、黄金 518880）。红利不用 021550.OF 冒充长历史
   （其 2024-07-19 成立，仅约 2.45 年，已明确标注）。
3. **日期对齐**：多市场交易日取并集，休市日沿用最近可得净值（前向填充，不使用未来数据）；区间取所有代理
   都有数据的交集窗口，因此含科创50的模型（如 10a）窗口会缩短（约 2020-09 起），短窗口会给出警告。
4. **交易成本**：默认单边 `cost_rate=0.001`（0.1%），对每次买入/卖出成交额分别计；成本从组合扣除；
   **不计初始建仓成本**，各策略从同一目标权重起步。`cost_drag` 为同一策略零成本与有成本年化收益之差。
5. **换手/交易次数**：单次换手 = `(buy+sell)/交易前组合市值`，总换手为各次相加；`trade_count` 为非零基金级
   买卖委托笔数（标准再平衡时每桶一笔），`rebalance_count` 为实际成交的再平衡事件次数。买入持有不计初始建仓，
   因此交易次数/换手/成本均为 0。
6. **未计细节**：申购费差异、赎回持有期惩罚（如 7 天内 1.5%）、QDII 溢价/限购、税费、场内最低佣金、
   分红税、跟踪误差等；带宽回测使用与实时规则一致的带宽/最小交易额/冷却阈值，但不做估值择时与换手率硬截断
   （带宽策略本身成交频率低，规模有限）。
7. **过拟合与短窗口**：参数是规则化示例，不是最优参数；历史回测不代表未来，也不保证收益。
8. **模型条件仓**：含条件卫星的模型（10a）按名义权重回测并明示，不代表历史估值触发时点。

## 4. 快速示例

```python
import json
from fund_portfolio.holdings import evaluate_holdings, load_nav_catalog
from fund_portfolio.rebalance_rules import (
    evaluate_rebalance_rules, backtest_rebalance_rules, render_rebalance_rules_html,
)

nav = load_nav_catalog()
txs = [
    {"date": "2024-07-19", "code": "510880", "amount": 30000},
    {"date": "2024-07-19", "code": "513100", "amount": 10000},
    {"date": "2024-07-19", "code": "513500", "amount": 10000},
    {"date": "2024-07-19", "code": "511010", "amount": 45000},
    {"date": "2024-07-19", "code": "511880", "amount": 5000},
]
evaluation = evaluate_holdings(txs, model_id="8a", nav_catalog=nav)
valuation = json.load(open("data/valuation_snapshot.json", encoding="utf-8"))
payload = evaluate_rebalance_rules(evaluation, valuation=valuation, new_cash=5000)
payload["backtest"] = backtest_rebalance_rules("8a")
html = render_rebalance_rules_html(payload, standalone=True)
```

集成说明：
- 本地仪表盘/静态 Pages 只需调用 `evaluate_rebalance_rules` 得到 JSON、`backtest_rebalance_rules` 得到 `benchmark`，
  再调用 `render_rebalance_rules_html` 嵌入；函数无全局状态、无文件写入、无网络请求。
- 触发条件仓模型评估时，`evaluation.buckets[*].target_weight` 应使用现有 `evaluate_holdings`（内部已应用
  `apply_valuation_to_model` 有效权重），引擎会沿用该口径；不要重复把条件仓从目标中删除。
