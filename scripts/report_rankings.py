"""Produce DC30 research ranks; compare strategies on identical signal dates and slot counts."""
import argparse
import collections
import csv
import gzip
import json
import math
import random
import statistics
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from dc30.exit_policy import AFTERNOON_FROM, planned_exit_fields, exit_evidence_matches

def published_return(row, cutoff):
    value=dated(row['net_return'],row.get('exit_date'),cutoff)
    u=row.get('U')
    if value is not None:
        if u and not exit_evidence_matches(row,u):return None
        if not u and row['exit_date']>=AFTERNOON_FROM:return None
    return value

def displayed_exit(row):
    u=row.get('U')
    fields=planned_exit_fields(u) if u else {}
    return [fields.get('planned_exit_clock'),fields.get('exit_timezone'),fields.get('first_exit_bar_end'),
            row.get('profit_model_target_exit_clock') or '未标注']


def read_rows(path):
    with (gzip.open(path, 'rt', encoding='utf8') if str(path).endswith('.gz') else open(path, encoding='utf8')) as f:
        for line in f:
            if line.strip():
                yield json.loads(line)

def dated(x, at_date, cutoff):
    return x if at_date and str(at_date) <= cutoff else None

def block_interval(rows, reps=2000, width=20, seed=20261206):
    """Moving 20-signal-day block bootstrap of the difference in mean closed returns."""
    n = len(rows)
    if n < 2*width:
        return None
    rng = random.Random(seed)
    prefixes = [[0.0] * 4]
    for r in rows:
        prefixes.append([a+b for a,b in zip(prefixes[-1],r)])
    values=[]
    for _ in range(reps):
        tot=[0.0]*4
        left=n
        while left:
            w=min(left,width)
            i=rng.randrange(n-w+1)
            tot=[a+prefixes[i+w][j]-prefixes[i][j] for j,a in enumerate(tot)]
            left-=w
        if tot[1] and tot[3]:
            values.append(tot[0]/tot[1]-tot[2]/tot[3])
    return [v for v in (statistics.quantiles(values,n=40)[0],statistics.quantiles(values,n=40)[-1])] if len(values)>40 else None

def measures(groups, choose, cutoff, uncertainty=False):
    n=closed=wins=no_fill=pending=pending_exit=observed_y=hits=has_signal=0
    rets=[]; paired=[]; attempts=0
    for d,vs in sorted(groups.items()):
        picked=[v for v in vs if choose(v)]; n+=len(picked)
        if picked: has_signal+=1
        allrs=[]; day=[]
        for v in vs:
            a=published_return(v,cutoff)
            if a is not None: allrs.append(float(a))
        for v in picked:
            y=dated(v.get('promotion_label'),v.get('promotion_known_date'),cutoff)
            if y is not None:observed_y+=1; hits+=int(y)
            fill=dated(v.get('fill_label'),v.get('fill_known_date'),cutoff)
            if fill is None:pending+=1; continue
            if not fill:no_fill+=1;continue
            attempts+=1
            a=published_return(v,cutoff)
            if a is None:pending_exit+=1; continue
            a=float(a);closed+=1;wins+=a>0;rets.append(a);day.append(a)
        f=len(picked)/len(vs)
        paired.append([sum(day),len(day),f*sum(allrs),f*len(allrs)])
    x,y,z,w=map(sum,zip(*paired)) if paired else (0,0,0,0)
    assert n==no_fill+pending+pending_exit+closed
    return dict(days=len(groups),days_with_picks=has_signal,signals=n,filled=attempts,closed=closed,no_fill=no_fill,
                pending_entry=pending,pending_exit=pending_exit,mean_closed=x/y if y else None,
                median_closed=statistics.median(rets) if rets else None,win_rate=wins/closed if closed else None,
                realized_per_resolved_slot=x/(closed+no_fill) if closed+no_fill else None,
                promotion_observed=observed_y,promotion_hits=hits,promotion_rate=hits/observed_y if observed_y else None,
                matched_random_mean_closed=z/w if w else None,
                lift_vs_matched_random=x/y-z/w if y and w else None,
                lift_95pct_block_interval=block_interval(paired) if uncertainty else None)

def odds(x):
    return '—' if x is None else f'{x:.2%}'

def report(data, forecasts, out, cutoff):
    pred={(r['date'],r['ts_code']):r for r in read_rows(forecasts) if r['date']<=cutoff}
    gr=collections.defaultdict(list); n=0; inputs=set()
    for r in read_rows(data):
        if r['date']>cutoff:continue
        n+=1; key=(r['date'],r['ts_code'])
        if key in inputs:raise ValueError('duplicate input key')
        inputs.add(key)
        p=pred[key]
        if p.get('profit_rank') is None:continue
        gr[r['date']].append({**p,**{k:r.get(k) for k in ('name','T','U','net_return','exit_date','fill_label','fill_known_date','promotion_label','promotion_known_date','planned_exit_clock','exit_bar_end','exit_clock')}})
    assert set(pred)==inputs and n==len(inputs)
    if cutoff not in gr:raise ValueError('as-of date has no complete ranking')
    for vs in gr.values():
        for rk in ('profit_rank','promotion_rank','baseline_rank'):
            assert sorted(v[rk] for v in vs)==list(range(1,len(vs)+1)),rk
        assert all(abs(v['order_score']-v['p_fill']*v['expected_net_if_filled'])<1e-9 and 0 <= v['p_fill'] <= 1 for v in vs)
    rank=lambda k:lambda r:r[k]<=10
    selectors={'dual':rank('profit_rank'),'without_promotion':rank('baseline_rank'),'promotion_only':rank('promotion_rank'),
               'full_pool':lambda r:True,'positive_top10':lambda r:r['profit_rank']<=10 and r['order_score']>0}
    slices={'all':gr,'recent':{d:vs for d,vs in gr.items() if d>='20260914'}}
    slices.update({y:{d:vs for d,vs in gr.items() if d.startswith(y)} for y in sorted({d[:4] for d in gr})})
    stats={s:{key:measures(gg,sel,cutoff,s=='all' and key=='dual') for key,sel in selectors.items()} for s,gg in slices.items() if gg}
    # A second paired interval directly tests the extra promotion inputs, separately from random selection.
    byday=[]
    for d,vs in sorted(gr.items()):
        parts=[]
        for sel in (selectors['dual'],selectors['without_promotion']):
            rr=[published_return(v,cutoff) for v in vs if sel(v)]
            pr=[float(r) for r in rr if r is not None];parts+= [sum(pr),len(pr)]
        byday.append(parts)
    du=stats['all']['dual']; base=stats['all']['without_promotion']
    ablation={'mean_delta_closed':du['mean_closed']-base['mean_closed'] if None not in (du['mean_closed'],base['mean_closed']) else None,'interval_95pct_block':block_interval(byday)}
    latest=sorted(gr[cutoff],key=lambda r:r['profit_rank'])
    fields=['date','T','U','profit_rank','ts_code','name','promotion_rank','p_promotion','p_fill','expected_net_if_filled','order_score','candidate_top10']
    out=Path(out);out.mkdir(exist_ok=True,parents=True)
    with (out/f'ranking-{cutoff}.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['信号日','计划买入日','计划退出日','盈利名次','股票代码','当日简称','晋级名次','晋级模型估计值','开盘可买模型估计值','买到后的预期净收益','盈利分','前十观察','计划退出时刻','退出时区','首根一分钟线结束时刻','盈利模型训练目标时刻'])
        for v in latest:w.writerow([v.get(k) for k in fields]+displayed_exit(v))
    meta=dict(as_of=cutoff,source_rows=n,scored_rows=sum(map(len,gr.values())),warmup_unscored=n-sum(map(len,gr.values())),
              first_scored=min(gr),last_scored=max(gr),asof_pool=len(latest),ablation=ablation,segments=stats)
    (out/'evaluation.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n')
    return meta,latest

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--predictions',required=True)
    p.add_argument('--out',required=True);p.add_argument('--as-of',required=True)
    args=p.parse_args();report(args.data,args.predictions,args.out,args.as_of)
