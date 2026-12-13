"""SD01 release checks. All made-up data remain in process or a temporary directory."""
import base64
import datetime as dt
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from cascade import daily, model, schedule_guard, source
from cascade import sd01_features as features

D, T, U = '20261214', '20261215', '20261216'


class Market:
    head = 'a' * 40
    index = {}

    def read(self, key):
        return None


class Archive:
    head = 'b' * 40
    index = {f'{source.PREFIX}/{k}/{D}.json': 'c'*40 for k in ('calendar','window_calendar')}

    def record(self, kind, d):
        if kind == 'window_calendar':
            return dict(schema='dc30.window-calendar.v1',D=D,provider='trade_cal',exchange='SSE',sessions=[D])
        if kind == 'calendar':
            return dict(D=D,T=T,U=U,exchange='SSE',provider='trade_cal',
                        days=[dict(cal_date=x,is_open=1) for x in (D,T,U)])

    def read(self, key):
        return b'{}'


class Quotes:
    sessions = []

    def __init__(self, *args):
        pass

    def schedule(self, d):
        return T, U


def candidates(n):
    return [dict(date=D, ts_code=f'600{i:03d}.SH', name='test', context={},
                 f={key: (i+j)/100 for j, key in enumerate(model.FEATURES)}) for i in range(n)]


class SD01ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.base = model.load_model()

    def test_reference_rows_empty_missing_and_digests(self):
        meta = model.sd01_release()
        self.assertEqual(meta['training_last_possible_label'], '20260930')
        self.assertEqual(model.version_for_day(self.base,D),'SD01')
        self.assertEqual(model.score(self.base, [], D), [])
        pool = candidates(4)
        xs = np.array([np.linspace(-1,1,413),np.linspace(1,-1,413),
                       np.zeros(413),np.full(413,np.nan)], dtype='f4')
        xs[3,364:] = 0
        inputs = {r['ts_code']:x for r,x in zip(pool,xs)}
        ranked = model.score(self.base, reversed(pool), D, sd01_inputs=inputs)
        # Output of the independently archived study's stage.predict and SD01 formula.
        reference = [-.00839816947399481, -.02293134548571982, -.00796340847736483, .003021395666122321]
        self.assertEqual([r['code'] for r in ranked],[pool[i]['ts_code'] for i in (3,2,0,1)])
        self.assertFalse(ranked[0]['sd01_minute_available'])
        legacy = {r['code']: r for r in model._score_legacy(self.base, pool, D)}
        for r, expected in zip(sorted(ranked,key=lambda r:r['code']),reference):
            self.assertAlmostEqual(r['profit_score'],expected,places=12)
            old = legacy[r['code']]
            for key in ('promotion_rank','promotion_probability','rank4_profit_rank','base_profit_rank'):
                self.assertEqual(r[key],old[key])
            self.assertEqual(r['original057_profit_rank'], old['profit_rank'])
        with self.assertRaisesRegex(ValueError,'full-pool'):
            model.score(self.base,pool,D,sd01_inputs={})
        with patch.object(model,'SD01_SHA256','0'*64), self.assertRaisesRegex(ValueError,'manifest digest'):
            model.version_for_day(self.base,D)
        meta['legs'][1]['sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'weight digest'):
            model._sd01_predictions(meta, sorted(inputs), inputs)

    def test_freeze_full_pool_nominate_ledger_and_preserve_repeated_run(self):
        pool = candidates(18)
        rec = dict(D=D,T=T,U=U,captured_at='2026-12-14T19:00:00+08:00')
        inputs = {r['ts_code']:np.full(413,i/10-.8,dtype='f4') for i,r in enumerate(pool)}
        now = dt.datetime(2026,12,14,20,tzinfo=source.BJ)
        with (tempfile.TemporaryDirectory() as folder, patch.object(daily,'SourceQuotes',Quotes),
              patch.object(source,'candidates',return_value=(pool,rec)),
              patch.object(features,'build',return_value=inputs) as build):
            out = Path(folder)
            day,book = daily.build(Market(),Archive(),out,now,expected_date=D)
            self.assertEqual((day['model_version'],day['sd01_minute_count'],day['exit_clock']),('SD01',18,'10:19'))
            self.assertEqual(len(day['rows']),18)
            self.assertTrue(any(r['profit_rank']!=r['original057_profit_rank'] for r in day['rows']))
            self.assertEqual([a['trades'][0]['code'] for a in book['accounts']],[r['code'] for r in day['rows'][:10]])
            self.assertEqual(schedule_guard.receipt(out,D)[0],True)
            snap=daily.jread(out/'forward-training/features'/f'{D}.json')
            shadow=daily.jread(out/'shadow-ranks'/f'{D}.json')
            self.assertEqual(shadow['official_version'],'SD01')
            self.assertEqual(snap['model_sha256'],model.SD01_SHA256)
            self.assertEqual(snap['original057_sha256'],model.ORIGINAL_057_SHA256)
            for row in snap['rows']:
                v=row['context']['sd01']
                body=base64.b64decode(v['values'])
                self.assertEqual(hashlib.sha256(body).hexdigest(),v['sha256'])
                np.testing.assert_array_equal(np.frombuffer(body,dtype='<f4'),inputs[row['code']])
            self.assertEqual(daily.jread(out/'model-profile.json')['model']['id'],'SD01')
            self.assertEqual(daily.build(Market(),Archive(),out,now)[0],day)
            build.assert_called_once()

    def test_insufficient_history_is_pending_no_legacy_fallback(self):
        pool = candidates(1)
        rec = dict(D=D,T=T,U=U,captured_at='2026-12-14T19:00:00+08:00')
        now = dt.datetime(2026,12,14,20,tzinfo=source.BJ)
        with (tempfile.TemporaryDirectory() as folder, patch.object(daily,'SourceQuotes',Quotes),
              patch.object(source,'candidates',return_value=(pool,rec)),
              patch.object(features,'build',side_effect=source.Incomplete('missing SD01 history'))):
            day,book=daily.build(Market(),Archive(),Path(folder),now)
            self.assertEqual((day['status'],day['rows'],book['forward_dates']),('DATA_PENDING',[],0))
            self.assertNotIn('pool_size',day)

    def test_d_only_features_with_partial_minute_coverage_and_missing_session(self):
        from types import SimpleNamespace
        pool = candidates(2)
        codes = [r['ts_code'] for r in pool]
        for row in pool:
            row['f']['log_amount'] = float(np.log1p(265100))
        sessions = [s.strftime('%Y%m%d') for s in pd.bdate_range(end=D, periods=62)]
        calendar = dict(schema='dc30.window-calendar.v1',D=D,provider='trade_cal',
                        exchange='SSE',sessions=sessions)
        records = {'pools':dict(D=D,complete=True,codes=codes,unresolved=[]),'window_calendar':calendar}
        arc = SimpleNamespace(index={f'{source.PREFIX}/window_calendar/{D}.json':'x'},
                              record=lambda k,d:records[k])
        tape = ('ts_code,trade_time,open,high,low,close,vol,amount\n' +
                ''.join(f'{codes[0]},2026-12-14 {t},11,11,11,11,100,1100\n' for t in features.TIMES)).encode()
        prices = 'ts_code,trade_date,open,high,low,close,pre_close,vol,amount\n'
        def read(key):
            if key.endswith('/daily.csv'):
                day = key.split('/')[3]
                self.assertLessEqual(day,D)
                return (prices + ''.join(f'60{i:04d}.SH,{day},11,11,11,11,10,241,265.1\n'
                                         for i in range(1002))).encode()
            return tape if key.endswith(codes[0]+'.csv') else tape.splitlines()[0]
        index = {source.rawkey(day,'daily'):'x' for day in sessions + [T,U]}
        index.update({f'data/raw/2026/{D}/minute/1min/{c}.csv':'x' for c in codes})
        market = SimpleNamespace(index=index,read=read)
        xs = features.build(market,arc,D,list(reversed(pool)))
        self.assertEqual(sorted(xs),codes)
        self.assertTrue(np.isfinite(xs[codes[0]][315:364]).all())
        self.assertTrue(np.isnan(xs[codes[1]][315:364]).all())
        self.assertTrue((xs[codes[1]][364:]==0).all())
        ranked = model.score(self.base,pool,D,sd01_inputs=xs)
        self.assertEqual(sum(r['sd01_minute_available'] for r in ranked),1)
        del index[source.rawkey(sessions[-3],'daily')]
        with self.assertRaises(source.Incomplete):
            features.build(market,arc,D,pool)
