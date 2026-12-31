# 基金组合自我进化（RSI）架构说明

- 关联调研：[docs/rsi-research.md](rsi-research.md)
- 代码目录：`fund_portfolio/evolution/`
- 示例产物：`evolution_demo/`
- 示例数据区间：2022-01-04 至 **2026-12-30**（真实指数基金复权净值，共 1,210 个共同交易日；示例组合为「红利+低估创业板+美股 指数示例组合」，仅红利/海外/债券/货币；真实数据来自天天基金/东方财富，截至 2026-12-31；仅研究演示，不构成投资建议；历史业绩不代表未来）
- 投资范围：5 套纯指数模型（6a/8a/10a/10c/10d），不配置沪深300等A股宽基与主动基金；创业板/科创50 仅在估值历史分位 ≤ 阈值（默认0.30）时作为条件卫星，未触发转货币；黄金 518880 仅作为 10a/10c 各 5% 小仓位避险卫星（不加入 6a/8a/10d）。10 年周期/真实估值/前瞻 1/3/5/10 年详见 docs/forward-looking.md；前瞻估值均值回归仅适用于红利/创业板/科创50，美股 NDX/SP500 不纳入（`included_in_mean_reversion=false`）。

> 本文的 RSI 指 **Recursive Self-Improvement（递归自我进化）**，不是技术指标 RSI（相对强弱指标）。
> 本模块仅用于研究与模拟，不构成投资建议，不自动下单、不连接券商。

## 1. 设计目标与边界

1. **可审计**：所有决策、评分、规则审批、版本晋升与回滚都写入 append-only JSON/JSONL；`events.jsonl` 带 SHA-256 哈希链，可校验、可重放。
2. **无前视**：决策记录只使用 `as_of` 及以前的数据；outcomes 只使用 `as_of` 之后固定前瞻窗口的数据。
3. **证据门控 + 人工最终决策**：经验（lessons）先进入 `quarantined` 隔离区，只有通过门控并经人工 `approve` 后才能影响未来决策；`quarantined/rejected` 在结构上无法进入策略约束。
4. **可回滚**：策略基因版本快照 `versions/vN.json` 不可变；`production.json` 只保存当前指针，晋升/回滚都追加事件。
5. **可复现**：所有随机性来自显式 `--seed` 的 `random.Random`，不使用外部 API、不联网、仅 Python 3.10 标准库。
6. **保护核心代码**：进化只修改 JSON 策略基因与元基因组参数，不自动改写 Python 源码。

## 2. 模块划分

| 模块 | 职责 |
| --- | --- |
| `evolution/storage.py` | JSON 原子读写、JSONL append-only、事件哈希链 `append_event` / `verify_event_chain` / `replay_events` |
| `evolution/regime.py` | 确定性市场状态识别：组合净值 20/60 日均线趋势 + 20 日滚动波动率历史分位数 |
| `evolution/genes.py` | 策略基因 schema、基线基因、权重归一化、变异 `mutate_gene`、交叉 `crossover_gene`、差异 `diff_gene`、`meta_genome` 变异 |
| `evolution/backtest.py` | 无前视策略回测器、RSI 特征、动量/风险预算倾斜、交易成本与换手率、train/validation/holdout 切分（含 purge） |
| `evolution/gate.py` | `evaluate_gate` 证据门控、lessons 隔离区读写、人工 `approve_lesson` / `reject_lesson`、已批准 lesson 权重应用 |
| `evolution/ledger.py` | 组合快照与历史决策构造、regime 标注、前瞻 outcomes 评分、从 outcomes 归纳候选 lesson 并门控 |
| `evolution/engine.py` | `init_evolution`、遗传/进化循环 `run_evolution`、Meta-evolution、接受准则、版本晋升/候选/回滚 |
| `evolution/report.py` | 生成 Markdown 自我进化报告 `evolution_report.md` |
| `evolution/cli.py` | `python3 -m fund_portfolio evolve ...` 子命令 |

## 3. 数据流与账本结构

```text
portfolio.json + nav.csv
        │
        ▼
  evolve init ──► meta.json / inputs/ / genes.json / production.json / versions/v0.json
        │          decisions.jsonl（多轮历史决策，只用 <= as_of 数据）
        ▼
  evolve score ──► outcomes.jsonl（5/20/60 交易日前瞻评分）
        │          lessons.json（quarantined 候选 + evidence + gate 结果）
        ▼
  evolve review ──► evolve approve / reject ──► events.jsonl 追加审计事件
        │
        ▼
  evolve run ──► train 训练评估 → 选择/交叉/变异 → 每代验证/holdout 检查
        │          ├─ 通过接受准则 + --auto-promote → versions/vN.json + production.json
        │          └─ 未通过/未自动晋升 → candidate_rejected / candidate_recommended 事件
        ▼
  evolve report ──► evolution_report.md（版本历史、meta 演化、适应度曲线、lesson 证据）
```

### 3.1 文件清单（默认根目录 `evolution/`，可 `--root` 指定）

| 文件 | 写入方式 | 说明 |
| --- | --- | --- |
| `events.jsonl` | append-only | 哈希链事件流：`seq`、`timestamp`、`type`、`payload`、`prev_hash`、`hash` |
| `decisions.jsonl` | append-only | 每轮决策：`id`、`as_of`、`data_cutoff`、`data_digest`、组合快照、regime、judgment、hold/equal 基线、规则版本、approved/applied lessons |
| `outcomes.jsonl` | append-only | 每个 `(decision_id, horizon)` 的前瞻指标：actual / hold / equal_weight 的区间收益、年化波动、最大回撤、风险调整收益（夏普）与相对基线胜负 |
| `lessons.json` | 状态文件（每次变化追加事件） | 候选 lesson 的 `quarantined → approved / rejected` 状态、证据、门控结果、审批人/备注 |
| `genes.json` | 状态文件 | 当前生产基因、基线基因与 `meta_genome` 快照 |
| `production.json` | 状态文件 | 当前生产版本指针、父版本、来源、晋升时间、指标与谱系 |
| `versions/vN.json` | 不可变快照 | 每次晋升/基线版本的完整基因、变更点、train/validation/holdout 指标、来源、种子、谱系 |
| `candidates/*.json` | 候选快照 | 未开启 `--auto-promote` 时通过接受准则的候选，等待 `evolve promote` |
| `meta.json` | 静态配置 | 输入摘要、数据区间、决策间隔、前瞻窗口、成本率、无风险利率、门控配置 |
| `inputs/` | 输入副本 | 初始化时复制的组合与净值 CSV，保证离线可重放 |
| `evolution_report.md` | 报告 | `evolve report` 输出 |

## 4. 无前视与决策/评分口径

- **决策构造**：`make_decision` 首先按 `as_of` 截断所有净值（`filter_nav_data`），然后才计算当前持仓权重、组合净值、regime、目标权重和快照；记录 `data_cutoff = as_of` 与 `data_digest`（截断后数据的 SHA-256）。未来数据修改不会改变决策记录。
- **前瞻评分**：`score_decisions` 从 `as_of` 收盘起算，在 `as_of + h` 个交易日（`h ∈ {5, 20, 60}`）收盘计算三个组合的固定权重日收益：
  - `actual`：决策 `judgment.target_weights`；
  - `hold`：决策时当前权重（持有不动）；
  - `equal_weight`：各基金等权。
  少于 `h` 个未来交易日时记录 `available: false`，不参与门控。
- **风险调整收益**：统一使用夏普比率（`(年化收益 - 无风险利率) / 年化波动`，由现有 `metrics.compute_performance` 计算，短窗口采用同一几何年化口径；波动为 0 时记为 0 以保证比较可执行）。
- **防重复**：`outcomes.jsonl` 以 `(decision_id, horizon)` 幂等，重复 `score` 不追加重复记录、不改写已有行。

## 5. 市场状态（Regime）

使用组合净值（由当日可见数据与策略战略权重计算）的历史序列：

- 趋势：`MA20` 与 `MA60`（上市不足窗口时使用可用长度），要求 `MA20 > MA60×1.001` 且最新净值高于 `MA20` 判为上升；`MA20 < MA60×0.999` 且最新净值低于 `MA20` 判为下降；否则震荡；
- 波动率：20 日滚动年化波动的历史分位数（只统计截至当日的历史）；
- 标签：`bull_lowvol` / `bull_highvol` / `bear_lowvol` / `bear_highvol` / `sideways_lowvol` / `sideways_highvol`。

Regime 仅用于记录、lesson 覆盖度证据与（经批准的）regime 规则约束，不允许读取未来数据。

## 6. Lesson 证据门控与隔离区

候选 lesson 由 `generate_lessons` 从 20 日前瞻 outcomes 归纳：对“全部状态”与每个单状态分别比较实际组合相对 `equal_weight` / `hold` 的风险调整收益、平均最大回撤变化、换手成本代理，并按时间 70%/30% 做样本内/样本外确认。

默认门控 `DEFAULT_GATE_CONFIG`：

| 字段 | 默认 | 含义 |
| --- | ---: | --- |
| `min_signals` | 20 | 独立信号数（决策数）下限 |
| `min_regimes` | 2 | 覆盖的不同 regime 数下限 |
| `min_risk_adjusted_improvement` | 0.0 | 扣费后风险调整收益提升必须严格大于该阈值 |
| `require_max_drawdown_not_worse` | true | 最大回撤不得恶化 |
| `require_out_of_sample` | true | 必须有样本外确认（至少 3 个 OOS 信号，且 OOS 改善 > 0、回撤不恶化） |

- `evaluate_gate(lesson, config)` 返回 `passed`、`failures`（中文原因列表）、`checks` 与最终配置。
- 只有 `status == "approved"` 的 lesson 被 `active_lessons` 取出并应用到后续 `make_decision` 的权重（`apply_lessons_to_weights`，50% 向基准倾斜等）；`quarantined` 与 `rejected` 在数据结构与代码路径上都不会进入策略约束。
- `approve_lesson` 会再次执行门控，未通过直接拒绝并报错；审批/拒绝均追加 `lesson_approved` / `lesson_rejected` 事件。

## 7. 策略基因与回测口径

### 7.1 基因（Gene）

基线 `v0` 包含：

- `target_weights`：来自组合配置的目标权重（或等权）；
- `rebalance_threshold`：偏离阈值（默认 0.05）；
- `momentum_lookback`、`momentum_weight`：动量窗口与特征权重（默认 60，权重 0）；
- `rsi_window`、`rsi_overbought`、`rsi_oversold`、`rsi_weight`：RSI 作为**可选候选特征**，默认权重 0，不作为硬编码规则；
- `risk_budget`、`risk_aversion`：组合波动目标与风险预算倾斜强度（默认 `risk_aversion=0`，可选）；
- `meta_genome`：`mutation_scale`、`crossover_rate`、`selection_pressure`、`elitism`、`exploration_rate`。

### 7.2 回测时间与成本

- T 日收盘使用 `<= T` 的净值计算目标权重（动量/RSI/风险预算均只看历史），若偏离达到 `rebalance_threshold` 则在 T 日收盘调仓；**T+1 交易日按新权重获取收益**。
- 未调仓时持仓权重随净值涨跌自然漂移；基准为静态战略权重 + 每 20 个交易日定期再平衡，同等成本。
- 单边成本率默认 `0.001`（0.1%），交易成本 = `Σ|Δw| × cost_rate`，从 T 日收盘净值扣除；换手率 = `0.5 × Σ|Δw|`（日累计后按年化展示）。
- 指标复用 `metrics.compute_performance`：区间收益、几何年化收益、年化波动（样本标准差 × √年化因子）、最大回撤、夏普。

### 7.3 数据切分

`make_splits` 默认按 50%/25%/25% 时间顺序切分 train / validation / holdout，并在相邻区间之间剔除 `purge=5` 个交易日；训练、验证、留出指标严格只在各自区间计算，信号可用区间之前的历史做预热，不使用区间之后的任何数据。

## 8. 进化算法与 Meta-evolution

每代流程：

1. 初始种群 = 当前生产基因 + `population-1` 个随机变异个体；
2. 每个个体只在 **train** 区间回测，得到 fitness = 训练集风险调整收益（夏普）；
3. 精英保留：当代最优个体的 `meta_genome.elitism` 比例直接进入下一代；
4. 其余子代：按 `meta_genome.selection_pressure` 决定锦标赛规模选择父母，按 `crossover_rate` 决定是否交叉，再执行 `mutate_gene`；按 `exploration_rate` 注入基于基线/最优的探索个体；
5. **Meta-evolution**：`meta_genome` 存在每个基因中，随交叉/变异改变，并被适应度选择保留；当代最优个体的 `meta_genome` 控制下一代的变异幅度、交叉率、锦标赛强度、精英比例与探索比例，从而让“进化机制本身”也被进化；
6. 每代记录 `generation_completed` 事件（最优/平均 fitness、最优训练指标、最优 `meta_genome`、平均 `meta_genome`、谱系、晋升动作）。

**候选接受准则**（`check_acceptance`）：

- 验证集风险调整收益严格大于当前生产版本；
- 验证集最大回撤不恶化；
- 留出集风险调整收益不恶化、最大回撤不恶化。

`evolve run` 默认**不自动晋升**，只把通过准则的候选写入 `candidates/` 并给出 `candidate_recommended` 建议；显式 `--auto-promote` 才会写入 `versions/vN.json` 并更新 `production.json`。未通过则保留原生产版本并记录 `candidate_rejected` 与原因。`evolve promote <version|candidate>` 可人工晋升，`evolve rollback <version>` 可回到历史版本并记录 `version_rolled_back`。

## 9. 与调研项目的对应关系

| 调研项目 | 借鉴机制 | 本项目落地 |
| --- | --- | --- |
| [jiayx01/evostock-lab](https://github.com/jiayx01/evostock-lab) | 决策账本、三基线、固定窗口打分、教训隔离区、证据门控、fail-closed | `decisions.jsonl` / `outcomes.jsonl`（5/20/60 日，actual/hold/equal）、`lessons.json` 隔离区与 `evaluate_gate`（≥20 信号、≥2 regime、扣费后提升、回撤不恶化、OOS 确认）、未批准不可生效 |
| [chrisworsey55/atlas-gic](https://github.com/chrisworsey55/atlas-gic) | 夏普作为目标函数、改善才 commit 否则 revert、显式版本历史 | 训练 fitness=夏普；验证/holdout 接受准则；`versions/vN.json` 不可变快照、`production.json` 指针、`promote` / `rollback` 与审计事件 |
| [EvoMap/evolver](https://github.com/EvoMap/evolver) | Gene / Event 资产化、结构化变异与审计、受保护源码 | `genes.json`、`production.json`、`events.jsonl` 哈希链；只进化 JSON 基因参数，不改 Python 源码 |
| [ARSI-LAB/ARSI](https://github.com/ARSI-LAB/ARSI) | Application/Policy/Evaluator/Selector 分层、可编辑边界、Memory/Reflection、每个候选独立评估 | 基因/回测/门控/进化引擎分层；`meta_genome` 作为机制层可编辑边界；lessons 作为受治理 Memory；固定种子、本地确定性评估 |
| [algorithmicsuperintelligence/openevolve](https://github.com/algorithmicsuperintelligence/openevolve) / [tarsyang/quantevolve](https://github.com/tarsyang/quantevolve) | 种群、选择、变异、谱系与评估闭环 | `run_evolution` 锦标赛选择 + 精英保留 + 交叉/变异 + 谱系记录 + 训练/验证/留出切分 |
| [rsi-gear/gear](https://github.com/rsi-gear/gear) | 先定义可度量的成功标准，再用反馈优化 | 明确接受准则、门控阈值、可验证报告与测试 |

## 10. 局限与声明

- 示例数据为真实指数基金复权净值（截至 2026-12-30，sample_nav 约 5 年 1,210 个共同交易日，指数基金池约 5 年），但样本资产数量与历史长度仍有限；进化结果容易过拟合，报告如实展示。当前真实数据演示中 10 条 lesson 候选中 `lesson_equal_weight_all` 通过门控并经人工批准，其余 9 条保持 quarantined；20 代进化中 0 个候选被晋升（生产版本保持 v0）、20 个被拒绝；v0 训练夏普 1.0896、验证集夏普 0.6452、留出集夏普 0.3968，训练 fitness 从 1.0954 提升至 1.9043，但候选未同时通过验证/回撤/留出集门槛。这些真实结果原样保留，未为好看调参。
- Meta-evolution 在 20 代 × 30 个体的小规模演示中通常只发生温和变化，并不保证单调改进。
- 真实数据来自天天基金/东方财富（截至 2026-12-31）；本模块仅用于研究、模拟和审计演示，不构成投资建议，不自动下单，不连接券商或外部行情 API。

## 11. Web 自我进化可视化面板（`/api/evolution`）

- **本地查看**：运行 `python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv` 后访问 <http://127.0.0.1:8765/#evolution-section>；仪表盘「自我进化（RSI）｜机制与证据」区块展示概览、20 代适应度 SVG 曲线、版本演进表（本次保持 v0，无晋升）、Meta-evolution 参数表、lessons 证据门控、被拒候选与复现命令。
- **静态页入口**：<https://dapenggg.github.io/fund-investment/dashboard.html#evolution-section>。`scripts/build_pages.py` 会把 `evolution_demo/` 的必要数据内联为 `window.__EVOLUTION_DATA__`，不依赖后端 API；静态模式下直接使用内联数据渲染。
- **API**：`GET /api/evolution` 默认读取 `evolution_demo/`，支持 `?root=PATH` 指定其他进化根目录；返回 `overview`（生产版本/父版本/晋升时间/变更摘要、事件数、重新计算的哈希链校验、决策/outcomes/lessons/被拒候选计数、数据区间与来源声明）、`run`（seed/generations/population/auto_promote/数据切分/cost_rate）、`generations`（逐代 `best_fitness`、`mean_fitness`、`best_gene.meta_genome`）、`versions`（当前 v0 的 train/validation/holdout 夏普、回撤等；无晋升版本）、`rejected_candidates`、`lessons`（approved/quarantined 与门控 failures）、`meta_evolution`、`commands` 与 `links`。数据全部来自 `evolution_demo/` 真实产物，不编造；哈希链通过 `verify_event_chain` 重新计算校验。
- **如实展示**：面板明确说明本次真实数据运行没有候选被晋升，生产版本保持 v0（验证集夏普 0.6452、留出集夏普 0.3968），20 代训练 fitness 从 1.0954 提升至 1.9043 但候选未通过验证/回撤/留出集门槛；并标注「回测/模拟推演，不代表未来收益，不构成投资建议」。
