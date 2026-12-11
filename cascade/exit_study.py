"""Post-freeze outcomes for DC30's full pool. Nothing in this module scores stocks."""
import argparse
import datetime as dt
import json
import math
from pathlib import Path
from . import forward_training as ft
from .daily import prove, save
from .ledger import _advance, _enter
from .exits import scheduled_clock
from .quotes import SourceQuotes, _bars
from .source import BJ, PREFIX, REPO, Source

VERSION = 'dc30.profit-exit-study.v1'
GRID = {f'{i//60:02}:{i%60:02}:00' for i in (*range(571,691), *range(781,901))}
SETS = {'profit10':'profit_rank','base10':'base_profit_rank','promotion10':'promotion_rank','pool':None}

def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (ValueError,TypeError):return None

def minute_keys(t,c):
    end=f'{t}/minute/1min/{c}.csv'
    return (f'data/raw/{t[:4]}/{end}',f'{PREFIX}/sessions/{end}',f'{PREFIX}/research_t/{end}')

def minute_stats(t,c,entry,main,archive):
    blobs={};seen={};invalid=False
    for repo,k in zip((main,archive,archive),minute_keys(t,c)):
        if k not in repo.index:continue
        repo.read(k);blobs[k]=repo.index[k]
        for tm,r in _bars(repo.path/k,t,c).items():
            if tm not in GRID and tm!='09:30:00':continue
            v=tuple(num(r.get(x)) for x in ('open','high','low','close','vol')) if r else None
            if (v is None or None in v or v[4]<0 or (v[4]>0 and not 0<v[2]<=min(v[0],v[3])<=max(v[0],v[3])<=v[1])
                or (tm in seen and v!=seen[tm])):invalid=True
            seen[tm]=v
    count=len(GRID&seen.keys())
    state='CONFLICT_OR_INVALID' if invalid else 'COMPLETE' if count==len(GRID) else 'PARTIAL' if blobs else 'MISSING'
    active=[v for v in seen.values() if v and v[4] and v[4]>0] if state=='COMPLETE' else []
    return dict(status=state,minutes=count,expected=len(GRID),blobs=blobs,
                high_from_entry=max(v[1] for v in active)/entry-1 if active and entry else None,
                low_from_entry=min(v[2] for v in active)/entry-1 if active and entry else None)

def final_exit(q,t,u,code,clock,asof):
    order=dict(T=t,U=u,code=code,planned_exit_clock=clock)
    pos=_enter(order,q,t)
    while pos and pos['mark'] is not None and order['status']!='CLOSED':
        nxt=q.next_session(pos['last'])
        if not nxt or nxt>asof:break
        _advance(pos,q,nxt)
    return order

def observation(day,r,e,q,main,arc,asof):
    t,u,c=day['T'],day['U'],r['code']
    out={k:r.get(k) for k in ('code','name','profit_rank','base_profit_rank','promotion_rank','profit_score','promotion_probability')}
    out.update(maturity_status=e['status'],maturity_reason=e['reason'],maturity_net=e.get('net_return'),
               final_status=e['status'],reason=e['reason'],exit_date=e.get('sell_date'),exit_time=e.get('sell_time'),
               exit_price=e.get('sell_price'),filled_net=e.get('net_return'),seat_net=e.get('net_return'),
               entry_price=e.get('buy_price'),t_minutes=None,entry_to_t_close=None,overnight=None,u_open_to_exit=None)
    if e['status']=='NO_FILL':out['seat_net']=0.0
    if not t or t>asof:return out
    entry=num(e.get('buy_price'));out['t_minutes']=minute_stats(t,c,entry,main,arc)
    td,_=q._rows(t,c);tc=num(td.get('close'))
    if tc and entry:out['entry_to_t_close']=tc/entry-1
    if not u or u>asof:return out
    if e['status']=='DEFERRED':
        order=final_exit(q,t,u,c,scheduled_clock(day,u),asof)
        out['roll_evidence']=order.get('exit_evidence',{})
        if order['status']=='CLOSED':
            out.update(final_status='SETTLED',filled_net=order['net_return'],seat_net=order['net_return'],
                       exit_date=order['sell_date'],exit_time=order['sell_time'],exit_price=order['sell_price'])
        elif order['status']!='HELD_BLOCKED':
            out.update(final_status='EXIT_UNKNOWN')
        out['reason']=order.get('reason')
    ud,_=q._rows(u,c);op,ref=num(ud.get('open')),num(ud.get('pre_close'))
    if entry and op and op>0 and ref and ref>0:out['overnight']=op/ref-1
    if out['exit_date']==u and op and op>0:out['u_open_to_exit']=out['exit_price']/op-1
    return out

def average(v):return sum(v)/len(v) if v else None

def stats(rows):
    closed=[r for r in rows if r['final_status']=='SETTLED']
    known=[r['seat_net'] for r in rows if r['seat_net'] is not None]
    nofill=sum(r['final_status']=='NO_FILL' for r in rows)
    legs=('entry_to_t_close','overnight','u_open_to_exit')
    matched=[r for r in closed if all(r.get(k) is not None for k in legs)]
    return dict(n=len(rows),closed=len(closed),positive=sum(r['filled_net']>0 for r in closed),
                no_fill=nofill,deferred=sum(r['final_status']=='DEFERRED' for r in rows),
                unknown=len(rows)-len(known),seat_mean=average(known) if len(known)==len(rows) else None,
                closed_mean=average([r['filled_net'] for r in closed]),matched=len(matched),
                legs={k:average([r[k] for r in matched]) for k in legs})

def groups(rows):
    return {key:stats([r for r in rows if col is None or (r.get(col) is not None and r[col]<=10)]) for key,col in SETS.items()}

def signature(day,ex,main,arc,q,asof,limit):
    t,u=day['T'],day['U'];seen={}
    for r in day['rows']:
        c=r['code']
        if t and t<=asof:
            seen.update(q.evidence(t,c));seen.update({k:repo.index[k] for repo,k in zip((main,arc,arc),minute_keys(t,c)) if k in repo.index})
        if u and u<=asof:seen.update(q.evidence(u,c))
        if c in limit:
            for d in q.sessions:
                if u<=d<=min(asof,limit[c] or asof):seen.update(q.evidence(d,c,True))
    calendar=sorted((k,v) for k,v in q.calendar.items() if u and u<=k<=min(asof,max((v or asof for v in limit.values()),default=u)))
    return ft.digest([VERSION,ft.digest(day),ex['input_fingerprint'],ex['rows'],seen,calendar,
                      bool(t and t<=asof),bool(u and u<=asof)])

def refresh(data,main,arc,stamp):
    q=SourceQuotes(main,arc);root=data/'exit-study';idx=root/'index.json'
    training=ft.read(data/'forward-training/index.json');asof=training['as_of']
    if stamp.astimezone(BJ).strftime('%Y%m%d')<asof:raise ValueError('cutoff after observation')
    prev={x['D']:x for x in ft.read(idx)['days']} if idx.exists() else {};days=[]
    for f in training['days']:
        d=f['D'];day=ft.read(data/'days'/(d+'.json'))
        if d<'20261207' or not day['forward'] or day['status'] not in ('READY','EMPTY'):continue
        prove(day['rows'],d);ex=ft.read(data/'exits'/(d+'.json'));by={r['code']:r for r in ex['rows']}
        if ((d,day['T'],day['U'])!=(ex['D'],ex['T'],ex['U']) or q.schedule(d)!=(day['T'],day['U'])
            or ex.get('exit_clock') != scheduled_clock(day,day['U'])
            or ex['as_of']>asof or len(by)!=len(ex['rows']) or set(by)!={r['code'] for r in day['rows']}):raise ValueError('unmatched cohort')
        old=prev.get(d,{});deferred={c:old.get('roll',{}).get(c) for c,e in by.items() if e['status']=='DEFERRED'}
        sig=signature(day,ex,main,arc,q,asof,deferred)
        if old.get('signature')==sig:
            days.append(dict(old,exit_clock=ex['exit_clock']));continue
        rows=[observation(day,r,by[r['code']],q,main,arc,asof) for r in day['rows']]
        roll={r['code']:r['exit_date'] for r in rows if r['maturity_status']=='DEFERRED'}
        sig=signature(day,ex,main,arc,q,asof,roll)
        doc=dict(schema=VERSION,D=d,T=day['T'],U=day['U'],model=day['model_version'],frozen_hash=ft.digest(day),
                 frozen_at=day['frozen_at'],feature_origin=f['origin'],as_of=asof,observed_at=stamp.isoformat(),
                 upstream=REPO,main_sha=main.head,archive_sha=arc.head,maturity_report_sha256=ft.digest(ex),
                 exit_clock=ex['exit_clock'],round_trip_cost=ex['round_trip_cost'],simulation_only=True,rows=rows)
        sha=ft.digest(doc);path=f'{d}-{sha[:20]}.json';ft.immutable(root/path,doc,save)
        rev=dict(path=path,sha256=sha,observed_at=doc['observed_at'],as_of=asof)
        days.append(dict(D=d,T=day['T'],U=day['U'],signature=sig,roll=roll,exit_clock=ex['exit_clock'],revisions=[*old.get('revisions',[]),rev],
                         origin=f['origin'],model=doc['model'],groups=groups(rows),
                         t_complete=sum((r['t_minutes'] or {}).get('status')=='COMPLETE' for r in rows)))
    save(idx,dict(schema=VERSION,as_of=asof,days=days))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--upstream',type=Path,required=True);p.add_argument('--archive',type=Path,required=True);p.add_argument('--data',type=Path,default=Path('docs/data'))
    a=p.parse_args();refresh(a.data,Source(a.upstream),Source(a.archive),dt.datetime.now(BJ))
    from .shadow_review import refresh as review
    review(a.data)
    from .model import load_model
    from .profit_research import refresh_research
    dates=ft.read(a.data/'history.json')['dates']
    stamp=ft.read(a.data/'forward-training/index.json')['as_of']
    verification=ft.read(a.data/'promotion.json')
    if verification['as_of']!=stamp:raise ValueError('research evidence cutoff mismatch')
    refresh_research([ft.read(a.data/'days'/(d+'.json')) for d in dates],load_model(),stamp,
                     a.data,save=save,promotion=verification)
