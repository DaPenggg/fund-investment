"""内联的基金组合仪表盘单页 HTML（CSS/JS 全部内联，无外部依赖）。"""

from __future__ import annotations

import json
from typing import Any

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>基金组合仪表盘</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%236366f1'/%3E%3Cpath d='M7 21l5-6 4 3 5-7 4 4' fill='none' stroke='white' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E">
<style>
:root {
  --bg: #f3f5fb;
  --surface: #ffffff;
  --surface-2: #f8fafc;
  --surface-3: #eef2f7;
  --border: #e2e8f0;
  --text: #0f172a;
  --muted: #64748b;
  --accent: #4f46e5;
  --accent-2: #0d9488;
  --positive: #15803d;
  --negative: #dc2626;
  --positive-bg: rgba(22, 163, 74, 0.10);
  --negative-bg: rgba(220, 38, 38, 0.10);
  --warn: #b45309;
  --warn-bg: rgba(217, 119, 6, 0.12);
  --info: #1d4ed8;
  --info-bg: rgba(37, 99, 235, 0.10);
  --grid: #e2e8f0;
  --shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 10px 28px rgba(15, 23, 42, 0.06);
  --radius: 16px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #080e1a;
    --surface: #101a2e;
    --surface-2: #0d1627;
    --surface-3: #17233a;
    --border: #1f2d47;
    --text: #e6edf7;
    --muted: #94a3b8;
    --accent: #818cf8;
    --accent-2: #2dd4bf;
    --positive: #4ade80;
    --negative: #f87171;
    --positive-bg: rgba(74, 222, 128, 0.12);
    --negative-bg: rgba(248, 113, 113, 0.12);
    --warn: #fbbf24;
    --warn-bg: rgba(251, 191, 36, 0.12);
    --info: #93c5fd;
    --info-bg: rgba(147, 197, 253, 0.12);
    --grid: #1e2b44;
    --shadow: 0 1px 2px rgba(0, 0, 0, 0.25), 0 12px 30px rgba(0, 0, 0, 0.28);
  }
}
* { box-sizing: border-box; }
html { color-scheme: light dark; }
body {
  margin: 0;
  background:
    radial-gradient(1100px 500px at 8% -10%, rgba(99, 102, 241, 0.10), transparent 60%),
    radial-gradient(900px 420px at 100% 0%, rgba(13, 148, 136, 0.08), transparent 55%),
    var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  font-size: 14px;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
.page {
  max-width: 1320px;
  margin: 0 auto;
  padding: 24px 20px calc(104px + env(safe-area-inset-bottom));
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 18px 20px;
  min-width: 0;
}
h1, h2, h3 { margin: 0; letter-spacing: -0.01em; }
h1 { font-size: 22px; line-height: 1.2; }
h2 { font-size: 16px; line-height: 1.3; }
.sub { color: var(--muted); font-size: 12px; }
.muted { color: var(--muted); }
.mono, code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace; }
code { font-size: 12px; color: var(--muted); }
.num { font-variant-numeric: tabular-nums; }
.pos { color: var(--positive); }
.neg { color: var(--negative); }
.hidden { display: none !important; }
.empty, .empty-cell { color: var(--muted); text-align: center; padding: 30px 12px; }

.topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
}
.brand { display: flex; align-items: center; gap: 12px; min-width: 240px; }
.brand-mark {
  width: 44px;
  height: 44px;
  border-radius: 13px;
  background: linear-gradient(135deg, #6366f1, #14b8a6);
  color: #fff;
  display: grid;
  place-items: center;
  flex: none;
  box-shadow: 0 8px 18px rgba(79, 70, 229, 0.28);
}
.portfolio-name { color: var(--muted); font-size: 13px; margin-top: 2px; }
.meta-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(110px, auto));
  gap: 10px 22px;
}
.meta-item { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.meta-item span { color: var(--muted); font-size: 11px; }
.meta-item strong { font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
.banner {
  border-radius: 12px;
  padding: 12px 16px;
  font-size: 13px;
  border: 1px solid transparent;
}
.banner.error { background: var(--negative-bg); color: var(--negative); border-color: rgba(220, 38, 38, 0.25); }

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 14px;
}
.kpi-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 16px 18px;
  min-width: 0;
}
.kpi-label { color: var(--muted); font-size: 12px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.kpi-value { font-size: 26px; font-weight: 700; letter-spacing: -0.02em; margin: 6px 0 2px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.kpi-note { color: var(--muted); font-size: 11px; }

.grid-main { display: grid; grid-template-columns: 1.35fr 1fr; gap: 18px; }
.grid-two { display: grid; grid-template-columns: 1fr 1.18fr; gap: 18px; }
.dividend-fund-section .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 12px 0; }
.dividend-fund-section .stat { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; }
.dividend-fund-section .stat span { display: block; color: var(--muted); font-size: 11.5px; }
.dividend-fund-section .stat strong { font-size: 16px; font-variant-numeric: tabular-nums; }
.dividend-fund-section .subsection-title { margin: 16px 0 8px; font-size: 14px; }
.section-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
.section-head p { margin: 3px 0 0; color: var(--muted); font-size: 12px; }
.legend-row { display: flex; flex-wrap: wrap; gap: 14px; color: var(--muted); font-size: 12px; margin-bottom: 12px; }
.legend-item { display: inline-flex; align-items: center; gap: 6px; }
.swatch { display: inline-block; width: 10px; height: 10px; border-radius: 3px; flex: none; }
.swatch-target { background: #6366f1; }
.swatch-current { background: #14b8a6; }

.weight-list { display: flex; flex-direction: column; gap: 14px; }
.weight-item { padding-bottom: 12px; border-bottom: 1px dashed var(--border); }
.weight-item:last-child { border-bottom: none; padding-bottom: 0; }
.weight-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 7px; }
.weight-name { display: flex; align-items: center; gap: 7px; min-width: 0; flex-wrap: wrap; }
.fund-name { font-weight: 600; }
.cat-badge {
  display: inline-flex;
  align-items: center;
  border-radius: 999px;
  padding: 1px 8px;
  font-size: 11px;
  background: var(--surface-3);
  color: var(--muted);
  white-space: nowrap;
}
.dev-badge { font-size: 11px; padding: 1px 8px; border-radius: 999px; background: var(--surface-3); color: var(--muted); font-variant-numeric: tabular-nums; }
.dev-badge.pos { background: var(--positive-bg); color: var(--positive); }
.dev-badge.neg { background: var(--negative-bg); color: var(--negative); }
.bar-row { display: grid; grid-template-columns: 34px minmax(0, 1fr) 64px; align-items: center; gap: 8px; margin-top: 5px; }
.bar-tag { color: var(--muted); font-size: 11px; }
.bar-track { height: 10px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
.bar-fill { height: 100%; border-radius: 999px; min-width: 2px; transition: width 0.35s ease; }
.bar-target { background: #6366f1; }
.bar-current { background: #14b8a6; }
.bar-value { text-align: right; font-size: 12px; font-variant-numeric: tabular-nums; }

.stack-block { display: flex; flex-direction: column; gap: 10px; }
.stack-row { display: grid; grid-template-columns: 38px minmax(0, 1fr); gap: 8px; align-items: center; }
.stack-label { color: var(--muted); font-size: 12px; }
.stack-track { height: 28px; border-radius: 8px; background: var(--surface-3); overflow: hidden; display: flex; }
.stack-seg { height: 100%; min-width: 0; display: flex; align-items: center; justify-content: center; color: #fff; font-size: 11px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; padding: 0 3px; }
.stack-legend { display: flex; flex-direction: column; gap: 6px; margin-top: 14px; }
.stack-legend .legend-item { font-size: 12px; }

.chip-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--muted);
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12px;
  font-family: inherit;
  cursor: pointer;
  transition: all 0.15s ease;
  line-height: 1.4;
}
.chip:hover { border-color: var(--accent); color: var(--text); }
.chip.active { background: var(--info-bg); color: var(--text); border-color: rgba(99, 102, 241, 0.45); }
.chip-static { cursor: default; background: var(--surface-3); color: var(--text); border-color: transparent; }
.chart-wrap { position: relative; min-height: 300px; }
#chart-canvas { width: 100%; min-height: 300px; }
.nav-chart { display: block; width: 100%; height: auto; overflow: visible; }
.grid-line { stroke: var(--grid); stroke-width: 1; }
.grid-line.vertical { stroke-dasharray: 3 5; opacity: 0.65; }
.axis-label { fill: var(--muted); font-size: 11px; font-family: inherit; }
.crosshair { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 4 4; opacity: 0.8; }
.chart-tooltip {
  position: absolute;
  z-index: 10;
  pointer-events: none;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  box-shadow: var(--shadow);
  padding: 10px 12px;
  min-width: 230px;
  max-width: 340px;
  font-size: 12px;
}
.tt-date { font-weight: 700; margin-bottom: 6px; font-variant-numeric: tabular-nums; }
.tt-row { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; align-items: center; gap: 8px; padding: 2px 0; }
.tt-name { display: flex; align-items: center; gap: 6px; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.tt-val, .tt-ret { font-variant-numeric: tabular-nums; text-align: right; white-space: nowrap; }
.tt-ret { min-width: 58px; }

.table-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: 12px; }
table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
#holdings-table { min-width: 1080px; }
#rebalance-table { min-width: 590px; }
thead th {
  position: sticky;
  top: 0;
  background: var(--surface-2);
  color: var(--muted);
  font-weight: 600;
  font-size: 11.5px;
  text-align: left;
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
  z-index: 1;
}
thead th.right, tbody td.num { text-align: right; }
tbody td { padding: 9px 12px; border-bottom: 1px solid var(--border); vertical-align: middle; white-space: nowrap; }
tbody tr:last-child td { border-bottom: none; }
tbody tr:hover td { background: var(--surface-2); }
td.num { font-variant-numeric: tabular-nums; }
.name-cell { max-width: 190px; overflow: hidden; text-overflow: ellipsis; font-weight: 500; }

.corr-wrap { overflow-x: auto; padding-bottom: 4px; }
.corr-grid { display: grid; gap: 4px; min-width: 420px; }
.corr-corner, .corr-head, .corr-rowhead {
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  font-size: 11px;
  padding: 6px 3px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  white-space: nowrap;
}
.corr-rowhead { justify-content: flex-start; padding-left: 4px; }
.corr-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 40px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text);
  transition: transform 0.12s ease;
}
.corr-cell:hover { transform: scale(1.04); outline: 1px solid var(--border); }
.corr-cell.corr-strong { color: #ffffff; }
.corr-legend { display: flex; align-items: center; gap: 10px; margin-top: 12px; color: var(--muted); font-size: 11px; flex-wrap: wrap; }
.corr-legend-bar { width: 120px; height: 8px; border-radius: 999px; background: linear-gradient(90deg, rgba(59,130,246,0.75), rgba(148,163,184,0.18), rgba(239,68,68,0.75)); }

.inputs-row { display: grid; grid-template-columns: 1fr 1fr auto; gap: 10px; align-items: end; margin-bottom: 12px; }
.field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); min-width: 0; }
.field input {
  width: 100%;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 10px;
  padding: 8px 10px;
  font: inherit;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.field input:focus { outline: 2px solid rgba(99, 102, 241, 0.35); border-color: var(--accent); }
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border-radius: 10px;
  padding: 9px 14px;
  border: 1px solid transparent;
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  text-decoration: none;
  transition: all 0.15s ease;
}
.btn.primary { background: linear-gradient(135deg, #6366f1, #4f46e5); color: #fff; box-shadow: 0 6px 16px rgba(79, 70, 229, 0.25); }
.btn.primary:hover { filter: brightness(1.06); }
.btn.secondary { background: var(--surface-2); border-color: var(--border); color: var(--text); }
.btn.secondary:hover { border-color: var(--accent); }
.btn:disabled { opacity: 0.6; cursor: wait; }
.inline-error {
  margin-bottom: 10px;
  padding: 8px 10px;
  border-radius: 9px;
  background: var(--negative-bg);
  color: var(--negative);
  font-size: 12px;
}
.summary-grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin-bottom: 12px; }
.summary-card { background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px; min-width: 0; }
.summary-card span { display: block; color: var(--muted); font-size: 11px; }
.summary-card strong { display: block; font-size: 13px; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.action-tag { display: inline-flex; align-items: center; border-radius: 999px; padding: 2px 8px; font-size: 11px; font-weight: 600; white-space: nowrap; }
.action-buy { background: var(--positive-bg); color: var(--positive); }
.action-sell { background: var(--negative-bg); color: var(--negative); }
.action-hold { background: var(--surface-3); color: var(--muted); }

.hint-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.hint-item { display: flex; align-items: flex-start; gap: 10px; padding: 10px 12px; border-radius: 11px; font-size: 13px; border: 1px solid transparent; }
.hint-item.info { background: var(--info-bg); border-color: rgba(37, 99, 235, 0.16); }
.hint-item.warn { background: var(--warn-bg); border-color: rgba(217, 119, 6, 0.22); }
.hint-icon {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  flex: none;
  font-size: 12px;
  font-weight: 700;
  color: #fff;
  margin-top: 1px;
}
.hint-item.info .hint-icon { background: var(--info); }
.hint-item.warn .hint-icon { background: var(--warn); }

.models-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 14px; }
.model-card {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 15px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.model-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.model-id {
  display: inline-block;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  color: var(--accent);
  background: var(--info-bg);
  border-radius: 6px;
  padding: 1px 6px;
  margin-bottom: 4px;
}
.model-card h3 { margin: 0; font-size: 16px; }
.risk-badge { border-radius: 999px; padding: 2px 9px; font-size: 11px; font-weight: 600; white-space: nowrap; }
.risk-conservative { background: var(--info-bg); color: var(--info); }
.risk-steady { background: var(--positive-bg); color: var(--positive); }
.risk-balanced { background: var(--warn-bg); color: var(--warn); }
.risk-aggressive { background: var(--negative-bg); color: var(--negative); }
.model-meta { color: var(--muted); font-size: 12px; }
.model-forecast-note { font-size: 11.5px; color: var(--text); background: var(--info-bg); border-radius: 8px; padding: 7px 9px; line-height: 1.55; }
.model-desc { margin: 0; color: var(--text); font-size: 12.5px; line-height: 1.6; }
.model-stack { height: 16px; border-radius: 6px; overflow: hidden; display: flex; background: var(--surface-3); }
.model-stack-seg { height: 100%; min-width: 0; }
.model-cat-list { display: flex; flex-wrap: wrap; gap: 8px 12px; font-size: 11.5px; color: var(--muted); }
.model-cat-list .legend-item { gap: 4px; }
.model-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.model-metric { background: var(--surface); border: 1px solid var(--border); border-radius: 9px; padding: 7px 8px; min-width: 0; }
.model-metric span { display: block; color: var(--muted); font-size: 10.5px; }
.model-metric strong { display: block; font-size: 12px; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.model-sub { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; font-size: 11px; color: var(--muted); }
.model-sub-label { color: var(--muted); }
.model-tag { background: var(--surface-3); color: var(--text); border-radius: 6px; padding: 2px 6px; font-size: 11px; font-variant-numeric: tabular-nums; }
.model-hints { font-size: 11.5px; color: var(--muted); }
.model-hints summary { cursor: pointer; color: var(--accent); }
.model-hints ul { margin: 6px 0 0; padding-left: 16px; display: flex; flex-direction: column; gap: 3px; }
.model-card .btn { margin-top: auto; width: 100%; }
.model-risks { font-size: 11px; color: var(--warn); background: var(--warn-bg); border-radius: 8px; padding: 7px 9px; line-height: 1.5; }
.model-condition { font-size: 11.5px; color: var(--info); background: var(--info-bg); border-radius: 8px; padding: 7px 9px; line-height: 1.5; }
.model-condition ul { margin: 3px 0 0; padding-left: 15px; }
.pref-table { min-width: 720px; }
.pref-table td.wrap { white-space: normal; line-height: 1.5; }
.model-risks ul { margin: 3px 0 0; padding-left: 15px; }
.model-disclaimer { color: var(--muted); font-size: 11px; margin-top: 12px; border-top: 1px dashed var(--border); padding-top: 10px; }
.forecast-controls { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 10px; }
.forecast-controls .field { min-width: 110px; }
.field select {
  width: 100%;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 10px;
  padding: 8px 10px;
  font: inherit;
  font-size: 13px;
}
.forecast-summary { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }
.forecast-scenario-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 8px 0 14px; }
.forecast-scenario { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; font-size: 12px; }
.forecast-scenario h4 { margin: 0 0 6px; font-size: 13px; }
.forecast-assumptions { margin: 8px 0 0; padding-left: 18px; color: var(--muted); font-size: 12px; }
.forecast-assumptions li { margin-bottom: 4px; }
.model-controls { display: flex; flex-direction: column; align-items: flex-end; gap: 8px; }
.pool-toggle { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); cursor: pointer; user-select: none; }
.pool-toggle input { accent-color: var(--accent); width: 14px; height: 14px; }
.inline-note { border-radius: 10px; padding: 8px 12px; margin-bottom: 12px; font-size: 12px; background: var(--info-bg); color: var(--info); }
.inline-note.error { background: var(--negative-bg); color: var(--negative); }
.hithink-section .hithink-table { min-width: 760px; }
.hithink-section .sina-link { font-weight: 600; white-space: nowrap; }
.hithink-section .hithink-table td.wrap { white-space: normal; min-width: 170px; font-size: 11.5px; color: var(--muted); }
.hithink-note { line-height: 1.65; }
.hithink-details { margin-top: 12px; }
.hithink-details summary { cursor: pointer; color: var(--muted); font-size: 12px; }
.hithink-disclaimer { white-space: normal; line-height: 1.6; margin: 10px 0 6px; }
.small { font-size: 11.5px; }
.screen-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
.screen-cat-block { margin-top: 14px; }
.screen-cat-block:first-child { margin-top: 0; }
.screen-cat-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 8px; }
.screen-cat-head h3 { font-size: 14px; }
.screen-cat-head .sub { font-size: 11.5px; }
#screen-results .table-wrap { border-radius: 10px; }
.screen-table { min-width: 920px; }
.screen-table td.reasons-cell { white-space: normal; min-width: 170px; max-width: 280px; font-size: 11.5px; color: var(--muted); line-height: 1.45; }
.pass-tag { display: inline-block; background: var(--positive-bg); color: var(--positive); border-radius: 5px; padding: 1px 5px; font-size: 10.5px; margin: 1px 3px 1px 0; white-space: nowrap; }
.reject-details { margin-top: 8px; border: 1px dashed var(--border); border-radius: 10px; padding: 8px 12px; background: var(--surface-2); }
.reject-details summary { cursor: pointer; color: var(--muted); font-size: 12px; }
.reject-list { margin: 8px 0 0; padding-left: 18px; display: flex; flex-direction: column; gap: 6px; font-size: 12px; color: var(--muted); }
.reject-list strong { color: var(--text); font-weight: 600; }
.reject-list .reason-line { color: var(--negative); }
.footer { color: var(--muted); font-size: 11px; text-align: center; padding-top: 4px; }

/* 底部 Tab 导航与面板切换 */
.tab-panel { display: none; flex-direction: column; gap: 18px; min-width: 0; }
.tab-panel.active { display: flex; animation: tabFade 0.2s ease; }
.tab-panel[hidden] { display: none !important; }
@keyframes tabFade { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
.bottom-tabs {
  position: fixed;
  left: 50%;
  bottom: 14px;
  transform: translateX(-50%);
  z-index: 60;
  display: flex;
  align-items: stretch;
  justify-content: space-between;
  gap: 4px;
  width: min(680px, calc(100vw - 24px));
  padding: 7px 8px;
  border: 1px solid var(--border);
  border-radius: 18px;
  background: var(--surface);
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  -webkit-backdrop-filter: blur(16px);
  backdrop-filter: blur(16px);
  box-shadow: 0 10px 30px rgba(15, 23, 42, 0.18), 0 1px 2px rgba(15, 23, 42, 0.06);
  padding-bottom: calc(7px + env(safe-area-inset-bottom));
}
.tab-btn {
  flex: 1 1 0;
  min-width: 0;
  min-height: 48px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  border: 0;
  border-radius: 12px;
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.15;
  padding: 7px 4px;
  cursor: pointer;
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
  transition: background 0.15s ease, color 0.15s ease;
  white-space: nowrap;
}
.tab-btn svg { width: 20px; height: 20px; stroke: currentColor; fill: none; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; flex: none; }
.tab-btn:hover { color: var(--text); background: var(--surface-2); }
.tab-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.tab-btn.active, .tab-btn[aria-selected="true"] { color: var(--accent); background: var(--info-bg); }
.tab-btn.active svg { stroke: var(--accent); }
@media (min-width: 720px) {
  .bottom-tabs { width: auto; min-width: 620px; bottom: 18px; padding: 7px 10px; }
  .tab-btn { flex-direction: row; gap: 6px; font-size: 12.5px; padding: 8px 14px; }
}
@media (max-width: 680px) {
  .page { padding-bottom: calc(96px + env(safe-area-inset-bottom)); }
  .tab-panel { gap: 14px; }
  .bottom-tabs { bottom: 0; width: 100%; max-width: none; border-radius: 16px 16px 0 0; border-left: 0; border-right: 0; border-bottom: 0; padding: 6px 4px calc(6px + env(safe-area-inset-bottom)); gap: 0; }
  .tab-btn { font-size: 10px; padding: 6px 2px; gap: 2px; min-height: 50px; }
  .tab-btn svg { width: 19px; height: 19px; }
}


.evolution-kpis { margin-bottom: 12px; }
.evolution-run {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px 16px;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px;
  padding: 10px 12px; font-size: 12px; color: var(--muted); line-height: 1.55;
}
.evolution-run strong { color: var(--text); font-variant-numeric: tabular-nums; }
.evolution-change { margin: 10px 0 0; font-size: 12.5px; color: var(--text); }
.evolution-block { margin-top: 18px; }
.evolution-block h3 { font-size: 14px; margin: 0 0 8px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.evolution-note { font-size: 12px; color: var(--muted); margin: 4px 0 10px; line-height: 1.6; }
.evolution-warning {
  font-size: 12px; color: var(--warn); background: var(--warn-bg);
  border-radius: 10px; padding: 10px 12px; margin: 10px 0; line-height: 1.6;
}
.evolution-chart { background: var(--surface-2); border: 1px solid var(--border); border-radius: 12px; padding: 8px 6px 4px; }
.evolution-chart svg { display: block; width: 100%; height: auto; }
.eval-grid { stroke: var(--grid); stroke-width: 1; }
.eval-line { fill: none; stroke: var(--accent); stroke-width: 2.4; stroke-linejoin: round; stroke-linecap: round; }
.eval-area { fill: var(--info-bg); opacity: 0.55; }
.eval-dot { fill: var(--surface); stroke: var(--accent); stroke-width: 2; }
.eval-dot.last { fill: var(--accent); }
.eval-point-label { fill: var(--text); font-size: 11px; font-weight: 600; font-variant-numeric: tabular-nums; }
.evolution-scroll { max-height: 300px; overflow: auto; border: 1px solid var(--border); border-radius: 10px; }
.evolution-table { min-width: 880px; }
.evolution-rejected-table { min-width: 760px; }
.evolution-meta-table { min-width: 760px; }
.evolution-table td.cell-wrap, .evolution-rejected-table td.cell-wrap { white-space: normal; min-width: 220px; line-height: 1.45; }
.evolution-rejected-table td.reasons-cell { white-space: normal; color: var(--muted); min-width: 220px; font-size: 11.5px; line-height: 1.45; }
.evolution-details {
  margin-top: 10px; border: 1px dashed var(--border); border-radius: 10px;
  padding: 8px 12px; background: var(--surface-2);
}
.evolution-details summary { cursor: pointer; color: var(--muted); font-size: 12px; }
.evolution-details > .evolution-scroll { margin-top: 8px; }
.evolution-lesson {
  border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px;
  background: var(--surface-2); margin-bottom: 10px;
}
.evolution-lesson-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 6px; }
.evolution-lesson-title { font-size: 13px; }
.evolution-badge {
  display: inline-flex; align-items: center; border-radius: 999px;
  padding: 2px 9px; font-size: 11px; font-weight: 600; white-space: nowrap;
}
.evolution-badge.approved { background: var(--positive-bg); color: var(--positive); }
.evolution-badge.quarantined { background: var(--warn-bg); color: var(--warn); }
.evolution-badge.rejected { background: var(--negative-bg); color: var(--negative); }
.evolution-evidence { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px; margin-top: 8px; }
.evolution-evidence > div { background: var(--surface); border: 1px solid var(--border); border-radius: 9px; padding: 7px 9px; min-width: 0; }
.evolution-evidence span { display: block; color: var(--muted); font-size: 10.5px; }
.evolution-evidence strong { display: block; font-size: 12px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.evolution-json {
  margin: 8px 0 0; padding: 9px 10px; background: var(--surface); border: 1px solid var(--border);
  border-radius: 9px; font-size: 11px; line-height: 1.5; overflow-x: auto; white-space: pre-wrap;
}
.evolution-command-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.evolution-command-list li {
  background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px;
  padding: 7px 10px; font-size: 11.5px; overflow-x: auto; white-space: nowrap;
}
.evolution-links { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
@media (max-width: 1120px) {
  .evolution-two-col { grid-template-columns: 1fr; }
}

@media (max-width: 1120px) {
  .grid-two { grid-template-columns: 1fr; }
  .kpi-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 960px) {
  .grid-main { grid-template-columns: 1fr; }
  .meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 680px) {
  .page { padding: 14px 12px calc(96px + env(safe-area-inset-bottom)); gap: 14px; }
  .card { padding: 15px 14px; }
  .topbar { align-items: flex-start; }
  .meta-grid { width: 100%; gap: 8px 12px; }
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .kpi-card { padding: 13px 14px; }
  .kpi-value { font-size: 22px; }
  .inputs-row { grid-template-columns: 1fr 1fr; }
  .inputs-row .btn { grid-column: 1 / -1; }
  .summary-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .forecast-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .forecast-scenario-grid { grid-template-columns: 1fr; }
  .forecast-controls { width: 100%; align-items: stretch; }
  .forecast-controls .field { flex: 1 1 120px; }
  .section-head { align-items: flex-start; }
  .btn.primary { width: 100%; }
}
</style>
</head>
<body>
<div class="page">
  <header class="topbar card">
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none"><path d="M4 16l4.5-5 3.5 2.5L17 7l3 3" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </div>
      <div>
        <h1>基金组合仪表盘</h1>
        <div class="portfolio-name" id="portfolio-name">加载中…</div>
      </div>
    </div>
    <div class="meta-grid">
      <div class="meta-item"><span>数据区间</span><strong id="meta-range">-</strong></div>
      <div class="meta-item"><span>数据频率</span><strong id="meta-frequency">-</strong></div>
      <div class="meta-item"><span>当前总市值</span><strong id="meta-value">-</strong></div>
      <div class="meta-item"><span>无风险利率</span><strong id="meta-rf">-</strong></div>
    </div>
  </header>

  <div id="error-banner" class="banner error hidden" role="alert"></div>
  <div id="static-note" class="inline-note hidden" role="note"></div>

  <div class="tab-panel active" id="panel-overview" data-tab-panel="overview" role="tabpanel" aria-labelledby="tab-btn-overview" tabindex="0">
    <section class="kpi-grid" id="kpi-grid" aria-label="组合关键指标"></section>
    <div class="grid-main">
      <section class="card" aria-labelledby="allocation-title">
        <div class="section-head">
          <div>
            <h2 id="allocation-title">目标权重 vs 当前权重</h2>
            <p>按最新净值计算当前权重，偏差 = 当前权重 − 目标权重</p>
          </div>
        </div>
        <div class="legend-row">
          <span class="legend-item"><i class="swatch swatch-target"></i>目标权重</span>
          <span class="legend-item"><i class="swatch swatch-current"></i>当前权重</span>
        </div>
        <div id="weight-bars" class="weight-list"></div>
      </section>

      <section class="card" aria-labelledby="category-title">
        <div class="section-head">
          <div>
            <h2 id="category-title">类别分布</h2>
            <p>目标与当前权重按基金类别汇总</p>
          </div>
        </div>
        <div class="stack-block">
          <div class="stack-row">
            <span class="stack-label">目标</span>
            <div class="stack-track" id="cat-target-stack"></div>
          </div>
          <div class="stack-row">
            <span class="stack-label">当前</span>
            <div class="stack-track" id="cat-current-stack"></div>
          </div>
        </div>
        <div class="stack-legend" id="cat-legend"></div>
      </section>
    </div>
    <section class="card" aria-labelledby="models-title">
      <div class="section-head">
        <div>
          <h2 id="models-title">模型组合推荐（纯指数基金）</h2>
          <p>仅使用红利、海外（纳指100/标普500）、债券、货币指数基金，以及仅在低估时配置的创业板/科创50条件卫星；黄金 518880 仅作为 10a/10c 各 5% 小仓位避险卫星（不加入 6a/8a/10d）；不配置A股宽基。模型名中的 6%/8%/10% 是<b>目标档位（命名/非承诺）</b>，同时展示当前估值下 10 年预期中位、p5~p95、P(≥目标档位)、低于本金概率与 10 年真实回测交叉验证。</p>
        </div>
        <div class="model-controls">
          <div class="chip-row" id="model-filter" role="group" aria-label="模型目标收益筛选">
            <button type="button" class="chip active" data-model-filter="all">全部</button>
            <button type="button" class="chip" data-model-filter="6">6%</button>
            <button type="button" class="chip" data-model-filter="8">8%</button>
            <button type="button" class="chip" data-model-filter="10">10%</button>
          </div>
          <label class="pool-toggle"><input type="checkbox" id="model-use-pool"> 使用指数基金池优选（类别/子类内按得分加权，单一基金一般≤35%）</label>
        </div>
      </div>
      <div id="model-status" class="inline-note hidden" role="status"></div>
      <div id="models-grid" class="models-grid"></div>
      <div id="model-disclaimer" class="model-disclaimer"></div>
    </section>
    __HITHINK_SECTION__
    __DIVIDEND_FUND_SECTION__
  </div>

  <div class="tab-panel" id="panel-trend" data-tab-panel="trend" role="tabpanel" aria-labelledby="tab-btn-trend" tabindex="0" hidden>
    <section class="card" aria-labelledby="chart-title">
      <div class="section-head">
        <div>
          <h2 id="chart-title">净值走势</h2>
          <p>起点归一化为 1.000，便于横向比较；悬停查看日期、净值与区间涨跌幅</p>
        </div>
        <div class="chip-row" id="chart-controls"></div>
      </div>
      <div class="chart-wrap" id="chart-wrap">
        <div id="chart-canvas"></div>
        <div id="chart-tooltip" class="chart-tooltip hidden"></div>
      </div>
    </section>
  <section class="card" aria-labelledby="trend-metrics-title">
    <div class="section-head">
      <div>
        <h2 id="trend-metrics-title">趋势与回撤指标</h2>
        <p>区间收益、年化收益、年化波动、最大回撤与夏普比率</p>
      </div>
    </div>
    <div id="trend-kpis" class="kpi-grid" aria-label="趋势区间关键指标"></div>
  </section>
  </div>

  <div class="tab-panel" id="panel-holdings" data-tab-panel="holdings" role="tabpanel" aria-labelledby="tab-btn-holdings" tabindex="0" hidden>
    <section class="card" aria-labelledby="holdings-title">
      <div class="section-head">
        <div>
          <h2 id="holdings-title">持仓明细</h2>
          <p>配置、市值与各基金绩效指标</p>
        </div>
      </div>
      <div class="table-wrap">
        <table id="holdings-table">
          <thead>
            <tr>
              <th>代码</th>
              <th>名称</th>
              <th>类别</th>
              <th class="right">目标权重</th>
              <th class="right">当前权重</th>
              <th class="right">偏差</th>
              <th class="right">最新净值</th>
              <th class="right">当前市值</th>
              <th class="right">区间收益</th>
              <th class="right">年化收益</th>
              <th class="right">年化波动</th>
              <th class="right">最大回撤</th>
              <th class="right">夏普比率</th>
            </tr>
          </thead>
          <tbody id="holdings-body"></tbody>
        </table>
      </div>
    </section>
  </div>

  <div class="tab-panel" id="panel-corr" data-tab-panel="corr" role="tabpanel" aria-labelledby="tab-btn-corr" tabindex="0" hidden>
      <section class="card" aria-labelledby="corr-title">
        <div class="section-head">
          <div>
            <h2 id="corr-title">相关性热力图</h2>
            <p>基于共同交易日日收益率的皮尔逊相关系数</p>
          </div>
        </div>
        <div id="corr-wrap" class="corr-wrap"></div>
        <div class="corr-legend">
          <span>负相关</span>
          <span class="corr-legend-bar" aria-hidden="true"></span>
          <span>正相关</span>
          <span class="muted">（颜色越深表示相关性绝对值越大）</span>
        </div>
      </section>
  </div>

  <div class="tab-panel" id="panel-rebalance" data-tab-panel="rebalance" role="tabpanel" aria-labelledby="tab-btn-rebalance" tabindex="0" hidden>
      <section class="card" aria-labelledby="rebalance-title">
        <div class="section-head">
          <div>
            <h2 id="rebalance-title">再平衡面板</h2>
            <p id="rebalance-mode" class="sub">-</p>
          </div>
        </div>
        <div class="inputs-row">
          <label class="field" for="cash-input">
            <span>可用现金（元）</span>
            <input id="cash-input" type="number" min="0" step="100" value="0" inputmode="decimal" autocomplete="off">
          </label>
          <label class="field" for="rf-input">
            <span>无风险利率（%）</span>
            <input id="rf-input" type="number" step="0.1" value="2" inputmode="decimal" autocomplete="off">
          </label>
          <button id="refresh-btn" class="btn secondary" type="button">刷新</button>
        </div>
        <div id="input-error" class="inline-error hidden" role="alert"></div>
        <div id="rebalance-summary" class="summary-grid"></div>
        <div class="table-wrap">
          <table id="rebalance-table">
            <thead>
              <tr>
                <th>代码</th>
                <th>基金</th>
                <th class="right">当前市值</th>
                <th class="right">目标市值</th>
                <th>操作</th>
                <th class="right">金额</th>
              </tr>
            </thead>
            <tbody id="rebalance-body"></tbody>
          </table>
        </div>
      </section>
    <section class="card" aria-labelledby="hint-title">
      <div class="section-head">
        <div>
          <h2 id="hint-title">分散度与风险提示</h2>
          <p>根据基金数量、单一基金/类别集中度与相关性自动生成</p>
        </div>
        <a id="download-report" class="btn primary" href="/api/report?download=1" download="fund_portfolio_report.md">下载 Markdown 报告</a>
      </div>
      <ul id="hint-list" class="hint-list"></ul>
    </section>
  </div>

  <div class="tab-panel" id="panel-more" data-tab-panel="more" role="tabpanel" aria-labelledby="tab-btn-more" tabindex="0" hidden>
    <section class="card" aria-labelledby="forecast-title" id="forecast-section">
      <div class="section-head">
        <div>
          <h2 id="forecast-title">前瞻预测 / 情景与概率</h2>
          <p>透明前瞻收益假设 + 历史波动率/相关性（不足用假设）+ 肥尾蒙特卡洛；概率推演不是预测或承诺，不构成投资建议</p>
        </div>
        <div class="forecast-controls">
          <label class="field" for="forecast-model">
            <span>模型组合</span>
            <select id="forecast-model">
              <option value="6a">6a 稳健红利固收+</option>
              <option value="8a">8a 红利+美股平衡</option>
              <option value="10a">10a 红利+低估成长+美股</option>
              <option value="10c" selected>10c 美股红利·压舱石</option>
              <option value="10d">10d 纯三指数进取</option>
            </select>
          </label>
          <label class="field" for="forecast-years">
            <span>持有期限</span>
            <select id="forecast-years">
              <option value="1">1 年</option>
              <option value="3">3 年</option>
              <option value="5">5 年</option>
              <option value="10" selected>10 年</option>
            </select>
          </label>
          <label class="field" for="forecast-target">
            <span>目标年化（%）</span>
            <input id="forecast-target" type="number" min="0.1" max="100" step="0.5" value="10" inputmode="decimal" autocomplete="off">
          </label>
          <button id="forecast-run" class="btn secondary" type="button">运行预测</button>
          <a id="forecast-page-link" class="btn secondary hidden" href="forecast.html">打开完整预测页 →</a>
        </div>
      </div>
      <div id="forecast-status" class="inline-note hidden" role="status"></div>
      <div id="forecast-content"></div>
      <div id="forecast-disclaimer" class="model-disclaimer"></div>
    </section>
    <section class="card" id="preference-section" aria-labelledby="preference-title">
      <div class="section-head">
        <div>
          <h2 id="preference-title">投资偏好、条件卫星与真实数据结论</h2>
          <p>用户偏好范围：A股只认可红利指数与「低估时的创业板/科创50」；美股认可纳指100/标普500；黄金 518880 仅作 10a/10c 各 5% 小仓位避险卫星；不配置沪深300等A股宽基与主动基金</p>
        </div>
      </div>
      <div class="inline-note" role="note">
        条件卫星：创业板指（399006）与科创50（000688）仅在历史估值分位 ≤ 30% 时配置；真实估值快照（蛋卷基金指数估值 API，截至 2026-12-31）：创业板指 低估→已触发（综合分位 9.1%，实际 10%）；科创50 中性→未触发（综合分位 43.6%，5% 转入货币）。红利默认标的已改为 <strong>博时中证红利低波动100ETF联接A / 博时红利低波100 A（021550.OF，场外联接）</strong>，跟踪 930955.CSI 红利低波100；其 PE 9.36 / PB 0.79 / 股息率 4.90%（中证指数官方 factsheet，as_of 2026-11-30），历史分位 pending_data（蛋卷无覆盖），不与 H30269 混用。H30269 红利低波（512890 跟踪，与 930955 不是同一指数）综合分位 72.7% 仍单独列示为高估；上证红利 000015 84.3% / 中证红利 000922 76.2%。10 年预测已计入估值均值回归拖累，新增资金宜分批避免追高。美股 NDX 46.7% / SP500 52.3%（中性）仅作信息展示与风险提示，不纳入机械估值均值回归（included_in_mean_reversion=false），三情景下美股预期收益一致。黄金 518880 仅 10a/10c 各 5% 小仓位避险卫星。
      </div>
      <div class="inline-note" role="note">
        数据结论：科创板/创业板是「高波动、高回撤、长期从高点买入可能亏钱」的高 Beta 资产，只能作为严格低估才买的小仓位卫星，不能与红利/美股同等长期重仓；两者相关性约 0.85，不互为分散。红利+美股（+债券/货币压舱石）是数据支持的核心；10 年周期视角见下方「10 年周期视角」区块（2016-01~2026-12 真实数据，历史不代表未来）。以下为真实复权净值统计（2021-12~2026-12 短窗口；黄金为 2022-2026 真实数据；021550.OF 成立 2024-07-19 仅约 2.45 年短历史，单独标注，不冒充 10 年）。
      </div>
      <div class="table-wrap">
        <table class="pref-table">
          <thead><tr><th>标的</th><th class="right">年化收益</th><th class="right">年化波动</th><th class="right">最大回撤</th><th class="right">2026 年</th><th class="right">夏普</th></tr></thead>
          <tbody>
            <tr><td><strong>博时红利低波100 A（021550.OF，2024-07 成立短历史，默认红利标的）</strong></td><td class="num">+9.9%（成立以来 2.45 年）</td><td class="num">14.1%</td><td class="num">12.1%（近1年11.83%）</td><td class="num">+6.7%</td><td class="num">0.56</td></tr>
            <tr><td>科创50（588000/588080/588090）</td><td class="num">约 -2.9% ~ -3.4%</td><td class="num">34.1%</td><td class="num">约 55.5%</td><td class="num">约 -11.3%</td><td class="num">约 -0.14</td></tr>
            <tr><td>创业板指（159915）</td><td class="num">-7.9%</td><td class="num">31.6%</td><td class="num">55.7%</td><td class="num">-31.6%</td><td class="num">-0.31</td></tr>
            <tr><td>红利低波（512890，原场内备选/对比，H30269）</td><td class="num">+10.8%</td><td class="num">15.6%</td><td class="num">14.0%</td><td class="num">+7.2%</td><td class="num">0.57</td></tr>
            <tr><td>红利ETF（510880）</td><td class="num">+6.4%</td><td class="num">11.4%</td><td class="num">10.0%</td><td class="num">+10.4%</td><td class="num">-</td></tr>
            <tr><td>纳指100（513100）</td><td class="num">+12.4%</td><td class="num">23.8%</td><td class="num">29.8%</td><td class="num">+3.1%</td><td class="num">-</td></tr>
            <tr><td>标普500（513500）</td><td class="num">+11.6%</td><td class="num">17.5%</td><td class="num">19.5%</td><td class="num">+1.3%</td><td class="num">-</td></tr>
            <tr><td>国债ETF（511010）</td><td class="num">+3.1%</td><td class="num">1.3%</td><td class="num">1.5%</td><td class="num">-</td><td class="num">-</td></tr>
            <tr><td>货币（511880）</td><td class="num">+1.2%</td><td class="num">0.1%</td><td class="num">-</td><td class="num">-</td><td class="num">-</td></tr>
            <tr><td>黄金（518880，仅 10a/10c 5% 卫星）</td><td class="num">+15.0%</td><td class="num">18.5%</td><td class="num">39.4%</td><td class="num">-21.7%</td><td class="num">0.71</td></tr>
          </tbody>
        </table>
      </div>
    </section>
    <section class="card" id="screening-section" aria-labelledby="screening-title">
      <div class="section-head">
        <div>
          <h2 id="screening-title">选基 / 指数基金池</h2>
          <p>仅被动指数基金/ETF/联接/QDII指数/债券指数/货币或同业存单指数：硬性门槛 + 指数类别相对排名 / 综合打分 + 相关性去重（真实数据截至 2026-12-31）</p>
        </div>
        <div class="chip-row" id="screen-rule-filter" role="group" aria-label="筛选规则">
          <button type="button" class="chip" data-screen-rule="index">指数筛选</button>
          <button type="button" class="chip active" data-screen-rule="index_strict">指数严选</button>
          <button type="button" class="chip" data-screen-rule="4433">4433 排名</button>
          <button type="button" class="chip" data-screen-rule="all">仅硬门槛</button>
        </div>
      </div>
      <div class="screen-toolbar">
        <div class="chip-row" id="screen-category-filter" role="group" aria-label="指数类别筛选">
          <button type="button" class="chip active" data-screen-category="all">全部指数类别</button>
          <button type="button" class="chip" data-screen-category="红利指数">红利指数</button>
          <button type="button" class="chip" data-screen-category="创业板指数">创业板指数（条件）</button>
          <button type="button" class="chip" data-screen-category="科创板指数">科创板指数（条件）</button>
          <button type="button" class="chip" data-screen-category="海外指数">海外指数</button>
          <button type="button" class="chip" data-screen-category="债券指数">债券指数</button>
          <button type="button" class="chip" data-screen-category="货币指数">货币指数</button>
        </div>
      </div>
      <div id="screen-status" class="inline-note hidden" role="status"></div>
      <div id="screen-results"></div>
      <div id="screen-disclaimer" class="model-disclaimer"></div>
    </section>
    <section class="card" id="evolution-section" aria-labelledby="evolution-title">
      <div class="section-head">
        <div>
          <h2 id="evolution-title">自我进化（RSI）｜机制与证据</h2>
          <p>来自 evolution_demo/ 的真实产物：决策账本 → 前瞻评分 → 证据门控 → 遗传进化 → 版本晋升/回滚（回测/模拟推演，不代表未来收益，不构成投资建议）</p>
        </div>
        <div class="chip-row" id="evolution-link-row"></div>
      </div>
      <div id="evolution-status" class="inline-note">正在读取自我进化数据…</div>
      <div id="evolution-content"></div>
    </section>
  </div>

    <footer class="footer">本地离线运行 · Python 标准库服务 · 数据来自本地组合配置与净值 CSV · 不构成投资建议</footer>

</div>

<nav id="bottom-tab-nav" class="bottom-tabs" role="tablist" aria-label="仪表盘分区导航">
  <button type="button" class="tab-btn active" id="tab-btn-overview" role="tab" aria-selected="true" aria-controls="panel-overview" data-tab="overview" tabindex="0">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M9.5 21v-6h5v6"/></svg><span>总览</span>
  </button>
  <button type="button" class="tab-btn" id="tab-btn-trend" role="tab" aria-selected="false" aria-controls="panel-trend" data-tab="trend" tabindex="-1">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3v18h18"/><path d="m7 14 4-4 3 3 5-6"/></svg><span>趋势</span>
  </button>
  <button type="button" class="tab-btn" id="tab-btn-holdings" role="tab" aria-selected="false" aria-controls="panel-holdings" data-tab="holdings" tabindex="-1">
    <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 10h18"/><path d="M9 10v10"/></svg><span>持仓</span>
  </button>
  <button type="button" class="tab-btn" id="tab-btn-corr" role="tab" aria-selected="false" aria-controls="panel-corr" data-tab="corr" tabindex="-1">
    <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg><span>相关性</span>
  </button>
  <button type="button" class="tab-btn" id="tab-btn-rebalance" role="tab" aria-selected="false" aria-controls="panel-rebalance" data-tab="rebalance" tabindex="-1">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h13"/><path d="m14 3 4 4-4 4"/><path d="M20 17H7"/><path d="m10 13-4 4 4 4"/></svg><span>再平衡</span>
  </button>
  <button type="button" class="tab-btn" id="tab-btn-more" role="tab" aria-selected="false" aria-controls="panel-more" data-tab="more" tabindex="-1">
    <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/><rect x="3" y="3" width="18" height="18" rx="4"/></svg><span>更多</span>
  </button>
</nav>

<script>window.__INITIAL_DATA__ = __INITIAL_DATA_JSON__;</script>
__STATIC_BOOTSTRAP__
<script>
(function () {
  'use strict';
  var STATIC_MODE = !!window.__STATIC_MODE__;

  var CATEGORY_COLORS = ['#6366f1', '#14b8a6', '#f59e0b', '#ec4899', '#0ea5e9', '#8b5cf6', '#ef4444', '#84cc16', '#06b6d4', '#f97316'];
  var MODEL_CATEGORY_COLORS = {
    '红利指数': '#f59e0b',
    '创业板指数': '#ec4899',
    '科创板指数': '#8b5cf6',
    '海外指数': '#0ea5e9',
    '债券指数': '#14b8a6',
    '货币指数': '#64748b'
  };
  var MODEL_CATEGORIES = ['红利指数', '创业板指数', '科创板指数', '海外指数', '债券指数', '货币指数'];
  var FUND_COLORS = ['#0ea5e9', '#f59e0b', '#10b981', '#ec4899', '#8b5cf6', '#ef4444', '#14b8a6', '#f97316'];
  var PORTFOLIO_COLOR = '#6366f1';
  var ACTION_LABELS = { buy: '买入', sell: '卖出', hold: '持有' };
  var state = {
    data: null,
    activeTab: 'overview',
    activeFunds: new Set(),
    fundsInitialized: false,
    requestSeq: 0,
    debounceTimer: null,
    modelsPayload: null,
    modelFilter: 'all',
    screening: null,
    screenCategory: 'all',
    screenRule: 'index_strict',
    screenSeq: 0,
    activeModelId: null,
    activeModelUsePool: false
  };

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  function num(value) {
    return (typeof value === 'number' && Number.isFinite(value)) ? value : null;
  }

  function fmtPct(value, options) {
    options = options || {};
    var digits = options.digits === undefined ? 2 : options.digits;
    var v = num(value);
    if (v === null) return '-';
    var scaled = v * 100;
    if (Math.abs(scaled) < 0.5 * Math.pow(10, -digits)) scaled = 0;
    var text = scaled.toFixed(digits) + '%';
    if (options.signed && scaled > 0) text = '+' + text;
    return text;
  }

  function fmtMoney(value) {
    var v = num(value);
    if (v === null) return '-';
    if (Math.abs(v) < 0.005) v = 0;
    return v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function fmtNum(value, digits) {
    var d = digits === undefined ? 2 : digits;
    var v = num(value);
    if (v === null) return '-';
    if (Math.abs(v) < 0.5 * Math.pow(10, -d)) v = 0;
    return v.toFixed(d);
  }

  function signClass(value) {
    var v = num(value);
    if (v === null || Math.abs(v) < 1e-12) return '';
    return v > 0 ? 'pos' : 'neg';
  }

  function frequencyLabel(meta) {
    var label = meta.frequency === 'weekly' ? '周频' : '日频';
    return label + ' · 年化因子 ' + meta.annualization_factor;
  }

  function showBanner(message) {
    var el = $('error-banner');
    el.textContent = message;
    el.classList.remove('hidden');
  }

  function hideBanner() {
    $('error-banner').classList.add('hidden');
  }

  function showInputError(message) {
    var el = $('input-error');
    el.textContent = message;
    el.classList.remove('hidden');
  }

  function hideInputError() {
    $('input-error').classList.add('hidden');
  }

  var TAB_ORDER = ['overview', 'trend', 'holdings', 'corr', 'rebalance', 'more'];
  var TAB_HASH_ALIASES = {
    'chart-title': 'trend',
    'chart-wrap': 'trend',
    'evolution-section': 'more',
    'forecast-section': 'more',
    'preference-section': 'more',
    'screening-section': 'more',
    'screening-title': 'more',
    'holdings-table': 'holdings',
    'corr-title': 'corr',
    'rebalance-title': 'rebalance'
  };

  function tabButtons() {
    var nav = $('bottom-tab-nav');
    if (!nav) return [];
    return Array.prototype.slice.call(nav.querySelectorAll('[role="tab"][data-tab]'));
  }

  function closestTabPanel(el) {
    var node = el;
    while (node && node !== document) {
      if (node.getAttribute && node.getAttribute('data-tab-panel')) return node;
      node = node.parentElement;
    }
    return null;
  }

  function activateTab(tab, options) {
    options = options || {};
    if (TAB_ORDER.indexOf(tab) < 0) tab = 'overview';
    state.activeTab = tab;
    var panels = document.querySelectorAll('[data-tab-panel]');
    Array.prototype.forEach.call(panels, function (panel) {
      var active = panel.getAttribute('data-tab-panel') === tab;
      panel.classList.toggle('active', active);
      if (active) panel.removeAttribute('hidden');
      else panel.setAttribute('hidden', '');
    });
    tabButtons().forEach(function (button) {
      var active = button.getAttribute('data-tab') === tab;
      button.classList.toggle('active', active);
      button.setAttribute('aria-selected', active ? 'true' : 'false');
      button.setAttribute('tabindex', active ? '0' : '-1');
      if (active && options.focus) button.focus();
    });
    if (tab === 'trend' && state.data) {
      try { drawChart(); } catch (err) { /* 保持页面可用 */ }
    }
    if (options.updateHash) {
      var desired = '#' + tab;
      if (window.location.hash !== desired) {
        try { window.history.replaceState(null, '', desired); } catch (err) { /* 忽略不支持的环境 */ }
      }
    }
    if (options.scrollTop) {
      try { window.scrollTo({ top: 0, behavior: 'auto' }); }
      catch (err) { window.scrollTo(0, 0); }
    }
  }

  function resolveHashTarget(hash) {
    var raw = String(hash || '').replace(/^#/, '');
    if (!raw) return null;
    try { raw = decodeURIComponent(raw); } catch (err) { /* 保留原始值 */ }
    if (raw.indexOf('tab-') === 0 && TAB_ORDER.indexOf(raw.slice(4)) >= 0) {
      return { tab: raw.slice(4), target: null };
    }
    if (TAB_ORDER.indexOf(raw) >= 0) return { tab: raw, target: null };
    var target = document.getElementById(raw);
    if (target) {
      var panel = closestTabPanel(target);
      if (panel) return { tab: panel.getAttribute('data-tab-panel'), target: target };
    }
    if (TAB_HASH_ALIASES[raw]) {
      return { tab: TAB_HASH_ALIASES[raw], target: target || document.getElementById(raw) };
    }
    return null;
  }

  function applyHashTab(options) {
    options = options || {};
    var info = resolveHashTarget(window.location.hash);
    if (!info) return false;
    activateTab(info.tab, { scrollTop: !info.target });
    if (info.target) {
      var scroll = function () {
        try { info.target.scrollIntoView({ behavior: options.smooth ? 'smooth' : 'auto', block: 'start' }); }
        catch (err) { info.target.scrollIntoView(); }
      };
      if (options.deferred) setTimeout(scroll, 60);
      else scroll();
    }
    return true;
  }

  function initTabs() {
    var buttons = tabButtons();
    if (!buttons.length) return;
    buttons.forEach(function (button, index) {
      button.addEventListener('click', function () {
        activateTab(button.getAttribute('data-tab'), { scrollTop: true, updateHash: true });
      });
      button.addEventListener('keydown', function (event) {
        var key = event.key;
        var next = index;
        if (key === 'ArrowRight' || key === 'ArrowDown') next = (index + 1) % buttons.length;
        else if (key === 'ArrowLeft' || key === 'ArrowUp') next = (index - 1 + buttons.length) % buttons.length;
        else if (key === 'Home') next = 0;
        else if (key === 'End') next = buttons.length - 1;
        else return;
        event.preventDefault();
        buttons[next].focus();
        activateTab(buttons[next].getAttribute('data-tab'), { updateHash: true });
      });
    });
    window.addEventListener('hashchange', function () {
      applyHashTab({ smooth: true, deferred: true });
    });
  }

  function seriesColor(code) {
    var data = state.data || {};
    var codes = (data.correlation && data.correlation.codes) || [];
    var index = codes.indexOf(code);
    if (index < 0) index = 0;
    return FUND_COLORS[index % FUND_COLORS.length];
  }

  function renderHeader(data) {
    var meta = data.portfolio || {};
    var allocation = data.allocation || {};
    $('portfolio-name').textContent = meta.name || '未命名组合';
    $('meta-range').textContent = (meta.start_date || '-') + ' ~ ' + (meta.as_of || '-');
    $('meta-frequency').textContent = frequencyLabel(meta);
    var currency = meta.base_currency || '';
    $('meta-value').textContent = fmtMoney(allocation.total_value) + (currency ? ' ' + currency : '');
    $('meta-rf').textContent = fmtPct(meta.risk_free_rate);
  }

  function renderKpis(data) {
    var perf = (data.performance && data.performance.portfolio) || {};
    var meta = data.portfolio || {};
    var sharpeText = num(perf.sharpe_ratio) === null ? '-' : fmtNum(perf.sharpe_ratio, 2);
    var cards = [
      {
        label: '区间收益率',
        value: fmtPct(perf.period_return),
        tone: signClass(perf.period_return),
        note: (meta.start_date || '-') + ' ~ ' + (meta.as_of || '-')
      },
      {
        label: '年化收益率',
        value: fmtPct(perf.annualized_return),
        tone: signClass(perf.annualized_return),
        note: '几何年化'
      },
      {
        label: '年化波动率',
        value: fmtPct(perf.annualized_volatility),
        tone: '',
        note: '收益标准差 × √年化因子'
      },
      {
        label: '最大回撤',
        value: fmtPct(perf.max_drawdown),
        tone: num(perf.max_drawdown) > 0 ? 'neg' : '',
        note: '历史峰值至谷底最大跌幅'
      },
      {
        label: '夏普比率',
        value: sharpeText,
        tone: signClass(perf.sharpe_ratio),
        note: '无风险利率 ' + fmtPct(meta.risk_free_rate)
      }
    ];
    var kpiHtml = cards.map(function (card) {
      return '<div class="kpi-card">' +
        '<div class="kpi-label"><span>' + esc(card.label) + '</span></div>' +
        '<div class="kpi-value ' + card.tone + '">' + esc(card.value) + '</div>' +
        '<div class="kpi-note">' + esc(card.note) + '</div>' +
        '</div>';
    }).join('');
    var kpiGrid = $('kpi-grid');
    if (kpiGrid) kpiGrid.innerHTML = kpiHtml;
    var trendKpis = $('trend-kpis');
    if (trendKpis) trendKpis.innerHTML = kpiHtml;
  }

  function renderAllocation(data) {
    var funds = (data.allocation && data.allocation.funds) || [];
    var container = $('weight-bars');
    if (!funds.length) {
      container.innerHTML = '<div class="empty">暂无配置数据</div>';
      return;
    }
    container.innerHTML = funds.map(function (row, index) {
      var target = Math.max(0, Math.min(100, (num(row.target_weight) || 0) * 100));
      var current = Math.max(0, Math.min(100, (num(row.current_weight) || 0) * 100));
      var devClass = signClass(row.weight_deviation);
      return '<div class="weight-item">' +
        '<div class="weight-head">' +
          '<div class="weight-name">' +
            '<span class="swatch" style="background:' + CATEGORY_COLORS[index % CATEGORY_COLORS.length] + '"></span>' +
            '<span class="fund-name">' + esc(row.name) + '</span>' +
            '<code>' + esc(row.code) + '</code>' +
            '<span class="cat-badge">' + esc(row.category) + '</span>' +
          '</div>' +
          '<span class="dev-badge ' + devClass + '">偏差 ' + esc(fmtPct(row.weight_deviation, { signed: true })) + '</span>' +
        '</div>' +
        '<div class="bar-row">' +
          '<span class="bar-tag">目标</span>' +
          '<div class="bar-track"><div class="bar-fill bar-target" style="width:' + target.toFixed(2) + '%"></div></div>' +
          '<span class="bar-value">' + esc(fmtPct(row.target_weight)) + '</span>' +
        '</div>' +
        '<div class="bar-row">' +
          '<span class="bar-tag">当前</span>' +
          '<div class="bar-track"><div class="bar-fill bar-current" style="width:' + current.toFixed(2) + '%"></div></div>' +
          '<span class="bar-value">' + esc(fmtPct(row.current_weight)) + '</span>' +
        '</div>' +
      '</div>';
    }).join('');
  }

  function renderCategory(data) {
    var items = (data.allocation && data.allocation.category_distribution) || [];
    var targetEl = $('cat-target-stack');
    var currentEl = $('cat-current-stack');
    var legendEl = $('cat-legend');
    if (!items.length) {
      targetEl.innerHTML = '<span class="empty-inline muted">暂无数据</span>';
      currentEl.innerHTML = '';
      legendEl.innerHTML = '';
      return;
    }
    function stackHtml(key) {
      return items.map(function (item, index) {
        var weight = Math.max(0, Math.min(1, num(item[key]) || 0));
        var pct = weight * 100;
        var label = pct >= 7 ? esc(item.category) + ' ' + fmtPct(weight) : '';
        return '<div class="stack-seg" style="width:' + pct.toFixed(2) + '%;background:' +
          CATEGORY_COLORS[index % CATEGORY_COLORS.length] + '" title="' + esc(item.category) + ' ' +
          (key === 'target_weight' ? '目标' : '当前') + ' ' + esc(fmtPct(weight)) + '">' + label + '</div>';
      }).join('');
    }
    targetEl.innerHTML = stackHtml('target_weight');
    currentEl.innerHTML = stackHtml('current_weight');
    legendEl.innerHTML = items.map(function (item, index) {
      return '<div class="legend-item"><i class="swatch" style="background:' +
        CATEGORY_COLORS[index % CATEGORY_COLORS.length] + '"></i>' + esc(item.category) +
        ' <span class="muted">目标 ' + esc(fmtPct(item.target_weight)) + ' · 当前 ' + esc(fmtPct(item.current_weight)) + '</span></div>';
    }).join('');
  }

  function renderChartControls(data) {
    var controls = $('chart-controls');
    var codes = (data.correlation && data.correlation.codes) || [];
    var fundMap = {};
    ((data.allocation && data.allocation.funds) || []).forEach(function (fund) { fundMap[fund.code] = fund; });
    var html = '<span class="chip chip-static"><i class="swatch" style="background:' + PORTFOLIO_COLOR + '"></i>组合</span>';
    html += codes.map(function (code) {
      var fund = fundMap[code] || { name: code };
      var active = state.activeFunds.has(code);
      return '<button type="button" class="chip' + (active ? ' active' : '') + '" data-code="' + esc(code) +
        '" aria-pressed="' + (active ? 'true' : 'false') + '"><i class="swatch" style="background:' + seriesColor(code) +
        '"></i>' + esc(code) + ' ' + esc(fund.name || '') + '</button>';
    }).join('');
    controls.innerHTML = html;
    controls.querySelectorAll('button[data-code]').forEach(function (button) {
      button.addEventListener('click', function () {
        var code = button.getAttribute('data-code');
        if (state.activeFunds.has(code)) state.activeFunds.delete(code);
        else state.activeFunds.add(code);
        renderChartControls(state.data);
        drawChart();
      });
    });
  }

  function niceStep(span, targetTicks) {
    if (!(span > 0)) return 0.1;
    var raw = span / targetTicks;
    var magnitude = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10));
    var normalized = raw / magnitude;
    var step;
    if (normalized <= 1) step = 1;
    else if (normalized <= 2) step = 2;
    else if (normalized <= 2.5) step = 2.5;
    else if (normalized <= 5) step = 5;
    else step = 10;
    return step * magnitude;
  }

  function drawChart() {
    var data = state.data;
    var canvas = $('chart-canvas');
    var tooltip = $('chart-tooltip');
    if (!canvas || !tooltip) return;
    var nav = data && data.nav_series;
    if (!nav || !Array.isArray(nav.dates) || !nav.dates.length) {
      canvas.innerHTML = '<div class="empty">暂无净值数据</div>';
      tooltip.classList.add('hidden');
      return;
    }
    var dates = nav.dates;
    var n = dates.length;
    var width = Math.max(320, Math.floor(canvas.clientWidth || 820));
    var height = width < 640 ? 300 : 360;
    var margin = { top: 22, right: 20, bottom: 38, left: 56 };
    var plotW = Math.max(10, width - margin.left - margin.right);
    var plotH = Math.max(10, height - margin.top - margin.bottom);
    var fundNames = {};
    ((data.allocation && data.allocation.funds) || []).forEach(function (fund) { fundNames[fund.code] = fund.name; });
    var codes = ((data.correlation && data.correlation.codes) || []).filter(function (code) {
      return nav.funds && Array.isArray(nav.funds[code]) && nav.funds[code].length === n;
    });
    var series = [];
    if (Array.isArray(nav.portfolio) && nav.portfolio.length === n) {
      series.push({
        key: 'portfolio', label: '组合', name: '组合', values: nav.portfolio,
        color: PORTFOLIO_COLOR, width: 3, active: true, base: nav.portfolio[0] || 1
      });
    }
    codes.forEach(function (code) {
      var values = nav.funds[code];
      series.push({
        key: code, label: code, name: fundNames[code] || code, values: values,
        color: seriesColor(code), width: 1.8, active: state.activeFunds.has(code), base: values[0] || 1
      });
    });
    var activeSeries = series.filter(function (item) {
      return item.active && item.values.length === n && item.values.every(function (v) { return Number.isFinite(v); });
    });
    if (!activeSeries.length) {
      canvas.innerHTML = '<div class="empty">请选择至少一只基金或组合</div>';
      tooltip.classList.add('hidden');
      return;
    }

    var yMin = Infinity;
    var yMax = -Infinity;
    activeSeries.forEach(function (item) {
      item.norm = item.values.map(function (v) { return v / item.base; });
      item.norm.forEach(function (v) {
        if (v < yMin) yMin = v;
        if (v > yMax) yMax = v;
      });
    });
    yMin = Math.min(yMin, 1);
    yMax = Math.max(yMax, 1);
    var baseSpan = (yMax - yMin) || 0.05;
    yMin -= baseSpan * 0.08;
    yMax += baseSpan * 0.08;
    var step = niceStep(yMax - yMin, 5);
    yMin = Math.floor(yMin / step) * step;
    yMax = Math.ceil(yMax / step) * step;
    if (yMax === yMin) yMax = yMin + step;
    var ticks = [];
    for (var t = yMin; t <= yMax + step * 0.5; t += step) ticks.push(Number(t.toFixed(10)));
    var yDigits = step < 0.01 ? 4 : (step < 0.1 ? 3 : 2);
    function xScale(i) { return margin.left + (n <= 1 ? 0 : (i / (n - 1)) * plotW); }
    function yScale(v) { return margin.top + plotH - ((v - yMin) / (yMax - yMin)) * plotH; }

    var svg = '<svg class="nav-chart" width="' + width + '" height="' + height + '" viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="组合与基金净值走势图">';
    ticks.forEach(function (tick) {
      var y = yScale(tick);
      svg += '<line class="grid-line" x1="' + margin.left + '" y1="' + y.toFixed(1) + '" x2="' + (width - margin.right) + '" y2="' + y.toFixed(1) + '"/>';
      svg += '<text class="axis-label" x="' + (margin.left - 10) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="end">' + tick.toFixed(yDigits) + '</text>';
    });
    var xCount = width < 600 ? 3 : 5;
    var xIndices = [];
    for (var k = 0; k < xCount; k++) {
      var idx = Math.round(k * (n - 1) / (xCount - 1));
      if (xIndices.indexOf(idx) < 0) xIndices.push(idx);
    }
    xIndices.forEach(function (idx) {
      var x = xScale(idx);
      var label = width < 600 ? dates[idx].slice(2) : dates[idx];
      svg += '<line class="grid-line vertical" x1="' + x.toFixed(1) + '" y1="' + margin.top + '" x2="' + x.toFixed(1) + '" y2="' + (margin.top + plotH) + '"/>';
      var anchor = idx === 0 ? 'start' : (idx === n - 1 ? 'end' : 'middle');
      svg += '<text class="axis-label" x="' + x.toFixed(1) + '" y="' + (height - 14) + '" text-anchor="' + anchor + '">' + esc(label) + '</text>';
    });
    activeSeries.forEach(function (item) {
      var d = '';
      for (var i = 0; i < n; i++) {
        var x = xScale(i);
        var y = yScale(item.norm[i]);
        d += (i === 0 ? 'M' : 'L') + x.toFixed(1) + ',' + y.toFixed(1);
      }
      svg += '<path d="' + d + '" fill="none" stroke="' + item.color + '" stroke-width="' + item.width +
        '" stroke-linejoin="round" stroke-linecap="round" opacity="' + (item.key === 'portfolio' ? '1' : '0.88') + '"/>';
    });
    svg += '<g class="hover-layer" style="display:none"><line class="crosshair" y1="' + margin.top + '" y2="' + (margin.top + plotH) + '"/>';
    activeSeries.forEach(function (item) {
      svg += '<circle r="' + (item.key === 'portfolio' ? '4.5' : '3.5') + '" fill="' + item.color +
        '" style="stroke:var(--surface)" stroke-width="1.5"/>';
    });
    svg += '</g>';
    svg += '<rect class="hover-rect" x="' + margin.left + '" y="' + margin.top + '" width="' + plotW +
      '" height="' + plotH + '" fill="transparent" style="cursor:crosshair"/>';
    svg += '</svg>';
    canvas.innerHTML = svg;

    var svgEl = canvas.querySelector('svg');
    var hoverLayer = svgEl.querySelector('.hover-layer');
    var crosshair = svgEl.querySelector('.crosshair');
    var dots = Array.prototype.slice.call(svgEl.querySelectorAll('.hover-layer circle'));

    function hideHover() {
      hoverLayer.style.display = 'none';
      tooltip.classList.add('hidden');
    }

    function showHover(index, clientX, clientY) {
      var x = xScale(index);
      hoverLayer.style.display = '';
      crosshair.setAttribute('x1', x.toFixed(1));
      crosshair.setAttribute('x2', x.toFixed(1));
      activeSeries.forEach(function (item, dotIndex) {
        var dot = dots[dotIndex];
        if (!dot) return;
        dot.setAttribute('cx', x.toFixed(1));
        dot.setAttribute('cy', yScale(item.norm[index]).toFixed(1));
      });
      var html = '<div class="tt-date">' + esc(dates[index]) + '</div>';
      activeSeries.forEach(function (item) {
        var rawValue = item.values[index];
        var ret = rawValue / item.base - 1;
        var retClass = signClass(ret);
        html += '<div class="tt-row">' +
          '<span class="tt-name"><i class="swatch" style="background:' + item.color + '"></i>' +
          esc(item.key === 'portfolio' ? '组合' : item.label + ' ' + item.name) + '</span>' +
          '<span class="tt-val">' + fmtNum(rawValue, 4) + '</span>' +
          '<span class="tt-ret ' + retClass + '">' + esc(fmtPct(ret, { signed: true })) + '</span>' +
          '</div>';
      });
      tooltip.innerHTML = html;
      tooltip.classList.remove('hidden');
      var canvasRect = canvas.getBoundingClientRect();
      var wrapRect = canvas.parentElement.getBoundingClientRect();
      var ttW = tooltip.offsetWidth || 240;
      var ttH = tooltip.offsetHeight || 140;
      var left = clientX - wrapRect.left + 16;
      var top = clientY - wrapRect.top - 12;
      if (left + ttW > wrapRect.width - 8) left = clientX - wrapRect.left - ttW - 16;
      if (left < 8) left = 8;
      if (top < 8) top = 8;
      if (top + ttH > wrapRect.height - 8) top = Math.max(8, wrapRect.height - ttH - 8);
      tooltip.style.left = left.toFixed(0) + 'px';
      tooltip.style.top = top.toFixed(0) + 'px';
    }

    function handleMove(event) {
      var rect = svgEl.getBoundingClientRect();
      if (!rect.width) return;
      var x = (event.clientX - rect.left) * (width / rect.width);
      if (x < margin.left || x > margin.left + plotW) {
        hideHover();
        return;
      }
      var ratio = (x - margin.left) / plotW;
      var index = Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
      showHover(index, event.clientX, event.clientY);
    }

    svgEl.addEventListener('pointermove', handleMove);
    svgEl.addEventListener('pointerdown', handleMove);
    svgEl.addEventListener('pointerleave', hideHover);
  }

  function renderHoldings(data) {
    var perfMap = {};
    ((data.performance && data.performance.funds) || []).forEach(function (item) { perfMap[item.code] = item; });
    var funds = (data.allocation && data.allocation.funds) || [];
    var rows = funds.map(function (row) {
      var perf = perfMap[row.code] || {};
      var devClass = signClass(row.weight_deviation);
      return '<tr>' +
        '<td><code>' + esc(row.code) + '</code></td>' +
        '<td class="name-cell" title="' + esc(row.name) + '">' + esc(row.name) + '</td>' +
        '<td><span class="cat-badge">' + esc(row.category) + '</span></td>' +
        '<td class="num">' + esc(fmtPct(row.target_weight)) + '</td>' +
        '<td class="num">' + esc(fmtPct(row.current_weight)) + '</td>' +
        '<td class="num ' + devClass + '">' + esc(fmtPct(row.weight_deviation, { signed: true })) + '</td>' +
        '<td class="num">' + esc(fmtNum(row.latest_nav, 4)) + '</td>' +
        '<td class="num">' + esc(fmtMoney(row.current_value)) + '</td>' +
        '<td class="num ' + signClass(perf.period_return) + '">' + esc(fmtPct(perf.period_return)) + '</td>' +
        '<td class="num ' + signClass(perf.annualized_return) + '">' + esc(fmtPct(perf.annualized_return)) + '</td>' +
        '<td class="num">' + esc(fmtPct(perf.annualized_volatility)) + '</td>' +
        '<td class="num">' + esc(fmtPct(perf.max_drawdown)) + '</td>' +
        '<td class="num ' + signClass(perf.sharpe_ratio) + '">' + esc(fmtNum(perf.sharpe_ratio, 2)) + '</td>' +
      '</tr>';
    });
    $('holdings-body').innerHTML = rows.length ? rows.join('') : '<tr><td colspan="13" class="empty-cell">暂无持仓数据</td></tr>';
  }

  function corrColor(value) {
    var alpha = (0.08 + 0.62 * Math.min(1, Math.abs(value))).toFixed(3);
    if (value > 0) return 'rgba(239, 68, 68, ' + alpha + ')';
    if (value < 0) return 'rgba(59, 130, 246, ' + alpha + ')';
    return 'rgba(148, 163, 184, 0.14)';
  }

  function renderCorrelation(data) {
    var corr = data.correlation || {};
    var codes = corr.codes || [];
    var matrix = corr.matrix || [];
    var wrap = $('corr-wrap');
    if (!codes.length) {
      wrap.innerHTML = '<div class="empty">暂无相关性数据</div>';
      return;
    }
    var columns = '76px repeat(' + codes.length + ', minmax(52px, 1fr))';
    var html = '<div class="corr-grid" style="grid-template-columns:' + columns + '">';
    html += '<div class="corr-corner">基金</div>';
    codes.forEach(function (code) {
      html += '<div class="corr-head" title="' + esc(code) + '">' + esc(code) + '</div>';
    });
    codes.forEach(function (rowCode, i) {
      html += '<div class="corr-rowhead" title="' + esc(rowCode) + '">' + esc(rowCode) + '</div>';
      codes.forEach(function (colCode, j) {
        var raw = matrix[i] ? matrix[i][j] : null;
        var v = num(raw);
        var bg = v === null ? 'var(--surface-2)' : corrColor(v);
        var strong = v !== null && Math.abs(v) >= 0.62 ? ' corr-strong' : '';
        var text = v === null ? '-' : v.toFixed(2);
        html += '<div class="corr-cell' + strong + '" style="background:' + bg +
          '" title="' + esc(rowCode) + ' 与 ' + esc(colCode) + ' 相关系数：' + esc(text) + '">' + esc(text) + '</div>';
      });
    });
    html += '</div>';
    wrap.innerHTML = html;
  }

  function renderRebalance(data) {
    var reb = data.rebalance || {};
    var summary = reb.summary || {};
    $('rebalance-mode').textContent = reb.mode === 'cash'
      ? '新增现金模式 · 只买不卖（卖出金额为 0）'
      : '标准再平衡 · 按目标权重买卖守恒';
    var cards = [
      ['买入合计', summary.buy_total],
      ['卖出合计', summary.sell_total],
      ['净投入', summary.net_amount],
      ['现金使用', summary.cash_used],
      ['剩余现金', summary.cash_left]
    ];
    $('rebalance-summary').innerHTML = cards.map(function (pair) {
      return '<div class="summary-card"><span>' + esc(pair[0]) + '</span><strong>' + esc(fmtMoney(pair[1])) + '</strong></div>';
    }).join('');
    var rows = (reb.funds || []).map(function (row) {
      var action = row.action || 'hold';
      var label = ACTION_LABELS[action] || action;
      return '<tr>' +
        '<td><code>' + esc(row.code) + '</code></td>' +
        '<td class="name-cell" title="' + esc(row.name) + '">' + esc(row.name) + '</td>' +
        '<td class="num">' + esc(fmtMoney(row.current_value)) + '</td>' +
        '<td class="num">' + esc(fmtMoney(row.target_value)) + '</td>' +
        '<td><span class="action-tag action-' + esc(action) + '">' + esc(label) + '</span></td>' +
        '<td class="num">' + esc(fmtMoney(row.amount)) + '</td>' +
      '</tr>';
    });
    $('rebalance-body').innerHTML = rows.length ? rows.join('') : '<tr><td colspan="6" class="empty-cell">暂无再平衡数据</td></tr>';
  }

  function renderHints(data) {
    var hints = (data.diversification && data.diversification.hints) || [];
    if (!hints.length) {
      $('hint-list').innerHTML = '<li class="hint-item info"><span class="hint-icon">i</span><span class="hint-text">暂无提示</span></li>';
      return;
    }
    $('hint-list').innerHTML = hints.map(function (hint) {
      var isInfo = /良好|合理/.test(hint) && !/不足|超过|集中|有限|风险/.test(hint);
      var level = isInfo ? 'info' : 'warn';
      var icon = isInfo ? 'i' : '!';
      return '<li class="hint-item ' + level + '"><span class="hint-icon" aria-hidden="true">' + icon +
        '</span><span class="hint-text">' + esc(hint) + '</span></li>';
    }).join('');
  }

  function riskClass(level) {
    return {
      '保守': 'risk-conservative',
      '稳健': 'risk-steady',
      '平衡': 'risk-balanced',
      '进取': 'risk-aggressive'
    }[level] || 'risk-steady';
  }

  function renderModels(payload) {
    state.modelsPayload = payload || { models: [], disclaimer: '', placeholder_note: '' };
    var grid = $('models-grid');
    var disclaimerEl = $('model-disclaimer');
    var models = state.modelsPayload.models || [];
    if (state.modelsPayload.error) {
      grid.innerHTML = '<div class="empty">模型组合暂不可用：' + esc(state.modelsPayload.error) + '</div>';
    } else if (!models.length) {
      grid.innerHTML = '<div class="empty">暂无模型组合数据</div>';
    } else {
      var filter = state.modelFilter;
      var visible = models.filter(function (model) {
        if (filter === 'all') return true;
        return String(model.target_annual_return) === String(filter);
      });
      if (!visible.length) {
        grid.innerHTML = '<div class="empty">该目标收益下暂无模型组合</div>';
      } else {
        grid.innerHTML = visible.map(function (model) {
          var weights = model.effective_index_category_weights || model.index_category_weights || model.asset_weights || {};
          var stack = MODEL_CATEGORIES.map(function (category) {
            var weight = Math.max(0, Math.min(1, Number(weights[category]) || 0));
            return '<div class="model-stack-seg" style="width:' + (weight * 100).toFixed(2) +
              '%;background:' + MODEL_CATEGORY_COLORS[category] + '" title="' +
              esc(category) + ' ' + fmtPct(weight) + '"></div>';
          }).join('');
          var catList = MODEL_CATEGORIES.map(function (category) {
            return '<span class="legend-item"><i class="swatch" style="background:' +
              MODEL_CATEGORY_COLORS[category] + '"></i>' + esc(category) + ' ' +
              fmtPct(weights[category]) + '</span>';
          }).join('');
          var sub = model.effective_sub_allocation || model.sub_allocation || {};
          var subTags = Object.keys(sub).filter(function (key) { return Number(sub[key]) > 1e-12; }).map(function (key) {
            return '<span class="model-tag">' + esc(key) + ' ' + fmtPct(sub[key]) + '</span>';
          }).join('');
          var condLines = (model.conditional_display || []).map(function (line) {
            return '<li>' + esc(line) + '</li>';
          }).join('');
          var condHtml = condLines
            ? '<div class="model-condition"><strong>条件仓位（有效权重）</strong><ul>' + condLines + '</ul></div>'
            : '';
          var hints = model.fund_types || model.fund_type_hints || {};
          var hintItems = MODEL_CATEGORIES.map(function (category) {
            if (!hints[category]) return '';
            return '<li><strong>' + esc(category) + '：</strong>' + esc(hints[category]) + '</li>';
          }).join('');
          var riskItems = (model.risks || []).map(function (risk) {
            return '<li>' + esc(risk) + '</li>';
          }).join('');
          var cf = model.current_forecast || {};
          var bt = cf.backtest_10y || {};
          var target = Number(model.target_annual_return);
          var metricsHtml;
          if (cf && cf.annualized_p50 !== undefined) {
            metricsHtml = '<div class="model-metrics">' +
              '<div class="model-metric"><span>当前估值 10 年中位</span><strong>' + fmtPct(cf.annualized_p50, {digits: 2}) + '</strong></div>' +
              '<div class="model-metric"><span>10 年 p5~p95</span><strong>' + fmtPct(cf.annualized_p5, {digits: 2}) + '~' + fmtPct(cf.annualized_p95, {digits: 2}) + '</strong></div>' +
              '<div class="model-metric"><span>P(≥目标档位 ' + esc(target) + '%)</span><strong>' + fmtPct(cf.prob_target, {digits: 1}) + '</strong></div>' +
              '<div class="model-metric"><span>10 年末低于本金概率</span><strong>' + fmtPct(cf.prob_below_principal, {digits: 1}) + '</strong></div>' +
              '<div class="model-metric"><span>预期波动（年化）</span><strong>' + fmtPct(cf.expected_volatility, {digits: 1}) + '</strong></div>' +
              '<div class="model-metric"><span>最大回撤 p50/p95</span><strong>' + fmtPct(cf.max_drawdown_p50, {digits: 1}) + ' / ' + fmtPct(cf.max_drawdown_p95, {digits: 1}) + '</strong></div>' +
              '<div class="model-metric"><span>10 年真实回测年化（交叉验证）</span><strong>' + fmtPct(bt.annualized_return, {digits: 2, signed: true}) + '</strong></div>' +
              '<div class="model-metric"><span>回测波动 / 最大回撤</span><strong>' + fmtPct(bt.annualized_volatility, {digits: 1}) + ' / ' + fmtPct(bt.max_drawdown, {digits: 1}) + '</strong></div>' +
            '</div>';
          } else {
            metricsHtml = '<div class="model-metrics">' +
              '<div class="model-metric"><span>当前估值 10 年预期</span><strong>' + esc(model.expected_annual_return) + '</strong></div>' +
              '<div class="model-metric"><span>预期波动</span><strong>' + esc(model.expected_volatility) + '</strong></div>' +
              '<div class="model-metric"><span>预期最大回撤</span><strong>' + esc(model.expected_max_drawdown) + '</strong></div>' +
            '</div>';
          }
          var summaryText = cf.summary_text || ('目标档位 ' + target + '% 只是命名/目标而非承诺，当前估值下 10 年更可能落在中位附近；仅顺风/低估情景下才接近目标。');
          var backtestLine = bt && bt.start ? '<div class="muted small">10 年真实回测区间 ' + esc(bt.start) + ' ~ ' + esc(bt.end) + '（与前瞻分开表述，历史不代表未来，仅作交叉验证）。</div>' : '';
          return '<article class="model-card">' +
            '<div class="model-head"><div><span class="model-id">' + esc(model.id) + '</span>' +
            '<h3>' + esc(model.name) + '</h3></div>' +
            '<span class="risk-badge ' + riskClass(model.risk_level) + '">' + esc(model.risk_level) + '</span></div>' +
            '<div class="model-meta">目标档位 ' + esc(model.target_annual_return) + '%（命名/目标，非承诺） · 建议持有 ' + esc(model.horizon) + ' · 纯指数基金</div>' +
            '<p class="model-desc">' + esc(model.description) + '</p>' +
            '<div class="model-stack">' + stack + '</div>' +
            '<div class="model-cat-list">' + catList + '</div>' +
            metricsHtml +
            '<div class="model-forecast-note">' + esc(summaryText) + backtestLine + '</div>' +
            condHtml +
            '<div class="model-sub"><span class="model-sub-label">有效子类权重</span>' + subTags + '</div>' +
            (riskItems ? '<div class="model-risks"><strong>风险提示</strong><ul>' + riskItems + '</ul></div>' : '') +
            '<details class="model-hints"><summary>指数基金类型（非具体基金推荐）</summary><ul>' + hintItems + '</ul></details>' +
            '<button type="button" class="btn primary model-load-btn" data-model-id="' + esc(model.id) + '">载入此组合</button>' +
          '</article>';
        }).join('');
        grid.querySelectorAll('.model-load-btn').forEach(function (button) {
          button.addEventListener('click', function () {
            loadModelPortfolio(button.getAttribute('data-model-id'));
          });
        });
      }
    }
    var disclaimer = state.modelsPayload.disclaimer || '';
    var note = state.modelsPayload.placeholder_note || '';
    disclaimerEl.innerHTML = (disclaimer ? '免责声明：' + esc(disclaimer) : '') +
      (note ? '<br>' + esc(note) : '');
  }

  function loadModelPortfolio(modelId) {
    if (!modelId) return;
    var status = $('model-status');
    var usePool = !!($('model-use-pool') && $('model-use-pool').checked);
    var extra = usePool ? '（使用指数基金池优选）' : '';
    status.textContent = '正在载入模型组合 ' + modelId + extra + ' …';
    status.classList.remove('hidden');
    status.classList.remove('error');
    function applyModelDashboard(data) {
      state.activeModelId = modelId;
      state.activeModelUsePool = usePool;
      renderAll(data, false);
      syncInputsFromData(data);
      updateDownloadLink({
        cash: data.query && num(data.query.cash) !== null ? data.query.cash : 0,
        riskFreeRate: data.query && num(data.query.risk_free_rate) !== null ? data.query.risk_free_rate : 0.02
      });
      status.textContent = '已载入模型组合 ' + modelId + extra + '：' + ((data.portfolio && data.portfolio.name) || '');
      status.classList.remove('error');
    }
    if (STATIC_MODE) {
      var key = modelId + (usePool ? ':pool' : ':sample');
      var bundle = window.__MODEL_DASHBOARDS__ && window.__MODEL_DASHBOARDS__[key];
      if (!bundle || bundle.error) {
        status.textContent = '载入失败：' + ((bundle && bundle.error) || '静态页面缺少该模型数据');
        status.classList.add('error');
        return;
      }
      try {
        applyModelDashboard(bundle);
      } catch (err) {
        status.textContent = '载入失败：' + (err && err.message ? err.message : '未知错误');
        status.classList.add('error');
      }
      return;
    }
    var url = '/api/models/export?id=' + encodeURIComponent(modelId) + '&format=dashboard' +
      (usePool ? '&pool=1' : '');
    fetch(url, { headers: { 'Accept': 'application/json' } })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (body) {
          if (!response.ok) {
            throw new Error(body && body.error ? body.error : '请求失败（HTTP ' + response.status + '）');
          }
          return body;
        });
      })
      .then(function (data) { applyModelDashboard(data); })
      .catch(function (err) {
        status.textContent = '载入失败：' + (err && err.message ? err.message : '未知错误');
        status.classList.add('error');
      });
  }

  function screenRuleLabel(rule) {
    return {
      'index': '指数筛选',
      'index_strict': '指数严选',
      '4433': '4433 排名',
      '4433_strict': '4433 严选',
      'all': '仅硬门槛'
    }[rule] || rule;
  }

  function screenCandidateRow(item) {
    var metrics = item.metrics || {};
    var returns = metrics.returns || {};
    var reasons = (item.pass_reasons || []).map(function (reason) {
      return '<span class="pass-tag">' + esc(reason) + '</span>';
    }).join('');
    return '<tr>' +
      '<td><code>' + esc(item.fund_code || item.code) + '</code></td>' +
      '<td class="name-cell" title="' + esc(item.name) + '">' + esc(item.name) + '</td>' +
      '<td>' + esc(item.sub_type || '-') + '</td>' +
      '<td class="num"><strong>' + esc(fmtNum(item.score, 2)) + '</strong></td>' +
      '<td class="num ' + signClass(returns['1y']) + '">' + esc(fmtPct(returns['1y'])) + '</td>' +
      '<td class="num">' + esc(fmtPct(metrics.max_drawdown)) + '</td>' +
      '<td class="num">' + esc(fmtNum(metrics.sharpe, 2)) + '</td>' +
      '<td class="num">' + esc(fmtNum(metrics.calmar, 2)) + '</td>' +
      '<td class="num">' + esc(fmtNum(item.scale_billion, 2)) + '</td>' +
      '<td class="num">' + esc(fmtNum(item.tracking_error_pct, 2)) + '</td>' +
      '<td class="num">' + esc(fmtNum(item.premium_discount_pct, 2)) + '</td>' +
      '<td class="num">' + esc(fmtNum(item.fee_rate_pct, 2)) + '</td>' +
      '<td class="reasons-cell">' + (reasons || '-') + '</td>' +
    '</tr>';
  }

  function renderScreening(result) {
    state.screening = result || {};
    var container = $('screen-results');
    var disclaimerEl = $('screen-disclaimer');
    if (!result || result.error) {
      container.innerHTML = '<div class="empty">基金池筛选暂不可用：' + esc((result && result.error) || '无数据') + '</div>';
      disclaimerEl.textContent = '';
      return;
    }
    var categories = result.categories || {};
    var names = Object.keys(categories);
    if (!names.length) {
      container.innerHTML = '<div class="empty">当前筛选条件下没有结果</div>';
    } else {
      container.innerHTML = names.map(function (cat) {
        var group = categories[cat] || {};
        var selected = group.selected || [];
        var rejected = group.rejected || [];
        var head = '<div class="screen-cat-head"><h3>' + esc(cat) + '</h3>' +
          '<span class="sub">通过 ' + selected.length + ' 只 / 被拒 ' + rejected.length + ' 只</span></div>';
        var table = '';
        if (selected.length) {
          table = '<div class="table-wrap"><table class="screen-table">' +
            '<thead><tr><th>代码</th><th>名称</th><th>子类型</th><th class="right">综合得分</th>' +
            '<th class="right">近1年</th><th class="right">最大回撤</th><th class="right">夏普</th>' +
            '<th class="right">Calmar</th><th class="right">规模(亿)</th><th class="right">跟踪误差%</th>' +
            '<th class="right">折溢价%</th><th class="right">费率%</th><th>通过原因</th></tr></thead>' +
            '<tbody>' + selected.map(screenCandidateRow).join('') + '</tbody></table></div>';
        } else {
          table = '<div class="empty">该指数类别暂无通过筛选的基金</div>';
        }
        var rejectedHtml = '';
        if (rejected.length) {
          rejectedHtml = '<details class="reject-details"><summary>查看被拒基金（' + rejected.length + ' 只）与原因</summary>' +
            '<ul class="reject-list">' + rejected.map(function (item) {
              var reasons = (item.reasons || []).map(function (reason) {
                return '<div class="reason-line">' + esc(reason) + '</div>';
              }).join('');
              return '<li><strong>' + esc(item.fund_code || item.code) + ' ' + esc(item.name) + '</strong>' +
                ' [' + esc(item.sub_type || '-') + '] 得分 ' + esc(fmtNum(item.score, 2)) +
                reasons + '</li>';
            }).join('') + '</ul></details>';
        }
        return '<div class="screen-cat-block">' + head + table + rejectedHtml + '</div>';
      }).join('');
    }
    var hints = result.hints || [];
    var hintHtml = hints.length ? '<div class="hint-list" style="margin-top:12px">' + hints.map(function (hint) {
      return '<div class="hint-item info"><span class="hint-icon">i</span><span class="hint-text">' + esc(hint) + '</span></div>';
    }).join('') + '</div>' : '';
    container.innerHTML += hintHtml;
    disclaimerEl.textContent = '筛选规则：' + screenRuleLabel(result.rule) + ' · 截至 ' + (result.as_of || '-') +
      ' · ' + (result.disclaimer || '');
  }

  function fetchScreening() {
    if (STATIC_MODE) return;
    var status = $('screen-status');
    status.textContent = '正在刷新基金池筛选结果…';
    status.classList.remove('hidden');
    status.classList.remove('error');
    var seq = ++state.screenSeq;
    var url = '/api/screen?rule=' + encodeURIComponent(state.screenRule);
    if (state.screenCategory !== 'all') {
      url += '&category=' + encodeURIComponent(state.screenCategory);
    }
    fetch(url, { headers: { 'Accept': 'application/json' } })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (body) {
          if (!response.ok) {
            throw new Error(body && body.error ? body.error : '请求失败（HTTP ' + response.status + '）');
          }
          return body;
        });
      })
      .then(function (data) {
        if (seq !== state.screenSeq) return;
        renderScreening(data);
        status.classList.add('hidden');
      })
      .catch(function (err) {
        if (seq !== state.screenSeq) return;
        status.textContent = '筛选刷新失败：' + (err && err.message ? err.message : '未知错误');
        status.classList.add('error');
      });
  }

  function initScreenFilters() {
    var catContainer = $('screen-category-filter');
    if (STATIC_MODE) {
      ['screen-category-filter', 'screen-rule-filter'].forEach(function (id) {
        var wrap = $(id);
        if (!wrap) return;
        wrap.querySelectorAll('button').forEach(function (button) {
          button.disabled = true;
          button.title = '静态演示页：筛选交互请在本地 serve 使用';
        });
      });
      return;
    }
    if (catContainer) {
      catContainer.querySelectorAll('button[data-screen-category]').forEach(function (button) {
        button.addEventListener('click', function () {
          state.screenCategory = button.getAttribute('data-screen-category') || 'all';
          catContainer.querySelectorAll('button[data-screen-category]').forEach(function (item) {
            item.classList.toggle('active', item === button);
          });
          fetchScreening();
        });
      });
    }
    var ruleContainer = $('screen-rule-filter');
    if (ruleContainer) {
      ruleContainer.querySelectorAll('button[data-screen-rule]').forEach(function (button) {
        button.addEventListener('click', function () {
          state.screenRule = button.getAttribute('data-screen-rule') || 'index_strict';
          ruleContainer.querySelectorAll('button[data-screen-rule]').forEach(function (item) {
            item.classList.toggle('active', item === button);
          });
          fetchScreening();
        });
      });
    }
  }


  function fmtBool(value) {
    if (value === true) return '是';
    if (value === false) return '否';
    return '-';
  }

  function buildEvolutionSvg(series, options) {
    options = options || {};
    var width = 920;
    var height = 240;
    var margin = { left: 54, right: 24, top: 22, bottom: 34 };
    var points = [];
    (series || []).forEach(function (item, idx) {
      var y = num(item.value);
      if (y === null) return;
      points.push({
        x: item.label !== undefined ? item.label : idx + 1,
        y: y,
        title: item.title || ''
      });
    });
    if (!points.length) return '<div class="empty">暂无数据</div>';
    var ys = points.map(function (p) { return p.y; });
    var minY = Math.min.apply(null, ys);
    var maxY = Math.max.apply(null, ys);
    var span = maxY - minY;
    if (span < 1e-9) span = Math.max(Math.abs(maxY) * 0.1, 0.1);
    var pad = span * 0.18;
    var yMin = minY - pad;
    var yMax = maxY + pad;
    var plotW = width - margin.left - margin.right;
    var plotH = height - margin.top - margin.bottom;
    function sx(i) {
      return points.length === 1 ? margin.left + plotW / 2 : margin.left + plotW * i / (points.length - 1);
    }
    function sy(v) {
      return margin.top + plotH * (1 - (v - yMin) / (yMax - yMin));
    }
    var out = [];
    out.push('<svg viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="' + esc(options.ariaLabel || '折线图') + '">');
    for (var g = 0; g <= 4; g++) {
      var value = yMin + (yMax - yMin) * g / 4;
      var gy = sy(value);
      out.push('<line class="eval-grid" x1="' + margin.left + '" y1="' + gy.toFixed(1) + '" x2="' + (width - margin.right) + '" y2="' + gy.toFixed(1) + '"/>');
      out.push('<text class="axis-label" x="' + (margin.left - 8) + '" y="' + (gy + 4).toFixed(1) + '" text-anchor="end">' + esc(options.yFormat ? options.yFormat(value) : value.toFixed(2)) + '</text>');
    }
    var step = points.length > 12 ? Math.ceil(points.length / 6) : 1;
    points.forEach(function (p, i) {
      if (i === 0 || i === points.length - 1 || i % step === 0) {
        out.push('<text class="axis-label" x="' + sx(i).toFixed(1) + '" y="' + (height - 10) + '" text-anchor="middle">' + esc(p.x) + '</text>');
      }
    });
    var path = points.map(function (p, i) {
      return (i ? 'L' : 'M') + sx(i).toFixed(2) + ' ' + sy(p.y).toFixed(2);
    }).join(' ');
    if (options.area) {
      var baseY = sy(yMin);
      out.push('<path class="eval-area" d="' + path + ' L ' + sx(points.length - 1).toFixed(2) + ' ' + baseY.toFixed(2) + ' L ' + sx(0).toFixed(2) + ' ' + baseY.toFixed(2) + ' Z"/>');
    }
    out.push('<path class="eval-line" d="' + path + '"/>');
    points.forEach(function (p, i) {
      var last = i === points.length - 1;
      out.push('<circle class="eval-dot' + (last ? ' last' : '') + '" cx="' + sx(i).toFixed(2) + '" cy="' + sy(p.y).toFixed(2) + '" r="' + (last ? 4.5 : 3) + '"><title>' + esc(p.title || (p.x + ': ' + (options.yFormat ? options.yFormat(p.y) : p.y.toFixed(4)))) + '</title></circle>');
    });
    var first = points[0];
    var lastPoint = points[points.length - 1];
    out.push('<text class="eval-point-label" x="' + sx(0).toFixed(1) + '" y="' + (sy(first.y) - 9).toFixed(1) + '" text-anchor="start">' + esc(options.yFormat ? options.yFormat(first.y) : first.y.toFixed(3)) + '</text>');
    out.push('<text class="eval-point-label" x="' + sx(points.length - 1).toFixed(1) + '" y="' + (sy(lastPoint.y) - 9).toFixed(1) + '" text-anchor="end">' + esc(options.yFormat ? options.yFormat(lastPoint.y) : lastPoint.y.toFixed(3)) + '</text>');
    out.push('</svg>');
    return out.join('');
  }

  function renderEvolution(data) {
    var status = $('evolution-status');
    var content = $('evolution-content');
    if (!content) return;
    if (!data || data.error) {
      if (status) {
        status.className = 'inline-note error';
        status.textContent = '自我进化数据读取失败：' + ((data && data.error) || '未知错误');
        status.classList.remove('hidden');
      }
      content.innerHTML = '';
      return;
    }
    var ov = data.overview || {};
    var run = data.run || {};
    var versions = data.versions || [];
    var gens = data.generations || [];
    var lessons = data.lessons || {};
    var metaEvo = data.meta_evolution || {};
    var links = data.links || [];
    var commands = data.commands || [];
    if (status) {
      status.className = 'inline-note';
      status.textContent = '真实数据来源：' + (ov.data_source || data.data_note || '') + (data.root ? ' · 根目录: ' + data.root : '');
      status.classList.remove('hidden');
    }
    var parts = [];
    var chainOk = ov.hash_chain_valid === true;
    parts.push('<div class="kpi-grid evolution-kpis">');
    parts.push('<div class="kpi-card"><div class="kpi-label">当前生产版本</div><div class="kpi-value">' + esc(ov.production_version || '-') + '</div><div class="kpi-note">父版本 ' + esc(ov.parent_version || '-') + ' · 来源 ' + esc(ov.source || '-') + '</div></div>');
    parts.push('<div class="kpi-card"><div class="kpi-label">事件账本</div><div class="kpi-value">' + esc(ov.events) + ' 条</div><div class="kpi-note">哈希链校验 ' + (chainOk ? '<span class="pos">通过</span>' : '<span class="neg">未通过</span>') + ' · 决策 ' + esc(ov.decisions) + ' · outcomes ' + esc(ov.outcomes) + '</div></div>');
    parts.push('<div class="kpi-card"><div class="kpi-label">候选教训（lessons）</div><div class="kpi-value">' + esc(ov.lessons) + ' 条</div><div class="kpi-note">approved ' + esc(ov.lessons_approved) + ' / quarantined ' + esc(ov.lessons_quarantined) + '</div></div>');
    parts.push('<div class="kpi-card"><div class="kpi-label">被拒候选</div><div class="kpi-value">' + esc(ov.candidates_rejected) + ' 条</div><div class="kpi-note">已晋升 ' + esc(ov.promotions) + ' 个版本</div></div>');
    var dr = ov.data_range || {};
    parts.push('<div class="kpi-card"><div class="kpi-label">数据区间</div><div class="kpi-value" style="font-size:18px">' + esc(dr.start || '-') + ' ~ ' + esc(dr.end || '-') + '</div><div class="kpi-note">真实数据来自天天基金/东方财富</div></div>');
    parts.push('</div>');

    var split = run.data_split || {};
    var ratios = split.ratios || {};
    parts.push('<div class="evolution-run">');
    parts.push('<span>run: <strong class="mono">' + esc(run.run_id || '-') + '</strong></span>');
    parts.push('<span>seed: <strong>' + esc(run.seed) + '</strong></span>');
    parts.push('<span>generations: <strong>' + esc(run.generations) + '</strong></span>');
    parts.push('<span>population: <strong>' + esc(run.population) + '</strong></span>');
    parts.push('<span>auto_promote: <strong>' + esc(fmtBool(run.auto_promote)) + '</strong></span>');
    parts.push('<span>数据切分: <strong>train ' + fmtPct(ratios.train, { digits: 0 }) + ' / validation ' + fmtPct(ratios.validation, { digits: 0 }) + ' / holdout ' + fmtPct(ratios.holdout, { digits: 0 }) + '</strong> · purge ' + esc(split.purge) + ' 日</span>');
    parts.push('<span>成本率: <strong>' + fmtPct(run.cost_rate, { digits: 1 }) + '</strong></span>');
    parts.push('<span>无风险利率: <strong>' + fmtPct(run.risk_free_rate, { digits: 1 }) + '</strong></span>');
    parts.push('</div>');
    parts.push('<div class="evolution-change"><strong>当前晋升变更：</strong>' + esc(ov.change_summary || '-') + ' <span class="sub">晋升时间 ' + esc(ov.promoted_at || '-') + '</span></div>');

    var fitSeries = gens.map(function (g) {
      return {
        label: g.generation,
        value: g.best_fitness,
        title: '第 ' + g.generation + ' 代: best_fitness=' + fmtNum(g.best_fitness, 6) + ' · mean_fitness=' + fmtNum(g.mean_fitness, 6)
      };
    });
    var initialFit = gens.length ? gens[0].best_fitness : null;
    var finalFit = gens.length ? gens[gens.length - 1].best_fitness : null;
    parts.push('<div class="evolution-block"><h3>进化过程（适应度曲线）</h3>');
    parts.push('<p class="evolution-note">从 events.jsonl 的 generation_completed 读取 ' + gens.length + ' 代最优训练 fitness（夏普）；初始 ' + fmtNum(initialFit, 4) + ' → 最终 ' + fmtNum(finalFit, 4) + '。训练集提升不等于样本外盈利。</p>');
    parts.push('<div class="evolution-chart">' + buildEvolutionSvg(fitSeries, { ariaLabel: '逐代最优训练适应度曲线', yFormat: function (v) { return fmtNum(v, 3); }, area: true }) + '</div>');
    parts.push('</div>');

    parts.push('<div class="evolution-block"><h3>版本演进表（当前版本 / 历史版本）</h3>');
    parts.push('<div class="table-wrap"><table class="evolution-table"><thead><tr><th>版本</th><th>父版本</th><th>来源</th><th class="right">训练夏普</th><th class="right">验证夏普</th><th class="right">验证回撤</th><th class="right">留出夏普</th><th class="right">留出回撤</th><th>变更摘要</th><th>当前</th></tr></thead><tbody>');
    versions.forEach(function (v) {
      var m = v.metrics || {};
      var tr = m.train || {};
      var val = m.validation || {};
      var ho = m.holdout || {};
      parts.push(
        '<tr' + (v.is_current ? ' class="current-version"' : '') + '>' +
        '<td><strong>' + esc(v.version) + '</strong></td>' +
        '<td>' + esc(v.parent || '-') + '</td>' +
        '<td>' + esc(v.source || '-') + '</td>' +
        '<td class="num">' + fmtNum(tr.sharpe, 3) + '</td>' +
        '<td class="num">' + fmtNum(val.sharpe, 3) + '</td>' +
        '<td class="num">' + fmtPct(val.max_drawdown) + '</td>' +
        '<td class="num ' + signClass(ho.sharpe) + '">' + fmtNum(ho.sharpe, 3) + '</td>' +
        '<td class="num">' + fmtPct(ho.max_drawdown) + '</td>' +
        '<td class="cell-wrap">' + esc(v.change_summary || '-') + '</td>' +
        '<td>' + (v.is_current ? '<span class="pass-tag">当前</span>' : '') + '</td>' +
        '</tr>'
      );
    });
    parts.push('</tbody></table></div>');
    var v0 = null;
    var vCurrent = null;
    versions.forEach(function (v) {
      if (v.version === 'v0') v0 = v;
      if (v.is_current) vCurrent = v;
    });
    if (v0 && vCurrent && vCurrent.version !== v0.version) {
      var v0Val = (v0.metrics || {}).validation || {};
      var v0Ho = (v0.metrics || {}).holdout || {};
      var curVal = (vCurrent.metrics || {}).validation || {};
      var curHo = (vCurrent.metrics || {}).holdout || {};
      var curTr = (vCurrent.metrics || {}).train || {};
      parts.push('<div class="evolution-warning">如实解读：验证集夏普由 ' + fmtNum(v0Val.sharpe, 3) + ' 提升至 ' + fmtNum(curVal.sharpe, 3) + '，验证集最大回撤由 ' + fmtPct(v0Val.max_drawdown) + ' 变为 ' + fmtPct(curVal.max_drawdown) + '；留出集夏普由 ' + fmtNum(v0Ho.sharpe, 3) + ' 变为 ' + fmtNum(curHo.sharpe, 3) + '，训练集夏普 ' + fmtNum(curTr.sharpe, 3) + '。历史回测/模拟推演不代表未来收益，验证集或训练集提升不等于样本外稳定盈利，这正是证据门控与不夸大预测的体现。</div>');
    } else if (v0) {
      var val = (v0.metrics || {}).validation || {};
      var ho = (v0.metrics || {}).holdout || {};
      var tr = (v0.metrics || {}).train || {};
      parts.push('<div class="evolution-warning">如实解读：本次真实数据运行没有候选被晋升，生产版本保持 ' + esc(v0.version) + '（' + esc(v0.source || 'baseline') + '）。训练集夏普 ' + fmtNum(tr.sharpe, 3) + '、验证集夏普 ' + fmtNum(val.sharpe, 3) + '、留出集夏普 ' + fmtNum(ho.sharpe, 3) + '；20 代训练 fitness 从 ' + fmtNum(initialFit, 4) + ' 提升至 ' + fmtNum(finalFit, 4) + '，但候选未同时通过验证集/回撤/留出集门槛，因此全部被拒绝——这正是证据门控与不夸大预测的体现。</div>');
    }
    parts.push('</div>');

    var rejected = data.rejected_candidates || [];
    parts.push('<div class="evolution-block"><h3>被拒候选与拒绝原因</h3>');
    parts.push('<details class="evolution-details"><summary>被拒候选共 ' + rejected.length + ' 条（展示前 ' + Math.min(10, rejected.length) + ' 条拒绝原因，可展开查看）</summary>');
    parts.push('<div class="evolution-scroll"><table class="evolution-rejected-table"><thead><tr><th>代</th><th>生产版本</th><th class="right">验证夏普</th><th class="right">留出夏普</th><th>变更摘要</th><th>拒绝原因</th></tr></thead><tbody>');
    rejected.slice(0, 10).forEach(function (r) {
      var val = r.validation || {};
      var ho = r.holdout || {};
      parts.push(
        '<tr>' +
        '<td>' + esc(r.generation) + '</td>' +
        '<td>' + esc(r.production_version || '-') + '</td>' +
        '<td class="num">' + fmtNum(val.sharpe_ratio, 3) + '</td>' +
        '<td class="num">' + fmtNum(ho.sharpe_ratio, 3) + '</td>' +
        '<td class="cell-wrap">' + esc(r.change_summary || '-') + '</td>' +
        '<td class="reasons-cell">' + esc((r.reasons || []).join('；')) + '</td>' +
        '</tr>'
      );
    });
    parts.push('</tbody></table></div>');
    if (rejected.length > 10) {
      parts.push('<p class="evolution-note">其余 ' + (rejected.length - 10) + ' 条完整记录见 /api/evolution 与 evolution_report.md。</p>');
    }
    parts.push('</details></div>');

    parts.push('<div class="evolution-block"><h3>Meta-evolution（递归自我进化）</h3>');
    parts.push('<p class="evolution-note">' + esc(metaEvo.description || '') + '</p>');
    var metaSeries = metaEvo.series || [];
    parts.push('<div class="evolution-scroll"><table class="evolution-meta-table"><thead><tr><th>代</th><th class="right">mutation_scale</th><th class="right">crossover_rate</th><th class="right">selection_pressure</th><th class="right">elitism</th><th class="right">exploration_rate</th></tr></thead><tbody>');
    metaSeries.forEach(function (row) {
      parts.push('<tr><td>' + esc(row.generation) + '</td><td class="num">' + fmtNum(row.mutation_scale, 4) + '</td><td class="num">' + fmtNum(row.crossover_rate, 4) + '</td><td class="num">' + fmtNum(row.selection_pressure, 4) + '</td><td class="num">' + fmtNum(row.elitism, 4) + '</td><td class="num">' + fmtNum(row.exploration_rate, 4) + '</td></tr>');
    });
    parts.push('</tbody></table></div>');
    var mi = metaEvo.initial || {};
    var mf = metaEvo.final || {};
    parts.push('<p class="evolution-note">首末代最优个体 meta 参数变化：mutation_scale ' + fmtNum(mi.mutation_scale, 4) + ' → ' + fmtNum(mf.mutation_scale, 4) + '；crossover_rate ' + fmtNum(mi.crossover_rate, 4) + ' → ' + fmtNum(mf.crossover_rate, 4) + '；selection_pressure ' + fmtNum(mi.selection_pressure, 4) + ' → ' + fmtNum(mf.selection_pressure, 4) + '；elitism ' + fmtNum(mi.elitism, 4) + ' → ' + fmtNum(mf.elitism, 4) + '；exploration_rate ' + fmtNum(mi.exploration_rate, 4) + ' → ' + fmtNum(mf.exploration_rate, 4) + '。</p>');
    parts.push('</div>');

    parts.push('<div class="evolution-block"><h3>经验隔离区与证据门控（lessons）</h3>');
    parts.push('<p class="evolution-note">' + esc(lessons.notice || '') + ' 当前共 ' + esc(lessons.total) + ' 条：approved ' + esc(lessons.approved_count) + ' / quarantined ' + esc(lessons.quarantined_count) + '。</p>');
    (lessons.approved || []).forEach(function (l) {
      var ev = l.evidence || {};
      var regs = ev.regimes_covered || [];
      var rule = l.rule || {};
      parts.push('<div class="evolution-lesson">');
      parts.push('<div class="evolution-lesson-head"><span class="evolution-badge approved">approved</span><code>' + esc(l.id) + '</code><strong class="evolution-lesson-title">' + esc(l.title) + '</strong></div>');
      if (l.description) parts.push('<p class="evolution-note">' + esc(l.description) + '</p>');
      parts.push('<div class="evolution-evidence">');
      parts.push('<div><span>独立信号数</span><strong>' + esc(ev.independent_signals) + '</strong></div>');
      parts.push('<div><span>覆盖 regime</span><strong>' + esc(regs.length) + ' 个（' + esc(regs.join(', ')) + '）</strong></div>');
      parts.push('<div><span>扣费后风险调整提升</span><strong>' + (num(ev.post_cost_risk_adjusted_improvement) !== null && ev.post_cost_risk_adjusted_improvement > 0 ? '+' : '') + fmtNum(ev.post_cost_risk_adjusted_improvement, 4) + '（' + fmtPct(ev.post_cost_risk_adjusted_improvement, { signed: true }) + '）</strong></div>');
      parts.push('<div><span>最大回撤未恶化</span><strong>' + (ev.max_drawdown_worsened === false ? '是' : fmtBool(!ev.max_drawdown_worsened)) + '（max_drawdown_worsened=' + esc(ev.max_drawdown_worsened) + '）</strong></div>');
      parts.push('<div><span>样本外确认</span><strong>' + fmtBool(ev.out_of_sample_confirmed) + '（out_of_sample_confirmed=' + esc(ev.out_of_sample_confirmed) + '）</strong></div>');
      parts.push('<div><span>out_of_sample_improvement</span><strong>' + (num(ev.out_of_sample_improvement) !== null && ev.out_of_sample_improvement > 0 ? '+' : '') + fmtNum(ev.out_of_sample_improvement, 4) + '（' + fmtPct(ev.out_of_sample_improvement, { signed: true }) + '）</strong></div>');
      parts.push('<div><span>out_of_sample_signals / in_sample_signals</span><strong>' + esc(ev.out_of_sample_signals) + ' / ' + esc(ev.in_sample_signals) + '</strong></div>');
      parts.push('<div><span>horizon / baseline</span><strong>' + esc(ev.horizon) + ' 日 / ' + esc(ev.baseline) + '</strong></div>');
      parts.push('<div><span>规则</span><strong>' + esc((rule.type || '-') + ' · ' + (rule.action || '-') + ' · blend ' + (rule.blend_fraction === undefined ? '-' : rule.blend_fraction)) + '</strong></div>');
      parts.push('<div><span>审批</span><strong>' + esc((l.reviewed_by || '-') + ' · ' + (l.review_note || '')) + '</strong></div>');
      parts.push('</div>');
      parts.push('<details class="evolution-details"><summary>查看完整规则、证据与门控 JSON</summary><pre class="evolution-json">' + esc(JSON.stringify({ rule: l.rule, evidence: l.evidence, gate: l.gate }, null, 2)) + '</pre></details>');
      parts.push('</div>');
    });
    var quarantined = lessons.quarantined || [];
    if (quarantined.length) {
      parts.push('<div class="evolution-details"><div class="evolution-lesson-head"><span class="evolution-badge quarantined">quarantined</span><strong>隔离区候选（' + quarantined.length + ' 条，未通过门控，不能约束决策）</strong></div>');
      parts.push('<p class="evolution-note">隔离区候选必须通过证据门控并人工执行 <code>python3 -m fund_portfolio evolve approve &lt;id&gt; --root evolution_demo</code> 才能生效；可用 <code>python3 -m fund_portfolio evolve review --root evolution_demo</code> 查看门控详情。</p>');
      parts.push('<details><summary>展开查看 ' + quarantined.length + ' 条隔离区候选与未通过原因</summary><div class="evolution-scroll"><table class="evolution-meta-table"><thead><tr><th>lesson</th><th>标题</th><th>状态</th><th>未通过门控原因</th></tr></thead><tbody>');
      quarantined.forEach(function (l) {
        var reasons = l.failure_reasons || ((l.gate || {}).failures || []);
        parts.push('<tr><td><code>' + esc(l.id) + '</code></td><td class="cell-wrap">' + esc(l.title) + '</td><td><span class="evolution-badge quarantined">' + esc(l.status) + '</span></td><td class="reasons-cell">' + esc(reasons.join('；')) + '</td></tr>');
      });
      parts.push('</tbody></table></div></details></div>');
    }
    parts.push('</div>');

    parts.push('<div class="evolution-block"><h3>可复现命令</h3><ul class="evolution-command-list">');
    commands.forEach(function (cmd) { parts.push('<li><code>' + esc(cmd) + '</code></li>'); });
    parts.push('</ul></div>');
    if (links.length) {
      parts.push('<div class="evolution-links">');
      links.forEach(function (link) {
        parts.push('<a class="btn secondary" href="' + esc(link.href) + '" target="_blank" rel="noopener">' + esc(link.label) + ' ↗</a>');
      });
      parts.push('</div>');
    }
    parts.push('<div class="model-disclaimer">' + esc(data.data_note || '') + ' 回测/模拟推演，不代表未来收益，不构成投资建议。</div>');
    content.innerHTML = parts.join('');
  }

  function initEvolution(inlineData) {
    var fallback = inlineData && !inlineData.error ? inlineData : null;
    if (STATIC_MODE) {
      if (fallback) renderEvolution(fallback);
      else if (inlineData) renderEvolution(inlineData);
      return;
    }
    fetch('/api/evolution', { headers: { 'Accept': 'application/json' } })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (body) {
          if (!response.ok) {
            var message = body && body.error ? body.error : '请求失败（HTTP ' + response.status + '）';
            throw new Error(message);
          }
          return body;
        });
      })
      .then(function (data) { renderEvolution(data); })
      .catch(function (err) {
        if (fallback) {
          renderEvolution(fallback);
        } else if (inlineData) {
          renderEvolution(inlineData);
        } else {
          renderEvolution({ error: err && err.message ? err.message : '未知错误' });
        }
      });
  }

  function initModelFilter() {
    var container = $('model-filter');
    if (!container) return;
    container.querySelectorAll('button[data-model-filter]').forEach(function (button) {
      button.addEventListener('click', function () {
        state.modelFilter = button.getAttribute('data-model-filter') || 'all';
        container.querySelectorAll('button[data-model-filter]').forEach(function (item) {
          var active = item === button;
          item.classList.toggle('active', active);
          item.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
        if (state.modelsPayload) renderModels(state.modelsPayload);
      });
    });
  }

  function syncInputsFromData(data) {
    var query = data.query || {};
    var cash = num(query.cash);
    var rf = num(query.risk_free_rate);
    $('cash-input').value = cash === null ? '0' : String(Number(cash.toFixed(2)));
    $('rf-input').value = rf === null ? '2' : String(Number((rf * 100).toFixed(4)));
  }

  function updateDownloadLink(params) {
    var link = $('download-report');
    if (!link) return;
    var rf = params && num(params.riskFreeRate) !== null ? params.riskFreeRate : 0.02;
    var cash = params && num(params.cash) !== null ? params.cash : 0;
    link.setAttribute(
      'href',
      '/api/report?risk_free_rate=' + encodeURIComponent(String(rf)) +
      '&cash=' + encodeURIComponent(String(cash)) + '&download=1'
    );
  }

  function renderAll(data, isInitial) {
    state.data = data;
    var codes = (data.correlation && data.correlation.codes) || [];
    if (!state.fundsInitialized) {
      state.activeFunds = new Set(codes);
      state.fundsInitialized = true;
    } else {
      var valid = new Set(codes);
      Array.from(state.activeFunds).forEach(function (code) {
        if (!valid.has(code)) state.activeFunds.delete(code);
      });
    }
    var errors = [];
    function run(label, fn) {
      try { fn(data); }
      catch (err) { errors.push(label + '：' + (err && err.message ? err.message : String(err))); }
    }
    run('顶栏', renderHeader);
    run('KPI', renderKpis);
    run('配置', renderAllocation);
    run('类别分布', renderCategory);
    run('净值走势控件', renderChartControls);
    run('净值走势图', drawChart);
    run('持仓明细', renderHoldings);
    run('相关性热力图', renderCorrelation);
    run('再平衡', renderRebalance);
    run('分散度提示', renderHints);
    if (errors.length) showBanner('部分区块渲染失败：' + errors.join('；'));
    else hideBanner();
  }

  function readInputs() {
    var cashRaw = $('cash-input').value.trim();
    var rfRaw = $('rf-input').value.trim();
    if (cashRaw === '') throw new Error('请输入可用现金（元）');
    if (rfRaw === '') throw new Error('请输入无风险利率（%）');
    var cash = Number(cashRaw);
    var rfPct = Number(rfRaw);
    if (!Number.isFinite(cash)) throw new Error('可用现金必须是数字');
    if (cash < 0) throw new Error('可用现金不能为负数');
    if (!Number.isFinite(rfPct)) throw new Error('无风险利率必须是数字');
    if (rfPct < -100 || rfPct > 100) throw new Error('无风险利率需在 -100% 到 100% 之间');
    return { cash: cash, riskFreeRate: rfPct / 100 };
  }

  function setLoading(loading) {
    var button = $('refresh-btn');
    if (!button) return;
    button.disabled = loading;
    button.textContent = loading ? '刷新中…' : '刷新';
  }

  function refreshFromInputs() {
    if (STATIC_MODE) {
      showInputError('静态演示页：实时再平衡计算请在本地运行 python3 -m fund_portfolio serve 使用。');
      return;
    }
    var params;
    try {
      params = readInputs();
    } catch (err) {
      state.requestSeq += 1;
      setLoading(false);
      showInputError(err.message || '输入不合法');
      return;
    }
    hideInputError();
    updateDownloadLink(params);
    var seq = ++state.requestSeq;
    var url = '/api/dashboard?risk_free_rate=' + encodeURIComponent(String(params.riskFreeRate)) +
      '&cash=' + encodeURIComponent(String(params.cash));
    if (state.activeModelId) {
      url += '&model_id=' + encodeURIComponent(state.activeModelId);
      if (state.activeModelUsePool) url += '&pool=1';
    }
    setLoading(true);
    fetch(url, { headers: { 'Accept': 'application/json' } })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (body) {
          if (!response.ok) {
            var message = body && body.error ? body.error : '请求失败（HTTP ' + response.status + '）';
            throw new Error(message);
          }
          return body;
        });
      })
      .then(function (data) {
        if (seq !== state.requestSeq) return;
        renderAll(data, false);
      })
      .catch(function (err) {
        if (seq !== state.requestSeq) return;
        showInputError('刷新失败：' + (err && err.message ? err.message : '未知错误'));
      })
      .finally(function () {
        if (seq === state.requestSeq) setLoading(false);
      });
  }

  function scheduleRefresh() {
    clearTimeout(state.debounceTimer);
    state.debounceTimer = setTimeout(refreshFromInputs, 260);
  }

  function init() {
    try {
      var initial = window.__INITIAL_DATA__;
      if (!initial || typeof initial !== 'object') {
        showBanner('页面未获取到初始数据，请确认服务正常运行后刷新重试。');
        return;
      }
      renderAll(initial, true);
      syncInputsFromData(initial);
      initTabs();
      initModelFilter();
      if (initial.model_portfolios) renderModels(initial.model_portfolios);
      initScreenFilters();
      if (initial.screening) renderScreening(initial.screening);
      initEvolution(window.__EVOLUTION_DATA__ || initial.evolution);
      if (!applyHashTab({ smooth: false })) {
        activateTab('overview', { scrollTop: false });
      }
      var query = initial.query || {};
      updateDownloadLink({
        cash: num(query.cash) === null ? 0 : query.cash,
        riskFreeRate: num(query.risk_free_rate) === null ? 0.02 : query.risk_free_rate
      });
      if (STATIC_MODE) {
        var noteEl = $('static-note');
        if (noteEl) {
          noteEl.textContent = '静态演示页：真实数据来源：天天基金/东方财富 · 截至 2026-12-31 · 仅研究演示，不构成投资建议；历史业绩不代表未来。模型组合载入使用内联数据；实时再平衡刷新、指数筛选交互与 Markdown 报告下载请在本地运行 python3 -m fund_portfolio serve。';
          noteEl.classList.remove('hidden');
        }
        ['cash-input', 'rf-input', 'refresh-btn'].forEach(function (id) {
          var el = $(id);
          if (el) {
            el.disabled = true;
            el.title = '静态演示页：实时交互请在本地 serve 使用';
          }
        });
        var downloadEl = $('download-report');
        if (downloadEl) downloadEl.classList.add('hidden');
      } else {
        $('refresh-btn').addEventListener('click', refreshFromInputs);
        $('cash-input').addEventListener('input', scheduleRefresh);
        $('rf-input').addEventListener('input', scheduleRefresh);
      }
      var resizeTimer = null;
      window.addEventListener('resize', function () {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(function () {
          if (state.data) {
            try { drawChart(); } catch (err) { /* 保持页面可用 */ }
          }
        }, 160);
      });
    } catch (err) {
      showBanner('页面初始化失败：' + (err && err.message ? err.message : String(err)));
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
</script>
<script>
(function () {
  'use strict';
  var seq = 0;
  var lastResult = null;

  function byId(id) { return document.getElementById(id); }
  function esc(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch];
    });
  }
  function pct(value, digits) {
    var n = Number(value);
    if (!Number.isFinite(n)) return '-';
    return (n * 100).toFixed(digits === undefined ? 1 : digits) + '%';
  }
  function money(value) {
    var n = Number(value);
    if (!Number.isFinite(n)) return '-';
    return n.toLocaleString('zh-CN', { maximumFractionDigits: 0 }) + ' 元';
  }
  function setStatus(message, isError) {
    var el = byId('forecast-status');
    if (!el) return;
    if (!message) { el.className = 'inline-note hidden'; el.textContent = ''; return; }
    el.className = 'inline-note' + (isError ? ' error' : '');
    el.textContent = message;
  }

  function renderForecast(result) {
    lastResult = result;
    var container = byId('forecast-content');
    if (!container) return;
    var years = result.years || [5];
    var activeInput = byId('forecast-years');
    var selectedYear = activeInput ? String(activeInput.value) : String(years[years.length - 1]);
    if (years.map(String).indexOf(selectedYear) === -1) selectedYear = String(years[years.length - 1]);
    if (activeInput && years.map(String).indexOf(selectedYear) === -1) {
      // 允许用户在回调里切换年份；如果结果已包含该年份则同步，否则回退到结果中最后一个年份。
      activeInput.value = selectedYear;
    }
    var horizon = (result.horizons || {})[selectedYear] || {};
    var range = result.expected_annual_return_range || {};
    var probs = horizon.target_probabilities || {};
    var ann = horizon.annualized_return || {};
    var cum = horizon.cumulative_return || {};
    var mdd = horizon.max_drawdown || {};
    var distTargets = Object.keys(probs);

    function card(label, value, note) {
      return '<div class="summary-card"><span>' + esc(label) + '</span><strong>' + esc(value) + '</strong>' +
        (note ? '<div class="kpi-note">' + esc(note) + '</div>' : '') + '</div>';
    }
    var cards = [
      card('预期年化（building blocks）', pct(result.expected_annual_return, 2), '含估值调整 ' + pct((result.expected_annual_return_by_horizon || {})[selectedYear], 2) + ' · bear ' + pct(range.bear, 1) + ' ~ bull ' + pct(range.bull, 1)),
      card('预期波动（年化）', pct(result.expected_volatility, 1), result.method && result.method.historical_nav_used ? '历史 NAV + 假设' : '全部假设'),
      card('持有 ' + selectedYear + ' 年 年化中位', pct(ann.p50, 1), 'p5 ' + pct(ann.p5, 1) + ' ~ p95 ' + pct(ann.p95, 1)),
      card('亏损概率', pct(horizon.loss_probability, 1), '累计收益 < 0 的频率'),
      card('最大回撤 p50 / p95', pct(mdd.p50, 1) + ' / ' + pct(mdd.p95, 1), '肥尾模拟回撤分布'),
      card('预期年化区间', pct(range.min, 2) + ' ~ ' + pct(range.max, 2), 'bear ~ bull 三情景'),
      card('累计收益中位（' + selectedYear + '年）', pct(cum.p50, 1), 'p5 ' + pct(cum.p5, 1) + ' ~ p95 ' + pct(cum.p95, 1)),
      card('期末终值中位（本金=1）', ((horizon.terminal_wealth || {}).p50 !== undefined ? Number(horizon.terminal_wealth.p50).toFixed(3) : '-'), '10 年预测对假设高度敏感，不是承诺')
    ];
    distTargets.forEach(function (key) {
      cards.push(card('达成年化 ≥ ' + key + ' 概率', pct(probs[key], 1), '基于情景加权模拟'));
    });
    var html = '<div class="forecast-summary">' + cards.join('') + '</div>';
    html += '<div class="table-wrap"><table class="screen-table"><thead><tr>' +
      '<th>持有 ' + esc(selectedYear) + ' 年分布</th><th class="right">p5</th><th class="right">p25</th>' +
      '<th class="right">p50 / 中位</th><th class="right">p75</th><th class="right">p95</th></tr></thead><tbody>' +
      '<tr><td>累计收益</td><td class="num">' + pct(cum.p5) + '</td><td class="num">' + pct(cum.p25) + '</td><td class="num">' +
      pct(cum.p50) + '</td><td class="num">' + pct(cum.p75) + '</td><td class="num">' + pct(cum.p95) + '</td></tr>' +
      '<tr><td>年化收益</td><td class="num">' + pct(ann.p5) + '</td><td class="num">' + pct(ann.p25) + '</td><td class="num">' +
      pct(ann.p50) + '</td><td class="num">' + pct(ann.p75) + '</td><td class="num">' + pct(ann.p95) + '</td></tr>' +
      '<tr><td>最大回撤</td><td class="num">' + pct(mdd.p5) + '</td><td class="num">-</td><td class="num">' +
      pct(mdd.p50) + '</td><td class="num">-</td><td class="num">' + pct(mdd.p95) + '</td></tr>' +
      '</tbody></table></div>';

    var scenarioNames = { bull: '乐观 bull', base: '基准 base', bear: '保守 bear' };
    var scenarioCards = ['bull', 'base', 'bear'].map(function (key) {
      var sc = (result.scenarios || {})[key] || {};
      var sh = ((sc.horizons || {})[selectedYear]) || {};
      var sha = sh.annualized_return || {};
      var shm = sh.max_drawdown || {};
      var shp = sh.target_probabilities || {};
      var probText = Object.keys(shp).map(function (k) { return 'P(≥' + k + ') ' + pct(shp[k], 1); }).join('；');
      return '<div class="forecast-scenario"><h4>' + esc(scenarioNames[key] || key) + '（权重 ' + pct(sc.weight, 0) + '）</h4>' +
        '<div>预期年化：<strong>' + pct(sc.expected_return, 2) + '</strong> | 年化中位：<strong>' + pct(sha.p50, 1) + '</strong></div>' +
        '<div>累计中位：' + pct((sh.cumulative_return || {}).p50, 1) + ' | 亏损概率：' + pct(sh.loss_probability, 1) + '</div>' +
        '<div>最大回撤 p50/p95：' + pct(shm.p50, 1) + ' / ' + pct(shm.p95, 1) + '</div>' +
        '<div class="muted">' + esc(probText) + '</div></div>';
    }).join('');
    html += '<h3 style="margin:14px 0 6px;font-size:14px;">三情景结果（持有 ' + esc(selectedYear) + ' 年）</h3>' +
      '<div class="forecast-scenario-grid">' + scenarioCards + '</div>';
    html += '<h3 style="margin:14px 0 6px;font-size:14px;">关键假设与来源</h3><ul class="forecast-assumptions">' +
      (result.assumptions_summary || []).map(function (item) {
        var sr = item.scenario_returns || {};
        var rng = item.expected_return_range || {};
        return '<li><strong>' + esc(item.key) + '</strong>（权重 ' + pct(item.weight, 1) + '）：基准 ' + pct(sr.base, 2) +
          '，区间 ' + pct(rng.min, 2) + '~' + pct(rng.max, 2) + '，假设波动 ' + pct(item.volatility, 1) +
          '；来源：' + esc(item.source || '-') + '；' + esc(item.notes || '') + '</li>';
      }).join('') + '</ul>';
    if (result.conditional_display && result.conditional_display.length) {
      html += '<div class="inline-note" style="margin-top:10px;"><strong>条件仓位（有效权重）：</strong><ul style="margin:6px 0 0;padding-left:18px;">' +
        result.conditional_display.map(function (line) { return '<li>' + esc(line) + '</li>'; }).join('') + '</ul></div>';
    }
    if (result.valuation_adjustment) {
      var va = result.valuation_adjustment || {};
      var pa = va.portfolio_adjustment_by_year || {};
      var vaAssets = va.assets || {};
      var excludedNames = (va.excluded_assets || []).filter(function (key) {
        var d = vaAssets[key] || {};
        return d.informational_only;
      });
      html += '<div class="inline-note" style="margin-top:10px;"><strong>估值均值回归调整（' + esc(va.mode || '-') + '）：</strong>' +
        esc(va.label || '') + '；组合年化调整 ' + Object.keys(pa).map(function (k) { return k + '年 ' + pct(pa[k], 2); }).join(' / ') +
        '。仅红利/创业板/科创50 纳入；' +
        (excludedNames.length ? '美股不纳入均值回归（included_in_mean_reversion=false：' + esc(excludedNames.join('、')) + '，PE/分位仅展示与风险提示，三情景预期收益一致）；' : '') +
        '10 年预测对假设高度敏感，不是承诺；红利当前真实估值分位处于高估，新增资金宜分批/降低追高比例，等待回归。</div>';
    }
    if (result.assumptions_meta && result.assumptions_meta.methodology) {
      html += '<div class="muted" style="font-size:11.5px;margin-top:8px;">方法：' + esc(result.assumptions_meta.methodology) + '</div>';
    }
    container.innerHTML = html;
    var dis = byId('forecast-disclaimer');
    if (dis) {
      var notes = ((result.assumptions_meta || {}).risk_notes || []).join(' ');
      dis.textContent = (result.disclaimer || '') + (notes ? ' 风险提示：' + notes : '');
    }
  }

  function loadForecast() {
    var modelEl = byId('forecast-model');
    var yearsEl = byId('forecast-years');
    var targetEl = byId('forecast-target');
    if (!modelEl || !yearsEl || !targetEl) return;
    if (window.__STATIC_MODE__) {
      setStatus('静态站点模式：完整前瞻预测（2027-01-01 视角、真实数据协方差、三情景与假设）请打开 forecast.html 页面。', false);
      return;
    }
    var model = modelEl.value || '10c';
    var years = yearsEl.value || '5';
    var targetPct = Number(targetEl.value);
    if (!Number.isFinite(targetPct) || targetPct <= 0 || targetPct >= 100) {
      setStatus('请输入 0 到 100 之间的目标年化（%）。', true);
      return;
    }
    var target = targetPct / 100;
    var mySeq = ++seq;
    setStatus('正在计算前瞻概率推演（蒙特卡洛模拟）…', false);
    var btn = byId('forecast-run');
    if (btn) btn.disabled = true;
    fetch('/api/forecast?model=' + encodeURIComponent(model) + '&years=' + encodeURIComponent(years) +
      '&target=' + encodeURIComponent(String(target)), { headers: { 'Accept': 'application/json' } })
      .then(function (response) {
        return response.json().catch(function () { return {}; }).then(function (body) {
          if (!response.ok) throw new Error(body && body.error ? body.error : '请求失败（HTTP ' + response.status + '）');
          return body;
        });
      })
      .then(function (data) {
        if (mySeq !== seq) return;
        setStatus('', false);
        renderForecast(data);
      })
      .catch(function (err) {
        if (mySeq !== seq) return;
        var isStatic = window.location.protocol === 'file:' || /(?:^|\/)dashboard\.html$/.test(window.location.pathname);
        if (isStatic) {
          setStatus('静态站点模式：完整前瞻预测请打开 forecast.html 页面。', false);
          return;
        }
        setStatus('前瞻预测加载失败：' + (err && err.message ? err.message : '未知错误'), true);
      })
      .finally(function () {
        if (btn) btn.disabled = false;
      });
  }

  function initForecast() {
    var runBtn = byId('forecast-run');
    if (!runBtn) return;
    var pageLink = byId('forecast-page-link');
    if (pageLink && window.__STATIC_MODE__) pageLink.classList.remove('hidden');
    runBtn.addEventListener('click', loadForecast);
    ['forecast-model', 'forecast-years'].forEach(function (id) {
      var el = byId(id);
      if (el) el.addEventListener('change', loadForecast);
    });
    var targetEl = byId('forecast-target');
    if (targetEl) {
      targetEl.addEventListener('change', loadForecast);
    }
    loadForecast();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initForecast);
  } else {
    initForecast();
  }
})();
</script>
</body>
</html>
"""


def _safe_json_for_script(data: Any) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        payload.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_dashboard_html(
    initial_data: dict[str, Any],
    *,
    static_mode: bool = False,
    model_dashboards: dict[str, Any] | None = None,
) -> str:
    """把初始数据安全嵌入单页 HTML 并返回；static_mode 用于无后端的静态站点。"""
    payload = _safe_json_for_script(initial_data)
    evolution_payload = _safe_json_for_script(initial_data.get("evolution") or {})
    if static_mode:
        bootstrap = (
            "<script>window.__STATIC_MODE__ = true; window.__EVOLUTION_DATA__ = "
            + evolution_payload
            + "; window.__MODEL_DASHBOARDS__ = "
            + _safe_json_for_script(model_dashboards or {})
            + ";</script>"
        )
    else:
        bootstrap = (
            "<script>window.__STATIC_MODE__ = false; window.__EVOLUTION_DATA__ = "
            + evolution_payload
            + "; window.__MODEL_DASHBOARDS__ = null;</script>"
        )
    from .hithink import (
        build_data_sources,
        load_market_snapshot,
        load_nav_snapshot,
        load_valuation_snapshot,
        render_hithink_section_html,
    )

    market = initial_data.get("hithink_market")
    if not isinstance(market, dict) or not market:
        market = load_market_snapshot()
    nav_snapshot = initial_data.get("hithink_nav")
    if not isinstance(nav_snapshot, dict) or not nav_snapshot:
        nav_snapshot = load_nav_snapshot()
    hithink_val = initial_data.get("hithink_valuation")
    if not isinstance(hithink_val, dict) or not hithink_val:
        hithink_val = load_valuation_snapshot()
    sources = initial_data.get("data_sources")
    if not isinstance(sources, dict) or not sources:
        sources = build_data_sources()
    hithink_html = render_hithink_section_html(
        market, hithink_val, sources, nav_snapshot=nav_snapshot
    )
    from .dividend_fund import render_dividend_fund_section_html

    dividend_html = render_dividend_fund_section_html()
    html = HTML_TEMPLATE.replace("__HITHINK_SECTION__", hithink_html)
    html = html.replace("__DIVIDEND_FUND_SECTION__", dividend_html)
    html = html.replace("__INITIAL_DATA_JSON__", payload)
    return html.replace("__STATIC_BOOTSTRAP__", bootstrap)
