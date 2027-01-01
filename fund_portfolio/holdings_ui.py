"""「我的持仓」前端区块（内联 HTML/CSS/JS；本地 127.0.0.1 私有文件 / 静态 localStorage）。

隐私：本模块从不读取或嵌入用户真实持仓数据；只嵌入公开基金池/净值/模型权重与空表单。
"""

from __future__ import annotations

import html
import json
from typing import Any, Mapping

from .holdings import (
    BUCKET_DEFAULT_FUND,
    CODE_BUCKET,
    DEFAULT_MODEL_ID,
    DEFAULT_MIN_AMOUNT,
    DEFAULT_MIN_DEVIATION,
    HOLDINGS_ENV_VAR,
    KNOWN_FUNDS,
    load_nav_catalog,
    resolve_storage_path,
)


def _safe_json(data: Any) -> str:
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _prepare_models(models: list[Mapping[str, Any]] | None) -> dict[str, Any]:
    prepared: list[Mapping[str, Any]] = []
    if models:
        for model in models:
            if "effective_sub_allocation" not in model or "valuation_conditions" not in model:
                try:
                    from .valuation import apply_valuation_to_model

                    model = apply_valuation_to_model(model)
                except Exception:
                    pass
            prepared.append(model)
    else:
        try:
            from .model_portfolios import load_model_library

            prepared = list(load_model_library().get("models", []))
        except Exception:
            prepared = []
    alias = {
        "红利指数": "红利",
        "红利低波": "红利",
        "红利": "红利",
        "债券指数": "债券",
        "货币指数": "货币",
        "黄金指数": "黄金",
        "纳斯达克100": "纳斯达克100",
        "标普500": "标普500",
        "创业板指": "创业板指",
        "科创50": "科创50",
    }
    payload: dict[str, Any] = {}
    for model in prepared:
        mid = str(model.get("id") or "")
        if not mid:
            continue
        sub = model.get("effective_sub_allocation") or model.get("sub_allocation") or {}
        targets: dict[str, float] = {}
        for key, value in sub.items():
            try:
                w = float(value)
            except (TypeError, ValueError):
                continue
            if w <= 1e-12:
                continue
            bucket = alias.get(str(key), str(key))
            targets[bucket] = targets.get(bucket, 0.0) + w
        conditions: list[str] = []
        for cond in model.get("valuation_conditions") or []:
            if not isinstance(cond, Mapping):
                continue
            try:
                pct = float(cond.get("percentile")) * 100
                threshold = float(cond.get("threshold")) * 100
                eff = float(cond.get("effective_weight")) * 100
            except (TypeError, ValueError):
                continue
            moved = cond.get("moved_to")
            conditions.append(
                f"{cond.get('index_name') or cond.get('sub_key')}：{cond.get('state') or '-'}"
                f"（分位 {pct:.1f}% / 阈值 ≤{threshold:.0f}%，实际 {eff:.0f}%"
                + (f"，转入{moved}" if moved else "")
                + "）"
            )
        payload[mid] = {
            "id": mid,
            "name": str(model.get("name") or mid),
            "risk": str(model.get("risk_level") or ""),
            "target": model.get("target_annual_return"),
            "horizon": str(model.get("horizon") or ""),
            "targets": targets,
            "conditions": conditions,
        }
    return payload


HOLDINGS_LOGIC_JS = r'''
  function hKnownName(code) {
    var map = (DATA.knownFunds || {});
    return map[code] || code;
  }
  function hRound(value, digits) {
    var p = Math.pow(10, digits || 0);
    return Math.round((Number(value) || 0) * p) / p;
  }
  function hNormalize(raw, navMap) {
    raw = raw || {};
    var catalog = navMap || DATA.navCatalog || {};
    var date = String(raw.date || '').trim();
    if (!date) {
      var now = new Date();
      date = now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-' + String(now.getDate()).padStart(2, '0');
    } else {
      date = date.slice(0, 10);
    }
    var code = String(raw.code || '').trim();
    var nameInput = String(raw.name || '').trim();
    if (!code && nameInput) {
      var keys = Object.keys(DATA.knownFunds || {});
      for (var i = 0; i < keys.length; i++) {
        var c = keys[i], n = DATA.knownFunds[c];
        if (nameInput.toLowerCase() === c.toLowerCase() || nameInput === n || nameInput.toLowerCase() === String(n).toLowerCase()) {
          code = c; break;
        }
      }
    }
    if (!code) code = nameInput;
    if (!code) throw new Error('请填写基金代码或名称');
    var name = nameInput || hKnownName(code);
    var entry = catalog[code] || null;
    var catalogNav = entry && Number(entry.nav) > 0 ? Number(entry.nav) : null;
    var amountIn = raw.amount === '' || raw.amount === null || raw.amount === undefined ? null : Number(raw.amount);
    var sharesIn = raw.shares === '' || raw.shares === null || raw.shares === undefined ? null : Number(raw.shares);
    var navIn = raw.nav === '' || raw.nav === null || raw.nav === undefined ? null : Number(raw.nav);
    if (amountIn !== null && (!Number.isFinite(amountIn) || amountIn < 0)) throw new Error('买入金额不能为负数');
    if (sharesIn !== null && (!Number.isFinite(sharesIn) || sharesIn <= 0)) sharesIn = null;
    if (navIn !== null && (!Number.isFinite(navIn) || navIn <= 0)) navIn = null;
    var feeRate = Math.max(0, Math.min(100, Number(raw.fee_rate || 0) || 0));
    var navUsed = navIn !== null ? navIn : catalogNav;
    var navDate = '', navSource = '';
    if (navIn !== null) { navDate = String(raw.nav_date || date); navSource = '用户录入净值'; }
    else if (catalogNav !== null) { navDate = String(entry.date || ''); navSource = String(entry.source || '本地最新净值'); }
    var shares = sharesIn;
    if (shares === null && amountIn !== null && navUsed !== null && navUsed > 0) shares = amountIn / navUsed;
    var amount = amountIn;
    if (amount === null && shares !== null && navUsed !== null && navUsed > 0) amount = shares * navUsed;
    if (amount === null) amount = 0;
    var fee = amount * feeRate / 100;
    var cost = amount + fee;
    var warnings = [];
    if (navUsed === null || !(navUsed > 0)) warnings.push('缺少该基金最新净值：请填写份额或最新净值（不编造净值），当前市值无法计算');
    if (shares === null || shares <= 0) warnings.push('缺少持有份额：请输入金额/份额/净值');
    var id = String(raw.id || '').trim();
    if (!id) id = 'tx-' + date.replace(/-/g, '') + '-' + Math.random().toString(36).slice(2, 8);
    return {
      id: id, date: date, code: code, name: name,
      amount: hRound(amount, 2),
      shares: shares === null ? null : hRound(shares, 6),
      nav: navUsed === null ? null : hRound(navUsed, 6),
      nav_date: navDate, nav_source: navSource,
      fee_rate: hRound(feeRate, 4), fee: hRound(fee, 2), cost: hRound(cost, 2),
      note: String(raw.note || '').trim().slice(0, 200),
      warnings: warnings
    };
  }
  function hEvaluate(transactions, modelId, modelsMap, navMap, addedCash, minDev, minAmount) {
    var catalog = navMap || DATA.navCatalog || {};
    var models = modelsMap || DATA.models || {};
    var model = models[modelId] || models[DATA.defaultModel] || Object.keys(models).map(function (k) { return models[k]; })[0] || { id: modelId, name: modelId, targets: {}, conditions: [] };
    var minDevVal = (minDev === undefined || minDev === null) ? 0.01 : Number(minDev);
    var minAmtVal = (minAmount === undefined || minAmount === null) ? 100 : Number(minAmount);
    var added = Math.max(0, Number(addedCash) || 0);
    var warnings = [];
    var txs = [];
    (transactions || []).forEach(function (raw, idx) {
      try {
        var tx = hNormalize(raw, catalog);
        txs.push(tx);
        (tx.warnings || []).forEach(function (w) { warnings.push(tx.date + ' ' + tx.code + ': ' + w); });
      } catch (e) {
        warnings.push('第 ' + (idx + 1) + ' 条记录无效：' + (e && e.message ? e.message : e));
      }
    });
    var positions = {};
    txs.forEach(function (tx) {
      if (!positions[tx.code]) {
        positions[tx.code] = { code: tx.code, name: tx.name || hKnownName(tx.code), shares: 0, cost: 0, amount: 0, fee: 0, lastNav: null, lastNavDate: '', txCount: 0 };
      }
      var pos = positions[tx.code];
      if (tx.shares) pos.shares += Number(tx.shares);
      pos.cost += Number(tx.cost || 0);
      pos.amount += Number(tx.amount || 0);
      pos.fee += Number(tx.fee || 0);
      pos.txCount += 1;
      if (tx.nav) { pos.lastNav = Number(tx.nav); pos.lastNavDate = String(tx.nav_date || tx.date || ''); }
    });
    var totalMarket = 0;
    var posList = [];
    Object.keys(positions).forEach(function (code) {
      var pos = positions[code];
      var entry = catalog[code] || null;
      var nav = null, navDate = '', navSource = '';
      if (entry && Number(entry.nav) > 0) {
        nav = Number(entry.nav); navDate = String(entry.date || ''); navSource = String(entry.source || '本地最新净值');
        if (entry.name && (!pos.name || pos.name === code)) pos.name = entry.name;
      } else if (pos.lastNav) {
        nav = pos.lastNav; navDate = pos.lastNavDate; navSource = '最近录入净值（非最新行情，请手动更新）';
        warnings.push(code + ' 缺少最新公开净值，暂用最近录入净值 ' + nav + '（' + navDate + '），请核对最新净值/份额');
      } else {
        warnings.push(code + ' 缺少最新净值与录入净值，无法计算市值；请填写最新净值或份额');
      }
      var mv = nav !== null ? hRound(pos.shares * nav, 2) : null;
      if (mv !== null) totalMarket += mv;
      pos.latest_nav = nav; pos.nav_date = navDate; pos.nav_source = navSource;
      pos.market_value = mv; pos.shares = hRound(pos.shares, 6);
      pos.cost = hRound(pos.cost, 2); pos.amount = hRound(pos.amount, 2); pos.fee = hRound(pos.fee, 2);
      pos.bucket = (DATA.codeBucket || {})[code] || '其他';
      pos.pnl = mv !== null ? hRound(mv - pos.cost, 2) : null;
      pos.pnl_pct = (mv !== null && pos.cost > 0) ? (mv - pos.cost) / pos.cost * 100 : null;
      pos.missing_nav = nav === null;
      posList.push(pos);
    });
    var totalValue = totalMarket + added;
    posList.forEach(function (p) { p.current_weight = (p.market_value !== null && totalValue > 0) ? p.market_value / totalValue : 0; });
    var targets = model.targets || {};
    var bucketNames = [];
    Object.keys(targets).forEach(function (b) { if (bucketNames.indexOf(b) < 0) bucketNames.push(b); });
    posList.forEach(function (p) { if (bucketNames.indexOf(p.bucket) < 0) bucketNames.push(p.bucket); });
    var buckets = bucketNames.map(function (bucket) {
      var held = posList.filter(function (p) { return p.bucket === bucket; });
      var curVal = held.reduce(function (s, p) { return s + (p.market_value || 0); }, 0);
      var costVal = held.reduce(function (s, p) { return s + p.cost; }, 0);
      var tw = Number(targets[bucket] || 0);
      var cw = totalValue > 0 ? curVal / totalValue : 0;
      var tv = totalValue * tw;
      var rawDiff = tv - curVal;
      var dev = cw - tw;
      var action, diff, reason;
      if (Math.abs(dev) < minDevVal || Math.abs(rawDiff) < minAmtVal) {
        action = 'hold'; diff = 0;
        reason = '偏离 ' + (dev * 100 >= 0 ? '+' : '') + (dev * 100).toFixed(1) + '% / 差额 ' + rawDiff.toFixed(2) + ' 元在阈值（<' + (minDevVal * 100).toFixed(0) + '% 或 <' + minAmtVal.toFixed(0) + ' 元）内 → 不动';
      } else if (rawDiff > 0) {
        action = 'buy'; diff = rawDiff;
        reason = '低配 ' + Math.abs(dev * 100).toFixed(1) + '% → 买入约 ' + rawDiff.toFixed(2) + ' 元';
      } else {
        action = 'sell'; diff = rawDiff;
        reason = '超配 ' + Math.abs(dev * 100).toFixed(1) + '% → 卖出约 ' + Math.abs(rawDiff).toFixed(2) + ' 元';
      }
      return {
        bucket: bucket, target_weight: tw, current_weight: cw, target_value: hRound(tv, 2), current_value: hRound(curVal, 2),
        cost: hRound(costVal, 2), raw_diff: hRound(rawDiff, 2), diff: hRound(diff, 2),
        deviation: dev, deviation_pct_points: hRound(dev * 100, 2), action: action,
        action_label: action === 'buy' ? '买入' : (action === 'sell' ? '卖出' : '不动'),
        reason: reason, held_codes: held.map(function (p) { return p.code; })
      };
    });
    var totalCost = hRound(posList.reduce(function (s, p) { return s + p.cost; }, 0), 2);
    var totalPnl = hRound(totalMarket - totalCost, 2);
    return {
      model: model, conditions: model.conditions || [], transactions: txs, positions: posList, buckets: buckets,
      summary: {
        total_cost: totalCost, total_market_value: hRound(totalMarket, 2), added_cash: hRound(added, 2),
        total_value: hRound(totalValue, 2), total_pnl: totalPnl,
        total_pnl_pct: totalCost > 0 ? hRound(totalPnl / totalCost * 100, 2) : null,
        position_count: posList.length, tx_count: txs.length,
        min_deviation: minDevVal, min_amount: minAmtVal
      },
      warnings: warnings
    };
  }
  function hToCSV(transactions) {
    var header = ['date','code','name','amount','shares','nav','nav_date','fee_rate','fee','cost','note','id'];
    var lines = [header.join(',')];
    (transactions || []).forEach(function (tx) {
      var row = header.map(function (key) {
        var v = tx[key] === null || tx[key] === undefined ? '' : String(tx[key]);
        return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
      });
      lines.push(row.join(','));
    });
    return lines.join('\n');
  }
  function hParseCSV(text) {
    var lines = String(text || '').replace(/^\ufeff/, '').split(/\r?\n/).filter(function (l) { return l.trim().length; });
    if (!lines.length) return [];
    function splitLine(line) {
      var out = [], cur = '', inQ = false;
      for (var i = 0; i < line.length; i++) {
        var ch = line[i];
        if (inQ) {
          if (ch === '"' && line[i + 1] === '"') { cur += '"'; i++; }
          else if (ch === '"') inQ = false;
          else cur += ch;
        } else if (ch === '"') inQ = true;
        else if (ch === ',') { out.push(cur); cur = ''; }
        else cur += ch;
      }
      out.push(cur);
      return out;
    }
    var header = splitLine(lines[0]).map(function (h) { return h.trim(); });
    return lines.slice(1).map(function (line) {
      var cells = splitLine(line), obj = {};
      header.forEach(function (key, idx) {
        var k = key;
        if (k === 'fund_code') k = 'code';
        if (k === '买入日期') k = 'date';
        if (k === '基金代码') k = 'code';
        if (k === '基金名称') k = 'name';
        if (k === '金额') k = 'amount';
        if (k === '份额') k = 'shares';
        if (k === '净值') k = 'nav';
        if (k === '费率') k = 'fee_rate';
        if (k === '备注') k = 'note';
        obj[k] = cells[idx] === undefined ? '' : cells[idx].trim();
      });
      return obj;
    });
  }
'''


def render_holdings_section_html(
    models: list[Mapping[str, Any]] | None = None,
    *,
    static_mode: bool = False,
) -> str:
    model_payloads = _prepare_models(models)
    nav_catalog = load_nav_catalog()
    known_map = dict(KNOWN_FUNDS)
    data = {
        "staticMode": bool(static_mode),
        "defaultModel": DEFAULT_MODEL_ID,
        "models": model_payloads,
        "navCatalog": nav_catalog,
        "knownFunds": known_map,
        "codeBucket": CODE_BUCKET,
        "bucketHints": BUCKET_DEFAULT_FUND,
        "envVar": HOLDINGS_ENV_VAR,
        "minDeviation": DEFAULT_MIN_DEVIATION,
        "minAmount": DEFAULT_MIN_AMOUNT,
    }
    datalist = "".join(
        f'<option value="{html.escape(code)}">{html.escape(code)} {html.escape(name)}</option>'
        for code, name in KNOWN_FUNDS
    )
    model_options = "".join(
        f'<option value="{html.escape(mid)}"{" selected" if mid == DEFAULT_MODEL_ID else ""}>'
        f'{html.escape(mid)} {html.escape(str(meta.get("name", "")))}（目标档位 {html.escape(str(meta.get("target", "")))}%）</option>'
        for mid, meta in model_payloads.items()
    )
    default_storage_note = (
        "仅保存在当前浏览器 localStorage，不上传 GitHub Pages；可导出 JSON/CSV 手动发给助手。"
        if static_mode
        else f"本机私有文件：~/.local/share/fund-investment/holdings.json（可用环境变量 {HOLDINGS_ENV_VAR} 覆盖）；仅本机 127.0.0.1 读取，不上传 GitHub Pages。"
    )
    html_out = f"""
<section class="card my-holdings" id="my-holdings-section" aria-labelledby="my-holdings-title">
  <div class="section-head">
    <div>
      <div class="eyebrow">MY HOLDINGS · 本机私有</div>
      <h2 id="my-holdings-title">我的持仓：录入、评估与再平衡建议</h2>
      <p>录入真实买入记录 → 自动算成本/市值/盈亏 → 对比所选模型目标权重给出买入/卖出/不动建议。</p>
    </div>
  </div>
  <div class="holdings-privacy" role="note"><strong>隐私提示：</strong>个人持仓只保存在本机 / 当前浏览器，不会上传到 GitHub Pages 或 public 仓库。<span id="holdings-storage-note">{html.escape(default_storage_note)}</span></div>
  <div class="read-guide"><strong>怎么读：</strong>先用下方表单录入买入记录；上方 KPI 看总投入/总市值/盈亏，堆叠条=当前持仓权重；选模型后看对比条与调整金额。<span class="conclusion-tag">结论：先录入 → 再选模型 → 按建议手动执行</span></div>

  <div class="holdings-toolbar">
    <button type="button" class="btn secondary" id="holdings-copy-summary">复制持仓摘要</button>
    <button type="button" class="btn secondary" id="holdings-export-json">导出 JSON</button>
    <button type="button" class="btn secondary" id="holdings-export-csv">导出 CSV</button>
    <label class="btn secondary holdings-import-label" for="holdings-import-file">导入 JSON/CSV<input id="holdings-import-file" type="file" accept=".json,.csv,application/json,text/csv" hidden></label>
    <button type="button" class="btn secondary" id="holdings-clear-all">清空全部</button>
  </div>
  <p class="small muted" id="holdings-io-status" role="status"></p>

  <div class="stats holdings-kpis" id="holdings-kpis">
    <div class="stat"><span>总投入成本（含申购费）</span><strong id="holdings-kpi-cost">0.00</strong><span class="small muted">元</span></div>
    <div class="stat"><span>当前总市值</span><strong id="holdings-kpi-value">0.00</strong><span class="small muted">元（按最新公开净值）</span></div>
    <div class="stat"><span>浮动盈亏</span><strong id="holdings-kpi-pnl">0.00</strong><span class="small muted" id="holdings-kpi-pnl-pct">0.00%</span></div>
    <div class="stat"><span>持仓记录 / 基金数</span><strong id="holdings-kpi-count">0 / 0</strong><span class="small muted">条交易 / 只基金</span></div>
  </div>
  <div class="chart-card holdings-alloc-card">
    <div class="chart-head"><h4>当前持仓权重</h4><span id="holdings-alloc-summary">尚未录入持仓</span></div>
    <div class="holdings-alloc-bar" id="holdings-alloc-bar" role="img" aria-label="当前持仓权重堆叠条"></div>
    <div class="holdings-alloc-legend" id="holdings-alloc-legend"></div>
  </div>

  <div class="chart-card">
    <div class="chart-head"><h4 id="holding-form-title">新增买入记录</h4><span>保存后自动计算份额/成本/市值；缺失净值会提示手动填写，不编造</span></div>
    <form id="holding-form" novalidate>
      <div class="holdings-form-grid">
        <label class="guide-field" for="holding-date"><span>买入日期</span><input id="holding-date" name="date" type="date" required></label>
        <label class="guide-field span-2" for="holding-fund-input"><span>基金代码 / 名称（搜索基金池或手动输入）</span><input id="holding-fund-input" name="fund" list="holding-fund-list" placeholder="如 021550.OF / 博时红利低波100 A" autocomplete="off" required></label>
        <label class="guide-field" for="holding-amount"><span>买入金额（元，不含申购费）</span><input id="holding-amount" name="amount" type="number" min="0" step="100" inputmode="decimal" placeholder="与份额+净值二选一"></label>
        <label class="guide-field" for="holding-shares"><span>份额（可选）</span><input id="holding-shares" name="shares" type="number" min="0" step="0.01" inputmode="decimal" placeholder="填写份额可直接使用"></label>
        <label class="guide-field" for="holding-nav"><span>成交净值（可选；留空用最新公开净值）</span><input id="holding-nav" name="nav" type="number" min="0" step="0.0001" inputmode="decimal" placeholder="缺失请手动填写"></label>
        <label class="guide-field" for="holding-fee-rate"><span>申购费率（%，可选，默认 0）</span><input id="holding-fee-rate" name="fee_rate" type="number" min="0" max="100" step="0.01" value="0" inputmode="decimal"></label>
        <label class="guide-field span-2" for="holding-note"><span>备注（可选）</span><input id="holding-note" name="note" type="text" maxlength="120" placeholder="如：定投第 1 期 / 券商账户"></label>
      </div>
      <datalist id="holding-fund-list">{datalist}</datalist>
      <p class="small muted" id="holding-nav-hint">选择基金后显示最新公开净值与日期；若缺失会提示手动填写净值/份额。</p>
      <div class="holdings-form-actions">
        <button type="submit" class="btn" id="holding-save-btn">保存买入记录</button>
        <button type="button" class="btn secondary" id="holding-reset-btn">清空表单</button>
        <span class="small muted" id="holding-form-status" role="status"></span>
      </div>
    </form>
  </div>

  <div class="chart-card">
    <div class="chart-head"><h4>买入记录列表</h4><span id="holdings-records-count">共 0 条</span></div>
    <div class="table-wrap">
      <table class="holdings-records-table">
        <thead><tr><th>日期</th><th>基金</th><th class="num">金额 / 份额</th><th class="num">净值（日期）</th><th class="num">费率 / 费用</th><th class="num">成本（含费）</th><th>备注</th><th>操作</th></tr></thead>
        <tbody id="holdings-records-body"><tr><td colspan="8" class="empty-cell">暂无买入记录；保存第一条记录开始评估。</td></tr></tbody>
      </table>
    </div>
  </div>

  <div class="chart-card holdings-eval-card" id="holdings-eval">
    <div class="read-guide"><strong>怎么读：</strong>左条=当前权重，右条=目标权重；偏离柱向右=超配应卖、向左=低配应买；偏离 &lt;1% 或金额 &lt;100 元 → 不动。<span class="conclusion-tag">结论：先补低配、再减超配；系统不会自动交易</span></div>
    <div class="chart-head"><h4>评估与再平衡建议</h4><span>按所选模型有效目标权重与当前估值条件规则计算</span></div>
    <div class="holdings-eval-toolbar">
      <label class="guide-field" for="holdings-model"><span>对比模型</span><select id="holdings-model">{model_options}</select></label>
      <label class="guide-field" for="holdings-added-cash"><span>追加资金（元，可选）</span><input id="holdings-added-cash" type="number" min="0" step="1000" value="0" inputmode="decimal"></label>
      <div class="holdings-threshold-note small muted">最小调整阈值：偏离 &lt; 1% 或金额 &lt; 100 元 → 不动；默认不再投入新增资金（仅现有持仓内再平衡）</div>
    </div>
    <p class="small muted" id="holdings-conditions"></p>
    <div class="holdings-compare-list" id="holdings-compare-list"></div>
    <div class="holdings-dev-chart" id="holdings-deviation-chart" role="img" aria-label="当前持仓相对目标权重偏离柱状图"></div>
    <p class="small muted" id="holdings-warnings"></p>
    <div class="table-wrap">
      <table class="holdings-suggestion-table">
        <thead><tr><th>资产桶</th><th class="num">当前市值</th><th class="num">目标权重</th><th class="num">当前权重</th><th class="num">偏离（百分点）</th><th>操作建议</th><th class="num">调整金额（元）</th><th>说明 / 默认标的</th></tr></thead>
        <tbody id="holdings-suggestion-body"><tr><td colspan="8" class="empty-cell">录入持仓后显示买入 / 卖出 / 不动建议。</td></tr></tbody>
      </table>
    </div>
    <div class="chart-head" style="margin-top:12px"><h4>持仓明细（每只基金）</h4><span>同桶多只基金合并为资产桶给出建议，明细保留每只基金</span></div>
    <div class="table-wrap">
      <table class="holdings-position-table">
        <thead><tr><th>代码</th><th>名称</th><th class="num">份额</th><th class="num">成本</th><th class="num">最新净值（日期）</th><th class="num">市值</th><th class="num">浮动盈亏</th><th class="num">占比</th></tr></thead>
        <tbody id="holdings-position-body"><tr><td colspan="8" class="empty-cell">暂无持仓明细。</td></tr></tbody>
      </table>
    </div>
    <details class="more-details"><summary>查看费用、税、场外申赎与风险提示</summary>
      <div class="note">
        <strong>风险与执行提示：</strong>以上仅为按目标权重与当前估值条件规则的算术建议，不构成投资建议；需用户确认后自行下单，当前系统不会自动交易、不接入券商。
        费用/税：场内佣金、印花税/过户费（如适用）、买卖价差与冲击成本需按券商实际确认；场外基金申赎确认与到账时间：021550.OF 申购 T+1 确认、赎回 T+1 确认，赎回到账通常 T+1~T+3 或更长（以销售机构为准），管理+托管费 0.20%，赎回费 &lt;7 天 1.50%、≥7 天 0.00%（真实来源；以基金合同为准）。
        QDII 可能溢价/限购/汇率风险；10a/10c 黄金 518880 仅 5% 小仓位卫星；红利当前整体高估，分批/定投不追高；科创50 未触发时 5% 转入货币。
        个人持仓只保存在本机私有文件或当前浏览器 localStorage，不上传 GitHub Pages；请自行备份导出 JSON/CSV。
      </div>
    </details>
  </div>
</section>
"""
    return _assemble_holdings_html(html_out, data, datalist, model_options, default_storage_note)


def _assemble_holdings_html(
    static_html: str,
    data: dict[str, Any],
    datalist: str,
    model_options: str,
    default_storage_note: str,
) -> str:
    """组装静态 HTML + 内联数据/逻辑/交互脚本（逻辑与交互分别可被 node --check 校验）。"""
    script = """
<script>
window.__HOLDINGS_DATA__ = __HOLDINGS_JSON__;
(function () {
  'use strict';
  var DATA = window.__HOLDINGS_DATA__ || {};
  var STATIC_MODE = !!(window.__STATIC_MODE__ || DATA.staticMode);
  var LS_KEY = 'fund-investment-holdings-v1';
  var MODEL_KEY = 'fund-investment-holdings-model';
  var state = { transactions: [], editingId: null, usingApi: false, storagePath: '' };
__HOLDINGS_LOGIC__
  function esc(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }
  function byId(id) { return document.getElementById(id); }
  function fmtMoney(value) { return guideMoney2Fallback(value); }
  function guideMoney2Fallback(value) {
    var n = Number(value) || 0;
    var neg = n < 0;
    n = Math.abs(n);
    var parts = n.toFixed(2).split('.');
    parts[0] = parts[0].replace(/\\B(?=(\\d{3})+(?!\\d))/g, ',');
    return (neg ? '-' : '') + parts[0] + '.' + parts[1];
  }
  function fmtPct(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return '-';
    return (Number(value) * 100).toFixed(digits === undefined ? 2 : digits) + '%';
  }
  function setStatus(id, message, isError) {
    var el = byId(id);
    if (!el) return;
    el.textContent = message || '';
    el.className = 'small ' + (isError ? 'neg' : 'muted');
  }
  function todayIso() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }
  function currentModelId() {
    var sel = byId('holdings-model');
    var mid = sel && sel.value ? sel.value : (localStorage.getItem(MODEL_KEY) || DATA.defaultModel || '10a');
    if (!DATA.models || !DATA.models[mid]) mid = DATA.defaultModel || '10a';
    return mid;
  }
  function addedCash() {
    var el = byId('holdings-added-cash');
    return Math.max(0, Number(el && el.value) || 0);
  }
  function loadLocalTransactions() {
    try {
      var raw = localStorage.getItem(LS_KEY);
      if (!raw) return [];
      var parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) return parsed;
      if (parsed && Array.isArray(parsed.transactions)) return parsed.transactions;
      return [];
    } catch (e) { return []; }
  }
  function saveLocalTransactions() {
    try { localStorage.setItem(LS_KEY, JSON.stringify({ schema_version: 1, transactions: state.transactions })); } catch (e) { /* 忽略容量/隐私模式 */ }
  }
  function persistTransactions() {
    if (STATIC_MODE || !state.usingApi) {
      saveLocalTransactions();
      return Promise.resolve(true);
    }
    return fetch('/api/holdings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ transactions: state.transactions })
    }).then(function (resp) {
      return resp.json().catch(function () { return {}; }).then(function (body) {
        if (!resp.ok) throw new Error(body && body.error ? body.error : ('HTTP ' + resp.status));
        if (body && Array.isArray(body.transactions)) state.transactions = body.transactions;
        saveLocalTransactions();
        return true;
      });
    }).catch(function (err) {
      saveLocalTransactions();
      setStatus('holdings-io-status', '本机私有文件保存失败（已暂存浏览器 localStorage）：' + (err && err.message ? err.message : err), true);
      return false;
    });
  }
  function evaluateNow() {
    var mid = currentModelId();
    return hEvaluate(state.transactions, mid, DATA.models, DATA.navCatalog, addedCash(), DATA.minDeviation, DATA.minAmount);
  }
  function palette(idx) {
    var colors = ['#0d6e68', '#1c5fa8', '#b45309', '#be185d', '#7c3aed', '#64748b', '#117a4b', '#c0382b', '#0e7490', '#a16207'];
    return colors[idx % colors.length];
  }
  function renderSummary(ev) {
    var s = ev.summary;
    var costEl = byId('holdings-kpi-cost'), valEl = byId('holdings-kpi-value'), pnlEl = byId('holdings-kpi-pnl'), pctEl = byId('holdings-kpi-pnl-pct'), cntEl = byId('holdings-kpi-count');
    if (costEl) costEl.textContent = fmtMoney(s.total_cost);
    if (valEl) valEl.textContent = fmtMoney(s.total_market_value);
    if (pnlEl) {
      pnlEl.textContent = (s.total_pnl > 0 ? '+' : '') + fmtMoney(s.total_pnl);
      pnlEl.className = s.total_pnl > 0 ? 'pos' : (s.total_pnl < 0 ? 'neg' : '');
    }
    if (pctEl) pctEl.textContent = s.total_pnl_pct === null ? '-' : ((s.total_pnl_pct > 0 ? '+' : '') + s.total_pnl_pct.toFixed(2) + '%');
    if (cntEl) cntEl.textContent = s.tx_count + ' / ' + s.position_count;
    var bar = byId('holdings-alloc-bar'), legend = byId('holdings-alloc-legend'), summary = byId('holdings-alloc-summary');
    if (bar) bar.innerHTML = '';
    if (legend) legend.innerHTML = '';
    if (summary) summary.textContent = s.total_market_value > 0 ? ('当前市值 ' + fmtMoney(s.total_market_value) + ' 元 · ' + ev.positions.length + ' 只基金') : '尚未录入持仓';
    var maxIndex = 0;
    ev.positions.forEach(function (p, idx) {
      if (!bar) return;
      var weight = Math.max(0, Math.min(1, p.current_weight || 0));
      var seg = document.createElement('span');
      seg.className = 'holdings-alloc-seg';
      seg.style.width = (weight * 100).toFixed(2) + '%';
      seg.style.background = palette(idx);
      seg.title = p.code + ' ' + p.name + ' ' + fmtPct(weight, 1);
      bar.appendChild(seg);
      if (legend) {
        legend.innerHTML += '<span><i class="legend-swatch" style="background:' + palette(idx) + '"></i>' + esc(p.code) + ' ' + esc(p.name) + ' ' + fmtPct(weight, 1) + '</span>';
      }
    });
  }
  function renderRecords() {
    var body = byId('holdings-records-body');
    var count = byId('holdings-records-count');
    if (count) count.textContent = '共 ' + state.transactions.length + ' 条';
    if (!body) return;
    if (!state.transactions.length) {
      body.innerHTML = '<tr><td colspan="8" class="empty-cell">暂无买入记录；保存第一条记录开始评估。</td></tr>';
      return;
    }
    body.innerHTML = state.transactions.map(function (tx) {
      var sharesText = tx.shares === null || tx.shares === undefined ? '-' : Number(tx.shares).toFixed(4);
      var navText = tx.nav === null || tx.nav === undefined ? '缺失' : Number(tx.nav).toFixed(4) + (tx.nav_date ? '（' + esc(tx.nav_date) + '）' : '');
      return '<tr data-tx-id="' + esc(tx.id) + '">' +
        '<td>' + esc(tx.date) + '</td>' +
        '<td><strong>' + esc(tx.name) + '</strong><div class="small muted">' + esc(tx.code) + '</div></td>' +
        '<td class="num">' + fmtMoney(tx.amount) + '<div class="small muted">' + sharesText + ' 份</div></td>' +
        '<td class="num">' + navText + '</td>' +
        '<td class="num">' + Number(tx.fee_rate || 0).toFixed(2) + '%<div class="small muted">' + fmtMoney(tx.fee) + ' 元</div></td>' +
        '<td class="num">' + fmtMoney(tx.cost) + '</td>' +
        '<td class="small muted">' + esc(tx.note || '-') + '</td>' +
        '<td><button type="button" class="chip" data-holding-edit="' + esc(tx.id) + '">编辑</button> <button type="button" class="chip" data-holding-delete="' + esc(tx.id) + '">删除</button></td>' +
        '</tr>';
    }).join('');
    Array.prototype.forEach.call(body.querySelectorAll('[data-holding-edit]'), function (btn) {
      btn.addEventListener('click', function () { startEdit(btn.getAttribute('data-holding-edit')); });
    });
    Array.prototype.forEach.call(body.querySelectorAll('[data-holding-delete]'), function (btn) {
      btn.addEventListener('click', function () { deleteTransaction(btn.getAttribute('data-holding-delete')); });
    });
  }
  function renderEvaluation(ev) {
    var conditionsEl = byId('holdings-conditions');
    if (conditionsEl) {
      conditionsEl.textContent = ev.model ? ('模型：' + ev.model.id + ' ' + ev.model.name + '（目标档位 ' + ev.model.target + '%，命名/非承诺）' + (ev.conditions && ev.conditions.length ? ' · 条件卫星：' + ev.conditions.join('；') : ' · 本模型无条件卫星')) : '';
    }
    var compare = byId('holdings-compare-list');
    var devChart = byId('holdings-deviation-chart');
    var sugBody = byId('holdings-suggestion-body');
    var posBody = byId('holdings-position-body');
    var warnEl = byId('holdings-warnings');
    if (compare) compare.innerHTML = '';
    if (devChart) devChart.innerHTML = '';
    if (compare && ev.buckets.length) {
      ev.buckets.forEach(function (b, idx) {
        if (Math.abs(b.current_weight) < 1e-9 && Math.abs(b.target_weight) < 1e-9) return;
        var cw = Math.max(0, Math.min(1, b.current_weight || 0));
        var tw = Math.max(0, Math.min(1, b.target_weight || 0));
        compare.innerHTML += '<div class="holdings-compare-row"><strong>' + esc(b.bucket) + '</strong>' +
          '<div class="holdings-compare-bars">' +
          '<div class="holdings-bar current" title="当前 ' + fmtPct(cw, 1) + '"><i style="width:' + (cw * 100).toFixed(1) + '%;background:' + palette(idx) + '"></i></div>' +
          '<div class="holdings-bar target" title="目标 ' + fmtPct(tw, 1) + '"><i style="width:' + (tw * 100).toFixed(1) + '%"></i></div>' +
          '</div></div>';
      });
    }
    if (devChart && ev.buckets.length) {
      ev.buckets.forEach(function (b) {
        if (b.action === 'hold' && Math.abs(b.deviation) < 1e-6) return;
        var pct = Math.max(-100, Math.min(100, Math.abs(b.deviation) * 100));
        var cls = b.action === 'buy' ? 'buy' : (b.action === 'sell' ? 'sell' : '');
        devChart.innerHTML += '<div class="holdings-dev-row"><span>' + esc(b.bucket) + '</span>' +
          '<div class="holdings-dev-track"><span class="holdings-dev-zero"></span>' +
          (cls ? '<span class="holdings-dev-fill ' + cls + '" style="width:' + (pct / 2).toFixed(1) + '%"></span>' : '') +
          '</div><strong>' + (b.deviation >= 0 ? '+' : '') + b.deviation_pct_points.toFixed(1) + 'pp</strong>' +
          '<span class="action-tag action-' + esc(b.action) + '">' + esc(b.action_label) + (b.action === 'hold' ? '' : ' ' + fmtMoney(Math.abs(b.diff))) + '</span></div>';
      });
    }
    if (sugBody) {
      if (!ev.buckets.length) {
        sugBody.innerHTML = '<tr><td colspan="8" class="empty-cell">录入持仓后显示买入 / 卖出 / 不动建议。</td></tr>';
      } else {
        sugBody.innerHTML = ev.buckets.map(function (b) {
          return '<tr>' +
            '<td><strong>' + esc(b.bucket) + '</strong></td>' +
            '<td class="num">' + fmtMoney(b.current_value) + '</td>' +
            '<td class="num">' + fmtPct(b.target_weight, 1) + '</td>' +
            '<td class="num">' + fmtPct(b.current_weight, 1) + '</td>' +
            '<td class="num">' + (b.deviation_pct_points >= 0 ? '+' : '') + b.deviation_pct_points.toFixed(2) + 'pp</td>' +
            '<td><span class="action-tag action-' + esc(b.action) + '">' + esc(b.action_label) + '</span></td>' +
            '<td class="num">' + (b.action === 'hold' ? '0.00' : fmtMoney(Math.abs(b.diff))) + '</td>' +
            '<td class="small muted">' + esc(b.reason) + '<div>' + esc((DATA.bucketHints && DATA.bucketHints[b.bucket]) || '') + '</div></td>' +
            '</tr>';
        }).join('');
      }
    }
    if (posBody) {
      if (!ev.positions.length) {
        posBody.innerHTML = '<tr><td colspan="8" class="empty-cell">暂无持仓明细。</td></tr>';
      } else {
        posBody.innerHTML = ev.positions.map(function (p) {
          var pnlText = p.pnl === null ? '-' : ((p.pnl > 0 ? '+' : '') + fmtMoney(p.pnl) + (p.pnl_pct !== null ? '（' + (p.pnl_pct > 0 ? '+' : '') + p.pnl_pct.toFixed(2) + '%）' : ''));
          return '<tr>' +
            '<td><code>' + esc(p.code) + '</code></td><td>' + esc(p.name) + '<div class="small muted">' + esc(p.bucket) + '</div></td>' +
            '<td class="num">' + Number(p.shares || 0).toFixed(4) + '</td>' +
            '<td class="num">' + fmtMoney(p.cost) + '</td>' +
            '<td class="num">' + (p.latest_nav === null ? '缺失' : Number(p.latest_nav).toFixed(4)) + '<div class="small muted">' + esc(p.nav_date || '') + '</div></td>' +
            '<td class="num">' + (p.market_value === null ? '-' : fmtMoney(p.market_value)) + '</td>' +
            '<td class="num ' + (p.pnl > 0 ? 'pos' : (p.pnl < 0 ? 'neg' : '')) + '">' + pnlText + '</td>' +
            '<td class="num">' + fmtPct(p.current_weight, 1) + '</td></tr>';
        }).join('');
      }
    }
    if (warnEl) warnEl.textContent = ev.warnings && ev.warnings.length ? ('提示：' + ev.warnings.join('；')) : '';
  }
  function renderAll() {
    var ev = evaluateNow();
    renderSummary(ev);
    renderRecords();
    renderEvaluation(ev);
    return ev;
  }
  function resetForm() {
    var form = byId('holding-form');
    if (form) form.reset();
    var dateEl = byId('holding-date');
    if (dateEl) dateEl.value = todayIso();
    var feeEl = byId('holding-fee-rate');
    if (feeEl) feeEl.value = '0';
    state.editingId = null;
    var title = byId('holding-form-title');
    if (title) title.textContent = '新增买入记录';
    var saveBtn = byId('holding-save-btn');
    if (saveBtn) saveBtn.textContent = '保存买入记录';
    updateNavHint();
  }
  function resolveCodeFromInput(value) {
    var text = String(value || '').trim();
    if (!text) return '';
    if (DATA.knownFunds && DATA.knownFunds[text]) return text;
    var keys = Object.keys(DATA.knownFunds || {});
    for (var i = 0; i < keys.length; i++) {
      var c = keys[i], n = String(DATA.knownFunds[c] || '');
      if (text.toLowerCase() === c.toLowerCase() || text === n || text.toLowerCase() === n.toLowerCase()) return c;
    }
    return text;
  }
  function updateNavHint() {
    var input = byId('holding-fund-input');
    var hint = byId('holding-nav-hint');
    if (!input || !hint) return;
    var code = resolveCodeFromInput(input.value);
    var entry = code && DATA.navCatalog ? DATA.navCatalog[code] : null;
    if (entry && Number(entry.nav) > 0) {
      hint.textContent = '最新公开净值：' + code + ' ' + Number(entry.nav).toFixed(4) + '（' + (entry.date || '-') + '，来源：' + (entry.source || '本地最新净值') + '）；成交净值留空将使用该净值，可手动覆盖。';
    } else if (code) {
      hint.textContent = '未找到 ' + code + ' 的公开最新净值：请手动填写成交净值与份额（不编造净值）。';
    } else {
      hint.textContent = '选择基金后显示最新公开净值与日期；若缺失会提示手动填写净值/份额。';
    }
  }
  function readFormRaw() {
    var date = (byId('holding-date') || {}).value || todayIso();
    var fundText = (byId('holding-fund-input') || {}).value || '';
    var code = resolveCodeFromInput(fundText);
    var name = (DATA.knownFunds && DATA.knownFunds[code]) || fundText;
    var amountStr = (byId('holding-amount') || {}).value;
    var sharesStr = (byId('holding-shares') || {}).value;
    var navStr = (byId('holding-nav') || {}).value;
    var feeStr = (byId('holding-fee-rate') || {}).value;
    return {
      id: state.editingId || '',
      date: date, code: code, name: name,
      amount: amountStr === '' ? null : Number(amountStr),
      shares: sharesStr === '' ? null : Number(sharesStr),
      nav: navStr === '' ? null : Number(navStr),
      fee_rate: feeStr === '' ? 0 : Number(feeStr),
      note: (byId('holding-note') || {}).value || ''
    };
  }
  function saveRecord(evt) {
    if (evt) evt.preventDefault();
    var raw;
    try { raw = readFormRaw(); } catch (e) { setStatus('holding-form-status', e.message || String(e), true); return; }
    if (!raw.code) { setStatus('holding-form-status', '请填写基金代码或名称', true); return; }
    var tx;
    try { tx = hNormalize(raw, DATA.navCatalog); } catch (e) { setStatus('holding-form-status', e.message || String(e), true); return; }
    if (tx.nav === null || !(tx.nav > 0)) { setStatus('holding-form-status', '缺少该基金最新净值：请手动填写成交净值与份额（不编造净值）', true); return; }
    if (tx.shares === null || !(tx.shares > 0)) { setStatus('holding-form-status', '缺少份额：请输入买入金额（配合净值）或直接填写份额', true); return; }
    if (state.editingId) {
      var replaced = false;
      state.transactions = state.transactions.map(function (item) {
        if (item.id === state.editingId) { replaced = true; return tx; }
        return item;
      });
      if (!replaced) state.transactions.push(tx);
    } else {
      state.transactions.push(tx);
    }
    persistTransactions().then(function () {
      setStatus('holding-form-status', state.editingId ? '已保存修改' : '已保存买入记录', false);
      resetForm();
      renderAll();
    });
  }
  function startEdit(id) {
    var tx = state.transactions.filter(function (t) { return t.id === id; })[0];
    if (!tx) return;
    state.editingId = id;
    var set = function (elId, value) { var el = byId(elId); if (el) el.value = value === null || value === undefined ? '' : String(value); };
    set('holding-date', tx.date);
    set('holding-fund-input', tx.code);
    set('holding-amount', tx.amount);
    set('holding-shares', tx.shares);
    set('holding-nav', tx.nav);
    set('holding-fee-rate', tx.fee_rate);
    set('holding-note', tx.note || '');
    var title = byId('holding-form-title'); if (title) title.textContent = '编辑买入记录';
    var btn = byId('holding-save-btn'); if (btn) btn.textContent = '保存修改';
    updateNavHint();
    var form = byId('holding-form');
    if (form && form.scrollIntoView) form.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  function deleteTransaction(id) {
    state.transactions = state.transactions.filter(function (t) { return t.id !== id; });
    if (state.editingId === id) resetForm();
    persistTransactions().then(function () { renderAll(); setStatus('holdings-io-status', '已删除该条记录', false); });
  }
  function downloadFile(filename, content, mime) {
    try {
      var blob = new Blob([content], { type: mime || 'text/plain;charset=utf-8' });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url; a.download = filename;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    } catch (e) { setStatus('holdings-io-status', '导出失败：' + (e && e.message ? e.message : e), true); }
  }
  function exportJSON() {
    var payload = { schema_version: 1, exported_at: new Date().toISOString(), transactions: state.transactions };
    downloadFile('fund-holdings-' + todayIso() + '.json', JSON.stringify(payload, null, 2), 'application/json;charset=utf-8');
    setStatus('holdings-io-status', '已导出 JSON（' + state.transactions.length + ' 条）', false);
  }
  function exportCSV() {
    downloadFile('fund-holdings-' + todayIso() + '.csv', hToCSV(state.transactions), 'text/csv;charset=utf-8');
    setStatus('holdings-io-status', '已导出 CSV（' + state.transactions.length + ' 条）', false);
  }
  function importText(text, filename) {
    var lower = String(filename || '').toLowerCase();
    var rawList;
    var trimmed = String(text || '').trim();
    if (lower.endsWith('.json') || trimmed.charAt(0) === '{' || trimmed.charAt(0) === '[') {
      var parsed = JSON.parse(trimmed);
      rawList = Array.isArray(parsed) ? parsed : (parsed && Array.isArray(parsed.transactions) ? parsed.transactions : null);
    } else {
      rawList = hParseCSV(trimmed);
    }
    if (!Array.isArray(rawList)) throw new Error('导入文件格式无法识别（需要 JSON 交易数组或 CSV）');
    var normalized = rawList.map(function (raw) { return hNormalize(raw, DATA.navCatalog); });
    state.transactions = normalized;
    persistTransactions().then(function () { renderAll(); setStatus('holdings-io-status', '已导入 ' + normalized.length + ' 条记录（已替换当前列表）', false); });
  }
  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () { return false; });
    return Promise.resolve(false);
  }
  function copySummary() {
    var ev = evaluateNow();
    var lines = ['我的持仓摘要（仅本机/浏览器保存，非投资建议）', '——'];
    lines.push('总投入成本：' + fmtMoney(ev.summary.total_cost) + ' 元；当前总市值：' + fmtMoney(ev.summary.total_market_value) + ' 元；浮动盈亏：' + (ev.summary.total_pnl >= 0 ? '+' : '') + fmtMoney(ev.summary.total_pnl) + ' 元');
    ev.positions.forEach(function (p) { lines.push('- ' + p.code + ' ' + p.name + '：' + Number(p.shares || 0).toFixed(4) + ' 份，成本 ' + fmtMoney(p.cost) + '，市值 ' + (p.market_value === null ? '缺失' : fmtMoney(p.market_value))); });
    if (ev.model) lines.push('对比模型：' + ev.model.id + ' ' + ev.model.name + (ev.conditions && ev.conditions.length ? '；条件：' + ev.conditions.join('；') : ''));
    ev.buckets.forEach(function (b) { lines.push('- ' + b.bucket + '：当前 ' + fmtPct(b.current_weight, 1) + ' / 目标 ' + fmtPct(b.target_weight, 1) + ' → ' + b.action_label + (b.action === 'hold' ? '' : ' ' + fmtMoney(Math.abs(b.diff)) + ' 元')); });
    lines.push('仅为按模型目标权重的算术建议，不构成投资建议；系统不会自动交易。');
    copyText(lines.join('\\n')).then(function (ok) { setStatus('holdings-io-status', ok ? '已复制持仓摘要，可粘贴给助手' : '复制受限，请手动导出 JSON/CSV', !ok); });
  }
  function initHoldings() {
    resetForm();
    var modelSel = byId('holdings-model');
    if (modelSel) {
      var savedModel = null;
      try { savedModel = localStorage.getItem(MODEL_KEY); } catch (e) { /* ignore */ }
      if (savedModel && DATA.models && DATA.models[savedModel]) modelSel.value = savedModel;
      else if (DATA.defaultModel && DATA.models && DATA.models[DATA.defaultModel]) modelSel.value = DATA.defaultModel;
      modelSel.addEventListener('change', function () {
        try { localStorage.setItem(MODEL_KEY, modelSel.value); } catch (e) { /* ignore */ }
        renderAll();
      });
    }
    var form = byId('holding-form');
    if (form) form.addEventListener('submit', saveRecord);
    var resetBtn = byId('holding-reset-btn');
    if (resetBtn) resetBtn.addEventListener('click', function () { resetForm(); setStatus('holding-form-status', '', false); });
    var fundInput = byId('holding-fund-input');
    if (fundInput) {
      fundInput.addEventListener('input', updateNavHint);
      fundInput.addEventListener('change', updateNavHint);
    }
    var addedEl = byId('holdings-added-cash');
    if (addedEl) addedEl.addEventListener('input', renderAll);
    var exportJsonBtn = byId('holdings-export-json');
    if (exportJsonBtn) exportJsonBtn.addEventListener('click', exportJSON);
    var exportCsvBtn = byId('holdings-export-csv');
    if (exportCsvBtn) exportCsvBtn.addEventListener('click', exportCSV);
    var importInput = byId('holdings-import-file');
    if (importInput) importInput.addEventListener('change', function () {
      var file = importInput.files && importInput.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        try { importText(String(reader.result || ''), file.name); }
        catch (e) { setStatus('holdings-io-status', '导入失败：' + (e && e.message ? e.message : e), true); }
        importInput.value = '';
      };
      reader.onerror = function () { setStatus('holdings-io-status', '导入失败：无法读取文件', true); };
      reader.readAsText(file);
    });
    var clearBtn = byId('holdings-clear-all');
    if (clearBtn) clearBtn.addEventListener('click', function () {
      if (!state.transactions.length) { setStatus('holdings-io-status', '当前没有记录可清空', false); return; }
      if (window.confirm && !window.confirm('确认清空全部持仓记录？建议先导出备份。')) return;
      state.transactions = [];
      persistTransactions().then(function () { resetForm(); renderAll(); setStatus('holdings-io-status', '已清空全部持仓记录', false); });
    });
    var copyBtn = byId('holdings-copy-summary');
    if (copyBtn) copyBtn.addEventListener('click', copySummary);
    // 初始存储：本地 API 优先，静态页/localStorage 降级
    if (STATIC_MODE) {
      state.usingApi = false;
      state.transactions = loadLocalTransactions();
      var noteEl = byId('holdings-storage-note');
      if (noteEl) noteEl.textContent = '仅保存在当前浏览器 localStorage，不上传 GitHub Pages；可导出 JSON/CSV 手动发给助手。';
      renderAll();
      return;
    }
    fetch('/api/holdings', { headers: { 'Accept': 'application/json' } })
      .then(function (resp) { return resp.json().catch(function () { return {}; }).then(function (body) { if (!resp.ok) throw new Error(body && body.error ? body.error : ('HTTP ' + resp.status)); return body; }); })
      .then(function (body) {
        state.usingApi = true;
        state.transactions = Array.isArray(body.transactions) ? body.transactions : [];
        state.storagePath = (body.storage && body.storage.path) || '';
        var noteEl = byId('holdings-storage-note');
        if (noteEl && state.storagePath) noteEl.textContent = '本机私有文件：' + state.storagePath + '（仅本机 127.0.0.1 可读写，不上传 GitHub Pages）。';
        saveLocalTransactions();
        renderAll();
      })
      .catch(function (err) {
        state.usingApi = false;
        state.transactions = loadLocalTransactions();
        var noteEl = byId('holdings-storage-note');
        if (noteEl) noteEl.textContent = '本机 /api/holdings 暂不可用（' + (err && err.message ? err.message : err) + '）；已降级仅保存在当前浏览器 localStorage，不上传。';
        setStatus('holdings-io-status', '本机接口不可用，已使用浏览器 localStorage 降级模式', true);
        renderAll();
      });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initHoldings);
  else initHoldings();
})();
</script>
"""
    script = script.replace("__HOLDINGS_JSON__", _safe_json(data))
    script = script.replace("__HOLDINGS_LOGIC__", HOLDINGS_LOGIC_JS)
    return static_html + script


__all__ = ["render_holdings_section_html", "HOLDINGS_LOGIC_JS"]
