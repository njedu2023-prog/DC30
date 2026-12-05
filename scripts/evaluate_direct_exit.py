"""Evaluate frozen D-close rankings at one T-open / T+1 exit policy. No model fitting or tuning."""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import random
import statistics
from collections import Counter,defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
Q=ROOT/'研究结果'
DIRECT=Q/'DC30直接退出收益-20261204'
LEDGER=Q/'DC30首板-20261204'/'模拟交易.jsonl.gz'
V1=Q/'DC30首板盈1至盈10-20261204'/'continuous_predictions.jsonl.gz'
V2=Q/'DC30条件盈利模型-20261204'/'predictions.jsonl.gz'
MODELS={'v1':'原模型（同起点）','v2':'条件模型（27项）','blend':'固定 50/50','direct':'候选 A，直接预测','legs':'候选 B，分段预测'}
POLICIES={'forced2':('每天前二',2,False),'positive2':('正分前二',2,True),'positive10':('正分前十',10,True),'positive1':('正分第一',1,True)}
CUTOFF='20261204'
DIV=0.0045
NONS={'T_OPEN_LIMIT_BROKE','T_ONE_PRICE_UP','T_SUSPENDED','T_DELISTED'}
avg=lambda a: statistics.fmean(a) if a else None
def read(p):
    with (gzip.open(p,'rt',encoding='utf-8') if str(p).endswith('.gz') else open(p,encoding='utf-8')) as f:
        yield from (json.loads(l) for l in f if l.strip())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def index(rows,lo,asof):
    data={}
    for r in rows:
        k=r['date'],r['ts_code']
        if not lo<=k[0]<=asof:continue
        if k in data:raise ValueError(f'duplicate signal {k}')
        data[k]=r
    return data
def classified(r,asof):
    s=r['status']
    if s=='CLOSED':
        if not (r['date']<r['T']<r['U']<=r['exit_date']):raise ValueError('invalid trade chronology')
        if r['exit_date']>asof:return ('pending_exit',None) if r['T']<=asof else ('pending_entry',None)
        if r['net_return'] is None or not math.isfinite(r['net_return']):raise ValueError('invalid settlement')
        if r.get('gross_return') is not None and abs(r['gross_return']-DIV-r['net_return'])>1e-9:raise ValueError('cost mismatch')
        return 'closed',r['net_return']
    if s in NONS and r['T']<=asof:return 'unfilled',0.
    if s=='U_PENDING' and r['T']<=asof:return 'pending_exit',None
    if s=='T_PENDING' or r['T']>asof:return 'pending_entry',None
    return 'unresolved',None
def build(ledger,scorefiles,lo,asof):
    trades=index(ledger,lo,asof); universe=set(trades); scores={}; byday=defaultdict(list)
    for m,fx in scorefiles.items():
        source=index(fx,lo,asof)
        if set(source)!=universe:raise ValueError(f'incomplete or extra model universe: {m}')
        scores[m]={}; daily=defaultdict(list)
        for k,r in source.items():
            s=r['order_score']
            if isinstance(s,bool) or not isinstance(s,(int,float)) or not math.isfinite(s):raise ValueError(f'invalid score {m} {k}')
            scores[m][k]=s;daily[k[0]].append((s,k[1],r['profit_rank']))
        for d,arr in daily.items():
            if any(n!=i for i,(_,__,n) in enumerate(sorted(arr,key=lambda v:(-v[0],v[1])),1)):raise ValueError(f'rank mismatch {m} {d}')
    if not {'v1','v2'}<=scores.keys():raise ValueError('both frozen baselines required')
    scores['blend']={k:(scores['v1'][k]+scores['v2'][k])/2 for k in universe}
    scores={k:scores[k] for k in MODELS if k in scores}
    for k,r in sorted(trades.items()):
        state,ret=classified(r,asof);byday[k[0]].append(dict(code=k[1],state=state,ret=ret,delayed=bool((r.get('delay_sessions') or 0)>0 or r.get('delay_minutes_in_session')),crossday=(r.get('delay_sessions') or 0)>0,scores={m:sc[k] for m,sc in scores.items()}))
    if not byday:raise ValueError('no data')
    return byday,list(scores)
def keep(pool,m,k,positive):
    per=sorted(pool,key=lambda r:(-r['scores'][m],r['code']))[:k]
    return [r for r in per if not positive or r['scores'][m]>0]
def div(x,n):return x/n if n else None
def summarize(daily,capacity):
    rows=[r for _,rs,_,_ in daily for r in rs];closed=[r for r in rows if r['state']=='closed']
    net=[r['ret'] for r in closed]; losses=[x for x in net if x<0];wins=[x for x in net if x>0]
    delay=[r['ret'] for r in closed if r['delayed']];tail=sorted(net)[:math.ceil(.05*len(net))]
    known_r=[r for r in rows if r['ret'] is not None];mature=[(d,rs,random_mean) for d,rs,is_final,random_mean in daily if is_final]
    total=sum(r['ret'] for d,rs,rm in mature for r in rs); denom=len(mature)*capacity
    random_total=sum(len(rs)*rm for d,rs,rm in mature); nknown=sum(len(rs) for d,rs,_ in mature)
    grand_loss=-sum(losses); counts=Counter(r['state'] for r in rows)
    return dict(days=len(daily),picking_days=sum(bool(rs) for _,rs,_,_ in daily),picks=len(rows),known_no_fill=counts['unfilled'],pending_entry=counts['pending_entry'],pending_exit=counts['pending_exit'],unresolved=counts['unresolved'],closed=len(net),wins=len(wins),win_rate=div(len(wins),len(net)),avg_closed_net=avg(net),median_closed_net=statistics.median(net) if net else None,avg_known_order=avg([r['ret'] for r in known_r]),mature_days=len(mature),reserved_opportunities=denom,mature_picks=nknown,avg_reserved=div(total,denom),matched_random_avg_reserved=div(random_total,denom),delay_trades=len(delay),delayed_avg=avg(delay),cross_day=sum(r['crossday'] for r in closed),delay_share_all_losses=div(-sum(x for x in delay if x<0),grand_loss),tail_worst5trades=len(tail),tail_worst5mean=avg(tail),tail_worst5share=div(-sum(x for x in tail if x<0),grand_loss))
def quant(x,q):
    a=sorted(x);p=(len(a)-1)*q;i=int(p);return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(p-i)
def paired(series,reference,width,draws=2000,seed=20261204):
    """Circular 20-day block bootstrap with the same dates in both arms; denominator = daily preallocated seats."""
    if len(series)!=len(reference) or width<=0 or not series:return None
    n=len(series);d=[(a-b)/width for a,b in zip(series,reference)];prefix=[0.]
    for v in d+d:prefix.append(prefix[-1]+v)
    rng=random.Random(seed);est=[];block=min(20,n)
    for i in range(draws):
        rem=n;s=0.
        while rem:
            k=rng.randrange(n);length=min(block,rem);s+=prefix[k+length]-prefix[k];rem-=length
        est.append(s/n)
    return dict(estimate=avg(d),low=quant(est,.025),high=quant(est,.975),n_dates=n)
def compute(byday,models,draws=2000,recent='20260914'):
    dates=sorted(byday);mature={d for d,p in byday.items() if all(r['ret'] is not None for r in p)};cache={}
    annual=sorted({d[:4] for d in dates});output={'window':[dates[0],dates[-1]],'days':len(dates),'pool_n':sum(map(len,byday.values())),'complete_dates':len(mature),'excluded_dates':sorted(set(dates)-mature),'recent_starts':recent,'draws':draws,'policies':{}}
    for d in dates:
        pool=byday[d];cache[d]=d in mature,avg([r['ret'] for r in pool]) if d in mature else None
    for pnm,(label,k,positive) in POLICIES.items():
        S={};series={};rmseries={}
        for m in models:
            ls=[(d,keep(byday[d],m,k,positive),*cache[d]) for d in dates]
            series[m]=[sum(v['ret'] for v in selected) for _,selected,done,_ in ls if done]
            rmseries[m]=[len(selected)*rm for _,selected,done,rm in ls if done]
            def period(zs):
                a=summarize(zs,k)
                return {f:a[f] for f in ('days','picking_days','picks','closed','win_rate','avg_closed_net','mature_days','reserved_opportunities','avg_reserved')}
            S[m]={'overall':summarize(ls,k),'annual':{yr:period([z for z in ls if z[0].startswith(yr)]) for yr in annual},'recent':period([z for z in ls if z[0]>=recent])}
        for m in models:
            S[m]['ci_vs_cash']=paired(series[m],[0.]*len(series[m]),k,draws)
            S[m]['ci_vs_blend']=paired(series[m],series['blend'],k,draws)
            S[m]['ci_vs_same_date_random']=paired(series[m],rmseries[m],k,draws)
        output['policies'][pnm]=S
    return output

def perc(v,dec=3):return '—' if v is None else f'{100*v:+.{dec}f}%'
def rate(v):return '—' if v is None else f'{100*v:.2f}%'
def points(v):return '—' if v is None else f'{100*v:+.3f}'
def ymd(d):return f'{d[:4]}-{d[4:6]}-{d[6:]}'
def ci_text(ci):return '—' if ci is None else f"{points(ci['estimate'])}〔{points(ci['low'])}，{points(ci['high'])}〕"
def latest_ranks(byday,models,labels=None):
    d=max(byday);labels=labels or {};rs=byday[d];answer={}
    for m in models:
        per=keep(rs,m,10,False)
        top=[dict(rank=i,ts_code=v['code'],name=labels.get(v['code'],''),order_score=v['scores'][m]) for i,v in enumerate(per,1)]
        answer[m]=dict(raw_top10=top,positive_top2=[v['ts_code'] for v in top[:2] if v['order_score']>0],positive_top10_count=sum(v['order_score']>0 for v in top))
    return dict(signal_date=d,universe=len(rs),models=answer)
def markdown(out):
    P=out['policies'];models=list(P['positive2']);dates=out['window'];cash=0
    principal=P['positive2']
    v=max(models,key=lambda m:principal[m]['overall']['avg_reserved']);win=principal[v]['overall']
    W=['# DC30 首板从 D 日出榜至 T+1 退出的收益比较','',
       f"统计区间为 {ymd(dates[0])} 至 {ymd(dates[1])}，覆盖 {out['days']:,} 个信号日和 {out['pool_n']:,} 个首板。主要规则为每天最多买盈利排名前二，预测计划资金净收益必须大于零，空出的席位留现金。所有模型使用相同的模拟成交及 0.45% 往返成本。",'',
       f"按完整日期每个预留席位的平均收益，历史上最高的是 **{MODELS[v]}**，均值为 **{perc(win['avg_reserved'])}**。该规则有 {win['picking_days']} 个信号日出榜，{win['closed']:,} 笔已平仓，单笔平均净收益 **{perc(win['avg_closed_net'])}**，胜率 {rate(win['win_rate'])}。这是在这些方案中的历史排序，不能代替今后的事前验证。",'',
       '## 每天最多两只，正分不足保留现金','',
       '| 评分 | 有入选的天数 | 信号数 | 已平仓 | 明确未买 | 待买或待卖 | 单笔净收益 | 胜率 | 每个预留席位收益 |','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    def row(m,s,ratecol=True):
        return f"| {MODELS[m]} | {s['picking_days']} | {s['picks']:,} | {s['closed']:,} | {s['known_no_fill']} | {s['pending_entry']+s['pending_exit']+s['unresolved']} | {perc(s['avg_closed_net'])} | {rate(s['win_rate'])} | {perc(s['avg_reserved'])} |"
    W += [row(m,principal[m]['overall']) for m in models];W+=['| 全程现金 | 0 | 0 | 0 | 0 | 0 | — | — | 0.000% |','',
        f"单笔净收益只统计至截止日已经买入并已平仓的交易。每席收益按 {out['complete_dates']:,} 个全池结果完整的信号日、每天两个预留席位计算。未用席位及明确未成交记零，不完整的日期不进入任何模型的该项比较。空仓按零现金收益计算。",'',
        '## 若每天强制买前二，或允许正分前十','',
        '| 评分 | 强制前二已平仓 | 单笔均值／胜率 | 每个预留席位 | 正分前十已平仓 | 单笔均值／胜率 | 每个预留席位 |','|---|---:|---:|---:|---:|---:|---:|']
    for m in models:
        a=P['forced2'][m]['overall'];b=P['positive10'][m]['overall']
        W.append(f"| {MODELS[m]} | {a['closed']:,} | {perc(a['avg_closed_net'])}／{rate(a['win_rate'])} | {perc(a['avg_reserved'])} | {b['closed']:,} | {perc(b['avg_closed_net'])}／{rate(b['win_rate'])} | {perc(b['avg_reserved'])} |")
    v10=max(models,key=lambda a:P['positive10'][a]['overall']['avg_reserved'])
    top10=P['positive10'][v10]['overall'];ci_win=principal[v]['ci_vs_cash']
    forced_negative=all(P['forced2'][m]['overall']['avg_closed_net'] is not None and P['forced2'][m]['overall']['avg_closed_net']<0 for m in models)
    W+=['',('五组' if len(models)==5 else '各组')+'每天强制买前二的已平仓均值均为负。' if forced_negative else '',f"在正分前十规则下，每个预留席位收益最高的是{MODELS[v10]}，已平仓单笔均值 {perc(top10['avg_closed_net'])}。",('主要比较中，正分前二每席收益最高一组相对现金的区间包含零，目前不能确认它在未来有稳定的绝对盈利优势。' if ci_win and ci_win['low']<=0<=ci_win['high'] else '历史排序仍需事前冻结后的新数据验证。'),'','对正分前十单独预留十个等额席位，对正分第一预留一个。每席收益用于比较相同日预算下的投入和闲置，不能直接当作可复利的基金日净值。正分第一详见机器可读结果。','',
        '## 正分前二的年度与近期表现','',
        '| 信号年 | '+' | '.join(MODELS[m] for m in models)+' |','|---|'+'---:|'*len(models)]
    for y in list(principal[models[0]]['annual'])+['recent']:
        rs=[principal[m]['annual'][y] if y!='recent' else principal[m]['recent'] for m in models];W.append('| '+(y if y!='recent' else '自 '+ymd(out['recent_starts']))+' | '+' | '.join(f"{r['closed']:,} 笔／{perc(r['avg_closed_net'])}" for r in rs)+' |')
    W+=['','表中为已平仓笔数和单笔平均净收益。2021 年从 12 月 6 日起，2026 年至 12 月 4 日止。现金空仓时没有成交笔数，不能将之当作零收益交易纳入单笔均值。','',
        '## 20 交易日块配对比较','',
        '| 正分前二 | 相对空仓 | 相对固定 50/50 | 相对同日同数随机 |','|---|---:|---:|---:|']
    for m in models:
        a=principal[m];W.append(f"| {MODELS[m]} | {ci_text(a['ci_vs_cash'])} | {ci_text(a['ci_vs_blend'])} | {ci_text(a['ci_vs_same_date_random'])} |")
    W+=['',f"差值及其 95% 区间均以每个共同预留席位的收益**百分点**表示。各模型成对使用同一批完整日期，以连续 20 个信号日为块循环重抽 {out['draws']:,} 次。同日随机对照从全池等概率抽取与该策略实际信号数相同的股票，使用可知机会的期望收益。区间只反映历史抽样波动，未校正多模型选择。",'',
       '## 延迟退出和尾部损失','',
       '| 正分前二 | 延迟退出／均值 | 其中跨日 | 延迟占全部亏损额 | 最差 5% 平均 | 最差 5% 占亏损额 |','|---|---:|---:|---:|---:|---:|']
    for m in models:
        r=principal[m]['overall'];W.append(f"| {MODELS[m]} | {r['delay_trades']}／{perc(r['delayed_avg'])} | {r['cross_day']} | {rate(r['delay_share_all_losses'])} | {perc(r['tail_worst5mean'])} | {rate(r['tail_worst5share'])} |")
    W+=['','延迟包括因跌停、停牌或目标分钟不能成交而在当日更晚或后续交易日退出。最差 5% 从已平仓交易中取，笔数向上取整。亏损额按同等本金加总。此类分组仅用于事后识别风险。','',
       '## 方法与复核','',
       '原模型使用相同前置训练起点的连续预测。固定 50/50 对两版**原始计划资金收益分**取算术均值后，每天重新在全池排序。所有规则先排序、再检查正分，同分按证券代码升序。不可买的席位不递补。所有名次、日期、股票代码均与独立成交账本核对。','',
       'D 收盘后出榜，下一市场交易日 T 按开盘价模拟买入，开盘即涨停或停牌则放弃。买入后在下一市场交易日 T+1 的 10:00 起按可交易分钟模拟卖出，受限则顺延，并按除权参考价衔接。未模拟券商排队、价格冲击、现金跨日占用限制或仓位复利。五年历史已多次用于研究，即使预测按时间向前生成，仍需要在规则冻结后的新交易日独立验证。','',
       '[机器可读结果与原始文件指纹](evaluation.json)。复算命令为 `python scripts/evaluate_direct_exit.py`。','']
    if 'latest' in out:
        latest=out['latest'];W+=['## 最新信号日的独立名次核对','',f"{ymd(latest['signal_date'])} 共 {latest['universe']} 个候选。下表保留各方案的真实原始分，包含负分。表内名单用于比较，未修改默认名单。",'',
            '| 评分 | 原始第一／分 | 原始第二／分 | 通过正分的前二 | 前十正分数 |','|---|---|---|---|---:|']
        for m in models:
            z=latest['models'][m];rows=z['raw_top10'];show=lambda r:r['name']+' '+r['ts_code']+'／'+perc(r['order_score'])
            names={r['ts_code']:r['name']+' '+r['ts_code'] for r in rows};passed='、'.join(names[c] for c in z['positive_top2']) or '空仓'
            W.append(f"| {MODELS[m]} | {show(rows[0]) if rows else '—'} | {show(rows[1]) if len(rows)>1 else '—'} | {passed} | {z['positive_top10_count']} |")
        W.append('')
    return '\n'.join(W)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k,v in {'ledger':LEDGER,'v1':V1,'v2':V2,'direct':DIRECT/'direct.jsonl.gz','legs':DIRECT/'legs.jsonl.gz','out':ROOT/'reports/20261204/direct-exit'}.items():p.add_argument('--'+k,type=Path,default=v)
    p.add_argument('--controls-only',action='store_true',help='Preliminary baseline QA. Supply --out outside public report directory.');p.add_argument('--start',default='20211206');p.add_argument('--asof',default=CUTOFF);p.add_argument('--draws',type=int,default=2000);a=p.parse_args()
    if a.draws<1:raise ValueError('non-positive draw count')
    if a.controls_only and a.out.resolve()==(ROOT/'reports/20261204/direct-exit').resolve():raise ValueError('use another output for a controls-only run')
    paths={'v1':a.v1,'v2':a.v2}
    if not a.controls_only:paths.update(direct=a.direct,legs=a.legs)
    data,models=build(read(a.ledger),{m:read(path) for m,path in paths.items()},a.start,a.asof)
    out=compute(data,models,a.draws)
    namesfile=ROOT/'reports/20261204/ranking-20261204.csv';names={}
    if namesfile.exists():
        with namesfile.open(encoding='utf-8-sig') as f:names={v['股票代码']:v['当日简称'] for v in csv.DictReader(f) if v['信号日']==max(data)}
    out['latest']=latest_ranks(data,models,names)
    out['source_sha256']={k:sha(path) for k,path in dict(paths,ledger=a.ledger).items()};out['status']='controls_only' if a.controls_only else 'complete'
    out['definitions']={'model_names':{k:MODELS[k] for k in models},'policies':{k:dict(label=v[0],daily_reserved=v[1],positive_only=v[2]) for k,v in POLICIES.items()},'commission_roundtrip':DIV,'returns':'decimal original entry notional, net of one fixed roundtrip cost; independent proxy fills, not portfolio or broker NAV','cash_rate':0,'common_denominator':'all pool candidates have realized closed return or known no-fill. No fill and inactive equal-size seats contribute zero only on these complete dates.','paired_intervals':'20-date moving circular paired blocks, 2.5/97.5 percentiles, seed 20261204, joint dates. Estimator is return per reserved position.'}
    a.out.mkdir(parents=True,exist_ok=True)
    (a.out/'evaluation.json').write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf8');(a.out/'evaluation.md').write_text(markdown(out),encoding='utf8')
    print(out['status'],out['days'],out['pool_n'],out['complete_dates'],{m:(out['policies']['positive2'][m]['overall']['closed'],out['policies']['positive2'][m]['overall']['avg_closed_net'],out['policies']['positive2'][m]['overall']['avg_reserved']) for m in models})
if __name__=='__main__':main()
