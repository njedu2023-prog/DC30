"""Audit historical out-of-fold risk probabilities on all closed trades and baseline-selected trades."""
import argparse
from collections import defaultdict
import gzip,json,math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
R=ROOT/'研究结果'
DEFAULTS={
 'risk':R/'DC30尾部风险-20261204/risk.jsonl.gz',
 'trades':R/'DC30首板-20261204/模拟交易.jsonl.gz',
 'v1':R/'DC30首板盈1至盈10-20261204/continuous_predictions.jsonl.gz',
 'v2':R/'DC30条件盈利模型-20261204/predictions.jsonl.gz'}

def read(path):
    with gzip.open(path,'rt',encoding='utf8') as f:
        for s in f:
            if s.strip():yield json.loads(s)

def index(rows):
    ix={}
    for r in rows:
        k=(r['date'],r['ts_code'])
        if k in ix:raise ValueError('Duplicate stock/date')
        ix[k]=r
    return ix

def summarize(rows):
    rows=list(rows);n=len(rows)
    if not n:return {'n':0}
    return dict(n=n,events=sum(y for p,y,b in rows),average_risk=sum(p for p,y,b in rows)/n,
                observed_rate=sum(y for p,y,b in rows)/n,
                brier=sum((p-y)**2 for p,y,b in rows)/n,
                brier_past_frequency=sum((b-y)**2 for p,y,b in rows)/n)
def aggregate(risk,trades,a,b,asof):
    ix,e,av,bv=map(index,(risk,trades,a,b))
    if not ix.keys()==e.keys()==av.keys()==bv.keys():raise ValueError('Source universe mismatch')
    days=defaultdict(list)
    for key in ix:
        if key[0]<=asof:days[key[0]].append(key)
    groups=defaultdict(list)
    for d,keys in sorted(days.items()):
        s=lambda k:(av[k]['order_score']+bv[k]['order_score'])/2
        leaders=set(k for k in sorted(keys,key=lambda k:(-s(k),k[1]))[:2] if s(k)>0)
        for k in keys:
            f=ix[k];r=e[k]
            if not f['ready'] or r['status']!='CLOSED' or r['exit_date']>asof:continue
            if not d<r['T']<r['U']<=r['exit_date'] or not f['latest_label_date']<f['cutoff']<=d:
                raise ValueError('Invalid outcome or training dates')
            if r.get('delay_sessions') is None or r.get('delay_minutes_in_session') is None:raise ValueError('Unclassified delay')
            delay=r['delay_sessions']>0 or bool(r['delay_minutes_in_session'])
            loss=r['net_return']<=-.09
            for event,y in [('bad',delay or loss),('loss9',loss),('delay',delay)]:
                p,ref=f['p_'+event],f['base_'+event]
                if not (0<=p<=1 and 0<=ref<=1):raise ValueError('Invalid probability')
                for scope in (['all_closed','original_positive_two'] if k in leaders else ['all_closed']):
                    z=(p,int(y),ref);groups[(event,scope,'all')].append(z)
                    if event=='bad':
                        bucket='under10' if p<.1 else '10_to_20' if p<.2 else '20_to_30' if p<.3 else '30_or_more'
                        groups[(event,scope,bucket)].append(z)
    out={}
    for (event,scope,bucket),rs in sorted(groups.items()):out.setdefault(scope,{}).setdefault(event,{})[bucket]=summarize(rs)
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k,v in DEFAULTS.items():p.add_argument('--'+k,type=Path,default=v)
    p.add_argument('--as-of',default='20261204');p.add_argument('--out',type=Path,default=ROOT/'reports/20261204/tail-risk/calibration.json')
    a=p.parse_args();report=aggregate(*(read(getattr(a,k)) for k in ('risk','trades','v1','v2')),asof=a.as_of)
    a.out.write_text(json.dumps(dict(asof=a.as_of,groups=report,description='Only ready, realized filled proxies. Brier is mean squared probability error. Historical reference uses each forecast quarter matured training frequency. Fixed bins are absolute probability intervals.'),indent=2,allow_nan=False)+'\n')
