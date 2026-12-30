"""One-off MX04-S replay of frozen SD01 days. Never writes official ranks or outcomes.

Run python -m cascade.mx04s_replay with inference dependencies to reproduce
the pinned companion file. Regular outcome refreshes only read this file.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path

from . import forward_training as ft, model as m, mx04s, source

SCHEMA = 'dc30.mx04s-replay.v1'
FILE = 'mx04s-replay.json'
FILE_SHA256 = 'b635e1bd30eef779768042a986cdca6601bf5651ec3a059c4dc82960ab85c56a'
DATA = Path(__file__).resolve().parents[1] / 'docs/data'


def _inputs(data):
    """Use membership and D-close features only. No price labels or exit files."""
    training = data / 'forward-training'
    index = ft.read(training / 'index.json')
    entries = [v for v in index['days'] if m.SD01_START <= v['D'] < m.MX04S_START]
    expected = sorted(p.stem for p in (data / 'days').glob('????????.json')
                      if m.SD01_START <= p.stem < m.MX04S_START)
    if (index['schema'] != ft.INDEX_SCHEMA or [e['D'] for e in entries] != expected
            or not expected or expected[0] != m.SD01_START):
        raise ValueError('MX04-S replay incomplete SD01 dates')
    next_d = m.SD01_START
    for entry in entries:
        d = entry['D']
        day = ft.read(data / 'days' / (d+'.json'))
        path = 'features/'+d+'.json'
        feature = ft.read(training / path)
        t, u = day['T'], day['U']
        n = day['pool_size']
        stamp = datetime.fromisoformat(day['frozen_at'])
        if (d != next_d or day['D'] != d or not d < t < u
                or stamp.utcoffset() is None
                or not d+'1500' <= stamp.astimezone(source.BJ).strftime('%Y%m%d%H%M') < t+'0915'
                or day['status'] != 'READY' or day['forward'] is not True
                or day['model_version'] != m.SD01_ID or day['model_sha256'] != m.SD01_SHA256
                or day['upstream_repository'] != m.SOURCE or day['exit_clock'] != '10:19'):
            raise ValueError('MX04-S replay invalid SD01 freeze '+d)
        if (entry['feature_path'] != path or feature['schema'] != ft.FEATURE_SCHEMA
                or entry['origin'] != 'at_freeze' or feature['origin'] != 'at_freeze'
                or feature['recorded_at'] != day['frozen_at']
                or any(feature[k] != day[k] for k in ('D','T','U','frozen_at','model_version',
                       'model_sha256','upstream_repository','upstream_sha','archive_sha'))
                or feature['pool_sha256'] != day['source_pool_digest']
                or feature['frozen_list_sha256'] != ft.digest(day)
                or ft.digest(feature) != entry['feature_sha256']):
            raise ValueError('MX04-S replay feature provenance mismatch '+d)
        official = {r['code']: r for r in day['rows']}
        inputs = feature['rows']
        if (not n or not len(official) == len(day['rows']) == entry['n'] == entry['feature_rows'] == n
                or sorted(r['code'] for r in inputs) != sorted(official)
                or any(sorted(r[k] for r in day['rows']) != list(range(1,n+1))
                       for k in ('promotion_rank','profit_rank'))
                or any(dict(r['prediction'], code=r['code'], name=r['name']) != official[r['code']]
                       for r in inputs)):
            raise ValueError('MX04-S replay frozen roster mismatch '+d)
        codes, trail = ft.recent_pools(data, d, t)
        identity = dict(D=d, T=t, U=u, ranking_source_sha=day['upstream_sha'],
                        frozen_list_sha256=feature['frozen_list_sha256'],
                        feature_sha256=entry['feature_sha256'], mx04s_history=trail)
        yield identity, inputs, codes, official
        next_d = t
    if next_d != m.MX04S_START:
        raise ValueError('MX04-S replay truncated SD01 history')


def _metadata():
    release = m.mx04s_release()
    return dict(schema=SCHEMA, origin='replay', simulation_only=True,
                mx04s_sha256=release['sha256'], sd01_sha256=release['sd01_sha256'])


def _validate(rows, official):
    ranks = list(range(1, len(official)+1))
    if (sorted(r['code'] for r in rows) != sorted(official)
            or [r['profit_rank'] for r in rows] != ranks
            or sorted(r['mx04s_c_rank'] for r in rows) != ranks):
        raise ValueError('MX04-S replay incomplete ranks')
    for row in rows:
        frozen = official[row['code']]
        if (row['sd01_profit_rank'] != frozen['profit_rank']
                or abs(row['sd01_profit_score'] - frozen['profit_score']) > 1e-12):
            raise ValueError('MX04-S replay SD01 mismatch')


def build(data):
    result = dict(_metadata(), days=[])
    for identity, inputs, codes, official in _inputs(Path(data)):
        scores = mx04s.score(identity['D'], inputs, codes)
        rows = [dict(code=code, **row) for code, row in scores.items()]
        rows.sort(key=lambda r: r['profit_rank'])
        _validate(rows, official)
        result['days'].append(dict(identity, rows=rows))
    return result


def load_replays(data):
    """Read-only, no numeric dependencies. Fail closed on stale or altered inputs."""
    data = Path(data)
    path = data / FILE
    if not path.exists():
        return {}
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FILE_SHA256:
        raise ValueError('MX04-S replay file digest mismatch')
    replay = json.loads(raw)
    days = replay.pop('days')
    if replay != _metadata():
        raise ValueError('MX04-S replay release mismatch')
    result = {}
    for item, (identity, _, _, official) in zip(days, _inputs(data), strict=True):
        if any(item.get(k) != v for k,v in identity.items()):
            raise ValueError('MX04-S replay source mismatch')
        _validate(item['rows'], official)
        result[item['D']] = item
    return result


def check_reproduction(generated, published):
    if [day['D'] for day in generated['days']] != list(published):
        raise ValueError('MX04-S replay dates changed')
    # Allow roundoff differences in linear algebra on another CPU. The
    # published inference bytes and all ranks must always remain unchanged.
    for current in generated['days']:
        original = published[current['D']]
        if dict(current, rows=[]) != dict(original, rows=[]):
            raise ValueError('MX04-S replay provenance changed')
        for row, frozen in zip(current['rows'], original['rows'], strict=True):
            score = frozen['profit_score']
            if not abs(row['profit_score'] - score) <= 1e-12:
                raise ValueError('MX04-S replay score changed')
            if dict(row, profit_score=score) != frozen:
                raise ValueError('MX04-S replay ranking changed')


if __name__ == '__main__':
    from .daily import save
    generated = build(DATA)
    if not (DATA / FILE).exists():
        raw = (json.dumps(generated, ensure_ascii=False, allow_nan=False,
                          sort_keys=True, separators=(',', ':')) + '\n').encode()
        if hashlib.sha256(raw).hexdigest() != FILE_SHA256:
            raise ValueError('MX04-S replay differs from the published artifact')
        save(DATA / FILE, generated)
    check_reproduction(generated, load_replays(DATA))
