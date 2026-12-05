#!/usr/bin/env python3
"""Rebuild the continuous-history DC30 v1 quarter and verify its frozen full-pool scores.

The full prequential replay preserves out-of-fold promotion scores used to train
the return models. Inputs are local DC30 archives. This script does not modify
the old v1 model or its rankings.
"""
from __future__ import annotations
import argparse
import json
import os
import sys
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import joblib
import sklearn
import numpy as np
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'scripts'))
from dc30.models import BASE_FEATURES,Config,day,quarter,read_jsonl,run
from dc30.score_day import infer
from extend_firstboard_rankings import digest,recompute_priors

def main(argv=None):
    research=ROOT/'研究结果';base=research/'DC30首板盈1至盈10-20261204';out=research/'DC30直接退出收益-20261204'
    p=argparse.ArgumentParser(description=__doc__)
    for k,path in [('pre',base/'prehistory-input.jsonl.gz'),('main',research/'DC30原生首板-20261204/input.jsonl.gz'),
                   ('manifest',ROOT/'research/feature_names.json'),('reference',base/'continuous_predictions.jsonl.gz'),('out',out)]:
        p.add_argument('--'+k,default=path,type=Path)
    p.add_argument('--date',default='20261204');a=p.parse_args(argv)
    day(a.date);cols=json.loads(a.manifest.read_bytes())
    if len(cols)!=16 or set(cols)!=BASE_FEATURES:raise ValueError('Wrong v1 feature manifest')
    pre=[r for r in read_jsonl(a.pre) if r['date']<=a.date];target=[r for r in read_jsonl(a.main) if r['date']<=a.date]
    if not pre or not target or max(r['date'] for r in pre)>=min(r['date'] for r in target):raise ValueError('Warmup and main history must be disjoint')
    if not any(r['date']==a.date for r in target):raise ValueError('Date absent from main data')
    if any(set(r['features'])!=set(cols) for r in pre+target):raise ValueError('Expected the 16 native D features in every row')
    recompute_priors(target,compare=True)
    combined=pre+target
    replay_audit=recompute_priors(combined)
    config=replace(Config(),eval_start='20211001')
    with threadpool_limits(limits=1):
        predicted,folds,heads,_=run(combined,cols,a.date,config)
    last=folds[-1]
    if not last['return_fit'] or last['quarter']!=quarter(day(a.date)):raise ValueError('Missing requested quarter fit')
    cut=last['first_signal_date']
    latest=max(last[s]['latest_label_available'] for s in ('promotion_training','fill_training','regression_training_same_rows_both_heads'))
    if latest>=cut or last['return_oof_max_source_quarter']>=last['quarter']:raise ValueError('Chronology audit failed')
    bundle={**heads,'features':cols,'config':asdict(config),'as_of':a.date,
            'first_eligible_signal':cut,'latest_training_label':latest}
    drows=[{'date':r['date'],'ts_code':r['ts_code'],'features':r['features']} for r in target if r['date']==a.date]
    expected={r['ts_code']:r for r in read_jsonl(a.reference) if r['date']==a.date}
    current={r['ts_code']:r for r in predicted if r['date']==a.date}
    if set(expected)!=set(current) or len(drows)!=len(expected):raise ValueError('Verification pool mismatch')
    equal_fields=('profit_rank','promotion_rank','candidate_top10')
    values=('p_promotion','p_fill','expected_net_if_filled','order_score')
    def check(scored):
        if len(scored)!=len(expected):raise ValueError('Missing score(s)')
        mx={k:0. for k in values}
        for v in scored:
            for ref in (expected[v['ts_code']],current[v['ts_code']]):
                if any(v[k]!=ref[k] for k in equal_fields):raise ValueError('Rank mismatch at '+v['ts_code'])
                for k in values:
                    err=abs(float(v[k])-ref[k])
                    if not np.isfinite(err) or err>1e-12:raise ValueError(f'Frozen score mismatch: {v["ts_code"]}/{k}/{err}')
                    mx[k]=max(mx[k],err)
        return mx
    mx=check(infer(bundle,drows,a.date));a.out.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(prefix='.continuous-ref-',dir=a.out) as t:
        tmp=Path(t);model=tmp/'v1_continuous.joblib';meta=tmp/'v1_continuous_freeze.json'
        joblib.dump(bundle,model,compress=3)
        check(infer(joblib.load(model),drows,a.date))
        audit=dict(family='DC30 v1 continuous initialization (July 2020 prehistory), previous OOF return model',as_of=a.date,quarter=last['quarter'],
                   prehistory_first=min(r['date'] for r in pre),prehistory_last=max(r['date'] for r in pre),prehistory_rows=len(pre),
                   current_quarter_frozen_before=cut,latest_training_label=latest,training=last,
                   checked_signal_date=a.date,exact_match_rows=len(drows),absolute_tolerance=1e-12,
                   max_absolute_error_by_field=mx,integer_and_boolean_fields_checked=list(equal_fields),
                   features=cols,random_state=config.random_state,config=asdict(config),
                   bundle_fields=list(bundle),d_feature_contract='Date, ts_code and the 16 declared D-close fields only; historic priors initialized using the longer prehistory.',
                   three_prior_checkpoints=replay_audit['checkpoints'],inputs={k:digest(getattr(a,k)) for k in ('pre','main','reference','manifest')},
                   python=sys.version.split()[0],sklearn=sklearn.__version__,numpy=np.__version__,joblib=joblib.__version__,sha256=digest(model))
        meta.write_text(json.dumps(audit,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
        for f in (model,meta):os.replace(f,a.out/f.name)
    print(json.dumps({k:audit[k] for k in ('checked_signal_date','exact_match_rows','max_absolute_error_by_field','current_quarter_frozen_before','latest_training_label','sha256')}))
if __name__=='__main__':main()
