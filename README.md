# fund-investment · 基金组合研究

个人用的指数基金组合研究与纪律工具：离线可用、纯 Python 3 标准库，公开页面只读。**不构成投资建议。**

## 线上入口

- 首页：<https://dapenggg.github.io/fund-investment/>
- 静态仪表盘：<https://dapenggg.github.io/fund-investment/dashboard.html>
- 前瞻预测：<https://dapenggg.github.io/fund-investment/forecast.html>

公开 Pages 不包含个人持仓，所有交互都在当前浏览器里完成。

## 本地启动

在仓库根目录运行：

```bash
python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765
```

打开 <http://localhost:8765/>。首次体验用仓库自带的 `data/sample_portfolio.json` 与 `data/sample_nav.csv`；要跟踪真实持仓，可在页面录入或导入，结果写入本机私有文件。

静态 Pages 不需要后端，所有交互在当前浏览器完成；本机服务额外支持私有持仓读取、对账单导入和刷新任务状态。

## 3 步怎么用

1. **选模型**：在总览看 5 套纯指数模型，按用钱年限和可接受回撤选一套。
2. **录入我的持仓**：在「持仓」Tab 手动录入，或用「对账单导入」从支付宝、天天基金或通用 CSV 导入。
3. **看建议**：看「每周该不该动」复盘、再平衡规则动作和持仓穿透，按纪律手动执行。

所有建议只是纪律提示，买卖由你在券商或基金平台手动完成。

## 核心功能

公开页面只读展示以下内容；写入类操作只在本机模式或当前浏览器本地生效。

| 能力 | 解决什么 | 在哪里用 |
| --- | --- | --- |
| 5 套模型与前瞻预测 | 按资金期限选配置档位，看 1/3/5/10 年情景与概率 | 总览、前瞻预测页 |
| 我的持仓 | 成本、市值、盈亏，当前权重对比目标权重与买卖建议 | 持仓 |
| 对账单导入与穿透 | 从支付宝、天天基金、通用 CSV 导入，核对重叠度与集中度 | 持仓、导入与穿透 |
| 再平衡规则 | 按带宽、最小交易、换手、冷却和估值规则给动作卡与历史回测 | 再平衡 |
| 指数估值与分红 | 真实 PE/PB、历史分位、高估低估提示与分红信息 | 估值与分红 |
| 数据质量中心 | 检查数据集的结构、新鲜度、来源与跨源一致性 | 数据质量 |
| 每周复盘与定时刷新 | 给出本周「该不该动」结论、数据健康提示与刷新任务状态 | 每周复盘、刷新任务 |

## 5 套模型怎么选

| 模型 | 目标年化 | 风险 | 主要资产构成 | 适合谁 / 持有期 |
| --- | --- | --- | --- | --- |
| 6a 稳健红利固收+ | 6% | 稳健 | 红利 30% / 债券 60% / 货币 10% | 追求低波动、1-3 年要用的钱 |
| 8a 红利+美股平衡 | 8% | 平衡 | 红利 25% / 美股 20% / 债券 45% / 货币 10% | 能接受小幅波动、1-3 年 |
| 10a 红利+低估成长+美股 | 10% | 进取 | 红利 25% / 美股 35% / 条件成长 ≤15%（创业板 ≤10%、科创 50 ≤5%，仅低估）/ 债券 15% / 黄金 5% / 货币 5%+未触发转入 | 能承受 20% 级回撤、3-5 年 |
| 10c 美股红利·压舱石 | 10% | 进取 | 美股 55%（纳指 25% + 标普 30%）/ 红利 25% / 债券 10% / 黄金 5% / 货币 5% | 偏好海外资产、3-5 年 |
| 10d 纯三指数进取 | 10% | 进取 | 纳指 30% / 标普 500 40% / 红利 30% | 能承受 30%+ 回撤、5 年以上 |

模型名中的目标年化只是档位与命名，不是收益保证；当前估值下 10 年预期中位约为 3.5% 到 5.0%，详情见前瞻预测页。红利默认标的为场外联接 021550.OF（跟踪 930955.CSI），创业板与科创 50 仅在低估时作为条件卫星配置，未触发部分转入货币指数。

选法参考：

- 1-3 年内要用的钱：优先 6a 或 8a，债券与货币占比高，波动较小。
- 3-5 年闲钱：考虑 10a 或 10c，接受成长与海外资产的波动。
- 5 年以上且能承受 30% 以上回撤：再看 10d，纯权益不配债券和货币。

## 常用命令

| 命令 | 作用 |
| --- | --- |
| `python3 -m fund_portfolio serve --portfolio data/sample_portfolio.json --nav data/sample_nav.csv --host 127.0.0.1 --port 8765` | 启动本机仪表盘 |
| `python3 -m unittest discover -s tests -q` | 运行全量离线测试 |
| `python3 scripts/run_refresh_jobs.py --list` | 查看刷新任务清单 |
| `python3 scripts/run_refresh_jobs.py --group quick --json` | 运行快速刷新任务 |
| `python3 -m fund_portfolio.data_quality --write` | 生成数据质量报告 |
| `python3 scripts/build_pages.py --out site_dist` | 构建静态页面到 `site_dist/` |

## 隐私与数据存放

| 数据 | 存在哪 | 是否进入公开仓库 / Pages |
| --- | --- | --- |
| 我的持仓 | 本机 `~/.local/share/fund-investment/holdings.json` 或浏览器 `localStorage` | 否 |
| 对账单 | 仅内存或当前浏览器，不保存原文 | 否 |
| 刷新日志、状态、每周复盘 | 本机私有目录（可用 `FUND_INVESTMENT_STATE_DIR` 覆盖） | 否 |
| 模型、估值、质量快照 | 仓库 `data/` 与构建产物 | 是（公开数据） |

- 系统不自动下单、不接入券商、不自动 `git push`，所有交易需自行确认。
- API 密钥只从本机环境变量读取，不写入仓库或页面；静态 Pages 只写当前浏览器 `localStorage`。

## 目录速览

- `fund_portfolio/`：核心代码（模型、持仓、规则、质量、复盘、穿透、Web 与静态页）
- `data/`：公开数据快照与分析报告
- `docs/`：详细口径、规则与调研文档
- `scripts/`：数据抓取、刷新任务与 Pages 构建
- `tests/`：离线测试套件
- `evolution_demo/`：自我进化（RSI）演示产物

## 文档索引

- 数据来源与口径：[docs/data-sources.md](docs/data-sources.md)
- 前瞻预测与 10 年周期：[docs/forward-looking.md](docs/forward-looking.md)
- 基金池与选基：[docs/fund-selection.md](docs/fund-selection.md)
- 再平衡规则：[docs/rebalance-rules.md](docs/rebalance-rules.md)
- 数据质量中心：[docs/data-quality.md](docs/data-quality.md)
- 定期刷新与每周复盘：[docs/refresh-jobs.md](docs/refresh-jobs.md)
- 对账单导入与持仓穿透：[docs/import-lookthrough.md](docs/import-lookthrough.md)
- 竞品调研：[docs/research.md](docs/research.md)
- RSI 调研与架构：[docs/rsi-research.md](docs/rsi-research.md)、[docs/rsi-architecture.md](docs/rsi-architecture.md)

## 免责声明

数据来自天天基金、东方财富、蛋卷基金、同花顺等公开渠道，尽力核对但可能存在滞后、口径差异或抓取失败；历史业绩与回测不代表未来，所有内容仅用于研究学习，不构成投资建议。

> 数据备注：红利默认标的为场外联接 021550.OF（博时中证红利低波动100ETF联接A / 博时红利低波100 A，2024-07-19 成立，跟踪 930955，与 H30269 不是同一指数；规模 29.78 亿元、综合费率 0.20%、分红 8 次共 0.1068 元/份、近 1 年 +6.69%、最大回撤 11.83%；场外 T+1，赎回 <7 天 1.50%/≥7 天 0.00%，截图 0.30%/0.05% 口径未核实；估值 pending_data）。
