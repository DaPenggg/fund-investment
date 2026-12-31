#!/usr/bin/env python3
"""Fetch real index-fund data from Eastmoney (天天基金) for fund-investment project.

Outputs (in same dir):
  data/fund_universe_nav.csv   date,fund_code,nav  (真实复权净值 from Data_ACWorthTrend, 2022-01-01..2026-12-31)
  data/fund_metadata.csv      真实指数基金元数据（天天基金/东方财富）
  data/fetch_report.json      summary / diagnostics
"""
import argparse, csv, datetime as dt, json, math, os, re, statistics, time, urllib.request, concurrent.futures

HDR = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64)', 'Referer': 'https://fund.eastmoney.com/'}
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
START = dt.date(2022, 1, 1)
END = dt.date(2026, 12, 31)
FILTER_TRADING_DAYS = True

# code: (category, sub_type, benchmark_index_name, benchmark_secid)
FUNDS = {
    # 用户偏好范围：A股仅红利 + 低估时条件创业板/科创50；美股纳指100/标普500；债券/货币；黄金 518880 仅作 10a/10c 5% 避险卫星；不配A股宽基
    '159915': ('创业板指数', '创业板指', '创业板指数(价格)', '0.399006'),
    '510880': ('红利指数', '上证红利', '上证红利指数', '1.000015'),
    '512890': ('红利指数', '红利低波', '中证红利低波动指数', '2.H30269'),
    '515080': ('红利指数', '中证红利', '中证红利指数', '1.000922'),
    '588000': ('科创板指数', '科创50', '上证科创板50成份指数', '1.000688'),
    '588080': ('科创板指数', '科创50', '上证科创板50成份指数', '1.000688'),
    '588090': ('科创板指数', '科创50', '上证科创板50成份指数', '1.000688'),
    '513100': ('海外指数', '纳斯达克100', '纳斯达克100指数', '100.NDX'),
    '513300': ('海外指数', '纳斯达克100', '纳斯达克100指数', '100.NDX'),
    '159941': ('海外指数', '纳斯达克100', '纳斯达克100指数', '100.NDX'),
    '513500': ('海外指数', '标普500', '标准普尔500指数', '100.SPX'),
    '511010': ('债券指数', '国债', '上证5年期国债指数', None),
    '511260': ('债券指数', '十年国债', '上证10年期国债指数', None),
    '511360': ('债券指数', '短融', '中证短融指数', None),
    '511220': ('债券指数', '城投债', '上证城投债指数', None),
    '511880': ('货币指数', '货币ETF', '该基金无跟踪标的', None),
    '511990': ('货币指数', '货币ETF', '该基金无跟踪标的', None),
    '511660': ('货币指数', '货币ETF', '该基金无跟踪标的', None),
    '518880': ('黄金指数', '黄金', '黄金9999', '118.AU9999'),
}


def fetch(url, timeout=25, encoding=None):
    req = urllib.request.Request(url, headers=HDR)
    for attempt in range(3):
        try:
            raw = urllib.request.urlopen(req, timeout=timeout).read()
            return raw.decode(encoding or 'utf-8', errors='ignore')
        except Exception:
            time.sleep(1.0 + attempt)
    raise RuntimeError('fetch failed: ' + url[:100])


def parse_pingzhong(code):
    txt = fetch(f'https://fund.eastmoney.com/pingzhongdata/{code}.js?v=20270101', encoding='utf-8-sig')
    def var_json(name):
        i = txt.find('var ' + name + ' =')
        if i < 0:
            return None
        start = txt.find('=', i) + 1
        end = txt.find(';', start)
        raw = txt[start:end].strip()
        try:
            return json.loads(raw)
        except Exception:
            return None
    name_m = re.search(r'var fS_name\s*=\s*"(.*?)"', txt)
    name = name_m.group(1) if name_m else ''
    ac = var_json('Data_ACWorthTrend') or []
    nw = var_json('Data_netWorthTrend') or []
    scale = var_json('Data_fluctuationScale') or {}
    holders = var_json('Data_holderStructure') or {}
    managers = var_json('Data_currentFundManager') or []
    perf = var_json('Data_performanceEvaluation') or {}
    million = var_json('Data_millionCopiesIncome') or []
    fund_rate = re.search(r'var fund_Rate\s*=\s*"(.*?)"', txt)
    return {
        'name': name,
        'ac': ac,
        'nw': nw,
        'scale': scale,
        'holders': holders,
        'managers': managers,
        'perf': perf,
        'million': million,
        'fund_rate': fund_rate.group(1) if fund_rate else '',
    }


def parse_f10(code):
    html = fetch(f'https://fundf10.eastmoney.com/jbgk_{code}.html')
    raw = re.sub(r'<script.*?</script>', '', html, flags=re.S)
    raw = re.sub(r'<style.*?</style>', '', raw, flags=re.S)
    tds = re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', raw, re.S)
    def clean(x):
        x = re.sub(r'<[^>]+>', '', x)
        x = x.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
        return re.sub(r'\s+', ' ', x).strip()
    cells = [clean(x) for x in tds]
    kv = {}
    for i, c in enumerate(cells[:-1]):
        if c and len(c) <= 24 and c not in kv:
            kv[c] = cells[i + 1]
    def get(k):
        return kv.get(k, '')
    # 成立日期 from "2012年05月04日 / 329.686亿份" or separate cell
    incep_raw = get('成立日期/规模') or get('成立日期')
    m = re.search(r'(\d{4})年(\d{2})月(\d{2})日', incep_raw)
    inception = f'{m.group(1)}-{m.group(2)}-{m.group(3)}' if m else ''
    def fee(label):
        v = get(label)
        m = re.search(r'([0-9.]+)\s*%', v)
        return float(m.group(1)) if m else 0.0
    mgmt = fee('管理费率')
    cust = fee('托管费率')
    sales = fee('销售服务费率')
    tracking = get('跟踪标的')
    company = get('基金管理人')
    manager = get('基金经理人')
    ftype = ''
    tm = re.search(r'类型：\s*([^\s]+)', re.sub(r'<[^>]+>', ' ', html))
    if tm:
        ftype = tm.group(1)
    return {
        'inception': inception,
        'tracking_target': tracking,
        'mgmt_fee': mgmt,
        'cust_fee': cust,
        'sales_fee': sales,
        'fee_total': round(mgmt + cust + sales, 4),
        'company': company,
        'manager': manager,
        'fund_type': ftype,
    }


def fetch_index_series(secid):
    url = (f'https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}&klt=101&fqt=1'
           f'&beg=20211201&end=20261231&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57,f58')
    txt = fetch(url, timeout=30)
    d = json.loads(txt)
    dat = d.get('data') or {}
    out = {}
    for line in dat.get('klines') or []:
        parts = line.split(',')
        if len(parts) >= 3:
            out[parts[0]] = float(parts[2])  # close
    return out


def fmt_ts(ms):
    return dt.datetime.fromtimestamp(ms / 1000, tz=dt.timezone(dt.timedelta(hours=8))).date()


def parse_tenure_years(work_time):
    # e.g. "17年又214天"
    if not work_time:
        return ''
    y = re.search(r'(\d+)\s*年', work_time)
    d = re.search(r'(\d+)\s*天', work_time)
    val = (int(y.group(1)) if y else 0) + (int(d.group(1)) if d else 0) / 365.0
    return round(val, 2)


def parse_fund_count(fund_size):
    # e.g. "2442.28亿(35只基金)"
    m = re.search(r'\((\d+)只基金\)', fund_size or '')
    return int(m.group(1)) if m else ''


def fetch_price(code):
    secid = ('1.' if code.startswith(('5', '6')) else '0.') + code
    try:
        txt = fetch(f'https://push2.eastmoney.com/api/qt/stock/get?secid={secid}&fields=f43,f57,f58', timeout=15)
        d = json.loads(txt)
        f43 = (d.get('data') or {}).get('f43')
        if f43 is None:
            return None
        return float(f43) / 100.0
    except Exception:
        return None


def fetch_tencent_kline(symbol, beg='2021-12-01', end='2026-12-31'):
    url = f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{beg},{end},1400,qfq'
    txt = fetch(url, timeout=25)
    d = json.loads(txt)
    dat = (d.get('data') or {}).get(symbol) or {}
    arr = dat.get('qfqday') or dat.get('day') or []
    out = {}
    for row in arr:
        if len(row) >= 3:
            try:
                out[row[0]] = float(row[2])  # close
            except Exception:
                pass
    return out


BENCH_TENCENT = {
    '1.000300': 'sh000300', '1.000905': 'sh000905', '1.000852': 'sh000852',
    '1.000510': 'sh000510', '1.000016': 'sh000016', '0.399006': 'sz399006',
    '1.000015': 'sh000015', '1.000922': 'sh000922', '2.H30269': None,
    '100.NDX': None, '100.SPX': None, '118.AU9999': None,
}


def fetch_price_tencent(code):
    prefix = 'sh' if code.startswith(('5', '6')) else 'sz'
    try:
        kl = fetch_tencent_kline(prefix + code, beg='2026-12-01')
        if kl:
            return kl[sorted(kl)[-1]]
    except Exception:
        pass
    return None


def process(code, info):
    category, sub_type, idx_name, secid = info
    try:
        pz = parse_pingzhong(code)
        f10 = parse_f10(code)
    except Exception as e:
        return code, {'error': str(e)}
    name = pz['name'] or f10.get('manager', code)
    # NAV series from ACWorthTrend (复权单位净值)
    series = []
    for ts, val in pz['ac']:
        d = fmt_ts(ts)
        if START <= d <= END and val:
            series.append((d.isoformat(), float(val)))
    if not series and pz.get('million'):
        # money funds expose 每万份收益 instead of ACWorthTrend; rebuild a cumulative NAV series
        acc, prev = 1.0, None
        for ts, income in pz['million']:
            d = fmt_ts(ts)
            if prev is not None:
                acc *= 1.0 + float(income) / 10000.0
            prev = income
            if START <= d <= END:
                series.append((d.isoformat(), round(acc, 6)))
    series.sort()
    # latest scale (亿元)
    scale = ''
    cats = (pz['scale'] or {}).get('categories') or []
    ser = (pz['scale'] or {}).get('series') or []
    if ser:
        scale = ser[-1].get('y', '')
    # institutional holding latest
    inst = ''
    hs = (pz['holders'] or {}).get('series') or []
    for s in hs:
        if '机构' in s.get('name', '') and s.get('data'):
            inst = s['data'][-1]
            break
    mgr = (pz['managers'] or [{}])[0] if pz['managers'] else {}
    manager_name = mgr.get('name') or f10.get('manager', '')
    manager_tenure = parse_tenure_years(mgr.get('workTime', ''))
    manager_count = parse_fund_count(mgr.get('fundSize', ''))
    # tracking error vs benchmark index (last 3y)
    te = ''
    sym = BENCH_TENCENT.get(secid) if secid else None
    if sym:
        try:
            idx = fetch_tencent_kline(sym)
            rets_f, rets_i = [], []
            sdict = dict(series)
            dates = sorted(sdict.keys())
            for a, b in zip(dates, dates[1:]):
                if a in idx and b in idx and sdict[a] and idx[a] and sdict[b] and idx[b]:
                    if a >= '2024-01-01':
                        rets_f.append(sdict[b] / sdict[a] - 1)
                        rets_i.append(idx[b] / idx[a] - 1)
            if len(rets_f) >= 60:
                diffs = [x - y for x, y in zip(rets_f, rets_i)]
                te = round(statistics.stdev(diffs) * math.sqrt(252) * 100, 3)
        except Exception:
            te = ''
    # premium/discount vs latest market close (ETF only)
    prem = ''
    if series and code.startswith(('5', '1')):
        price = fetch_price_tencent(code)
        if price:
            nav = series[-1][1]
            if nav:
                prem = round((price - nav) / nav * 100, 3)
    meta = {
        'fund_code': code,
        'name': name,
        'category': category,
        'sub_type': sub_type,
        'is_index': 'true',
        'tracking_index': f10.get('tracking_target') or idx_name,
        'inception_date': f10.get('inception', ''),
        'scale_billion': scale,
        'fee_rate_pct': f10.get('fee_total', ''),
        'manager_name': manager_name,
        'manager_tenure_years': manager_tenure,
        'manager_fund_count': manager_count,
        'company': f10.get('company', ''),
        'tracking_error_pct': te,
        'institutional_holding_pct': inst,
        'turnover_pct': '',
        'premium_discount_pct': prem,
        'fund_type': f10.get('fund_type', ''),
        'management_fee_pct': f10.get('mgmt_fee', ''),
        'custody_fee_pct': f10.get('cust_fee', ''),
        'sales_service_fee_pct': f10.get('sales_fee', ''),
    }
    return code, {'meta': meta, 'series': series}


def main(argv=None):
    global START, END, FILTER_TRADING_DAYS
    parser = argparse.ArgumentParser(description='Fetch real index-fund NAV/metadata from Eastmoney')
    parser.add_argument('--start', default='2022-01-01', help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', default='2026-12-31', help='结束日期 YYYY-MM-DD')
    parser.add_argument('--nav-name', default='fund_universe_nav.csv', help='输出 NAV CSV 文件名（data/ 下）')
    parser.add_argument('--report-name', default='fetch_report.json', help='输出诊断 JSON 文件名（data/ 下）')
    parser.add_argument('--no-trading-day-filter', action='store_true', help='不按 512890 交易日过滤（用于 10 年长历史，各基金从实际成立日开始）')
    parser.add_argument('--workers', type=int, default=5, help='并发抓取线程数')
    parser.add_argument('--skip-metadata', action='store_true', help='不覆盖 fund_metadata.csv（仅更新 NAV/报告）')
    args = parser.parse_args(argv)
    START = dt.date.fromisoformat(args.start)
    END = dt.date.fromisoformat(args.end)
    FILTER_TRADING_DAYS = not args.no_trading_day_filter
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(process, c, info): c for c, info in FUNDS.items()}
        for fut in concurrent.futures.as_completed(futs):
            c = futs[fut]
            try:
                code, res = fut.result()
                results[code] = res
                print(code, 'OK' if 'meta' in res else res.get('error'), 'rows', len(res.get('series', [])) if 'meta' in res else 0, flush=True)
            except Exception as e:
                results[c] = {'error': str(e)}
                print(c, 'ERR', e, flush=True)

    metas, rows = [], []
    trading_days = None
    if FILTER_TRADING_DAYS and '512890' in results and 'series' in results['512890']:
        trading_days = {d for d, _ in results['512890']['series']}
    elif not FILTER_TRADING_DAYS:
        # 10 年长历史：用 A 股/美股交易日并集统一过滤，避免货币基金周末净值混入
        refs = ['510880', '159915', '513100', '513500', '511010']
        sets = [{d for d, _ in (results.get(r) or {}).get('series', [])} for r in refs]
        sets = [x for x in sets if x]
        if sets:
            trading_days = set().union(*sets)
    for c in FUNDS:
        res = results.get(c) or {}
        if 'meta' not in res:
            print('skip', c, res.get('error'))
            continue
        metas.append(res['meta'])
        for d, v in res['series']:
            if trading_days and d not in trading_days:
                continue
            rows.append((d, c, v))

    meta_fields = ['fund_code', 'name', 'category', 'sub_type', 'is_index', 'tracking_index', 'inception_date',
                   'scale_billion', 'fee_rate_pct', 'manager_name', 'manager_tenure_years', 'manager_fund_count',
                   'company', 'tracking_error_pct', 'institutional_holding_pct', 'turnover_pct',
                   'premium_discount_pct', 'fund_type', 'management_fee_pct', 'custody_fee_pct', 'sales_service_fee_pct']
    if not args.skip_metadata:
        with open(os.path.join(OUT, 'fund_metadata.csv'), 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=meta_fields)
            w.writeheader()
            for m in metas:
                w.writerow({k: m.get(k, '') for k in meta_fields})
    with open(os.path.join(OUT, args.nav_name), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['date', 'fund_code', 'nav'])
        w.writerows(rows)
    per_fund = {}
    for c in FUNDS:
        res = results.get(c) or {}
        series = res.get('series') or []
        if series:
            per_fund[c] = {
                'name': res.get('meta', {}).get('name', c),
                'rows': len(series),
                'start': series[0][0],
                'end': series[-1][0],
            }
    report = {
        'source': 'Eastmoney 天天基金 (fund.eastmoney.com / api.fund.eastmoney.com / push2his.eastmoney.com)',
        'fetched_at': dt.datetime.now().isoformat(timespec='seconds'),
        'period': [START.isoformat(), END.isoformat()],
        'funds': len(metas), 'nav_rows': len(rows),
        'per_fund': per_fund,
        'failed': [c for c, r in results.items() if 'meta' not in r],
        'docs': '复权净值来自天天基金 pingzhongdata Data_ACWorthTrend；元数据来自 F10 基本概况与 pingzhongdata；跟踪误差为近3年日收益差年化标准差（vs 跟踪指数）。仅用于研究演示，不构成投资建议。',
    }
    report_path = os.path.join(OUT, args.report_name)
    if os.path.exists(report_path):
        # 保留既有 source_note / scope 等人工补充字段
        try:
            old = json.load(open(report_path, encoding='utf-8'))
            for key in ('source_note', 'scope'):
                if key in old:
                    report[key] = old[key]
        except Exception:
            pass
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
