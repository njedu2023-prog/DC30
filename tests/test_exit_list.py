import sys,unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from dc30.exit_list import CST,make_list,settle_list

class ExitListTests(unittest.TestCase):
    def setUp(self):
        self.cal=['20261204','20261207','20261208']
        self.b={'features':['a'],'latest_training_label':'20260930','first_eligible_signal':'20261008','quarter':20264}
        self.pool={'date':self.cal[0],'codes':['A','B','C']}
        self.rows=[dict(date=self.cal[0],ts_code=c,features={'a':1},name=c) for c in self.pool['codes']]
    def freeze(self,clock=None):
        def pred(values):
            return [dict(ts_code=c,order_score=s,promotion_rank=i) for i,(c,s) in enumerate(zip(['A','B','C'],values),1)]
        with patch('dc30.exit_list.infer',return_value=pred([.02,-.03,.01])),patch('dc30.exit_list.infer_day',return_value=pred([0,.05,-.02])):
            return make_list('20261204',self.cal,self.pool,self.rows,self.b,self.b,clock or datetime(2026,12,6,tzinfo=CST))
    def test_full_pool_and_slot(self):
        v=self.freeze();self.assertEqual(['B','A','C'],[r['ts_code'] for r in v['rows']]);self.assertEqual(2,v['selected_count'])
        self.assertEqual('CAPTURED_BEFORE_ENTRY',v['timing']);self.assertFalse(v['default_model_changed'])
    def test_no_leaking_label_or_missing_code(self):
        self.rows[0]['net_return']=0
        with self.assertRaises(ValueError):self.freeze()
        del self.rows[0]['net_return'];self.rows[0]['ts_code']='D'
        with self.assertRaises(ValueError):self.freeze()
    def test_preclose_and_maturity(self):
        with self.assertRaises(ValueError):self.freeze(datetime(2026,12,4,14,59,tzinfo=CST))
        self.assertEqual('HISTORICAL_REPLAY',self.freeze(datetime(2026,12,7,9,15,tzinfo=CST))['timing'])
        self.b['latest_training_label']=self.b['first_eligible_signal']
        with self.assertRaises(ValueError):self.freeze()
    def test_no_calendar_guessing(self):
        self.cal.pop()
        with self.assertRaises(ValueError):self.freeze()
    def test_settlement_pending_not_zero(self):
        f=self.freeze()
        v=settle_list(f,[],self.cal[0]);self.assertEqual(0,v['known_slots']);self.assertEqual(2,v['selected'])
        self.assertTrue(all(r['net_per_order'] is None for r in v['rows']))
        with self.assertRaises(ValueError):settle_list(f,[],'20261203')
