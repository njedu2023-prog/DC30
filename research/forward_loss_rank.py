"""Pre-specified single-source research on downside between T open and T close.
The auxiliary target is available after the entry. It cannot settle a T+1 trade.
No market API, external fund data or broker execution is used.
"""
import argparse, collections, hashlib, json, math, sys
from pathlib import Path
import numpy as np
from threadpoolctl import threadpool_limits
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import compare_source_rankers as m
from scripts.source_rank_outcome import _daily_file
from research.profit_1301_feasibility import daily_weighted,cmp_period,rows,digest,save
BASE=ROOT/'研究结果/DC30单源排序-20261204'
PREV=ROOT/'reports/20261204/profit-feasibility'
REPO='njedu2023-prog/a-share-top3-data'
MID='two-branch-open-close-loss-half-v1'
ARMS=('old','two_branch','new')

def need(ok,reason):
    if not ok:raise ValueError(reason)

def train_mask(signal,revealed,start):
    return (signal<start)&(revealed<start)

def t_targets(r,quote):
    """Per-seat auxiliary loss, unsealed-only signed return, status; never proxy unknown."""
    o=r['outcome'];f=o['filled'];kind=r.get('promoted')
    if f is False:return 0.,None,'cash'
    if f is not True or kind not in (0,1) or not o['T'] or r.get('promotion_known_date')!=o['T']:return None,None,'unknown'
    if kind==1:return 0.,None,'sealed'
    if not quote:return None,None,'unknown'
    op,cl,lo,hi,vol=[float(quote[x]) for x in ('open','close','low','high','vol')]
    need(all(math.isfinite(v) and v>0 for v in (op,cl,lo,hi,vol)) and lo<=min(op,cl)<=max(op,cl)<=hi and abs(op-o['entry_price'])<1.e-8,'daily price disagrees with confirmed entry')
    ret=cl/op-1
    return min(0.,ret),ret,'unsealed'

def scored(mat, pf,ps,pl,means):
    f=np.clip(m.pred(pf,mat),.001,.999);s=np.clip(m.pred(ps,mat),.001,.999)
    loss=np.clip(m.pred(pl,mat),-1.,0.)
    correction=.5*f*(1-s)*(loss-np.mean(loss))
    base=f*(s*means[1]+(1-s)*means[0])
    return base,base+correction,correction,loss

def packed(xs):
    return {'n':len(xs),'mean':float(np.mean(xs)) if xs else None}

def compare(ds,rks,data,k1,k2):
    names=[k1,k2];rr={key:v['net'] for key,v in data.items()};aux={key:v['seat'] for key,v in data.items()}
    res=dict(exit_1301=cmp_period(ds,rr,rks,names),T_loss_per_seat=cmp_period(ds,aux,rks,names))
    changed=[d for d in ds if set(rks[k1][d][:2])!=set(rks[k2][d][:2])]
    # Identical seats cancel in a paired improvement but do not establish absolute profitability.
    diff=[];byday=[];both_complete=[]
    for d in changed:
        left,right=[set(rks[n][d][:2]) for n in names]
        if all(rr[d,c] is not None for c in left^right):diff.append((sum(rr[d,c] for c in right-left)-sum(rr[d,c] for c in left-right))/2)
    for d in ds:
        codes={c for k in names for c in rks[k][d][:2]}
        if all(aux[d,c] is not None for c in codes):both_complete.append(d)
    for k in names:
        obs=[data[d,c] for d in both_complete for c in rks[k][d][:2]]
        sub=[v['signed'] for v in obs if v['status']=='unsealed'];n=len(sub)
        byday.append(dict(common_days=len(both_complete),seats=len(obs),no_fill=sum(z['status']=='cash' for z in obs),
                          filled_sealed=sum(z['status']=='sealed' for z in obs),unsealed=n,
                          unsealed_mean_signed=packed(sub)['mean'],unsealed_mean_loss=packed([min(v,0) for v in sub])['mean'],
                          unsealed_le_minus_5=sum(v<=-.05 for v in sub),unsealed_tail_rate=(sum(v<=-.05 for v in sub)/n if n else None)))
    res.update(changed_days=len(changed),identified_changed_net_delta=packed(diff),T_components_on_common=dict(zip(names,byday)))
    return res

def build(panel, oldranks, audit_file, vintage, out):
    previous=json.loads((PREV/'two-branch-test.json').read_bytes())
    need(digest(panel)==previous['inputs']['panel13'] and digest(oldranks)==previous['inputs']['old10ranks'],'frozen ranking or target panel changed')
    audit=json.loads(audit_file.read_bytes());manifest=json.loads((vintage/'manifest.json').read_bytes())
    src=audit['input_manifest']
    need(src==previous['source'] and src['repository']==manifest['upstream']==REPO and manifest['head']==src['head'] and digest(vintage/'manifest.json')==src['sha256'],'unexpected upstream source')
    # Confirm complete-date filter as well as authorized repository in the entire audit.
    official=ROOT/'reports/20261204/rank-research/panel-audit.json'
    need(json.loads(official.read_bytes())==audit,'unexpected D completeness manifest')
    records=[r for r in rows(panel) if audit['dates'][r['date']]['pool_complete_under_snapshots']]
    old=collections.defaultdict(dict)
    for r in rows(oldranks):
        d,c=r['date'],r['ts_code'];need(c not in old[d],'duplicate original record');old[d][c]=r
    side={};Tobs={};ids=collections.defaultdict(list);verified=set()
    for i,r in enumerate(records):
        d,c=r['date'],r['ts_code'];o=r['outcome'];t=o['T'];m.verify_clock(r,'13:01')
        need((d,c) not in side,'duplicate signal');ids[d].append(i)
        bar=None
        if t and o['filled'] is True and r.get('promoted')==0:
            fp=vintage/'data/raw'/t[:4]/t/'daily.csv';proof=manifest['dates'].get(t,{}).get('files',{}).get('daily.csv')
            if proof:
                if t not in verified:
                    buf=fp.read_bytes();need(hashlib.sha1(b'blob '+str(len(buf)).encode()+b'\0'+buf).hexdigest()==proof['git_blob_sha'],'daily snapshot changed');verified.add(t)
                bar=_daily_file(fp,t).get(c)
        val,ret,status=t_targets(r,bar)
        side[d,c]=dict(seat=val,signed=ret,status=status,net=0. if o['filled'] is False else o['net_return'] if o['status']=='CLOSED' else None)
        Tobs[d,c]=val if status=='unsealed' else None
    D=np.array([r['date'] for r in records]);cs=[r['ts_code'] for r in records]
    O=[r['outcome'] for r in records];never='99999999';F=np.array([np.nan if o['filled'] is None else float(o['filled']) for o in O])
    S=np.array([np.nan if r['promoted'] is None else r['promoted'] for r in records]);Y=np.array([o['net_return'] if o['status']=='CLOSED' else np.nan for o in O])
    L=np.array([np.nan if Tobs[d,c] is None else Tobs[d,c] for d,c in zip(D,cs)])
    ft=np.array([o['T'] or never for o in O]);st=np.array([r['promotion_known_date'] or never for r in records]);yt=np.array([o['known_date'] or never for o in O])
    x=m.design(records,ids);cols=np.arange(x.shape[1]);folds={};rks={k:{} for k in ARMS};history={};latest=None;aux_validation={}
    for month in sorted(set(d[:6] for d in D)):
        ds=sorted(d for d in ids if d.startswith(month));start=ds[0]
        fm=train_mask(D,ft,start)&np.isfinite(F);sm=fm&(F==1)&train_mask(D,st,start)&np.isfinite(S)
        ym=sm&train_mask(D,yt,start)&np.isfinite(Y);lm=sm&(S==0)&np.isfinite(L)
        pf=m.moments_fit(x,D,F,fm,cols);ps=m.moments_fit(x,D,S,sm,cols);pl=m.moments_fit(x,D,L,lm,cols)
        if not(pf and ps and pl and ym.sum()>=40 and len(set(D[ym]))>=10):continue
        prior=daily_weighted(Y[ym],D[ym]);mu=[]
        for ctype in (0,1):
            idx=ym&(S==ctype);n=int(idx.sum());mu.append((n*(daily_weighted(Y[idx],D[idx]) if n else prior)+40*prior)/(n+40))
        limits={'fill':str(max(ft[fm])),'seal':str(max(st[sm])),'exit_1301':str(max(yt[ym])),'aux_T_loss':str(max(st[lm]))}
        need(all(v<start for v in limits.values()),'late training label')
        fold=dict(first_scored=str(start),latest_label_dates=limits,pred_fill=pf,pred_seal=ps,pred_loss=pl,branch_means=mu,
                  fee=.0045,loss_weight=.5,return_labels=int(ym.sum()),aux_labels=int(lm.sum()))
        folds[month]=fold
        for d in ds:
            if d not in old:continue
            ix=ids[d];cc=[cs[i] for i in ix];base,new,delta,loss=scored(x[ix],pf,ps,pl,mu)
            # Diagnostic only: among retrospectively identified bought, unsealed names,
            # does the D-close prediction order their observed T intraday downside?
            av=[(float(loss[j]),cc[j],side[d,cc[j]]['seat']) for j in range(len(cc)) if side[d,cc[j]]['status']=='unsealed']
            if len(av)>=5:
                ranked=sorted(av,key=lambda v:(-v[0],v[1]));w=len(av)//5
                ic=m.corr([a[0] for a in av],[a[2] for a in av])
                aux_validation[d]=dict(n=len(av),ic=ic,best=np.mean([a[2] for a in ranked[:w]]).item(),
                                       worst=np.mean([a[2] for a in ranked[-w:]]).item())
            need(len(cc)==len(set(cc)) and set(cc)==set(old[d]),'pool identity')
            for arm,score in [('new',new),('two_branch',base),('old',[old[d][c]['tech_10'] for c in cc])]:
                rks[arm][d]=[c for c,v in sorted(zip(cc,score),key=lambda z:(-z[1],z[0]))]
            order={k:{c:i for i,c in enumerate(rks[k][d],1)} for k in ARMS}
            need(all(order['old'][c]==old[d][c]['tech_10_rank'] for c in cc),'frozen baseline changed')
            history[d]={k:rks[k][d][:2] for k in ARMS}
            rr=[]
            for j,c in enumerate(cc):
                orig=old[d][c];r=records[ix[j]]
                rr.append(dict(ts_code=c,name=r['name'],promotion_rank=orig['promotion_score_rank'],promotion_score=orig['promotion_score'],
                        old_rank=order['old'][c],old_score=orig['tech_10'],two_branch_rank=order['two_branch'][c],two_branch_score=float(base[j]),
                        new_rank=order['new'][c],profit_rank=order['new'][c],profit_score=float(new[j]),loss_adjustment=float(delta[j]),predicted_T_unsealed_downside=float(loss[j])))
            latest=dict(D=d,source_repo=REPO,source_head=src['head'],model_id=MID,latest_label_dates=limits,
                        fold_sha256=hashlib.sha256(json.dumps(fold,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest(),
                        rows=sorted(rr,key=lambda z:z['new_rank']))
    ds=sorted(history)
    need(ds and ds==sorted(old),'common dates must match old research')
    check=previous['final_signal_preview']
    need(latest['D']==check['D'] and rks['two_branch'][latest['D']]==check['rank_order']['two_branch'],'previous frozen final two-branch list mismatch')
    stats={}
    for title,g in [('all',ds),('later',[d for d in ds if d>='20261001']),('mature',[d for d in ds if d<='20261202'])]:
        stats[title]={k:compare(g,rks,side,k,'new') for k in ('old','two_branch')}
    cov=collections.Counter(z['status'] for z in side.values());meta=dict(model=MID,source=src,asof='20261204',dates=len(ds),first=ds[0],last=ds[-1],
        raw_complete_pool_days=len(ids),raw_complete_pool_rows=len(records),raw_T_status=dict(cov),scored_rows=sum(len(ids[d]) for d in ds),
        verified_T_daily_files=len(verified),panel_sha256=digest(panel),old_ranks_sha256=digest(oldranks),stats=stats)
    meta['conditional_aux_diagnostic']={}
    for name,group in [('all',ds),('later',[d for d in ds if d>='20261001'])]:
        vs=[aux_validation[d] for d in group if d in aux_validation]
        meta['conditional_aux_diagnostic'][name]=dict(days=len(vs),verified_unsealed=sum(v['n'] for v in vs),
            rank_correlation=packed([v['ic'] for v in vs if v['ic'] is not None]),
            predicted_least_risky_fifth_T_downside=packed([v['best'] for v in vs])['mean'],
            predicted_riskiest_fifth_T_downside=packed([v['worst'] for v in vs])['mean'],
            interpretation='Historical auxiliary diagnostic only. Conditioning on realized T branch; equal days and floor(N/5) within each known branch, not investable returns.')
    out.mkdir(parents=True,exist_ok=True)
    for name,doc in [('folds',folds),('latest',latest),('top2-history',history),('validation',meta)]:save(out/(name+'.json'),doc)
    return meta

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--panel',type=Path,default=ROOT/'研究结果/DC30转正可行性-20261204/source/panel-1301.jsonl.gz')
    p.add_argument('--old-ranks',type=Path,default=BASE/'compare/all-research-ranks.jsonl.gz')
    p.add_argument('--audit',type=Path,default=BASE/'panel-audit.json');p.add_argument('--vintage',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    with threadpool_limits(limits=1):v=build(a.panel,a.old_ranks,a.audit,a.vintage,a.out)
    print(v['dates'],v['scored_rows'],v['stats']['mature']['old'])
