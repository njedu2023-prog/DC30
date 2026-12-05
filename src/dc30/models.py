"""Expanding-quarter, out-of-fold first-board research model for DC30.

D means the signal date. Only a feature manifest of D-close numeric inputs is
accepted. Labels may settle after their nominal T or exit date. Every fit
requires its specific label availability strictly before the fold's first D.
Returns are decimal fractions, net of all modelled transaction costs.
"""
from __future__ import annotations
import argparse
import collections
import datetime as dt
import gzip
import hashlib
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier as Classifier
from sklearn.ensemble import HistGradientBoostingRegressor as Regressor
from threadpoolctl import threadpool_limits
from .exit_policy import CURRENT_EXIT_CLOCK, LEGACY_EXIT_CLOCK, exit_evidence_matches, policy_for_exit_date

# Published D-only names, never 'all numeric columns' from a label table.
BASE_FEATURES = frozenset("""
d_open_gap d_range ret_5d_raw volatility_20d volume_ratio_5d d_one_price_up d_day_firstboards_log1p
venue_promotion_20d stock_promotion_prior stock_promotion_count_log1p first_seal_minutes_from_0930
last_seal_minutes_from_0930 d_open_times turnover_fraction seal_amount_log1p_10k_cny traded_amount_log1p_10k_cny
""".split())

@dataclass(frozen=True)
class Config:
    eval_start: str = '20230101'
    top_k: int = 10
    min_classifier_dates: int = 40
    min_classifier_rows: int = 240
    min_regression_dates: int = 60
    min_regression_rows: int = 400
    max_iter: int = 80
    max_leaf_nodes: int = 9
    min_samples_leaf: int = 55
    learning_rate: float = .045
    l2_regularization: float = 14.0
    random_state: int = 30
    clip_lo: float = .01
    clip_hi: float = .99

def read_jsonl(path):
    opener = gzip.open if str(path).endswith('.gz') else open
    with opener(path, 'rt', encoding='utf8') as handle:
        return [json.loads(line) for line in handle if line.strip()]

def day(value):
    if not isinstance(value,str) or len(value)!=8 or not value.isdigit():
        raise ValueError(f'Expected YYYYMMDD, got {value!r}')
    dt.date(int(value[:4]),int(value[4:6]),int(value[6:]))
    return int(value)

def number(value):
    if value is None: return np.nan
    if not isinstance(value,(int,float)) or not math.isfinite(value):
        raise ValueError('Feature/label must be numeric, finite, or null')
    return float(value)

def quarter(i):
    return (i//10000)*10 + ((i//100%100-1)//3+1)

def order(values, codes, largest_first=True):
    return np.lexsort((codes, -values if largest_first else values))

def rank_pool(values,codes):
    """Deterministic displayed ranks; mean rank for tied values used as features."""
    n=len(values); seq=order(values,codes); r=np.empty(n,int); r[seq]=np.arange(1,n+1)
    if n==1: return r,np.array([.5])
    v=values[seq]; left=np.r_[0,np.flatnonzero(v[1:] != v[:-1])+1]; right=np.r_[left[1:],n]
    pct=np.empty(n); pct[seq]=1.-np.repeat((left+right-1)/2,right-left)/(n-1)
    return r,pct

def require_profit_label_clock(row, clock):
    """An actual sell timestamp can differ from the instruction. Never infer the fit target from it."""
    tag=row.get('planned_exit_clock')
    if tag is None and clock==LEGACY_EXIT_CLOCK:
        # Untagged frozen legacy labels are accepted only when known before the cutover.
        if policy_for_exit_date(row['exit_date'])==LEGACY_EXIT_CLOCK:return
    if tag!=clock:raise ValueError(f'Profit target {clock} requires matching planned_exit_clock on realized labels')
    if clock==CURRENT_EXIT_CLOCK:
        u=row.get('U'); t=row.get('fill_known_date')
        if not u or not t or not day(t)<day(u) or not exit_evidence_matches(row,u,instruction_clock=clock):
            raise ValueError('13:01 realized label needs the scheduled U and valid execution evidence')

def prepare(rows,names,as_of,*,profit_target_clock=None):
    clock=policy_for_exit_date(str(as_of)) if profit_target_clock is None else profit_target_clock
    if clock not in (CURRENT_EXIT_CLOCK,LEGACY_EXIT_CLOCK):raise ValueError('Unknown profit target clock')
    rows=sorted((r for r in rows if day(r['date'])<=as_of),key=lambda x:(x['date'],x['ts_code']))
    if not rows: raise ValueError('No signals on or before as_of')
    names=list(names)
    if not names or len(names)!=len(set(names)) or any(not isinstance(s,str) for s in names):
        raise ValueError('Expected unique feature names in D-only manifest')
    if set(names)-BASE_FEATURES: raise ValueError('Unregistered feature: '+str(sorted(set(names)-BASE_FEATURES)))
    keys=set(); x=[]; fields={k:[] for k in ('d','c','p','pk','f','fk','r','rk')}
    for row in rows:
        d=day(row['date']);c=row['ts_code']; key=(d,c)
        if not isinstance(c,str) or key in keys: raise ValueError(f'Invalid/duplicate event {key}')
        keys.add(key); features=row['features']
        if not isinstance(features,dict) or not set(features).intersection(names) or set(features)-set(names):
            raise ValueError(f'D-only manifest mismatch on {key}')
        x.append([number(features.get(k)) for k in names]);fields['d'].append(d);fields['c'].append(c)
        for label,known,val_i,known_i in [('promotion_label','promotion_known_date','p','pk'),('fill_label','fill_known_date','f','fk'),('net_return','exit_date','r','rk')]:
            value=number(row.get(label)); datum=row.get(known)
            when=day(datum) if datum else 0
            if np.isfinite(value) and (when<=d or (val_i in ('p','f') and value not in (0,1))):
                raise ValueError(f'Invalid chronology or target ({label}, {known}) for {key}')
            if when>as_of: value=np.nan
            if val_i=='r' and np.isfinite(value) and fields['f'][-1]==1:
                require_profit_label_clock(row,clock)
            fields[val_i].append(value);fields[known_i].append(when)
        if (np.isfinite(fields['r'][-1]) and fields['f'][-1]!=1 and
            not (fields['f'][-1]==0 and fields['r'][-1]==0)):
            raise ValueError(f'Return must be conditional on a fill: {key}')
        if np.isfinite(fields['r'][-1]) and fields['f'][-1]==1 and fields['fk'][-1]>=fields['rk'][-1]:
            raise ValueError(f'Exit must follow entry session: {key}')
    a={k:np.asarray(v) for k,v in fields.items()}; a['x']=np.asarray(x,dtype=np.float64)
    return a

def mature(d, when, y, start):
    return (d < start) & (when>0) & (when < start) & np.isfinite(y)

def params(conf):
    return dict(learning_rate=conf.learning_rate,max_iter=conf.max_iter,max_leaf_nodes=conf.max_leaf_nodes,
                min_samples_leaf=conf.min_samples_leaf,l2_regularization=conf.l2_regularization,
                early_stopping=False,random_state=conf.random_state)

def fit_cls(x,y,mask,valid,conf):
    vals=y[mask]
    if len(set(vals))==1:
        mean=float((vals.sum()+1)/(len(vals)+2)); return np.full(len(valid),mean),{'smoothed_constant':mean}
    model=Classifier(**params(conf)).fit(x[mask],vals.astype(int))
    return model.predict_proba(x[valid])[:,1],model

def ready(mask,date,min_rows,min_days):
    return int(mask.sum())>=min_rows and len(np.unique(date[mask]))>=min_days

def snapshot_mask(mask, d, when):
    return {'rows':int(mask.sum()), 'days':int(len(np.unique(d[mask]))),
            'latest_signal_date':str(d[mask].max()) if mask.any() else None,
            'latest_label_available':str(when[mask].max()) if mask.any() else None}

def run(rows, feature_names, as_of, conf=Config(), *, profit_target_clock=None):
    asof=day(as_of); earliest_eval=day(conf.eval_start); clock=policy_for_exit_date(as_of) if profit_target_clock is None else profit_target_clock
    a=prepare(rows,feature_names,asof,profit_target_clock=clock)
    d,c,x=a['d'],a['c'],a['x']; n=len(d); q=quarter(d); folds=[]; recent=None
    prob,pr_pct,fill,reg,baseline=(np.full(n,np.nan) for _ in range(5))
    pr_rank,rank,brank=(np.zeros(n,dtype=int) for _ in range(3));oof_block=np.zeros(n,dtype=int)
    by_date={}; sd=np.r_[0,np.flatnonzero(d[1:]!=d[:-1])+1]; ed=np.r_[sd[1:],n]
    for i,j in zip(sd,ed): by_date[d[i]]=np.arange(i,j)
    for fq in np.unique(q):
        idx=np.flatnonzero(q==fq);start=int(d[idx[0]])
        ptrain=mature(d,a['pk'],a['p'],start); ftrain=mature(d,a['fk'],a['f'],start)
        use=mature(d,a['rk'],a['r'],start) & ftrain & (a['f']==1) & np.isfinite(prob) & np.isfinite(pr_pct) & (oof_block>0) & (oof_block<fq)
        meta={'quarter':int(fq),'first_signal_date':str(start),'last_signal_date':str(d[idx[-1]]),'test_rows':len(idx),
              'promotion_training':snapshot_mask(ptrain,d,a['pk']),'fill_training':snapshot_mask(ftrain,d,a['fk']),
              'regression_training_same_rows_both_heads':snapshot_mask(use,d,a['rk']),'return_oof_max_source_quarter':int(oof_block[use].max()) if use.any() else None}
        ps=fs=None
        if ready(ptrain,d,conf.min_classifier_rows,conf.min_classifier_dates):
            prob[idx],ps=fit_cls(x,a['p'],ptrain,idx,conf);oof_block[idx]=fq
            for dd in np.unique(d[idx]):
                jj=by_date[dd];pr_rank[jj],pr_pct[jj]=rank_pool(prob[jj],c[jj])
        if ready(ftrain,d,conf.min_classifier_rows,conf.min_classifier_dates):
            fill[idx],fs=fit_cls(x,a['f'],ftrain,idx,conf)
        meta['return_fit']=False
        if ps is not None and fs is not None and start>=earliest_eval and ready(use,d,conf.min_regression_rows,conf.min_regression_dates):
            xmin=np.column_stack((x,prob,pr_pct))
            lo,hi=np.quantile(a['r'][use],[conf.clip_lo,conf.clip_hi]); yy=np.clip(a['r'][use],lo,hi)
            # New training per quarter. Both heads see exactly the same realized trades.
            base_model=Regressor(**params(conf)).fit(x[use],yy)
            model=Regressor(**params(conf)).fit(xmin[use],yy)
            baseline[idx]=base_model.predict(x[idx]);reg[idx]=model.predict(xmin[idx])
            for dd in np.unique(d[idx]):
                jj=by_date[dd]
                rank[jj]=rank_pool(fill[jj]*reg[jj],c[jj])[0]
                brank[jj]=rank_pool(fill[jj]*baseline[jj],c[jj])[0]
            meta.update(return_fit=True,return_training_clip_low=float(lo),return_training_clip_high=float(hi))
            recent={'quarter':int(fq),'profit_model_target_exit_clock':clock,'promotion_classifier':ps,'fill_classifier':fs,
                    'conditional_regressor':model,'conditional_regressor_without_promotion':base_model}
        folds.append(meta)
    def f(v):return float(v) if np.isfinite(v) else None
    pred=[]
    for i in range(n):
        score=f(fill[i]*reg[i]);bscore=f(fill[i]*baseline[i]);k=int(rank[i]) or None; top=k is not None and k<=conf.top_k
        t={'date':str(d[i]),'profit_model_target_exit_clock':clock,'ts_code':str(c[i]),'fold':int(q[i]),'status':'SCORED' if k else 'WARMUP',
           'p_promotion':f(prob[i]),'promotion_rank':int(pr_rank[i]) or None,'promotion_percentile':f(pr_pct[i]),'p_fill':f(fill[i]),
           'n_missing_d_features':int(np.isnan(x[i]).sum()),'expected_net_if_filled':f(reg[i]),'order_score':score,'profit_rank':k,
           'baseline_expected_net_if_filled':f(baseline[i]),'baseline_score':bscore,'baseline_rank':int(brank[i]) or None,
           'candidate_top10':top,'execution_status':'NOT_SCORED' if k is None else ('NOT_SELECTED' if not top else ('TRADE' if score>0 else 'NO_TRADE_NONPOSITIVE'))}
        pred.append(t)
    return pred,folds,recent,a

def summarise(pred,a,conf):
    s={'rows':len(pred),'scored':sum(r['status']=='SCORED' for r in pred),'scored_days':len({r['date'] for r in pred if r['status']=='SCORED'})}
    for name,field in [('combined','profit_rank'),('without_promotion','baseline_rank'),('promotion_only','promotion_rank')]:
        mask=np.array([v['status']=='SCORED' and v[field] is not None and v[field]<=conf.top_k for v in pred])
        closed=mask & (a['f']==1) & np.isfinite(a['r']); no_fill=mask & (a['f']==0)
        values=a['r'][closed]
        s[name]=dict(opportunities=int(mask.sum()),closed_trades=int(closed.sum()),unfilled=int(no_fill.sum()),
              pending_or_unknown=int((mask&~(closed|no_fill)).sum()),mean_after_cost_filled=float(values.mean()) if len(values) else None,
              net_units=float(values.sum()),mean_after_cost_per_known_slot=float(values.sum()/(closed|no_fill).sum()) if (closed|no_fill).any() else None,
              win_rate_filled=float((values>0).mean()) if len(values) else None)
    for name,target,score in [('promotion','p','p_promotion'),('fill','f','p_fill')]:
        known=[(r[score],a[target][i]) for i,r in enumerate(pred) if r['status']=='SCORED' and r[score] is not None and np.isfinite(a[target][i])]
        if known:
            p,y=np.array(known).T;s[name+'_diagnostics']=dict(n=len(known),mean_predicted=float(p.mean()),observed_rate=float(y.mean()),brier=float(np.mean((p-y)**2)))
    s['execution_status']=dict(collections.Counter(r['execution_status'] for r in pred))
    return s

def cli(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--as-of',required=True);p.add_argument('--manifest',type=Path,help='JSON array of registered D-only feature names (or object with features).')
    p.add_argument('--profit-target-clock', choices=(CURRENT_EXIT_CLOCK,LEGACY_EXIT_CLOCK), help='Instruction represented by the supplied net-return labels. Defaults to the policy at --as-of. Explicit 10:00 reproduces the legacy experiment.')
    ns=p.parse_args(argv);data=read_jsonl(ns.input);names=json.loads(ns.manifest.read_text()) if ns.manifest else sorted(BASE_FEATURES)
    if isinstance(names,dict):names=names['features']
    conf=Config()
    with threadpool_limits(limits=1):pred,folds,artifact,a=run(data,names,ns.as_of,conf,profit_target_clock=ns.profit_target_clock)
    ns.out.mkdir(parents=True,exist_ok=True)
    summary=summarise(pred,a,conf);summary.update(as_of=ns.as_of,profit_model_target_exit_clock=ns.profit_target_clock or policy_for_exit_date(ns.as_of),feature_names=names,config=asdict(conf),input_sha256=hashlib.sha256(ns.input.read_bytes()).hexdigest(),
       method='Quarterly expanding windows; mature labels strictly before quarter; OOF promotion and within-day tie-adjusted percentile; score = estimated P(fill) times expected net return given fill; candidate top10 includes negative scores; TRADE requires a positive score.')
    def dump(name,value):(ns.out/name).write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf8')
    tmp=ns.out/'predictions.tmp.gz'
    with gzip.open(tmp,'wt',encoding='utf8') as h:
        for v in pred: h.write(json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
    tmp.replace(ns.out/'predictions.jsonl.gz');dump('summary.json',summary);dump('folds.json',folds)
    if artifact:
        import joblib
        joblib.dump({**artifact,'features':names,'config':asdict(conf),'as_of':ns.as_of},ns.out/'latest_quarter.joblib',compress=3)
    print(json.dumps({k:summary[k] for k in ['rows','scored','scored_days','combined','without_promotion','execution_status']},ensure_ascii=False))
if __name__=='__main__':cli()
