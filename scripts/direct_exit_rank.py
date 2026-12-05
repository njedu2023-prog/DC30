#!/usr/bin/env python3
"""Two equal-day ridge estimates of executable net return per planned slot.

Use the original after-cost exit and fill rules, preserving all return tails.
Run under /usr/bin/python3 -B. Requires only NumPy and the local, standard-
library D feature builder. Targets and future market data are never needed
by the score command.
"""
import argparse
import gzip
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from dc30.context_v2 import CONTEXT_FEATURES,iterate

BASE=('d_open_gap','d_range','ret_5d_raw','volatility_20d','volume_ratio_5d','d_one_price_up','d_day_firstboards_log1p',
      'venue_promotion_20d','stock_promotion_prior','stock_promotion_count_log1p','first_seal_minutes_from_0930',
      'last_seal_minutes_from_0930','d_open_times','turnover_fraction','seal_amount_log1p_10k_cny','traded_amount_log1p_10k_cny')
COLS=BASE+CONTEXT_FEATURES
INDIVIDUAL=tuple(k for k in BASE if k not in ('d_day_firstboards_log1p','venue_promotion_20d'))
LAM=.25;CLIP=5.;EPS=1e-8;FORMAT='DC30.direct-net-ridge.v1';ASOF='20261204';FIRST='20211206'

def quarter(d):return (int(d[:4])*10+(int(d[4:6])-1)//3+1)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    with (gzip.open(p,'rt',encoding='utf8') if str(p).endswith('.gz') else open(p,encoding='utf8')) as f:
        return [json.loads(z) for z in f if z.strip()]
def write(p,x):p.write_text(json.dumps(x,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf8')
def rank_col(v):
    ok=np.flatnonzero(np.isfinite(v));res=np.zeros(len(v))
    if len(ok)<2:return res
    order=ok[np.argsort(v[ok],kind='stable')];sv=v[order];starts=np.r_[0,np.flatnonzero(sv[1:]!=sv[:-1])+1];ends=np.r_[starts[1:],len(sv)]
    res[order]=np.repeat((starts+ends-1)/(len(sv)-1)-1,ends-starts)
    return res
def raw_matrix(records):
    cols=set(COLS)
    for r in records:
        if set(r['features'])!=cols:raise ValueError('D snapshot must explicitly provide the 27 feature names')
        if any(x is not None and (not isinstance(x,(float,int)) or not math.isfinite(x)) for x in r['features'].values()):
            raise ValueError('D data must be finite values or null')
    return np.asarray([[r['features'][k] for k in COLS] for r in records],float)
def day_design(x):
    if len(x)==0:raise ValueError('Empty D pool')
    n=len(x);ok=np.isfinite(x);counts=ok.sum(axis=0)
    av=np.divide(np.where(ok,x,0).sum(axis=0),counts,out=np.full(x.shape[1],np.nan),where=counts>0)
    ranks=np.column_stack([rank_col(x[:,COLS.index(k)]) for k in INDIVIDUAL])
    return np.r_[av,1-counts/n],np.column_stack([x,~ok,ranks])
def preprocessing(x,w):
    valid=np.isfinite(x);sw=(valid*w[:,None]).sum(0)
    mu=np.divide((np.where(valid,x,0)*w[:,None]).sum(0),sw,out=np.zeros(x.shape[1]),where=sw>0)
    v=np.divide((np.where(valid,(x-mu)**2,0)*w[:,None]).sum(0),sw,out=np.zeros(x.shape[1]),where=sw>0)
    sd=np.sqrt(v);sd[sd<EPS]=0
    return dict(mu=mu.tolist(),sd=sd.tolist())
def transform(x,p):
    mu,sd=np.array(p['mu']),np.array(p['sd']);v=np.where(np.isfinite(x),x-mu,0.)
    return np.clip(np.divide(v,sd,out=np.zeros_like(v),where=sd>0),-CLIP,CLIP)
def ridge_fit(x,y,w,group=None):
    w=np.asarray(w,dtype=float);w/=w.sum();sc=preprocessing(x,w);z=transform(x,sc)
    if group is not None:
        # Each day's complete training group is contiguous. Within-day centering
        # makes the predicted stock component average zero for the whole pool.
        starts=np.r_[0,np.flatnonzero(group[1:]!=group[:-1])+1];counts=np.diff(np.r_[starts,len(group)])
        z-=np.repeat(np.add.reduceat(z,starts)/counts[:,None],counts,axis=0)
        bias=0.;z0=np.zeros(z.shape[1])
    else:
        bias=float(w@y);z0=w@z;z-=z0
    gram=z.T@(z*w[:,None]);rhs=z.T@(w*(y-bias));coef=np.linalg.solve(gram+LAM*np.eye(z.shape[1]),rhs)
    return dict(preprocessing=sc,intercept=bias,feature_center=z0.tolist(),coefficients=coef.tolist())
def parts(market,stocks,bundle):
    a=bundle['market'];b=bundle['stock'];m=transform(market[None,:],a['preprocessing'])[0]
    level=float(a['intercept']+(m-np.asarray(a['feature_center']))@np.array(a['coefficients']))
    x=transform(stocks,b['preprocessing']);x-=x.mean(0)
    excess=x@np.array(b['coefficients'])
    return level,excess
def score_design(date,codes,md,sd,b):
    level,excess=parts(md,sd,b);v=level+excess;order=np.lexsort((np.asarray(codes),-v));r=np.empty(len(codes),int);r[order]=np.arange(1,len(codes)+1)
    return [dict(date=date,ts_code=str(c),order_score=float(v[i]),profit_rank=int(r[i]),market_mean=level,
                 stock_excess=float(excess[i])) for i,c in enumerate(codes)]
def score_day(bundle,records,date,expected_count=None):
    if bundle['format']!=FORMAT or quarter(date)!=bundle['quarter'] or date<bundle['first_quarter_signal']:
        raise ValueError('Wrong quarter, feature model, or as-of date')
    if list(COLS)!=bundle['columns'] or list(INDIVIDUAL)!=bundle['ranked_stock_columns']:raise ValueError('Feature schema mismatch')
    group=sorted([r for r in records if r['date']==date],key=lambda r:r['ts_code']);codes=[r['ts_code'] for r in group]
    if not codes or len(set(codes))!=len(codes) or (expected_count is not None and expected_count!=len(codes)):
        raise ValueError('Incomplete/duplicate candidate set')
    x=raw_matrix(group)
    if not np.allclose(x[:,COLS.index('d_day_firstboards_log1p')],math.log1p(len(codes)),rtol=0,atol=1e-10):
        raise ValueError('Snapshot pool count disagrees with its D feature')
    return sorted(score_design(date,codes,*day_design(x),bundle),key=lambda r:r['profit_rank'])
def target(r,asof):
    d=r['date'];f=r['fill_label'];fv=r.get('fill_known_date');ret=r['net_return'];ext=r['exit_date']
    if f not in (None,0,1) or (f is None)!=(fv is None) or (fv and d>=fv):raise ValueError('Invalid entry label/date')
    if ret is not None:
        if f!=1 or not ext or ext<=fv or not math.isfinite(ret):raise ValueError('Invalid closed trade/exit')
        return (ret,ext,'closed') if ext<=asof else (None,None,'pending_exit')
    if ext is not None:raise ValueError('Exit date without return')
    if f==0 and fv<=asof:return (0.,fv,'unfilled')
    return (None,None,'pending_exit' if f==1 and fv<=asof else 'unknown_entry')
def build(pre,main,calendar,asof,context=None):
    early=[r for r in read(pre) if r['date']<=asof];later=[r for r in read(main) if r['date']<=asof]
    if not early or not later or max(r['date'] for r in early)>=min(r['date'] for r in later):raise ValueError('Missing or overlapping sources')
    rows=early+later;dates=sorted({r['date'] for r in rows})
    cal=[d for d in json.loads(calendar.read_bytes()) if dates[0]<=d<=dates[-1]]
    ref=None
    if context is not None:ref={(r['date'],r['ts_code']):r['features'] for r in read(context) if r['date']<=asof}
    groups={};context_max_error=0.
    for r,new,old in iterate(rows,cal):
        ky=(r['date'],r['ts_code'])
        if ref is not None:
            archived=ref.pop(ky)
            if set(archived)!=set(new):raise ValueError('D context schema differs')
            for k,x in new.items():
                y=archived[k]
                if (x is None)!=(y is None) or (x is not None and not math.isclose(x,y,abs_tol=1e-12,rel_tol=1e-12)):
                    raise ValueError(f'D context disagrees on {ky}/{k}: {x}, {y}')
                if x is not None:context_max_error=max(context_max_error,abs(x-y))
            new=archived
        r={**r,'features':{**r['features'],**old,**new}}
        groups.setdefault(ky[0],[]).append(r)
    if ref:raise ValueError('Extra context rows')
    market=[];stocks=[];yz=[];day_know=[];status=Counter();codes=[];stocks_ix=[];slices=[];g_av=[];local=0;out_day={};labels={}
    for j,d in enumerate(dates):
        g=sorted(groups[d],key=lambda r:r['ts_code']);x=raw_matrix(g)
        m,s=day_design(x); ys=[];known=[]
        for r in g:
            val,when,k=target(r,asof);ys.append(val if val is not None else np.nan);known.append(when);status[k]+=1
            labels[d,r['ts_code']]=(val,k)
        if not np.allclose(x[:,COLS.index('d_day_firstboards_log1p')],math.log1p(len(x)),rtol=0,atol=1e-10):raise ValueError('Incomplete D cohort')
        complete=all(k is not None for k in known);mature=max(known) if complete else '99999999'
        g_av.append(float(np.mean(ys)) if complete else np.nan)
        day_know.append(mature);yz+=ys;slices.append((local,local+len(g)));local+=len(g)
        market.append(m);stocks.append(s);stocks_ix.extend([j]*len(g));codes.extend([r['ts_code'] for r in g])
        if d==dates[-1]:out_day[d]=[dict(date=d,ts_code=r['ts_code'],name=r.get('name'),features=r['features']) for r in g]
    return dict(dates=np.array(dates),codes=np.array(codes),day_known=np.array(day_know),y=np.array(yz),
        dmean=np.array(g_av),groups=np.array(stocks_ix),slices=slices,market=np.array(market),stock=np.vstack(stocks),
        status=dict(status),labels=labels,context_max_abs_difference=context_max_error,npre=len(early),latest_day=out_day[dates[-1]])
def chronology(a,start):
    past=a['dates']<start
    return past&(a['day_known']<start)&np.isfinite(a['dmean'])
def run(a,baseline_start):
    ds=a['dates'];quarters=np.array([quarter(d) for d in ds]);eligible=ds>=baseline_start
    audits=[];results=[];latest=None
    for fq in sorted(set(quarters[eligible])):
        all_i=np.flatnonzero(quarters==fq);start=str(ds[all_i[0]]);where=chronology(a,start)
        if where.sum()<40:raise ValueError('Fewer than 40 completely mature prior signal days before this quarter')
        yi=a['dmean'][where];mk=ridge_fit(a['market'][where],yi,np.ones(len(yi)))
        gi=a['groups'];ind=where[gi];g=gi[ind];sizes=np.bincount(g);w=1/sizes[g]
        actual=a['y'][ind];centered=actual-a['dmean'][g]
        st=ridge_fit(a['stock'][ind],centered,w,group=g)
        latest=dict(format=FORMAT,quarter=int(fq),first_quarter_signal=start,columns=list(COLS),
          ranked_stock_columns=list(INDIVIDUAL),lagged_label_rule='Entire prior D cohort has known nonfill or closed net return strictly before the first signal date of this quarter.',
          specification=dict(ridge_lambda=LAM,standardized_feature_clip=CLIP,min_historical_std=EPS,day_weight=1,combination_market=1,combination_stock_excess=1,return_clipping=False),
          market=mk,stock=st)
        per=all_i[eligible[all_i]]
        for ix in per:
            l,h=a['slices'][ix];results.extend(score_design(str(ds[ix]),a['codes'][l:h],a['market'][ix],a['stock'][l:h],latest))
        audits.append(dict(quarter=int(fq),first_quarter_signal=start,forecast_first=str(ds[per[0]]),forecast_last=str(ds[per[-1]]),
                   mature_whole_dates=int(where.sum()),mature_slots=int(ind.sum()),latest_used_signal=str(max(ds[where])),
                   latest_used_confirmation_or_exit=str(max(a['day_known'][where])),excluded_unsettled_prior_days=int(((ds<start)&~where).sum()),
                   raw_slot_min=float(actual.min()),raw_slot_max=float(actual.max()),raw_slot_loss_below_minus_9pct=int((actual<-.09).sum()),
                   historical_zero_variance_market_columns=int((np.array(mk['preprocessing']['sd'])==0).sum()),
                   historical_zero_variance_stock_columns=int((np.array(st['preprocessing']['sd'])==0).sum())))
    return results,audits,latest
def observed_performance(records,labels):
    out={}
    for n in (1,2,10):
        for positive in (False,True):
            selected=[r for r in records if r['profit_rank']<=n and (not positive or r['order_score']>0)]
            ys=[labels[(r['date'],r['ts_code'])] for r in selected]
            settled=[y for y,status in ys if status=='closed'];no=sum(status=='unfilled' for y,status in ys)
            net=sum(settled);known=len(settled)+no
            out[f'top{n}_positive{positive}']=dict(slots=len(ys),known_closed=len(settled),no_fill=no,pending=len(ys)-known,
                    mean_closed=net/len(settled) if settled else None,mean_known_order=net/known if known else None,
                    win_rate=sum(y>0 for y in settled)/len(settled) if settled else None,net=net)
    return out
def gzout(path,rows):
    tmp=path.with_name(path.name+'.part')
    with tmp.open('wb') as f:
        with gzip.GzipFile(filename='',mode='wb',fileobj=f,mtime=0,compresslevel=5) as g:
            for r in rows:g.write((json.dumps(r,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n').encode())
    tmp.replace(path)
def cli():
    parent=ROOT/'研究结果';v2=parent/'DC30条件盈利模型-20261204';out=parent/'DC30直接退出收益-20261204'
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='cmd',required=True)
    runp=s.add_parser('train');runp.add_argument('--pre',type=Path,default=parent/'DC30首板盈1至盈10-20261204/prehistory-input.jsonl.gz')
    runp.add_argument('--main',type=Path,default=parent/'DC30原生首板-20261204/input.jsonl.gz');runp.add_argument('--calendar',type=Path,default=v2/'context-calendar.json')
    runp.add_argument('--context',type=Path,default=v2/'context_features.jsonl.gz');runp.add_argument('--as-of',default=ASOF)
    runp.add_argument('--start',default=FIRST);runp.add_argument('--out',type=Path,default=out)
    sp=s.add_parser('score');sp.add_argument('--model',type=Path,required=True);sp.add_argument('--features',type=Path,required=True)
    sp.add_argument('--date',required=True);sp.add_argument('--expected-count',type=int);sp.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.cmd=='score':
        result=score_day(json.loads(a.model.read_bytes()),read(a.features),a.date,a.expected_count);a.out.parent.mkdir(exist_ok=True,parents=True);write(a.out,result);return
    ar=build(a.pre,a.main,a.calendar,a.as_of,a.context);result,audit,b=run(ar,a.start)
    a.out.mkdir(parents=True,exist_ok=True);gzout(a.out/'direct.jsonl.gz',result);write(a.out/'folds.json',audit);write(a.out/'latest_model.json',b)
    latest=str(ar['dates'][-1]);snap=ar['latest_day'];sc=score_day(b,snap,latest,len(snap))
    by_key={r['ts_code']:r for r in result if r['date']==latest}
    if sc!=sorted(by_key.values(),key=lambda r:r['profit_rank']):raise ValueError('Independent D-only prediction mismatch')
    gzout(a.out/'latest_features.jsonl.gz',snap);write(a.out/'latest_ranking.json',sc)
    summary=dict(format=FORMAT,first=result[0]['date'],last=result[-1]['date'],rows=len(result),days=len({r['date'] for r in result}),
      warmup_rows=ar['npre'],all_slot_state_counts=ar['status'],context_reconstruction_max_abs_difference=ar['context_max_abs_difference'],raw_features=list(COLS),stock_only_rank_features=list(INDIVIDUAL),
      controls='A new research candidate. None of the other DC30 outputs were changed. No performance gate or tuning.',
      inputs={k:digest(getattr(a,k)) for k in ('main','pre','calendar','context')},output_sha256=digest(a.out/'direct.jsonl.gz'),latest_d_only_exact=len(sc))
    write(a.out/'training_audit.json',summary);write(a.out/'direct_summary.json',observed_performance(result,ar['labels']));print(json.dumps(summary,ensure_ascii=False))
if __name__=='__main__':cli()
