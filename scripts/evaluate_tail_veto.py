"""Evaluate one frozen D-day risk veto. Uses archived DC30 scores and executable outcome proxies."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import random

if __package__:
    from . import evaluate_direct_exit as ex
    from . import daily_winner_check as win
else:
    import evaluate_direct_exit as ex
    import daily_winner_check as win

RISK = ex.Q / 'DC30尾部风险-20261204'
DEFAULT_OUT = ex.ROOT / 'reports/20261204/tail-risk/evaluation.json'
ARMS = ('baseline', 'main', 'core')
RISK_ARMS = ARMS[1:]
TARGETS = ('best','top_fifth')


def ratio(x,n):
    return x/n if n else None


def label(row):
    if row['state']!='closed':
        return None
    return row['ret'] <= -.09 or row['delayed']


def cutoff_gate(risk):
    """Inclusive nearest rank. Ineligible days retain all original picks."""
    for ready,p in risk.values():
        if type(ready) is not bool:
            raise ValueError('ready must be boolean')
        if (p is not None or ready) and (type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1):
            raise ValueError('invalid p_bad probability')
    if len(risk)<5: return None, 'small_pool'
    if not all(r for r,p in risk.values()): return None, 'not_ready'
    ps=sorted(p for r,p in risk.values())
    if ps[0]==ps[-1]: return None, 'constant'
    return ps[(4*len(ps)+4)//5-1], 'applied'


def summarize_tickets(rows):
    rows=list(rows); closed=[r for r in rows if r['state']=='closed']; net=[r['ret'] for r in closed]
    delayed=[r['ret'] for r in closed if r['delayed']]; cross=[r['ret'] for r in closed if r['crossday']]
    severe=[x for x in net if x<=-.09]; wins=[x for x in net if x>0]; losses=[x for x in net if x<0]; loss=-sum(losses)
    bad=sum(label(r) for r in closed); worst=sorted(net)[:math.ceil(len(net)/20)]; states=Counter(r['state'] for r in rows)
    return dict(picks=len(rows),closed=len(net),known_no_fill=states['unfilled'],pending_count=len(rows)-len(net)-states['unfilled'],
                winning_closed=len(wins),closed_win_rate=ratio(len(wins),len(net)),closed_mean_net=ex.avg(net),closed_net_sum=math.fsum(net),
                losing_closed=len(losses),wins_mean=ex.avg(wins),losses_mean=ex.avg(losses),bad_union=bad,bad_rate_closed=ratio(bad,len(net)),
                loss_at_least_9pct=len(severe),loss_at_least_9pct_rate=ratio(len(severe),len(net)),severe_mean_net=ex.avg(severe),
                delayed=len(delayed),delayed_rate=ratio(len(delayed),len(net)),delayed_mean_net=ex.avg(delayed),
                crossday=len(cross),crossday_mean_net=ex.avg(cross),delayed_share_all_losses=ratio(-sum(x for x in delayed if x<0),loss),
                worst_5pct_n=len(worst),worst_5pct_mean_net=ex.avg(worst),worst_5pct_share_all_losses=ratio(-sum(x for x in worst if x<0),loss))


def one_day(d, rows, risk):
    codes={r['code'] for r in rows}
    orig=ex.keep(rows,'blend',2,True); selected={'baseline':orig}; filters={}
    for arm in RISK_ARMS:
        if risk[arm].keys()!=codes: raise ValueError(f'risk universe mismatch {arm} {d}')
        cutoff,reason=cutoff_gate(risk[arm]); high={c for c,(_,p) in risk[arm].items() if cutoff is not None and p>=cutoff}
        filters[arm]=dict(cutoff=cutoff,reason=reason,high=high,score=risk[arm]); selected[arm]=[r for r in orig if r['code'] not in high]
    complete=all(r['ret'] is not None for r in rows)
    closed=sorted((r['ret'] for r in rows if r['state']=='closed'),reverse=True)
    eligible=bool(complete and closed and closed[0]>0)
    winners={}
    if eligible:
        for t,boundary in zip(TARGETS,(closed[0],closed[(len(closed)+4)//5-1])):
            winners[t]={r['code'] for r in rows if r['state']=='closed' and r['ret']>=boundary}
    outputs={}; active=eligible and bool(orig); avg_pool=ex.avg([r['ret'] for r in rows]) if complete else None
    for arm,picks in selected.items():
        kept={r['code'] for r in picks}; removed=[r for r in orig if r['code'] not in kept]; k=len(picks); orig_codes={r['code'] for r in orig}
        outputs[arm]=dict(kept=picks,removed=removed,total=math.fsum(r['ret'] for r in picks) if complete else None,
                          random_whole=k*avg_pool if complete else None,
                          random_within=(k*math.fsum(r['ret'] for r in orig)/len(orig) if orig else 0.) if complete else None,
                          hits={t:int(bool(kept&winners[t])) for t in TARGETS} if active else {},
                          random_whole_hits={t:win.random_hit(len(rows),len(winners[t]),k) for t in TARGETS} if active else {},
                          random_within_hits={t:win.random_hit(len(orig),len(winners[t]&orig_codes),k) for t in TARGETS} if active else {},
                          removed_strong={t:len((orig_codes-kept)&winners[t]) for t in TARGETS} if active else {})
    return dict(d=d,rows=rows,eligible=eligible,active=active,full=complete,arms=outputs,filters=filters)


def summarize(ds,arm):
    a=[r['arms'][arm] for r in ds]; mature=[r['arms'][arm] for r in ds if r['full']]; common=[r['arms'][arm] for r in ds if r['active']]; own=[r for r in common if r['kept']]
    n=len(mature)*2; total=math.fsum(r['total'] for r in mature)
    s=summarize_tickets(row for v in a for row in v['kept'])
    removed=summarize_tickets(row for v in a for row in v['removed']); nh=len(common)
    strong={}
    for t in TARGETS:
        hits=sum(r['hits'][t] for r in common); removed[f'{t}_tickets_on_common_eligible_days']=sum(r['removed_strong'][t] for r in common)
        strong[t]=dict(hit_days=hits,rate_common=ratio(hits,nh),rate_own_participation=ratio(hits,len(own)),
                       random_same_k_whole_common=ratio(math.fsum(r['random_whole_hits'][t] for r in common),nh),
                       random_same_k_baseline_picks_common=ratio(math.fsum(r['random_within_hits'][t] for r in common),nh))
    return dict(all_days=len(a),signal_days=sum(bool(r['kept']) for r in a),complete_days=len(mature),reserved_seats=n,active_days_complete=sum(bool(r['kept']) for r in mature),
                all_ticket_results=s,complete_selected=sum(len(r['kept']) for r in mature),complete_net_sum=total,mean_net_per_reserved=ratio(total,n),
                random_whole_same_day_k_mean_per_reserved=ratio(math.fsum(r['random_whole'] for r in mature),n),
                random_retain_same_k_within_baseline_mean_per_reserved=ratio(math.fsum(r['random_within'] for r in mature),n),
                removed_from_baseline=removed,eligible_with_profitable_closed=sum(r['eligible'] for r in ds),common_baseline_active_days=nh,
                own_active_eligible_days=len(own),strong=strong)


def auc(pairs):
    """Area under ROC with ties worth one half. Counts are closed good/bad pairs."""
    counts={}
    for p, bad in pairs:
        counts.setdefault(p,[0,0])[int(bad)]+=1
    g=0; b=0; concordant=0.
    for _,(ng,nb) in sorted(counts.items()):
        concordant+=nb*(g+ng/2);g+=ng;b+=nb
    return concordant,g*b


def group_gap_interval(series,draws,width=20,seed=20261204):
    # Count/denominator pairs for high and other closed tickets. Absent days contribute zero to both groups.
    n=len(series)
    if not n or not all(sum(r[i] for r in series) for i in (1,3)):return None
    prefix=[[0]*4]
    for r in series*2:prefix.append([x+y for x,y in zip(prefix[-1],r)])
    a,b,c,d=prefix[n];estimate=a/b-c/d; samples=[];rng=random.Random(seed)
    for _ in range(draws):
        left=n;z=[0]*4
        while left:
            j=rng.randrange(n);k=min(left,width,n);left-=k
            for i in range(4):z[i]+=prefix[j+k][i]-prefix[j][i]
        a,b,c,d=z
        if b and d:samples.append(a/b-c/d)
    return dict(difference=estimate,low=win.percentile(samples,.025),high=win.percentile(samples,.975),valid_draws=len(samples)) if samples else None


def diagnostics(days,arm,draws=3000):
    buckets={'high':[],'others':[]}; pooled=[]; weight=0; concordance=0.; aucs=[]; stats=Counter({v:0 for v in ('days','applied_days','small_pool_days','not_ready_days','constant_days','all_pool_rows','ready_scores','active_base_days','applied_pool_rows','active_base_days_covered','applied_complete_days')}); high_days=[]; gaps=[]
    for d in days:
        f=d['filters'][arm];stats['days']+=1;stats[f['reason']+'_days']+=1; stats['all_pool_rows']+=len(d['rows'])
        stats['ready_scores']+=sum(flag for flag,_ in f['score'].values());stats['active_base_days']+=int(bool(d['arms']['baseline']['kept']))
        if d['full']:gaps.append([0,0,0,0])
        if f['reason']!='applied':continue
        stats['applied_pool_rows']+=len(d['rows']);stats['active_base_days_covered']+=int(bool(d['arms']['baseline']['kept']))
        if not d['full']: continue
        stats['applied_complete_days']+=1
        high_days.append(len(f['high'])/len(d['rows']));group=[]
        for r in d['rows']:
            buckets['high' if r['code'] in f['high'] else 'others'].append(r)
            y=label(r)
            if y is not None:
                side=0 if r['code'] in f['high'] else 2; gaps[-1][side]+=y; gaps[-1][side+1]+=1
                pair=(f['score'][r['code']][1],y);group.append(pair);pooled.append(pair)
        c,w=auc(group);concordance+=c;weight+=w
        if w: aucs.append(c/w)
    b={}
    for key,rows in buckets.items():
        z=summarize_tickets(rows)
        b[key]={k:z[k] for k in ('picks','closed','known_no_fill','bad_union','bad_rate_closed','loss_at_least_9pct','loss_at_least_9pct_rate','delayed','delayed_rate','crossday','closed_mean_net')}
        b[key]['crossday_rate_closed']=ratio(z['crossday'],z['closed']);b[key]['bad_rate_all_known_opportunities']=ratio(z['bad_union'],z['picks'])
    c,w=auc(pooled);risk_h=b['high']['bad_rate_closed'];risk_l=b['others']['bad_rate_closed']
    return dict(coverage={**dict(stats),'ready_score_share':ratio(stats['ready_scores'],stats['all_pool_rows']),'gate_day_coverage':ratio(stats['applied_days'],stats['days']),'gate_baseline_active_day_coverage':ratio(stats['active_base_days_covered'],stats['active_base_days'])},
                complete_gated_days_mean_high_share=ex.avg(high_days),closed_groups=b,observed_high_minus_others=(risk_h-risk_l if risk_h is not None and risk_l is not None else None),
                high_vs_others_bad_rate_paired_ci=group_gap_interval(gaps,draws),pooled_closed_auc=ratio(c,w),within_date_pair_weighted_auc=ratio(concordance,weight),within_date_equal_day_auc=ex.avg(aucs),within_date_auc_identifiable_days=len(aucs),
                brier_on_closed=ex.avg([(p-y)**2 for p,y in pooled]))


def intervals(ds,arm,draws,width=20,seed=20261204,reference='baseline'):
    # Every complete date is in the sampling clock, including dates with no trades or baseline positions.
    rows=[]
    for d in ds:
        if not d['full']:continue
        a=d['arms'][arm];b=d['arms'][reference];active=d['active']
        rows.append((1,int(active),(a['total']-b['total'])/2,a['total']/2,
                    (a['total']-a['random_whole'])/2,(a['total']-a['random_within'])/2,
                    *((a['hits'][t]-b['hits'][t]) if active else 0 for t in TARGETS)))
    keys=('net_vs_baseline_per_reserved','net_vs_cash_per_reserved','net_vs_whole_random_per_reserved','net_vs_random_retain_baseline_per_reserved','best_hit_rate_vs_baseline','top_fifth_hit_rate_vs_baseline')
    keys=tuple(k.replace('_vs_baseline','_vs_'+reference) for k in keys)
    result={k:None for k in keys};n=len(rows)
    if not n:return result
    if min(width,draws)<1:raise ValueError('invalid bootstrap settings')
    def vals(s):return [ratio(s[i],s[0 if i<6 else 1]) for i in range(2,8)]
    prefix=[[0.]*8]
    for r in rows*2:prefix.append([x+y for x,y in zip(prefix[-1],r)])
    estimate=vals(prefix[n]);rng=random.Random(seed);samples=[[] for _ in keys]
    for _ in range(draws):
        left=n;total=[0.]*8
        while left:
            j=rng.randrange(n);length=min(left,width,n);left-=length
            for i in range(8):total[i]+=prefix[j+length][i]-prefix[j][i]
        for buf,v in zip(samples,vals(total)):
            if v is not None:buf.append(v)
    for k,point,buf in zip(keys,estimate,samples):
        if buf:result[k]={'difference':point,'low':win.percentile(buf,.025),'high':win.percentile(buf,.975),'valid_draws':len(buf)}
    return result


def run(byday, risks, draws=3000):
    keys={(d,r['code']) for d,rows in byday.items() for r in rows}
    for arm in RISK_ARMS:
        if risks[arm].keys()!=keys:raise ValueError(f'incomplete risk universe {arm}')
    ds=[one_day(d,rows,{arm:{r['code']:risks[arm][(d,r['code'])] for r in rows} for arm in RISK_ARMS}) for d,rows in sorted(byday.items())]
    annual=sorted({d['d'][:4] for d in ds}); last=ds[-1];latest={}
    for arm in ARMS:
        a=last['arms'][arm]; p={};
        if arm in RISK_ARMS:
            f=last['filters'][arm]; p=dict(gate_status=f['reason'],threshold=f['cutoff'],original_scores={r['code']:f['score'][r['code']][1] for r in last['arms']['baseline']['kept']})
        latest[arm]=dict(kept=[r['code'] for r in a['kept']],removed=[r['code'] for r in a['removed']],**p)
    overlap={k:[] for k in ('both_keep','main_only_keeps','core_only_keeps','both_veto')}
    for day in ds:
        kept={arm:{r['code'] for r in day['arms'][arm]['kept']} for arm in RISK_ARMS}
        for r in day['arms']['baseline']['kept']:
            m,c=(r['code'] in kept[arm] for arm in RISK_ARMS)
            overlap['both_keep' if m and c else 'main_only_keeps' if m else 'core_only_keeps' if c else 'both_veto'].append(r)
    return dict(window=[ds[0]['d'],last['d']],pool_rows=len(keys),all_days=len(ds),incomplete_dates=[r['d'] for r in ds if not r['full']],
                bootstrap=dict(block=20,draws=draws,seed=20261204,confidence=.95),overall={a:summarize(ds,a) for a in ARMS},
                paired={a:intervals(ds,a,draws) for a in ARMS},risk_identification={a:diagnostics(ds,a,draws) for a in RISK_ARMS},
                peer_ablation_overlap={k:summarize_tickets(v) for k,v in overlap.items()},
                peer_increment_vs_core={k:v for k,v in intervals(ds,'main',draws,reference='core').items() if '_vs_core' in k},
                annual={y:{a:summarize([d for d in ds if d['d'].startswith(y)],a) for a in ARMS} for y in annual},
                recent_since_20260914={a:summarize([d for d in ds if d['d']>='20260914'],a) for a in ARMS},
                latest={'date':last['d'],'arms':latest})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for k,p in dict(ledger=ex.LEDGER,v1=ex.V1,v2=ex.V2,main=RISK/'risk.jsonl.gz',core=RISK/'risk-core.jsonl.gz',out=DEFAULT_OUT).items():
        parser.add_argument('--'+k,type=Path,default=p)
    parser.add_argument('--draws',type=int,default=3000); parser.add_argument('--start',default='20211206');parser.add_argument('--asof',default='20261204')
    args=parser.parse_args(); paths={k:getattr(args,k) for k in ('ledger','v1','v2','main','core')}
    byday,_=ex.build(ex.read(args.ledger),{a:ex.read(paths[a]) for a in ('v1','v2')},args.start,args.asof)
    risks={a:{key:(r['ready'],r['p_bad']) for key,r in ex.index(ex.read(paths[a]),args.start,args.asof).items()} for a in RISK_ARMS}
    report=run(byday,risks,args.draws);report['source_sha256']={k:ex.sha(p) for k,p in paths.items()}
    report['definitions']={
        'baseline':'Fixed 50/50 mean of two frozen raw scores. Rank all candidates, break ties by ascending code, select strictly positive ranks 1 and 2 only.',
        'veto':'No replacement. If all candidates ready, N>=5 and probabilities vary, veto p_bad >= ascending nearest-rank ceil(.8*N) threshold, ties included. Otherwise keep originals.',
        'bad':'Among closed trades: net <= -0.09 OR any intraday or cross-session exit delay. Nonfills have no closed-loss label.',
        'accounting':'Every complete signal date reserves two equal seats in every arm. Cash and no-fill have zero return. Incomplete dates excluded from reserved returns, including from random controls. Ticket-level results show all available closed trades and count unresolved selections separately.',
        'strong':'Use the ORIGINAL baseline participating dates that are complete and have at least one profitable closed ticket. Best and top ceil(n_closed/5) include ties. A wholly vetoed day counts as a miss, also show own-participation rates.',
        'random':'Whole random arm draws retained k from full original signal-date universe. Within-baseline random control uniformly retains the same k from original positive top-two. Expected seat returns and hit probabilities are analytical without replacement.',
        'ci':'Circular 20-date blocks on the complete-date calendar. Same draws for each arm. Re-estimate hit differences with the shared resampled eligible and baseline-active denominator. Fraction units, multiply by 100 for percentage points.',
        'risk_diagnostics':'Only fully settled dates with a functioning veto are used to measure risk discrimination. Closed label is primary, supplementary known-opportunity rate counts no-fills as zero bad events. AUC uses half credit for ties.',
        'boundary':'Historical market-data execution proxies, not brokerage fills. Costs already deducted. Year 2021 and year 2026 partial. Reused historical evaluation does not establish new prospective out-of-sample performance.'}
    args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    for arm,row in report['overall'].items():print(arm,row['reserved_seats'],row['mean_net_per_reserved'],row['all_ticket_results']['closed'],row['strong'])


if __name__=='__main__':main()
