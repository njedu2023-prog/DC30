"""Render GitHub-readable month-by-month full stock tables and a lookup of all profitability ranks."""
import argparse,collections,gzip,hashlib,json
from pathlib import Path
def pc(v,n=2):return '—' if v is None else f'{100*v:+.{n}f}%'.replace('-','−')
def prob(v):return '—' if v is None else f'{v:.2%}'
def fmt(d):return d[:4]+'-'+d[4:6]+'-'+d[6:]
def safe(s):return str(s).replace('|','／').replace('<','＜').replace('>','＞').replace('\n',' ')
def j(p):return json.loads(p.read_bytes())
def cell(r,k):
    v=r['n'+k];st=r['s'+k]
    if st=='已平仓':return pc(v)
    if st=='顺延平仓':return pc(v)+'（延至'+fmt(r['e'+k])+'）'
    if v==0:return '0（'+st+'）'
    return st
def run(src,out):
    s=j(src/'statistics.json');dates=j(src/'dates.json');months=collections.defaultdict(list);daily=collections.defaultdict(list)
    for info in dates:months[info['D'][:6]].append(info)
    with gzip.open(src/'rows.jsonl.gz','rt') as f:
        for l in f:
            r=json.loads(l);daily[r['D']].append(r)
    dest=out/'months';dest.mkdir(exist_ok=True,parents=True)
    for ym,ds in sorted(months.items()):
        l=[f'# {ym[:4]}年{int(ym[4:])}月逐日首板盈利排名','',
           '顺序为信号日收盘时的盈利榜。收益按买入后下一交易日 10:00 或 13:01 退出模拟，扣除 0.45% 往返成本。未买入留现金，未到期不计算收益。','',
           '交易日导航　'+' · '.join(f'[{int(x["D"][6:])}日](#d{x["D"]})' for x in ds),'']
        for info in ds:
            d=info['D'];g=daily.get(d,[]);l+=['<a id="d'+d+'"></a>','',f'## {fmt(d)} · {info["n"]} 只首板','']
            if not g:
                l+=['首次训练准备期，当日有候选，尚无冻结盈利榜。',''];continue
            l+=[f'模拟买入日 {fmt(g[0]["T"])}，计划退出日 {fmt(g[0]["U"])}。','',
                '| 盈利名次 | 股票代码 | 简称 | 10:00 扣费收益 | 13:01 扣费收益 |','|---:|---|---|---:|---:|']
            for r in g:l.append(f'| {r["rank"]} | {r["code"]} | {safe(r["name"])} | {cell(r,"10")} | {cell(r,"13")} |')
            l+=['']
        l+=['[返回五年目录](../README.md)'];(dest/(ym+'.md')).write_text('\n'.join(l)+'\n',encoding='utf8')
    a=['# 盈1至盈'+str(s['max_rank'])+'的五年收益','',
       '候选数为该名次实际出现的股票记录数。未成交记录保留在候选数中。胜率、均值、中位数和最差单笔只统计已买入且已平仓的交易。没有平仓样本时留空。后段名次仅在当日首板较多时出现，不能直接和前面名次的行情环境相比。','',
       '| 盈利名次 | 候选数 | 已平仓 10:00 / 13:01 | 10:00 胜率 | 单笔均净 | 中位 | 最差 | 13:01 胜率 | 单笔均净 | 中位 | 最差 |','|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for i,b in s['by_rank'].items():
        x,y=b['10'],b['13'];a.append(f'| 盈{i} | {x["candidates"]} | {x["closed"]} / {y["closed"]} | {prob(x["win_rate"])} | {pc(x["closed_mean"])} | {pc(x["median"])} | {pc(x["worst"])} | {prob(y["win_rate"])} | {pc(y["closed_mean"])} | {pc(y["median"])} | {pc(y["worst"])} |')
    (out/'ranks.md').write_text('\n'.join(a)+'\n',encoding='utf8')
    e=s['equal_day'];last=e['last_complete_D'];active=max(daily); yms=sorted(months)
    m=['# DC30 五年逐日全盈利榜收益','',
       f'**[查看最近一个全池已结算的信号日 {fmt(last)}](months/{last[:6]}.md#d{last})**　·　[查看最新一期排名 {fmt(active)}](months/{active[:6]}.md#d{active})　·　[查看全部名次汇总](ranks.md)　·　[下载离线交互查阅页](daily-viewer.zip)','',
       f'本次五年离线重训回放共覆盖 {s["all_signal_days"]:,} 个交易日。前 {s["warmup_days"]} 日有 {s["warmup_candidates"]:,} 个候选，用于首轮训练。之后 {s["scored_days"]:,} 天，每天从盈1排到最后一只，共 {s["records"]:,} 条，单日最多 {s["max_rank"]} 只。','',
       '## 按月份查看每日所有股票','',
       '每个月都列出全部交易日和全部名次，日期导航可以直接跳至某一天。离线查阅页支持切换日期，也可用代码或简称跨日查找。','',
       '| 年份 | 月份 |','|---|---|']
    for y in sorted({v[:4] for v in yms}):
        m.append(f'| {y} | '+' · '.join(f'[{int(v[4:])}月](months/{v}.md)' for v in yms if v.startswith(y))+' |')
    m+=['','## 两个退出时点的同日比较','',
        f'选取当日所有候选在两种退出规则下都能确定结果的 {e["complete_days"]:,} 个信号日。每天按等额席位计算，再对交易日等权。每次都使用同一个 D 日盈利榜，未买入的席位留现金并计零。','',
        '| 当日排名范围 | 10:00 退出 | 13:01 退出 |','|---|---:|---:|']
    for label,metric in [('盈1和盈2','top2'),('当日前20%','front_fifth'),('当日全池','all_seats_net'),('当日后20%','back_fifth')]:
        m.append(f'| {label} | {pc(s["daily_rank_comparison"]["10"][metric],3)} | {pc(s["daily_rank_comparison"]["13"][metric],3)} |')
    v=s['total']['10']
    m+=['',f'五年共有 {v["closed"]:,} 笔平仓，{v["cash"]:,} 个席位未买入留现金，{v["unknown"]} 个席位截至期末尚未到期。13:01 是上一轮在同段历史中比较多个时点后选出的卖点，其结果属于事后比较。','前后20%都取当日候选数除以5、向下取整的股票数。该比较衡量选股差异，没有模拟同时买入数百只股票所需的资金、成交量或账户复利。','',
        '## 数据口径','',
        'D 日收盘的排名按每月冻结的权重还原，不使用事后涨跌来重排。T 是下一交易日，以开盘价模拟买入，开盘涨停或确认停牌不买，不补位。T+1 是买入后的下一交易日。10:00 和 13:01 均用该时点开始的一分钟线开盘价模拟。遇到无量或开价跌停则等待可卖时点，有必要则顺延至后续交易日。除权按参考昨收衔接，每笔买卖往返扣买入名义金额的 0.45%。这是行情回放，无法验证券商成交、排队和冲击成本。','',
        '截至 2026-12-04。期末买卖尚未到期的股票照常展示名次，收益留空。只有已证明未买入才按零收益处理。个别名次的成交胜率和平均收益不等于全部候选席位收益。历史缺项在离线研究中从原数据供应商回补，数据可能含后续修订。','',
        '[上一轮固定时点研究](../offline-exit-times/README.md) · [模型的五年重训结果](../offline-five-year-refit/README.md)','']
    audit=src/'独立核对.json'
    if audit.is_file():
        h=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        cert=j(audit)
        for name in ('rows.jsonl.gz','dates.json','五年逐日与分名次明细.zip'):
            if cert['hashes_sha256'][name]!=h(src/name): raise ValueError('audit input changed: '+name)
        receipt=dict(inputs_sha256=s['inputs'],exports_sha256=cert['hashes_sha256'],
                     export_checks=cert['export_validation'],afternoon_repricing=cert['raw_afternoon_repricing'],
                     prior_top2_check=cert['past_top2_matches'],closed_and_cash_by_clock=s['total'],coverage=s['equal_day'])
        (out/'verification.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        m+=['[核验记录与文件指纹](verification.json)','']
    (out/'README.md').write_text('\n'.join(m),encoding='utf8')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--src',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();run(a.src,a.out)
