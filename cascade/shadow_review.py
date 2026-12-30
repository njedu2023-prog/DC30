"""Compare frozen nominations and separate historical replays against the latest verified outcomes."""
import math
import datetime as dt
from pathlib import Path
from statistics import mean, median

from . import forward_training as ft, model as m, shadow
from .daily import save
from .mx04s_replay import FILE as MX04S_REPLAY_FILE, load_replays
from .source import BJ

BUDGET = 100_000
SIZES = (1, 3, 10)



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
    holding=sum(r['final_status']=='DEFERRED' or (r['final_status']=='PENDING' and r.get('entry_price') is not None) for r in group)
    awaiting=sum(r['final_status']=='PENDING' and r.get('reason')=='AWAITING_ENTRY_DAY' for r in group)
    return dict(n=len(group),closed=len(closed),no_fill=cash,unknown=unknown,
                holding=holding,awaiting_entry=awaiting,unverified=unknown-holding-awaiting,
                closed_sum=math.fsum(closed),predicted_sum=math.fsum(prices),predicted_n=len(prices),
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



def replay_original_057(training, entry, day, model):
    path = entry.get('feature_path')
    if not path:
        return None
    feature = ft.read(training/path)
    if (feature['D'] != day['D'] or feature['frozen_list_sha256'] != ft.digest(day)
            or ft.digest(feature) != entry['feature_sha256']
            or feature['upstream_repository'] != m.SOURCE or feature['upstream_sha'] != day['upstream_sha']
            or feature['archive_sha'] != day['archive_sha']):
        raise ValueError('historical 057 replay source mismatch')
    candidates = [dict(ts_code=r['code'], name=r['name'], date=day['D'], f=r['inputs'])
                  for r in feature['rows']]
    if sorted(r['ts_code'] for r in candidates) != sorted(r['code'] for r in day['rows']):
        raise ValueError('historical 057 replay universe mismatch')
    return m.score_original_057(model, candidates, day['D'])


def paired_summary(days, names):
    result = {}
    for size in map(str, SIZES):
        common = [d for d in days if d['pool']['seat_mean'] is not None
                  and all((key == 'official' or d['origins'].get(key) in ('official', 'prospective'))
                          and d['groups'][key][size]['seat_mean'] is not None for key in names)]
        versions = {}
        for key in names:
            groups = [d['groups'][key][size] for d in common]
            values = [g['seat_mean'] for g in groups]
            versions[key] = dict(seat_mean=mean(values) if values else None, worst_day=min(values, default=None),
                excess=mean(v-d['pool']['seat_mean'] for v,d in zip(values,common)) if values else None,
                prediction_gap=mean(g['predicted_mean']-g['seat_mean'] for g in groups)
                if values and all(g['predicted_mean'] is not None for g in groups) else None)
        result[size] = dict(days=len(common), versions=versions)
    return result


def cumulative_summary(days):
    """Aggregate the latest outcome for each frozen D without mixing replays and forward ranks."""
    if len({d['D'] for d in days}) != len(days):
        raise ValueError('duplicate signal date in cumulative comparison')
    counts = ('n', 'closed', 'positive', 'no_fill', 'unknown', 'holding', 'awaiting_entry',
              'unverified', 'predicted_n', 'auction_known', 'auction_below_budget')
    result = {}
    for scope, origins in [('forward', ('official', 'prospective')), ('replay', ('replay',))]:
        result[scope] = {}
        for size in map(str, SIZES):
            versions = {}
            for key in ('base', 'rank4', 'original057', 'sd01', 'mx04s', 'shadow'):
                samples = [(day, day['groups'][key][size]) for day in days
                           if day['origins'].get(key) in origins]
                row = {col: sum(group[col] for _, group in samples) for col in counts}
                known = row['closed'] + row['no_fill']
                gain = math.fsum(group['closed_sum'] for _, group in samples)
                predicted = math.fsum(group['predicted_sum'] for _, group in samples)
                complete = [group['seat_mean']-day['pool']['seat_mean'] for day, group in samples
                            if group['seat_mean'] is not None and day['pool']['seat_mean'] is not None]
                dates = [day['D'] for day, _ in samples]
                maxima = [group['max_budget_share'] for _, group in samples if group['max_budget_share'] is not None]
                row.update(days=len(samples), first=min(dates, default=None), last=max(dates, default=None),
                           known=known, win_rate=row['positive']/row['closed'] if row['closed'] else None,
                           closed_mean=gain/row['closed'] if row['closed'] else None,
                           known_seat_mean=gain/known if known else None,
                           predicted_mean=predicted/row['predicted_n'] if row['predicted_n'] else None,
                           max_budget_share=max(maxima, default=None), paired_days=len(complete),
                           excess=mean(complete) if complete else None,
                           realized_equal_budget_cny=gain*BUDGET if row['closed'] else None)
                versions[key] = row
            result[scope][size] = versions
    return result


def build(data, *, save_detail=None):
    data=Path(data)
    ex=data/'exit-study'; training=data/'forward-training'
    idx=ft.read(ex/'index.json'); labels={v['D']:v for v in ft.read(training/'index.json')['days']}
    model = m.load_model()
    replays = load_replays(data)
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
        item.update(official_version=day['model_version'], exit_clock=e.get('exit_clock', obs.get('exit_clock')),
                    origins=dict(base='prospective',rank4='official',original057='unavailable',shadow='unavailable'))
        ranks={'base':(day['rows'],'base_profit_rank','base_profit_score'),
               'official':(day['rows'],'profit_rank','profit_score')}
        mx04s = day['model_version'] == m.MX04S_ID
        if mx04s or day['model_version'] in (m.SD01_ID, m.ORIGINAL_057_ID):
            item['origins']['rank4']='prospective'
            ranks['rank4']=(day['rows'],'rank4_profit_rank','rank4_profit_score')
            if mx04s or day['model_version'] == m.SD01_ID:
                item['origins']['original057']='prospective'
                if mx04s:
                    if day.get('model_sha256') != m.MX04S_SHA256 or day.get('sd01_sha256') != m.SD01_SHA256:
                        raise ValueError('MX04-S model identity mismatch')
                    item['origins'].update(mx04s='official',sd01='prospective')
                    ranks['mx04s']=ranks['official']
                    ranks['sd01']=(day['rows'],'sd01_profit_rank','sd01_profit_score')
                else:
                    item['origins']['sd01']='official'
                    ranks['sd01']=ranks['official']
                ranks['original057']=(day['rows'],'original057_profit_rank','original057_profit_score')
            else:
                item['origins']['original057']='official'
                ranks['original057']=ranks['official']
        else:
            ranks['rank4']=ranks['official']
            replay=replay_original_057(training,labels[d],day,model)
            if replay is not None:
                ranks['original057']=(replay,'profit_rank','profit_score')
                item['origins']['original057']='replay'
        path=data/'shadow-ranks'/(d+'.json')
        if path.exists():
            sh=ft.read(path)
            if (sh['D']!=d or sh['frozen_list_sha256']!=ft.digest(day) or sh['feature_sha256']!=labels[d]['feature_sha256']
                or not dt.datetime.fromisoformat(day['frozen_at'])<=dt.datetime.fromisoformat(sh['frozen_at'])<dt.datetime.strptime(day['T']+'0915','%Y%m%d%H%M').replace(tzinfo=BJ)
                or (mx04s and (sh.get('official_version')!=m.MX04S_ID or sh.get('official_model_sha256')!=m.MX04S_SHA256
                              or sh.get('sd01_sha256')!=m.SD01_SHA256))
                or sh['source_sha']!=day['upstream_sha'] or sh['calendar_sha']!=day['archive_sha']
                or sh['version']!=shadow.VERSION or sh['origin']!='prospective' or d<shadow.START
                or {r['code'] for r in sh['rows']}!=codes or len(sh['rows'])!=len(codes)):
                raise ValueError('incompatible shadow freeze')
            item['origins']['shadow']='prospective'
            ranks['shadow']=(sh['rows'],'shadow_rank','shadow_score')
            item.update(status='frozen',coverage=sh['coverage'],original_coverage=sh['original_coverage'],frozen_at=sh['frozen_at'])
        for k,(cohort,field,score) in ranks.items():
            ordered=rank_rows(cohort,field)
            # Reference scores omit the role objective and mix MX02-C with SD01.
            # Keep them in frozen detail only, never as a forecast of net return.
            reference = mx04s and k in ('official','mx04s')
            item['groups'][k]={str(n):measure([evaluated(r,None if reference else r[score]) for r in ordered[:n]])
                               for n in SIZES}
        item['comparison_path'] = f'exit-study/comparisons/{d}.json'
        if save_detail:
            detail = {r['code']:dict(code=r['code'], name=r['name'], rankings={},
                exit_status=rows[r['code']]['final_status'], filled_net=rows[r['code']]['filled_net'])
                for r in day['rows']}
            for key,(cohort,field,score) in ranks.items():
                if key != 'official':
                    for r in cohort:
                        entry = dict(rank=r[field], score=r[score])
                        if key == 'mx04s':
                            entry.update(role=r['mx04s_role'], score_source=r['mx04s_score_source'], c_rank=r['mx04s_c_rank'])
                        detail[r['code']]['rankings'][key] = entry
            save_detail(data/item['comparison_path'], dict(D=d, T=day['T'], U=day['U'],
                exit_clock=item['exit_clock'], official_version=day['model_version'], origins=item['origins'].copy(),
                as_of=obs['as_of'], frozen_list_sha256=obs['frozen_hash'], feature_sha256=labels[d].get('feature_sha256'),
                original057_sha256=m.ORIGINAL_057_SHA256, outcome_path=final['path'],
                **({'sd01_sha256':m.SD01_SHA256} if 'sd01' in ranks else {}),
                **({'mx04s_sha256':m.MX04S_SHA256} if mx04s else {}),
                rows=list(detail.values())))
        # The replay has its own file. Keep it out of the original comparison
        # receipts, and join the current final exits by code on every refresh.
        if d in replays:
            replay = replays[d]
            if (day['model_version'] != m.SD01_ID or replay['frozen_list_sha256'] != obs['frozen_hash']
                    or replay['feature_sha256'] != labels[d]['feature_sha256']):
                raise ValueError('MX04-S replay does not match exit evidence')
            ordered = rank_rows(replay['rows'], 'profit_rank')
            item['replay_path'] = MX04S_REPLAY_FILE
            item['origins']['mx04s'] = 'replay'
            item['groups']['mx04s'] = {str(n): measure([evaluated(r) for r in ordered[:n]]) for n in SIZES}
        item['origins'].setdefault('mx04s', 'unavailable')
        item['origins'].setdefault('sd01', 'unavailable')
        days.append(item)
    paired=paired_summary(days,('base','rank4','shadow','official'))
    return dict(schema='dc30.shadow-review.v2',version=shadow.VERSION,start=shadow.START,
                deployed_profit_release=dict(id=m.MX04S_ID,effective_from=m.MX04S_START,sha256=m.MX04S_SHA256),
                original057_start=m.ORIGINAL_057_START, original057_sha256=m.ORIGINAL_057_SHA256,
                as_of=idx['as_of'],budget_cny=BUDGET,days=days,paired=paired,
                paired_057=paired_summary(days,('original057','rank4')),
                paired_mx04s=paired_summary(days,('mx04s','sd01')),
                paired_sd01=paired_summary(days,('sd01','original057')), cumulative=cumulative_summary(days))


def refresh(data):
    save(Path(data)/'exit-study'/'shadow-comparison.json',build(data, save_detail=save))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path,default=Path('docs/data'))
    refresh(p.parse_args().data)
