"""Freeze the fixed 50/50 research list for an entire D-close cohort, or settle it."""
from __future__ import annotations
import argparse
from datetime import datetime,timedelta,timezone
import hashlib
import json
import math
from pathlib import Path

import joblib
from .gate_v2 import _read
from .models import day,quarter
from .profit_v2 import infer_day
from .score_day import infer
from .exit_policy import planned_exit_fields
from .shadow_v2 import _digest,settle,write_once

CST=timezone(timedelta(hours=8))

def make_list(d,sessions,pool,rows,v1,v2,clock=None):
    if not sessions or sessions!=sorted(set(sessions)) or d not in sessions:
        raise ValueError('Expected ordered distinct exchange sessions including D')
    for s in sessions:day(s)
    i=sessions.index(d)
    if len(sessions)<i+3:raise ValueError('Missing T or planned exit session')
    t,u=sessions[i+1:i+3]
    now=clock or datetime.now(CST)
    if now.tzinfo is None:raise ValueError('A timezone-aware creation time is required')
    stamp=now.astimezone(CST);local=stamp.strftime('%Y%m%d%H%M')
    if local<d+'1500':raise ValueError('D has not closed')
    codes=pool['codes']
    if pool['date']!=d or not codes or len(set(codes))!=len(codes):raise ValueError('Invalid independent first-board list')
    rows=list(rows)
    if (len(rows)!=len(codes) or {r['ts_code'] for r in rows}!=set(codes)
        or any(r['date']!=d or set(r)-{'date','ts_code','name','features'} for r in rows)):
        raise ValueError('Require identical complete cohort and D-only observation schema')
    for b in (v1,v2):
        start=b['first_eligible_signal'];last=b['latest_training_label']
        if not day(last)<day(start)<=day(d) or quarter(day(d))!=b['quarter'] or quarter(day(start))!=b['quarter']:
            raise ValueError('Training chronology or frozen quarter mismatch')
    one=[dict(r,features={k:r['features'][k] for k in v1['features']}) for r in rows]
    a={r['ts_code']:r for r in infer(v1,one,d)}
    b={r['ts_code']:r for r in infer_day(v2,rows,d,expected_pool_size=len(codes))}
    names={r['ts_code']:r.get('name') for r in rows}
    if set(a)!=set(codes) or set(b)!=set(codes):raise ValueError('Incomplete model output')
    results=[]
    for c in sorted(codes):
        x,y=a[c],b[c];score=(x['order_score']+y['order_score'])/2
        if not math.isfinite(score):raise ValueError('Non-finite score')
        results.append(dict(ts_code=c,name=names[c],order_score=score,v1_score=x['order_score'],v2_score=y['order_score'],
                            v1_promotion_rank=x['promotion_rank'],v2_promotion_rank=y['promotion_rank']))
    results.sort(key=lambda r:(-r['order_score'],r['ts_code']))
    for k,r in enumerate(results,1):
        r.update(profit_rank=k,selected_for_research=(k<=2 and r['order_score']>0))
    return dict(schema='dc30-exit-list-v1',mode='RESEARCH_ONLY',method='fixed_50_50_positive_top2',
                default_model_changed=False,signal_date=d,planned_entry=t,planned_exit=u,**planned_exit_fields(u),pool_size=len(codes),
                roundtrip_cost_fraction=.0045,selected_count=sum(r['selected_for_research'] for r in results),
                created_at=stamp.isoformat(timespec='seconds'),timing='CAPTURED_BEFORE_ENTRY' if local<t+'0915' else 'HISTORICAL_REPLAY',
                latest_training_labels=[v1['latest_training_label'],v2['latest_training_label']],
                rows=results)

def settle_list(frozen,ledger,asof):
    if frozen.get('schema')!='dc30-exit-list-v1':raise ValueError('Wrong freeze')
    day(asof)
    if asof<frozen['signal_date']:raise ValueError('Settlement before D')
    # Adapt the frozen selection to the shared settlement engine's input contract.
    temp=dict(frozen,schema='dc30-shadow-v2.1',rows=[dict(r,eligible_trade=r['selected_for_research']) for r in frozen['rows']])
    out=settle(temp,ledger,asof,'gated')
    out.update(schema='dc30-exit-settlement-v1',arm=frozen['method'],freeze_sha256=_digest(frozen))
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);sp=p.add_subparsers(dest='cmd',required=True)
    f=sp.add_parser('freeze')
    for k in ['v1','v2','input','calendar','pool','out']:f.add_argument('--'+k,type=Path,required=True)
    f.add_argument('--date',required=True)
    s=sp.add_parser('settle')
    for k in ['freeze','ledger','out']:s.add_argument('--'+k,type=Path,required=True)
    s.add_argument('--as-of',required=True)
    a=p.parse_args()
    if a.cmd=='freeze':
        # Read joblib only from trusted local training runs.
        res=make_list(a.date,json.loads(a.calendar.read_bytes()),json.loads(a.pool.read_bytes()),_read(a.input),
                      joblib.load(a.v1),joblib.load(a.v2))
        res['input_sha256']={k:hashlib.sha256(getattr(a,k).read_bytes()).hexdigest() for k in ('v1','v2','input','calendar','pool')}
    else:res=settle_list(json.loads(a.freeze.read_bytes()),_read(a.ledger),a.as_of)
    write_once(a.out,res)
    print(a.out)

if __name__=='__main__':main()
