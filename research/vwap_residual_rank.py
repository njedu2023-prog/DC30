"""Research-only full-pool ranking. All wealth ratios use the existing DC30 price convention."""
import argparse, collections, csv, gzip, hashlib, json, math, subprocess, sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import compare_source_rankers as model, source_rank_outcome as pricing
from research.profit_1301_feasibility import digest
SOURCE='4f2e677b933deda1ff67fe3229ca004b5172c9ed'
ARCH='87e7ed1078c01dac888374c6c3223ea1eb310335'
OUTPUT=ROOT/'reports/20261204/vwap-residual'
BASE=ROOT/'研究结果/DC30单源排序-20261204'
COST=.0045
def need(b,s):
    if not b:raise ValueError(s)
def blob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def save(p,r):
    s=json.dumps(r,indent=1,ensure_ascii=False,allow_nan=False)+'\n'
    if p.exists():need(p.read_text()==s,'refusing to change frozen output '+str(p))
    else:p.write_text(s)
def mean(v):return float(np.mean(v)) if v else None
def estimate(o,t,u,lim):
    if o['filled'] is False:return 0.,o['T']
    if o['filled'] is not True or not(t and u and lim):return None,None
    try:
        ref,origin=pricing.reference(u)
        if not ref or (origin!='reported' and not pricing.matched_limit_pair(ref,lim)):return None,None
        lo,hi,op,cl,vol,amount,fl,cap=map(float,[u['low'],u['high'],t['open'],t['close'],u['vol'],u['amount'],lim['down_limit'],lim['up_limit']])
        if not (all(math.isfinite(v) and v>0 for v in [lo,hi,op,cl,vol,amount,fl,cap]) and fl<=lo<=hi<=cap and hi>fl and abs(op-o['entry_price'])<1e-7):return None,None
        px=amount*10/vol  # daily.amount thousands of CNY, vol hundreds of shares
        if not lo-.005<=px<=hi+.005:return None,None
        return px*(cl/ref)/op-1-COST,o['U']
    except (ValueError,ZeroDivisionError,TypeError,KeyError):return None,None
def train_before(days,known,target,start):
    return (days<start)&(known<start)&np.isfinite(target)
def run(vintage,extra,repo,out):
    val=json.loads((ROOT/'reports/20261204/forward-loss/model/validation.json').read_bytes())
    p=ROOT/'研究结果/DC30转正可行性-20261204/source/panel-1301.jsonl.gz';op=BASE/'compare/all-research-ranks.jsonl.gz'
    audit=json.loads((ROOT/'reports/20261204/rank-research/panel-audit.json').read_bytes())
    manifest=json.loads((vintage/'manifest.json').read_bytes())
    need(val['panel_sha256']==digest(p) and val['old_ranks_sha256']==digest(op) and digest(vintage/'manifest.json')==val['source']['sha256'] and manifest['head']==SOURCE and manifest['upstream']=='njedu2023-prog/a-share-top3-data','input source mismatch')
    rows=[r for r in model.read(p) if audit['dates'][r['date']]['pool_complete_under_snapshots']]
    old={(r['date'],r['ts_code']):r for r in model.read(op)}
    ids=collections.defaultdict(list);checked=set()
    def quotes(d,name):
        rec=manifest['dates'].get(d,{}).get('files',{}).get(name)
        if not rec:return {}
        f=vintage/'data/raw'/d[:4]/d/name
        if f not in checked:need(blob(f.read_bytes())==rec['git_blob_sha'],'invalid quote blob');checked.add(f)
        return pricing._daily_file(f,d)
    proxy=[];exact=[];pk=[];ek=[]
    for i,r in enumerate(rows):
        d,c=r['date'],r['ts_code'];ids[d].append(i);o=r['outcome'];model.verify_clock(r,'13:01')
        t,u=o['T'],o['U'];a,k=estimate(o,quotes(t,'daily.csv').get(c),quotes(u,'daily.csv').get(c),quotes(u,'stk_limit.csv').get(c))
        e=0. if o['filled'] is False else o['slot_return'] if o['status']=='CLOSED' else None
        proxy.append(a);pk.append(k or '99999999');exact.append(e);ek.append(o['known_date'] or '99999999')
    X=model.design(rows,ids);D=np.array([r['date'] for r in rows]);P=np.array(proxy,float);E=np.array(exact,float);R=E-P;K=np.array(pk);L=np.where(K>np.array(ek),K,np.array(ek));cols=np.arange(X.shape[1])
    hist={};folds={};latest=[];scored_rows=0;allr={}
    for month in sorted({d[:6] for d in ids}):
        dates=sorted(d for d in ids if d.startswith(month));start=dates[0]
        a=train_before(D,K,P,start);b=train_before(D,L,R,start)
        f=model.moments_fit(X,D,P,a,cols);g=model.moments_fit(X,D,R,b,cols)
        if f is None or g is None:continue
        folds[month]=dict(proxy=f,residual=g,max_proxy_release=str(max(K[a])),max_resid_release=str(max(L[b])),first_scored=start)
        for d in dates:
            ix=ids[d];cs=[rows[i]['ts_code'] for i in ix]
            if (d,cs[0]) not in old:continue
            need(set(cs)=={c for day,c in old if day==d} and len(cs)==len(set(cs)),'incomplete comparison pool')
            s=model.pred(f,X[ix])+.5*model.pred(g,X[ix])
            ordered=sorted(zip(ix,s),key=lambda x:(-x[1],rows[x[0]]['ts_code']))
            orig=sorted(ix,key=lambda i:old[d,rows[i]['ts_code']]['tech_10_rank'])
            hist[d]={'new':[i for i,v in ordered[:2]],'old':orig[:2]}
            allr[d]=[dict(ts_code=rows[i]['ts_code'],name=rows[i]['name'],profit_rank=k,score=float(v),old_rank=old[d,rows[i]['ts_code']]['tech_10_rank'],promotion_rank=old[d,rows[i]['ts_code']]['promotion_score_rank']) for k,(i,v) in enumerate(ordered,1)]
            scored_rows+=len(ix)
    need(set(hist)==set(d for d,c in old),'missing ranked days')
    # Eval-only supplement. Its bytes / outcomes never enter the fitting loop above.
    tree=subprocess.check_output(['git','-C',str(repo),'ls-tree','-r',ARCH,'data/dc30_exit_archive/sessions/20261204/minute/1min']).decode().splitlines()
    blobids={Path(line.split('\t')[1]).name:line.split()[2] for line in tree}
    codes=[rows[i]['ts_code'] for i in ids['20261202']]
    need(set(blobids)=={c+'.csv' for c in codes},'recovered cohort mismatch')
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td)
        for date in ['20261203','20261204']:
            sub=tmp/'2026'/date;sub.mkdir(parents=True)
            for name in ['daily.csv','stk_limit.csv']:
                quotes(date,name);(sub/name).symlink_to((vintage/'data/raw/2026'/date/name).resolve())
        folder=extra/'2026/20261204/minute/1min'
        for name,oid in blobids.items():need(blob((folder/name).read_bytes())==oid,'archive hash mismatch')
        (tmp/'2026/20261204/minute').symlink_to(folder.parent.resolve())
        more=pricing.label_day(tmp,'20261202',codes,calendar=['20261202','20261203','20261204'],exit_clock='13:01')
    for i in ids['20261202']:
        r=more[rows[i]['ts_code']]
        need(r['slot_return'] is not None,'incomplete exit cohort')
        if exact[i] is not None:need(abs(exact[i]-r['slot_return'])<1e-9,'archive conflicts with existing outcome')
        exact[i]=r['slot_return']
    def evaluate(arr,group):
        daily={};n=collections.Counter()
        for d in group:
            vals={}
            for nm,idx in hist[d].items():
                v=[arr[i] for i in idx];n[nm]+=sum(y is not None for y in v)
                vals[nm]=mean(v) if all(y is not None for y in v) else None
            daily[d]=vals
        g=[v for v in daily.values() if None not in v.values()]
        return dict(paired_days=len(g),slots=2*len(group),known=dict(n),old=mean([v['old'] for v in g]),new=mean([v['new'] for v in g]),daily=daily)
    ds=[d for d in sorted(hist) if d<='20261202']
    exactstat=evaluate(exact,ds);pxstat=evaluate(proxy,ds)
    latest=max(hist)
    summary=dict(source=SOURCE,archive=ARCH,protocol_sha256=digest(OUTPUT/'protocol.json'),signal_days=len(hist),scored_rows=scored_rows,cmp_mature_dates=len(ds),new_vs_old_changed_days=sum(set(hist[d]['old'])!=set(hist[d]['new']) for d in ds),exact=exactstat,proxy=pxstat,later_proxy=evaluate(proxy,[d for d in ds if d>='20261001']),recent_recovered=dict(D='20261202',count=len(codes),all_mean=mean([exact[i] for i in ids['20261202']]),top2=exactstat['daily']['20261202']),latest=latest)
    out.mkdir(parents=True,exist_ok=True);save(out/'evaluation.json',summary);save(out/'december-model.json',folds['202612']);save(out/'latest.json',dict(D=latest,model='dc30-vwap-residual-v1',rows=allr[latest]));save(out/'historical-top2.json',{d:{k:[rows[i]['ts_code'] for i in ix] for k,ix in v.items()} for d,v in hist.items()})
    return summary
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for n in ['vintage','extra','repo']:p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--out',type=Path,default=OUTPUT);a=p.parse_args();r=run(a.vintage,a.extra,a.repo,a.out)
    print({k:v for k,v in r.items() if k not in ['exact','proxy','later_proxy']});print({k:{a:b for a,b in r[k].items() if a!='daily'} for k in ['exact','proxy','later_proxy']})
