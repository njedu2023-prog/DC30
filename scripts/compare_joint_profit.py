"""One prespecified D-close two-stage profit score, frozen before 2026 Q4. No tuning, standard library only."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import gzip
import hashlib
import json
import math
from pathlib import Path
from statistics import fmean

if __package__:
    from . import check_buyable_seal as event
else:
    import check_buyable_seal as event

CUTOFF='20261001'
ASOF='20261204'
PRIOR_DAYS=10
REFS=('base_10','tech_10','tech_Uopen')
OUT=event.ROOT/'reports/20261204/rank-research/joint-profit.json'


def project(fill,sealed,not_sealed):
    """Orthogonal projection onto q1+q2=clipped P(fill), q1,q2>=0."""
    if not all(math.isfinite(x) for x in (fill,sealed,not_sealed)):raise ValueError('non-finite event score')
    p=min(1.,max(0.,fill));a=min(p,max(0.,(p+sealed-not_sealed)/2));return p,a,p-a


def conditional_means(rows,cutoff):
    prior=(datetime.strptime(cutoff,'%Y%m%d')-timedelta(days=1)).strftime('%Y%m%d')
    by={k:defaultdict(list) for k in ('all','bought_close_limit','bought_close_not_limit')};known=[]
    for raw in rows:
        if raw['date']>=cutoff:continue
        r=event.observed(raw,prior)
        if r['aux'] is None or r['group'] not in ('bought_close_limit','bought_close_not_limit'):continue
        maturity=max(raw['aux_known_date'],r['known']);assert maturity<cutoff
        known.append(maturity)
        for k in ('all',r['group']):by[k][r['d']].append(r['aux'])
    if not all(by.values()):raise ValueError('missing mature outcomes in one or both conditional branches')
    aggregate=fmean(fmean(v) for v in by['all'].values());stats={}
    for k,g in by.items():
        means=[fmean(v) for v in g.values()];mean=fmean(means);n=len(means)
        stats[k]=dict(observed_trades=sum(map(len,g.values())),D_dates=n,raw_equal_date_mean=mean,
                      fixed_shrunken_mean=(mean if k=='all' else (math.fsum(means)+PRIOR_DAYS*aggregate)/(n+PRIOR_DAYS)))
    return {'prior_weight_in_signal_dates':PRIOR_DAYS,'latest_label_date':max(known),'branches':stats}


def training_labels(rows,deadline):
    heads={k:[] for k in ('fill','bought_close_limit','bought_close_not_limit')}
    for raw in rows:
        r=event.observed(raw,deadline);o=raw['outcome'];filled=r['filled'];cd=r['c'];d=r['d']
        heads['fill'].append(dict(d=d,c=cd,y=filled,known=o['T'] if filled is not None else None))
        heads['bought_close_limit'].append(dict(d=d,c=cd,y=r['y'],known=r['known']))
        # A confirmed missed buy has a known false value for BOTH joint events.
        n=(bool(filled and not r['y']) if r['y'] is not None else None)
        heads['bought_close_not_limit'].append(dict(d=d,c=cd,y=n,known=r['known']))
    return heads


def rank_daily(raw,models,mu,vec,cutoff,asof):
    rs=defaultdict(list)
    for row in raw:
        d,c=row['date'],row['ts_code']
        if not cutoff<=d<=asof:continue
        x=vec[d,c]; vals=[]
        for k in ('fill','bought_close_limit','bought_close_not_limit'):
            b,w=models[k];vals.append(b+math.fsum(z*y for z,y in zip(x,w)))
        pf,p1,p2=project(*vals);score=p1*mu['bought_close_limit']['fixed_shrunken_mean']+p2*mu['bought_close_not_limit']['fixed_shrunken_mean']
        rs[d].append(dict(ts_code=c,name=row.get('name',''),p_fill_score=pf,p_buy_and_seal_score=p1,p_buy_and_no_seal_score=p2,
                          expected_aux_slot_net_score=score))
    for group in rs.values():
        group.sort(key=lambda r:(-r['expected_aux_slot_net_score'],r['ts_code']))
        for i,r in enumerate(group,1):r['rank']=i
    return dict(sorted(rs.items()))


def compare(raw,audit,reference,*,cutoff=CUTOFF,asof=ASOF):
    if cutoff>asof:raise ValueError('empty holdout window')
    counts=Counter(r['date'] for r in raw);ds=audit['dates'];allkeys={(r['date'],r['ts_code']) for r in raw}
    if len(allkeys)!=len(raw) or counts.keys()-ds.keys():raise ValueError('duplicate or unaudited candidate')
    for d,v in ds.items():
        if v['pool_complete_under_snapshots'] and counts[d]!=v['counts'].get('candidates',0):raise ValueError('candidate inventory mismatch')
    selected=[r for r in raw if r['date']<=asof and ds[r['date']]['pool_complete_under_snapshots']];vec=event.features(selected)
    pre=(datetime.strptime(cutoff,'%Y%m%d')-timedelta(days=1)).strftime('%Y%m%d');model={};audit_heads={}
    for k,labels in training_labels([r for r in selected if r['date']<cutoff],pre).items():
        m,i=event.fit(labels,vec,cutoff)
        if m is None:raise ValueError('insufficient mature history for '+k)
        model[k]=m;audit_heads[k]={**i,'intercept':m[0],'coef':m[1]}
    estimates=conditional_means(selected,cutoff); ranked=rank_daily(selected,model,estimates['branches'],vec,cutoff,asof)
    if not ranked:raise ValueError('no complete holdout pools')
    labels={(r['date'],r['ts_code']):event.observed(r,asof) for r in selected if r['date'] in ranked}
    scored=[]
    for d,rs in ranked.items():
        for r in rs:
            original=reference.get(d,{}).get(r['ts_code']);
            if original is None:raise ValueError('missing contemporaneous baseline rank')
            scored.append(({**labels[d,r['ts_code']],'event_rank':r['rank']},r['expected_aux_slot_net_score'],'all'))
            for k in REFS:r[k+'_rank']=original[k+'_rank']
    comparison={};per_arm={};
    for k in REFS:
        ranks={d:{c:r[k+'_rank'] for c,r in reference[d].items()} for d in ranked}
        evaluation=event.held_portfolios(scored,ranks)
        for target,z in evaluation.items():
            comparison.setdefault(target,{})[k]=z['paired_same_fully_observed_dates']['source_base_10_top2']
            # Rename fields from the shared fixed-number portfolio evaluator to describe this new rank.
            p=comparison[target][k];p['mean_joint_head_top2']=p.pop('mean_event_top2')
            per_arm.setdefault(target,{})['joint_profit_top2']=z['arms']['event_top2'];per_arm[target][k]=z['arms']['source_base_10_top2']
    last=max(ranked);return dict(cutoff=cutoff,through=asof,complete_scored_D=len(ranked),complete_scored_candidates=len(labels),
        first_scored_D=min(ranked),latest_scored_D=last,training_heads=audit_heads,return_estimates=estimates,comparisons=comparison,arm_returns=per_arm,
        all_dates_full_ranked_codes={d:[r['ts_code'] for r in rs] for d,rs in ranked.items()},latest_full_ranking=ranked[last],
        rules=dict(features=list(event.FIELDS),probability='Three D-only, same-day rank + missingness ridge event heads with fixed 0.25 shrinkage and equal date weights. Predictions constrained by joint probabilities >=0 and sum equal to P(fill), via fixed least-squares projection. Model probabilities and expected scores are exploratory, not validated calibrated estimates.',
          conditional_payoff='Training only before cutoff, non-missing matured after-cost T open to U open returns for bought sealed and bought nonsealed. Within each outcome group average within date then across dates. Each branch shrunk toward all available classified filled returns using 10 date-equivalents. No buy contributes 0. Costs embedded once.',
          rankings='Every candidate in a complete D inventory is ranked, regardless of score sign; ties break by code. Uses D features only. All ranked dates in the fixed holdout are listed; no change to other model ranks and no downstream signals.',
          comparisons='All reference lists are their originally archived month-forward ranks. This extra candidate is fixed for the full quarter. The contrast also reflects the different retraining clocks. Equal two seats per day (or pool size if smaller). Common holdings cancel in a swap comparison. A difference requiring an unknown return stays unknown, confirmed no fill is zero. Date portfolios evaluated only if every selected seat is known.',
          limitations='U open is a separate auxiliary payoff. Its performance cannot stand in for the primary U 10:00 eligible simulated execution. Reused historical data, imperfect minute coverage and unknown fills limit any claim of live profitability. No weight or threshold sweep.'))


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    q=argparse.ArgumentParser(description=__doc__)
    for name,p in [('panel',event.DEFAULT/'panel.jsonl.gz'),('audit',event.DEFAULT/'panel-audit.json'),('ranks',event.DEFAULT/'compare/all-research-ranks.jsonl.gz'),('results',event.DEFAULT/'compare/results.json'),('out',OUT)]:q.add_argument('--'+name,type=Path,default=p)
    a=q.parse_args();audit=json.loads(a.audit.read_text(encoding='utf8'));results=json.loads(a.results.read_text(encoding='utf8'));ph=sha(a.panel);ah=sha(a.audit)
    if audit['sha256']!=ph or results['panel_sha256']!=ph or results['panel_audit_sha256']!=ah:raise ValueError('panel/audit/reference digests did not match')
    with gzip.open(a.panel,'rt',encoding='utf8') as f:raw=[json.loads(l) for l in f if l.strip()]
    ranks=defaultdict(dict)
    with gzip.open(a.ranks,'rt',encoding='utf8') as f:
        for line in f:
            row=json.loads(line);d,c=row['date'],row['ts_code']
            if c in ranks[d]:raise ValueError('duplicate comparison rank key')
            ranks[d][c]=row
    out=compare(raw,audit,ranks);out['source_sha256']={'panel':ph,'audit':ah,'archived_ranks':sha(a.ranks),'archived_results':sha(a.results)}
    if out['latest_scored_D']!=ASOF:raise ValueError('latest D missing from final holdout')
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(out,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8')
    print(out['complete_scored_D'],out['complete_scored_candidates'],len(out['latest_full_ranking']),out['comparisons'])


if __name__=='__main__':main()
