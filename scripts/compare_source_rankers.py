"""Source-only experimental rankings. Fit once per month on matured labels; freeze the whole D cohort."""
from __future__ import annotations
import argparse,collections,gzip,hashlib,json,sys
from pathlib import Path
import numpy as np
from threadpoolctl import threadpool_limits
if str(Path(__file__).resolve().parents[1]/'src') not in sys.path:sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from dc30.exit_policy import CURRENT_EXIT_CLOCK, AFTERNOON_FROM, LEGACY_EXIT_CLOCK, SUPPORTED_CLOCKS, exit_evidence_matches

BASE=('d_gap','opens','first','last','seal_ratio','turnover','log_amount')
TECH=('vol_ratio5','vol_ratio20','amount_ratio5','amount_ratio20','bias5','bias10','bias20','bias30','bias60','macd_dif_pct','macd_dea_pct','macd_hist_pct','kdj_j')
ARMS=('base_10','tech_10','tech_Uopen')
FEATURES=BASE+TECH
ASOURCE='4f2e677b933deda1ff67fe3229ca004b5172c9ed'
def read(p):
    with gzip.open(p,'rt',encoding='utf8') as f:return [json.loads(l) for l in f if l.strip()]
def dump(p,a):p.write_text(json.dumps(a,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
def ordinal(v):
    a=np.asarray([np.nan if i is None else i for i in v],float);ok=np.isfinite(a);out=np.zeros(len(a))
    if ok.sum()>1:
        i=np.where(ok)[0];order=i[np.argsort(a[i],kind='stable')];val=a[order]
        fr=np.r_[0,np.flatnonzero(val[1:]!=val[:-1])+1];to=np.r_[fr[1:],len(val)]
        out[order]=np.repeat((fr+to-1)/(len(val)-1)-1,to-fr)
    return out,(~ok).astype(float)
def design(rows,ids):
    x=np.zeros((len(rows),2*len(FEATURES)))
    for d,ix in ids.items():
        for i,f in enumerate(FEATURES):
            x[ix,i],x[ix,len(FEATURES)+i]=ordinal([rows[j]['f'][f] for j in ix])
    return x

def moments_fit(x,days,y,keep,cols,regularizer=.25):
    # Equal total weight for each training signal date across the available observations.
    ix=np.flatnonzero(keep)
    if len(ix)<40 or len(set(days[ix]))<10:return None
    xx=x[ix][:,cols];dt=days[ix]; yy=y[ix]
    _,di,ct=np.unique(dt,return_inverse=True,return_counts=True);w=1/ct[di];w/=w.sum()
    mu=w@xx;mean=float(w@yy);z=xx-mu
    beta=np.linalg.solve((z*w[:,None]).T@z+regularizer*np.eye(z.shape[1]),(z*w[:,None]).T@(yy-mean))
    return dict(columns=cols.tolist(),mean=mean,mu=mu.tolist(),coef=beta.tolist(),observations=len(ix),dates=len(ct))
def pred(m,x):
    return m['mean']+(x[:,m['columns']]-m['mu'])@m['coef']
def arms_for(clock):
    if clock==LEGACY_EXIT_CLOCK:return ARMS
    if clock in SUPPORTED_CLOCKS:
        suffix=clock.replace(':','')
        return ('base_'+suffix,'tech_'+suffix,'tech_Uopen')
    raise ValueError('Unsupported ranking target '+str(clock))

def verify_clock(r,clock):
    # Untagged panels produced before the policy existed are the original 10:00 experiment.
    e=r['outcome'];tag=e.get('planned_exit_clock')
    if tag is None and clock==LEGACY_EXIT_CLOCK and r['date']<AFTERNOON_FROM and (e.get('known_date') or '')<AFTERNOON_FROM:return
    if tag!=clock:raise ValueError('Profit target '+clock+' does not match panel planned_exit_clock '+str(tag))
    if clock!=LEGACY_EXIT_CLOCK and e['status']=='CLOSED':
        t,u,exit_day,known=(e.get(k) for k in ('T','U','exit_date','known_date'))
        if not all(isinstance(v,str) for v in (t,u,exit_day,known)) or not (r['date']<t<u<=exit_day<=known) or not exit_evidence_matches(e,u,instruction_clock=clock):
            raise ValueError(f'{clock} realized label needs matched U, execution evidence and release date')

def field(r,k,clock=LEGACY_EXIT_CLOCK):
    e=r['outcome']
    if k=='promotion':return r.get('promoted'),r.get('promotion_known_date')
    if k=='fill':return e['filled'],e['T']
    if k=='closed':
        verify_clock(r,clock);return (e['slot_return'] if e['status']=='CLOSED' else None),e.get('known_date')
    if k=='aux':return r.get('aux_net'),r.get('aux_known_date')
    raise KeyError(k)
def scoring(rows,clock=LEGACY_EXIT_CLOCK):
    arms=arms_for(clock)
    keys=[(r['date'],r['ts_code']) for r in rows]
    if len(set(keys))!=len(keys):raise ValueError('duplicate stock in D pool')
    ids=collections.defaultdict(list)
    for j,r in enumerate(rows):ids[r['date']].append(j)
    x=design(rows,ids);days=np.array([r['date'] for r in rows])
    ca=np.arange(2*len(FEATURES));cb=np.r_[np.arange(len(BASE)),np.arange(len(FEATURES),len(FEATURES)+len(BASE))]
    targets={}
    for t in ('fill','closed','aux','promotion'):
        v=[field(r,t,clock) for r in rows]
        if any(y is not None and (not a or a<=r['date']) for r,(y,a) in zip(rows,v)):raise ValueError('label chronology '+t)
        targets[t]=(np.array([np.nan if y is None else float(y) for y,a in v]),np.array([a or '99999999' for y,a in v]))
    months=sorted(set(d[:6] for d in days));out={};folds={}
    for month in months:
        ds=sorted(d for d in ids if d.startswith(month));start=ds[0]; fit={}; info={}
        for key,t,cols in [('promotion','promotion',cb),('fill','fill',cb),(arms[0],'closed',cb),(arms[1],'closed',ca),('tech_Uopen','aux',ca)]:
            y,known=targets[t];use=np.isfinite(y)&(known<start)&(days<start);m=moments_fit(x,days,y,use,cols)
            fit[key]=m;info[key]=dict(n=int(use.sum()),signal_days=len(set(days[use])),last_known=max(known[use]).item() if use.any() else None,ready=bool(m))
            if m:info[key]['params']=m
        folds[month]=dict(start=start,training=info)
        if clock!=LEGACY_EXIT_CLOCK:folds[month]['profit_model_target_exit_clock']=clock
        if not all(fit.values()):continue # comparative research warmup, never call this an empty trading-day universe
        for d in ds:
            ix=ids[d];mat=x[ix];codes=[rows[i]['ts_code'] for i in ix]
            fill=np.clip(pred(fit['fill'],mat),.001,.999)
            # Bounded linear probability estimates are input scores, not certified event probabilities.
            pp=pred(fit['promotion'],mat)
            sc={key:(fill*pred(fit[key],mat)).tolist() for key in arms}
            result=[]
            for k,i in enumerate(ix):
                r=rows[i];v=dict(date=d,ts_code=codes[k],name=r['name'],promotion_score=float(pp[k]),fill_score=float(fill[k]))
                for key in arms:v[key]=sc[key][k]
                result.append(v)
            for fld in ('promotion_score',)+arms:
                for rk,q in enumerate(sorted(result,key=lambda k:(-k[fld],k['ts_code'])),1):q[fld+'_rank']=rk
            out[d]=sorted(result,key=lambda r:r[arms[0]+'_rank'])
    return out,folds
def ret(o,target):
    if target in ('10','1301','1019'):verify_clock(o,LEGACY_EXIT_CLOCK if target=='10' else target[:2]+':'+target[2:])
    elif target!='aux':raise ValueError('Unknown evaluation target')
    if o['outcome']['filled'] is False:return 0.
    return o['outcome']['slot_return'] if target!='aux' else o.get('aux_net')
def corr(a,b):
    x=ordinal(a)[0];y=ordinal(b)[0];sx=np.std(x);sy=np.std(y)
    return float(np.mean((x-x.mean())*(y-y.mean()))/(sx*sy)) if sx>0 and sy>0 else None
def mean(a):return float(np.mean(a)) if len(a) else None
def evaluate(rs,raw,k=2,clock=LEGACY_EXIT_CLOCK):
    arms=arms_for(clock)
    panel={(q['date'],q['ts_code']):q for q in raw};out={}
    for target in (('10' if clock==LEGACY_EXIT_CLOCK else clock.replace(':','')),'aux'):
        s={a:dict(known=[],picks=0,complete=[],rhos=[]) for a in arms}
        top10={a:{i:[] for i in range(1,11)} for a in arms}
        both_settled={a:0 for a in arms[1:]}
        pairs={a:dict(changed=0,resolvable=0,changed_deltas=[],all_resolved=[],unk=0,identical=0,by_month={}) for a in arms[1:]}
        pooled=known=filled=closed=0;full_days=0;eligible_ic_days=0
        for d,r in sorted(rs.items()):
            tick=[z['ts_code'] for z in r];y={c:ret(panel[d,c],target) for c in tick}
            cknown=[c for c in tick if y[c] is not None];obsrows=[z for z in r if y[z['ts_code']] is not None]
            pooled+=len(tick);known+=len(cknown);filled+=sum(panel[d,c]['outcome']['filled'] is True for c in tick)
            closed+=sum(panel[d,c]['outcome']['filled'] is True and y[c] is not None for c in tick)
            full_days+=int(len(tick)==len(cknown))
            eligible_ic_days+=int(len(obsrows)>=5)
            lists={}
            for arm in arms:
                for z in r:
                    rk=z[arm+'_rank']
                    if rk<=10:top10[arm][rk].append(y[z['ts_code']])
                selected=[z['ts_code'] for z in r if z[arm+'_rank']<=k];lists[arm]=set(selected)
                sy=[y[c] for c in selected if y[c] is not None];s[arm]['known']+=sy;s[arm]['picks']+=len(selected)
                if len(sy)==len(selected):s[arm]['complete'].append(sum(sy)/min(k,len(tick)))
                if len(obsrows)>=5:
                    rho=corr([z[arm] for z in obsrows],[y[z['ts_code']] for z in obsrows])
                    if rho is not None:s[arm]['rhos'].append(rho)
            for arm in arms[1:]:
                base,new=lists[arms[0]],lists[arm];both_settled[arm]+=int(all(y[c] is not None for c in base|new));plus=new-base;minus=base-new; p=pairs[arm]
                if not plus:p['identical']+=1;p['all_resolved'].append(0.);continue
                p['changed']+=1
                if any(y[c] is None for c in plus|minus):p['unk']+=1;continue
                delta=(sum(y[c] for c in plus)-sum(y[c] for c in minus))/min(k,len(tick))
                p['resolvable']+=1;p['changed_deltas'].append(delta);p['all_resolved'].append(delta);p['by_month'].setdefault(d[:6],[]).append(delta)
        for p in pairs.values():
            vals=p['changed_deltas'];p['changed_wins']=sum(a>1e-12 for a in vals);p['changed_losses']=sum(a<-1e-12 for a in vals)
            p['by_month']={mo:{'n':len(arr),'mean_resolved_change':mean(arr)} for mo,arr in p['by_month'].items()}
            for field in ('changed_deltas','all_resolved'):
                vals=p.pop(field);p[field+'_mean']=mean(vals);p[field+'_n']=len(vals)
        byrank={}
        for arm,slots in top10.items():
            byrank[arm]={}
            for rk,all_slots in slots.items():
                v=[y for y in all_slots if y is not None]
                byrank[arm][str(rk)]=dict(nominated=len(all_slots),known=len(v),unknown=len(all_slots)-len(v),avg_known=mean(v),
                      median_known=float(np.median(v)) if v else None,worst_known=min(v,default=None),share_positive_known=mean([y>0 for y in v]))
        out[target]=dict(by_rank_including_known_nonfills=byrank,both_top_groups_settled_days=both_settled,days=len(rs),universe=pooled,return_known=known,known_filled=filled,settled_filled=closed,
           full_universe_settled_days=full_days,days_with_five_outcomes=eligible_ic_days,
           arms={a:dict(selected=s[a]['picks'],known_selected=len(s[a]['known']),mean_known_selected=mean(s[a]['known']),complete_top_days=len(s[a]['complete']),
                    mean_on_own_complete_top_days=mean(s[a]['complete']),identifiable_rankIC_days=len(s[a]['rhos']),known_subset_mean_rankIC=mean(s[a]['rhos'])) for a in arms},paired_vs_base=pairs)
    return out
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--panel',required=True,type=Path);ap.add_argument('--audit',required=True,type=Path);ap.add_argument('--out',required=True,type=Path);ap.add_argument('--exit-clock',choices=SUPPORTED_CLOCKS,default=CURRENT_EXIT_CLOCK,help='Use a panel constructed for the same fixed exit instruction.');a=ap.parse_args()
    audit=json.loads(a.audit.read_text(encoding='utf8'));panelhash=hashlib.sha256(a.panel.read_bytes()).hexdigest()
    if audit.get('sha256')!=panelhash:raise ValueError('source panel and daily completeness audit do not match')
    all_rows=sorted(read(a.panel),key=lambda r:(r['date'],r['ts_code']))
    raw=[r for r in all_rows if audit['dates'][r['date']]['pool_complete_under_snapshots']]
    q=a.out;q.mkdir(exist_ok=True,parents=True)
    with threadpool_limits(limits=1):out,folds=scoring(raw,a.exit_clock)
    if not out:raise ValueError('no mature source-only model can yet be evaluated')
    head=(audit.get('input_manifest') or {}).get('head')
    ev=evaluate(out,raw,clock=a.exit_clock);latest=max(out);rows=out[latest];lookup={r['ts_code']:r for r in raw if r['date']==latest}
    report=dict(source_repo='njedu2023-prog/a-share-top3-data',source_head=head,profit_model_target_exit_clock=a.exit_clock,dates=[min(out),max(out)],panel_dates=len(set(r['date'] for r in raw)),
        panel_rows_all_confirmed=len(all_rows),panel_rows_complete_pool_only=len(raw),window_days=len(out),metrics=ev,primary_rule='D ranks 1 and 2 even when scores below zero. No trade gate. Scores exploratory and not calibrated expected returns.',
        panel_sha256=panelhash,panel_audit_sha256=hashlib.sha256(a.audit.read_bytes()).hexdigest(),
        fold_summary={k:{'start':v['start'],'training':{n:{x:y for x,y in item.items() if x!='params'} for n,item in v['training'].items()}} for k,v in folds.items()})
    dump(q/'results.json',report);dump(q/'folds.json',folds)
    slim=[]
    for z in rows:
        u=lookup[z['ts_code']];slim.append({**z,'f':u['f'],'technicals':u['tech']})
    dump(q/'latest-research.json',dict(D=latest,pool_size=len(rows),mode='RESEARCH_COMPARISON_NOT_PRODUCTION',source_head=head,profit_model_target_exit_clock=a.exit_clock,rows=slim))
    with gzip.GzipFile(filename=str(q/'all-research-ranks.jsonl.gz'),mode='wb',mtime=0) as f:
        for d,r in sorted(out.items()):
            for z in r:f.write((json.dumps(z,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode())
    print(latest,len(rows),len(out),json.dumps(ev['10' if a.exit_clock==LEGACY_EXIT_CLOCK else a.exit_clock.replace(':','')]['paired_vs_base']))
if __name__=='__main__':main()
