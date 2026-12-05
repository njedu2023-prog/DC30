import copy
from datetime import datetime
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from dc30.tail_shadow import CST,freeze,settle_pair

class TestTailShadow(unittest.TestCase):
    def setUp(self):
        self.base={'schema':'dc30-exit-list-v1','method':'fixed_50_50_positive_top2','mode':'RESEARCH_ONLY',
                   'signal_date':'20261204','planned_entry':'20261207','planned_exit':'20261208',
                   'timing':'CAPTURED_BEFORE_ENTRY','created_at':'2026-12-05T12:00:00+08:00','pool_size':5,
                   'rows':[{'profit_rank':i+1,'ts_code':c,'name':c,'order_score':.02-i*.004,'selected_for_research':i<2} for i,c in enumerate('ABCDE')]}
        self.r=[{'date':'20261204','ts_code':c,'p_bad':p,'ready':True,'cutoff':'20261008','latest_label_date':'20260930'} for c,p in zip('ABCDE',[.8,.12,.31,.72,.72])]
        self.now=datetime(2026,12,6,tzinfo=CST)
    def result(self):
        return freeze(self.base,self.r,'20260930',self.now)
    def test_threshold_ties_and_no_refill(self):
        f=self.result();self.assertEqual(.72,f['risk_threshold'])
        self.assertEqual([True,False,False,True,True],[r['above_or_at_risk_threshold'] for r in f['rows']])
        self.assertEqual(['B'],[x['ts_code'] for x in f['rows'] if x['shadow_selected']])
    def test_cold_and_equal(self):
        self.r[0].update(ready=False,p_bad=None)
        self.assertEqual(2,self.result()['shadow_count'])
        for x in self.r:x.update(ready=True,p_bad=.1)
        self.assertIsNone(self.result()['risk_threshold'])
    def test_lookahead_or_wrong_universe_is_rejected(self):
        self.r[0]['date']='20261207'
        with self.assertRaises(ValueError):self.result()
        self.r[0]['date']='20261204';self.r[0]['ts_code']='F'
        with self.assertRaises(ValueError):self.result()
        self.r[0]['ts_code']='A'
        with self.assertRaises(ValueError):freeze(self.base,self.r,'20261009',self.now)
    def test_no_retroactive_freeze(self):
        self.now=datetime(2026,12,7,9,16,tzinfo=CST)
        self.assertEqual('HISTORICAL_REPLAY',self.result()['timing'])
        self.now=datetime(2026,12,4,15,5,tzinfo=CST)
        with self.assertRaises(ValueError):self.result()
    def test_immutable_base_and_same_ledger_for_both(self):
        orig=copy.deepcopy(self.base)
        f=self.result();self.assertEqual(orig,self.base)
        events=[dict(date='20261204',T='20261207',U='20261208',ts_code=c,fill_label=1,fill_known_date='20261207',exit_date='20261208',planned_exit_clock='13:01',exit_bar_end='13:02:00',net_return=p) for c,p in [('A',-.11),('B',.03)]]
        r=settle_pair(f,events,'20261207')
        self.assertEqual([0,0],[v['known_slots'] for v in r['arms'].values()])
        r=settle_pair(f,events,'20261208')
        self.assertAlmostEqual(-.04,r['arms']['baseline']['average_net_per_known_order'])
        self.assertAlmostEqual(.03,r['arms']['risk_veto']['average_net_per_known_order'])
