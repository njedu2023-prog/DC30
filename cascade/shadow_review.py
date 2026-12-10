"""Compare locked daily selections against final outcomes. Builds no ranks and places no orders."""
import math
import datetime as dt
from pathlib import Path
from statistics import mean, median

from . import forward_training as ft, shadow
from .daily import save
from .source import BJ

BUDGET = 100_000
SIZES = (1, 3, 10)
NAMES = ('base','official','shadow')


def budget_share(auction):
    if not auction: return None
    price, volume, amount = (auction.get(k) for k in ('price','vol','amount'))
    if not all(type(x) in (float,int) and math.isfinite(x) and x>0 for x in (price,volume,amount)):
        return None
    # Unit check: upstream auction price in yuan, volume in shares, amount in yuan.
    return BUDGET/amount if math.isclose(price*volume,amount,rel_tol=.001,abs_tol=1.) else None


def measure(group):
    closed=[r['filled_net'] for r in group if r['final_status']=='SETTLED']
    cash=sum(r['final_status']=='NO_FILL' for r in group)
    unknown=len(group)-len(closed)-cash
    slots=[*closed,*([0.0]*cash)]
    prices=[r['score'] for r in group if r['score'] is not None]
    ratios=[r['budget_share'] for r in group if r['budget_share'] is not None]
    return dict(n=len(group),closed=len(closed),no_fill=cash,unknown=unknown,
                positive=sum(v>0 for v in closed),win_rate=sum(v>0 for v in closed)/len(closed) if closed else None,
                closed_mean=mean(closed) if closed else None,
                seat_mean=mean(slots) if slots and not unknown else None,
                predicted_mean=mean(prices) if prices and len(prices)==len(group) else None,
                auction_known=len(ratios),auction_below_budget=sum(v>1 for v in ratios),
                max_budget_share=max(ratios,default=None),median_budget_share=median(ratios) if ratios else None)


def rank_rows(rows, field):
    if sorted(r[field] for r in rows)!=list(range(1,len(rows)+1)):
        raise ValueError('invalid ranks: '+field)
    return sorted(rows,key=lambda r:r[field])


def build(data):
    data=Path(data)
    ex=data/'exit-study'; training=data/'forward-training'
    idx=ft.read(ex/'index.json'); labels={v['D']:v for v in ft.read(training/'index.json')['days']}
    days=[]
    for e in idx['days']:
        d=e['D']; day=ft.read(data/'days'/(d+'.json'))
        final=e['revisions'][-1]; obs=ft.read(ex/final['path'])
        if ft.digest(obs)!=final['sha256'] or obs['frozen_hash']!=ft.digest(day):
            raise ValueError('final evidence mismatch')
        lrev=labels[d]['revisions'][-1]; lab=ft.read(training/lrev['path'])
        if ft.digest(lab['rows'])!=lrev['rows_sha256'] or lab['as_of']>idx['as_of'] or obs['as_of']>idx['as_of']:
            raise ValueError('label cutoff or digest mismatch')
        if any([obj[k] for k in ('D','T','U')]!=[day[k] for k in ('D','T','U')] for obj in (lab,obs)):
            raise ValueError('trading date mismatch')
        rows={r['code']:r for r in obs['rows']}; auction={r['code']:r.get('t_auction') for r in lab['rows']}
        codes={r['code'] for r in day['rows']}
        if set(rows)!=codes or set(auction)!=codes or len(rows)!=len(obs['rows']) or len(auction)!=len(lab['rows']):
            raise ValueError('outcome universe mismatch')
        def evaluated(r,score=None):
            c=r['code']
            return dict(rows[c],score=score,budget_share=budget_share(auction[c]))
        item=dict(D=d,T=day['T'],U=day['U'],pool=measure([evaluated(r) for r in day['rows']]),
                  groups={},status='before_start' if d<shadow.START else 'missing_freeze',
                  outcome_path=final['path'],label_path=lrev['path'])
        ranks={k:(day['rows'],col,score) for k,col,score in [('base','base_profit_rank','base_profit_score'),('official','profit_rank','profit_score')]}
        path=data/'shadow-ranks'/(d+'.json')
        if path.exists():
            sh=ft.read(path)
            if (sh['D']!=d or sh['frozen_list_sha256']!=ft.digest(day) or sh['feature_sha256']!=labels[d]['feature_sha256']
                or not dt.datetime.fromisoformat(day['frozen_at'])<=dt.datetime.fromisoformat(sh['frozen_at'])<dt.datetime.strptime(day['T']+'0915','%Y%m%d%H%M').replace(tzinfo=BJ)
                or sh['source_sha']!=day['upstream_sha'] or sh['calendar_sha']!=day['archive_sha']
                or sh['version']!=shadow.VERSION or sh['origin']!='prospective' or d<shadow.START
                or {r['code'] for r in sh['rows']}!=codes or len(sh['rows'])!=len(codes)):
                raise ValueError('incompatible shadow freeze')
            ranks['shadow']=(sh['rows'],'shadow_rank','shadow_score')
            item.update(status='frozen',coverage=sh['coverage'],original_coverage=sh['original_coverage'],frozen_at=sh['frozen_at'])
        for k,(cohort,field,score) in ranks.items():
            ordered=rank_rows(cohort,field)
            item['groups'][k]={str(n):measure([evaluated(r,r[score]) for r in ordered[:n]]) for n in SIZES}
        days.append(item)
    paired={}
    for n in map(str,SIZES):
        comp=[e for e in days if e['status']=='frozen' and e['pool']['seat_mean'] is not None
              and all(e['groups'][k][n]['seat_mean'] is not None for k in NAMES)]
        paired[n]={'days':len(comp),'versions':{}}
        for k in NAMES:
            ms=[e['groups'][k][n] for e in comp]
            vals=[v['seat_mean'] for v in ms]
            paired[n]['versions'][k]=dict(seat_mean=mean(vals) if vals else None,worst_day=min(vals,default=None),
                excess=mean(v['seat_mean']-e['pool']['seat_mean'] for v,e in zip(ms,comp)) if ms else None,
                prediction_gap=mean(v['predicted_mean']-v['seat_mean'] for v in ms) if ms else None)
    return dict(schema='dc30.shadow-review.v1',version=shadow.VERSION,start=shadow.START,
                as_of=idx['as_of'],budget_cny=BUDGET,days=days,paired=paired)


def refresh(data):
    save(Path(data)/'exit-study'/'shadow-comparison.json',build(data))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path,default=Path('docs/data'))
    refresh(p.parse_args().data)
