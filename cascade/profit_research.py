"""Join frozen D rankings to U outcomes by date and code. Read-only model inspection."""
import hashlib
import json
import math
from itertools import groupby
from pathlib import Path

from .model_metrics import ModelMetrics
from .exits import SCHEMA as EXIT_SCHEMA, scheduled_clock
from src.dc30.exit_policy import CURRENT_EXIT_CLOCK
from .ledger import CODE, date8
from .model import SOURCE, rank4_release, R4_SHA256

SCHEMA = 'dc30.profit-research.v1'
MONTH_SCHEMA = 'dc30.profit-research.month.v1'
OUTCOME = {'SETTLED', 'PENDING', 'NO_FILL', 'ENTRY_UNKNOWN', 'EXIT_UNKNOWN', 'DEFERRED', 'CALENDAR_PENDING'}
RANK_COLS = ('code', 'name', 'profit_rank', 'promotion_rank', 'profit_score', 'promotion_probability')
EXIT_COLS = ('status', 'net_return', 'reason', 'buy_price', 'sell_price', 'sell_time', 'bar_end')


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def model_card(model, signal_date=None):
    h, ridge, tr = model['hgb'], model['ridge'], model['training']
    fold = next(f for f in tr['promotion_folds'] if f['asof'] == model['effective_from'])
    r4 = rank4_release(model)
    return dict(official_profit_release=dict(id=r4['version'], effective_from=r4['effective_from'],
                    inputs=r4['fit']['features'][:8], weight=r4['mix'], training_rows=r4['fit']['n'],
                    training_end=r4['fit']['learned_through'], training_origin=r4['training_origin'],
                    sha256=R4_SHA256), base_id=model['model_id'],
                id=r4['version'] if signal_date and signal_date>=r4['effective_from'] else model['model_id'], features=list(ridge['features']), promotion_features=list(model['features']),
                training_end=tr['ridge_max_label'], profit_training_rows=tr['ridge_labels'],
                verified_sells=tr['ridge_closed'], verified_no_fills=tr['ridge_cash'],
                profit_training_days=tr['ridge_dates'], effective_from=model['effective_from'],
                exit_clock=model['exit_clock'], scheduled_exit_clock=CURRENT_EXIT_CLOCK, round_trip_cost=model['round_trip_cost'],
                promotion_fit_rows=fold['train_n'], promotion_calibration_rows=fold['calibration_n'],
                promotion_trees=len(h['trees']), ridge_alpha=ridge['alpha'], source_repo=model['source']['repo'],
                source_sha=model['source']['commit'],
                artifact_sha256=(Path(__file__).parent/'artifacts/frozen-model.sha256').read_text().strip())


def merge_day(day, evidence, as_of):
    d = day['D']
    date8(d)
    status, roster = day['status'], day['rows']
    check(status in {'READY', 'BACKTEST', 'EMPTY', 'DATA_PENDING'}, 'unknown ranking status')
    check(day['upstream_repository'] == SOURCE, 'unexpected ranking source')
    out = dict(D=d, T=day.get('T'), U=day.get('U'), status=status, forward=day['forward'],
               model_version=day['model_version'], exit_clock=scheduled_clock(day,day.get('U')), exit_as_of=None,
               ranking_source_sha=day['upstream_sha'], rows=[])
    if status == 'DATA_PENDING':
        check(not roster and evidence is None, 'pending day with contradictory data')
        return out
    check(status != 'EMPTY' or not roster, 'empty ranking with candidates')
    check(status != 'READY' or bool(roster), 'ready ranking missing candidates')
    check(evidence is not None and (evidence['schema'], evidence['D'], evidence['ranking_status']) ==
          (EXIT_SCHEMA, d, status), 'mismatched outcome source')
    check(evidence['upstream_repository'] == SOURCE and evidence.get('simulation_only') is True, 'unexpected outcome origin')
    date8(evidence['as_of'])
    check(evidence['as_of'] <= as_of, 'outcome data beyond research cutoff')
    # When date evidence disagrees, retain candidate rows only if the producer has
    # explicitly refused to settle them; never expose a return on a different day.
    conflict = any(out.get(k) and evidence.get(k) and out[k] != evidence[k] for k in ('T','U'))
    clock = scheduled_clock(day,evidence.get('U') or day.get('U'))
    conflict = conflict or bool(clock and evidence.get('exit_clock') and clock != evidence['exit_clock'])
    check(not conflict or all(x['status'] == 'CALENDAR_PENDING' for x in evidence['rows']), 'exit schedule mismatch')
    if not conflict:
        for k in ('T','U','exit_clock'):
            out[k] = evidence.get(k) or out[k]
    out.update(exit_as_of=evidence['as_of'], exit_source_sha=evidence['upstream_sha'], archive_sha=evidence['archive_sha'])
    outcomes = {r['code']:r for r in evidence['rows']}
    codes = {r['code'] for r in roster}
    n = len(roster)
    check(codes == set(outcomes) and len(evidence['rows']) == len(outcomes) == n, 'incomplete or duplicate stock set')
    for k in ('profit_rank','promotion_rank'):
        check(all(type(r[k]) is int for r in roster) and sorted(r[k] for r in roster) == list(range(1,n+1)), 'broken ranks')
    for r in sorted(roster, key=lambda x:x['profit_rank']):
        check(CODE.fullmatch(r['code']) and number(r['profit_score']) and number(r['promotion_probability'])
              and 0 <= r['promotion_probability'] <= 1, 'invalid stock or scoring data')
        ex = outcomes[r['code']]
        check(ex['status'] in OUTCOME and (number(ex['net_return']) if ex['status']=='SETTLED' else ex['net_return'] is None),
              'non-settled return or invalid settlement')
        if ex['status']=='SETTLED':
            check(ex['sell_date']==out['U'] and out['U'] <= evidence['as_of'] and ex.get('bar_end')
                  and number(ex['buy_price']) and number(ex['sell_price']) and min(ex['buy_price'],ex['sell_price'])>0,
                  'missing due-day settlement evidence')
        out['rows'].append({**{k:r[k] for k in RANK_COLS}, **{k:ex.get(k) for k in EXIT_COLS}})
    return out


def refresh_research(days, model, as_of, out, *, save, promotion=None):
    """Keep the latest month inline. Older months are separate immutable-sized files."""
    date8(as_of)
    out = Path(out)
    days = sorted(days, key=lambda d:d['D'])
    check(len({d['D'] for d in days}) == len(days), 'duplicate ranking day')
    latest_month = days[-1]['D'][:6] if days else None
    index = dict(schema=SCHEMA, as_of=as_of, simulation_only=True, model=model_card(model, days[-1]["D"] if days else None), days=[], archives=[])
    metrics = ModelMetrics(promotion) if promotion is not None else None
    for month, group in groupby(days, lambda d:d['D'][:6]):
        chunk=[]
        for d in group:
            f=out/'exits'/(d['D']+'.json')
            e=json.loads(f.read_bytes()) if d['status']!='DATA_PENDING' else None
            chunk.append(merge_day(d,e,as_of))
            if metrics is not None:
                metrics.add(chunk[-1])
        if month==latest_month:
            index['days']=chunk
        else:
            path='profit-research/'+month+'.json'
            value=dict(schema=MONTH_SCHEMA, month=month, days=chunk)
            save(out/path,value)
            index['archives'].append(dict(month=month,path=path,day_count=len(chunk),
                                          row_count=sum(len(d['rows']) for d in chunk),
                                          sha256=hashlib.sha256((out/path).read_bytes()).hexdigest()))
    save(out/'profit-research.json',index)
    if metrics is not None:
        fold = next(f for f in model['training']['promotion_folds'] if f['asof'] == model['effective_from'])
        save(out/'model-profile.json', dict(schema='dc30.model-profile.v1', as_of=as_of, model=index['model'],
                                          promotion_fit=fold, evidence=metrics.rows()))
