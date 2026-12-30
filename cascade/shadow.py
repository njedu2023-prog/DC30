"""Prospective DC30 comparison. No I/O outside the supplied DC30 output and pinned readers."""
import datetime as dt
from pathlib import Path

from . import forward_training as ft, model as m, source as s
from .research_windows import FIELDS, SCHEMA as WINDOW_SCHEMA
from scripts.dclose_technicals import compute_dclose

START = '20261211'
VERSION = 'single-source-ridge-windows-v1'


def calculate(day, feature, main, archive, model):
    d = day['D']
    official = day['model_version']
    expected_hash = {
        m.MX04S_ID: m.MX04S_SHA256, m.SD01_ID: m.SD01_SHA256, m.ORIGINAL_057_ID: m.ORIGINAL_057_SHA256,
    }.get(official, model['_artifact_sha256'])
    if not (day['forward'] and day['status'] in ('READY', 'EMPTY')
            and feature['origin'] == 'at_freeze' and feature['frozen_list_sha256'] == ft.digest(day)
            and feature['model_sha256'] == expected_hash
            and (official not in (m.MX04S_ID, m.SD01_ID, m.ORIGINAL_057_ID)
                 or (feature.get('model_version') == official and feature.get('base_model_sha256') == model['_artifact_sha256']))
            and (official not in (m.MX04S_ID, m.SD01_ID) or feature.get('original057_sha256') == m.ORIGINAL_057_SHA256)
            and (official != m.MX04S_ID or (day.get('model_sha256') == m.MX04S_SHA256
                 and feature.get('sd01_sha256') == day.get('sd01_sha256') == m.SD01_SHA256
                 and feature.get('mx04s_history') == day['mx04s_history']))
            and feature['upstream_repository'] == s.REPO and feature['upstream_sha'] == main.head
            and feature['archive_sha'] == day['archive_sha']):
        raise ValueError('unmatched frozen inputs')
    codes = {r['code'] for r in day['rows']}
    if len(codes) != len(feature['rows']) or codes != {r['code'] for r in feature['rows']}:
        raise ValueError('unmatched shadow universe')
    key = f'{s.PREFIX}/window_calendar/{d}.json'
    cal = archive.record('window_calendar', d)
    if not cal or (cal.get('schema'),cal.get('D'),cal.get('provider'),cal.get('exchange')) != (
            'dc30.window-calendar.v1', d, 'trade_cal', 'SSE'):
        raise ValueError('no verified historical exchange calendar')
    dates = [m.date(x) for x in cal['sessions']]
    if not dates or dates != sorted(set(dates)) or dates[-1] != d or len(dates)>120:
        raise ValueError('invalid exchange sessions')
    hist = {c: [] for c in codes}
    blobs = {}
    for session in dates:
        k = s.rawkey(session, 'daily')
        blobs[session] = main.index.get(k)
        if blobs[session] and codes:
            for c,r in s.daily(main.read(k), session, codes).items():
                ref,_ = s.p.reference(r)
                hist[c].append(dict(r, pre_close=ref))
    candidates, audit = [], {}
    for r in feature['rows']:
        c = r['code']
        tech = compute_dclose(hist[c], d, ts_code=c, sessions=dates)
        x = r['inputs'].copy()
        for field in FIELDS:
            if x[field] is None:
                x[field] = tech[field]
        candidates.append(dict(ts_code=c, date=d, name=r['name'], f=x))
        audit[c] = dict(inputs=x, window_inputs={k:tech[k] for k in FIELDS}, price_bars=tech['price_bars'], last_gap=tech['calendar_break_after'])
    # Single-source historical Ridge/HGB bundle only. Never apply the offline rank-4 residual.
    ranks = m._base_score(model, candidates, d)
    originals = {r['code']:r for r in day['rows']}
    rows = []
    for r in ranks:
        c=r['code']; o=originals[c]
        rows.append(dict(code=c,name=r['name'],base_rank=o['base_profit_rank'],base_score=o['base_profit_score'],
                         official_rank=o['profit_rank'],official_score=o['profit_score'],
                         shadow_rank=r['profit_rank'],shadow_score=r['profit_score'],**audit[c]))
    snapshot = dict(schema='dc30.shadow-freeze.v1',D=d,T=day['T'],U=day['U'],version=VERSION,
                official_version=day['model_version'],base_version=model['model_id'],model_sha256=model['_artifact_sha256'],
                source=s.REPO,source_sha=main.head,calendar_sha=archive.head,calendar_blob=archive.index[key],
                daily_blobs=blobs,frozen_list_sha256=ft.digest(day),feature_sha256=ft.digest(feature),
                original_coverage={k:sum(r['inputs'][k] is not None for r in feature['rows']) for k in FIELDS},
                coverage={k:sum(r['inputs'][k] is not None for r in rows) for k in FIELDS},rows=rows)
    if official in (m.MX04S_ID, m.SD01_ID, m.ORIGINAL_057_ID):
        snapshot['official_model_sha256'] = feature['model_sha256']
    if official == m.MX04S_ID:
        snapshot['sd01_sha256'] = feature['sd01_sha256']
    return snapshot


def freeze(day, feature, main, archive, model, root, save, clock):
    if day['D']<START: return
    if archive.head != day['archive_sha']: raise ValueError('shadow calendar archive mismatch')
    path=Path(root)/'shadow-ranks'/(day['D']+'.json')
    if path.exists():
        old=ft.read(path)
        if old['frozen_list_sha256']!=ft.digest(day) or old['feature_sha256']!=ft.digest(feature):
            raise ValueError('immutable shadow identity mismatch')
        return old
    record=calculate(day,feature,main,archive,model)
    now=clock()
    cut=dt.datetime.strptime(day['T']+'0915','%Y%m%d%H%M').replace(tzinfo=s.BJ)
    if now.utcoffset() is None or not dt.datetime.fromisoformat(day['frozen_at'])<=now<cut:
        raise ValueError('outside prospective freeze window')
    record.update(frozen_at=now.isoformat(timespec='seconds'),origin='prospective')
    ft.immutable(path,record,save)
    return record


def save_windows(record, root, save):
    rows={r['code']:r['window_inputs'] for r in record['rows']}
    obj=dict(schema=WINDOW_SCHEMA,D=record['D'],upstream_repository=s.REPO,upstream_sha=record['source_sha'],
             feature_sha256=record['feature_sha256'],origin='daily_capture',observed_at=record['frozen_at'],
             calendar_sha=record['calendar_sha'],calendar_blob=record['calendar_blob'],daily_blobs=record['daily_blobs'],
             rows=rows,coverage={k:sum(v[k] is not None for v in rows.values()) for k in FIELDS})
    ft.immutable(Path(root)/'forward-training'/'windows'/(record['D']+'.json'),obj,save)
