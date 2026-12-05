#!/usr/bin/env python3
"""Experimental two-component D-close equity-return ranking. numpy + stdlib only.
Train: /usr/bin/python3 -B scripts/exit_legs_rank.py
Replay: /usr/bin/python3 -B scripts/exit_legs_rank.py --score-day --bundle PATH --day-input PATH --day-output PATH
Only frozen D features and an already available D-close v2 fill probability enter scoring.
"""
import argparse
import collections
import gzip
import hashlib
import json
import math
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
RS=ROOT/'研究结果'
OUT=RS/'DC30直接退出收益-20261204'
V2=RS/'DC30条件盈利模型-20261204'
COST=.0045
LAMBDA=.10
A=('d_open_gap','d_range','volume_ratio_5d','turnover_fraction','d_one_price_up','d_open_times',
   'first_seal_minutes_from_0930','last_seal_minutes_from_0930','traded_amount_log1p_10k_cny',
   'ctx_rel_last_seal_early','ctx_rel_seal_to_amount','ctx_d_reopen_rate','ctx_d_late_seal_rate','ctx_5d_promotion_rate')
B=('ret_5d_raw','volatility_20d','turnover_fraction','d_open_gap','d_range','traded_amount_log1p_10k_cny',
   'd_day_firstboards_log1p','ctx_d_one_price_rate','ctx_5d_closed_net_mean','ctx_5d_failed_net_mean',
   'ctx_5d_failed_loss9_rate','ctx_5d_exit_delay_rate','ctx_20d_sealbin_failed_net_mean','ctx_rel_last_seal_early')
VERSION='dc30.exit_legs_v1'
KEYS=tuple(dict.fromkeys(A+B))
D_ALLOWED=set(KEYS)|{'venue_promotion_20d','stock_promotion_count_log1p','stock_promotion_prior','seal_amount_log1p_10k_cny'}

def key(z):return z['date'],z['ts_code']
def records(path):
    op=gzip.open if str(path).endswith('.gz') else open
    with op(path,'rt',encoding='utf8') as f:
        for line in f:
            if line.strip():yield json.loads(line)
def index(src):
    res={}
    for row in src:
        k=key(row)
        if k in res:raise ValueError(f'duplicate key {k}')
        res[k]=row
    return res
def binary(r):return (json.dumps(r,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode()
def write_lines(path,rs):
    p=Path(path);p.parent.mkdir(exist_ok=True,parents=True);tmp=p.with_name(p.name+'.part')
    with open(tmp,'wb') as raw:
        if p.name.endswith('.gz'):
            with gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0,compresslevel=5) as h:
                for row in rs:h.write(binary(row))
        else:
            for row in rs:raw.write(binary(row))
    tmp.replace(p)
def dump(path,data):
    path.write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8')
def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()
def quarter(d):return d[:4]+f'{((int(d[4:6])-1)//3)*3+1:02}01'
def features(f,cols):
    for k in cols:
        if k not in f or (f[k] is not None and (isinstance(f[k],bool) or not math.isfinite(f[k]))):
            raise ValueError('invalid D feature '+k)
    return [np.nan if f[k] is None else f[k] for k in cols]
def targets(r,t):
    """Outputs gross percentage-of-entry-notional contributions and actual publication dates."""
    if key(r)!=key(t) or t['T']!=r['T'] or r['date']>=r['T'] or r['T']>=r['U']:raise ValueError('invalid event/trade dates')
    for k in ['entry_price','exit_date','net_return','status']:
        if k in t and t[k]!=r.get(k):raise ValueError('event and execution archives disagree on '+k)
    leg=t.get('T_c2o_net')
    if r['fill_label']!=1:
        if leg is not None or r['net_return'] is not None:raise ValueError('unfilled row has a realized return')
        return None,None,None,None
    if leg is None or not math.isfinite(leg) or not r['entry_price']:raise ValueError('bought without observed T close or opening price')
    first=leg+COST
    if r['net_return'] is None:
        return first,r['T'],None,None
    if r['exit_date']<r['U'] or r.get('net_known_date',r['exit_date'])!=r['exit_date']:raise ValueError('exit date mismatch')
    gross=r['net_return']+COST
    if t.get('gross_return') is not None and abs(gross-t['gross_return'])>1e-9:raise ValueError('inconsistent gross and fees')
    second=gross-first
    return first,r['T'],second,r['exit_date']
def fit(x,y,cols):
    if not len(y) or not np.isfinite(y).all():raise ValueError('no mature observations or nonfinite targets')
    med=np.array([np.median(c[np.isfinite(c)]) if np.isfinite(c).any() else 0. for c in x.T])
    filled=np.where(np.isnan(x),med,x);mu=filled.mean(axis=0);sd=filled.std(axis=0);sd=np.where(sd>1e-12,sd,1.)
    z=np.clip((filled-mu)/sd,-5.,5.);zm=z.mean(axis=0);cy=float(y.mean());z=z-zm
    w=np.linalg.solve(z.T@z+len(y)*LAMBDA*np.eye(len(cols)),z.T@(y-cy))
    return dict(cols=list(cols),median=med.tolist(),mean=mu.tolist(),sd=sd.tolist(),
                coef=w.tolist(),intercept=float(cy-zm@w),n=len(y))
def predict(m,x):
    filled=np.where(np.isnan(x),np.asarray(m['median']),x);z=np.clip((filled-m['mean'])/m['sd'],-5.,5.)
    # A fixed-order rowwise sum makes independent day replay independent of BLAS batch sizing.
    return np.sum(z*np.asarray(m['coef']),axis=1)+m['intercept']
def rank_day(bundle,rs):
    """Independent D-only replay, rejects future/result columns and incomplete cohorts."""
    if bundle.get('format')!=VERSION or not rs:raise ValueError('invalid model or empty D pool')
    if any(set(z)-{'date','ts_code','name','features','p_fill'} for z in rs):raise ValueError('D-only input expected')
    if any(set(z['features'])-D_ALLOWED for z in rs):raise ValueError('unexpected columns inside D feature dictionary')
    if tuple(bundle['a']['cols'])!=A or tuple(bundle['b']['cols'])!=B or bundle['cost']!=COST:raise ValueError('model feature/cost contract mismatch')
    keys=[key(z) for z in rs];ds={k[0] for k in keys}
    if len(ds)!=1 or len(set(keys))!=len(rs):raise ValueError('duplicate or mixed D pool')
    d=next(iter(ds))
    if quarter(d)!=bundle['quarter_start']:raise ValueError('model does not cover D')
    if any(abs(z['features']['d_day_firstboards_log1p']-math.log1p(len(rs)))>1e-9 for z in rs):raise ValueError('incomplete D pool')
    pf=np.array([z['p_fill'] for z in rs],dtype=float)
    if not np.isfinite(pf).all() or min(pf)<0 or max(pf)>1:raise ValueError('invalid D-close fill probability')
    one=predict(bundle['a'],np.asarray([features(z['features'],A) for z in rs]))
    two=predict(bundle['b'],np.asarray([features(z['features'],B) for z in rs]))
    total=one+two-COST;score=pf*total
    ordered=sorted(range(len(rs)),key=lambda i:(-score[i],rs[i]['ts_code']))
    return [dict(date=d,ts_code=rs[i]['ts_code'],p_fill=float(pf[i]),predicted_entry_day_gross=float(one[i]),
                 predicted_after_entry_close_gross=float(two[i]),expected_net_if_filled=float(total[i]),
                 order_score=float(score[i]),profit_rank=rank,candidate_top10=rank<=10) for rank,i in enumerate(ordered,1)]
def get_leg_series(samples,xarray,cols_idx,leg,idx):
    y=np.asarray([np.nan if t[leg] is None else t[leg] for t in samples],dtype=float)
    known=np.asarray([t[idx] or '99999999' for t in samples])
    return xarray[:,cols_idx],y,known
def perf(ranked,ev,real):
    out={}
    for label,subset in [('all',ranked),('top1',[r for r in ranked if r['profit_rank']==1]),
            ('top2',[r for r in ranked if r['profit_rank']<=2]),('top10',[r for r in ranked if r['profit_rank']<=10]),
            ('positive_top10',[r for r in ranked if r['profit_rank']<=10 and r['order_score']>0])]:
        tt=[(r,ev[key(r)],real[key(r)]) for r in subset]
        done=[(p,e,t) for p,e,t in tt if e['net_return'] is not None];n=len(done)
        no=sum(e['fill_label']==0 for _,e,_ in tt)
        def av(xs):return sum(xs)/len(xs) if xs else None
        net=sum(e['net_return'] for _,e,_ in done)
        out[label]=dict(orders=len(tt),closed=n,no_fill=no,unresolved=len(tt)-n-no,
              wins=sum(e['net_return']>0 for _,e,_ in done),hit=av([int(e['net_return']>0) for _,e,_ in done]),
              net_mean=net/n if n else None,net_slot_mean=net/(n+no) if n+no else None,net_sum=net,
              actual_first_gross=av([t[0] for _,_,t in done]),actual_second_gross=av([t[2] for _,_,t in done]),
              predicted_first_gross=av([p['predicted_entry_day_gross'] for p,_,_ in done]),
              predicted_second_gross=av([p['predicted_after_entry_close_gross'] for p,_,_ in done]))
    return out
def train(args):
    out=args.out;out.mkdir(parents=True,exist_ok=True);base=index(records(args.main));warm=index(records(args.warm))
    if base.keys()&warm.keys() or max(k[0] for k in warm)>=min(k[0] for k in base):raise ValueError('overlap in warmup and evaluation')
    path=args.warm_trades
    package=out/'legs_warm_tclose.jsonl.gz'
    if not path:
        if package.exists():path=package
        else:raise ValueError('pass --warm-trades with historical execution archive on the first build')
    ex0=index(r for r in records(path) if key(r) in warm)
    if ex0.keys()!=warm.keys():raise ValueError('strict warm execution keys differ')
    if path.resolve()!=package.resolve():
        write_lines(package,({**{z:ex0[k][z] for z in ('date','ts_code','T')},'T_c2o_net':ex0[k].get('T_c2o_net')} for k in sorted(ex0)))
    ex=index(records(args.trades))
    if ex.keys()!=base.keys():raise ValueError('execution keys differ')
    allr={**warm,**base};allx={**ex0,**ex};ctx=index(records(args.context))
    if allr.keys()!=ctx.keys():raise ValueError('context keys differ')
    fills=index(records(args.fill))
    if base.keys()!=fills.keys():raise ValueError('v2 entry forecasts must cover exactly the five-year frozen universe')
    real={k:targets(allr[k],allx[k]) for k in allr};all_keys=sorted(allr)
    # Explicitly exclude all historical/delayed labels from the model's D feature matrix.
    day_fields={k:{n:v for n,v in {**allr[k]['features'],**ctx[k]['features']}.items() if n in KEYS} for k in all_keys}
    feat_matrix=np.array([features(day_fields[k],KEYS) for k in all_keys]);labs=[real[k] for k in all_keys]
    X1,y1,t1=get_leg_series(labs,feat_matrix,[KEYS.index(z) for z in A],0,1)
    X2,y2,t2=get_leg_series(labs,feat_matrix,[KEYS.index(z) for z in B],2,3)
    signal_dates=np.array([k[0] for k in all_keys]);qs=collections.defaultdict(lambda:collections.defaultdict(list))
    for k in sorted(base):qs[quarter(k[0])][k[0]].append(k)
    folds=[];ranked=[];last_input=None;last_bundle=None;bundles=[]
    for cutoff,ds in sorted(qs.items()):
        m1=np.isfinite(y1)&(t1<cutoff);m2=np.isfinite(y2)&(t2<cutoff)
        if np.any(signal_dates[m1]>=cutoff) or np.any(signal_dates[m2]>=cutoff):raise ValueError('future label in training')
        a=fit(X1[m1],y1[m1],A);b=fit(X2[m2],y2[m2],B)
        bundle=dict(format=VERSION,quarter_start=cutoff,lambda_per_mean_loss=LAMBDA,cost=COST,a=a,b=b)
        folds.append(dict(cutoff=cutoff,n_entry=a['n'],n_after_close=b['n'],last_entry_signal=str(max(signal_dates[m1])),
                          last_after_close_signal=str(max(signal_dates[m2])),last_entry_known=str(max(t1[m1])),
                          last_after_close_known=str(max(t2[m2])),entry_only_at_cutoff=int(np.sum(m1&~m2)),first_scored=min(ds),last_scored=max(ds)))
        bundles.append(bundle)
        for d,kk in sorted(ds.items()):
            din=[dict(date=k[0],ts_code=k[1],name=base[k]['name'],features=day_fields[k],p_fill=fills[k]['p_fill']) for k in kk]
            ranked.extend(rank_day(bundle,din));last_input=din;last_bundle=bundle
    ranked.sort(key=key)
    if set(map(key,ranked))!=base.keys():raise ValueError('incomplete output')
    result=out/'legs.jsonl.gz';write_lines(result,ranked);dump(out/'legs_folds.json',folds)
    dump(out/'legs_latest.json',last_bundle);write_lines(out/'legs_models.jsonl.gz',bundles)
    write_lines(out/'legs_latest_input.jsonl.gz',last_input)
    check=rank_day(json.loads((out/'legs_latest.json').read_bytes()),list(records(out/'legs_latest_input.jsonl.gz')))
    assert check==sorted([z for z in ranked if z['date']==last_input[0]['date']],key=lambda z:z['profit_rank'])
    summary=dict(format=VERSION,feature_names={'entry_to_close':A,'close_to_exit':B},lambda_per_mean_loss=LAMBDA,cost=COST,
      counts=dict(warm=len(warm),evaluation=len(base),days=len({k[0] for k in base}),folds=len(folds),overlap_labels_full_set=len({k for k in real if real[k][0] is not None and real[k][2] is not None})),
      policy='Rank all D first boards, no positive score threshold unless explicitly labeled; use archived D-close v2 P(fill). Daily close and exit contribution sum on initial notional. Gross conditional fits on observed buys, no fill excluded. Research proxy only.',
      period=perf(ranked,base,real),years={y:perf([z for z in ranked if z['date'][:4]==y],base,real) for y in sorted({k[0][:4] for k in base})},
      source_hashes={str(k):sha(p) for k,p in [('warm',args.warm),('warm_tclose',package),('five_year_events',args.main),('five_year_exec',args.trades),('d_context',args.context),('v2_fill',args.fill)]},
      result_sha256=sha(result),latest_replay_matches=True)
    dump(out/'legs_summary.json',summary)
    print(json.dumps(dict(counts=summary['counts'],period=summary['period'],early=folds[0],late=folds[-1]),ensure_ascii=False))
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for k,v in [('main',RS/'DC30原生首板-20261204/input.jsonl.gz'),('warm',RS/'DC30首板盈1至盈10-20261204/prehistory-input.jsonl.gz'),
            ('trades',RS/'DC30首板-20261204/模拟交易.jsonl.gz'),('context',V2/'context_features.jsonl.gz'),('fill',V2/'predictions.jsonl.gz'),('out',OUT),
            ('warm-trades',None),('bundle',None),('day-input',None),('day-output',None)]:
        p.add_argument('--'+k,type=Path,default=v)
    p.add_argument('--score-day',action='store_true');a=p.parse_args(argv)
    if a.score_day:
        if not all([a.bundle,a.day_input,a.day_output]):p.error('supply --bundle, --day-input and --day-output')
        write_lines(a.day_output,rank_day(json.loads(a.bundle.read_bytes()),list(records(a.day_input))))
    else:train(a)
if __name__=='__main__':main()
