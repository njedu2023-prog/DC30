"""Build one isolated, auditable DC30 risk ledger. Only a new same-night receipt can advance."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re

from cascade import forward_training as ft
from cascade.daily import prove
from cascade.schedule_guard import receipt
from cascade.source import BJ, REPO
from .core import date, digest, encode, evaluate, require, run_task
from .limits import download, limits
from .outcomes import outcomes
from .policy import SYSTEM, VERSION, SPECS, describe, label, tasks, vector

HEADER = dict(schema=1, system=SYSTEM, version=VERSION, policy=digest(SPECS))
ALLOWED = re.compile(r'(?:(?:days|limits|frozen)/[0-9]{8}|models/[0-9a-f]{64}|latest|state|audit)\.json')
PATH = Path('docs/data')
FACTS = ('filled', 'intraday', 'overnight', 'net_return', 'net_fen', 'sell_date',
         'buy_price', 'sell_price', 'sell_time', 'qty')


def load(root):
    audit = ft.read(root/'audit.json')
    require(all(audit.get(k) == v for k, v in HEADER.items()), 'wrong DC30 risk registry')
    files = audit['files']
    require({'state.json', 'latest.json'} <= set(files) and 'audit.json' not in files
            and set(files) | {'audit.json'} == {p.relative_to(root).as_posix()
                  for p in root.rglob('*.json')}, 'risk file set changed')
    old = {}
    for path, sha in files.items():
        require(ALLOWED.fullmatch(path), 'unexpected ledger file')
        raw = (root/path).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == sha, 'changed risk artifact '+path)
        old[path] = json.loads(raw)
    require(old['state.json']['asof'] == old['latest.json']['asof'] == audit['asof'],
            'inconsistent ledger dates')
    return old


def source(data, entry):
    d = date(entry['D'])
    b = ft.read(data/'days'/(d+'.json'))
    require(b['D'] == d and b['upstream_repository'] == REPO and b['simulation_only'] is True
            and b['forward'] is True and b['status'] in ('READY', 'EMPTY')
            and (b['status'] == 'READY') == bool(b['rows'])
            and b['pool_size'] == len(b['rows']) == entry['n']
            and d < date(b['T']) < date(b['U']) and re.fullmatch('[a-f0-9]{64}', b['source_pool_digest'])
            and all(re.fullmatch('[a-f0-9]{40}', b[k]) for k in ('upstream_sha', 'archive_sha')),
            'unverified first-board roster '+d)
    prove(b['rows'], d)
    frozen = dt.datetime.fromisoformat(b['frozen_at'])
    require(frozen.utcoffset() is not None and dt.datetime.fromisoformat(d+'T15:00:00+08:00')
            <= frozen < dt.datetime.fromisoformat(b['T']+'T09:15:00+08:00'), 'late D freeze')
    require(entry['feature_path'] == 'features/'+d+'.json', 'missing D evidence '+d)
    f = ft.read(data/'forward-training'/entry['feature_path'])
    features = {r['code']: r for r in f['rows']}
    require(f['schema'] == ft.FEATURE_SCHEMA and ft.digest(f) == entry['feature_sha256']
            and f['origin'] == entry['origin'] and f['origin'] in ('at_freeze', 'pinned_reconstruction')
            and (f['origin'] != 'at_freeze' or f['recorded_at'] == b['frozen_at'])
            and f['pool_sha256'] == b['source_pool_digest'] and f['frozen_list_sha256'] == ft.digest(b)
            and all(f[k] == b[k] for k in ('D','T','U','frozen_at','upstream_repository',
                                           'upstream_sha','archive_sha','model_version'))
            and len(features) == len(f['rows']) == entry['feature_rows'] == entry['n']
            and all(r['code'] in features and r['name'] == features[r['code']]['name'] and
                    features[r['code']]['prediction'] == {k:v for k,v in r.items() if k not in ('code','name')}
                    for r in b['rows']), 'D inputs or double-board ranks changed '+d)
    return b, features


def can_seal(board, origin, now):
    require(now.utcoffset() is not None, 'missing clock timezone')
    bj = now.astimezone(BJ)
    return (origin == 'at_freeze' and board['D'] == bj.strftime('%Y%m%d')
            and bj.time() >= dt.time(15) and dt.datetime.fromisoformat(board['frozen_at']) <= bj)


def collect(data, entry, asof, old, result, samples, fetch):
    board, features = source(data, entry)
    d, t, u = (board[k] for k in ('D', 'T', 'U'))
    path = 'days/'+d+'.json'
    before = old.get(path)
    identity = dict(d=d, t=t, u=u, model=board['model_version'], origin=entry['origin'],
                    board_sha256=ft.digest(board), features_sha256=entry['feature_sha256'])
    if before:
        require(all(before[k] == v for k,v in identity.items()), 'changed D evidence '+d)
    cap_path = 'limits/'+d+'.json'
    caps = limits(data, board, entry, asof, old.get(cap_path), fetch)
    if caps:
        result[cap_path] = caps
    facts = outcomes(data, board, entry, asof, upper=caps['upper'] if caps else {})
    rows = []
    prior = {r['code']:r for r in before['rows']} if before else {}
    for r in sorted(board['rows'], key=lambda q: q['profit_rank']):
        code, rank = r['code'], r['profit_rank']
        q = facts[code]
        x = vector(features[code], entry['n']) if entry['origin'] == 'at_freeze' else None
        tags, base = describe(x)
        if entry['origin'] != 'at_freeze':
            tags = ['事后重建，排除训练']
        proof = digest([identity, code, rank, r['promotion_rank'], x, base])
        prev = prior.get(code)
        if before:
            require(prev and proof == prev['proof'] and
                    all(prev[k] is None or prev[k] == q.get(k) for k in FACTS),
                    'changed confirmed outcome or D predictor '+d+' '+code)
        item = dict(code=code, name=r['name'], rank=rank, promotion=r['promotion_rank'],
                    tags=tags, proof=proof, status=q['status'], tasks={}, **{k:q.get(k) for k in FACTS})
        for key in tasks(board, rank):
            y, seen, fen = label(key, q)
            last = prev['tasks'][key] if prev else None
            known = seen
            if last and last['y'] is not None:
                require((last['y'], last['observed']) == (y, seen), 'changed confirmed risk label')
                known = last['known']
            elif y is not None and old:
                # Late evidence is usable only after this run, even when the source was backfilled.
                known = max(seen, asof)
            samples[key].append(dict(d=d,t=t,u=u,code=code,receipt=proof,x=x,base=base[key],
                                     y=y,known=known,net_fen=fen))
            item['tasks'][key] = dict(y=y, observed=seen, known=known, base=None, active=None, candidate=None)
        rows.append(item)
    result[path] = dict(**HEADER, **identity, rows=rows, frozen=False)
    return board


def attach(day, freeze):
    require(day['d'] == freeze['d'] and freeze['board_sha256'] == day['board_sha256']
            and all(freeze[k] == v for k,v in HEADER.items()), 'foreign risk freeze')
    by_code = {r['code']: r for r in day['rows']}
    for key, calls in freeze['tasks'].items():
        for call in calls:
            task = by_code[call['code']]['tasks'][key]
            task['base'] = call['baseline']
            for name in ('active', 'candidate'):
                mid = freeze['models'][key][name]
                task[name] = call['scores'].get(mid)
    day['frozen'] = True
    day['frozen_at'] = freeze['frozen_at']


def reference(rows, spec, sealed_dates=None):
    """Frozen comparisons vs an empty alert, or a separate, fixed historical diagnostic."""
    cohort = [dict(d=r['d'], code=r['code'], alert=r['base'], base=False,
                   y=r['y'], net_fen=r['net_fen']) for r in rows
              if r['base'] is not None and r['y'] is not None
              and (r['known'] <= '20261231' if sealed_dates is None else r['d'] in sealed_dates)]
    report = evaluate(cohort, spec)
    # No admission test on this diagnostic and no base alert attributed to a historical D.
    return {k: report.get(k) for k in ('rows', 'days', 'alerts', 'hits', 'precision', 'recall',
        'precision_low', 'precision_high', 'missed', 'false_alarms', 'prevalence', 'skip_fen')}


def build(data, old, now, *, advance=False, fetch=None):
    idx = ft.read(data/'forward-training/index.json')
    d = date(idx['as_of'])
    entries = idx['days']
    dates = [date(v['D']) for v in entries]
    require(idx['schema'] == ft.INDEX_SCHEMA and dates == sorted(set(dates)) and dates and dates[-1] == d
            and d <= now.astimezone(BJ).strftime('%Y%m%d'), 'invalid risk observation window')
    previous = old.get('state.json', {})
    if old:
        require(previous['asof'] <= d and previous['dates'] == dates[:len(previous['dates'])]
                and previous['specs'] == SPECS and previous['registry'].keys() == SPECS.keys(),
                'stale or incompatible risk data')
    require(not advance or old, 'initialize without sealing any forecasts')
    result = {}
    samples = {k:[] for k in SPECS}
    boards = [collect(data, e, d, old, result, samples, fetch) for e in entries]
    for a, b in zip(boards, boards[1:]):
        require((a['T'], a['U']) == (b['D'], b['T']), 'nonconsecutive exchange sessions')
    require(boards[-1] == ft.read(data/'latest.json'), 'stale latest DC30 board')
    history = [old[p] for p in sorted(old) if p.startswith('frozen/')]
    models = {Path(k).stem:v for k,v in old.items() if k.startswith('models/')}
    require(all(digest(m) == mid and m['system'] == SYSTEM and m['recipe'] == digest(SPECS[m['task']])
                for mid,m in models.items()), 'foreign research model')
    sealed = 'frozen/'+d+'.json'
    sign = advance and sealed not in old and can_seal(boards[-1], entries[-1]['origin'], now)
    if sign:
        ok, reason = receipt(data, d)
        require(ok, 'missing official DC30 receipt '+reason)
    registry, reports = {}, {}
    today = dict(**HEADER, d=d, board_sha256=ft.digest(boards[-1]), tasks={}, models={},
                 frozen_at=now.astimezone(BJ).isoformat(timespec='seconds'))
    for k, spec in SPECS.items():
        state, report, calls = run_task(SYSTEM, k, spec, samples[k], d,
            previous.get('registry', {}).get(k), history, models, sign)
        registry[k] = state
        excluded = 0 if k == 'R1' else sum(r['filled'] is False and k in r['tasks']
            for p,a in result.items() if p.startswith('days/') for r in a['rows'])
        report.update(title=spec['title'], definition=spec['definition'], excluded=excluded,
                      pending=report['pending']-excluded,
                      historical=reference(samples[k], spec),
                      comparison=reference(samples[k], spec, {h['d'] for h in history}))
        reports[k] = report
        today['tasks'][k] = calls
        today['models'][k] = dict(active=state['active'], candidate=state['challenger'])
    if sign:
        history.append(today)
    for h in history:
        path = h['d']+'.json'
        result['frozen/'+path] = h
        attach(result['days/'+path], h)
    for mid, model in models.items():
        result['models/'+mid+'.json'] = model
    summary = []
    for day in reversed(dates):
        page = result['days/'+day+'.json']
        summary.append(dict(d=day,n=len(page['rows']),frozen=page['frozen'],sha256=digest(page)))
    result['latest.json'] = dict(**HEADER, asof=d, days=summary, tasks=reports,
        latest_frozen=history[-1]['d'] if history else None, simulation_only=True,
        upstream=REPO, actual_execution_claimed=False)
    result['state.json'] = dict(**HEADER, asof=d, dates=dates, specs=SPECS, registry=registry)
    require(set(old) <= set(result), 'risk artifact removed')
    result['audit.json'] = dict(**HEADER, asof=d, files={p:digest(v) for p,v in result.items()})
    return result


def write(root, files):
    for name, value in files.items():
        require(ALLOWED.fullmatch(name), 'unexpected risk output')
        target = root/name
        raw = encode(value)
        if target.exists() and target.read_bytes() == raw:
            continue
        require(not target.exists() or not name.startswith(('frozen/', 'limits/', 'models/')),
                'attempted immutable ledger rewrite')
        target.parent.mkdir(exist_ok=True, parents=True)
        temp = target.with_suffix('.tmp')
        temp.write_bytes(raw)
        temp.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--initialize', action='store_true')
    mode.add_argument('--refresh', action='store_true')
    mode.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    root = PATH/'risk'
    require(not args.initialize or not root.exists(), 'refusing to reset existing risk book')
    old = {} if args.initialize else load(root)
    result = build(PATH, old, dt.datetime.now(BJ), advance=args.refresh,
                   fetch=None if args.verify else download)
    if args.verify:
        require(result.pop('audit.json') == ft.read(root/'audit.json') and result == old,
                'risk data stale or not reproducible')
    else:
        write(root, result)
        load(root)
    latest = result['latest.json']
    print(SYSTEM, VERSION, latest['asof'], 'signed', latest['latest_frozen'],
          'ready', {k:v['ready'] for k,v in latest['tasks'].items()})


if __name__ == '__main__':
    main()
