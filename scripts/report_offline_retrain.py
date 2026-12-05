"""Summarize the offline fixed-model five-year paired replay without publishing vendor raw data."""
import argparse
from collections import Counter,defaultdict
import gzip
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
from statistics import fmean,median
import zipfile


def j(p):return json.loads(p.read_bytes())
def js(p):
    op=gzip.open if p.suffix=='.gz' else open
    with op(p,'rt',encoding='utf8') as f:
        for line in f:yield json.loads(line)
def enc(v):return json.dumps(v,ensure_ascii=False,allow_nan=False,indent=2)+'\n'
def pc(v):return ('—' if v is None else f'{v:+.2%}'.replace('-','−'))
def chart(path,old,new):
    def series(rows,color):
        vs=[(70+850*i/(len(rows)-1),315-240*r['nav']) if r['nav'] is not None else None for i,r in enumerate(rows)];parts=[]
        for i,r in enumerate(vs):
            if r:parts.append(('L' if i and vs[i-1] else 'M')+f'{r[0]:.2f},{r[1]:.2f}')
        return f'<path fill="none" stroke="{color}" stroke-width="2" d="{" ".join(parts)}"/>'
    lines=['<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title" viewBox="0 0 970 370"><title id="title">DC30 盈1、盈2新旧模型的五年模拟账户净值</title><rect width="970" height="370" fill="white"/><g font-family="sans-serif" fill="#203847"><text x="32" y="35" font-size="23" font-weight="bold">盈1、盈2模拟账户净值</text><text x="560" y="35" fill="#9d6347">旧模型</text><text x="660" y="35" fill="#096d76">补数重训</text>']
    for k in (0,.25,.5,.75,1):
        y=315-240*k;lines.append(f'<path d="M70 {y} H920" stroke="#e1e9e9"/><text x="15" y="{y+5}">{k:.2f}</text>')
    for i,row in enumerate(new):
        if not i or new[i-1]['date'][:4]!=row['date'][:4]:lines.append(f'<text x="{70+850*i/(len(new)-1):.1f}" y="342">{row["date"][:4]}</text>')
    lines.extend([series(old,'#af7052'),series(new,'#096d76'),'</g></svg>']);path.write_text('\n'.join(lines))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ('old','new','outcomes','supplement','old-equity','out'):ap.add_argument('--'+key,required=True,type=Path)
    ap.add_argument('--complete-training',type=Path,help='Optional separate 20/20 training-only sensitivity replay')
    a=ap.parse_args();o=a.out;o.mkdir(parents=True,exist_ok=True)
    b=j(a.old/'backtest.json');r=j(a.new/'backtest.json');oe=j(a.old_equity);ne=j(a.new/'equity-actual-exit.json')
    assert b['outcomes_sha256']==r['outcomes_sha256']==hashlib.sha256(a.outcomes.read_bytes()).hexdigest()
    per=defaultdict(Counter);miss=Counter();diff=Counter();lost=Counter()
    for x,y in zip_longest(js(a.old/'features.jsonl.gz'),js(a.new/'features.jsonl.gz')):
        assert (x['date'],x['ts_code'])==(y['date'],y['ts_code']);p=per[x['date']];p['rows']+=1
        for k,z in [('old',x),('new',y)]:
            if all(z['f'][n] is not None for n in r['model_columns']):p[k]+=1
        for n,v in y['f'].items():
            miss[n]+=v is None
            q=x['f'][n]
            if q!=v:diff[n]+=1
            if q is not None and v is None:lost[n]+=1
    if set(diff)-{'amount_ratio5','amount_ratio20','log_amount','turnover','opens','first','last','seal_ratio'} or lost:
        raise ValueError(f'unexpected changed fields {diff} / lost values {lost}')
    coverage={}
    for yrs in ['all']+sorted({d[:4] for d in per}):
        ds=[p for d,p in per.items() if yrs=='all' or d.startswith(yrs)];s=dict(rows=sum(p['rows'] for p in ds),dates=len(ds))
        for k in ['old','new']:
            s[k+'_complete_rows']=sum(p[k] for p in ds);s[k+'_complete_dates']=sum(p['rows']==p[k] for p in ds)
        coverage[yrs]=s
    outcomes={(z['date'],z['ts_code']):z for z in js(a.outcomes)}
    ranks=defaultdict(list);all_days=[]
    for z in js(a.new/'full-rankings.jsonl.gz'):
        d=z['D'];assert set(z['profit'])==set(z['promotion']) and len(z['profit'])==len(set(z['profit']))
        ret=[]
        for i,c in enumerate(z['profit']):
            v=outcomes[d,c];rn=v['eventual_slot_return'];ret.append(rn)
            if i<10 and v['outcome']['filled'] is True and rn is not None:ranks[str(i+1)].append(rn)
        if None not in ret:all_days.append((d,fmean(ret[:2]),fmean(ret)))
    assert len(all_days)==r['eventual_versus_pool']['days'] and abs(fmean(t-p for d,t,p in all_days)-r['eventual_versus_pool']['mean_difference'])<1e-10
    med={k:median(v) for k,v in ranks.items()}
    for k,v in ranks.items():assert len(v)==r['realized_by_rank'][k]['closed']
    cur=j(a.new/'postclose-weights.json')
    man=j(a.supplement/'daily-manifest.json');ev=j(a.supplement/'event-supplement-audit.json')
    out=dict(window=r['requested_window'],scored_window=r['scored_window'],scored_dates=r['scored_dates'],scored_candidates=r['scored_candidates'],
             coverage=coverage,missing_by_field=dict(miss),changed_feature_values=dict(diff),lost_nonnull_field_values=dict(lost),old_coverage=j(a.old/'coverage.json')['nonnull_by_field'],new_coverage=j(a.new/'coverage.json')['nonnull_by_field'],
             vendor={k:man[k] for k in ['start','end','expected_days','completed_days','rows','prior_ohlcv_mismatch','old_missing_from_new','new_missing_from_old','missing_or_zero_amount','dates_and_sha256_digest']},
             events=dict(targets=ev['targets'],days=ev['days'],counts=ev['counts']),old=dict(account=oe['overall'],yearly=oe['years'],top2=b['realized_top2'],vs_pool=b['eventual_versus_pool']),
             new=dict(account=ne['overall'],yearly=ne['years'],top2=r['realized_top2'],strict=r['strict_top2'],delayed_seats=r['delayed_seats'],open_positions=len(ne['asof_open_positions']),
                      vs_pool=r['eventual_versus_pool'],by_rank={k:{**v,'median_closed':med[k]} for k,v in r['realized_by_rank'].items()}),
             features_sha256=r['features_sha256'],labels_sha256=r['outcomes_sha256'],current_fit={k:{q:m[q] for q in ['observations','dates','first_signal','last_signal','last_label_available']} for k,m in cur['fits'].items()})
    paired=a.new/'old-new-comparison.json'
    if paired.is_file():
        q=j(paired)
        out['paired_old_new']={'ranking_changes':q['overall']['ranking_changes'],'equal_top2':q['overall']['paired']['equal_top2'],'bootstrap':q['protocol']['boot']}
    if a.complete_training:
        h=j(a.complete_training/'backtest.json');he=j(a.complete_training/'equity-actual-exit.json');hf=j(a.complete_training/'postclose-weights.json')
        assert h['outcomes_sha256']==r['outcomes_sha256'] and h['features_sha256']==r['features_sha256'] and h['scored_candidates']==r['scored_candidates']
        out['complete_cases_only_fit']={'rule':h['training_subset'],'account':he['overall'],'yearly':he['years'],'top2':h['realized_top2'],
            'vs_pool':h['eventual_versus_pool'],'profit_fit_n':hf['fits']['profit_if_filled']['observations'],'primary_rank1_2':{k:h['realized_by_rank'][k] for k in ('1','2')}}
    (o/'metrics.json').write_text(enc(out));chart(o/'equity.svg',oe['daily'],ne['daily'])
    # Keep a local, shareable pack of derived rank/order schedules and monthly weights.
    with zipfile.ZipFile(a.new/'daily-results.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
        for n in ['full-rankings.jsonl.gz','schedule-actual-exit.jsonl','schedule.jsonl','monthly-weights.json','equity-actual-exit.json','postclose-weights.json','postclose-rankings.json']:
            z.write(a.new/n,n)
    print(enc({k:out[k] for k in ['coverage','missing_by_field','vendor','current_fit']}))
    print(enc(out['new']['account']),enc(out['new']['top2']),enc(out['new']['vs_pool']))

if __name__=='__main__':main()
