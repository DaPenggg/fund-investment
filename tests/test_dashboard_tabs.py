"""仪表盘底部 Tab 导航：本地页面、静态模式与深链逻辑测试。"""

from __future__ import annotations

import re
import threading
import unittest
import urllib.request
from pathlib import Path

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.web import build_dashboard_data, create_dashboard_server

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"

TABS = ["overview", "trend", "holdings", "corr", "rebalance", "more"]


def _panel_html(body: str, tab: str) -> str:
    start = body.index(f'id="panel-{tab}"')
    # 从 panel 开头往前找到对应的 <div class="tab-panel..."
    start = body.rfind('<div class="tab-panel', 0, start)
    next_marker = body.find('\n  <div class="tab-panel', start + 1)
    if next_marker < 0:
        next_marker = body.find('\n    <footer', start + 1)
    if next_marker < 0:
        next_marker = body.find('\n  <footer', start + 1)
    if next_marker < 0:
        next_marker = body.find('</div>\n\n<nav id="bottom-tab-nav"', start + 1)
    return body[start:next_marker]


class TestDashboardTabsWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = create_dashboard_server(
            load_portfolio(PORTFOLIO), load_nav_csv(NAV), "127.0.0.1", 0
        )
        host, port = cls.server.server_address[:2]
        cls.base_url = f"http://{host}:{port}"
        cls.thread = threading.Thread(
            target=cls.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        cls.thread.start()
        with urllib.request.urlopen(cls.base_url + "/", timeout=10) as response:
            cls.body = response.read().decode("utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def test_bottom_tab_nav_container_and_buttons(self) -> None:
        body = self.body
        self.assertIn('id="bottom-tab-nav"', body)
        self.assertIn('class="bottom-tabs"', body)
        self.assertIn('role="tablist"', body)
        nav_match = re.search(
            r'<nav id="bottom-tab-nav".*?</nav>', body, re.S
        )
        self.assertIsNotNone(nav_match)
        nav = nav_match.group(0)
        positions = []
        for tab in TABS:
            self.assertIn(f'data-tab="{tab}"', nav)
            self.assertIn(f'id="tab-btn-{tab}"', nav)
            self.assertIn(f'aria-controls="panel-{tab}"', nav)
            self.assertIn(f'role="tab"', nav)
            positions.append(nav.index(f'data-tab="{tab}"'))
        self.assertEqual(positions, sorted(positions), "Tab 顺序应与预期一致")
        self.assertIn('aria-selected="true"', nav)
        self.assertIn('aria-selected="false"', nav)
        self.assertIn('tabindex="0"', nav)
        self.assertIn('tabindex="-1"', nav)
        # 当前默认激活总览
        self.assertRegex(nav, r'data-tab="overview"[^>]*aria-selected="true"|aria-selected="true"[^>]*data-tab="overview"')

    def test_all_tab_panels_and_existing_sections_preserved(self) -> None:
        body = self.body
        for tab in TABS:
            self.assertIn(f'id="panel-{tab}"', body)
            self.assertIn(f'data-tab-panel="{tab}"', body)
            self.assertIn('role="tabpanel"', body)
        self.assertIn('class="tab-panel active" id="panel-overview"', body)
        self.assertRegex(body, r'id="panel-trend"[^>]*hidden')
        self.assertRegex(body, r'id="panel-holdings"[^>]*hidden')
        self.assertRegex(body, r'id="panel-corr"[^>]*hidden')
        self.assertRegex(body, r'id="panel-rebalance"[^>]*hidden')
        self.assertRegex(body, r'id="panel-more"[^>]*hidden')

        overview = _panel_html(body, "overview")
        for expected in (
            'id="kpi-grid"',
            'id="weight-bars"',
            'id="category-title"',
            'id="models-grid"',
            'id="model-filter"',
        ):
            self.assertIn(expected, overview)
        trend = _panel_html(body, "trend")
        for expected in (
            'id="chart-title"',
            'id="chart-canvas"',
            'id="trend-kpis"',
            '趋势与回撤指标',
            "最大回撤",
        ):
            self.assertIn(expected, trend)
        holdings = _panel_html(body, "holdings")
        self.assertIn('id="holdings-table"', holdings)
        self.assertIn('id="holdings-body"', holdings)
        corr = _panel_html(body, "corr")
        self.assertIn('id="corr-title"', corr)
        self.assertIn('id="corr-wrap"', corr)
        rebalance = _panel_html(body, "rebalance")
        for expected in (
            'id="rebalance-title"',
            'id="rebalance-table"',
            'id="rebalance-body"',
            'id="hint-list"',
            'id="download-report"',
        ):
            self.assertIn(expected, rebalance)
        more = _panel_html(body, "more")
        for expected in (
            'id="forecast-section"',
            'id="screening-section"',
            'id="preference-section"',
            'id="evolution-section"',
            'id="screen-results"',
            'id="evolution-content"',
            'id="forecast-model"',
            'id="forecast-years"',
            'id="forecast-target"',
        ):
            self.assertIn(expected, more)

        # 原有所有功能文案/区块仍存在
        for expected in (
            "模型组合推荐（纯指数基金）",
            "条件仓位",
            "选基 / 指数基金池",
            "前瞻预测 / 情景与概率",
            "投资偏好、条件卫星与真实数据结论",
            "自我进化（RSI）｜机制与证据",
            "window.__INITIAL_DATA__",
        ):
            self.assertIn(expected, body)

    def test_tab_switch_and_deep_link_javascript(self) -> None:
        body = self.body
        for expected in (
            "TAB_ORDER = ['overview', 'trend', 'holdings', 'corr', 'rebalance', 'more']",
            "function activateTab(tab, options)",
            "data-tab-panel",
            "aria-selected",
            "tabindex",
            "function resolveHashTarget(hash)",
            "function applyHashTab(options)",
            "function initTabs()",
            "hashchange",
            "scrollIntoView",
            "'evolution-section': 'more'",
            "ArrowRight",
            "ArrowLeft",
            "Home",
            "End",
            "touch-action: manipulation",
            "env(safe-area-inset-bottom)",
        ):
            self.assertIn(expected, body)
        self.assertNotIn("<script src=", body)
        self.assertNotIn('rel="stylesheet"', body)

    def test_static_mode_render_keeps_tabs_and_inline_data(self) -> None:
        data = build_dashboard_data(
            load_portfolio(PORTFOLIO), load_nav_csv(NAV), 0.02, 0.0
        )
        data["evolution"] = {
            "overview": {"production_version": "v0", "events": 1},
            "generations": [],
            "versions": [],
            "lessons": {},
            "links": [],
            "commands": [],
        }
        html = render_dashboard_html(data, static_mode=True, model_dashboards={})
        self.assertIn("window.__STATIC_MODE__ = true", html)
        self.assertIn("window.__EVOLUTION_DATA__", html)
        self.assertIn('id="bottom-tab-nav"', html)
        for tab in TABS:
            self.assertIn(f'data-tab-panel="{tab}"', html)
            self.assertIn(f'data-tab="{tab}"', html)
        self.assertIn('id="forecast-section"', html)
        self.assertIn('id="evolution-section"', html)
        self.assertIn('id="screening-section"', html)
        more = _panel_html(html, "more")
        self.assertIn('id="evolution-section"', more)
        self.assertIn("'evolution-section': 'more'", html)


if __name__ == "__main__":
    unittest.main()
