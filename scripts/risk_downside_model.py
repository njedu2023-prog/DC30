#!/usr/bin/env python3
"""Quarterly DC30 downside risk, conditional on actual simulated entry and settlement.

Four mutually exclusive classes: no event, net <= -9% only, delayed exit only,
both. All three reported risk probabilities derive from this same distribution.
For a new D, prepare today's feature snapshot using 'snapshot', then 'score'.
Use only locally generated, trusted joblib bundles. No trade is submitted.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
import math
import sys
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'scripts'))
from dc30.context_v2 import CONTEXT_FEATURES,iterate,ranks
from direct_exit_rank import BASE,quarter

ORIG=BASE+CONTEXT_FEATURES
CONTEXT=('risk_amount_percentile','risk_120d_closed_log1p','risk_120d_bad','risk_120d_loss9','risk_120d_delay',
         'risk_similar_120d_closed_log1p','risk_similar_120d_bad','risk_similar_120d_loss9','risk_similar_120d_delay')
PEER=('peer_sealed_count','peer_broken_count','peer_seal_rate','peer_log_amount_vs_median')
MISSING=tuple('missing_'+k for k in PEER)
CORE=tuple(ORIG)+CONTEXT
FULL=CORE+PEER+MISSING
FORMAT='DC30.settled-downside.v1'
PARAMS=dict(max_iter=50,max_leaf_nodes=7,min_samples_leaf=120,learning_rate=.045,
            l2_regularization=22.,early_stopping=False,random_state=301)
WINDOW=120;SIMILAR_PRIOR=25;SHRINK=.1
TARGET_START='20211206';ASOF='20261204'
def key(r):return r['date'],r['ts_code']
def read(path):
    with (gzip.open(path,'rt',encoding='utf8') if str(path).endswith('.gz') else open(path,encoding='utf8')) as f:
        return [json.loads(line) for line in f if line.strip()]
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf8')
def gzout(p,rows):
    tmp=p.with_name(p.name+'.part')
    with tmp.open('wb') as b:
        with gzip.GzipFile(filename='',fileobj=b,mode='wb',mtime=0,compresslevel=5) as f:
            for v in rows:f.write((json.dumps(v,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n').encode())
    tmp.replace(p)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def label(r,asof):
    v=r.get('net_return');d=r['date'];day=r.get('exit_date');f=r.get('fill_label')
    if v is None:
        if day is not None:raise ValueError('Exit date without realized return')
        return None,None
    if f!=1 or not day or not d<r['fill_known_date']<day or not math.isfinite(v):
        raise ValueError('Invalid settled conditional label/date')
    if day>asof:return None,None
    sess=r.get('delay_sessions');minute=r.get('delay_minutes_in_session')
    if sess is None or minute is None:return None,None
    if sess<0 or minute<0 or (r.get('U') and day<r['U']):raise ValueError('Invalid settlement delay')
    lag=bool(sess>0 or minute>0 or (r.get('U') and day>r['U']))
    return int(v<=-.09)+2*int(lag),day

def context_bin(f,p):
    s=f['last_seal_minutes_from_0930'];o=f['d_open_times']
    return ((-1 if s is None else 0 if s<=30 else 2 if s>=300 else 1),
            (-1 if o is None else int(o>0)),(-1 if p is None else 0 if p<1/3 else 1 if p<2/3 else 2))
def marginal(freq):
    return (freq[1]+freq[2]+freq[3],freq[1]+freq[3],freq[2]+freq[3])
def lag_context(dayrows,calendar):
    """Condition on features from the originating signal. Include only prior exit days strictly before D."""
    releases=defaultdict(list)
    for d,group in dayrows.items():
        pct=ranks([z['features']['traded_amount_log1p_10k_cny'] for z in group])
        for row,x in zip(group,pct):
            b=context_bin(row['features'],x);row['_risk_group']=b;row['features']['risk_amount_percentile']=x
            y,when=row['risk_label'],row['risk_known']
            if y is not None:
                if not d<when:raise ValueError('Future price masquerading as D label')
                releases[when].append((b,y))
    global_count=np.zeros(4,dtype=int);hist=defaultdict(lambda:np.zeros(4,dtype=int))
    calset=set(calendar)
    if any(calendar[0]<=v<=calendar[-1] and v not in calset for v in releases):raise ValueError('Exit date absent from calendar')
    for i,d in enumerate(calendar):
        for j,w in [(i-1,1),(i-WINDOW-1,-1)]:
            if j<0:continue
            for b,y in releases.get(calendar[j],()):
                hist[b][y]+=w;global_count[y]+=w
        if d not in dayrows:continue
        n=int(global_count.sum());rates=marginal(global_count/n) if n else (None,None,None)
        for row in dayrows[d]:
            h=hist[row.pop('_risk_group')];hn=int(h.sum())
            sr=marginal((h+SIMILAR_PRIOR*global_count/n)/(hn+SIMILAR_PRIOR)) if n else (None,None,None)
            row['features'].update(dict(zip(CONTEXT[1:],(math.log1p(n),*rates,math.log1p(hn),*sr))))

def peer_map(path,asof):
    if path is None:return {}
    result={}
    for r in read(path):
        if r['date']>asof:continue
        z=r['features'];k=key(r)
        if k in result or set(z)!=set(PEER):raise ValueError(f'Duplicate or erroneous D peer schema: {k}')
        for field,v in z.items():
            if v is not None and (not isinstance(v,(int,float)) or not math.isfinite(v) or (field in PEER[:2] and v<0) or (field=='peer_seal_rate' and not 0<=v<=1)):
                raise ValueError(f'Invalid D peer measurement {field}: {k}')
        result[k]=z
    return result

def load(pre,main,calendar,peer,asof):
    a=[r for r in read(pre) if r['date']<=asof];b=[r for r in read(main) if r['date']<=asof]
    if not a or not b or max(r['date'] for r in a)>=min(r['date'] for r in b):raise ValueError('Pre/main histories must both be supplied and disjoint')
    source=a+b;dates=sorted({r['date'] for r in source})
    cal=[d for d in json.loads(calendar.read_bytes()) if dates[0]<=d<=dates[-1]]
    pm=peer_map(peer,asof);npeer=len(pm);unmapped=allnull=0;by=defaultdict(list)
    for r,context,prior in iterate(source,cal):
        k=key(r);f={**r['features'],**prior,**context}
        if set(f)!=set(ORIG):raise ValueError('Invalid native D feature schema')
        pv=pm.pop(k,None)
        if pv is None:unmapped+=1;pv=dict.fromkeys(PEER)
        allnull+=all(x is None for x in pv.values())
        f.update(pv);f.update({m:int(pv[v] is None) for v,m in zip(PEER,MISSING)})
        y,known=label(r,asof)
        by[k[0]].append(dict(date=k[0],ts_code=k[1],name=r.get('name'),features=f,risk_label=y,risk_known=known))
    if pm:raise ValueError('Peer file has rows outside the D universe')
    lag_context(by,cal)
    result=[z for d in sorted(by) for z in sorted(by[d],key=lambda r:r['ts_code'])]
    audit=dict(input_rows=len(source),prehistory_rows=len(a),peer_records=npeer,unmapped_peer_rows=unmapped,
               all_four_peer_measurements_absent=allnull,known_settled=sum(z['risk_label'] is not None for z in result))
    return result,audit

def matrix(rows,cols):
    xx=[]
    for z in rows:
        f=z['features']
        if not set(cols)<=set(f) or set(f)-set(FULL):raise ValueError('Missing or unexpected D risk feature fields')
        vals=[f[c] for c in cols]
        if any(v is not None and (not isinstance(v,(float,int,np.floating)) or not math.isfinite(v)) for v in vals):raise ValueError('Nonfinite D risk feature')
        xx.append(vals)
    return np.asarray(xx,dtype=float)
def fit(x,y,signal_dates):
    n=len(y);counts=np.bincount(y,minlength=4) if n else np.zeros(4,int)
    freq=counts/n if n else None;bad=int(n-counts[0])
    ready=bool(n>=500 and len(set(signal_dates))>=40 and bad>=10 and counts[0]>=10)
    mod=None if not ready else HistGradientBoostingClassifier(**PARAMS).fit(x,y)
    return dict(ready=ready,estimator=mod,training_frequency=freq.tolist() if n else None),counts.tolist()
def probabilities(bundle,x):
    model=bundle['model'];freq=model['training_frequency'];n=len(x)
    if freq is None:return [(None,)*6 for _ in range(n)]
    freq=np.asarray(freq,dtype=float);out=np.repeat(freq[None,:],n,axis=0)
    est=model['estimator']
    if est is not None:
        p=est.predict_proba(x)
        aligned=np.zeros_like(out);aligned[:,est.classes_.astype(int)]=p
        out=(1-SHRINK)*aligned+SHRINK*out
    base=marginal(freq)
    return [tuple(float(a) for a in (*marginal(z),*base)) for z in out]
def predict_rows(b,x,ds,codes):
    ps=probabilities(b,x)
    return [dict(date=str(d),ts_code=str(c),fold=b['quarter'],cutoff=b['first_eligible_signal'],latest_label_date=b['latest_training_label'],ready=b['model']['ready'],
                 **dict(zip(('p_bad','p_loss9','p_delay','base_bad','base_loss9','base_delay'),p))) for d,c,p in zip(ds,codes,ps)]

def infer_day(bundle,observations,signal_date,expected_count=None):
    if bundle['format']!=FORMAT or quarter(signal_date)!=bundle['quarter'] or signal_date<bundle['first_eligible_signal']:
        raise ValueError('Risk freeze not valid for this D')
    latest=bundle.get('latest_training_label')
    if latest is not None and latest>=bundle['first_eligible_signal']:
        raise ValueError('Risk freeze contains labels at or after its training cutoff')
    g=sorted((z for z in observations if z['date']==signal_date),key=lambda r:r['ts_code'])
    if not g or len({r['ts_code'] for r in g})!=len(g) or (expected_count is not None and len(g)!=expected_count):
        raise ValueError('Empty/duplicate/incomplete D pool')
    if any(not math.isclose(z['features']['d_day_firstboards_log1p'],math.log1p(len(g)),abs_tol=1e-10,rel_tol=0) for z in g):
        raise ValueError('D sum of candidates inconsistent with pool-size feature')
    with threadpool_limits(limits=1):
        return predict_rows(bundle,matrix(g,bundle['features']),[signal_date]*len(g),[z['ts_code'] for z in g])

def train(rows,mode,target_start):
    cols=FULL if mode=='full' else CORE
    x=matrix(rows,cols);ds=np.asarray([z['date'] for z in rows]);codes=np.asarray([z['ts_code'] for z in rows])
    available=np.asarray([z['risk_known'] or '99999999' for z in rows]);y=np.array([-1 if z['risk_label'] is None else z['risk_label'] for z in rows])
    q=np.array([quarter(d) for d in ds]);out=[];folds=[];bundle=None
    for fq in sorted(set(q[ds>=target_start])):
        inq=np.flatnonzero(q==fq);start=str(ds[inq[0]])
        use=(available<start)&(ds<start)&(y>=0)
        pred=inq[ds[inq]>=target_start]
        model,counts=fit(x[use],y[use],ds[use]);last=str(max(available[use])) if use.any() else None
        bundle=dict(format=FORMAT,mode=mode,quarter=int(fq),first_eligible_signal=start,latest_training_label=last,
                    latest_label_date=last,features=list(cols),model=model,params=PARAMS,prediction_shrink_to_training=SHRINK)
        out.extend(predict_rows(bundle,x[pred],ds[pred],codes[pred]))
        folds.append(dict(quarter=int(fq),ready=model['ready'],cutoff=start,latest_training_signal=str(max(ds[use])) if use.any() else None,
                     latest_training_label=last,rows=int(use.sum()),days=len(set(ds[use])),class_counts=counts,
                     base_bad=(sum(counts[1:])/sum(counts)) if sum(counts) else None,
                     prior_dated_settlements_not_mature_at_boundary=int(((ds<start)&(y>=0)&(available>=start)).sum()),
                     prior_rows_without_closed_conditional_label_asof=int(((ds<start)&(y<0)).sum()),predicted_rows=len(pred)))
    return out,folds,bundle

def quality_report(pred,rows):
    from sklearn.metrics import roc_auc_score,average_precision_score
    lab={key(z):z['risk_label'] for z in rows}
    by=defaultdict(list)
    for z in pred:by[z['date']].append(z)
    groups={}
    for d,g in by.items():
        order=sorted(g,key=lambda z:(z['p_bad'] if z['p_bad'] is not None else -1,z['ts_code']))
        for i,z in enumerate(order):groups[key(z)]=min(4,(i*5)//len(order))
    out={}
    for field,base,target in [('p_bad','base_bad',lambda c:c!=0),('p_loss9','base_loss9',lambda c:(c&1)!=0),('p_delay','base_delay',lambda c:(c&2)!=0)]:
        obs=[(z,lab[key(z)]) for z in pred if z['ready'] and lab[key(z)] is not None and z[field] is not None]
        if not obs:continue
        y=np.array([target(c) for z,c in obs],dtype=int);pr=np.array([z[field] for z,c in obs]);bb=np.array([z[base] for z,c in obs])
        grp=np.array([groups[key(z)] for z,c in obs])
        out[field]=dict(settled=len(y),events=int(y.sum()),observed_rate=float(y.mean()),mean_predicted=float(pr.mean()),
            auc=float(roc_auc_score(y,pr)) if np.unique(y).size==2 else None,
            average_precision=float(average_precision_score(y,pr)) if y.any() else None,
            brier=float(np.mean((pr-y)**2)),fold_prior_brier=float(np.mean((bb-y)**2)),
            realized_in_cross_sectional_union_risk_quintiles=[dict(quintile=j+1,settled=int((grp==j).sum()),events=int(y[grp==j].sum()),observed_rate=float(y[grp==j].mean())) for j in range(5) if (grp==j).any()])
    return out
def snapshot(rows,date):
    return [{k:r[k] for k in ('date','ts_code','name','features')} for r in rows if r['date']==date]
def main():
    parent=ROOT/'研究结果';out=parent/'DC30尾部风险-20261204';v2=parent/'DC30条件盈利模型-20261204'
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    trainp=sub.add_parser('train');snap=sub.add_parser('snapshot')
    for cl in [trainp,snap]:
        cl.add_argument('--pre',type=Path,default=parent/'DC30首板盈1至盈10-20261204/prehistory-input.jsonl.gz')
        cl.add_argument('--main',type=Path,default=parent/'DC30原生首板-20261204/input.jsonl.gz')
        cl.add_argument('--calendar',type=Path,default=v2/'context-calendar.json')
        cl.add_argument('--peer',type=Path,default=out/'peer.jsonl.gz')
        cl.add_argument('--date',default=ASOF)
    trainp.add_argument('--mode',choices=['full','core','both'],default='both');trainp.add_argument('--start',default=TARGET_START)
    trainp.add_argument('--out',type=Path,default=out);snap.add_argument('--out',type=Path,required=True)
    score=sub.add_parser('score');score.add_argument('--features',type=Path,required=True);score.add_argument('--model',type=Path,required=True)
    score.add_argument('--date',required=True);score.add_argument('--expected-count',type=int);score.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.action=='score':
        result=infer_day(joblib.load(a.model),read(a.features),a.date,a.expected_count);a.out.parent.mkdir(parents=True,exist_ok=True);write(a.out,result);return
    peer=None if a.action=='train' and a.mode=='core' else a.peer
    rows,source_audit=load(a.pre,a.main,a.calendar,peer,a.date);ss=snapshot(rows,a.date)
    if not ss:raise ValueError('Requested date absent from archive')
    if a.action=='snapshot':
        a.out.parent.mkdir(parents=True,exist_ok=True);gzout(a.out,ss);return
    modes=['core','full'] if a.mode=='both' else [a.mode];a.out.mkdir(parents=True,exist_ok=True)
    for mode in modes:
        with threadpool_limits(limits=1):pred,folds,b=train(rows,mode,a.start)
        name='risk' if mode=='full' else 'risk-core'
        gzout(a.out/(name+'.jsonl.gz'),pred);write(a.out/(name+'-folds.json'),folds)
        model_file=a.out/(name+'-latest.joblib');joblib.dump(b,model_file,compress=3)
        sc=infer_day(joblib.load(model_file),ss,a.date,len(ss))
        expected=[z for z in pred if z['date']==a.date]
        if sc!=expected:raise ValueError('Independent frozen day did not replicate')
        snaprows=ss if mode=='full' else [{**z,'features':{c:z['features'][c] for c in CORE}} for z in ss]
        gzout(a.out/(name+'-latest-features.jsonl.gz'),snaprows);write(a.out/(name+'-latest.json'),sc);gzout(a.out/(name+'-latest.jsonl.gz'),sc)
        audit=dict(mode=mode,first=pred[0]['date'],last=pred[-1]['date'],predicted_rows=len(pred),predicted_dates=len({z['date'] for z in pred}),
                   ready_rows=sum(z['ready'] for z in pred),core_features=list(CORE),model_features=b['features'],frozen_latest_quarter=b['quarter'],
                   training_asof=b['latest_training_label'],latest_label_date=b['latest_training_label'],cutoff=b['first_eligible_signal'],latest_model=model_file.name,latest_scores=(name+'-latest.jsonl.gz'),label='settled fill: net_return <= -0.09 or verified delayed exit relative to original U 10:00 target; not payable-broker execution',
                   similarity='Last 120 exchange sessions of exit confirmations strictly before D. Group = last seal <=30/30..300/>=300 minutes, D reopened, D amount thirds; missing categories explicit. Similar-group counts shrunk with 25 pool-equivalent observations.',
                   estimates='4-class HGB; empirical training fallback when fewer than 500 settled, 40 days or 10 positive/negative examples; null when zero outcomes; ready indicates fitted classifier.',
                   source=source_audit,inputs={k:digest(getattr(a,k)) for k in ('pre','main','calendar')},frozen_model_sha256=digest(model_file),
                   predictions_sha256=digest(a.out/(name+'.jsonl.gz')),D_only_reproduced=len(sc),risk_prediction_shrinkage=SHRINK)
        if mode=='full':audit['inputs']['peer']=digest(a.peer)
        write(a.out/(name+'-audit.json'),audit);write(a.out/(name+'-quality.json'),quality_report(pred,rows));print(name,len(pred),len(folds),audit['predictions_sha256'],flush=True)
    freeze_manifest={'as_of':a.date,'model_scope':'P(loss9 or delayed exit | filled, closed, D information)','read_only_scores':{}}
    for name in ['risk','risk-core']:
        audit_path=a.out/(name+'-audit.json')
        if not audit_path.exists():continue
        acc=json.loads(audit_path.read_bytes())
        if acc['last']!=a.date:continue
        sc_file=a.out/(name+'-latest.jsonl.gz')
        freeze_manifest['read_only_scores'][name]={'file':sc_file.name,'sha256':digest(sc_file),'rows':acc['D_only_reproduced'],
            'model_file':acc['latest_model'],'model_sha256':acc['frozen_model_sha256'],'first_eligible_signal':acc['cutoff'],
            'latest_training_label':acc['latest_label_date'],'checked_d_only_score':'all rows identical'}
    write(a.out/'risk-freeze-manifest.json',freeze_manifest)
if __name__=='__main__':main()
