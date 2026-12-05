"""Re-fit research weights after D close using only labels matured by D, then rank D's entire roster."""
import argparse
from collections import defaultdict
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
try:
    from . import compare_source_rankers as model
    from .run_offline_tech_backtest import load_rows, sha, dump, complete_training_view
except ImportError:
    import compare_source_rankers as model
    from run_offline_tech_backtest import load_rows, sha, dump, complete_training_view


def fit_and_rank(rows, asof):
    rows=sorted((r for r in rows if r['date']<=asof),key=lambda r:(r['date'],r['ts_code']))
    ids=defaultdict(list)
    if len({(r['date'],r['ts_code']) for r in rows})!=len(rows):raise ValueError('duplicate code/date')
    for i,r in enumerate(rows):ids[r['date']].append(i)
    if asof not in ids:raise ValueError('missing as-of roster')
    x=model.design(rows,ids);days=np.array([r['date'] for r in rows])
    ca=np.arange(2*len(model.FEATURES));cb=np.r_[np.arange(len(model.BASE)),np.arange(len(model.FEATURES),len(model.FEATURES)+len(model.BASE))]
    fit={}
    for key,target,cols in [('promotion','promotion',cb),('fill','fill',cb),('profit_if_filled','closed',ca)]:
        v=[model.field(r,target) for r in rows]
        if any(y is not None and (not date or date<=r['date']) for r,(y,date) in zip(rows,v)):raise ValueError('invalid chronology '+target)
        known=np.array([d or '99999999' for _,d in v]);y=np.array([np.nan if y is None else float(y) for y,_ in v])
        use=np.isfinite(y)&(known<=asof)&(days<asof);m=model.moments_fit(x,days,y,use,cols)
        if not m:raise ValueError('insufficient mature sample for '+target)
        fit[key]={**m,'last_label_available':max(known[use]).item(),'first_signal':min(days[use]).item(),'last_signal':max(days[use]).item()}
    mat=x[ids[asof]];fill=np.clip(model.pred(fit['fill'],mat),.001,.999)
    ret=model.pred(fit['profit_if_filled'],mat);prom=model.pred(fit['promotion'],mat)
    lst=[dict(ts_code=rows[j]['ts_code'],name=rows[j]['name'],promotion_score=float(prom[i]),fill_score=float(fill[i]),
              conditional_net_score=float(ret[i]),profit_score=float(fill[i]*ret[i])) for i,j in enumerate(ids[asof])]
    for axis in ('promotion','profit'):
        for rk,r in enumerate(sorted(lst,key=lambda r:(-r[axis+'_score'],r['ts_code'])),1):r[axis+'_rank']=rk
    return fit,sorted(lst,key=lambda r:r['profit_rank'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['features','outcomes','out']:p.add_argument('--'+n,required=True,type=Path)
    p.add_argument('--asof',required=True);p.add_argument('--train-complete-only',action='store_true');a=p.parse_args()
    F=load_rows(a.features);O=load_rows(a.outcomes)
    if F.keys()!=O.keys():raise ValueError('mismatched input rosters')
    rows=[{**f,**O[k]} for k,f in F.items()]
    with threadpool_limits(limits=1):fit,ranks=fit_and_rank(complete_training_view(rows) if a.train_complete_only else rows,a.asof)
    a.out.mkdir(parents=True,exist_ok=True)
    meta=dict(asof_after_close=a.asof,mode='OFFLINE_RESEARCH_ONLY',features_sha256=sha(a.features),outcomes_sha256=sha(a.outcomes),
              fit_subset=('20/20 observed' if a.train_complete_only else 'all eligible matured labels'),inputs=list(model.FEATURES),design='Within D ordinal scaling, followed by missingness indicators in the same order',
              ridge_regularizer=.25,profit_formula='clip(fill, .001, .999) * profit_if_filled. Scores uncalibrated.',
              ranking_universe=len(ranks),fee=.0045)
    dump(a.out/'postclose-weights.json',{**meta,'fits':fit})
    dump(a.out/'postclose-rankings.json',{**meta,'rows':ranks})
    print(a.asof,len(ranks),{k:m['observations'] for k,m in fit.items()},flush=True)


if __name__=='__main__':main()
