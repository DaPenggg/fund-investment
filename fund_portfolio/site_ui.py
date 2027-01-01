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
.grid-two > *, .grid-main > *, .dividend-fund-section .grid-two > *, .evolution-two-col > * { min-width: 0; }
body { overflow-wrap: break-word; }
.doc p, .doc li, .doc blockquote { overflow-wrap: anywhere; }
.doc td, .doc th { overflow-wrap: break-word; word-break: normal; }
.doc table { min-width: 640px; }
.note { overflow-wrap: anywhere; }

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
.page-toc-label { color: var(--muted); font-size: 11px; font-weight: 650; letter-spacing: 0.06em; text-transform: uppercase; align-self: center; padding: 0 4px; flex: none; white-space: nowrap; }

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
/* ===== 图表优先组件（纯 CSS / 内联 SVG，自适应不溢出） ===== */
.more-details {
  margin: 12px 0 4px; border: 1px solid var(--border); border-radius: 12px;
  background: var(--surface-2); padding: 0 14px;
}
.more-details > summary {
  cursor: pointer; list-style: none; display: flex; align-items: center; gap: 8px;
  min-height: 42px; padding: 9px 0; color: var(--accent); font-size: 12.5px; font-weight: 650;
  user-select: none;
}
.more-details > summary::-webkit-details-marker { display: none; }
.more-details > summary::before {
  content: "▸"; font-size: 11px; color: var(--muted); transition: transform 0.16s var(--ease);
}
.more-details[open] > summary::before { transform: rotate(90deg); }
.more-details > summary:hover { color: var(--accent-strong); }
.more-details[open] { padding-bottom: 10px; }
.more-details .table-wrap { margin-top: 8px; }
.more-details .note:first-of-type { margin-top: 4px; }

.chart-card {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px;
  padding: 14px 16px; margin: 12px 0 14px; min-width: 0;
}
.chart-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 14px; margin-bottom: 10px; }
.chart-head h4 { font-size: 13px; letter-spacing: -0.01em; }
.chart-head span { color: var(--muted); font-size: 11.5px; }
.chart-legend { display: flex; flex-wrap: wrap; gap: 6px 14px; color: var(--muted); font-size: 11.5px; margin-top: 10px; }
.chart-legend span { display: inline-flex; align-items: center; gap: 5px; }
.legend-swatch { display: inline-block; width: 12px; height: 8px; border-radius: 3px; flex: none; }
.legend-swatch.band { background: linear-gradient(90deg, color-mix(in srgb, var(--accent) 30%, transparent), color-mix(in srgb, var(--accent) 62%, transparent)); border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent); }
.legend-swatch.median { width: 3px; height: 12px; border-radius: 2px; background: var(--accent); }
.legend-swatch.target { width: 2px; height: 12px; border-radius: 1px; background: var(--warn); }
.legend-swatch.positive { background: var(--positive); }
.legend-swatch.negative { background: var(--negative); }

.range-chart { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
.range-row { display: grid; grid-template-columns: minmax(86px, 168px) minmax(0, 1fr) 70px; align-items: center; gap: 10px; min-width: 0; }
.range-label { font-size: 12px; font-weight: 600; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.range-label small { display: block; color: var(--muted); font-weight: 400; font-size: 10.5px; }
.range-track {
  position: relative; height: 18px; border-radius: 999px; background: var(--surface-3);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--border) 70%, transparent);
  min-width: 0;
}
.range-band {
  position: absolute; top: 4px; height: 10px; border-radius: 999px;
  background: linear-gradient(90deg, color-mix(in srgb, var(--accent) 28%, transparent), color-mix(in srgb, var(--accent) 58%, transparent));
  border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent);
}
.range-median {
  position: absolute; top: 1px; width: 4px; height: 16px; border-radius: 3px;
  background: var(--accent); transform: translateX(-50%);
  box-shadow: 0 0 0 2px var(--surface);
}
.range-target {
  position: absolute; top: -2px; width: 2px; height: 22px; border-radius: 1px;
  background: var(--warn); opacity: 0.9; transform: translateX(-50%);
}
.range-value { text-align: right; font-size: 12px; font-weight: 650; font-variant-numeric: tabular-nums; color: var(--text); white-space: nowrap; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.range-value small { display: block; color: var(--muted); font-weight: 500; font-size: 10.5px; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.range-axis { display: grid; grid-template-columns: minmax(86px, 168px) minmax(0, 1fr) 70px; gap: 10px; color: var(--muted); font-size: 10.5px; margin-top: 2px; }
.range-axis-ticks { display: flex; justify-content: space-between; font-variant-numeric: tabular-nums; }

.prob-list { display: flex; flex-direction: column; gap: 8px; }
.prob-row { display: grid; grid-template-columns: minmax(86px, 168px) minmax(0, 1fr) 46px; align-items: center; gap: 10px; }
.prob-track { height: 10px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
.prob-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), color-mix(in srgb, var(--accent) 65%, var(--navy))); min-width: 2px; }
.prob-fill.warn { background: linear-gradient(90deg, var(--warn), color-mix(in srgb, var(--warn) 70%, var(--negative))); }
.prob-fill.positive { background: var(--positive); }
.prob-fill.negative { background: var(--negative); }
.prob-value { text-align: right; font-size: 12px; font-weight: 650; font-variant-numeric: tabular-nums; }

.gauge-list { display: flex; flex-direction: column; gap: 10px; }
.gauge-row { display: grid; grid-template-columns: minmax(120px, 210px) minmax(0, 1fr) minmax(84px, 118px); gap: 10px 12px; align-items: center; padding-bottom: 10px; border-bottom: 1px dashed var(--border); }
.gauge-row:last-child { border-bottom: 0; padding-bottom: 0; }
.gauge-name { min-width: 0; font-size: 12px; font-weight: 650; line-height: 1.4; }
.gauge-name small { display: block; color: var(--muted); font-weight: 400; font-size: 10.5px; }
.gauge-track {
  position: relative; height: 22px; border-radius: 8px; overflow: hidden;
  background: linear-gradient(90deg, color-mix(in srgb, var(--positive) 22%, transparent) 0 30%, color-mix(in srgb, var(--info) 16%, transparent) 30% 70%, color-mix(in srgb, var(--negative) 20%, transparent) 70% 100%);
  box-shadow: inset 0 0 0 1px var(--border);
}
.gauge-pointer {
  position: absolute; top: 2px; bottom: 2px; width: 4px; border-radius: 3px;
  background: var(--text); transform: translateX(-50%);
  box-shadow: 0 0 0 2px var(--surface);
}
.gauge-marker { position: absolute; top: 0; bottom: 0; width: 1px; background: color-mix(in srgb, var(--text) 22%, transparent); }
.gauge-na { font-size: 11.5px; color: var(--muted); background: var(--surface-3); border-radius: 8px; padding: 4px 9px; text-align: center; }
.gauge-tags { display: flex; flex-wrap: wrap; gap: 4px 6px; justify-content: flex-end; align-items: center; }
.gauge-scale { display: flex; justify-content: space-between; color: var(--muted); font-size: 10px; margin-top: 4px; }
.gauge-dividend { display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--text-2); font-variant-numeric: tabular-nums; }
.gauge-divbar { width: 44px; height: 6px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
.gauge-divbar i { display: block; height: 100%; border-radius: 999px; background: var(--positive); }

.divbar-list { display: flex; flex-direction: column; gap: 8px; margin: 10px 0; }
.divbar-row { display: grid; grid-template-columns: minmax(100px, 200px) minmax(0, 1fr) 86px; gap: 10px; align-items: center; }
.divbar-track { height: 10px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
.divbar-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), color-mix(in srgb, var(--accent) 60%, var(--navy))); }
.divbar-fill.alt { background: color-mix(in srgb, var(--muted) 55%, var(--surface-3)); }

.stat-spark { display: block; margin-top: 6px; height: 26px; width: 100%; max-width: 150px; overflow: visible; }
.kpi-card .stat-spark { max-width: none; }
.horizon-chart-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 10px 0 14px; }
.horizon-chart-grid .chart-card { margin: 0; }
.scenario-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin: 10px 0 14px; }
.scenario-card { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 11px 12px; min-width: 0; }
.scenario-card h4 { font-size: 12.5px; margin-bottom: 8px; }
.scenario-card .range-row { grid-template-columns: 46px minmax(0, 1fr) 54px; gap: 6px; }
.scenario-card .range-value { font-size: 11px; }
.scenario-card .range-label { font-size: 11px; }

.model-viz { display: flex; flex-direction: column; gap: 6px; margin: 2px 0; }
.model-viz-row { display: grid; grid-template-columns: 64px minmax(0, 1fr) 58px; gap: 6px; align-items: center; font-size: 11px; }
.model-viz-label { color: var(--muted); white-space: nowrap; }
.model-viz-value { text-align: right; font-weight: 650; font-variant-numeric: tabular-nums; }
.model-viz .range-track, .model-viz .prob-track { height: 14px; }
.model-viz .prob-track { height: 8px; }
.model-viz .range-median { height: 12px; top: 1px; }
.model-viz .range-band { top: 3px; height: 8px; }
.model-viz .range-target { height: 16px; top: -1px; }
.model-stack-labels { display: flex; flex-wrap: wrap; gap: 4px 8px; font-size: 10.5px; color: var(--muted); }

.timeline { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 14px; }
.timeline-item {
  display: flex; flex-direction: column; gap: 2px; min-width: 116px;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px;
}
.timeline-item.current { border-color: color-mix(in srgb, var(--accent) 55%, var(--border)); background: var(--accent-soft-2); }
.timeline-item strong { font-family: var(--font-mono); font-size: 12px; }
.timeline-item span { font-size: 10.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.timeline-item.current span { color: var(--accent); }

@media (max-width: 720px) {
  .range-row, .range-axis { grid-template-columns: minmax(74px, 104px) minmax(0, 1fr) 58px; gap: 7px; }
  .prob-row { grid-template-columns: minmax(74px, 104px) minmax(0, 1fr) 40px; gap: 7px; }
  .range-value small { display: none; }
  .range-label, .prob-label { font-size: 11px; }
  .range-label { white-space: normal; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; line-height: 1.25; }
  .range-axis-ticks { font-size: 9.5px; }
  .gauge-row { grid-template-columns: 1fr; gap: 6px; padding-bottom: 12px; }
  .gauge-tags { justify-content: flex-start; }
  .divbar-row { grid-template-columns: minmax(84px, 120px) minmax(0, 1fr) 64px; gap: 7px; font-size: 11px; }
  .horizon-chart-grid { grid-template-columns: 1fr; }
  .chart-card { padding: 12px 11px; }
  .scenario-card .range-row { grid-template-columns: 42px minmax(0, 1fr) 52px; }
}

/* ===== 怎么用 / 3 步行动指南 & 阅读提示 ===== */
.action-guide {
  scroll-margin-top: 84px;
  border-color: color-mix(in srgb, var(--accent) 34%, var(--border));
  background:
    radial-gradient(620px 220px at 96% -30%, var(--accent-soft), transparent 70%),
    var(--surface);
  box-shadow: var(--shadow);
}
.action-guide-head { margin-bottom: 12px; }
.action-steps { display: flex; flex-direction: column; gap: 14px; }
.guide-step {
  border: 1px solid var(--border); border-radius: var(--radius);
  background: var(--surface); padding: 16px 16px 14px; min-width: 0;
  box-shadow: var(--shadow-sm);
}
.guide-step-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; margin-bottom: 8px; }
.guide-step-num {
  width: 28px; height: 28px; border-radius: 50%; flex: none;
  display: grid; place-items: center; background: var(--accent); color: var(--accent-contrast);
  font-size: 13px; font-weight: 750;
}
.guide-step-head h3 { font-size: 15.5px; letter-spacing: -0.01em; }
.guide-step-sub { color: var(--muted); font-size: 11.5px; margin-left: auto; }
.guide-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin: 10px 0; }
.guide-field { display: flex; flex-direction: column; gap: 4px; font-size: 11.5px; color: var(--muted); min-width: 0; }
.guide-field select, .guide-field input {
  width: 100%; min-height: 44px; border-radius: 10px; border: 1px solid var(--border);
  background: var(--surface-2); color: var(--text); padding: 8px 10px;
  font: inherit; font-size: 13px; font-variant-numeric: tabular-nums;
}
.guide-field select:focus-visible, .guide-field input:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.guide-quick-links { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; margin: 0 0 10px; }
.guide-quick-links .btn { min-height: 44px; }
.guide-model-chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 12px; }
.guide-model-chip {
  display: inline-flex; align-items: center; min-height: 44px; padding: 6px 12px;
  border: 1px solid var(--border); border-radius: 10px; background: var(--surface-2);
  color: var(--text-2); font: inherit; font-size: 12px; font-weight: 650; cursor: pointer;
  touch-action: manipulation; -webkit-tap-highlight-color: transparent;
  transition: border-color 0.15s var(--ease), background 0.15s var(--ease), color 0.15s var(--ease);
}
.guide-model-chip:hover { border-color: var(--accent); color: var(--accent); }
.guide-model-chip.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
.guide-rec {
  display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 14px;
  align-items: stretch; background: var(--surface-2); border: 1px solid var(--border);
  border-radius: 12px; padding: 14px; margin-top: 6px;
}
.guide-rec-main { min-width: 0; display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
.guide-rec-badges { display: inline-flex; align-items: center; gap: 8px; }
.guide-rec-main h4 { font-size: 17px; letter-spacing: -0.02em; }
.guide-reason { margin: 0; color: var(--text-2); font-size: 12.5px; line-height: 1.6; }
.guide-rec-metrics { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; min-width: 0; }
.guide-metric { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px; min-width: 0; }
.guide-metric span { display: block; color: var(--muted); font-size: 10.5px; line-height: 1.35; }
.guide-metric strong { display: block; font-size: 18px; line-height: 1.3; font-variant-numeric: tabular-nums; letter-spacing: -0.01em; }
.guide-metric small { display: block; color: var(--muted); font-size: 10px; font-variant-numeric: tabular-nums; line-height: 1.35; }
.guide-subhead { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; margin: 14px 0 6px; }
.guide-subhead h4 { font-size: 13.5px; }
.conclusion-tag {
  display: inline-flex; align-items: center; border-radius: 999px; padding: 2px 9px;
  background: var(--accent-soft); color: var(--accent); font-size: 11px; font-weight: 650; line-height: 1.5;
}
.guide-valuation-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(172px, 1fr)); gap: 10px; margin: 10px 0 8px; }
.guide-val-card {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 11px;
  padding: 10px 11px; min-width: 0; display: flex; flex-direction: column; gap: 5px;
}
.guide-val-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 4px 6px; }
.guide-val-head strong { font-size: 12px; line-height: 1.35; }
.guide-val-meter { height: 12px; margin: 2px 0; border-radius: 999px; }
.guide-val-na { height: auto; padding: 3px 7px; font-size: 10.5px; }
.guide-val-detail { color: var(--muted); font-size: 11px; line-height: 1.45; font-variant-numeric: tabular-nums; }
.guide-val-action { color: var(--text); font-size: 12px; font-weight: 600; line-height: 1.5; }
.guide-val-read { color: var(--muted); font-size: 10.5px; line-height: 1.45; border-top: 1px dashed var(--border); padding-top: 4px; }
.guide-buy-toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin: 10px 0; }
.guide-buy-toolbar .guide-field { flex: 1 1 150px; }
.guide-buy-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.guide-buy-actions .btn { min-height: 44px; }
.guide-buy-head { margin: 6px 0 6px; }
.guide-buy-table { min-width: 720px; }
.guide-buy-table td { vertical-align: top; }
.guide-buy-table td.num { font-variant-numeric: tabular-nums; font-weight: 600; }
.guide-buy-note { margin: 8px 0 4px; color: var(--text-2); }
.guide-flow { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin: 8px 0 10px; }
.guide-flow-step {
  position: relative; background: var(--surface-2); border: 1px solid var(--border);
  border-radius: 11px; padding: 10px 10px 9px; font-size: 11.5px; line-height: 1.5; min-width: 0;
}
.guide-flow-step .flow-num {
  display: inline-grid; place-items: center; width: 20px; height: 20px; border-radius: 50%;
  background: var(--accent-soft); color: var(--accent); font-size: 11px; font-weight: 750; margin-bottom: 4px;
}
.guide-flow-step strong { display: block; font-size: 12px; margin-bottom: 3px; line-height: 1.35; }
.guide-flow-step p { margin: 0 0 5px; color: var(--muted); }
.guide-flow-step a { font-size: 11px; font-weight: 650; white-space: nowrap; }

.read-guide {
  display: flex; flex-wrap: wrap; align-items: center; gap: 5px 9px;
  margin: 0 0 10px; padding: 6px 10px; border-radius: 9px;
  background: var(--accent-soft-2); border: 1px dashed color-mix(in srgb, var(--accent) 22%, transparent);
  color: var(--muted); font-size: 11.5px; line-height: 1.55;
}
.read-guide strong { color: var(--accent); font-weight: 700; white-space: nowrap; }
.read-guide .conclusion-tag { margin-left: auto; }

.search-note { color: var(--muted); font-size: 11.5px; }

@media (max-width: 980px) {
  .guide-flow { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 720px) {
  .guide-step { padding: 13px 12px 12px; }
  .guide-rec { grid-template-columns: 1fr; }
  .guide-form { grid-template-columns: 1fr 1fr; gap: 8px; }
  .guide-valuation-grid { grid-template-columns: 1fr 1fr; }
  .guide-flow { grid-template-columns: 1fr; }
  .guide-buy-actions { width: 100%; }
  .guide-buy-actions .btn { flex: 1 1 auto; }
  .guide-model-chip { font-size: 11.5px; padding: 6px 10px; }
  .read-guide .conclusion-tag { margin-left: 0; }
}
@media (max-width: 390px) {
  .guide-valuation-grid { grid-template-columns: 1fr; }
}
@media print {
  .site-header, .site-footer, .bottom-tabs, .top-anchor-nav, .theme-toggle, .skip-link,
  .no-print, .action-guide .guide-flow, .action-guide .guide-valuation-grid { display: none !important; }
  body { background: #fff !important; color: #000 !important; }
  .page, .site-wrap, .wrap { max-width: none !important; padding: 0 !important; }
  .card, .guide-step { box-shadow: none !important; border-color: #999 !important; break-inside: avoid; }
  .table-wrap { overflow: visible !important; }
  table { font-size: 10px !important; }
}

/* ===== 我的持仓（本机私有） ===== */
.my-holdings { scroll-margin-top: 84px; }
.holdings-privacy {
  border-radius: 10px; padding: 8px 12px; margin: 0 0 10px;
  background: var(--accent-soft-2); border: 1px dashed color-mix(in srgb, var(--accent) 30%, transparent);
  color: var(--text-2); font-size: 11.5px; line-height: 1.6;
}
.holdings-toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0; }
.holdings-toolbar .btn { min-height: 40px; font-size: 12px; padding: 7px 11px; }
.holdings-import-label { cursor: pointer; }
.holdings-kpis { margin: 12px 0; }
.holdings-form-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin: 8px 0; }
.holdings-form-grid .span-2 { grid-column: span 2; }
.holdings-form-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 8px 0 2px; }
.holdings-form-actions .btn { min-height: 44px; }
.holdings-allocation { margin: 8px 0 12px; }
.holdings-alloc-bar { display: flex; height: 20px; border-radius: 8px; overflow: hidden; background: var(--surface-3); margin: 8px 0; }
.holdings-alloc-seg { height: 100%; min-width: 2px; }
.holdings-alloc-legend { display: flex; flex-wrap: wrap; gap: 5px 12px; color: var(--muted); font-size: 11px; line-height: 1.5; }
.holdings-alloc-legend span { display: inline-flex; align-items: center; gap: 5px; }
.holdings-records-table { min-width: 780px; }
.holdings-records-table .chip { min-height: 32px; padding: 4px 9px; }
.holdings-eval-toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin: 8px 0; }
.holdings-eval-toolbar .guide-field { flex: 1 1 190px; }
.holdings-threshold-note { flex: 1 1 240px; line-height: 1.55; padding-bottom: 4px; }
.holdings-compare-list { display: flex; flex-direction: column; gap: 7px; margin: 10px 0; }
.holdings-compare-row { display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 8px; align-items: center; font-size: 11.5px; }
.holdings-compare-bars { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.holdings-bar { height: 9px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
.holdings-bar i { display: block; height: 100%; border-radius: 999px; }
.holdings-bar.current i { background: var(--navy); }
.holdings-bar.target i { background: var(--accent); }
.holdings-dev-chart { display: flex; flex-direction: column; gap: 5px; margin: 8px 0 10px; }
.holdings-dev-row { display: grid; grid-template-columns: 104px minmax(0, 1fr) 62px 110px; gap: 8px; align-items: center; font-size: 11.5px; }
.holdings-dev-track { position: relative; height: 14px; border-radius: 7px; background: var(--surface-3); overflow: hidden; }
.holdings-dev-zero { position: absolute; left: 50%; top: 0; bottom: 0; width: 1px; background: var(--border-strong); }
.holdings-dev-fill { position: absolute; top: 3px; height: 8px; border-radius: 999px; }
.holdings-dev-fill.buy { left: 50%; background: var(--positive); }
.holdings-dev-fill.sell { right: 50%; background: var(--negative); }
.holdings-suggestion-table { min-width: 920px; }
.holdings-position-table { min-width: 860px; }
.holdings-suggestion-table td, .holdings-position-table td { vertical-align: top; }
@media (max-width: 980px) {
  .holdings-form-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 720px) {
  .holdings-toolbar .btn, .holdings-import-label { flex: 1 1 auto; }
  .holdings-form-grid { grid-template-columns: 1fr 1fr; gap: 8px; }
  .holdings-form-grid .span-2 { grid-column: 1 / -1; }
  .holdings-form-actions .btn { flex: 1 1 auto; }
  .holdings-dev-row { grid-template-columns: 86px minmax(0, 1fr) 54px 92px; gap: 6px; }
  .holdings-compare-row { grid-template-columns: 74px minmax(0, 1fr); }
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

INTEGRATION_COMPAT_CSS = r"""
/* ===== 集成新模块（再平衡规则 / 数据质量 / 每周复盘 / 对账单导入 / 持仓穿透）设计系统适配 ===== */
.integration-block, .weekly-wrap, .rebalance-rules-wrap { display: flex; flex-direction: column; gap: 12px; min-width: 0; max-width: 100%; }
.integration-note {
  border-radius: 10px; padding: 9px 12px; font-size: 12px; line-height: 1.6;
  background: var(--accent-soft-2); color: var(--text-2);
  border: 1px solid color-mix(in srgb, var(--accent) 16%, transparent);
  overflow-wrap: anywhere;
}
.integration-note.integration-privacy {
  background: var(--surface-2); border-color: var(--border); color: var(--muted);
}
.integration-note code { font-size: 11px; }
body .statement-import.card, body .lookthrough-section.card {
  --stmt-text: var(--text); --stmt-muted: var(--muted); --stmt-bg: var(--surface);
  --stmt-border: var(--border); --stmt-accent: var(--accent);
  --stmt-warn-bg: var(--warn-bg); --stmt-warn-border: var(--warn);
  --lt-text: var(--text); --lt-muted: var(--muted); --lt-bg: var(--surface);
  --lt-border: var(--border); --lt-accent: var(--accent);
  --lt-na-bg: var(--surface-2); --lt-track-bg: var(--surface-3); --lt-warn: var(--warn);
  margin: 0; padding: 18px 20px; background: var(--surface); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow-sm);
  min-width: 0; max-width: 100%;
}
body .lookthrough-section .lt-matrix th.lt-row-head { background: var(--surface); color: var(--text); }
body .lookthrough-section .lt-matrix td.lt-na,
body .lookthrough-section .lt-matrix td.lt-diag { background: var(--surface-2); }
body .lookthrough-section .lt-card { background: var(--surface-2); }
body .statement-import input, body .statement-import select, body .statement-import textarea { background: var(--surface); color: var(--text); border-color: var(--border); }
body .statement-import .stmt-privacy, body .lookthrough-section .lt-note { background: var(--surface-2); color: var(--muted); }
body .statement-import .stmt-warn-box, body .statement-import tr.stmt-row-warn td { background: var(--warn-bg); color: var(--text); }

body #weekly-review {
  --wr-bg: transparent; --wr-card: var(--surface); --wr-text: var(--text); --wr-muted: var(--muted);
  --wr-border: var(--border); --wr-accent: var(--accent);
  --wr-ok: var(--positive); --wr-warn: var(--warn); --wr-danger: var(--negative);
  max-width: none; margin: 0; padding: 18px 20px; background: var(--surface); color: var(--text);
  border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow-sm);
  font-family: var(--font-sans); min-width: 0;
}
body #weekly-review h1 { font-size: 19px; letter-spacing: -0.015em; }
body #weekly-review .wr-card { background: var(--surface-2); border-color: var(--border); box-shadow: none; }
body #weekly-review .wr-meta, body #weekly-review .wr-small { color: var(--muted); }
body #weekly-review .wr-pill { background: var(--surface); color: var(--text); border-color: var(--border); }
body #weekly-review .wr-pill.ok, body #weekly-review .wr-pill.low { background: var(--positive-bg); color: var(--positive); border-color: color-mix(in srgb, var(--positive) 28%, transparent); }
body #weekly-review .wr-pill.warn, body #weekly-review .wr-pill.high { background: var(--warn-bg); color: var(--warn); border-color: color-mix(in srgb, var(--warn) 28%, transparent); }
body #weekly-review .wr-pill.missing { background: var(--surface-2); color: var(--muted); border-color: var(--border); }
body #weekly-review .wr-pill.neutral { background: var(--info-bg); color: var(--info); border-color: color-mix(in srgb, var(--info) 28%, transparent); }
body #weekly-review .wr-badge.no-action { background: var(--positive-bg); border-color: color-mix(in srgb, var(--positive) 28%, transparent); color: var(--positive); }
body #weekly-review .wr-badge.review { background: var(--warn-bg); border-color: color-mix(in srgb, var(--warn) 28%, transparent); color: var(--warn); }
body #weekly-review .wr-badge.rebalance { background: var(--info-bg); border-color: color-mix(in srgb, var(--info) 28%, transparent); color: var(--info); }
body #weekly-review .wr-badge.setup { background: var(--surface-2); border-color: var(--border); color: var(--text-2); }
body #weekly-review .wr-bar-track { background: var(--surface-3); }
body #weekly-review .wr-bar-target { background: var(--text); }
body #weekly-review .wr-clue { background: var(--surface); border-color: var(--border); }
body #weekly-review .wr-btn { background: var(--surface); border-color: var(--border); color: var(--text); }
body #weekly-review .wr-alerts { color: var(--warn); }
body #weekly-review .wr-trades li, body #weekly-review .wr-checklist li { border-color: var(--border); }

body .rbr#rebalance-rules {
  background: var(--surface); color: var(--text); border: 1px solid var(--border);
  border-radius: var(--radius); padding: 18px 20px; box-shadow: var(--shadow-sm);
  min-width: 0; max-width: 100%;
}
body .rbr .rbr-card { background: var(--surface-2); }
body .rbr .rbr-kpi { background: var(--surface); }
body .rbr .rbr-act.blocked { background: var(--warn-bg); }
body .rbr .rbr-act { background: var(--surface); }

body .dq-root {
  --dq-bg: var(--surface); --dq-surface: var(--surface-2);
  margin: 0; min-width: 0; max-width: 100%;
}
body .dq-root .dq-hero, body .dq-root .dq-matrix-row, body .dq-root .dq-stat { background: var(--surface-2); }
body .dq-root .dq-alert { border-color: var(--border); }

body .statement-import .stmt-btn-row button,
body .statement-import .stmt-controls select,
body #weekly-review .wr-btn,
body .rbr#rebalance-rules input[type="number"],
body .dq-root .dq-toolbar button { min-height: 44px; }
body .statement-import textarea { max-width: 100%; }

@media (max-width: 720px) {
  body .statement-import.card, body .lookthrough-section.card,
  body #weekly-review, body .rbr#rebalance-rules { padding: 14px; }
  body .dq-root { padding: 12px; }
  body #weekly-review h1 { font-size: 17px; }
  body .rbr#rebalance-rules .rbr-bar-row { min-width: 0; }
}
"""

SITE_BASE_CSS = SITE_BASE_CSS + INTEGRATION_COMPAT_CSS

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

FAVICON_LINK = (
    '<link rel="icon" href="data:image/svg+xml,'
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' rx='8' fill='%230d6e68'/%3E"
    "%3Cpath d='M7 21l5-6 4 3 5-7 4 4' fill='none' stroke='white' stroke-width='2.5' "
    "stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E\">"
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


def _clamp_pct(value: float) -> float:
    return max(0.0, min(100.0, value * 100.0))


def range_chart_html(
    rows: list[dict],
    *,
    lo: float,
    hi: float,
    aria_label: str = "区间图",
    ticks: list[float] | None = None,
    legend: bool = True,
) -> str:
    """纯 CSS 横向区间条（p5~p95 带 + 中位指针 + 可选目标档位虚线）。"""
    if not rows:
        return ""
    span = hi - lo
    if span <= 0:
        span = 0.01
        hi = lo + span

    def pos(value: float) -> float:
        return _clamp_pct((value - lo) / span)

    tick_values = ticks or [lo + span * i / 4 for i in range(5)]
    tick_html = "".join(
        f"<span>{html.escape(str(tick))}</span>" for tick in tick_values
    )
    out = [f'<div class="range-chart" role="img" aria-label="{html.escape(aria_label)}">']
    for row in rows:
        label = html.escape(str(row.get("label", "")))
        sub = row.get("sub")
        p5 = float(row["p5"])
        p50 = float(row["p50"])
        p95 = float(row["p95"])
        left = pos(p5)
        width = max(1.5, pos(p95) - pos(p5))
        target = row.get("target")
        target_mark = ""
        if target is not None:
            target_mark = (
                f'<span class="range-target" style="left:{pos(float(target)):.2f}%" '
                f'title="目标档位 {pos(float(target)):.1f}"></span>'
            )
        value_text = html.escape(str(row.get("value_text", f"{p50 * 100:.1f}%")))
        value_sub = row.get("value_sub")
        sub_html = f"<small>{html.escape(str(sub))}</small>" if sub else ""
        value_sub_html = f"<small>{html.escape(str(value_sub))}</small>" if value_sub else ""
        title = html.escape(
            str(
                row.get(
                    "title",
                    f"{row.get('label', '')}：p5 {p5 * 100:.1f}% / 中位 {p50 * 100:.1f}% / p95 {p95 * 100:.1f}%",
                )
            )
        )
        out.append(
            '<div class="range-row">'
            f'<div class="range-label" title="{title}">{label}{sub_html}</div>'
            f'<div class="range-track" title="{title}">'
            f'<span class="range-band" style="left:{left:.2f}%;width:{width:.2f}%"></span>'
            f'<span class="range-median" style="left:{pos(p50):.2f}%"></span>'
            f"{target_mark}</div>"
            f'<div class="range-value" title="{html.escape(str(row.get("value_title", value_text + ((" " + str(value_sub)) if value_sub else ""))))}">{value_text}{value_sub_html}</div>'
            "</div>"
        )
    out.append(
        '<div class="range-axis"><span></span><div class="range-axis-ticks">'
        + tick_html
        + "</div><span></span></div>"
    )
    if legend:
        out.append(
            '<div class="chart-legend">'
            '<span><i class="legend-swatch band"></i>p5~p95 区间</span>'
            '<span><i class="legend-swatch median"></i>中位 p50</span>'
            '<span><i class="legend-swatch target"></i>目标档位/参考线</span>'
            "</div>"
        )
    out.append("</div>")
    return "".join(out)


def prob_bars_html(
    rows: list[dict],
    *,
    aria_label: str = "概率条",
    legend: bool = True,
) -> str:
    """纯 CSS 概率进度条；rows: [{"label": str, "value": float, "text": str, "tone": str}]。"""
    if not rows:
        return ""
    out = [f'<div class="prob-list" role="img" aria-label="{html.escape(aria_label)}">']
    for row in rows:
        value = max(0.0, min(1.0, float(row.get("value", 0.0))))
        tone = str(row.get("tone") or "")
        label = html.escape(str(row.get("label", "")))
        text = html.escape(str(row.get("text", f"{value * 100:.1f}%")))
        sub = row.get("sub")
        sub_html = f"<small>{html.escape(str(sub))}</small>" if sub else ""
        out.append(
            '<div class="prob-row">'
            f'<div class="range-label" title="{label}">{label}{sub_html}</div>'
            f'<div class="prob-track"><div class="prob-fill {html.escape(tone)}" style="width:{value * 100:.1f}%"></div></div>'
            f'<div class="prob-value">{text}</div>'
            "</div>"
        )
    out.append("</div>")
    if legend:
        out.append(
            '<div class="chart-legend"><span><i class="legend-swatch band"></i>概率 / 占比进度条</span></div>'
        )
    return "".join(out)


def page_toc(items: list[tuple[str, str]]) -> str:
    if not items:
        return ""
    links = "".join(f'<a href="#{html.escape(anchor)}">{html.escape(label)}</a>' for anchor, label in items)
    return '<nav class="page-toc" aria-label="本页目录"><span class="page-toc-label">本页目录</span>' + links + "</nav>"
