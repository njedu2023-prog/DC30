"""Join frozen D rankings to U outcomes by date and code. Read-only model inspection."""
import hashlib
import json
import math
from itertools import groupby
from pathlib import Path

from .forward_training import digest
from . import mx04s_replay
from .model_metrics import ModelMetrics
from .exits import SCHEMA as EXIT_SCHEMA, scheduled_clock
from src.dc30.exit_policy import CURRENT_EXIT_CLOCK
from .ledger import CODE, date8
from .model import (SOURCE, R4_SHA256, ORIGINAL_057_ID, ORIGINAL_057_SHA256, ORIGINAL_057_START,
                    MX04S_ID, MX04S_START, mx04s_release, SD01_ID, SD01_START, sd01_release,
                    original_057_release, rank4_release)

SCHEMA = 'dc30.profit-research.v1'
MONTH_SCHEMA = 'dc30.profit-research.month.v1'
OUTCOME = {'SETTLED', 'PENDING', 'NO_FILL', 'ENTRY_UNKNOWN', 'EXIT_UNKNOWN', 'DEFERRED', 'CALENDAR_PENDING'}
RANK_COLS = ('code', 'name', 'profit_rank', 'promotion_rank', 'profit_score', 'promotion_probability')
MX04S_COLS = ('mx04s_role', 'mx04s_c_rank', 'mx04s_score_source', 'sd01_profit_rank', 'sd01_profit_score')
EXIT_COLS = ('status', 'net_return', 'reason', 'buy_price', 'sell_price', 'sell_time', 'bar_end', 'sell_date')


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def model_card(model, signal_date=None, frozen_version=None):
    h, ridge, tr = model['hgb'], model['ridge'], model['training']
    fold = next(f for f in tr['promotion_folds'] if f['asof'] == model['effective_from'])
    r4 = rank4_release(model)
    previous = dict(id=r4['version'], effective_from=r4['effective_from'],
                    inputs=r4['fit']['features'][:8], weight=r4['mix'], training_rows=r4['fit']['n'],
                    training_end=r4['fit']['learned_through'], training_origin=r4['training_origin'],
                    sha256=R4_SHA256)
    frozen = original_057_release(model)
    conditional = dict(id=ORIGINAL_057_ID, name=frozen['name'], effective_from=ORIGINAL_057_START,
                       artifact_path='cascade/artifacts/original-057.json', sha256=ORIGINAL_057_SHA256,
                       training_rows=frozen['train_closed'], training_days=frozen['train_signal_days'],
                       training_end=frozen['training_last_possible_label'], fit_exit_clock=frozen['clock'],
                       target='filled_net_return')
    deployed = mx04s_release()
    sd01 = sd01_release()
    use_mx04s = frozen_version == MX04S_ID if frozen_version else bool(signal_date and signal_date >= MX04S_START)
    use_sd01 = frozen_version == SD01_ID if frozen_version else bool(signal_date and signal_date >= SD01_START)
    use_057 = frozen_version == ORIGINAL_057_ID if frozen_version else bool(signal_date and signal_date >= ORIGINAL_057_START)
    version = previous['id'] if signal_date and signal_date >= previous['effective_from'] else model['model_id']
    card = dict(deployed_profit_release=deployed, mx04s_release=deployed, sd01_release=sd01,
                official_profit_release=conditional if use_057 else previous, original_057_release=conditional,
                rank4_release=previous, base_id=model['model_id'], base_effective_from=model['effective_from'],
                base_artifact_sha256=model['_artifact_sha256'], id=version, features=list(ridge['features']),
                promotion_features=list(model['features']), training_end=tr['ridge_max_label'],
                profit_training_rows=tr['ridge_labels'], verified_sells=tr['ridge_closed'],
                verified_no_fills=tr['ridge_cash'], profit_training_days=tr['ridge_dates'],
                effective_from=model['effective_from'], exit_clock=model['exit_clock'],
                scheduled_exit_clock=CURRENT_EXIT_CLOCK, round_trip_cost=model['round_trip_cost'],
                promotion_fit_rows=fold['train_n'], promotion_calibration_rows=fold['calibration_n'],
                promotion_trees=len(h['trees']), ridge_alpha=ridge['alpha'], source_repo=model['source']['repo'],
                source_sha=model['source']['commit'], artifact_sha256=model['_artifact_sha256'])
    if use_mx04s or use_sd01:
        # Both releases have their own mixed-history provenance. SD01 has three label counts.
        active = deployed if use_mx04s else sd01
        card.update(id=active['id'], official_profit_release=active, features=[],
                    effective_from=active['effective_from'], training_end=active['training_last_possible_label'],
                    profit_training_rows=active['training_rows'] if use_mx04s else None,
                    profit_training_days=active['training_days'], verified_sells=None, verified_no_fills=None,
                    exit_clock=active['clock'], ridge_alpha=None, source_repo=None, source_sha=None,
                    artifact_sha256=active['sha256'])
    elif use_057:
        card.update(id=conditional['id'], features=list(frozen['ridge']['features']),
                    effective_from=conditional['effective_from'], training_end=conditional['training_end'],
                    profit_training_rows=conditional['training_rows'], profit_training_days=conditional['training_days'],
                    verified_sells=conditional['training_rows'], verified_no_fills=0,
                    exit_clock=conditional['fit_exit_clock'], ridge_alpha=frozen['ridge']['alpha'],
                    source_repo=frozen['source']['repo'], source_sha=frozen['source']['commit'],
                    artifact_sha256=conditional['sha256'])
    return card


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
    mx04s = day['model_version'] == MX04S_ID
    if mx04s:
        release = mx04s_release()
        check(day.get('model_sha256') == release['sha256'] and day.get('sd01_sha256') == release['sd01_sha256'],
              'MX04-S frozen model mismatch')
    extra_ranks = ('sd01_profit_rank','mx04s_c_rank') if mx04s else ()
    for k in ('profit_rank','promotion_rank',*extra_ranks):
        check(all(type(r.get(k)) is int for r in roster) and sorted(r[k] for r in roster) == list(range(1,n+1)), 'broken ranks')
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
        merged = {**{k:r[k] for k in RANK_COLS}, **{k:ex.get(k) for k in EXIT_COLS}}
        if mx04s:
            rank = r['profit_rank']
            role = release['roles'][rank-1] if n >= 3 and rank <= 3 else None
            check('mx04s_role' in r and r['mx04s_role'] == role and r.get('mx04s_score_source') in ('MX02-C','SD01'),
                  'MX04-S role or score source mismatch')
            merged.update({k:r[k] for k in MX04S_COLS})
        if mx04s or day['model_version'] == SD01_ID:
            legs = ('sd01_t', 'sd01_night', 'sd01_morning')
            check(all(number(r.get(k)) for k in legs), 'missing SD01 component')
            sd01_score = r['sd01_profit_score'] if mx04s else r['profit_score']
            check(number(sd01_score) and math.isclose(sum(r[k] for k in legs) - 0.0045, sd01_score, abs_tol=1e-12),
                  'SD01 score does not match frozen components')
            merged.update({k:r[k] for k in (*legs, 'sd01_minute_available')})
        out['rows'].append(merged)
    return out


def apply_final_exits(merged, day, evidence, study, directory, as_of):
    """A verified later exit supersedes only the maturity-day deferral on the research view."""
    deferred = [r for r in merged['rows'] if r['status'] == 'DEFERRED']
    if not deferred or not study or not day['forward']:
        return
    rev = next((r for r in reversed(study['revisions']) if r['as_of'] <= as_of), None)
    if rev is None:
        return
    expected = day['D']+'-'+rev['sha256'][:20]+'.json'
    check(rev['path'] == expected and len(rev['sha256']) == 64 and
          all(c in '0123456789abcdef' for c in rev['sha256']), 'invalid final exit study path')
    doc = json.loads((directory/expected).read_bytes())
    check(digest(doc) == rev['sha256'] and doc['as_of'] == rev['as_of'] and
          doc['observed_at'] == rev['observed_at'] and doc['schema'] == 'dc30.profit-exit-study.v1' and
          doc['upstream'] == SOURCE and doc['simulation_only'] is True and doc['frozen_hash'] == digest(day) and
          (doc['D'],doc['T'],doc['U'],doc['model']) == (day['D'],day['T'],day['U'],day['model_version']),
          'final exit study identity mismatch')
    if doc['maturity_report_sha256'] != digest(evidence):
        # Daily may update the maturity evidence before the separate exit study catches up.
        return
    check(doc['round_trip_cost'] == evidence['round_trip_cost'] and
          doc.get('exit_clock', study['exit_clock']) == merged['exit_clock'], 'final exit contract mismatch')
    post = {r['code']:r for r in doc['rows']}
    check(set(post) == {r['code'] for r in merged['rows']} and len(post) == len(doc['rows']),
          'incomplete final exit universe')
    merged.update(final_exit_path='exit-study/'+expected, final_exit_as_of=doc['as_of'])
    for row in deferred:
        r = post[row['code']]
        status = r['final_status']
        check(r['maturity_status'] == row['status'] and r['maturity_net'] is None and
              status in ('DEFERRED','SETTLED','EXIT_UNKNOWN'), 'invalid deferred outcome transition')
        row.update(maturity_status=row['status'], maturity_net_return=row['net_return'], maturity_reason=row['reason'])
        if status == 'SETTLED':
            sell = r['exit_date']
            check(number(r['filled_net']) and number(r['exit_price']) and r['exit_price'] > 0 and
                  r['seat_net'] == r['filled_net'] and r['entry_price'] == row['buy_price'] and
                  isinstance(sell,str) and day['U'] < sell <= doc['as_of'] and r['exit_time'] and
                  r.get('roll_evidence',{}).get(sell), 'missing verified later exit')
            row.update(status=status, net_return=r['filled_net'], sell_price=r['exit_price'],
                       sell_date=sell, sell_time=r['exit_time'], reason=r['reason'], bar_end=None)
        else:
            check(r['filled_net'] is None and r['seat_net'] is None, 'unknown final return must be empty')
            row.update(status=status, reason=r['reason'])


def refresh_research(days, model, as_of, out, *, save, promotion=None):
    """Keep the latest month inline. Older months are separate immutable-sized files."""
    date8(as_of)
    out = Path(out)
    days = sorted(days, key=lambda d:d['D'])
    check(len({d['D'] for d in days}) == len(days), 'duplicate ranking day')
    latest_month = days[-1]['D'][:6] if days else None
    latest = next((d for d in reversed(days) if d['status'] != 'DATA_PENDING'), {})
    index = dict(schema=SCHEMA, as_of=as_of, simulation_only=True,
                 model=model_card(model, latest.get('D'), latest.get('model_version')), days=[], archives=[])
    # Ranks only. The page joins them to the latest settled results by D and code.
    # Never pass a replay through the formal coverage, model metrics or ledger.
    replay = out / mx04s_replay.FILE
    if replay.is_file():
        index['mx04s_replay'] = dict(path=replay.name, sha256=mx04s_replay.FILE_SHA256)
    study_dir = out/'exit-study'
    study_idx = study_dir/'index.json'
    studies = {d['D']:d for d in json.loads(study_idx.read_bytes())['days']} if study_idx.is_file() else {}
    index['final_coverage'] = {}
    metrics = ModelMetrics(promotion) if promotion is not None else None
    for month, group in groupby(days, lambda d:d['D'][:6]):
        chunk=[]
        for d in group:
            f=out/'exits'/(d['D']+'.json')
            e=json.loads(f.read_bytes()) if d['status']!='DATA_PENDING' else None
            merged = merge_day(d,e,as_of)
            apply_final_exits(merged,d,e,studies.get(d['D']),study_dir,as_of)
            chunk.append(merged)
            if d['forward'] and d['status'] in ('READY','EMPTY'):
                states = [r['status'] for r in merged['rows']]
                settled, cash = states.count('SETTLED'), states.count('NO_FILL')
                index['final_coverage'][d['D']] = dict(n=len(states),settled=settled,no_fill=cash,
                                                       unknown_profit=len(states)-settled-cash)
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
