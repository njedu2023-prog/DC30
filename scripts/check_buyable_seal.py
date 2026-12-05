"""Independent D-close diagnosis for T buyable and T closing at the limit. Does not change any rankings."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path
from statistics import fmean

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=ROOT/'研究结果/DC30单源排序-20261204'
OUT=ROOT/'reports/20261204/rank-research/buyable-seal.json'
FIELDS=('d_gap','opens','first','last','seal_ratio','turnover','log_amount')
GROUPS=('bought_close_limit','bought_close_not_limit','open_limit_no_fill','bought_close_unknown','other_confirmed_no_fill','entry_unknown')
BANDS=('lowest','second','middle','fourth','highest')


def frac(x,n):return x/n if n else None


def observed(row,asof):
    d=row['date'];o=row['outcome']; t=o['T']; state=o['status'];filled=o['filled']
    if (filled is not None and type(filled) is not bool) or (t is not None and not d<t):raise ValueError('invalid entry or T date')
    if not t or t>asof:filled=None
    prom=row.get('promoted');pk=row.get('promotion_known_date')
    if prom is not None and (prom not in (0,1) or not pk or not t or not t<=pk):raise ValueError('invalid promotion record')
    if not pk or pk>asof:prom=None
    joint=known=None
    if filled is False:
        joint,known=False,t
        group='open_limit_no_fill' if state=='T_OPEN_LIMIT_UP' else 'other_confirmed_no_fill'
    elif filled is True and prom is not None:
        joint,known=bool(prom),max(pk,t);group='bought_close_limit' if joint else 'bought_close_not_limit'
    else:group='bought_close_unknown' if filled else 'entry_unknown'
    def ret(v,dt):
        if v is None:return None
        if not t or not dt or dt<=t or not math.isfinite(v):raise ValueError('invalid exit observation')
        return v if dt<=asof and filled is True else None
    main=ret(o.get('net_return'),o.get('known_date')) if state=='CLOSED' else None
    aux=ret(row.get('aux_net'),row.get('aux_known_date'))
    return dict(d=d,c=row['ts_code'],filled=filled,group=group,y=joint,known=known,prom=prom,main=main,aux=aux)


def returns(vals,n):
    return dict(observed=len(vals),unknown=n-len(vals),coverage=frac(len(vals),n),mean_net=fmean(vals) if vals else None,
                positive=sum(v>0 for v in vals),positive_rate=frac(sum(v>0 for v in vals),len(vals)))


def group_summary(rows):
    result={}
    for key in ('all',)+GROUPS:
        rs=rows if key=='all' else [r for r in rows if r['group']==key]
        closed=[v['main'] for v in rs if v['main'] is not None];op=[v['aux'] for v in rs if v['aux'] is not None]
        filled=sum(v['filled'] is True for v in rs);nonfill=sum(v['filled'] is False for v in rs)
        both=[v for v in rs if v['main'] is not None and v['aux'] is not None]
        result[key]=dict(candidates=len(rs),dates=len({v['d'] for v in rs}),bought=filled,confirmed_not_bought=nonfill,
            T_close_at_limit=sum(v['prom']==1 for v in rs),T_close_not_at_limit=sum(v['prom']==0 for v in rs),T_close_status_unknown=sum(v['prom'] is None for v in rs),
            U_open_aux_bought=returns(op,filled),U_10_verified_bought=returns(closed,filled),
            U_10_slots_including_confirmed_nonfills=returns(closed+[0.]*nonfill,len(rs)),
            U_open_slots_including_confirmed_nonfills=returns(op+[0.]*nonfill,len(rs)),
            jointly_observed_bought=dict(n=len(both),mean_aux=fmean(v['aux'] for v in both) if both else None,mean_main=fmean(v['main'] for v in both) if both else None))
    return result


def percentiles(vals):
    ix=sorted((v,i) for i,v in enumerate(vals) if v is not None);n=len(ix);pct=[None]*len(vals);lo=0
    while lo<n:
        hi=lo+1
        while hi<n and ix[lo][0]==ix[hi][0]:hi+=1
        mid=(lo+hi-1)/(2*(n-1)) if n>1 else .5
        for _,i in ix[lo:hi]:pct[i]=mid
        lo=hi
    return pct


def features(rows):
    # No outcomes enter design. A D appears once its candidate inventory is complete.
    byday=defaultdict(list)
    for r in rows:byday[r['date']].append(r)
    lookup={}
    for d,rs in byday.items():
        values=[]
        for k in FIELDS:
            vs=[r['f'].get(k) for r in rs]
            if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v)) for v in vs):raise ValueError('invalid D feature')
            values.append(percentiles(vs))
        for i,r in enumerate(rs):
            key=(d,r['ts_code']);vec=[col[i] for col in values]
            if key in lookup:raise ValueError('duplicate D candidate')
            lookup[key]=[2*v-1 if v is not None else 0. for v in vec]+[float(v is None) for v in vec]
    return lookup


def solve(a,b):
    z=[row[:]+[v] for row,v in zip(a,b)];n=len(b)
    for col in range(n):
        j=max(range(col,n),key=lambda i:abs(z[i][col]));z[col],z[j]=z[j],z[col];diag=z[col][col]
        if abs(diag)<1e-12:raise ValueError('singular fit')
        z[col]=[v/diag for v in z[col]]
        for k in range(n):
            if k!=col:
                multiple=z[k][col];z[k]=[v-multiple*t for v,t in zip(z[k],z[col])]
    return [v[-1] for v in z]


def fit(labels,vecs,cutoff):
    seen=[v for v in labels if v['known'] is not None and v['d']<cutoff and v['known']<cutoff];freq=Counter(r['d'] for r in seen);n=len(seen);m=len(freq);positives=sum(r['y'] for r in seen)
    info=dict(cutoff=cutoff,known_train=n,positive_train=positives,train_dates=m,last_training_known=max((r['known'] for r in seen),default=None))
    if n<40 or m<10 or min(positives,n-positives)<2:return None,info
    size=len(FIELDS)*2; mu=[0.]*size; xy=[0.]*size; xx=[[0.]*size for _ in range(size)];avg=0.
    for r in seen:
        v=vecs[r['d'],r['c']];w=1/(m*freq[r['d']]);y=int(r['y']);avg+=w*y
        for i,t in enumerate(v):
            if t:
                wt=w*t;mu[i]+=wt;xy[i]+=wt*y
                for j in range(i+1):xx[i][j]+=wt*v[j]
    for i in range(size):
        for j in range(i+1):xx[i][j]=xx[j][i]=xx[i][j]-mu[i]*mu[j]+(.25 if i==j else 0.)
    beta=solve(xx,[v-b*avg for v,b in zip(xy,mu)]);intercept=avg-sum(b*m for b,m in zip(beta,mu));return (intercept,beta),info


def score(model,rows,vecs):
    if model is None:return []
    b,beta=model;out=[];byday=defaultdict(list)
    for r in rows:byday[r['d']].append(r)
    for d,rs in sorted(byday.items()):
        raw=[b+sum(u*v for u,v in zip(beta,vecs[d,r['c']])) for r in rs]
        rank={i:k for k,i in enumerate(sorted(range(len(rs)),key=lambda j:(-raw[j],rs[j]['c'])),1)}
        for i,(r,v,p) in enumerate(zip(rs,raw,percentiles(raw))):
            out.append(({**r,'event_rank':rank[i]},min(1.,max(0.,v)),BANDS[min(4,int(5*p))]))
    return out


def summarize_scores(scored):
    result={}
    for band in ('all',)+BANDS:
        rs=[(r,s) for r,s,b in scored if b==band or band=='all'];known=[(r,s) for r,s in rs if r['y'] is not None];wins=sum(r['y'] for r,s in known);n=len(rs)
        result[band]=dict(nominated=n,days=len({r['d'] for r,s in rs}),known=len(known),unknown=n-len(known),buyable_and_sealed=wins,rate_among_known=frac(wins,len(known)),
                          all_rows_lower_bound=frac(wins,n),all_rows_upper_bound=frac(wins+n-len(known),n),mean_score_on_known=fmean(s for r,s in known) if known else None)
    return result


def held_portfolios(scored,base=None):
    # Two preselected tickets or an equal-weighted full pool. Date portfolios exist
    # only when every selected return is known. Never turn unobserved exits into cash.
    grouped=defaultdict(list)
    for r,score0,band in scored:grouped[r['d']].append(r)
    labels=('event_top2','whole_pool_equal_weight','source_base_10_top2');selections={k:{} for k in labels}
    for d,rs in grouped.items():
        selections[labels[0]][d]=[r for r in rs if r['event_rank']<=2];selections[labels[1]][d]=rs
        if base is not None and d in base:
            ranks=base[d]
            if set(r['c'] for r in rs)!=ranks.keys() or sorted(ranks.values())!=list(range(1,len(rs)+1)):raise ValueError('official ranking/date universe mismatch')
            selections[labels[2]][d]=[r for r in rs if ranks[r['c']]<=2]
    def slot(r,target): return 0. if r['filled'] is False else r[target]
    results={}
    for name,target in [('U_open_aux','aux'),('U_10_verified','main')]:
        arms={};daily={}
        for k,bydate in selections.items():
            vals=[];complete={};partial=[];no_fill=bought=planned=0
            for d,rs in bydate.items():
                vs=[slot(r,target) for r in rs];kk=[v for v in vs if v is not None];vals+=kk;planned+=len(vs)
                no_fill+=sum(r['filled'] is False for r in rs);bought+=sum(r['filled'] is True for r in rs)
                if kk:partial.append(fmean(kk))
                if kk and len(kk)==len(rs):complete[d]=fmean(kk)
            yy=[v['y'] for z in bydate.values() for v in z if v['y'] is not None]
            daily[k]=complete;arms[k]=dict(known_buyable_seal_outcomes=len(yy),buyable_seals=sum(yy),observed_event_rate=frac(sum(yy),len(yy)),planned_dates=len(bydate),planned_tickets=planned,confirmed_nonfill_zero=no_fill,confirmed_bought=bought,
                known_ticket_results=returns(vals,planned),days_with_any_known=len(partial),mean_known_subset_equal_day=fmean(partial) if partial else None,
                fully_observed_portfolio_days=len(complete),mean_equal_day_net_only_complete=fmean(complete.values()) if complete else None)
        paired={};a=labels[0]
        for b in labels[1:]:
            ds=sorted(daily[a].keys()&daily[b].keys());have=[d for d in selections[a] if d in selections[b]]
            swaps=[];identical=changed=unresolved=0
            if b=='source_base_10_top2':
                for d in have:
                    ra={r['c']:r for r in selections[a][d]};rb={r['c']:r for r in selections[b][d]}
                    if ra.keys()==rb.keys():identical+=1;swaps.append(0.);continue
                    changed+=1;ap=[slot(ra[c],target) for c in ra.keys()-rb.keys()];bp=[slot(rb[c],target) for c in rb.keys()-ra.keys()]
                    if len(ra)!=len(rb):raise ValueError('number of actual top slots differs')
                    if any(v is None for v in ap+bp):unresolved+=1;continue
                    swaps.append((sum(ap)-sum(bp))/len(ra))
            paired[b]=dict(common_nomination_dates=len(have),both_fully_observed_days=len(ds),mean_event_top2=fmean(daily[a][d] for d in ds) if ds else None,
                           mean_reference=fmean(daily[b][d] for d in ds) if ds else None,paired_difference=fmean(daily[a][d]-daily[b][d] for d in ds) if ds else None)
            if b=='source_base_10_top2':paired[b]['swap']=dict(identical_days=identical,changed_days=changed,unresolved_changed_days=unresolved,resolved_changed_days=changed-unresolved,
                       mean_all_identifiable_differences=fmean(swaps) if swaps else None,mean_changed_identifiable=frac(sum(swaps),changed-unresolved))
        results[name]=dict(arms=arms,paired_same_fully_observed_dates=paired)
    return results


def evaluate(raw,audit,asof,base=None):
    if set(r['date'] for r in raw)-audit['dates'].keys():raise ValueError('missing D inventory audit')
    if len(set((r['date'],r['ts_code']) for r in raw))!=len(raw):raise ValueError('duplicate panel row')
    counts=Counter(r['date'] for r in raw)
    for d,info in audit['dates'].items():
        if info['pool_complete_under_snapshots'] and counts[d]!=info['counts'].get('candidates',0):raise ValueError('complete D row count inconsistent with audit')
    ds=[d for d,a in audit['dates'].items() if a['pool_complete_under_snapshots'] and d<=asof];allowed=set(ds);raw2=[r for r in raw if r['date'] in allowed];labels=[observed(r,asof) for r in raw2];vec=features(raw2)
    months=sorted({r['d'][:6] for r in labels});roll=[];folds=[]
    for month in months:
        test=[r for r in labels if r['d'].startswith(month)];cut=min(r['d'] for r in test);head,info=fit(labels,vec,cut);folds.append(dict(month=month,ready=head is not None,**info));roll+=score(head,test,vec)
    # Final **calendar quarter** is held wholly out: one fit, no updating on any test outcomes.
    year=asof[:4];quarter_start=year+f'{((int(asof[4:6])-1)//3)*3+1:02d}'+'01'
    head,info=fit(labels,vec,quarter_start);held=score(head,[r for r in labels if r['d']>=quarter_start],vec)
    return dict(asof=asof,panel_all_rows=len(raw),complete_inventory_days=len(ds),complete_nonempty_days=len(set(r['d'] for r in labels)),selected_panel_rows=len(labels),
                latest_fixed_event_order=dict(D=asof,mode='manual_event_observation_only',rows=sorted(
                    [dict(ts_code=r['c'],rank=r['event_rank']) for r,score,band in held if r['d']==asof],key=lambda x:x['rank'])),
                event_diagnostics=group_summary(labels),monthly_rolling=dict(folds=folds,bands=summarize_scores(roll)),
                final_calendar_quarter_fixed_holdout=dict(start=quarter_start,end=asof,ready=head is not None,training=info,bands=summarize_scores(held),planned_seat_returns=held_portfolios(held,base)),
                definitions={'cohorts':'Only D with complete candidate inventory. Open-limit no-fill means T opened at the cap even if it subsequently reopened; it does not prove an all-day price lock.',
                    'event':'T eligible open buy and close at its daily upper limit. Confirmed nonfills have joint label 0. Unknown entry or missing T end-state following a fill stays unknown. T outcomes are never D features or selection filters.',
                    'returns':'Bought-only U-open auxiliary and U 10:00 verified exit returns are reported separately. Returns already net 0.45%. Confirmed nonfill is separately shown as zero in slot returns, with no hypothetical buy/exit return. Missing exits are not zeros. U 10:00 uses first verifiable eligible minute open starting at 10:00. Not brokerage fills.',
                    'model':'Independent ridge linear event-score head, shrinkage 0.25. Equal total training weight per D, base seven D-only percentile inputs and missing indicators. Prior-only matured training outcomes, minimum 40 labels, 10 D and two labels per class. No sorting/filter changes to any existing profit ranking.',
                    'bands':'All candidates are scored first. Within-D midrank percentile bands [0,.2), [.2,.4), [.4,.6), [.6,.8), [.8,1]. Ties kept together. Held-out group rates report known denominator plus missing-outcome bounds, row weighted. Scores are exploratory estimates, not calibrated probabilities.',
                    'planned_seats':'Held-out, fix top 2 by raw D event score (ties by code), regardless of sign. No refills. Compare to equal weights across D pool and independently archived baseline top 2. Known-ticket returns include no-fill zeros and exclude unknowns; mean on fully observed portfolios is equal-day weighted. Compare arms on shared dates. For top2 vs top2, unchanged tickets also cancel in the swap-only comparison.',
                    'validation':'Monthly forward folds and a separate model strictly frozen before the final calendar quarter. Holdout is retrospective in a previously inspected archive, not a new live prospective evaluation.'},features=list(FIELDS))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--panel',type=Path,default=DEFAULT/'panel.jsonl.gz');p.add_argument('--audit',type=Path,default=DEFAULT/'panel-audit.json');p.add_argument('--out',type=Path,default=OUT);p.add_argument('--asof',default='20261204');p.add_argument('--base-ranks',type=Path,default=DEFAULT/'compare/all-research-ranks.jsonl.gz');p.add_argument('--base-results',type=Path,default=DEFAULT/'compare/results.json');a=p.parse_args();audit=json.loads(a.audit.read_text(encoding='utf-8'));h=hashlib.sha256(a.panel.read_bytes()).hexdigest()
    if h!=audit.get('sha256'):raise ValueError('panel/audit digest mismatch')
    with gzip.open(a.panel,'rt',encoding='utf8') as f:raw=[json.loads(l) for l in f if l.strip()]
    results=json.loads(a.base_results.read_text(encoding='utf8'))
    if results['panel_sha256']!=h or results['panel_audit_sha256']!=hashlib.sha256(a.audit.read_bytes()).hexdigest():raise ValueError('baseline did not use same formal panel/audit')
    base=defaultdict(dict)
    with gzip.open(a.base_ranks,'rt',encoding='utf8') as f:
        for l in f:
            row=json.loads(l);d,c=row['date'],row['ts_code']
            if c in base[d]:raise ValueError('duplicate official rank')
            base[d][c]=row['base_10_rank']
    r=evaluate(raw,audit,a.asof,base);r.update(panel_sha256=h,panel_audit_sha256=hashlib.sha256(a.audit.read_bytes()).hexdigest(),base_ranks_sha256=hashlib.sha256(a.base_ranks.read_bytes()).hexdigest(),base_results_sha256=hashlib.sha256(a.base_results.read_bytes()).hexdigest());a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8');print(h,r['selected_panel_rows'],r['final_calendar_quarter_fixed_holdout']['bands']['all'])


if __name__=='__main__':main()
