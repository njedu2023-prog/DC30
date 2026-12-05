"""Prospective-only, day-balanced correction of three already-frozen D-day rankings."""
import json,hashlib
from pathlib import Path
import numpy as np
def checksum(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def design(rows):
    n=len(rows)
    if not n:return np.empty((0,4))
    cols=[]
    for k in ('old_rank','new_rank','promotion_rank'):
        a=[r[k] for r in rows]
        if sorted(a)!=list(range(1,n+1)):raise ValueError('invalid frozen rank')
        cols.append(1-(np.array(a)-1)*2/max(n-1,1))
    x=np.column_stack(cols+[cols[0]*cols[2]])
    return x-x.mean(axis=0)
def observations(book,d):
    out=[]
    for f in sorted(book.glob('*/freeze.json')):
        if f.parent.name>=d:continue
        z=json.loads(f.read_bytes());rows=z['rows'];n=len(rows)
        if not n:continue
        eligible=[]
        for p in sorted((f.parent/'settlements').glob('*.json')):
            r=json.loads(p.read_bytes())
            if r['asof']>=d or not r.get('verified_U') or r['verified_U']>r['asof']:continue
            if r['D']!=z['D'] or r['freeze_sha256']!=checksum(f):raise ValueError('receipt signature mismatch')
            rr={u['ts_code']:u for u in r['rows']}
            if len(r['rows'])!=len(rr) or set(rr)!={v['ts_code'] for v in rows}:raise ValueError('partial cohort')
            if not all(u['status'] in ('CLOSED','NO_FILL') and u['net_return'] is not None for u in rr.values()):continue
            y=np.array([rr[v['ts_code']]['net_return'] for v in rows],float)
            if not np.all(np.isfinite(y)) or any(u['status']=='NO_FILL' and u['net_return']!=0 for u in rr.values()):raise ValueError('invalid outcome')
            eligible.append((r['asof'],p,y))
        if eligible:
            date,p,y=sorted(eligible,key=lambda z:z[0])[0]
            if not all(np.array_equal(a[2],y) for a in eligible):raise ValueError('conflicting settled outcomes')
            out.append((design(rows),y,dict(D=z['D'],asof=date,receipt=checksum(p))))
    return out
def fit(obs):
    prior=np.array([.005,0.,0.,0.]);beta=prior.copy();active=len(obs)>=20 and sum(len(y) for x,y,e in obs)>=500
    if active:
        A=sum(x.T@x/len(x) for x,y,e in obs)/len(obs)
        b=sum(x.T@(y-y.mean())/len(x) for x,y,e in obs)/len(obs)
        beta=np.linalg.solve(A+.25*np.eye(4),b+.25*prior)
    return dict(version='forward-full-pool-ridge-v1',active=active,weights=beta.tolist(),sessions=len(obs),slots=sum(len(y) for x,y,e in obs),receipts=[e for x,y,e in obs])
def apply(rows,model):
    scores=design(rows)@np.array(model['weights'])
    for k,i in enumerate(sorted(range(len(rows)),key=lambda i:(-scores[i],rows[i]['ts_code'])),1):
        rows[i].update(adaptive_rank=k,adaptive_score=float(scores[i]))
def assess(book,today):
    # Use the first 60 dates scored with actual calibrated parameters, in order.
    files=[];known=[]
    for f in sorted(book.glob('*/freeze.json')):
        z=json.loads(f.read_bytes())
        if z.get('adaptive_model',{}).get('active') and z['rows']:files.append((f,z))
    for f,z in files[:60]:
        new={r['ts_code'] for r in z['rows'] if r['adaptive_rank']<=2};old={r['ts_code'] for r in z['rows'] if r['old_rank']<=2}
        estimates=set()
        for p in (f.parent/'settlements').glob('*.json'):
            rec=json.loads(p.read_bytes())
            if rec['asof']>today or not rec.get('verified_U') or rec['asof']<rec['verified_U']:continue
            if rec['freeze_sha256']!=checksum(f):raise ValueError('mismatched receipt')
            vals={r['ts_code']:r['net_return'] for r in rec['rows']}
            if all(vals.get(c) is not None for c in new|old):estimates.add(tuple(float(np.mean([vals[c] for c in sorted(gr)])) for gr in (new,old)))
        if len(estimates)>1:raise ValueError('conflicting adaptive performance')
        if estimates:known.append(next(iter(estimates)))
    s=dict(active_dates=min(len(files),60),paired=len(known),mean_new=None,mean_old=None,gate='AWAIT_60_ACTIVE_PAIRED')
    if known:
        v=np.array(known);s.update(mean_new=float(v[:,0].mean()),mean_old=float(v[:,1].mean()))
    if len(known)==60:
        v[:,1]=v[:,0]-v[:,1];i=np.random.default_rng(1301).integers(0,60,(5000,12,1))
        low=np.quantile(v[((i+np.arange(5))%60).reshape(5000,60)].mean(axis=1),.025,axis=0)
        s.update(lower_bounds_net_and_increment=low.tolist(),gate='MANUAL_REVIEW' if min(low)>0 else 'NO_PROMOTION')
    return s
