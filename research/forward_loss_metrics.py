"""Read-only DC30 research diagnostics for frozen paper comparisons. No quote fetching."""
import argparse, collections, csv, gzip, hashlib, json, statistics
from pathlib import Path
def avg(v): return statistics.fmean(v) if v else None
def js(p): return json.loads(Path(p).read_bytes())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def check(q, msg):
    if not q: raise ValueError(msg)
def report_book(folders, asof):
    """Evaluate latest available receipt per D; never fill missing returns with zeros."""
    daily=[]; pending=[]
    for base in sorted(map(Path,folders)):
        freeze=base/'freeze.json';f=js(freeze)
        check(f['timing']=='PRE_ENTRY' and f['schema']=='dc30.forward-loss.freeze.v1','not a prospective freeze')
        d=f['D'];pending.append(d)
        rs=[]
        for p in (base/'settlements').glob('*.json'):
            r=js(p)
            check(r['D']==d and r['freeze_sha256']==sha(freeze),'receipt/freeze mismatch')
            if r['asof']<=asof:rs.append((r['asof'],p,r))
        if not rs: continue
        latest=max(x[0] for x in rs)
        candidates=[(p,r) for a,p,r in rs if a==latest]
        # Same-day independent vintages are not chronologically ordered by filename.
        # Refuse divergent valuations until a specific authoritative receipt is selected.
        def signature(r):return (r.get('T'),r.get('U'),tuple(sorted((x['ts_code'],x['old_rank'],x['new_rank'],x['status'],x['net_return']) for x in r['rows'])))
        check(len({signature(r) for p,r in candidates})==1,'conflicting same-asof receipts')
        _,r=candidates[0]
        cohort={x['ts_code']:(x['old_rank'],x['new_rank']) for x in f['rows']};codes={x['ts_code']:x for x in r['rows']}
        check(len(cohort)==len(f['rows'])==len(codes)==len(r['rows']) and set(codes)==set(cohort),'incomplete or duplicate cohort')
        for c,row in codes.items():check(cohort[c]==(row['old_rank'],row['new_rank']),'frozen rank changed')
        if not r.get('U') or latest<r['U']: continue
        pending.pop()
        k=min(2,len(codes));u={key:{c for c,x in codes.items() if x[key+'_rank']<=k} for key in ('old','new')}
        check(k and len(u['old'])==len(u['new'])==k,'rank gaps or empty cohort')
        y={c:x['net_return'] for c,x in codes.items()}
        for x in codes.values():
            if x['status']=='NO_FILL':check(x['net_return']==0,'bad no-fill return')
            elif x['status']=='CLOSED':check(x['net_return'] is not None,'closed without return')
            else:check(x['net_return'] is None,'pending or unknown cannot carry a return')
        a={nm:avg([y[c] for c in group]) if all(y[c] is not None for c in group) else None for nm,group in u.items()}
        plus=u['new']-u['old'];minus=u['old']-u['new']
        delta=(sum(y[c] for c in plus)-sum(y[c] for c in minus))/k if all(y[c] is not None for c in plus|minus) else None
        daily.append(dict(D=d,asof=latest,old=a['old'],new=a['new'],slots=k,known={key:sum(y[c] is not None for c in group) for key,group in u.items()},changed=bool(plus),identified_delta=delta))
    check(len({r['D'] for r in daily}|set(pending))==len(folders),'duplicate signal dates')
    pairs=[d for d in daily if d['old'] is not None and d['new'] is not None]
    changes=[d for d in daily if d['changed'] and d['identified_delta'] is not None]
    return dict(asof=asof,prospective_freezes=len(folders),pending_dates=pending,at_or_past_planned_exit_days=len(daily),
                paired_dates=len(pairs),mean_old_on_paired=avg([d['old'] for d in pairs]),mean_new_on_paired=avg([d['new'] for d in pairs]),
                mean_delta_on_paired=avg([d['new']-d['old'] for d in pairs]),changed_pairs_with_identified_delta=len(changes),
                mean_delta_on_identified_changes=avg([d['identified_delta'] for d in changes]),daily=daily)
def first_leg(history,panel,vintage,fee=.0045):
    """Known T-open-to-close leg and paired residual break-even. Not an estimate of U returns."""
    ranks=js(history);meta=js(vintage/'manifest.json');check(meta['upstream']=='njedu2023-prog/a-share-top3-data','wrong upstream')
    events={}
    with gzip.open(panel,'rt') as f:
        for line in f:
            row=json.loads(line)
            if row['date'] in ranks:events[row['date'],row['ts_code']]=row['outcome']
    cache={}
    def leg(d,c):
        e=events[d,c];t=e.get('T')
        if e['filled'] is False:return (0.,0.,0.)
        if e['filled'] is not True or not t:return None
        if t not in cache:
            p=vintage/'data/raw'/t[:4]/t/'daily.csv';proof=meta['dates'].get(t,{}).get('files',{}).get('daily.csv')
            if not proof:return None
            buf=p.read_bytes();check(hashlib.sha1(b'blob '+str(len(buf)).encode()+b'\0'+buf).hexdigest()==proof['git_blob_sha'],'dated quote hash mismatch')
            with p.open(encoding='utf-8-sig') as f:rec=[z for z in csv.DictReader(f) if z['trade_date']==t]
            cache[t]={r['ts_code']:r for r in rec};check(len(cache[t])==len(rec),'duplicate quotes')
        z=cache[t].get(c)
        if not z:return None
        op,cl=float(z['open']),float(z['close']);check(op>0 and cl>0 and abs(op-e['entry_price'])<1e-6,'entry did not reconcile')
        factor=cl/op;return(factor-1.-fee,factor,1.)
    arms=('old','new','two_branch');days=[]
    for d,cols in sorted(ranks.items()):
        if d>'20261202': continue  # final two signals did not reach planned U at history close
        slots={k:[leg(d,c) for c in cols[k]] for k in arms}
        if not all(len(x)==2 and None not in x for x in slots.values()):continue
        row={k:[avg([x[j] for x in slots[k]]) for j in range(3)] for k in arms}
        days.append((d,row))
    out={}
    for name,period in [('all',days),('from_october',[x for x in days if x[0]>='20261001'])]:
        dic={}
        for k in arms:
            a=avg([r[k][0] for d,r in period]);b=avg([r[k][1] for d,r in period]);ff=avg([r[k][2] for d,r in period])
            dic[k]=dict(first_leg_after_full_roundtrip_charge=a,capital_at_T_close_per_seat=b,filled_share=ff,
                        gross_T_close_to_exit_needed_for_break_even=-a/b if b else None)
        out[name]=dict(first=period[0][0] if period else None,last=period[-1][0] if period else None,common_days=len(period),arms=dic)
    return dict(returns='fractions; descriptive counterfactual T-close mark, no T-sale or U execution assumed; overnight break-even is cost-inclusive and value-weighted on T close',data_head=meta['head'],inputs_sha256=dict(ranks=sha(history),panel=sha(panel)),periods=out)
if __name__=='__main__':
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True)
    a=s.add_parser('first-leg')
    for k in ('history','panel','vintage'):a.add_argument('--'+k,type=Path,required=True)
    b=s.add_parser('book');b.add_argument('--asof',required=True);b.add_argument('folders',nargs='+',type=Path)
    for a in (a,b):a.add_argument('--out',type=Path)
    ns=p.parse_args()
    out=first_leg(ns.history,ns.panel,ns.vintage) if ns.cmd=='first-leg' else report_book(ns.folders,ns.asof)
    content=json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    if ns.out:ns.out.write_text(content,encoding='utf8')
    else:print(content,end='')
