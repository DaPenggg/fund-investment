"""网站 UI 重设计测试：设计系统变量、主题切换、移动优先底部 Tab、统一静态页与内容保留。"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fund_portfolio.data import load_nav_csv, load_portfolio
from fund_portfolio.templates import render_dashboard_html
from fund_portfolio.web import build_dashboard_data

ROOT = Path(__file__).resolve().parent.parent
PORTFOLIO = ROOT / "data" / "sample_portfolio.json"
NAV = ROOT / "data" / "sample_nav.csv"
TABS = ["overview", "trend", "holdings", "corr", "rebalance", "more"]


def _dashboard_html() -> str:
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
    return render_dashboard_html(data, static_mode=True, model_dashboards={})


class TestDashboardRedesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = _dashboard_html()

    def test_design_system_tokens_and_themes(self) -> None:
        html = self.html
        for expected in (
            "--bg: #f1f4f6",
            "--surface: #ffffff",
            "--text: #0c1b29",
            "--accent: #0d6e68",
            "--positive: #117a4b",
            "--negative: #c0382b",
            "--font-sans:",
            "PingFang SC",
            "Microsoft YaHei",
            "Noto Sans SC",
            "tabular-nums",
            "--radius: 14px",
            "--shadow:",
            ':root[data-theme="dark"]',
            "prefers-color-scheme: dark",
            "font-variant-numeric: tabular-nums",
        ):
            self.assertIn(expected, html)

    def test_theme_toggle_and_persistence_script(self) -> None:
        html = self.html
        for expected in (
            'data-theme-toggle',
            'aria-pressed="false"',
            "localStorage",
            "fund-theme",
            "matchMedia",
            "prefers-color-scheme",
            "applyTheme",
            "切换为浅色主题",
            "切换为深色主题",
        ):
            self.assertIn(expected, html)
        # 主题预加载脚本在 head 内，避免闪烁；切换脚本在 body 末尾
        head = html[: html.index("</head>")]
        self.assertIn("data-theme", head)
        self.assertIn("fund-theme", head)

    def test_mobile_first_viewport_and_bottom_tabs(self) -> None:
        html = self.html
        self.assertIn(
            'name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"',
            html,
        )
        self.assertIn('name="theme-color"', html)
        self.assertIn('class="bottom-tabs"', html)
        self.assertIn("env(safe-area-inset-bottom)", html)
        self.assertIn("min-height: 52px", html)
        self.assertIn("touch-action: manipulation", html)
        self.assertIn("backdrop-filter", html)
        self.assertIn("@media (max-width: 720px)", html)
        self.assertIn("@media (prefers-reduced-motion: reduce)", html)
        self.assertIn("overflow-x: auto", html)
        self.assertIn("min-width: 0", html)
        nav = re.search(r'<nav id="bottom-tab-nav".*?</nav>', html, re.S).group(0)
        for tab in TABS:
            self.assertIn(f'data-tab="{tab}"', nav)
            self.assertIn(f'id="tab-btn-{tab}"', nav)
        # 每个 Tab 包含图标 + 文字
        self.assertEqual(nav.count("<svg "), 6)
        self.assertEqual(nav.count("<span>"), 6)
        # 桌面端顶部锚点导航
        self.assertIn('class="top-anchor-nav"', html)
        for tab in TABS:
            self.assertIn(f'href="#{tab}"', html)

    def test_drawdown_chart_and_new_visual_sections_preserved(self) -> None:
        html = self.html
        for expected in (
            'id="drawdown-title"',
            'id="drawdown-canvas"',
            "回撤曲线",
            "drawDrawdown",
            'id="annual-returns-section"',
            'id="annual-returns-canvas"',
            "年度收益",
            "drawAnnualReturns",
            "sparklineSvg",
            "stat-spark",
            "modelVizHtml",
            "model-viz",
            "more-details",
            "timeline",
            "gauge-row",
            'id="chart-canvas"',
            'id="corr-wrap"',
            'id="evolution-section"',
            'id="forecast-section"',
            'id="screening-section"',
            'id="preference-section"',
            'id="hithink-market-section"',
            "模型组合推荐（纯指数基金）",
            "条件仓位",
            "选基 / 指数基金池",
            "前瞻预测 / 情景与概率",
            "投资偏好、条件卫星与真实数据结论",
            "自我进化（RSI）｜机制与证据",
            "指数估值与分红",
        ):
            self.assertIn(expected, html)
        for removed in (
            'id="dividend-fund-section"',
            "红利默认标的：博时",
            "博时红利低波100 A（021550.OF）",
            "不把 H30269 分位当成 930955 分位",
        ):
            self.assertNotIn(removed, html)

    def test_no_external_assets(self) -> None:
        html = self.html
        self.assertNotIn("<script src=", html)
        self.assertNotIn('rel="stylesheet"', html)
        self.assertNotIn("https://cdn", html)


class TestStaticSiteRedesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.tmp.name) / "site"
        proc = subprocess.run(
            [sys.executable, "scripts/build_pages.py", "--out", str(cls.out)],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        if proc.returncode != 0:
            raise AssertionError(proc.stderr)
        cls.pages = {
            name: (cls.out / name).read_text(encoding="utf-8")
            for name in (
                "index.html",
                "dashboard.html",
                "forecast.html",
                "research.html",
                "rsi-research.html",
            )
        }

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_all_pages_share_design_system_header_footer_and_theme(self) -> None:
        for name, html in self.pages.items():
            self.assertIn("--accent: #0d6e68", html, name)
            self.assertIn("--font-sans:", html, name)
            self.assertIn("prefers-color-scheme: dark", html, name)
            self.assertIn("prefers-reduced-motion: reduce", html, name)
            self.assertIn('class="site-header"', html, name)
            self.assertIn('class="site-nav"', html, name)
            self.assertIn('data-theme-toggle', html, name)
            self.assertIn("fund-theme", html, name)
            self.assertRegex(
                html,
                r'<meta name="viewport" content="width=device-width, initial-scale=1(?:, viewport-fit=cover)?">',
                name,
            )
            self.assertRegex(html, r'class="[^"]*\bsite-footer\b', name)
            self.assertIn("不构成投资建议", html, name)
            self.assertNotIn("<script src=", html, name)
            self.assertNotIn('rel="stylesheet"', html, name)
            # 统一品牌与主要站点导航
            self.assertIn("基金投资研究", html, name)
            self.assertIn('href="dashboard.html"', html, name)
            self.assertIn('href="forecast.html"', html, name)
            self.assertIn('href="research.html"', html, name)
            self.assertIn('href="rsi-research.html"', html, name)

    def test_index_has_toc_features_and_preserved_models_valuation(self) -> None:
        html = self.pages["index.html"]
        for expected in (
            'class="page-toc"',
            'class="feature-grid"',
            'class="feature-card"',
            'class="overview-model-grid"',
            'class="overview-model"',
            'class="overview-stack"',
            'class="range-chart"',
            'class="prob-list"',
            'class="gauge-row"',
            'class="more-details"',
            "纯指数基金模型组合（6% / 8% / 10%）",
            "用户偏好、条件卫星、真实估值与黄金 5% 避险卫星",
            "自我进化（RSI）真实产物摘要",
            "本地运行",
            "6a",
            "8a",
            "10a",
            "10c",
            "10d",
            "021550.OF",
            "指数估值与分红",
            "上证红利",
            "新浪财经 ↗",
            "dashboard.html#evolution-section",
            "数据源状态",
        ):
            self.assertIn(expected, html)
        for removed in (
            "红利默认标的",
            "930955.CSI",
            "021550.OF 红利低波100",
            "红利低波100（930955）",
            "id=\"dividend-fund-section\"",
        ):
            self.assertNotIn(removed, html)

    def test_dashboard_static_has_unified_header_and_bottom_tabs(self) -> None:
        html = self.pages["dashboard.html"]
        self.assertIn('class="site-header"', html)
        self.assertIn('<nav id="bottom-tab-nav"', html)
        for tab in TABS:
            self.assertIn(f'data-tab="{tab}"', html)
        self.assertIn('id="evolution-section"', html)
        self.assertIn("'evolution-section': 'more'", html)
        self.assertIn('id="drawdown-canvas"', html)
        self.assertIn("window.__STATIC_MODE__ = true", html)
        # 静态仪表盘顶部导航与本地页面共享同一套设计令牌
        self.assertIn("--accent: #0d6e68", html)

    def test_forecast_page_has_toc_charts_and_core_data(self) -> None:
        html = self.pages["forecast.html"]
        # 二级页设计系统（图表优先 + 折叠说明）与共享设计令牌
        for expected in (
            'class="page-toc"',
            'class="model-grid"',
            'class="model-card"',
            'class="range-row"',
            'class="range-track"',
            'class="prob-row"',
            'class="prob-track"',
            'class="bar-chart"',
            'class="scenario-grid"',
            'class="scenario-card bull"',
            'class="planner-card"',
            'id="planner-model"',
            'class="fold"',
            "查看说明",
            'class="gauge-row"',
            'class="divbar-row"',
            "持有 10 年预测对比",
            "三情景结果",
            "估值三情景敏感性",
            "美股不纳入均值回归",
            "included_in_mean_reversion=false",
            "真实估值快照与均值回归说明",
            "10 年周期视角",
            "指数估值与分红",
            "红利默认标的",
            "条件卫星状态",
        ):
            self.assertIn(expected, html)

    def test_doc_pages_have_report_layout_charts_and_existing_content(self) -> None:
        research = self.pages["research.html"]
        self.assertIn('class="report-layout"', research)
        self.assertIn('class="report-sidebar"', research)
        self.assertIn('class="report-article"', research)
        self.assertIn('class="fold"', research)
        self.assertIn('class="gauge-row"', research)
        self.assertIn('class="divbar-row"', research)
        self.assertIn("GitHub 基金组合相关项目调研", research)
        rsi = self.pages["rsi-research.html"]
        self.assertIn('class="report-layout"', rsi)
        self.assertIn('class="report-sidebar"', rsi)
        self.assertIn('class="fold"', rsi)
        self.assertIn('id="rsi-results"', rsi)
        self.assertIn("自我进化（RSI）", rsi)


if __name__ == "__main__":
    unittest.main()
