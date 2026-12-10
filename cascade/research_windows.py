"""Supplementary training features from the exact upstream checkout pinned on D.
Never modify the features or scores actually used by the official model.
"""
import argparse
from datetime import datetime
from pathlib import Path

from . import source as s, forward_training as ft
from scripts.dclose_technicals import compute_dclose

FIELDS = ('vol_ratio20','amount_ratio20','bias20','bias30','bias60',
          'macd_dif_pct','macd_dea_pct','macd_hist_pct')
SCHEMA = 'dc30.research-windows.v1'


def capture(feature, source, root, save, *, reconstructed, clock=None):
    d=feature['D']; ref=feature['upstream_sha']
    if source.head!=ref or feature['upstream_repository']!=s.REPO:
        raise ValueError('research windows require the original D upstream checkout')
    codes={r['code'] for r in feature['rows']}
    if not codes:return
    path=Path(root)/'windows'/(d+'.json')
    identity=ft.digest(feature)
    if path.exists():
        old=ft.read(path)
        if old['upstream_sha']!=ref or old['feature_sha256']!=identity:raise ValueError('window identity changed')
        return old
    # Match the frozen, consecutive D calendar prefix. Missing files/stock bars
    # break the window. Never bridge an unverified exchange holiday or suspension.
    days=sorted([*feature['context']['history_pins'],d])
    if days[-1]!=d or len(set(days))!=len(days) or any(s.p._next([a,b],a,False)!=b for a,b in zip(days,days[1:])):
        raise ValueError('unverified window calendar')
    hist={c:[] for c in codes}; blobs={}
    for day in days:
        key=s.rawkey(day,'daily');blobs[day]=source.index.get(key)
        for c,r in s.daily(source.read(key) or b'',day,codes).items():
            ref_close,_=s.p.reference(r)
            hist[c].append(dict(r,pre_close=ref_close))
    rows={}
    for c in sorted(codes):
        tech=compute_dclose(hist[c],d,ts_code=c,sessions=days)
        rows[c]={k:tech[k] for k in FIELDS}
    stamp=(clock or (lambda:datetime.now(s.BJ)))()
    if stamp.utcoffset() is None or stamp<datetime.fromisoformat(feature['recorded_at']):raise ValueError('invalid window observation time')
    receipt=dict(schema=SCHEMA,D=d,upstream_repository=s.REPO,upstream_sha=source.head,feature_sha256=identity,
        origin='reconstructed_after_freeze' if reconstructed else 'daily_capture',
        observed_at=stamp.isoformat(timespec='seconds'),daily_blobs=blobs,rows=rows,
        coverage={k:sum(row[k] is not None for row in rows.values()) for k in FIELDS})
    ft.immutable(path,receipt,save);return receipt


if __name__=='__main__':
    from .daily import save
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path,required=True)
    p.add_argument('--day',required=True);p.add_argument('--upstream',type=Path,required=True)
    a=p.parse_args();root=a.data/'forward-training'
    datetime.strptime(a.day,'%Y%m%d')
    capture(ft.read(root/'features'/(a.day+'.json')),
            s.Source(a.upstream),root,save,reconstructed=True)
