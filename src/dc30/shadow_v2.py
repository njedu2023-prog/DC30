"""Freeze a full conditional-v2 D-close shadow ranking or independently mark its outcomes."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import joblib
from .exit_policy import planned_exit_fields, exit_evidence_matches
from .gate_v2 import _read,apply_gate,order_outcome,parse_date
from .profit_v2 import infer_day

def _digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def write_once(path,payload):
    data=json.dumps(payload,ensure_ascii=False,allow_nan=False,indent=2)+'\n'
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf8') as f: f.write(data)

def freeze(bundle,model_digest,inputs,state,d,buy_date,exit_date,expected,now=None):
    if not parse_date(d)<parse_date(buy_date)<parse_date(exit_date):
        raise ValueError('D, T and planned T+1 must be ordered exchange sessions')
    if not bundle.get('latest_training_label') or bundle['latest_training_label']>=d:
        raise ValueError('Future model training labels')
    # Explicitly strip all non-D data from the inference contract.
    features=[{'date':r['date'],'ts_code':r['ts_code'],'name':r.get('name'),'features':r['features']}
              for r in inputs if r['date']==d]
    ranks=infer_day(bundle,features,d,expected_pool_size=expected)
    names={r['ts_code']:r['name'] for r in features}
    ranks=[dict(apply_gate(row,state),name=names[row['ts_code']]) for row in ranks]
    now=now or datetime.now(timezone(timedelta(hours=8)))
    stamp=now.astimezone(timezone(timedelta(hours=8)))
    stamp_local=stamp.strftime('%Y%m%d%H%M')
    if stamp_local<d+'1500':raise ValueError('Signal day has not closed')
    before=stamp_local<buy_date+'0915'
    return dict(schema='dc30-shadow-v2.1',model_variant='conditional_v2',mode='SHADOW_ONLY',signal_date=d,
                planned_entry=buy_date,planned_exit=exit_date,**planned_exit_fields(exit_date),created_at=stamp.isoformat(timespec='seconds'),
                timing='CAPTURED_BEFORE_ENTRY' if before else 'HISTORICAL_REPLAY',
                training_labels_through=bundle['latest_training_label'],model_sha256=model_digest,
                features_sha256=_digest(sorted(features,key=lambda r:r['ts_code'])),gate_state_sha256=_digest(state),
                gate_state=state,pool_size=len(ranks),selected_count=sum(r['eligible_trade'] for r in ranks),
                decision='SHADOW_WATCH' if any(r['eligible_trade'] for r in ranks) else 'NO_TRADE',rows=ranks)

def _ledger_event(r):
    """Accept normalized ledger rows and the single-source label builder's panel."""
    if 'outcome' not in r:
        return r
    o=r['outcome']
    if o.get('date')!=r['date'] or o.get('ts_code')!=r['ts_code']:
        raise ValueError('Outcome identity disagrees with its panel row')
    return dict(date=r['date'],ts_code=r['ts_code'],T=o['T'],U=o['U'],
                fill_label=o['filled'],fill_known_date=o['T'] if o['filled'] is not None else None,
                exit_date=o.get('exit_date'),exit_bar_end=o.get('exit_time'),
                planned_exit_clock=o.get('planned_exit_clock'),net_return=o.get('net_return'))

def settle(frozen,ledger,as_of,arm='gated'):
    if arm not in ('gated','raw-positive','full-top10','cash'):
        raise ValueError('Unknown shadow portfolio')
    parse_date(as_of); d=frozen['signal_date']
    if frozen.get('schema')!='dc30-shadow-v2.1' or as_of<d:raise ValueError('Wrong freeze or cutoff date')
    plan=planned_exit_fields(frozen['planned_exit'])
    rows=[_ledger_event(r) for r in ledger if r['date']==d]
    ix={r['ts_code']:r for r in rows}
    if len(ix)!=len(rows):raise ValueError('Duplicate ledger event')
    out=[];net=[]
    for r in frozen['rows']:
        c=r['ts_code']
        selected=(r['eligible_trade'] if arm=='gated' else
                  r['profit_rank']<=10 and r['order_score']>0 if arm=='raw-positive' else
                  r['profit_rank']<=10 if arm=='full-top10' else False)
        if not selected: continue
        ev=ix.get(c); status='MISSING_LEDGER_EVENT' if ev is None and as_of>=frozen['planned_entry'] else 'PENDING_ENTRY'; realized=None; when=None
        if ev is not None:
            if ev.get('T')!=frozen['planned_entry'] or ev.get('U')!=frozen['planned_exit']:
                raise ValueError('Execution calendar disagrees with frozen signal')
            outcome=order_outcome(ev)
            if outcome is not None and outcome[0]<=as_of:
                if ev['fill_label']==1 and not exit_evidence_matches(ev,frozen['planned_exit']):
                    status='UNVERIFIED_EXIT_POLICY'
                else:
                    when,realized=outcome
                    status='CLOSED' if ev['fill_label']==1 else 'NO_FILL'
            elif ev.get('fill_label')==1 and ev.get('fill_known_date')<=as_of:
                status='OPEN_PENDING_EXIT'
        if realized is not None:net.append(realized)
        out.append(dict(ts_code=c,profit_rank=r['profit_rank'],status=status,date_known=when,net_per_order=realized))
    return dict(schema='dc30-shadow-settlement-v2.1',signal_date=d,as_of_market_close=as_of,**plan,
                freeze_sha256=_digest(frozen),arm=arm,mode='SIMULATED_EXECUTION_ONLY',rows=out,
                selected=len(out),closed=sum(v['status']=='CLOSED' for v in out),known_slots=len(net),
                average_net_per_known_order=sum(net)/len(net) if net else None)

def main():
    p=argparse.ArgumentParser(description=__doc__);sp=p.add_subparsers(dest='cmd',required=True)
    f=sp.add_parser('freeze')
    for k in ('model','input','gate-states','out'):f.add_argument('--'+k,required=True,type=Path)
    for k in ('date','buy-date','exit-date'):f.add_argument('--'+k,required=True)
    f.add_argument('--expected-count',required=True,type=int)
    s=sp.add_parser('settle')
    for k in ('freeze','ledger','out'):s.add_argument('--'+k,required=True,type=Path)
    s.add_argument('--as-of',required=True)
    s.add_argument('--arm',choices=('gated','raw-positive','full-top10','cash'),default='gated')
    a=p.parse_args()
    if a.cmd=='freeze':
        state=json.loads(a.gate_states.read_bytes())[a.date]
        b=joblib.load(a.model) # only use self-trained or otherwise trusted artifacts
        result=freeze(b,hashlib.sha256(a.model.read_bytes()).hexdigest(),_read(a.input),state,
                      a.date,a.buy_date,a.exit_date,a.expected_count)
    else: result=settle(json.loads(a.freeze.read_bytes()),_read(a.ledger),a.as_of,a.arm)
    write_once(a.out,result)
    print(a.out)

if __name__=='__main__':main()
