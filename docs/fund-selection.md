# 基金池与选基方法论

> 本模块仅使用 Python 3.10 标准库、离线运行。`data/fund_metadata.csv` 与 `data/fund_universe_nav.csv` 为**确定性合成示例数据（非真实基金、非真实净值）**，仅用于演示与测试筛选流程，不构成投资建议或基金推荐。

## 1. 总体原则：先资产配置，后选基

1. **先定资产配置**：用 [模型组合推荐](../data/model_portfolios.json) 确定股票型/混合型/债券型/货币型的类别权重（目标年化 6%/8%/10%），不在类别层面拍脑袋选单只基金。
2. **再在同类基金中筛选**：同一类别内比较相对排名、风险指标、稳定性、费率、经理年限、规模与跟踪误差，避免拿债券基金和股票基金直接比收益。
3. **最后在组合层去重**：即使单只基金指标优秀，若同类内与已选基金高度相关（默认 >0.85），也保留综合得分更高者，降低伪分散。
4. **可审计、可配置**：所有规则阈值集中在 `data/screening_config.json`，输出每个候选的指标、得分、通过/被拒原因，可复现、可回放。

## 2. 数据字段说明

### 2.1 `data/fund_metadata.csv`（25 只合成基金）

| 字段 | 说明 |
| --- | --- |
| `fund_code` | 基金代码（唯一） |
| `name` | 基金名称（合成示例） |
| `category` | 仅限 `股票型` / `混合型` / `债券型` / `货币型` |
| `sub_type` | 子类型，如 宽基指数、行业主题、主动权益、平衡混合、偏债混合、灵活配置、纯债、中短债、二级债、货币 |
| `is_index` | 是否指数基金（`true`/`false`） |
| `tracking_index` | 跟踪指数（指数基金使用，可空） |
| `inception_date` | 成立日期 `YYYY-MM-DD` |
| `scale_billion` | 基金规模（亿元） |
| `fee_rate_pct` | 费率（%/年） |
| `manager_name` | 基金经理（合成） |
| `manager_tenure_years` | 基金经理管理本基金年限 |
| `manager_fund_count` | 基金经理当前在管基金数 |
| `company` | 基金公司（合成） |
| `tracking_error_pct` | 跟踪误差（%，指数基金使用） |
| `institutional_holding_pct` | 机构持有比例（%） |
| `turnover_pct` | 换手率（%） |
| `premium_discount_pct` | 可选列：折溢价（%），若 CSV 存在该列则参与指数基金约束 |

货币基金部分字段（`tracking_index`、`tracking_error_pct`、`institutional_holding_pct`、`turnover_pct`）可为空。`data/fund_universe_nav.csv` 列为 `date,fund_code,nav`，约 5 年日频（2021-01-04 至 2025-12-31，共 31,947 行，文件约 812KB）；不同类别走势分化，股票型/混合型波动较大，债券型平稳，货币型近似单调递增；其中 `900103` 成立较晚（2023-06-01），用于演示缺失长窗口数据时优雅跳过。

数据生成脚本：`scripts/generate_fund_universe.py`（固定随机种子 `20261231`，重复运行结果一致）。数据故意包含会被淘汰的样本：规模过小/过大、成立不足 3 年、经理任职年限短或在管基金过多、跟踪误差过大、费率过高、机构持有比例过高、最大回撤过大、4433 排名靠后等。

## 3. 筛选引擎工作流

```text
基金元数据 + 净值 CSV
        │
        ▼
计算指标：近 3m/6m/1y/2y/3y/5y/YTD 收益、年化收益/波动、最大回撤、夏普、Calmar、稳定性、相关系数矩阵
        │
        ▼
① 硬性门槛（全部基金/指数/主动权益/混合/债券/货币，按类别）
        │  通过硬门槛的同类别候选成为相对排名池
        ▼
② 4433 排名（或 4433 严选 / all 仅硬门槛）
        │
        ▼
③ 综合打分（确定性百分位加权，0-100；债券子类型偏好加分）
        │
        ▼
④ 组合层相关性去重（同类别 > 阈值保留高分者）
        │
        ▼
通过基金（按类别 Top N）+ 被拒基金及原因 + 指标 + 配置 → fund_pool.json
```

### 3.1 硬性门槛（默认值，可在 `data/screening_config.json` 修改）

| 范围 | 默认规则 | 说明 |
| --- | --- | --- |
| 全部基金 | 成立满 3 年；历史净值 ≥ 750 个交易日；无净值数据直接拒绝 | `min_inception_years=3.0`、`min_history_days=750` |
| 规模 | 一般 2–50 亿；货币型 20–500 亿 | 规模缺失也会被拒 |
| 指数基金 | 跟踪误差 ≤ 2%；费率 ≤ 0.8%；折溢价（字段存在时）绝对值 ≤ 0.5%；缺少跟踪误差拒绝 | `index.*` / `fees_max_pct.指数基金` |
| 主动权益/混合（非指数股票型 + 混合型） | 经理本基金任职 ≥ 5 年；在管基金数 ≤ 10；最大回撤不差于同类中位数或阈值（股票 45%、混合 30%）；夏普不差于同类中位数或阈值（-0.2） | 两个指标均满足 “优于中位数 或 优于绝对阈值” 之一即可 |
| 债券型 | 优先纯债/中短债；最大回撤 ≤ 8%；机构持有比例 ≤ 80%；费率 ≤ 0.8% | `preferred_sub_types`、`require_preferred_sub_type`、`preferred_sub_type_bonus` 可配置 |
| 货币型 | 规模 ≥ 20 亿；费率 ≤ 0.5%；最大回撤 ≤ 1%；历史净值充足 | 流动性与规模以规模阈值代理 |

### 3.2 4433 法则与 4433 严选

- **相对排名池**：先通过硬性门槛的同类别基金（若某只基金已被硬门槛拒绝，不再参与相对排名）。
- **4433 法则**（默认 `--rule 4433`）：
  - `1y`、`2y`、`3y`、`5y`、`ytd` 收益在同类排名前 **1/4**；
  - `6m`、`3m` 收益在同类排名前 **1/3**。
  - 名次定义：1-based，`rank = 1 + 同窗口收益严格更高者数量`；分位截止名次 `cutoff = max(1, ceil(peer_count × fraction))`（如 8 只基金前 1/4 取前 2 名，前 1/3 取前 3 名）。
  - **缺窗口数据**：例如成立 3–5 年的基金缺少 `5y` 收益时，跳过该窗口并在 `ranking_notes` 中注明 “缺少 5y 收益数据，已跳过该窗口排名”，不崩溃；若所有窗口都缺失才拒绝。
- **4433 严选**（默认 `--rule 4433_strict`）：在 4433 基础上额外要求经理任职年限 ≥ 5 年、规模在 2–50 亿（`ranking.strict.*` 可配置）。
- **all**：仅执行硬性门槛，不做 4433 排名（用于构建宽口径候选池与调试）。

### 3.3 综合打分（确定性，可配置权重）

默认权重见 `data/screening_config.json` 的 `score_weights`：

| 成分 | 权重 | 方向 |
| --- | ---: | --- |
| `sharpe`（夏普） | 0.25 | 越高越好 |
| `calmar`（Calmar） | 0.15 | 越高越好 |
| `return_1y`（近 1 年收益） | 0.15 | 越高越好 |
| `max_drawdown`（最大回撤） | 0.15 | 越低越好 |
| `stability`（日收益为正比例） | 0.10 | 越高越好 |
| `fee_rate_pct`（费率） | 0.05 | 越低越好 |
| `manager_tenure_years` | 0.05 | 越高越好 |
| `scale_billion` | 0.05 | 越高越好（受硬上限约束） |
| `tracking_error_pct` | 0.05 | 越低越好（仅指数基金有值时参与） |

每个成分在同类别候选内转换为 0–100 百分位得分（并列取中位），缺失成分跳过并对剩余权重归一化；债券型若属于 `preferred_sub_types` 加 `preferred_sub_type_bonus`（默认 4 分）；最终得分限制在 0–100 并保留 2 位小数。相同输入与配置下得分完全确定可复现。

### 3.4 组合层约束与去重

- 计算基金间日收益率相关系数矩阵（默认近 252 个共同交易日，输出 `correlation.codes` / `matrix`）。
- 同类别内按综合得分从高到低依次入选；若与已选基金相关系数 `> 0.85`（`correlation.threshold` 可配置，严格大于），则去重淘汰并记录原因与提示，保留得分更高者。可通过 `correlation.enabled=false` 关闭。

### 3.5 复核与淘汰规则

建议定期（如每季度）重新运行 `screen` 复核：规模跌出区间、经理变更/任职变短、跟踪误差扩大、回撤或机构持有比例恶化、相关性上升都会使原通过基金进入被拒列表；`fund_pool.json` 记录当次规则、配置与日期，便于审计与回滚。

## 4. 与 RSI 证据门控的关系

- 当前选基规则集中在 `data/screening_config.json`，通过 `load_screening_config` / `resolve_config` 读取，**暂不与 `fund_portfolio/evolution/` 硬耦合**，但配置结构可直接作为未来 RSI 候选基因参数的一部分（例如阈值、权重、sub_type 偏好）。
- 方法论上同样遵循 RSI 的“先证据、后生效”思路：输出保留每个候选的原始指标与拒绝原因，不自动交易；若未来把筛选阈值纳入进化，可复用 lesson 隔离区、门控与 `holdout` 验证，避免在全样本上过拟合。
- 当前选基结果是“规则筛选 + 确定性打分 + 去重”，不是收益保证；与进化引擎的决策账本、证据门控和版本回滚可以组合成“配置 → 选基 → 组合分析 → 再平衡 → 决策复盘”的闭环。

## 5. CLI 用法

```bash
# 默认 4433 法则，每类展示 Top 5，并输出被拒基金及原因
python3 -m fund_portfolio screen \
  --nav data/fund_universe_nav.csv \
  --meta data/fund_metadata.csv \
  --rule 4433_strict --top 5 --show-rejected

# 只看股票型，输出 JSON
python3 -m fund_portfolio screen \
  --nav data/fund_universe_nav.csv \
  --meta data/fund_metadata.csv \
  --category 股票型 --rule 4433_strict --json

# 导出基金池，并按基金池生成模型组合（类别内按得分加权，单一基金 ≤35%）
python3 -m fund_portfolio screen \
  --nav data/fund_universe_nav.csv --meta data/fund_metadata.csv \
  --rule 4433_strict --out data/fund_pool.json
python3 -m fund_portfolio models --export 6a --pool data/fund_pool.json --out data/models/6a_pool.json

# 用现有命令分析基金池生成的组合（注意使用对应基金池 NAV）
python3 -m fund_portfolio analyze --portfolio data/models/6a_pool.json --nav data/fund_universe_nav.csv
```

示例筛选结果（`--rule 4433_strict`，合成数据）：

| 类别 | 通过示例 | 被拒示例与原因 |
| --- | --- | --- |
| 股票型 | 510300 示例沪深300ETF联接A、900102 示例消费行业股票A | 512100 跟踪误差 2.80% > 2%；900101 经理任职 3.2 年 / 在管 12 只；900103 成立不足 3 年 |
| 混合型 | 600001 示例平衡混合A | 600003 规模 60 亿 > 50 亿；600004 经理任职 2.5 年 |
| 债券型 | 700001 示例纯债债券A、700002 示例中短债债券A | 700003 机构持有 85% > 80%；700004 费率 1.2% 与回撤超阈值；700005 规模 1.2 亿 |
| 货币型 | 800001 示例现金宝货币A | 800003 规模 8 亿 < 20 亿；800004 费率 0.90% > 0.5% |

## 6. Web 用法

- `GET /api/screen?category=股票型&rule=4433_strict`：返回筛选结果（按类别分组的 `selected` / `rejected`、指标、原因、得分、相关性矩阵、配置与免责声明）；参数非法返回 400 JSON。
- 仪表盘新增「选基 / 基金池」区块：可按类别（股票型/混合型/债券型/货币型）与规则（4433 法则 / 4433 严选 / 仅硬门槛）筛选；通过基金以表格展示评分、近 1 年收益、最大回撤、夏普、Calmar、规模、经理年限、跟踪误差、通过原因；被拒基金放在可展开列表里展示原因；移动端可横向滚动。
- 模型组合区增加「使用基金池优选」开关：勾选后点击「载入此组合」会调用 `GET /api/models/export?id=6a&pool=1&format=dashboard`，从默认基金池各类别通过基金中按得分加权（单一基金 ≤35%）生成组合并载入分析/再平衡面板；基金池或 NAV 数据缺失时接口返回清晰 JSON 错误，不白屏。

## 7. 免责声明

`data/fund_metadata.csv`、`data/fund_universe_nav.csv` 与所有筛选结果均为**合成示例数据**，仅用于演示筛选方法、软件功能与测试，不代表真实基金、真实业绩或投资建议。基金投资有风险，任何实际投资决策应基于真实数据与独立判断。
