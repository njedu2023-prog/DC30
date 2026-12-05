"""D-close main-board market context and a fixed retrospective check for the 50/50 top two.
No production model, broker orders or next-session prices are used in the scoring rule.
Rebuild aggregate market tape with --quotes. Reuse a saved --tape for offline replays.
"""
import argparse,bisect,gzip,json,math,statistics
from collections import defaultdict
from pathlib import Path
import numpy as np

def load(p):
    with (gzip.open(p,'rt',encoding='utf8') if p.suffix=='.gz' else p.open(encoding='utf8')) as f:return json.load(f)
def records(p):
    with gzip.open(p,'rt',encoding='utf8') as f:return [json.loads(s) for s in f]
def save(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    data=(json.dumps(v,allow_nan=False,ensure_ascii=False,indent=1)+'\n').encode('utf8')
    p.write_bytes(gzip.compress(data,mtime=0) if p.suffix=='.gz' else data)
def tick(z):return int(round(z*100)) if z is not None else None
def tape(raw,end):
    cal=[d for d in load(raw/'cal.json') if d<=end];stock=load(raw/'basic.json')
    excl=[load(raw/'validation'/(f+'.json')) for f in ['st_by_day','name_st_by_day','delist_by_day']]
    prev=set();out={}
    for i,d in enumerate(cal):
        l={r['ts_code']:r for r in load(raw/'stk_limit'/(d+'.json.gz'))['rows']}
        excluded=set.union(*(set(x[d]) for x in excl)); universe=up=touch=0;sealed=set(); old=[]
        for r in load(raw/'daily'/(d+'.json.gz'))['rows']:
            c=r['ts_code']
            if c not in stock or c in excluded or (r['vol'] or 0)<=0 or c not in l:continue
            b=stock[c];listing=b['list_date']
            if b['market']!='主板' or not listing or listing>=d or (b['delist_date'] and b['delist_date']<d):continue
            if listing>='20230410' and i-bisect.bisect_left(cal,listing)<5:continue
            sl=l[c];ref=tick(sl['pre_close'] or r['pre_close']);hi=tick(sl['up_limit']);low=tick(sl['down_limit'])
            if not ref or hi!=max(ref+1,(11*ref+5)//10) or low!=max(1,min(ref-1,(9*ref+5)//10)):continue
            cl=tick(r['close']);hh=tick(r['high']);pc=tick(r['pre_close'])
            if not cl or not pc or not hh:continue
            universe+=1;up+=int(cl>pc);touch+=int(hh>=hi)
            if cl==hi:sealed.add(c)
            if c in prev:old.append(cl/pc-1)
        if not universe or len(sealed)>touch:raise ValueError('Inconsistent market observations at '+d)
        out[d]=dict(n=universe,up=up,touch=touch,sealed=len(sealed),prior_sealed_observed=len(old),
                    breadth=up/universe,seal_fraction=(len(sealed)+.5)/(touch+1),
                    prior_limit_followthrough=statistics.median(old) if old else None)
        prev=sealed
    return out

COLS=('breadth','seal_fraction','prior_limit_followthrough')
def fit(data,full):
    # Historical selected dates have unit weight, even when 2 positions were filled.
    # Penalize market slopes by lambda=1 and shrink the intercept with 40 neutral days.
    n=len(data); y=np.array([v[1] for v in data],float)
    if n<60:return dict(n=n,ready=False,intercept=0.,mean=[0.]*3,scale=[1.]*3,beta=[0.]*3)
    x=np.array([v[0] for v in data],float);mu=x.mean(axis=0);sd=x.std(axis=0);sd[sd<1e-9]=1.
    z=np.clip((x-mu)/sd,-5,5);inter=y.mean()*n/(n+40)
    beta=np.linalg.solve(z.T@z+n*np.eye(3),z.T@(y-y.mean())) if full else np.zeros(3)
    return dict(n=n,ready=True,intercept=float(inter),mean=mu.tolist(),scale=sd.tolist(),beta=beta.tolist())
def adjustment(model,x):
    if not model['ready'] or any(v is None for v in x):return 0.
    z=np.clip((np.asarray(x)-model['mean'])/model['scale'],-5,5)
    return min(0.,model['intercept']+float(z@model['beta']))
def quarter(d):return d[:4]+str((int(d[4:6])-1)//3+1)
def evaluate(tapes,aa,bb,events):
    def index(rs):
        out={(r['date'],r['ts_code']):r for r in rs}
        if len(out)!=len(rs):raise ValueError('duplicate security/date')
        return out
    a,b,e=[index(rs) for rs in (aa,bb,events)]
    if not a.keys()==b.keys()==e.keys():raise ValueError('Different ranked pools')
    by=defaultdict(list)
    for k in a:by[k[0]].append(k)
    if not set(by)<=set(tapes):raise ValueError('Missing market date')
    used=[];hist=[];folds=[];q=None
    for d,codes in sorted(by.items()):
        x=[tapes[d][c] for c in COLS];qq=quarter(d)
        if qq!=q:
            train=[(u[0],u[1]) for u in hist if u[2]<d];known=[u[2] for u in hist if u[2]<d]
            f,n=fit(train,True),fit(train,False);q=qq
            folds.append(dict(quarter=q,first_d=d,last_known=max(known) if known else None,market=f,intercept_only=n))
        score=lambda k:(a[k]['order_score']+b[k]['order_score'])/2
        first=sorted(codes,key=lambda k:(-score(k),k[1]))[:2]
        group=[k for k in first if score(k)>0];res=[];maturity=[]
        for k in group:
            v=e[k];sc=score(k)
            if v['fill_label']==0:ret=0.;when=v['fill_known_date'];closed=False
            elif v['net_return'] is not None:ret=v['net_return'];when=v['exit_date'];closed=True
            else:ret=when=None;closed=False
            if ret is not None:
                if not when or when<=d:raise ValueError('invalid outcome maturity')
                res.append(ret-sc);maturity.append(when)
            used.append(dict(d=d,code=k[1],blend_score=sc,market_score=sc+adjustment(f,x),intercept_score=sc+adjustment(n,x),
                            realized=ret,closed=closed,ready=f['ready'],date_known=when))
        if group and len(res)==len(group) and all(v is not None for v in x):
            hist.append((x,statistics.mean(res),max(maturity)))
    last=max(by)
    def summary(rows,field):
        selected=[v for v in rows if v[field]>0];closed=[v['realized'] for v in selected if v['closed']]
        return dict(selected=len(selected),closed=len(closed),pending=sum(v['realized'] is None for v in selected),
                    days_active=len({v['d'] for v in selected}),mean_closed=statistics.mean(closed) if closed else None,
                    net_sum=math.fsum(closed))
    complete=[d for d,z in by.items() if all(e[k]['net_return'] is not None or e[k]['fill_label']==0 for k in z)]
    cc=set(complete);den=sum(min(2,len(by[d])) for d in cc)
    sums={field:dict(full=summary(used,field),by_year={y:summary([v for v in used if v['d'][:4]==y],field) for y in sorted({d[:4] for d in by})},
                     mean_on_common_two_slots=math.fsum(v['realized'] for v in used if v['d'] in cc and v[field]>0)/den if den else None)
          for field in ['blend_score','intercept_score','market_score']}
    paired={}
    for comp in ['blend_score','intercept_score']:
        by_delta=defaultdict(float)
        for v in used:
            if v['d'] in cc:by_delta[v['d']]+=v['realized']*((v['market_score']>0)-(v[comp]>0))
        if not den:
            paired[comp]=dict(delta=None,ci95=None);continue
        dates=sorted(cc);ds=np.array([by_delta[d] for d in dates]);ns=np.array([min(2,len(by[d])) for d in dates])
        rng=np.random.default_rng(304);idx=(rng.integers(0,len(ds),(3000,(len(ds)+19)//20))[:,:,None]+np.arange(20))%len(ds);idx=idx.reshape(3000,-1)[:,:len(ds)]
        bs=ds[idx].sum(axis=1)/ns[idx].sum(axis=1)
        paired[comp]=dict(delta=float(ds.sum()/ns.sum()),ci95=np.quantile(bs,[.025,.975]).tolist())
    return dict(spec='Fixed market veto on positive equally blended top two. Select if adjusted score > 0. In cold start keep original. No refills.',common_dates=len(cc),common_two_slots=den,
                features=COLS,summary=sums,market_minus_comparison_per_common_slot=paired,folds=folds,latest_context=tapes[last],latest=[{k:w for k,w in v.items() if k not in ('realized','closed','date_known')} for v in used if v['d']==last])
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--quotes',type=Path);ap.add_argument('--tape',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True);a=ap.parse_args()
    if a.quotes:save(a.tape,tape(a.quotes,'20261204'))
    p=Path('研究结果')
    r=evaluate(load(a.tape),records(p/'DC30首板盈1至盈10-20261204/continuous_predictions.jsonl.gz'),records(p/'DC30条件盈利模型-20261204/predictions.jsonl.gz'),records(p/'DC30原生首板-20261204/input.jsonl.gz'))
    save(a.out,r);print(r['summary'],r['market_minus_comparison_per_common_slot'])
if __name__=='__main__':main()
