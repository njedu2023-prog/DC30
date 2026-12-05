"""Score one complete signal day from a trusted, frozen DC30 quarterly model.

Input is JSONL[.gz] with date, ts_code, features and optional name. No future
prices, labels or trades are needed. Source must supply the whole D universe.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
from threadpoolctl import threadpool_limits
from .exit_policy import CURRENT_EXIT_CLOCK, LEGACY_EXIT_CLOCK, EFFECTIVE_DATE, TIMEZONE, first_bar_end, policy_for_exit_date
from .models import BASE_FEATURES, day, number, quarter, rank_pool

def p1(model,x):
    if isinstance(model,dict):
        return np.full(len(x),float(model['smoothed_constant']))
    return model.predict_proba(x)[:,1]

def score_policy(bundle, signal_date, planned_exit_date):
    # Pre-cutover native model bundles did not record their only supported target.
    target=bundle.get('profit_model_target_exit_clock')
    if target is None and bundle.get('as_of') and policy_for_exit_date(bundle['as_of'])==LEGACY_EXIT_CLOCK:
        target=LEGACY_EXIT_CLOCK
    if target is not None and target not in (CURRENT_EXIT_CLOCK,LEGACY_EXIT_CLOCK):raise ValueError('Unknown frozen model target')
    if planned_exit_date:
        if day(planned_exit_date)<=day(signal_date):raise ValueError('Scheduled T+1 sale must follow the signal date')
        planned=policy_for_exit_date(planned_exit_date)
    else:
        # U follows D. Once D reaches the cutover the clock is known even if U is unavailable.
        planned=CURRENT_EXIT_CLOCK if signal_date>=EFFECTIVE_DATE else None
    return dict(profit_model_target_exit_clock=target,planned_exit_date=planned_exit_date,
                planned_exit_clock=planned,exit_timezone=TIMEZONE,first_exit_bar_end=first_bar_end(planned) if planned else None)

def infer(bundle, observations, signal_date, *, planned_exit_date=None):
    d=day(signal_date)
    if quarter(d)!=bundle['quarter']:
        raise ValueError('The model and signal date belong to different quarters. Fit the corresponding quarter first.')
    vs=sorted([v for v in observations if v['date']==signal_date],key=lambda v:v['ts_code'])
    if not vs:raise ValueError('No candidates provided for this date')
    codes=np.asarray([v['ts_code'] for v in vs])
    if len(set(codes))!=len(codes):raise ValueError('Duplicate stock in daily pool')
    exits={v['U'] for v in vs if v.get('U')}
    if planned_exit_date is not None:exits.add(planned_exit_date)
    if len(exits)>1:raise ValueError('Conflicting scheduled exit dates within day')
    policy=score_policy(bundle,signal_date,next(iter(exits),None))
    cols=list(bundle['features'])
    if not cols or (set(cols)-BASE_FEATURES):raise ValueError('Unexpected frozen feature list')
    if any(not isinstance(v['features'],dict) or not (set(v['features'])<=set(cols)) for v in vs):
        raise ValueError('Unexpected D-close feature')
    # A schema error is different from a genuinely missing measurement encoded as null.
    if any(not (set(v['features'])&set(cols)) for v in vs):raise ValueError('Every candidate needs a D-close feature record')
    x=np.asarray([[number(v['features'].get(k)) for k in cols] for v in vs],dtype=float)
    with threadpool_limits(limits=1):
        pp=p1(bundle['promotion_classifier'],x); rank,pct=rank_pool(pp,codes)
        pf=p1(bundle['fill_classifier'],x)
        ret=bundle['conditional_regressor'].predict(np.column_stack([x,pp,pct]))
        score=pf*ret; final,_=rank_pool(score,codes)
    return sorted([dict(date=signal_date,ts_code=str(code),name=v.get('name'),profit_rank=int(final[i]),promotion_rank=int(rank[i]),
                        p_promotion=float(pp[i]),p_fill=float(pf[i]),expected_net_if_filled=float(ret[i]),order_score=float(score[i]),
                        candidate_top10=bool(final[i]<=bundle['config']['top_k']),model_positive=bool(score[i]>0),**policy) for i,(code,v) in enumerate(zip(codes,vs))],key=lambda v:v['profit_rank'])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',required=True,type=Path,help='Only use a trusted, self-generated joblib file.')
    p.add_argument('--input',required=True,type=Path);p.add_argument('--date',required=True)
    p.add_argument('--out',required=True,type=Path);p.add_argument('--expected-count',type=int,help='Cross-check the independently enumerated first-board pool size')
    p.add_argument('--planned-exit-date',help='T+1 from the source exchange-session calendar (YYYYMMDD); can also be supplied as U in input rows.')
    ns=p.parse_args();opener=gzip.open if str(ns.input).endswith('.gz') else open
    with opener(ns.input,'rt',encoding='utf8') as f:
        result=infer(joblib.load(ns.model),(json.loads(line) for line in f if line.strip()),ns.date,planned_exit_date=ns.planned_exit_date)
    if ns.expected_count is not None and len(result)!=ns.expected_count:raise ValueError('Incomplete first-board pool')
    ns.out.parent.mkdir(parents=True,exist_ok=True)
    ns.out.write_text(json.dumps(dict(signal_date=ns.date,status='RESEARCH_ONLY',pool_size=len(result),
                              **{k:result[0][k] for k in ('profit_model_target_exit_clock','planned_exit_date','planned_exit_clock','first_exit_bar_end','exit_timezone')},
                              model_sha256=hashlib.sha256(ns.model.read_bytes()).hexdigest(),rows=result),ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf8')

if __name__=='__main__':main()
