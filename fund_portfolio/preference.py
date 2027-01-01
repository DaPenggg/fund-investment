"""用户偏好范围与真实数据结论（供页面/文档复用）。"""

from __future__ import annotations

PREFERENCE_NOTE = (
    "用户偏好范围：A股仅认可红利指数与「低估时的创业板/科创50」，不配置沪深300/中证500/"
    "中证1000/中证A500/上证50等A股宽基；红利/红利低波以默认红利指数基金为主，"
    "原场内 510880/512890/515080 保留为备选/对比；"
    "美股只认可纳斯达克100与标普500；防守仓位保留"
    "债券指数与货币指数；黄金（518880）仅作为 10a/10c 各 5% 的小仓位避险卫星（不加入 6a/8a/10d，不重仓、不追高）；"
    "不配置主动基金。"
)
CONDITIONAL_NOTE = (
    "创业板指（399006）与科创50（000688）仅在历史估值分位 ≤ 阈值（默认 0.30）时配置，"
    "未触发/数据未知/高估时目标权重为 0 并转入货币指数；两者相关性约 0.85，只做小仓位卫星。"
)
REAL_DATA_NOTE = (
    "以下为真实复权净值统计（2021-12 ~ 2026-12 短窗口，上游数据口径；不同起止日/复权口径会略有差异）；"
    "另有 10 年周期视角（2016-01~2026-12 真实数据）用于对照短窗口偏差。"
    "历史业绩不代表未来，仅研究演示，不构成投资建议。"
)
REAL_DATA_CONCLUSION = (
    "数据结论：科创板/创业板是「高波动、高回撤、长期从高点买入可能亏钱」的高 Beta 资产，"
    "只能作为严格低估才买的小仓位卫星，不能与红利/美股同等长期重仓；红利+美股（+债券/货币压舱石）"
    "是数据支持的核心。创业板与科创50相关性约 0.85，高度同步，不互为分散。"
    "红利指数当前整体高估（上证红利 000015 84.3%、中证红利 000922 76.2%、红利低波 H30269 72.7%，截至 2026-12-31）；"
    "10 年预测已计入估值均值回归拖累，新增资金宜分批/定投、避免追高。"
    "美股纳斯达克100（NDX）/标普500（SP500）不纳入机械估值均值回归（included_in_mean_reversion=false），"
    "PE/分位仅作信息展示与风险提示；"
    "黄金 2022–2026 真实年化约 +15.0%、波动 18.5%、最大回撤 39.4%、2026 约 -21.7%，仅作 10a/10c 5% 小仓位避险卫星。"
)
REAL_DATA_ROWS: list[dict[str, str]] = [
    {
        "asset": "科创50（588000/588080/588090）",
        "annualized_return": "约 -2.9% ~ -3.4%",
        "annualized_volatility": "34.1%",
        "max_drawdown": "约 55.5%",
        "return_2026": "约 -11.3%",
        "sharpe": "约 -0.14",
    },
    {
        "asset": "创业板指（159915）",
        "annualized_return": "-7.9%",
        "annualized_volatility": "31.6%",
        "max_drawdown": "55.7%",
        "return_2026": "-31.6%",
        "sharpe": "-0.31",
    },
    {
        "asset": "红利低波（512890，原场内备选/对比，H30269）",
        "annualized_return": "+10.8%",
        "annualized_volatility": "15.6%",
        "max_drawdown": "14.0%",
        "return_2026": "+7.2%",
        "sharpe": "0.57",
    },
    {
        "asset": "红利ETF（510880）",
        "annualized_return": "+6.4%",
        "annualized_volatility": "11.4%",
        "max_drawdown": "10.0%",
        "return_2026": "+10.4%",
        "sharpe": "-",
    },
    {
        "asset": "纳指100（513100）",
        "annualized_return": "+12.4%",
        "annualized_volatility": "23.8%",
        "max_drawdown": "29.8%",
        "return_2026": "+3.1%",
        "sharpe": "-",
    },
    {
        "asset": "标普500（513500）",
        "annualized_return": "+11.6%",
        "annualized_volatility": "17.5%",
        "max_drawdown": "19.5%",
        "return_2026": "+1.3%",
        "sharpe": "-",
    },
    {
        "asset": "国债ETF（511010）",
        "annualized_return": "+3.1%",
        "annualized_volatility": "1.3%",
        "max_drawdown": "1.5%",
        "return_2026": "-",
        "sharpe": "-",
    },
    {
        "asset": "货币（511880）",
        "annualized_return": "+1.2%",
        "annualized_volatility": "0.1%",
        "max_drawdown": "-",
        "return_2026": "-",
        "sharpe": "-",
    },
    {
        "asset": "黄金（518880）",
        "annualized_return": "+15.0%",
        "annualized_volatility": "18.5%",
        "max_drawdown": "39.4%",
        "return_2026": "-21.7%",
        "sharpe": "0.71",
    },
]
