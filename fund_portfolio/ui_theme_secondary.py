"""全站统一视觉系统：设计令牌、基础组件 CSS、主题切换与站点页头/页脚。

所有样式与脚本均内联输出，不依赖任何外网 CDN / 字体 / 图标库，保证 GitHub Pages 离线可渲染。
"""

from __future__ import annotations

import html

THEME_STORAGE_KEY = "fund-theme"

# 浅色主题（默认）：低饱和冷灰背景 + 深墨蓝文字 + 深青绿主强调色
LIGHT_TOKENS = """
  color-scheme: light;
  --bg: #f1f4f6;
  --bg-elev: #e7eef1;
  --surface: #ffffff;
  --surface-2: #f6f8fa;
  --surface-3: #eaf0f3;
  --border: #d9e2e8;
  --border-strong: #bfcbd5;
  --text: #0c1b29;
  --text-2: #2f4559;
  --muted: #5c6f80;
  --accent: #0d6e68;
  --accent-strong: #095550;
  --accent-contrast: #ffffff;
  --accent-soft: rgba(13, 110, 104, 0.11);
  --accent-soft-2: rgba(13, 110, 104, 0.06);
  --navy: #14324d;
  --positive: #117a4b;
  --positive-bg: rgba(17, 122, 75, 0.11);
  --negative: #c0382b;
  --negative-bg: rgba(192, 56, 43, 0.10);
  --warn: #94570a;
  --warn-bg: rgba(148, 87, 10, 0.11);
  --info: #1c5fa8;
  --info-bg: rgba(28, 95, 168, 0.10);
  --grid: #dfe6ec;
  --shadow-sm: 0 1px 2px rgba(12, 27, 41, 0.05);
  --shadow: 0 1px 2px rgba(12, 27, 41, 0.04), 0 14px 34px -18px rgba(12, 27, 41, 0.24);
  --shadow-lg: 0 28px 64px -28px rgba(12, 27, 41, 0.32);
  --radius-xs: 6px;
  --radius-sm: 9px;
  --radius: 14px;
  --radius-lg: 20px;
  --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans SC", "Noto Sans CJK SC", "Segoe UI", sans-serif;
  --font-mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
  --maxw: 1280px;
  --header-h: 62px;
  --ease: cubic-bezier(0.2, 0.7, 0.3, 1);
"""

DARK_TOKENS = """
  color-scheme: dark;
  --bg: #08111a;
  --bg-elev: #0d1823;
  --surface: #101d29;
  --surface-2: #0c1721;
  --surface-3: #172836;
  --border: #223546;
  --border-strong: #334b61;
  --text: #e8f0f6;
  --text-2: #b6c7d5;
  --muted: #8ea2b5;
  --accent: #55c2b7;
  --accent-strong: #7ad8ce;
  --accent-contrast: #051619;
  --accent-soft: rgba(85, 194, 183, 0.14);
  --accent-soft-2: rgba(85, 194, 183, 0.07);
  --navy: #9cc3e8;
  --positive: #56d38c;
  --positive-bg: rgba(86, 211, 140, 0.13);
  --negative: #f47b71;
  --negative-bg: rgba(244, 123, 113, 0.13);
  --warn: #f0b356;
  --warn-bg: rgba(240, 179, 86, 0.13);
  --info: #7db8f5;
  --info-bg: rgba(125, 184, 245, 0.13);
  --grid: #1d2e3f;
  --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.35);
  --shadow: 0 1px 2px rgba(0, 0, 0, 0.3), 0 18px 42px -22px rgba(0, 0, 0, 0.75);
  --shadow-lg: 0 32px 72px -30px rgba(0, 0, 0, 0.85);
"""

DESIGN_TOKENS_CSS = (
    ":root {\n"
    + LIGHT_TOKENS
    + "\n}\n:root[data-theme=\"dark\"] {\n"
    + DARK_TOKENS
    + "\n}\n@media (prefers-color-scheme: dark) {\n  :root:not([data-theme=\"light\"]) {\n"
    + DARK_TOKENS
    + "\n  }\n}\n"
)

# 公共基础组件（仪表盘与静态页共用；仪表盘后续可覆盖同名类）
SITE_BASE_CSS = r"""
*, *::before, *::after { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }
html:not([data-reduced-motion="true"]) { scroll-behavior: smooth; }
body {
  margin: 0;
  background:
    radial-gradient(1100px 520px at 88% -12%, var(--accent-soft-2), transparent 62%),
    radial-gradient(900px 480px at 0% 0%, var(--accent-soft-2), transparent 55%),
    var(--bg);
  color: var(--text);
  font-family: var(--font-sans);
  font-size: 14px;
  line-height: 1.65;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
  text-rendering: optimizeLegibility;
}
::selection { background: var(--accent-soft); color: var(--text); }
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; text-underline-offset: 2px; }
:where(a, button, input, select, textarea, summary, [tabindex]):focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: 6px;
}
h1, h2, h3, h4 { margin: 0; letter-spacing: -0.015em; color: var(--text); }
p { margin: 0 0 0.7em; }
p:last-child { margin-bottom: 0; }
code, pre, kbd, samp { font-family: var(--font-mono); }
code { font-size: 0.88em; color: var(--text-2); background: var(--surface-3); border-radius: 5px; padding: 1px 5px; }
pre { background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-sm); padding: 12px 14px; overflow-x: auto; font-size: 12.5px; line-height: 1.6; }
pre code { background: transparent; padding: 0; color: inherit; }
hr { border: 0; border-top: 1px solid var(--border); margin: 22px 0; }
.muted { color: var(--muted); }
.small { font-size: 11.5px; }
.num, .tabular { font-variant-numeric: tabular-nums; }
.pos { color: var(--positive); }
.neg { color: var(--negative); }
.hidden { display: none !important; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
.skip-link {
  position: fixed; left: 12px; top: 12px; z-index: 200; transform: translateY(-160%);
  background: var(--accent); color: var(--accent-contrast); padding: 8px 12px; border-radius: 8px;
  font-weight: 600; transition: transform 0.18s var(--ease);
}
.skip-link:focus { transform: translateY(0); }

/* 站点页头 */
.site-header {
  position: sticky; top: 0; z-index: 80;
  background: color-mix(in srgb, var(--surface) 88%, transparent);
  -webkit-backdrop-filter: saturate(150%) blur(14px);
  backdrop-filter: saturate(150%) blur(14px);
  border-bottom: 1px solid var(--border);
}
.site-header-inner {
  max-width: var(--maxw); margin: 0 auto; padding: 8px 20px;
  min-height: var(--header-h);
  display: flex; align-items: center; gap: 10px 18px; flex-wrap: wrap;
}
.site-brand { display: inline-flex; align-items: center; gap: 10px; color: var(--text); text-decoration: none; flex: none; }
.site-brand:hover { text-decoration: none; }
.brand-mark {
  width: 36px; height: 36px; border-radius: 11px; flex: none;
  display: grid; place-items: center;
  background: linear-gradient(145deg, var(--accent), var(--navy));
  color: #fff; box-shadow: 0 8px 18px -10px rgba(13, 110, 104, 0.8);
}
[data-theme="dark"] .brand-mark { color: #04191b; }
.brand-mark svg { width: 20px; height: 20px; }
.brand-text { display: flex; flex-direction: column; line-height: 1.2; }
.brand-text strong { font-size: 14px; letter-spacing: -0.01em; }
.brand-text small { color: var(--muted); font-size: 9.5px; letter-spacing: 0.08em; text-transform: uppercase; }
.site-nav {
  display: flex; align-items: center; gap: 2px; flex: 1 1 auto; min-width: 0;
  overflow-x: auto; scrollbar-width: none; -webkit-overflow-scrolling: touch;
}
.site-nav::-webkit-scrollbar { display: none; }
.site-nav a {
  flex: none; display: inline-flex; align-items: center; min-height: 36px;
  padding: 6px 11px; border-radius: 999px; color: var(--muted);
  font-size: 13px; font-weight: 500; white-space: nowrap; text-decoration: none;
  transition: background 0.16s var(--ease), color 0.16s var(--ease);
}
.site-nav a:hover { color: var(--text); background: var(--surface-2); text-decoration: none; }
.site-nav a.active { color: var(--accent); background: var(--accent-soft); font-weight: 650; }
.site-actions { display: inline-flex; align-items: center; gap: 6px; flex: none; margin-left: auto; }
.site-github {
  display: inline-flex; align-items: center; min-height: 36px; padding: 6px 11px;
  border-radius: 999px; color: var(--muted); font-size: 12.5px; font-weight: 500;
  border: 1px solid transparent;
}
.site-github:hover { color: var(--text); background: var(--surface-2); text-decoration: none; }
.theme-toggle {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  min-width: 38px; min-height: 36px; padding: 6px 10px; flex: none;
  border: 1px solid var(--border); border-radius: 999px;
  background: var(--surface); color: var(--text-2);
  font: inherit; font-size: 12px; font-weight: 600; cursor: pointer;
  transition: background 0.16s var(--ease), border-color 0.16s var(--ease), color 0.16s var(--ease);
}
.theme-toggle:hover { color: var(--text); border-color: var(--border-strong); background: var(--surface-2); }
.theme-toggle svg { width: 16px; height: 16px; }
.theme-toggle .icon-sun { display: none; }
[data-theme="dark"] .theme-toggle .icon-sun { display: block; }
[data-theme="dark"] .theme-toggle .icon-moon { display: none; }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) .theme-toggle .icon-sun { display: block; }
  :root:not([data-theme="light"]) .theme-toggle .icon-moon { display: none; }
}
.theme-toggle-label { display: none; }

.site-wrap, .wrap { max-width: var(--maxw); margin: 0 auto; padding: 22px 20px 64px; }
.site-footer {
  max-width: var(--maxw); margin: 0 auto; padding: 0 20px 36px;
  color: var(--muted); font-size: 11.5px; line-height: 1.7;
}
.site-footer-inner {
  border-top: 1px solid var(--border); padding-top: 16px;
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 24px;
}
.site-footer a { color: var(--muted); text-decoration: underline; text-underline-offset: 2px; }

/* 卡片 / 区块 */
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-sm);
  padding: 18px 20px;
  min-width: 0;
}
.card:hover { box-shadow: var(--shadow); }
.site-hero {
  position: relative; overflow: hidden;
  background:
    radial-gradient(760px 300px at 92% -30%, var(--accent-soft), transparent 65%),
    var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow);
  padding: 30px 30px 26px;
}
.site-hero::after {
  content: ""; position: absolute; inset: 0; pointer-events: none;
  background-image: linear-gradient(to right, var(--grid) 1px, transparent 1px), linear-gradient(to bottom, var(--grid) 1px, transparent 1px);
  background-size: 44px 44px; opacity: 0.16;
  -webkit-mask-image: linear-gradient(110deg, transparent 45%, #000 100%);
  mask-image: linear-gradient(110deg, transparent 45%, #000 100%);
}
.site-hero > * { position: relative; z-index: 1; }
.eyebrow {
  display: inline-flex; align-items: center; gap: 8px;
  color: var(--accent); font-size: 11.5px; font-weight: 700;
  letter-spacing: 0.1em; text-transform: uppercase; margin-bottom: 10px;
}
.eyebrow::before { content: ""; width: 18px; height: 2px; border-radius: 2px; background: var(--accent); }
.site-hero h1 { font-size: clamp(24px, 3.4vw, 34px); line-height: 1.22; letter-spacing: -0.025em; margin-bottom: 10px; }
.site-hero p { color: var(--muted); font-size: 14px; max-width: 78ch; }
.section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px 18px; flex-wrap: wrap; margin-bottom: 14px; }
.section-head h2 { display: flex; align-items: center; gap: 9px; font-size: 17px; line-height: 1.3; }
.section-head h2::before { content: ""; width: 3px; height: 1.05em; border-radius: 3px; background: var(--accent); flex: none; }
.section-head p { margin: 4px 0 0; color: var(--muted); font-size: 12px; line-height: 1.55; }
.section-title { margin: 30px 0 12px; font-size: 19px; letter-spacing: -0.02em; display: flex; align-items: center; gap: 10px; }
.section-title::before { content: ""; width: 4px; height: 1em; border-radius: 3px; background: var(--accent); flex: none; }
.doc-footer { color: var(--muted); font-size: 11.5px; line-height: 1.7; margin-top: 10px; }
.subsection-title { margin: 20px 0 9px; font-size: 14.5px; letter-spacing: -0.01em; }
.muted.small, .small.muted { font-size: 11.5px; }

/* 按钮 / 徽章 / 提示 */
.btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  min-height: 38px; border-radius: 10px; padding: 8px 14px;
  border: 1px solid transparent; background: var(--accent); color: var(--accent-contrast);
  font: inherit; font-size: 13px; font-weight: 650; line-height: 1.25; white-space: nowrap;
  text-decoration: none; cursor: pointer;
  box-shadow: 0 8px 18px -12px rgba(13, 110, 104, 0.9);
  transition: transform 0.14s var(--ease), filter 0.14s var(--ease), background 0.14s var(--ease), border-color 0.14s var(--ease);
}
.btn:hover { text-decoration: none; filter: brightness(1.06); transform: translateY(-1px); }
.btn:active { transform: translateY(0); }
.btn.ghost, .btn.secondary {
  background: var(--surface-2); color: var(--text); border-color: var(--border);
  box-shadow: none;
}
.btn.ghost:hover, .btn.secondary:hover { border-color: var(--accent); color: var(--accent); filter: none; }
.badge-row { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0; }
.badge {
  display: inline-flex; align-items: center; gap: 6px;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 999px;
  padding: 4px 11px; font-size: 11.5px; color: var(--muted); line-height: 1.5;
}
.note {
  border-radius: 12px; padding: 11px 14px; margin: 14px 0;
  background: var(--warn-bg); color: var(--warn);
  border: 1px solid color-mix(in srgb, var(--warn) 24%, transparent);
  font-size: 12.5px; line-height: 1.68;
}
.hero-actions { display: flex; flex-wrap: wrap; gap: 10px; margin: 18px 0 4px; }
.hero-actions .btn { min-height: 42px; padding: 10px 16px; font-size: 13.5px; }

/* 指标卡 */
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(168px, 1fr)); gap: 12px; margin: 16px 0; }
.stat {
  position: relative; overflow: hidden;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 14px 16px; box-shadow: var(--shadow-sm); min-width: 0;
}
.stat::before {
  content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 2px;
  background: linear-gradient(to bottom, var(--accent), transparent);
  opacity: 0.55;
}
.stat span { color: var(--muted); font-size: 11.5px; display: block; line-height: 1.45; }
.stat strong { display: block; margin-top: 2px; font-size: clamp(17px, 2vw, 21px); line-height: 1.3; font-variant-numeric: tabular-nums; letter-spacing: -0.02em; overflow-wrap: anywhere; }

/* 表格 */
.table-wrap {
  overflow-x: auto; -webkit-overflow-scrolling: touch;
  border: 1px solid var(--border); border-radius: 12px; margin-top: 10px;
  background: var(--surface); box-shadow: var(--shadow-sm);
  max-width: 100%;
}
table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
th, td { padding: 9px 12px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
th {
  position: sticky; top: 0; z-index: 1;
  background: var(--surface-2); color: var(--muted);
  font-weight: 650; font-size: 11.5px; white-space: nowrap;
}
tbody tr:nth-child(even) td { background: color-mix(in srgb, var(--surface-2) 55%, transparent); }
tbody tr:hover td { background: var(--accent-soft-2); }
tr:last-child td { border-bottom: none; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }

/* 文档页 */
.doc {
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-lg);
  padding: 30px 36px; box-shadow: var(--shadow);
}
.doc h1 { font-size: clamp(24px, 3vw, 31px); line-height: 1.25; margin: 0 0 16px; }
.doc h2 { font-size: 21px; margin: 32px 0 12px; padding-bottom: 8px; border-bottom: 1px solid var(--border); scroll-margin-top: 84px; }
.doc h3 { font-size: 16.5px; margin: 24px 0 9px; scroll-margin-top: 84px; }
.doc h4 { font-size: 14.5px; margin: 18px 0 7px; }
.doc p { margin: 10px 0; color: var(--text-2); }
.doc ul, .doc ol { padding-left: 22px; margin: 10px 0; color: var(--text-2); }
.doc li { margin: 5px 0; }
.doc li > p { margin: 4px 0; }
.doc strong { color: var(--text); }
.doc a { word-break: break-word; }
.doc blockquote {
  margin: 14px 0; padding: 10px 16px; border-left: 3px solid var(--accent);
  background: var(--surface-2); color: var(--muted); border-radius: 0 10px 10px 0;
}
.doc table { margin: 12px 0; }
.doc .table-wrap { margin: 14px 0; }
.doc img { max-width: 100%; height: auto; }

/* 前瞻页 tab / TOC */
.tabs { display: flex; flex-wrap: wrap; gap: 8px; margin: 16px 0 8px; }
.tabs a {
  display: inline-flex; align-items: center; min-height: 34px;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 999px;
  padding: 5px 13px; color: var(--text-2); text-decoration: none; font-size: 12.5px; font-weight: 600;
}
.tabs a:hover { border-color: var(--accent); color: var(--accent); text-decoration: none; }
.page-toc {
  display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 18px;
  padding: 10px 12px; background: var(--surface); border: 1px solid var(--border);
  border-radius: 12px; box-shadow: var(--shadow-sm);
}
.page-toc a {
  display: inline-flex; align-items: center; min-height: 30px; padding: 4px 10px;
  border-radius: 999px; color: var(--muted); font-size: 12px; font-weight: 500; white-space: nowrap;
}
.page-toc a:hover { background: var(--accent-soft); color: var(--accent); text-decoration: none; }
.page-toc-label { color: var(--muted); font-size: 11px; font-weight: 650; letter-spacing: 0.06em; text-transform: uppercase; align-self: center; padding: 0 4px; }

/* 指数估值与分红 / 红利基金 / 周期区块 */
.hithink-section, .dividend-fund-section, #cycle-section, #forecast-section, #screening-section, #evolution-section, #preference-section { scroll-margin-top: 84px; }
.hithink-section .hithink-table, .dividend-fund-section table, #cycle-section table { min-width: 680px; }
.hithink-section .sina-link {
  display: inline-flex; align-items: center; gap: 3px; font-weight: 650; white-space: nowrap;
  color: var(--accent); border-bottom: 1px dashed color-mix(in srgb, var(--accent) 45%, transparent);
}
.hithink-section .sina-link:hover { text-decoration: none; border-bottom-style: solid; }
.hithink-section .hithink-table td.wrap { white-space: normal; min-width: 170px; font-size: 11.5px; color: var(--muted); }
.hithink-note { line-height: 1.65; }
.hithink-details { margin-top: 12px; }
.hithink-details summary { cursor: pointer; color: var(--muted); font-size: 12px; }
.hithink-disclaimer { white-space: normal; line-height: 1.65; margin: 8px 0 0; }
.valuation-state {
  display: inline-flex; align-items: center; border-radius: 999px; padding: 2px 9px;
  font-size: 11.5px; font-weight: 650; line-height: 1.55; white-space: nowrap;
  background: var(--surface-3); color: var(--text-2);
}
.valuation-state[data-state="高估"] { background: var(--negative-bg); color: var(--negative); }
.valuation-state[data-state="低估"] { background: var(--positive-bg); color: var(--positive); }
.valuation-state[data-state="中性"] { background: var(--info-bg); color: var(--info); }
.valuation-state[data-state="待数据"], .valuation-state[data-state="pending_data"],
.valuation-state[data-state="not_applicable"] { background: var(--surface-3); color: var(--muted); }
.dividend-fund-section .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 12px 0; }
.dividend-fund-section .stat { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 11px 13px; box-shadow: none; }
.dividend-fund-section .stat span { display: block; color: var(--muted); font-size: 11.5px; }
.dividend-fund-section .stat strong { font-size: 16px; font-variant-numeric: tabular-nums; }
.dividend-fund-section .grid-two { display: grid; grid-template-columns: 1fr 1.18fr; gap: 18px; margin-top: 14px; }
.dividend-fund-section .subsection-title { margin: 16px 0 8px; font-size: 14.5px; }
.dividend-fund-section .card, .dividend-fund-section .stat { background: var(--surface); }

/* 首页模块 */
.feature-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 14px; margin-top: 20px; }
.feature-card {
  display: flex; flex-direction: column; gap: 10px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 18px 18px 16px; box-shadow: var(--shadow-sm); min-width: 0;
  transition: transform 0.18s var(--ease), box-shadow 0.18s var(--ease), border-color 0.18s var(--ease);
}
.feature-card:hover { transform: translateY(-2px); box-shadow: var(--shadow); border-color: var(--border-strong); }
.feature-card h3 { font-size: 15px; display: flex; align-items: center; gap: 9px; }
.feature-icon {
  width: 32px; height: 32px; border-radius: 10px; flex: none; display: grid; place-items: center;
  background: var(--accent-soft); color: var(--accent);
}
.feature-icon svg { width: 18px; height: 18px; }
.feature-card p { color: var(--muted); font-size: 12.5px; margin: 0; flex: 1; line-height: 1.65; }
.feature-card .btn { align-self: flex-start; margin-top: 2px; }
.two-col { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; }
.mini-range-svg { display: block; width: 100%; height: auto; }

@media (max-width: 900px) {
  .two-col { grid-template-columns: 1fr; }
  .dividend-fund-section .grid-two { grid-template-columns: 1fr; }
}
@media (max-width: 720px) {
  .site-header-inner { padding: 8px 12px; gap: 6px 10px; }
  .site-brand { flex: 1 1 auto; }
  .brand-text small { display: none; }
  .site-nav { order: 3; width: 100%; flex: 1 0 100%; padding-bottom: 2px; }
  .site-nav a { min-height: 40px; padding: 6px 10px; font-size: 12.5px; }
  .site-github { display: none; }
  .theme-toggle { min-height: 40px; }
  .site-wrap, .wrap { padding: 14px 12px 44px; }
  .site-footer { padding: 0 12px 28px; }
  .site-hero { padding: 20px 16px 18px; border-radius: var(--radius); }
  .site-hero p { font-size: 13px; }
  .card { padding: 15px 14px; border-radius: var(--radius); }
  .doc { padding: 20px 16px; border-radius: var(--radius); }
  .section-title { font-size: 17px; margin-top: 24px; }
  .stats { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .stat { padding: 12px 12px 12px 14px; }
  .hero-actions .btn { flex: 1 1 auto; }
  .tabs a { min-height: 40px; }
  .page-toc { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
  .page-toc::-webkit-scrollbar { display: none; }
  .page-toc a { flex: none; }
  .table-wrap { border-radius: 10px; }
  table { font-size: 12px; }
  th, td { padding: 8px 10px; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: 0.001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.001ms !important;
    scroll-behavior: auto !important;
  }
}
"""

THEME_EARLY_SCRIPT = (
    "<script>(function(){try{var t=localStorage.getItem(\"fund-theme\");"
    "if(t===\"dark\"||t===\"light\")document.documentElement.setAttribute(\"data-theme\",t);"
    "}catch(e){}})();</script>"
)

THEME_TOGGLE_SCRIPT = r"""
<script>
(function () {
  'use strict';
  var KEY = 'fund-theme';
  function systemTheme() {
    return (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) ? 'dark' : 'light';
  }
  function currentTheme() {
    var attr = document.documentElement.getAttribute('data-theme');
    return (attr === 'dark' || attr === 'light') ? attr : systemTheme();
  }
  function syncButtons(theme) {
    var buttons = document.querySelectorAll('[data-theme-toggle]');
    Array.prototype.forEach.call(buttons, function (button) {
      button.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
      button.setAttribute('aria-label', theme === 'dark' ? '切换为浅色主题' : '切换为深色主题');
      button.setAttribute('title', theme === 'dark' ? '切换为浅色主题' : '切换为深色主题');
      var label = button.querySelector('.theme-toggle-label');
      if (label) label.textContent = theme === 'dark' ? '浅色' : '深色';
    });
  }
  function applyTheme(theme, persist) {
    document.documentElement.setAttribute('data-theme', theme);
    if (persist) {
      try { localStorage.setItem(KEY, theme); } catch (e) { /* 无痕模式忽略 */ }
    }
    syncButtons(theme);
  }
  Array.prototype.forEach.call(document.querySelectorAll('[data-theme-toggle]'), function (button) {
    button.addEventListener('click', function () {
      applyTheme(currentTheme() === 'dark' ? 'light' : 'dark', true);
    });
  });
  syncButtons(currentTheme());
  if (window.matchMedia) {
    var media = window.matchMedia('(prefers-color-scheme: dark)');
    var onChange = function () {
      var stored = null;
      try { stored = localStorage.getItem(KEY); } catch (e) { /* ignore */ }
      if (stored !== 'dark' && stored !== 'light') syncButtons(currentTheme());
    };
    if (media.addEventListener) media.addEventListener('change', onChange);
    else if (media.addListener) media.addListener(onChange);
  }
})();
</script>
"""

BRAND_MARK_SVG = (
    '<span class="brand-mark" aria-hidden="true">'
    '<svg viewBox="0 0 24 24" fill="none">'
    '<path d="M3 17.5 8.2 11l3.6 2.8L17 6.5l4 4.2" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
    '<path d="M3 21h18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" opacity=".55"/>'
    "</svg></span>"
)

THEME_TOGGLE_BUTTON = (
    '<button type="button" class="theme-toggle" data-theme-toggle aria-pressed="false" aria-label="切换深色/浅色主题" title="切换深色/浅色主题">'
    '<svg class="icon-moon" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>'
    '<svg class="icon-sun" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="4" stroke="currentColor" stroke-width="1.8"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>'
    '<span class="theme-toggle-label">深色</span>'
    "</button>"
)

NAV_LINKS = (
    ("index.html", "首页"),
    ("dashboard.html", "仪表盘"),
    ("forecast.html", "前瞻预测"),
    ("research.html", "调研报告"),
    ("rsi-research.html", "RSI 调研"),
)


def site_nav(active: str = "") -> str:
    """统一站点页头（含品牌、导航与主题切换）。"""
    links = []
    for href, label in NAV_LINKS:
        cls = ' class="active" aria-current="page"' if href == active else ""
        links.append(f'<a{cls} href="{href}">{label}</a>')
    links.append(
        '<a href="https://github.com/DaPenggg/fund-investment" target="_blank" rel="noopener">GitHub ↗</a>'
    )
    return (
        '<header class="site-header">'
        '<div class="site-header-inner">'
        f'<a class="site-brand" href="index.html">{BRAND_MARK_SVG}'
        '<span class="brand-text"><strong>基金投资研究</strong><small>Fund Research Terminal</small></span></a>'
        '<nav class="site-nav" aria-label="站点导航">' + "".join(links) + "</nav>"
        '<div class="site-actions">' + THEME_TOGGLE_BUTTON + "</div>"
        "</div></header>"
    )


def site_footer(extra: str = "") -> str:
    note = extra or "本地优先 · 纯 Python 标准库 · 离线可复现"
    return (
        '<footer class="site-footer"><div class="site-footer-inner">'
        f"<span>{html.escape(note)}</span>"
        "<span>仅研究演示，不构成投资建议；历史业绩不代表未来。数据截至 2026-12-31。</span>"
        "</div></footer>"
    )


def theme_head_assets() -> str:
    """供静态页 <head> 内联：设计令牌 + 基础样式 + 主题预加载脚本。"""
    return (
        "<style>"
        + DESIGN_TOKENS_CSS
        + SITE_BASE_CSS
        + "</style>\n"
        + THEME_EARLY_SCRIPT
    )


def page_toc(items: list[tuple[str, str]]) -> str:
    if not items:
        return ""
    links = "".join(f'<a href="#{html.escape(anchor)}">{html.escape(label)}</a>' for anchor, label in items)
    return '<nav class="page-toc" aria-label="本页目录"><span class="page-toc-label">本页目录</span>' + links + "</nav>"


# ---------------------------------------------------------------------------
# 前瞻预测 / 调研报告二级页扩展样式（与 item 21 的 site_ui 设计令牌对齐）
# ---------------------------------------------------------------------------

SECONDARY_CSS = r"""
/* 通用补充 */
.page-toc-label { flex: none; white-space: nowrap; }
.disclaimer { color: var(--muted); font-size: 11.5px; line-height: 1.75; margin: 14px 0 0; }
.inline-note { border-radius: 12px; padding: 10px 14px; margin: 12px 0; background: var(--info-bg); color: var(--info); border: 1px solid color-mix(in srgb, var(--info) 24%, transparent); font-size: 12.5px; line-height: 1.68; }
.chart-panel { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 18px; box-shadow: var(--shadow-sm); margin: 12px 0; min-width: 0; }
.chart-panel h3, .chart-panel h4 { font-size: 14px; margin: 0 0 4px; }
.chart-panel .chart-sub { color: var(--muted); font-size: 11.5px; margin: 0 0 12px; line-height: 1.6; }
.chart-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; margin: 12px 0; }
.chart-block { min-width: 0; }
.chart-legend { display: flex; flex-wrap: wrap; gap: 8px 14px; color: var(--muted); font-size: 11px; margin: 8px 0 0; }
.legend-item { display: inline-flex; align-items: center; gap: 6px; }
.legend-dot { width: 9px; height: 9px; border-radius: 999px; display: inline-block; flex: none; }
.swatch { background: var(--accent); }
.swatch.pos { background: var(--positive); }
.swatch.neg { background: var(--negative); }
.swatch.info { background: var(--info); }
.swatch.warn { background: var(--warn); }
.swatch.alt { background: var(--info); opacity: .62; }
.grid-two { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.18fr); gap: 18px; align-items: start; }
.grid-two > * { min-width: 0; }
.subsection { margin-top: 18px; scroll-margin-top: 84px; }
.section-anchor { scroll-margin-top: 84px; }
.dot-sep { color: var(--border-strong); margin: 0 4px; }
.text-warn { color: var(--warn); }
.text-pos { color: var(--positive); }
.text-neg { color: var(--negative); }
.text-info { color: var(--info); }

/* 概率条 / 区间条 / 柱状图 */
.prob-row { display: grid; grid-template-columns: 92px minmax(0, 1fr) 56px; align-items: center; gap: 10px; margin: 7px 0; font-size: 12px; }
.prob-label { color: var(--muted); font-size: 11.5px; line-height: 1.35; }
.prob-track { position: relative; height: 8px; border-radius: 999px; background: var(--surface-3); overflow: hidden; min-width: 60px; }
.prob-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--info)); }
.prob-fill.pos { background: linear-gradient(90deg, var(--positive), var(--accent)); }
.prob-fill.neg { background: linear-gradient(90deg, var(--negative), var(--warn)); }
.prob-fill.warn { background: linear-gradient(90deg, var(--warn), var(--negative)); }
.prob-fill.info { background: linear-gradient(90deg, var(--info), var(--accent)); }
.prob-value { text-align: right; font-variant-numeric: tabular-nums; font-weight: 650; font-size: 11.5px; white-space: nowrap; }

.range-row { display: grid; grid-template-columns: 76px minmax(0, 1fr) 108px; gap: 10px; align-items: center; margin: 7px 0; font-size: 11.5px; }
.range-track { position: relative; height: 10px; border-radius: 999px; background: var(--surface-3); min-width: 70px; }
.range-fill { position: absolute; top: 0; bottom: 0; border-radius: 999px; background: linear-gradient(90deg, var(--accent-soft), var(--accent)); opacity: .92; }
.range-marker { position: absolute; top: -3px; width: 3px; height: 16px; border-radius: 2px; background: var(--text); transform: translateX(-50%); box-shadow: 0 0 0 2px var(--surface); }
.range-zero { position: absolute; top: -4px; bottom: -4px; width: 1px; background: var(--border-strong); }
.range-values { text-align: right; font-variant-numeric: tabular-nums; color: var(--text-2); white-space: nowrap; }

.bar-chart { display: flex; flex-direction: column; gap: 10px; margin: 12px 0; }
.bar-item { display: grid; grid-template-columns: minmax(118px, 160px) minmax(0, 1fr) auto; gap: 10px; align-items: center; font-size: 12px; }
.bar-name { font-weight: 600; line-height: 1.35; overflow-wrap: anywhere; }
.bar-name small { display: block; color: var(--muted); font-weight: 400; font-size: 10.5px; }
.bar-pair { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.bar-track { height: 7px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
.bar-fill { height: 100%; border-radius: 999px; background: var(--accent); max-width: 100%; }
.bar-fill.pos { background: linear-gradient(90deg, var(--positive), var(--accent)); }
.bar-fill.neg { background: linear-gradient(90deg, var(--negative), var(--warn)); }
.bar-fill.alt { background: var(--info); opacity: .72; }
.bar-fill.warn { background: var(--warn); }
.bar-values { display: flex; flex-direction: column; gap: 2px; align-items: flex-end; font-variant-numeric: tabular-nums; font-size: 11px; color: var(--text-2); white-space: nowrap; }

/* 模型卡片 */
.model-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; margin: 14px 0 18px; }
.model-card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 16px 14px; box-shadow: var(--shadow-sm); display: flex; flex-direction: column; gap: 10px; min-width: 0; transition: box-shadow .18s var(--ease), border-color .18s var(--ease); }
.model-card:hover { box-shadow: var(--shadow); border-color: var(--border-strong); }
.model-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.model-id { font-size: 11.5px; font-weight: 750; color: var(--accent); letter-spacing: .06em; }
.model-name { font-size: 15px; font-weight: 650; line-height: 1.35; margin-top: 2px; }
.model-meta { color: var(--muted); font-size: 11.5px; line-height: 1.55; }
.model-badge { display: inline-flex; align-items: center; border-radius: 999px; padding: 3px 9px; background: var(--accent-soft); color: var(--accent); font-size: 11px; font-weight: 650; white-space: nowrap; flex: none; }
.model-badge.warn { background: var(--warn-bg); color: var(--warn); }
.model-badge.info { background: var(--info-bg); color: var(--info); }
.model-badge.neutral { background: var(--surface-3); color: var(--text-2); }
.model-kpis { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.model-kpi { background: var(--surface-2); border-radius: 10px; padding: 8px 10px; min-width: 0; }
.model-kpi span { display: block; color: var(--muted); font-size: 10.5px; line-height: 1.4; }
.model-kpi strong { display: block; font-size: 16px; line-height: 1.3; font-variant-numeric: tabular-nums; letter-spacing: -.01em; overflow-wrap: anywhere; }
.model-kpi small { display: block; color: var(--muted); font-size: 10.5px; line-height: 1.4; }
.model-summary { color: var(--muted); font-size: 11.5px; line-height: 1.62; margin: 0; }
.model-backtest { display: flex; flex-wrap: wrap; gap: 6px; font-size: 11px; color: var(--muted); }
.model-backtest span { background: var(--surface-2); border: 1px solid var(--border); border-radius: 6px; padding: 2px 6px; }
.model-backtest strong { color: var(--text-2); font-variant-numeric: tabular-nums; }

/* 估值 / 情景卡片 */
.valuation-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin: 12px 0 16px; }
.valuation-card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; box-shadow: var(--shadow-sm); min-width: 0; display: flex; flex-direction: column; gap: 7px; }
.valuation-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.valuation-card-head strong { font-size: 13px; line-height: 1.35; }
.valuation-card-head small { display: block; color: var(--muted); font-size: 10.5px; margin-top: 2px; }
.valuation-card .valuation-meta { color: var(--muted); font-size: 11px; line-height: 1.5; }
.percentile-bar { position: relative; height: 8px; border-radius: 999px; background: linear-gradient(90deg, var(--positive-bg), var(--surface-3), var(--negative-bg)); overflow: hidden; }
.percentile-bar .p-fill { position: absolute; top: 0; bottom: 0; border-radius: 999px; }
.percentile-bar .p-fill.高估 { background: var(--negative); opacity: .8; }
.percentile-bar .p-fill.低估 { background: var(--positive); opacity: .85; }
.percentile-bar .p-fill.中性 { background: var(--info); opacity: .8; }
.percentile-bar .p-fill.pending { background: var(--border-strong); opacity: .6; }
.percentile-bar .p-mid { position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: var(--border-strong); opacity: .65; }

.scenario-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 12px 0 16px; }
.scenario-card { background: var(--surface); border: 1px solid var(--border); border-top: 3px solid var(--accent); border-radius: 12px; padding: 12px 14px; box-shadow: var(--shadow-sm); min-width: 0; }
.scenario-card.bull { border-top-color: var(--positive); }
.scenario-card.base { border-top-color: var(--info); }
.scenario-card.bear { border-top-color: var(--negative); }
.scenario-card h4 { font-size: 13px; margin: 0 0 2px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.scenario-card .scenario-sub { color: var(--muted); font-size: 10.5px; margin: 0 0 8px; }
.scenario-card .scenario-main { font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; letter-spacing: -.02em; line-height: 1.2; }
.scenario-card .scenario-main small { font-size: 11px; color: var(--muted); font-weight: 500; }
.scenario-rows { margin-top: 9px; border-top: 1px dashed var(--border); padding-top: 7px; display: flex; flex-direction: column; gap: 4px; }
.scenario-row { display: flex; justify-content: space-between; gap: 8px; font-size: 11.5px; color: var(--muted); }
.scenario-row strong { color: var(--text-2); font-variant-numeric: tabular-nums; font-weight: 650; }

.mode-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 12px 0; }
.mode-card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; box-shadow: var(--shadow-sm); min-width: 0; display: flex; flex-direction: column; gap: 8px; }
.mode-card.base { border-left: 3px solid var(--info); }
.mode-card.mean_reversion { border-left: 3px solid var(--warn); }
.mode-card.undervalued { border-left: 3px solid var(--positive); }
.mode-card h4 { font-size: 12.5px; line-height: 1.4; margin: 0; }
.mode-card .mode-model { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; padding-top: 6px; border-top: 1px dashed var(--border); font-size: 11.5px; }
.mode-card .mode-model:first-of-type { border-top: 0; padding-top: 0; }
.mode-card .mode-model strong { font-variant-numeric: tabular-nums; white-space: nowrap; }

/* 预测页顶部与目录 */
.forecast-hero .hero-title-row { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 12px; }
.forecast-hero h1 { font-size: clamp(25px, 3.6vw, 36px); }
.forecast-hero .hero-sub { color: var(--muted); font-size: 13px; max-width: 84ch; margin: 6px 0 0; }
.hero-meta { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.hero-meta .badge strong { color: var(--text-2); font-weight: 650; }

/* 目标规划计算器 */
.planner-card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 18px 20px; box-shadow: var(--shadow-sm); }
.planner-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; align-items: end; }
.field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.field span, .field label { color: var(--muted); font-size: 11.5px; font-weight: 600; }
.field input, .field select {
  width: 100%; min-height: 38px; border: 1px solid var(--border); border-radius: 9px;
  background: var(--surface-2); color: var(--text); padding: 7px 10px; font: inherit; font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.field input:focus, .field select:focus { outline: 2px solid var(--accent); outline-offset: 1px; border-color: var(--accent); }
.planner-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 12px; }
.planner-results { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-top: 14px; }
.planner-result { background: var(--surface-2); border: 1px solid var(--border); border-radius: 11px; padding: 10px 12px; }
.planner-result span { display: block; color: var(--muted); font-size: 11px; }
.planner-result strong { display: block; font-size: 17px; font-variant-numeric: tabular-nums; line-height: 1.35; overflow-wrap: anywhere; }
.planner-result small { display: block; color: var(--muted); font-size: 10.5px; line-height: 1.45; }
.planner-note { color: var(--muted); font-size: 11.5px; line-height: 1.65; margin: 12px 0 0; }

/* 风险清单 / 方法 */
.method-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 10px 0 14px; }
.method-item { background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; min-width: 0; }
.method-item span { display: block; color: var(--muted); font-size: 11px; }
.method-item strong { display: block; font-size: 14px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.risk-list { margin: 10px 0 0; padding-left: 20px; color: var(--text-2); font-size: 12.5px; line-height: 1.72; }
.risk-list li { margin: 5px 0; }
.risk-list li::marker { color: var(--warn); }

/* 调研报告页 */
.report-layout { display: grid; grid-template-columns: 232px minmax(0, 1fr); gap: 22px; align-items: start; }
.report-sidebar { position: sticky; top: 82px; max-height: calc(100vh - 104px); overflow: auto; display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.report-toc-box { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 12px; box-shadow: var(--shadow-sm); font-size: 12px; min-width: 0; max-width: 100%; }
.report-toc-title { color: var(--muted); font-size: 10.5px; font-weight: 750; letter-spacing: .08em; text-transform: uppercase; margin: 0 0 8px; padding: 0 4px; }
.report-toc-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 1px; }
.report-toc-list a { display: block; padding: 5px 8px; border-radius: 7px; color: var(--text-2); font-size: 12px; line-height: 1.45; text-decoration: none; }
.report-toc-list a:hover { background: var(--accent-soft); color: var(--accent); text-decoration: none; }
.report-toc-list .toc-sub a { padding-left: 17px; color: var(--muted); font-size: 11.5px; }
.report-toc-links { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--border); }
.report-toc-links a { display: inline-flex; align-items: center; padding: 4px 9px; border-radius: 999px; background: var(--surface-2); border: 1px solid var(--border); color: var(--muted); font-size: 11px; text-decoration: none; }
.report-toc-links a:hover { color: var(--accent); border-color: var(--accent); }
.report-main { min-width: 0; display: flex; flex-direction: column; gap: 18px; }
.report-article { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-lg); padding: 30px 36px; box-shadow: var(--shadow); min-width: 0; }
.report-article > :first-child { margin-top: 0; }
.report-article h1 { font-size: clamp(23px, 2.9vw, 30px); line-height: 1.28; margin: 0 0 12px; letter-spacing: -.022em; }
.report-article h2 { font-size: 20px; margin: 30px 0 12px; padding-bottom: 8px; border-bottom: 1px solid var(--border); scroll-margin-top: 84px; }
.report-article h3 { font-size: 16px; margin: 22px 0 8px; scroll-margin-top: 84px; }
.report-article h4 { font-size: 14px; margin: 18px 0 6px; }
.report-article p { color: var(--text-2); line-height: 1.75; }
.report-article ul, .report-article ol { color: var(--text-2); padding-left: 22px; line-height: 1.75; }
.report-article li { margin: 5px 0; }
.report-article li > ul, .report-article li > ol { margin: 4px 0; }
.report-article li > p { margin: 4px 0; }
.report-article strong { color: var(--text); }
.report-article blockquote { margin: 14px 0; padding: 10px 16px; border-left: 3px solid var(--accent); background: var(--surface-2); color: var(--text-2); border-radius: 0 10px 10px 0; }
.report-article blockquote p { margin: 0; }
.report-article code { word-break: break-word; overflow-wrap: anywhere; }
.report-article p, .report-article li, .report-article td, .report-article th, .report-article blockquote { overflow-wrap: anywhere; }
.report-article li a, .report-article p a { word-break: break-all; }
.report-article pre { margin: 12px 0; }
.report-article hr { margin: 22px 0; }
.report-article .table-wrap { margin: 14px 0; }
.report-article a { word-break: break-word; }
.report-meta { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 14px; }
.report-meta .badge { background: var(--surface-2); }
.report-summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 16px 0 4px; }
.report-highlight { background: linear-gradient(120deg, var(--accent-soft-2), transparent 75%), var(--surface); border: 1px solid color-mix(in srgb, var(--accent) 26%, var(--border)); border-left: 3px solid var(--accent); border-radius: 12px; padding: 13px 16px; margin: 14px 0; color: var(--text-2); font-size: 13px; line-height: 1.72; }
.report-highlight strong { color: var(--text); }
.report-callout { border-radius: 12px; padding: 11px 14px; margin: 14px 0; font-size: 12.5px; line-height: 1.7; border: 1px solid transparent; }
.report-callout.info { background: var(--info-bg); color: var(--info); border-color: color-mix(in srgb, var(--info) 24%, transparent); }
.report-callout.warn { background: var(--warn-bg); color: var(--warn); border-color: color-mix(in srgb, var(--warn) 24%, transparent); }
.report-callout.pos { background: var(--positive-bg); color: var(--positive); border-color: color-mix(in srgb, var(--positive) 24%, transparent); }
.report-section-label { display: inline-flex; align-items: center; gap: 8px; color: var(--accent); font-size: 11px; font-weight: 750; letter-spacing: .1em; text-transform: uppercase; margin-bottom: 8px; }
.report-section-label::before { content: ""; width: 16px; height: 2px; border-radius: 2px; background: var(--accent); }
.report-divider { border: 0; border-top: 1px dashed var(--border); margin: 26px 0; }
.quote-link { color: var(--muted); font-size: 11.5px; }
.citation-list { color: var(--muted); font-size: 11.5px; line-height: 1.75; }
.kpi-inline { display: inline-flex; align-items: baseline; gap: 4px; font-variant-numeric: tabular-nums; }

/* 图表优先：折叠说明 details */
details.fold {
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  padding: 10px 14px; margin: 12px 0; box-shadow: var(--shadow-sm); min-width: 0;
}
details.fold > summary {
  cursor: pointer; font-weight: 650; font-size: 12.5px; color: var(--text-2);
  list-style: none; display: flex; align-items: center; gap: 8px; min-height: 28px; line-height: 1.5;
}
details.fold > summary::-webkit-details-marker { display: none; }
details.fold > summary::before {
  content: "▸"; color: var(--accent); font-size: 12px; flex: none;
  transition: transform 0.16s var(--ease);
}
details.fold[open] > summary::before { transform: rotate(90deg); }
details.fold[open] > summary { margin-bottom: 10px; border-bottom: 1px dashed var(--border); padding-bottom: 8px; }
details.fold > summary .fold-hint { color: var(--muted); font-weight: 400; font-size: 10.5px; margin-left: auto; white-space: nowrap; }
details.fold .fold-body { min-width: 0; }
details.fold.hero-details { background: var(--surface); }
details.fold > .card { border: 0; box-shadow: none; padding: 0; background: transparent; }
details.fold > .card:hover { box-shadow: none; }

/* 迷你 KPI 图 */
.stat .spark { display: flex; align-items: flex-end; gap: 2px; height: 16px; margin-top: 6px; opacity: .85; }
.stat .spark i { display: block; width: 5px; border-radius: 2px 2px 0 0; background: var(--accent); opacity: .65; }
.stat .spark i:nth-child(2n) { opacity: .9; }
.stat .spark i:nth-child(3n) { background: var(--info); }

/* 模型配置堆叠条形图 */
.alloc-block { display: flex; flex-direction: column; gap: 4px; }
.alloc-bar { display: flex; height: 11px; border-radius: 999px; overflow: hidden; background: var(--surface-3); gap: 1px; }
.alloc-seg { display: block; height: 100%; min-width: 2px; }
.alloc-seg.c0 { background: var(--accent); }
.alloc-seg.c1 { background: var(--info); }
.alloc-seg.c2 { background: var(--warn); }
.alloc-seg.c3 { background: #7c5cff; }
.alloc-seg.c4 { background: var(--negative); }
.alloc-seg.c5 { background: var(--muted); }
.alloc-legend { display: flex; flex-wrap: wrap; gap: 3px 10px; font-size: 10.5px; color: var(--muted); line-height: 1.5; }
.alloc-legend span { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; }
.alloc-legend i { width: 8px; height: 8px; border-radius: 2px; display: inline-block; flex: none; }
.alloc-legend i.c0 { background: var(--accent); } .alloc-legend i.c1 { background: var(--info); }
.alloc-legend i.c2 { background: var(--warn); } .alloc-legend i.c3 { background: #7c5cff; }
.alloc-legend i.c4 { background: var(--negative); } .alloc-legend i.c5 { background: var(--muted); }

/* 估值分位刻度：低估/中性/高估区带 + 当前指针 */
.gauge { position: relative; height: 12px; border-radius: 999px; border: 1px solid var(--border); overflow: hidden;
  background: linear-gradient(90deg, var(--positive-bg) 0 30%, var(--surface-3) 30% 70%, var(--negative-bg) 70% 100%); }
.gauge-pin { position: absolute; top: -4px; width: 4px; height: 20px; border-radius: 2px; background: var(--text); transform: translateX(-50%); box-shadow: 0 0 0 2px var(--surface); }
.gauge-pin::after { content: ""; position: absolute; left: 50%; top: -4px; transform: translateX(-50%); border: 4px solid transparent; border-top-color: var(--text); }
.gauge-labels { display: flex; justify-content: space-between; color: var(--muted); font-size: 10px; margin-top: 5px; }
.gauge-wrap { padding-top: 4px; }

/* 股息率柱状图 */
.dividend-bars { display: flex; align-items: flex-end; gap: 10px; height: 132px; padding: 6px 4px 0; overflow-x: auto; max-width: 100%; }
.dividend-col { flex: 1 0 50px; min-width: 44px; max-width: 92px; height: 100%; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; gap: 4px; }
.dividend-col .dv-value { font-size: 10.5px; font-variant-numeric: tabular-nums; color: var(--text-2); font-weight: 600; }
.dividend-col .dv-bar { width: 58%; min-width: 16px; border-radius: 5px 5px 0 0; background: linear-gradient(180deg, var(--accent), var(--accent-strong)); min-height: 4px; }
.dividend-col.muted .dv-bar { background: var(--border-strong); }
.dividend-col .dv-label { font-size: 10px; color: var(--muted); text-align: center; line-height: 1.3; overflow-wrap: anywhere; }

/* 前瞻预测箱线图（p5/p25/p50/p75/p95） */
.boxplot-row { display: grid; grid-template-columns: minmax(74px, 118px) minmax(0, 1fr) 118px; gap: 10px; align-items: center; margin: 8px 0; font-size: 11.5px; }
.boxplot-track { position: relative; height: 24px; background: var(--surface-2); border: 1px solid var(--border); border-radius: 6px; overflow: hidden; }
.box-whisker { position: absolute; top: 50%; height: 2px; background: var(--border-strong); transform: translateY(-50%); }
.box-whisker::before, .box-whisker::after { content: ""; position: absolute; top: -4px; width: 2px; height: 10px; background: var(--border-strong); }
.box-whisker::before { left: 0; } .box-whisker::after { right: 0; }
.box-box { position: absolute; top: 5px; height: 12px; border-radius: 3px; background: var(--accent-soft); border: 1px solid var(--accent); }
.box-median { position: absolute; top: 2px; width: 3px; height: 18px; border-radius: 2px; background: var(--text); transform: translateX(-50%); }
.box-zero { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--border-strong); }
.boxplot-values { text-align: right; font-variant-numeric: tabular-nums; color: var(--text-2); white-space: nowrap; font-size: 11px; }

/* 相关性热力图 */
.heatmap { display: grid; grid-template-columns: repeat(auto-fit, minmax(96px, 1fr)); gap: 6px; }
.heat-cell { border-radius: 9px; border: 1px solid var(--border); padding: 8px 8px; text-align: center; min-width: 0; background: var(--surface-2); }
.heat-cell .h-label { display: block; color: var(--muted); font-size: 10.5px; line-height: 1.35; overflow-wrap: anywhere; }
.heat-cell strong { display: block; font-size: 15px; font-variant-numeric: tabular-nums; margin-top: 2px; }
.heat-legend { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 10.5px; margin-top: 8px; }
.heat-legend .heat-scale { flex: 1; height: 7px; border-radius: 999px; background: linear-gradient(90deg, var(--positive), var(--surface-3), var(--negative)); max-width: 180px; }

/* 年度收益柱 */
.year-columns { display: flex; align-items: flex-end; gap: 8px; min-height: 132px; padding: 8px 2px 0; overflow-x: auto; }
.year-col { flex: 1 0 54px; min-width: 48px; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; gap: 4px; height: 126px; }
.year-col .yc-val { font-size: 10.5px; font-variant-numeric: tabular-nums; color: var(--text-2); font-weight: 600; }
.year-col .yc-bar { width: 56%; min-width: 16px; border-radius: 5px 5px 0 0; background: linear-gradient(180deg, var(--accent), var(--accent-strong)); min-height: 3px; }
.year-col.neg .yc-bar { background: linear-gradient(180deg, var(--negative), #e07a6f); }
.year-col .yc-label { font-size: 10px; color: var(--muted); text-align: center; line-height: 1.3; overflow-wrap: anywhere; }

/* 流程图 / 时间线 / 进化曲线 */
.evo-flow { display: flex; flex-wrap: wrap; align-items: stretch; gap: 8px; margin: 10px 0 4px; }
.evo-step { flex: 1 1 120px; min-width: 0; background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 9px 10px; }
.evo-step span { display: block; color: var(--muted); font-size: 10px; letter-spacing: .04em; }
.evo-step strong { display: block; font-size: 12.5px; line-height: 1.4; margin-top: 2px; }
.evo-step small { display: block; color: var(--muted); font-size: 10.5px; line-height: 1.45; margin-top: 2px; }
.evo-arrow { align-self: center; color: var(--accent); font-weight: 700; font-size: 14px; flex: none; }
.timeline { list-style: none; margin: 8px 0 0; padding: 0 0 0 4px; position: relative; }
.timeline::before { content: ""; position: absolute; left: 8px; top: 4px; bottom: 4px; width: 2px; background: var(--border); }
.timeline li { position: relative; padding: 0 0 10px 24px; min-width: 0; }
.timeline li::before { content: ""; position: absolute; left: 3px; top: 4px; width: 12px; height: 12px; border-radius: 999px; background: var(--surface); border: 2px solid var(--accent); }
.timeline li.rejected::before { border-color: var(--warn); }
.timeline li.current::before { background: var(--accent); }
.timeline li strong { font-size: 12.5px; }
.timeline li span { display: block; color: var(--muted); font-size: 11px; line-height: 1.5; }
.mini-line-svg { display: block; width: 100%; height: auto; max-width: 100%; }
.chart-panel .legend-row { display: flex; flex-wrap: wrap; gap: 8px 14px; color: var(--muted); font-size: 10.5px; margin: 4px 0 8px; }
.chart-panel .legend-row i { display: inline-block; width: 9px; height: 9px; border-radius: 999px; margin-right: 4px; vertical-align: middle; }

/* 窄屏适配：优先 360–430px 无横向溢出 */
@media (max-width: 980px) {
  .report-layout { grid-template-columns: minmax(0, 1fr); gap: 14px; }
  .report-sidebar { position: static; max-height: none; overflow: hidden; min-width: 0; }
  .report-toc-box { padding: 10px 10px 8px; min-width: 0; max-width: 100%; }
  .report-toc-list { flex-direction: row; flex-wrap: nowrap; overflow-x: auto; gap: 4px; scrollbar-width: none; padding-bottom: 2px; min-width: 0; max-width: 100%; }
  .report-toc-list::-webkit-scrollbar { display: none; }
  .report-toc-list li { flex: none; }
  .report-toc-list a { white-space: nowrap; padding: 5px 10px; border-radius: 999px; font-size: 11.5px; }
  .report-toc-list .toc-sub { display: none; }
  .report-toc-title { margin-bottom: 5px; }
  .grid-two { grid-template-columns: 1fr; }
}
@media (max-width: 760px) {
  .model-grid { grid-template-columns: 1fr; }
  .scenario-grid, .mode-grid { grid-template-columns: 1fr; }
  .report-article { padding: 20px 16px; border-radius: var(--radius); }
  .report-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .chart-panel { padding: 14px 13px; }
  .planner-card { padding: 15px 13px; }
  .planner-form { grid-template-columns: 1fr 1fr; }
  .bar-item { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 10px; }
  .bar-item .bar-pair { grid-column: 1 / -1; grid-row: 2; }
  .bar-values { flex-direction: row; flex-wrap: wrap; justify-content: flex-start; gap: 6px; grid-column: 1 / -1; }
  .range-row { grid-template-columns: 68px minmax(0, 1fr); }
  .range-row .range-values { grid-column: 1 / -1; text-align: left; padding-left: 78px; }
  .prob-row { grid-template-columns: 84px minmax(0, 1fr) 50px; gap: 7px; }
  .boxplot-row { grid-template-columns: 70px minmax(0, 1fr); }
  .boxplot-row .boxplot-values { grid-column: 1 / -1; text-align: left; padding-left: 80px; }
  .page-toc { border-radius: 10px; }
  .table-wrap { max-width: 100%; }
  details.fold { padding: 9px 12px; }
  details.fold > summary { font-size: 12px; }
  details.fold > summary .fold-hint { display: none; }
  .dividend-bars { height: 118px; gap: 7px; }
  .dividend-col { flex: 0 0 44px; min-width: 42px; }
  .year-columns { min-height: 118px; }
  .year-col { flex: 0 0 46px; min-width: 44px; height: 112px; }
  .heatmap { grid-template-columns: repeat(auto-fit, minmax(84px, 1fr)); gap: 5px; }
  .evo-step { flex: 1 1 100px; }
}
@media (max-width: 480px) {
  .planner-form { grid-template-columns: 1fr; }
  .model-kpis { grid-template-columns: 1fr 1fr; }
  .report-summary { grid-template-columns: 1fr; }
  .hero-meta { gap: 6px; }
  .hero-meta .badge { font-size: 11px; padding: 3px 9px; }
}
@media print {
  .site-header, .site-footer, .report-sidebar, .page-toc, .theme-toggle { display: none !important; }
  body { background: #fff; color: #000; }
  .card, .report-article, .chart-panel, .model-card { box-shadow: none; break-inside: avoid; }
  .report-layout { grid-template-columns: 1fr; }
}
"""

# 若 item 21 的共享设计系统 site_ui.py 已合入，优先复用其令牌/页头/页脚/主题脚本，
# 避免两套样式漂移；未合入时使用本文件内嵌的同款回退实现。
try:  # pragma: no cover - 取决于合并进度
    from . import site_ui as _shared_site_ui
except Exception:  # pragma: no cover
    _shared_site_ui = None


def secondary_head_assets() -> str:
    """二级页 <head> 内联资源：共享令牌/基础样式 + 二级页扩展样式 + 主题预加载。"""
    if _shared_site_ui is not None and hasattr(_shared_site_ui, "theme_head_assets"):
        base = _shared_site_ui.theme_head_assets()
    else:
        base = (
            "<style>" + DESIGN_TOKENS_CSS + SITE_BASE_CSS + "</style>\n" + THEME_EARLY_SCRIPT
        )
    return base + "\n<style>" + SECONDARY_CSS + "</style>"


def shared_site_header(active: str = "") -> str:
    if _shared_site_ui is not None and hasattr(_shared_site_ui, "site_nav"):
        return _shared_site_ui.site_nav(active)
    return site_nav(active)


def shared_site_footer(extra: str = "") -> str:
    if _shared_site_ui is not None and hasattr(_shared_site_ui, "site_footer"):
        return _shared_site_ui.site_footer(extra)
    return site_footer(extra)


def shared_theme_script() -> str:
    if _shared_site_ui is not None:
        script = getattr(_shared_site_ui, "THEME_TOGGLE_SCRIPT", None)
        if script:
            return script
    return THEME_TOGGLE_SCRIPT


def shared_favicon() -> str:
    if _shared_site_ui is not None:
        return getattr(_shared_site_ui, "FAVICON_LINK", "")
    return ""


def page_shell(
    *,
    title: str,
    body_html: str,
    active: str,
    description: str = "",
    extra_scripts: str = "",
) -> str:
    """统一二级页外壳：页头（含主题切换）+ 主内容 + 页脚 + 主题脚本。"""
    desc = html.escape(description, quote=True) if description else ""
    meta_desc = f'<meta name="description" content="{desc}">\n' if desc else ""
    favicon = shared_favicon()
    favicon_line = f"{favicon}\n" if favicon.startswith("<link ") else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
{favicon_line}{meta_desc}<title>{html.escape(title)}</title>
{secondary_head_assets()}
</head>
<body>
<a class="skip-link" href="#main-content">跳到主要内容</a>
{shared_site_header(active)}
{body_html}
{shared_site_footer("本地优先 · 纯 Python 标准库 · 离线可复现 · 所有页面均为静态生成，不依赖外网 CDN")}
{shared_theme_script()}
{extra_scripts}
</body>
</html>
"""
