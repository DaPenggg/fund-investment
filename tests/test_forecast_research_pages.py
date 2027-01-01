"""前瞻预测页 forecast.html 与调研报告页 research.html / rsi-research.html 视觉重设计测试。

覆盖：新结构与统一组件、关键数据零丢失、导航与锚点完整性、目录/章节、
主题与移动端适配、免责声明与真实数据结论、内联 JS ``node --check``。
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from fund_portfolio.evolution_dashboard import build_evolution_summary
from fund_portfolio.forecast_pages import build_forecast_payload, render_forecast_page
from fund_portfolio.history_cycle import render_cycle_section_html
from fund_portfolio.hithink import render_hithink_section_html
from fund_portfolio.page_research import render_research_page, render_rsi_research_page
from fund_portfolio.preference import REAL_DATA_ROWS

ROOT = Path(__file__).resolve().parent.parent


def _fmt_pct(value: object, digits: int = 1) -> str:
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "-"


def _fmt_signed(value: object, digits: int = 2) -> str:
    try:
        return f"{float(value) * 100:+.{digits}f}%"
    except (TypeError, ValueError):
        return "-"


def _check_inline_scripts(test_case: unittest.TestCase, page: str, label: str) -> None:
    node = shutil.which("node")
    scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", page, re.S)
    test_case.assertGreaterEqual(len(scripts), 1, f"{label} 应包含内联主题脚本")
    if not node:
        return
    with tempfile.TemporaryDirectory() as tmp:
        for idx, script in enumerate(scripts):
            path = Path(tmp) / f"{label}_{idx}.js"
            path.write_text(script, encoding="utf-8")
            result = subprocess.run(
                [node, "--check", str(path)], capture_output=True, text=True, timeout=30
            )
            test_case.assertEqual(
                result.returncode,
                0,
                f"{label} 内联脚本 #{idx} 语法检查失败: {result.stderr[:500]}",
            )


class TestForecastPageRedesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.payload = build_forecast_payload(
            years=[1, 3, 5, 10],
            runs=40,
            valuation_scenario_runs=20,
            seed=42,
            include_cycle=True,
        )
        cls.page = render_forecast_page(cls.payload)

    def test_page_structure_and_unified_shell(self) -> None:
        page = self.page
        for expected in (
            "<!DOCTYPE html>",
            '<html lang="zh-CN">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            'class="site-header"',
            'class="site-brand"',
            'class="site-nav"',
            'data-theme-toggle',
            'class="site-footer"',
            'class="site-hero forecast-hero"',
            'class="page-toc"',
            'class="stats" id="overview"',
            'class="model-grid"',
            'class="model-card"',
            'class="prob-row"',
            'class="prob-track"',
            'class="prob-fill',
            'class="range-row"',
            'class="range-track"',
            'class="range-fill"',
            'class="range-marker"',
            'class="bar-chart"',
            'class="bar-item"',
            'class="scenario-grid"',
            'class="scenario-card bull"',
            'class="mode-grid"',
            'class="mode-card base"',
            'class="planner-card"',
            'id="planner-model"',
            'id="planner-goal"',
            'id="planner-years"',
            'id="planner-monthly"',
            'id="planner-results"',
            'class="method-grid"',
            'class="risk-list"',
            'class="disclaimer"',
            'class="fold"',
            '查看说明',
            'class="alloc-bar"',
            'class="alloc-legend"',
            'class="gauge"',
            'class="gauge-pin"',
            'class="dividend-bars"',
            'class="dividend-col"',
            'class="boxplot-row"',
            'class="boxplot-track"',
            'class="box-whisker"',
            'class="box-box"',
            'class="box-median"',
            'class="year-columns"',
            'class="year-col"',
            'class="heatmap"',
            'class="heat-cell"',
            'class="spark"',
        ):
            self.assertIn(expected, page, expected)
        # 图表优先：长说明折叠进 details，图表与关键结论保留在正文
        self.assertGreaterEqual(page.count('<details class="fold'), 12)
        self.assertIn("查看说明：模型目标档位 vs 当前估值下 10 年预期明细表", page)
        self.assertIn("查看说明：持有 10 年完整预测明细表", page)
        self.assertIn("查看说明：真实估值快照完整表格", page)
        self.assertIn("查看说明：估值均值回归公式", page)
        self.assertIn("查看说明：估值三情景完整表格", page)
        self.assertIn("查看说明：三情景完整逐项表格", page)
        self.assertIn("查看说明：完整真实数据结论", page)
        self.assertIn("查看说明：10 年周期完整数据表", page)
        self.assertIn("查看说明：蒙特卡洛方法参数", page)
        # 不依赖外网 CDN / 外部脚本 / 外部样式
        self.assertNotIn("<script src=", page)
        self.assertNotIn("cdn.jsdelivr", page)
        self.assertNotIn("cdnjs.cloudflare", page)
        self.assertNotIn("unpkg.com", page)
        self.assertNotIn("fonts.googleapis.com", page)

    def test_required_sections_anchors_and_toc(self) -> None:
        page = self.page
        required_ids = (
            "overview",
            "models",
            "horizons",
            "horizon-1",
            "horizon-3",
            "horizon-5",
            "horizon-10",
            "valuation",
            "valuation-adjustment",
            "valuation-scenarios",
            "scenarios",
            "real-data",
            "cycle",
            "cycle-section",
            "gold",
            "hithink-market-section",
            "dividend-fund-section",
            "assumptions",
            "planner",
            "methodology",
            "forecast",
        )
        for anchor in required_ids:
            self.assertIn(f'id="{anchor}"', page, anchor)
        hrefs = set(re.findall(r'href="#([^"]+)"', page))
        ids = set(re.findall(r'\bid="([^"]+)"', page))
        self.assertEqual(sorted(hrefs - ids), [], "页面内锚点必须都有对应 id")
        for label in (
            "页面概览",
            "模型目标与预期",
            "1/3/5/10 年预测",
            "估值快照与回归",
            "估值三情景",
            "市场三情景",
            "真实数据结论",
            "10 年周期与回测",
            "黄金 5% 卫星",
            "目标规划计算器",
            "蒙特卡洛方法与声明",
        ):
            self.assertIn(label, page, label)

    def test_key_numbers_preserved_from_payload(self) -> None:
        page = self.page
        results = self.payload["models"]
        self.assertEqual(len(results), 5)
        for result in results:
            model = result["model"]
            self.assertIn(str(model["id"]), page)
            self.assertIn(str(model["name"]), page)
            target = float(model["target_annual_return"])
            self.assertIn(f"{target:g}%", page)
            for year in (1, 3, 5, 10):
                horizon = result["horizons"][str(year)]
                ann = horizon["annualized_return"]
                for key in ("p5", "p50", "p95"):
                    self.assertIn(_fmt_pct(ann.get(key), 1), page, f"{model['id']} {year} {key}")
            h10 = result["horizons"]["10"]
            probs = h10["target_probabilities"]
            for key in ("6%", "8%", "10%"):
                self.assertIn(_fmt_pct(probs.get(key), 1), page)
            below = h10.get("below_principal_probability", h10.get("loss_probability"))
            self.assertIn(_fmt_pct(below, 1), page)
            mdd = h10.get("max_drawdown", {})
            self.assertIn(_fmt_pct(mdd.get("p50"), 1), page)
            self.assertIn(_fmt_pct(mdd.get("p95"), 1), page)
            # 估值调整的 10 年调整值
            adj = (((result.get("valuation_adjustment") or {}).get("assets") or {}))
            if adj:
                first_adj = next(iter(adj.values()))
                self.assertIn(_fmt_signed((first_adj.get("adjustment_by_year") or {}).get("10"), 2), page)
        valuation = self.payload["valuation"]
        for code, info in valuation["indices"].items():
            self.assertIn(code, page)
            self.assertIn(str(info.get("index_name")), page)
            self.assertIn(str(info.get("label")), page)
        scenarios = self.payload["valuation_scenarios"]["modes"]
        for mode in ("base", "mean_reversion", "undervalued"):
            for row in scenarios[mode]["rows"]:
                self.assertIn(_fmt_pct(row["annualized_return"].get("p50"), 1), page)
                self.assertIn(_fmt_signed(row.get("portfolio_adjustment"), 2), page)
        for row in REAL_DATA_ROWS:
            self.assertIn(str(row["asset"]), page)
            self.assertIn(str(row["annualized_return"]), page)

    def test_existing_content_and_disclaimers_preserved(self) -> None:
        page = self.page
        for expected in (
            "前瞻预测 / 情景与概率",
            "2027-01-01",
            "10 年预测对假设高度敏感，不是承诺",
            "持有 10 年预测对比",
            "三情景结果",
            "不构成投资建议",
            "条件卫星状态",
            "低估→已触发",
            "真实数据结论",
            "科创50",
            "创业板指",
            "估值三情景敏感性",
            "真实数据核实：红利当前处于高估",
            "10 年周期视角",
            "黄金（518880）真实指标与相关性",
            "P(年化≥8%)",
            "美股不纳入均值回归",
            "included_in_mean_reversion=false",
            "仅红利/创业板/科创50",
            "不纳入机械估值均值回归",
            "模型目标档位 vs 当前估值下 10 年预期",
            "目标档位（命名/非承诺）",
            "当前估值 10 年中位",
            "P(≥目标档位)",
            "10 年末低于本金概率",
            "10 年真实回测年化",
            "目标档位 6% 只是命名/目标而非承诺",
            "目标档位 10% 只是命名/目标而非承诺",
            "顺风/低估情景下才接近目标",
            "3.5%",
            "10.3%",
            "021550.OF",
            "博时红利低波100 A",
            "930955.CSI",
            "29.78",
            "0.20%",
            "0.1068",
            "11.83%",
            "指数估值与分红",
            "有分红 · 股息率 4.90%",
            "不把 H30269 分位当成 930955 分位",
            "新浪财经 ↗",
            "蒙特卡洛方法与免责声明",
            "Student-t",
            "月度步长",
            "透明方法论",
            "风险提示",
        ):
            self.assertIn(expected, page, expected)
        # 风险提示与方法论逐条保留
        for note in self.payload.get("risk_notes") or []:
            snippet = str(note)[:24]
            self.assertIn(snippet, page)
        # 021550 专属区块中的真实数据/说明仍保留
        for expected in (
            "真实估值快照与均值回归说明",
            "估值均值回归调整",
            "红利高估核实",
            "黄金无 PE/PB 不参与估值均值回归",
            "黄金 5% 卫星仓位（518880）",
            "目标规划计算器",
            "每月定投",
        ):
            self.assertIn(expected, page, expected)

    def test_theme_mobile_and_responsive_css(self) -> None:
        page = self.page
        self.assertIn("prefers-color-scheme: dark", page)
        self.assertIn(":root[data-theme=\"dark\"]", page)
        self.assertIn("--accent:", page)
        self.assertIn("--radius", page)
        self.assertIn("--font-sans", page)
        self.assertIn("font-variant-numeric: tabular-nums", page)
        self.assertIn("--positive", page)
        self.assertIn("--negative", page)
        self.assertIn("--warn", page)
        self.assertIn("@media (max-width: 760px)", page)
        self.assertIn("@media (max-width: 480px)", page)
        self.assertIn("overflow-x: auto", page)
        self.assertIn("table-wrap", page)
        self.assertIn("min-width: 0", page)
        self.assertIn("max-width: 100%", page)

    def test_planner_script_syntax_and_no_external_script(self) -> None:
        page = self.page
        self.assertIn("function requiredMonthly", page)
        self.assertIn("function futureValue", page)
        self.assertIn("planner-model", page)
        # 默认服务端预渲染目标规划结果
        self.assertIn("元/月", page)
        self.assertIn("目标 1,000,000.00 元", page)
        _check_inline_scripts(self, page, "forecast")


class TestResearchPagesRedesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.research_md = (ROOT / "docs" / "research.md").read_text(encoding="utf-8")
        cls.rsi_md = (ROOT / "docs" / "rsi-research.md").read_text(encoding="utf-8")
        cls.arch_md = (ROOT / "docs" / "rsi-architecture.md").read_text(encoding="utf-8")
        cls.evolution = build_evolution_summary()
        cls.hithink_section = render_hithink_section_html()
        cls.cycle_analysis = build_cycle_analysis_for_test()
        cls.cycle_section = render_cycle_section_html(cls.cycle_analysis)
        cls.research_page = render_research_page(
            markdown_text=cls.research_md,
            data_note="数据截至 2026-12-31 的真实数据说明；仅研究演示，不构成投资建议。",
            cycle_section=cls.cycle_section,
            cycle_analysis=cls.cycle_analysis,
            hithink_section=cls.hithink_section,
            dividend_section='<section class="card" id="dividend-fund-section"><h2>红利默认标的：博时红利低波100 A（021550.OF）</h2><p>930955.CSI · 不把 H30269 分位当成 930955 分位</p></section>',
            forecast_note="前瞻预测 1/3/5/10 年、估值三情景与 10 年周期数据见 forecast.html。",
        )
        cls.rsi_page = render_rsi_research_page(
            markdown_text=cls.rsi_md,
            architecture_markdown=cls.arch_md,
            data_note="数据截至 2026-12-31 的真实数据说明；仅研究演示，不构成投资建议。",
            hithink_section=cls.hithink_section,
            extra_note="本页为 RSI（Recursive Self-Improvement）调研文档，非技术指标 RSI。",
            evolution=cls.evolution,
        )

    def _assert_report_shell(self, page: str, label: str) -> None:
        for expected in (
            "<!DOCTYPE html>",
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            'class="site-header"',
            'class="site-nav"',
            'data-theme-toggle',
            'class="site-footer"',
            'class="report-layout"',
            'class="report-sidebar"',
            'class="report-toc-box"',
            'class="report-toc-list"',
            'class="report-main"',
            'class="report-article"',
            'class="report-highlight"',
            'class="report-summary"',
            'class="report-callout',
            'class="table-wrap"',
            'class="disclaimer"',
        ):
            self.assertIn(expected, page, f"{label}: {expected}")
        self.assertNotIn("<script src=", page)
        self.assertIn("prefers-color-scheme: dark", page)
        self.assertIn("@media (max-width: 760px)", page)
        self.assertIn("overflow-x: auto", page)
        hrefs = set(re.findall(r'href="#([^"]+)"', page))
        ids = set(re.findall(r'\bid="([^"]+)"', page))
        self.assertEqual(sorted(hrefs - ids), [], f"{label} 页面内锚点必须都有对应 id")
        self.assertGreaterEqual(len(hrefs), 6, f"{label} 应有目录/章节导航")
        _check_inline_scripts(self, page, label)

    def test_research_page_structure_and_navigation(self) -> None:
        page = self.research_page
        self._assert_report_shell(page, "research")
        for expected in (
            "调研报告",
            "本页目录",
            "GitHub 基金组合相关项目调研",
            "调研日期 2026-12-31",
            "返回仪表盘",
            "前瞻预测",
            "RSI 调研",
            "仅用于研究学习，不构成投资建议",
            "历史业绩不代表未来",
            "数据说明与免责声明",
        ):
            self.assertIn(expected, page, expected)
        # 图表优先 + 折叠说明
        for expected in (
            'id="stars-chart"',
            'id="valuation-chart"',
            'id="cycle-charts"',
            'id="research-pipeline"',
            'class="gauge"',
            'class="dividend-bars"',
            'class="bar-chart"',
            'class="year-columns"',
            'class="heatmap"',
            'class="fold"',
            "查看说明：完整调研报告",
            "查看说明：10 年周期完整数据表",
            "查看说明：指数估值与分红完整明细表",
            "查看说明：红利默认标的 021550.OF 完整资料",
            "查看说明：完整数据说明与免责声明",
        ):
            self.assertIn(expected, page, expected)
        self.assertGreaterEqual(page.count('<details class="fold'), 5)
        # 额外区块仍保留并带原有锚点（折叠在 details 内）
        for anchor in ("cycle-section", "hithink-market-section", "dividend-fund-section", "forecast-link"):
            self.assertIn(f'id="{anchor}"', page, anchor)

    def test_research_content_and_numbers_preserved(self) -> None:
        page = self.research_page
        for expected in (
            "MrDujing/FundCombination",
            "tuzaizi8/asset-allocation-management",
            "axiaoxin-com/investool",
            "PyPortfolio/PyPortfolioOpt",
            "量化交易",
            "指标口径要透明",
            "实时行情/盘中估值抓取",
            "10 年周期视角",
            "2016-01 ~ 2026-12",
            "+5.07%",
            "+17.58%",
            "+11.30%",
            "-56.5%",
            "10a 长年化 +8.48%",
            "10c +13.92%",
            "10d +15.86%",
            "021550.OF",
            "930955",
            "930955.CSI",
            "84.3%/76.2%/72.7%",
            "PE 9.36/PB 0.79",
            "不把 H30269 分位当成 930955 分位",
            "指数估值与分红",
            "新浪财经 ↗",
            "红利默认标的",
        ):
            self.assertIn(expected, page, expected)

    def test_rsi_page_structure_architecture_and_real_results(self) -> None:
        page = self.rsi_page
        self._assert_report_shell(page, "rsi")
        for expected in (
            "RSI Research",
            "Recursive Self-Improvement",
            "不是技术指标 RSI",
            "报告目录",
            "真实运行结果总览",
            "架构说明",
            "决策账本",
            "证据门控",
            "隔离区",
            "版本",
            "真实运行结论",
            "lesson_equal_weight_all",
            "0.6452",
            "0.3968",
            "1.9043",
            "v0",
            "rejected",
            "approved",
            "quarantined",
            "回测/模拟推演",
            "不构成投资建议",
            "历史业绩不代表未来",
            "evolution_demo",
            "docs/rsi-architecture.md",
            "docs/rsi-research.md",
            "hash",
            "哈希链",
            "SHA-256",
            "2022-01-04",
            "2026-12-30",
        ):
            self.assertIn(expected, page, expected)
        self.assertIn('id="rsi-results"', page)
        self.assertIn('id="rsi-architecture"', page)
        for reason_probe in ("独立信号数", "覆盖市场状态数"):
            self.assertIn(reason_probe, page)
        # 图表优先：进化流程图 + 适应度曲线 SVG + 时间线 + 折叠长文
        for expected in (
            'id="evo-flow"',
            'class="evo-flow"',
            'class="evo-step"',
            'id="evo-fitness"',
            'class="mini-line-svg"',
            'polyline points=',
            'id="evo-timeline"',
            'class="timeline"',
            'id="rsi-lessons"',
            '查看说明：完整 RSI 调研报告',
            '查看说明：完整架构说明',
            '查看说明：Lessons 隔离区与证据门控明细',
            '查看说明：完整数据说明与免责声明',
        ):
            self.assertIn(expected, page, expected)
        self.assertGreaterEqual(page.count('<details class="fold'), 5)

    def test_rsi_research_content_preserved(self) -> None:
        page = self.rsi_page
        for expected in (
            "lobehub/awesome-rsi",
            "EvoMap/evolver",
            "ARSI-LAB/ARSI",
            "chrisworsey55/atlas-gic",
            "minihellboy/factorminer",
            "jiayx01/evostock-lab",
            "先定义可度量的目标函数与基线",
            "决策账本（append-only）是一切的地基",
            "经验资产化，但必须经过「隔离 → 证据门控 → 人工批准 → 晋升」",
            "防止过拟合与「数据窥探」",
            "安全边界：只研究/模拟盘，不下单；人工保留最终决策权",
            "P1 决策账本 + 评估器（MVP 核心）",
            "P4 报告/界面与可选 LLM 提案器",
            "不做（保持边界）",
            "49 测试",
            "决策账本（append-only）",
            "lessons.json",
            "min_signals",
            "require_out_of_sample",
            "meta_genome",
            "check_acceptance",
            "production.json",
            "versions/vN.json",
            "10 条 lesson",
        ):
            self.assertIn(expected, page, expected)
        # 原始文档标题与正文都在页面中
        for line in ("# 「自我进化（RSI）」基金投资系统调研", "# 基金组合自我进化（RSI）架构说明"):
            self.assertNotIn(line, page)  # markdown 标题标记不直接泄漏
        # 所有外部链接都有 noopener
        external_links = re.findall(r'<a href="https?://[^"]+"([^>]*)>', page)
        self.assertTrue(external_links)
        for attrs in external_links:
            self.assertIn('target="_blank"', attrs)
            self.assertIn('rel="noopener"', attrs)


def build_cycle_analysis_for_test():
    from fund_portfolio.history_cycle import build_cycle_analysis

    return build_cycle_analysis()


if __name__ == "__main__":
    unittest.main()
