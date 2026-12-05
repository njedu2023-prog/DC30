"""Offline feasibility diagnostic. No changes to live rankings, weights or strategy.
Read a DC30 13:01 return panel from the sole upstream, plus archived ranks and (optionally)
the previously completed offline study for a separate descriptive decomposition.
"""
import argparse, collections, gzip, hashlib, json, statistics, sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import compare_source_rankers as model
ROOT=Path(__file__).resolve().parents[1]
def rows(f):
    with gzip.open(f,'rt',encoding='utf8') as fp:return [json.loads(s) for s in fp]
def avg(v):return statistics.fmean(v) if len(v) else None
def save(p,obj):p.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def segments(seq):
    return {'all':seq,'2025_onward':[r for r in seq if r['D']>='20250101']}
def decompose(a):
    # This section only summarizes completed 5y research and does not feed the new model.
    out=rows(a.old_outcomes); rd=rows(a.old_rows)
    ix={(r['date'],r['ts_code']):r for r in out}
    assert len(ix)==len(out)
    receipt=json.loads((ROOT/'reports/20261204/offline-allrank/verification.json').read_bytes())['exports_sha256']
    if digest(a.old_rows)!=receipt['rows.jsonl.gz'] or digest(a.old_outcomes)!=receipt['outcomes.jsonl.gz']:
        raise ValueError('frozen offline study does not match its published hashes')
    unripe={r['D'] for r in rd if r['n13'] is None or r['n10'] is None}
    t=[r for r in rd if r['D'] not in unripe and r['rank']<=2]
    for r in t:
        o=ix[r['D'],r['code']]; assert r['filled']==o['outcome']['filled']
        r['seal']=o.get('promoted') if r['filled'] else None
        if r['filled']:assert r['seal'] in (0,1) and o['promotion_known_date']==r['T']
    res={}
    for k,g in segments(t).items():
        cl=[r for r in g if r['filled']]; se=[r['n13'] for r in cl if r['seal']]; br=[r['n13'] for r in cl if not r['seal']]
        ms,mb=avg(se),avg(br); assert ms>mb
        rate=len(se)/len(cl)
        res[k]=dict(days=len(g)//2,seats=len(g),closed=len(cl),cash=len(g)-len(cl),cash_adjusted_net=avg([r['n13'] for r in g]),
            filled_sealed=dict(n=len(se),mean_net=ms),filled_not_sealed=dict(n=len(br),mean_net=mb),
            sealed_share_among_fills=rate,conditional_break_even_sealed_share=-mb/(ms-mb),
            conditional_break_even_unsealed_return=-rate*ms/(1-rate),
            note='T close is known after entry. The threshold assumes unchanged within-branch returns, costs and fill process.')
        assert abs((rate*ms+(1-rate)*mb)*len(cl)/len(g)-res[k]['cash_adjusted_net'])<1e-12
    # A separate descriptive check using the same already frozen two rankings.
    proxy={}
    for name,field in [('profit','rank'),('promotion','promotion_rank')]:
        g=[r for r in rd if r['D'] not in unripe and r[field]<=2]
        assert len(g)==len(t)
        cl=[r for r in g if r['filled']];se=[r for r in cl if ix[r['D'],r['code']]['promoted']==1]
        assert all(ix[r['D'],r['code']]['promoted'] in (0,1) for r in cl)
        proxy[name]=dict(seats=len(g),filled=len(cl),fill_rate=len(cl)/len(g),sealed_given_fill=len(se)/len(cl),
                         mean_net_per_seat=avg([r['n13'] for r in g]),
                         sealed_mean=avg([r['n13'] for r in se]),unsealed_mean=avg([r['n13'] for r in cl if ix[r['D'],r['code']]['promoted']==0]))
    res['frozen_rank_comparison']=proxy
    return res
def cmp_period(ds,ys,ranks,names):
    own={k:[] for k in names};known={k:0 for k in names};ident=0; common=[]
    for d in ds:
        picks={k:ranks[k][d][:2] for k in names}
        if len({frozenset(q) for q in picks.values()})==1:ident+=1
        vv={k:[ys[d,c] for c in z] for k,z in picks.items()}
        ev={}
        for k,s in vv.items():
            known[k]+=sum(v is not None for v in s)
            if len(s)==2 and None not in s:ev[k]=avg(s);own[k].append(ev[k])
        if len(ev)==len(names):common.append(ev)
    return dict(rank_days=len(ds),first=ds[0] if ds else None,last=ds[-1] if ds else None,identical_pairs=ident,nominated_per_arm=2*len(ds),
        known_seats=known,own_complete_dates={k:len(v) for k,v in own.items()},own_complete_mean={k:avg(v) for k,v in own.items()},
        paired_complete_dates=len(common),paired_absolute={k:avg([v[k] for v in common]) for k in names})
def daily_weighted(v,day):
    counts=collections.Counter(day)
    weights=np.array([1./counts[x] for x in day]);return float(np.average(v,weights=weights))
def branch(a):
    au=json.loads(a.audit.read_bytes());assert au['input_manifest']['repository']=='njedu2023-prog/a-share-top3-data'
    raw=[r for r in rows(a.panel) if au['dates'][r['date']]['pool_complete_under_snapshots']]
    days=np.array([r['date'] for r in raw]);code=[r['ts_code'] for r in raw];ids=collections.defaultdict(list)
    for i,d in enumerate(days):ids[d].append(i)
    assert len(set(zip(days,code)))==len(days)
    for r in raw:model.verify_clock(r,'13:01')
    x=model.design(raw,ids);cols=np.arange(x.shape[1]);obs=[r['outcome'] for r in raw]
    fill=np.array([np.nan if o['filled'] is None else float(o['filled']) for o in obs]);sealed=np.array([np.nan if r['promoted'] is None else r['promoted'] for r in raw])
    y=np.array([np.nan if o['filled'] is not True or o['status']!='CLOSED' else o['net_return'] for o in obs])
    returns={(r['date'],r['ts_code']):(0. if o['filled'] is False else float(v) if np.isfinite(v) else None) for v,r,o in zip(y,raw,obs)}
    never='99999999'
    fillday=np.array([o['T'] or never for o in obs]);sday=np.array([r['promotion_known_date'] or never for r in raw]);ey=np.array([o['known_date'] or never for o in obs])
    ranks={'two_branch':{},'old_10':{},'direct_1301':{}}; fitlog={}
    for m in sorted(set(d[:6] for d in days)):
        ds=sorted(d for d in ids if d.startswith(m)); start=ds[0]
        cover=(days<start)&(fillday<start);sealed_known=cover&(sday<start)&(fill==1.)&np.isfinite(sealed)
        ver=sealed_known&(ey<start)&np.isfinite(y);n=int(ver.sum())
        pf=model.moments_fit(x,days,fill,cover&np.isfinite(fill),cols)
        ps=model.moments_fit(x,days,sealed,sealed_known,cols)
        if not (pf and ps and n>=40 and len(set(days[ver]))>=10):continue
        prior=daily_weighted(y[ver],days[ver]);means=[];sizes=[]
        for label in [0,1]:
            ix=ver&(sealed==label);nsub=int(ix.sum());m0=daily_weighted(y[ix],days[ix]) if nsub else prior
            means.append((nsub*m0+40*prior)/(nsub+40));sizes.append(nsub)
        fitlog[m]=dict(train_asof_exclusive=str(start),max_return_known=str(max(ey[ver])),labeled_fills=sizes,branch_means=means)
        for d in ds:
            ix=ids[d];mat=x[ix];sf=np.clip(model.pred(pf,mat),.001,.999);sp=np.clip(model.pred(ps,mat),.001,.999)
            score=sf*(sp*means[1]+(1-sp)*means[0])
            ranks['two_branch'][d]=[c for c,_ in sorted(zip([code[i] for i in ix],score),key=lambda pair:(-pair[1],pair[0]))]
    snapshots={'old_10':rows(a.old_ranks)}
    if a.new_ranks: snapshots['direct_1301']=rows(a.new_ranks)
    else:
        direct,_=model.scoring(raw,clock='13:01')
        snapshots['direct_1301']=[r for d in sorted(direct) for r in direct[d]]
    for key,fld in [('old_10','tech_10_rank'),('direct_1301','tech_1301_rank')]:
        gs=collections.defaultdict(list)
        for r in snapshots[key]:gs[r['date']].append(r)
        for d,rr in gs.items():
            if d not in ranks['two_branch']:continue
            rr=sorted(rr,key=lambda r:r[fld]);assert [r[fld] for r in rr]==list(range(1,len(rr)+1))
            ranks[key][d]=[r['ts_code'] for r in rr]
            assert set(ranks['two_branch'][d])==set(ranks[key][d]) and len(rr)==len(ids[d])
    ans={}
    for comp in ['old_10','direct_1301']:
        names=[comp,'two_branch'];ds=sorted(set(ranks[comp])&set(ranks['two_branch']))
        ans[comp]={'all':cmp_period(ds,returns,ranks,names),'later':cmp_period([d for d in ds if d>='20261001'],returns,ranks,names)}
    common_dates=sorted(set.intersection(*(set(r) for r in ranks.values())))
    last=common_dates[-1] if common_dates else None
    snapshot=None
    if last:
        lists={k:ranks[k][last] for k in ranks}
        assert all(len(v)==len(lists['two_branch']) and set(v)==set(lists['two_branch']) for v in lists.values())
        snapshot=dict(D=last,all_candidates=len(lists['two_branch']),rank_order=lists,
                      mode='Research comparison; three pre-entry lists, no action, no ex post replacement.')
    return dict(final_signal_preview=snapshot,source=au['input_manifest'],inputs={n:digest(p) for n,p in [('panel13',a.panel),('old10ranks',a.old_ranks),('source_comparator_code',Path(model.__file__))]},monthly_fits=fitlog,paired=ans)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=('diagnostic','candidate'));p.add_argument('--out',required=True,type=Path)
    for key in ('panel','audit','old-ranks','new-ranks','old-outcomes','old-rows'):p.add_argument('--'+key,type=Path)
    a=p.parse_args();save(a.out,decompose(a) if a.mode=='diagnostic' else branch(a))
