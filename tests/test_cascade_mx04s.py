"""Day boundary, full roster, ten paper seats and receipts on an isolated synthetic D."""
import base64
import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from cascade import daily, forward_training as ft, model, schedule_guard, sd01_features, source

D, T, U = '20261230', '20261231', '20270104'
DATA = Path(__file__).resolve().parents[1] / 'docs/data'
NOW = dt.datetime(2026, 12, 30, 20, tzinfo=source.BJ)


class Market:
    head = 'a' * 40
    index = {}

    def read(self, key):
        return None


class Archive:
    head = 'b' * 40
    index = {f'{source.PREFIX}/{k}/{D}.json': 'c'*40 for k in ('calendar', 'window_calendar')}

    def record(self, kind, d):
        if kind == 'window_calendar':
            return dict(schema='dc30.window-calendar.v1', D=D, provider='trade_cal', exchange='SSE', sessions=[D])
        if kind == 'calendar':
            dates = [(NOW + dt.timedelta(days=i)).strftime('%Y%m%d') for i in range(6)]
            return dict(D=D, T=T, U=U, exchange='SSE', provider='trade_cal',
                        days=[dict(cal_date=x, is_open=int(x in (D, T, U))) for x in dates])

    def read(self, key):
        return b'{}'


class Quotes:
    sessions = []

    def __init__(self, *args):
        pass

    def schedule(self, d):
        return T, U


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        # Reuse earlier D-only inputs in a temporary simulation. No new market or return data.
        doc = daily.jread(DATA / 'forward-training/features/20261229.json')
        self.pool = [dict(ts_code=r['code'], name=r['name'], date=D, f=r['inputs'], context=r['context'])
                     for r in doc['rows']]
        self.vectors = {r['code']: np.frombuffer(base64.b64decode(r['context']['sd01']['values']), dtype='<f4')
                        for r in doc['rows']}
        self.rec = dict(D=D, T=T, U=U, captured_at=NOW.isoformat())
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(daily, 'SourceQuotes', Quotes))
        self.enterContext(patch.object(source, 'candidates', return_value=(self.pool, self.rec)))
        self.build = self.enterContext(patch.object(sd01_features, 'build', return_value=self.vectors))

    def test_boundary_and_ten_seats(self):
        base = model.load_model()
        self.assertEqual(model.version_for_day(base, '20261229'), 'SD01')
        self.assertEqual(model.version_for_day(base, D), 'MX04-S')
        history = ft.recent_pools(DATA, D, T)
        self.assertEqual([v['D'] for v in history[1]], ['20261223','20261224','20261225','20261228','20261229'])
        with patch.object(ft, 'recent_pools', return_value=history):
            day, book = daily.build(Market(), Archive(), self.out, NOW, expected_date=D)
            self.assertEqual(day['model_version'], 'MX04-S')
            self.assertEqual(day['model_sha256'], model.MX04S_SHA256)
            self.assertEqual(day['exit_clock'], '10:19')
            self.assertEqual([r['mx04s_role'] for r in day['rows'][:3]], ['稳健席', '综合席', '大赢家席'])
            self.assertEqual(len(day['rows']), len(self.pool))
            self.assertEqual([a['trades'][0]['code'] for a in book['accounts']], [r['code'] for r in day['rows'][:10]])
            self.assertTrue(schedule_guard.receipt(self.out, D)[0])
            shadow = daily.jread(self.out / 'shadow-ranks' / (D+'.json'))
            self.assertEqual(shadow['official_version'], 'MX04-S')
            self.assertEqual(shadow['sd01_sha256'], model.SD01_SHA256)
            self.assertEqual(daily.jread(self.out / 'model-profile.json')['model']['id'], 'MX04-S')
            self.assertEqual(daily.build(Market(), Archive(), self.out, NOW)[0], day)
            self.build.assert_called_once()
            file = self.out / 'forward-training/features' / (D+'.json')
            feature = daily.jread(file)
            feature['mx04s_history'] = []
            daily.save(file, feature)
            self.assertFalse(schedule_guard.receipt(self.out, D)[0])

    def test_pre_auction_recovery_nomination_without_future_prices(self):
        recovery = NOW + dt.timedelta(hours=12)
        with patch.object(ft, 'recent_pools', return_value=ft.recent_pools(DATA, D, T)):
            day, book = daily.build(Market(), Archive(), self.out, recovery, expected_date=D)
            self.assertEqual(day['status'], 'READY')
            self.assertEqual(book['as_of'], D)
            self.assertEqual(book['forward_dates'], 1)
            for account, row in zip(book['accounts'], day['rows'][:10], strict=True):
                order, = account['trades']
                self.assertEqual((order['code'], order['status']), (row['code'], 'PENDING_T'))
            self.assertTrue(schedule_guard.receipt(self.out, D)[0])

    def test_incomplete_and_verified_empty(self):
        day, book = daily.build(Market(), Archive(), self.out, NOW)
        self.assertEqual((day['status'], day['rows'], book['forward_dates']), ('DATA_PENDING', [], 0))
        self.assertNotIn('pool_size', day)
        self.pool.clear()
        day, book = daily.build(Market(), Archive(), self.out, NOW)
        self.assertEqual((day['status'], day['pool_size'], day['rows']), ('EMPTY', 0, []))
        self.assertTrue(schedule_guard.receipt(self.out, D)[0])
