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

打开 <http://localhost:8765/>。本机模式可以只读你的私有持仓，也可以保存录入/导入的持仓到本机私有文件。

## 3 步怎么用

1. **选模型**：在总览看 5 套纯指数模型，按用钱年限和可接受回撤选一套。
2. **录入我的持仓**：在「持仓」Tab 手动录入，或用「对账单导入」从支付宝/天天基金/通用 CSV 导入。
3. **看建议**：看「每周该不该动」复盘、再平衡规则动作和持仓穿透，按纪律手动执行。

## 核心功能

- **5 套模型与前瞻预测**：6a/8a/10a/10c/10d，1/3/5/10 年情景与概率，目标档位不是承诺。
- **我的持仓**：成本/市值/盈亏、当前 vs 目标权重、买入/卖出/不动建议；支持对账单导入与持仓穿透/重叠度。
- **再平衡规则引擎**：可配置带宽/最小交易/换手/冷却/估值规则，给出动作卡、偏离条和真实历史回测。
- **指数估值与分红**：真实 PE/PB/历史分位、高估/低估提示和新浪财经行情链接。
- **数据质量中心**：24 个数据集的结构/新鲜度/来源/跨源校验，告警可折叠。
- **每周复盘与定时刷新**：本周「该不该动」结论、数据健康提示和刷新任务编排。

## 隐私与边界

- 个人持仓只保存在本机私有文件（默认 `~/.local/share/fund-investment/holdings.json`，仅本机 127.0.0.1 可读写）或当前浏览器 `localStorage`，不会进入公开仓库或 GitHub Pages。
- 对账单只在内存/当前浏览器解析，不上传、不保存原文；静态 Pages 只写当前浏览器 `localStorage`。
- 定期刷新日志/状态/每周复盘都在本机私有目录；API 密钥只从本机环境变量读取，不写入仓库或页面。
- 系统不自动下单、不接入券商、不自动 `git push`；所有交易需自行确认。

## 常用命令

```bash
# 本地仪表盘（见上方启动命令）
python3 -m unittest discover -s tests -q
python3 scripts/run_refresh_jobs.py --group quick --json
python3 -m fund_portfolio.data_quality --write
python3 scripts/build_pages.py --out site_dist
```

## 目录速览

- `fund_portfolio/`：核心代码（模型、持仓、规则、质量、复盘、穿透、Web/静态页）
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

数据来自天天基金/东方财富、蛋卷基金、同花顺等公开渠道，尽力核对但可能存在滞后、口径差异或抓取失败；历史业绩与回测不代表未来，所有内容仅用于研究学习，不构成投资建议。

> 数据备注：红利默认标的为场外联接 021550.OF（博时中证红利低波动100ETF联接A / 博时红利低波100 A，2024-07-19 成立，跟踪 930955，与 H30269 不是同一指数；规模 29.78 亿元、综合费率 0.20%、分红 8 次共 0.1068 元/份、近 1 年 +6.69%、最大回撤 11.83%；场外 T+1，赎回 <7 天 1.50%/≥7 天 0.00%，截图 0.30%/0.05% 口径未核实；估值 pending_data）。
