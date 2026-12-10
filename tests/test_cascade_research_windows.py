import datetime as dt
import tempfile
import unittest
from pathlib import Path

from cascade import research_windows as rw, quant_export as ex, forward_training as ft
from cascade.daily import save
from cascade.source import BJ, REPO

ROOT=Path(__file__).resolve().parents[1]/'docs/data'


class ResearchWindows(unittest.TestCase):
    def test_original_version_and_gap(self):
        class Source:
            head='c'*40
            index={}
            def read(self,k):return None
        f=dict(D='20261210',rows=[dict(code='000001.SZ')],upstream_sha='c'*40,upstream_repository=REPO,
               context={'history_pins':{'20261209':None}},recorded_at='2026-12-10T19:00:00+08:00')
        with tempfile.TemporaryDirectory() as t:
            b=rw.capture(f,Source(),t,save,reconstructed=True,clock=lambda:dt.datetime(2026,12,10,20,tzinfo=BJ))
            self.assertTrue(all(v is None for v in b['rows']['000001.SZ'].values()))
            with self.assertRaisesRegex(ValueError,'original D'):
                rw.capture(dict(f,upstream_sha='a'*40),Source(),t,save,reconstructed=True)
            with self.assertRaisesRegex(ValueError,'calendar'):
                rw.capture(dict(f,D='20261211'),Source(),t,save,reconstructed=True)

    def test_real_final_exit_asof_and_separate_inputs(self):
        p=ROOT/'forward-training/windows/20261207.json';w=ft.read(p)
        cutoff=ex.stamp(w['observed_at']);args=dict(start='20261207',end='20261207',reconstructed=True,verified_windows=True)
        m,rs=ex.build(ROOT,cutoff,**args);self.assertEqual(m['labelled_profit'],37)
        r=next(r for r in rs if r['code']=='000062.SZ')
        self.assertIsNone(r['y']['seat_net_return']);self.assertAlmostEqual(r['y']['profit_target_return'],-.0987857142857)
        self.assertIsNone(r['X']['input.bias20']);self.assertIsNotNone(r['X']['window.bias20']);self.assertIsNone(r['X']['window.bias60'])
        self.assertEqual(r['profit_target_status'],'SETTLED')
        self.assertIsNone(ex.build(ROOT,cutoff-dt.timedelta(microseconds=1),**args)[1][0]['X']['window.bias20'])
        with self.assertRaises(ValueError):ex.build(ROOT,cutoff,**args,evaluation_start='20261210')
        _,native=ex.build(ROOT,cutoff,start='20261209',end='20261209',verified_windows=True)
        self.assertTrue(native);self.assertTrue(all(r['X']['window.bias20'] is None for r in native))
