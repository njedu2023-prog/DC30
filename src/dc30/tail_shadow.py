"""Write-once shadow comparison of a frozen D list with the downside veto; never places orders."""
from __future__ import annotations
import argparse
import gzip
import hashlib
import json
import math
from datetime import datetime
from pathlib import Path

from .exit_list import CST, settle_list
from .models import day, quarter
from .exit_policy import planned_exit_fields
from .shadow_v2 import _digest, write_once

RULE='bad_risk_q80_cash_no_refill_v1'

def screen(values):
    """Nearest-rank threshold over the entire D cohort; None means no veto."""
    if len(values)<5 or any(not v['ready'] for v in values):return None
    a=sorted(r['p_bad'] for r in values)
    if a[0]==a[-1]:return None
    return a[(4*len(a)+4)//5-1]

def freeze(b,risks,latest_label,clock=None):
    if b.get('schema')!='dc30-exit-list-v1' or b.get('method')!='fixed_50_50_positive_top2' or b.get('mode')!='RESEARCH_ONLY':
        raise ValueError('Expected the unchanged, frozen 50/50 benchmark')
    d,t,u=(b[k] for k in ('signal_date','planned_entry','planned_exit'))
    if not day(d)<day(t)<day(u) or (latest_label is not None and not day(latest_label)<day(d)):
        raise ValueError('Invalid frozen model or trading dates')
    base=b['rows'];rows=list(risks)
    codes={r['ts_code'] for r in base}
    if len(codes)!=len(base) or len(codes)!=b['pool_size'] or len(rows)!=len(base) or {r['ts_code'] for r in rows}!=codes:
        raise ValueError('Both pools must contain the very same unique securities')
    if any(x['profit_rank']!=i or not math.isfinite(x['order_score']) or
           x['selected_for_research']!=(i<=2 and x['order_score']>0) for i,x in enumerate(base,1)):
        raise ValueError('Inconsistent frozen benchmark ranking or selection')
    if base!=sorted(base,key=lambda x:(-x['order_score'],x['ts_code'])):raise ValueError('Invalid base order')
    for r in rows:
        if (r['date']!=d or type(r['ready'])!=bool or r['latest_label_date']!=latest_label or
            quarter(day(r['cutoff']))!=quarter(day(d)) or r['cutoff']>d or
            (latest_label>=r['cutoff'] if latest_label else r['ready'])):
            raise ValueError('Mixed dates, incorrect readiness or invalid training cutoff')
        p=r.get('p_bad')
        if p is None and not r['ready']:continue
        if isinstance(p,bool) or not isinstance(p,(int,float)) or not math.isfinite(p) or not 0<=p<=1:
            raise ValueError('Invalid conditional risk')
    if len({r['cutoff'] for r in rows})!=1:raise ValueError('Mixed forecast vintages')
    ix={r['ts_code']:r for r in rows};cut=screen(rows)
    marked=[]
    for old in base:
        r=ix[old['ts_code']];blocked=cut is not None and r['p_bad']>=cut
        chosen=old['selected_for_research']
        marked.append(dict(ts_code=old['ts_code'],name=old.get('name'),profit_rank=old['profit_rank'],baseline_order_score=old['order_score'],
                           p_bad_given_fill=r['p_bad'],above_or_at_risk_threshold=blocked,baseline_selected=chosen,
                           shadow_selected=chosen and not blocked,vetoed=chosen and blocked))
    now=clock or datetime.now(CST)
    if not now.tzinfo:raise ValueError('Missing timezone')
    stamp=now.astimezone(CST);local=stamp.strftime('%Y%m%d%H%M')
    base_when=datetime.fromisoformat(b['created_at'])
    if not base_when.tzinfo or stamp<base_when or local<d+'1500':raise ValueError('Cannot predate the D snapshot')
    if not any(r['ready'] for r in rows):status='UNTRAINED'
    elif cut is None:status='NO_CROSS_SECTIONAL_VETO'
    else:status='ACTIVE'
    return dict(schema='dc30-tail-shadow-v1',mode='RESEARCH_ONLY',rule=RULE,signal_date=d,planned_entry=t,planned_exit=u,**planned_exit_fields(u),
                created_at=stamp.isoformat(timespec='seconds'),timing='CAPTURED_BEFORE_ENTRY' if local<t+'0915' and b['timing']=='CAPTURED_BEFORE_ENTRY' else 'HISTORICAL_REPLAY',
                baseline_digest=_digest(b),latest_label_date=latest_label,quarter_start=rows[0]['cutoff'],
                pool_size=len(rows),risk_threshold=cut,risk_status=status,baseline_count=sum(r['baseline_selected'] for r in marked),
                shadow_count=sum(r['shadow_selected'] for r in marked),rows=marked)

def settle_pair(frozen,events,asof):
    if frozen.get('schema')!='dc30-tail-shadow-v1' or frozen.get('rule')!=RULE:raise ValueError('Invalid shadow list')
    # Settle only original frozen selections, using the same fills, costs, cash, and clocks in both arms.
    pool=[r for r in events if r['date']==frozen['signal_date']]
    out={}
    for name,k in [('baseline','baseline_selected'),('risk_veto','shadow_selected')]:
        adapted=dict(frozen,schema='dc30-exit-list-v1',method=name,rows=[
            dict(ts_code=r['ts_code'],profit_rank=r['profit_rank'],selected_for_research=r[k]) for r in frozen['rows']])
        result=settle_list(adapted,pool,asof)
        out[name]={k:v for k,v in result.items() if k in ('selected','closed','known_slots','average_net_per_known_order','rows')}
    return dict(schema='dc30-tail-settlement-v1',mode='SIMULATED_EXECUTION_ONLY',signal_date=frozen['signal_date'],
                asof=asof,freeze_digest=_digest(frozen),arms=out)

def records(p):
    with (gzip.open(p,'rt',encoding='utf8') if p.suffix=='.gz' else p.open(encoding='utf8')) as f:
        if p.name.endswith(('.json','.json.gz')):
            source=json.load(f)
            if not isinstance(source,list):raise ValueError('Expected a JSON array of rows')
            yield from source
            return
        for s in f:
            if s.strip():yield json.loads(s)

def main():
    p=argparse.ArgumentParser(description=__doc__);sp=p.add_subparsers(dest='cmd',required=True)
    f=sp.add_parser('freeze')
    for k in ('baseline','risk','model','features','audit','out'):f.add_argument('--'+k,required=True,type=Path)
    s=sp.add_parser('settle')
    for k in ('freeze','ledger','out'):s.add_argument('--'+k,required=True,type=Path)
    s.add_argument('--as-of',required=True)
    a=p.parse_args()
    if a.cmd=='freeze':
        audit=json.loads(a.audit.read_bytes())
        digests={k:hashlib.sha256(getattr(a,k).read_bytes()).hexdigest() for k in ('baseline','risk','model','features','audit')}
        if audit['mode']!='full' or audit['frozen_model_sha256']!=digests['model']:
            raise ValueError('Risk model does not match the full quarterly training audit')
        # The score rows must match independent inference from the same trusted local weights.
        import joblib
        from scripts.risk_downside_model import infer_day
        base=json.loads(a.baseline.read_bytes())
        observed=list(records(a.risk));obs=list(records(a.features))
        if any(set(row)-{'date','ts_code','name','features'} or row['date']!=base['signal_date'] for row in obs):
            raise ValueError('Risk input must be one complete D-only snapshot')
        model=joblib.load(a.model)
        if model['mode']!='full' or model['latest_label_date']!=audit['latest_label_date']:
            raise ValueError('Model vintage mismatch')
        recomputed=infer_day(model,obs,base['signal_date'],base['pool_size'])
        if sorted(observed,key=lambda r:r['ts_code'])!=sorted(recomputed,key=lambda r:r['ts_code']):
            raise ValueError('Supplied probabilities disagree with the frozen model and D-only features')
        res=freeze(base,observed,audit['latest_label_date'])
        if audit['cutoff']!=res['quarter_start']:raise ValueError('Training cutoff mismatch')
        res['source_sha256']=digests
    else:res=settle_pair(json.loads(a.freeze.read_bytes()),records(a.ledger),a.as_of)
    write_once(a.out,res)
    print(a.out)
if __name__=='__main__':main()
