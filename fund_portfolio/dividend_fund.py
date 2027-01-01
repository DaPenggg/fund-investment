"""Default dividend fund (021550.OF) real-data summary & page section.

数据来源（真实、不编造）：
- data/fund_021550_profile.json：同花顺 fund MCP get_fund_profile_detail /
  get_fund_performance_* / get_fund_corporate_actions_dividends 等真实调用 +
  天天基金 F10 费率页交叉校验；
- data/fund_021550_nav.csv：2024-07-19 ~ 2026-12-31 真实单位/复权净值（590 行）；
- data/fund_021550_comparison.json：与 512890/510880/515080 重叠区间真实对比、
  159307 同公司底层 ETF 对照、008114 同指数较长历史代理；
- data/index_930955_factsheet.json：中证指数官方 factsheet（as_of 2026-11-30）。

021550.OF 成立 2024-07-19，历史约 2.45 年；只能做短历史验证，不能冒充 10 年历史。
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = ROOT / "data" / "fund_021550_profile.json"
COMPARISON_PATH = ROOT / "data" / "fund_021550_comparison.json"
FACTSHEET_PATH = ROOT / "data" / "index_930955_factsheet.json"
NAV_PATH = ROOT / "data" / "fund_021550_nav.csv"

FUND_CODE = "021550.OF"
FUND_NAME = "博时中证红利低波动100ETF联接A"
FUND_SHORT_NAME = "博时红利低波100 A"
TRACKING_INDEX = "930955.CSI"
TRACKING_INDEX_NAME = "中证红利低波动100指数"
SINA_URL = "https://finance.sina.com.cn/fund/quotes/021550/bc.shtml"
EASTMONEY_URL = "https://fund.eastmoney.com/021550.html"
EASTMONEY_FEE_URL = "https://fundf10.eastmoney.com/jjfl_021550.html"
FACTSHEET_URL = (
    "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/"
    "detail/files/zh_CN/930955factsheet.pdf"
)


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dict(data) if isinstance(data, Mapping) else {}


def load_fund_profile() -> dict[str, Any]:
    return _load_json(PROFILE_PATH)


def load_comparison() -> dict[str, Any]:
    return _load_json(COMPARISON_PATH)


def load_factsheet() -> dict[str, Any]:
    return _load_json(FACTSHEET_PATH)


def build_dividend_fund_payload() -> dict[str, Any]:
    """供静态/本地仪表盘 initial data 使用的精简真实数据。"""
    profile = load_fund_profile()
    comparison = load_comparison()
    factsheet = load_factsheet()
    return {
        "code": FUND_CODE,
        "name": FUND_NAME,
        "short_name": FUND_SHORT_NAME,
        "tracking_index": TRACKING_INDEX,
        "tracking_index_name": TRACKING_INDEX_NAME,
        "profile": profile,
        "comparison": comparison,
        "factsheet": factsheet,
        "links": {
            "sina": SINA_URL,
            "eastmoney": EASTMONEY_URL,
            "eastmoney_fee": EASTMONEY_FEE_URL,
            "csindex_factsheet": FACTSHEET_URL,
        },
    }


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _fmt_pct(value: Any, digits: int = 2, *, signed: bool = False) -> str:
    try:
        num = float(value) * 100.0
    except (TypeError, ValueError):
        return "—"
    if signed:
        return f"{num:+.{digits}f}%"
    return f"{num:.{digits}f}%"


def _fmt_bool_text(value: Any) -> str:
    return "是" if bool(value) else "否"


def render_dividend_fund_section_html(section_id: str = "dividend-fund-section") -> str:
    """渲染 021550.OF 默认红利标的真实资料/费率/分红/短历史对比区块。"""
    profile = load_fund_profile()
    comparison = load_comparison()
    factsheet = load_factsheet()
    if not profile:
        return (
            f'<section class="card" id="{_esc(section_id)}">'
            "<h2>红利默认标的：博时红利低波100 A（021550.OF）</h2>"
            '<p class="muted">暂无 021550.OF 资料文件（data/fund_021550_profile.json）；不编造数据。</p>'
            "</section>"
        )
    fees = profile.get("fees") or {}
    ongoing = fees.get("ongoing") or {}
    scale = profile.get("scale") or {}
    returns = profile.get("returns_pct") or {}
    drawdowns = profile.get("drawdowns_pct") or {}
    dividends = profile.get("dividends") or {}
    history = profile.get("history") or {}
    latest = profile.get("latest_nav") or {}
    tracking = profile.get("tracking_index") or {}
    underlying = profile.get("underlying_etf") or {}
    discrepancy = fees.get("screenshot_discrepancy") or {}
    facts_val = (factsheet.get("valuation") or {}) if factsheet else {}
    facts_perf = (factsheet.get("performance_price_index_pct") or {}) if factsheet else {}

    purchase_rows = "".join(
        "<tr>"
        f"<td>{_esc(row.get('condition'))}</td>"
        f"<td class=\"num\">{_esc(row.get('standard_rate'))}</td>"
        f"<td class=\"num\">{_esc(row.get('discounted_rate'))}</td>"
        "</tr>"
        for row in (fees.get("purchase") or [])
    )
    redemption_rows = "".join(
        "<tr>"
        f"<td>{_esc(row.get('condition'))}</td>"
        f"<td class=\"num\">{_esc(row.get('standard_rate'))}</td>"
        "</tr>"
        for row in (fees.get("redemption") or [])
    )
    dividend_rows = "".join(
        "<tr>"
        f"<td>{_esc(row.get('ex_dividend_date'))}</td>"
        f"<td class=\"num\">{float(row.get('per_ten_cash') or 0):.3f}</td>"
        f"<td class=\"num\">{float(row.get('per_unit_cash') or 0):.4f}</td>"
        "</tr>"
        for row in (dividends.get("records") or [])
    )

    overlap = comparison.get("overlap_comparison") or []
    compare_rows: list[str] = []
    # 021550 row
    m021 = ((comparison.get("default_dividend_fund") or {}).get("metrics_available_since_inception") or {})
    compare_rows.append(
        "<tr>"
        f"<td><strong>021550.OF {_esc(FUND_SHORT_NAME)}</strong> <span class=\"muted small\">默认首选 · 场外联接 · 跟踪 930955.CSI</span></td>"
        f"<td class=\"num\">{_fmt_pct(m021.get('annualized_return'), 2, signed=True)}</td>"
        f"<td class=\"num\">{_fmt_pct(m021.get('annualized_volatility'), 2)}</td>"
        f"<td class=\"num\">{_fmt_pct(m021.get('max_drawdown'), 2)}</td>"
        f"<td class=\"num\">{_fmt_pct((m021.get('annual_returns') or {}).get('2026'), 2, signed=True)}</td>"
        f"<td class=\"num\">{float(ongoing.get('ongoing_total_pct') or 0):.2f}%</td>"
        f"<td class=\"num\">{_esc(dividends.get('count'))} 次 / {float(dividends.get('total_per_unit') or 0):.4f} 元/份</td>"
        "</tr>"
    )
    for row in overlap:
        peer = row.get("peer") or {}
        paired = row.get("paired") or {}
        div = row.get("dividends_mcp") or {}
        div_text = (
            f"{_esc(div.get('dividend_count'))} 次 / {float(div.get('dividend_total') or 0):.4f} 元/份"
            if div.get("dividend_count") not in (None, 0)
            else "接口无分红记录（不编造）"
        )
        compare_rows.append(
            "<tr>"
            f"<td><strong>{_esc(row.get('code'))} {_esc(row.get('name'))}</strong>"
            f" <span class=\"muted small\">原场内备选/对比 · 跟踪 {_esc(row.get('tracking_index'))}</span></td>"
            f"<td class=\"num\">{_fmt_pct(peer.get('annualized_return'), 2, signed=True)}</td>"
            f"<td class=\"num\">{_fmt_pct(peer.get('annualized_volatility'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct(peer.get('max_drawdown'), 2)}</td>"
            f"<td class=\"num\">{_fmt_pct((peer.get('annual_returns') or {}).get('2026'), 2, signed=True)}</td>"
            f"<td class=\"num\">{float(row.get('fee_rate_pct') or 0):.2f}%</td>"
            f"<td>{_esc(div_text)}<div class=\"muted small\">与 021550 相关性 {_esc(paired.get('correlation'))}，累计差 {_fmt_pct(paired.get('cumulative_return_diff'), 2, signed=True)}</div></td>"
            "</tr>"
        )

    proxy = comparison.get("same_index_proxy_008114") or {}
    proxy_long = proxy.get("long_window_since_inception") or {}
    etf = comparison.get("underlying_etf_159307") or {}
    etf_pair = (etf.get("overlap_with_021550") or {}).get("paired") or {}
    official = comparison.get("index_930955_official") or {}
    price_10y = ((official.get("price_index") or {}).get("metrics_10y") or {})
    tr_10y = ((official.get("total_return_index") or {}).get("metrics_10y") or {})
    tr_overlap = ((official.get("total_return_index") or {}).get("metrics_overlap_2024_07_19") or {})
    tr_vs_fund = ((official.get("total_return_index") or {}).get("overlap_vs_021550") or {})

    # 图表优先：年化收益 / 综合费率对比（数据与下方表格一致）
    ret_bars = [("021550.OF 博时红利低波100 A", m021.get("annualized_return"), True)]
    fee_bars = [("021550.OF 博时红利低波100 A", float(ongoing.get("ongoing_total_pct") or 0) / 100.0, True)]
    for row in overlap:
        code = str(row.get("code") or "")
        peer = row.get("peer") or {}
        ret_bars.append((f"{code} {row.get('name') or ''}", peer.get("annualized_return"), False))
        fee_bars.append((f"{code} {row.get('name') or ''}", float(row.get("fee_rate_pct") or 0) / 100.0, False))

    def _bar_chart(rows: list[tuple[str, Any, bool]], digits: int, title: str) -> str:
        values = []
        for _label, value, _primary in rows:
            try:
                values.append(float(value))
            except (TypeError, ValueError):
                values.append(0.0)
        max_value = max(values) if values else 0.0
        if max_value <= 0:
            max_value = 1.0
        rows_html = []
        for (label, value, primary), numeric in zip(rows, values):
            width = max(2.0, min(100.0, numeric / (max_value * 1.08) * 100.0))
            rows_html.append(
                '<div class="divbar-row">'
                f'<span class="muted" title="{_esc(label)}">{_esc(label)}</span>'
                f'<span class="divbar-track"><span class="divbar-fill{"" if primary else " alt"}" style="display:block;width:{width:.1f}%"></span></span>'
                f'<strong class="num">{_fmt_pct(value, digits, signed=True)}</strong>'
                "</div>"
            )
        return (
            '<div class="chart-card">'
            f'<div class="chart-head"><h4>{_esc(title)}</h4><span>真实数据，与明细表一致</span></div>'
            f'<div class="divbar-list">{"".join(rows_html)}</div>'
            "</div>"
        )

    dividends_chart = (
        '<div class="chart-card dividend-viz">'
        '<div class="chart-head"><h4>021550.OF vs 同类红利 ETF：收益与费率对比</h4>'
        '<span>021550 为场外联接（跟踪 930955.CSI）；对比标的为原场内备选/参考</span></div>'
        '<div class="horizon-chart-grid">'
        + _bar_chart(ret_bars, 2, "成立以来 / 重叠区间年化收益")
        + _bar_chart(fee_bars, 2, "综合费率（年）")
        + "</div>"
        '<div class="chart-legend"><span><i class="legend-swatch" style="background:var(--accent)"></i>021550.OF 默认红利标的</span>'
        '<span><i class="legend-swatch" style="background:color-mix(in srgb, var(--muted) 55%, var(--surface-3))"></i>对比标的</span>'
        '<span>费率越低越好 · 历史收益不代表未来</span></div>'
        "</div>"
    )

    return f"""
<section class="card dividend-fund-section" id="{_esc(section_id)}" aria-labelledby="dividend-fund-title">
  <div class="section-head">
    <div>
      <h2 id="dividend-fund-title">红利默认标的：{_esc(FUND_NAME)}（{_esc(FUND_SHORT_NAME)}，{_esc(FUND_CODE)}）</h2>
      <p>跟踪 {_esc(TRACKING_INDEX)} {_esc(TRACKING_INDEX_NAME)}（红利低波100）；成立 {_esc(profile.get('inception_date'))}，真实净值 {_esc(history.get('start'))} ~ {_esc(history.get('end'))}（{_esc(history.get('nav_count'))} 个净值日，约 {_esc(history.get('years'))} 年，短历史验证）。数据来源：同花顺 fund MCP + 天天基金 F10 + 中证指数官方 factsheet；截至 2026-12-31。</p>
    </div>
  </div>
  <div class="read-guide"><strong>怎么读：</strong>左图=年化收益对比（越高越好但历史不代表未来），右图=综合费率（越低越好）。<span class="conclusion-tag">结论：021550.OF 费率 0.20% 最低；短历史仅 2.45 年</span></div>
  {dividends_chart}
  <div class="note"><strong>关键结论：</strong>021550.OF 为场外 ETF 联接基金，跟踪 <strong>930955.CSI 中证红利低波动100</strong>（与 512890 跟踪的 H30269 不是同一指数）；年运营费 {float(ongoing.get('ongoing_total_pct') or 0):.2f}%、规模 {_esc(scale.get('value_billion'))} 亿元。完整说明见下方「查看说明」。</div>
  <details class="more-details"><summary>查看关键结论与来源说明</summary>
    <div class="note"><strong>关键结论：</strong>021550.OF 为场外 ETF 联接基金（持有底层 159307 博时中证红利低波动100ETF 约 {_esc(underlying.get('holding_ratio_pct'))}%），跟踪 <strong>930955.CSI 中证红利低波动100</strong>；与 512890 跟踪的 H30269 中证红利低波动（50 只样本）<strong>不是同一指数</strong>。规模 {_esc(scale.get('value_billion'))} 亿元（as_of {_esc(scale.get('as_of'))}，与截图 29.78 亿一致）；年运营费 {float(ongoing.get('ongoing_total_pct') or 0):.2f}%（管理 {_esc(ongoing.get('management_pct'))}% + 托管 {_esc(ongoing.get('custody_pct'))}% + 销售服务 {_esc(ongoing.get('sales_service_pct'))}%），低于 512890/510880 的 0.60%、515080 的 0.30%；申购 1.00% / 天天基金常见 1 折 0.10%；分红 {_esc(dividends.get('count'))} 次累计 {float(dividends.get('total_per_unit') or 0):.4f} 元/份（{_esc(dividends.get('frequency'))}）；近 1 年收益 {_esc(returns.get('1y'))}%、近 1 年最大回撤 {_esc(drawdowns.get('1y'))}%（与截图 6.69% / 11.83% 一致）。</div>
  </details>
  <div class="stats">
    <div class="stat"><span>最新单位净值 / 累计净值</span><strong>{_esc(latest.get('unit_nav'))} / {_esc(latest.get('cumulative_nav_with_dividends'))}</strong><span>{_esc(latest.get('date'))}</span></div>
    <div class="stat"><span>规模（2026-09-30）</span><strong>{_esc(scale.get('value_billion'))} 亿元</strong><span>同花顺 MCP / 天天基金 F10</span></div>
    <div class="stat"><span>年运营费</span><strong>{float(ongoing.get('ongoing_total_pct') or 0):.2f}%</strong><span>管理 0.15% + 托管 0.05% + 销售服务 0.00%</span></div>
    <div class="stat"><span>近 1 年收益 / 最大回撤</span><strong>{_esc(returns.get('1y'))}% / {_esc(drawdowns.get('1y'))}%</strong><span>截至 2026-12-31（真实 MCP）</span></div>
    <div class="stat"><span>分红</span><strong>{_esc(dividends.get('count'))} 次 · {float(dividends.get('total_per_unit') or 0):.4f} 元/份</strong><span>{_esc(dividends.get('frequency'))}</span></div>
    <div class="stat"><span>成立以来年化 / 波动 / 回撤</span><strong>{_fmt_pct(m021.get('annualized_return'), 2, signed=True)} / {_fmt_pct(m021.get('annualized_volatility'), 2)} / {_fmt_pct(m021.get('max_drawdown'), 2)}</strong><span>2024-07-19 ~ 2026-12-31（约 2.45 年）</span></div>
  </div>
  <p class="small muted">真实链接：
    <a href="{_esc(SINA_URL)}" target="_blank" rel="noopener">新浪财经 021550.OF 行情页 ↗</a> ·
    <a href="{_esc(EASTMONEY_URL)}" target="_blank" rel="noopener">天天基金 021550.OF ↗</a> ·
    <a href="{_esc(EASTMONEY_FEE_URL)}" target="_blank" rel="noopener">天天基金 F10 费率页 ↗</a> ·
    <a href="{_esc(FACTSHEET_URL)}" target="_blank" rel="noopener">中证指数 930955 官方 factsheet PDF（2026-11-30）↗</a>
  </p>
  <div class="grid-two">
    <div>
      <h3 class="subsection-title">费率与申赎规则（真实来源）</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>申购金额（原费率 / 天天基金优惠）</th><th class="num">原费率</th><th class="num">常见优惠</th></tr></thead>
        <tbody>{purchase_rows}</tbody>
      </table></div>
      <div class="table-wrap"><table>
        <thead><tr><th>赎回持有期</th><th class="num">赎回费率</th></tr></thead>
        <tbody>{redemption_rows}</tbody>
      </table></div>
      <p class="small muted">注：{_esc(discrepancy.get('verified'))} {_esc(discrepancy.get('handling'))} 场外基金确认：买入确认 T+1、卖出确认 T+1；赎回到账时间以销售机构为准（通常 T+1~T+3 或更长）。</p>
    </div>
    <div>
      <h3 class="subsection-title">930955.CSI 指数估值与分红（与 H30269 严格区分）</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>指数</th><th class="num">PE</th><th class="num">PB</th><th class="num">股息率</th><th>历史分位</th><th>as_of / 来源</th></tr></thead>
        <tbody>
          <tr>
            <td><strong>930955.CSI 红利低波100</strong><div class="muted small">021550.OF 跟踪（100 只样本）</div></td>
            <td class="num">{_esc(facts_val.get('pe_ttm'))}</td>
            <td class="num">{_esc(facts_val.get('pb'))}</td>
            <td class="num">{_fmt_pct(facts_val.get('dividend_yield'), 2)}</td>
            <td>pending_data（无历史分位，不编造）</td>
            <td class="small">{_esc(factsheet.get('as_of'))} · 中证指数官方 factsheet</td>
          </tr>
          <tr>
            <td>H30269 红利低波<div class="muted small">512890 跟踪（50 只样本）</div></td>
            <td class="num">9.31</td><td class="num">0.89</td><td class="num">4.39%</td>
            <td>高估 · 72.68% 分位</td>
            <td class="small">2026-12-31 · 蛋卷 API（与 930955 不同指数，不混用）</td>
          </tr>
        </tbody>
      </table></div>
      <details class="more-details"><summary>查看 930955 官方区间、跟踪误差与口径</summary>
            <p class="small muted">930955 官方价格指数区间（不含分红，factsheet 2026-11-30）：近 1 年 {_esc(facts_perf.get('1y'))}%、3 年年化 {_esc(facts_perf.get('3y_annualized'))}%、5 年年化 {_esc(facts_perf.get('5y_annualized'))}%、2024 年 {_esc(facts_perf.get('2024'))}%、2025 年 {_esc(facts_perf.get('2025'))}%；全收益指数代码 H20955。官方历史行情 API 真实 10 年（2016-01-04~2026-12-31，2673 交易日）：价格指数 930955 年化 {_fmt_pct(price_10y.get('annualized_return'), 2, signed=True)}、波动 {_fmt_pct(price_10y.get('annualized_volatility'), 2)}、最大回撤 {_fmt_pct(price_10y.get('max_drawdown'), 2)}（不含分红）；全收益 H20955 年化 {_fmt_pct(tr_10y.get('annualized_return'), 2, signed=True)}、波动 {_fmt_pct(tr_10y.get('annualized_volatility'), 2)}、最大回撤 {_fmt_pct(tr_10y.get('max_drawdown'), 2)}（含分红再投）。重叠区间 H20955 年化 {_fmt_pct(tr_overlap.get('annualized_return'), 2, signed=True)}、最大回撤 {_fmt_pct(tr_overlap.get('max_drawdown'), 2)}；021550 相对 H20955 年化跟踪误差 {_fmt_pct(tr_vs_fund.get('tracking_error_annualized'), 2)}、累计差 {_fmt_pct(tr_vs_fund.get('cumulative_return_diff'), 2, signed=True)}。历史不代表未来；930955 历史分位未获取，按 pending_data 处理；模型 10 年回测仍采用原长历史代表基金与 H30269 近似并明确标注，不把 512890 数据冒充 021550。</p>
      </details>
    </div>
  </div>
  <h3 class="subsection-title">021550.OF 与 512890/510880/515080 真实重叠区间对比（2024-07-19 ~ 2026-12-31，590 个共同净值日）</h3>
  <div class="table-wrap"><table>
    <thead><tr><th>标的（角色 / 跟踪指数）</th><th class="num">年化收益</th><th class="num">年化波动</th><th class="num">最大回撤</th><th class="num">2026 年</th><th class="num">综合费率</th><th>分红（接口记录）</th></tr></thead>
    <tbody>{''.join(compare_rows)}</tbody>
  </table></div>
  <p class="small muted">同指数/同公司参考：159307 博时中证红利低波动100ETF（021550 持有约 94.53%）与 021550 在重叠区间相关性 {_esc(etf_pair.get('correlation'))}、年化跟踪误差 {_fmt_pct(etf_pair.get('tracking_error_annualized'), 2)}、累计收益差 {_fmt_pct(etf_pair.get('cumulative_return_diff'), 2, signed=True)}；008114 天弘中证红利低波动100A 跟踪同一 930955 指数，2019-12-10 起约 {_esc(proxy_long.get('years'))} 年真实历史年化 {_fmt_pct(proxy_long.get('annualized_return'), 2, signed=True)}、波动 {_fmt_pct(proxy_long.get('annualized_volatility'), 2)}、最大回撤 {_fmt_pct(proxy_long.get('max_drawdown'), 2)}（另一只基金、非 021550，仅作同指数较长历史参考，不冒充 021550 业绩）。</p>
  <h3 class="subsection-title">021550.OF 真实分红记录（{_esc(dividends.get('count'))} 次，累计 {float(dividends.get('total_per_unit') or 0):.4f} 元/份）</h3>
  <div class="table-wrap"><table>
    <thead><tr><th>除息日</th><th class="num">每 10 份分红（元）</th><th class="num">每份分红（元）</th></tr></thead>
    <tbody>{dividend_rows}</tbody>
  </table></div>
  <details class="more-details"><summary>查看风险提示与口径说明</summary>
    <div class="note"><strong>风险提示：</strong>① 021550.OF 成立于 2024-07-19，至 2026-12-31 真实净值仅约 2.45 年，不能用于 10 年长期回测；5 套模型 10 年回测/前瞻仍沿用原长历史红利/红利低波代表基金与 H30269/原红利指数假设近似（明确标注，不把 512890/H30269 数据冒充 021550/930955）。② 场外基金申购 T+1 确认、赎回 T+1 确认、赎回到账通常 T+1~T+3 或更长（以销售机构为准），无场内折溢价但存在跟踪误差与申赎/费率风险。③ 021550 跟踪 930955.CSI（红利低波100，100 只样本），与 512890 跟踪的 H30269（红利低波，50 只样本）不是同一指数；930955 估值单列（PE 9.36/PB 0.79/股息率 4.90%，as_of 2026-11-30；历史分位 pending_data），不把 H30269 分位当成 930955 分位。④ 历史业绩不代表未来，不构成投资建议。</div>
  </details>
</section>
"""
