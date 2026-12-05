from unittest import TestCase
from tempfile import TemporaryDirectory
from pathlib import Path
from dc30.shadow_v2 import settle,write_once

class TestFreeze(TestCase):
    def test_freeze_is_append_only(self):
        with TemporaryDirectory() as x:
            p=Path(x)/'freeze.json';write_once(p,{'a':3})
            with self.assertRaises(FileExistsError):write_once(p,{'a':4})
    def test_pending_not_counted(self):
        f=dict(schema='dc30-shadow-v2.1',signal_date='20261204',planned_entry='20261207',planned_exit='20261208',
               rows=[dict(ts_code=c,profit_rank=i+1,order_score=(.02 if c=='B' else -.01),eligible_trade=i<2) for i,c in enumerate('ABC')])
        records=[dict(date='20261204',ts_code='A',T='20261207',U='20261208',fill_label=1,fill_known_date='20261207',exit_date='20261210',planned_exit_clock='13:01',exit_clock='09:30',net_return=-.03),
                 dict(date='20261204',ts_code='B',T='20261207',U='20261208',fill_label=0,fill_known_date='20261207')]
        self.assertEqual(settle(f,records,'20261204')['known_slots'],0)
        a=settle(f,records,'20261208');self.assertEqual(a['known_slots'],1);self.assertEqual(a['rows'][0]['status'],'OPEN_PENDING_EXIT')
        b=settle(f,records,'20261210');self.assertEqual(b['closed'],1);self.assertAlmostEqual(b['average_net_per_known_order'],-.015)
        self.assertEqual(settle(f,records,'20261210','raw-positive')['selected'],1)
        self.assertEqual(settle(f,records,'20261210','cash')['selected'],0)
        self.assertEqual(settle(f,records,'20261210','full-top10')['rows'][2]['status'],'MISSING_LEDGER_EVENT')
        f['planned_entry']='20261208'
        with self.assertRaises(ValueError):settle(f,records,'20261210')
