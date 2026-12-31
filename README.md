# fund-investment · 基金组合研究

面向个人投资者的**基金组合构建与分析工具**：定义组合 → 穿透持仓与行业 → 计算收益与风险指标 → 输出再平衡建议与投研报告。

> 定位：轻量、本地优先、零外部服务依赖（Python 标准库即可运行），数据和计算逻辑可审计。

## 调研

动手前先调研了 GitHub 上同类优秀项目，详见 [docs/research.md](docs/research.md)。核心结论：

| 参考项目 | Stars | 借鉴点 |
| --- | ---: | --- |
| [axiaoxin-com/investool](https://github.com/axiaoxin-com/investool) | 2.3k | 4433 基金筛选法、基金持仓相似度 |
| [UFund-Me/Qbot](https://github.com/UFund-Me/Qbot) | 18.9k | 量化研究平台模块划分、回测流程 |
| [MrDujing/FundCombination](https://github.com/MrDujing/FundCombination) | 59 | 组合持仓穿透、行业分布与基金特征分析 |
| [tuzaizi8/asset-allocation-management](https://github.com/tuzaizi8/asset-allocation-management) | 22 | 收益/风险指标口径、对账单导入 |
| [doongz/ChickenFarm](https://github.com/doongz/ChickenFarm) | 47 | 买卖记录、定投回测 |
| [abhimanyu003/basket-lab](https://github.com/abhimanyu003/basket-lab) | 5 | 组合再平衡回测 |
| [wiseodd/two-funds-rebalancer](https://github.com/wiseodd/two-funds-rebalancer) | 2 | 给定现金的再平衡分配算法 |
| [PyPortfolio/PyPortfolioOpt](https://github.com/PyPortfolio/PyPortfolioOpt) | 6.3k | 经典组合优化（有效前沿、风险平价） |
| [ranaroussi/quantstats](https://github.com/ranaroussi/quantstats) | 8.2k | 组合绩效指标定义 |
| [j-tide/fund-pulse](https://github.com/j-tide/fund-pulse) | 11 | 本地优先、简洁的持仓管理体验 |

## 项目规划（MVP）

- `fund_portfolio/` — 纯 Python 标准库实现的组合分析核心库
  - 组合配置与校验（基金代码、目标权重、金额）
  - 配置分布 / 类别分布
  - 区间收益、年化收益、年化波动、最大回撤、夏普比率
  - 基金相关性矩阵、持仓重叠度提示
  - 再平衡建议（含新增现金分配）
- `cli.py` / `python -m fund_portfolio` — 命令行入口
- `data/` — 示例组合配置与样本净值数据
- `tests/` — 单元测试
- `docs/` — 调研报告与设计说明

## 状态

MVP 开发中，接口与用法待实现后补充。
