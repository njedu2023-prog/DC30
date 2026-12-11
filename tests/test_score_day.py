import unittest
from dc30.models import quarter
from dc30.score_day import infer
import numpy as np

class Pred:
    def predict(self,x):
        return x[:,0]/100 - .02

class ScoreDayTest(unittest.TestCase):
    def setUp(self):
        self.bundle={'quarter':quarter(20261204),'features':['volatility_20d'],'config':{'top_k':10},
                     'promotion_classifier':{'smoothed_constant':.3},'fill_classifier':{'smoothed_constant':.8},
                     'conditional_regressor':Pred()}
        self.pool=[dict(date='20261204',ts_code=c,features={'volatility_20d':v},net_return=f) for c,v,f in [('A',1,111),('B',5,222)]]
    def test_only_reads_d_tape(self):
        r=infer(self.bundle,self.pool,'20261204')
        self.assertEqual([x['ts_code'] for x in r],['B','A'])
        self.assertAlmostEqual(r[0]['order_score'],.024)
        for x in self.pool:x['net_return']=-999
        self.assertEqual(infer(self.bundle,self.pool,'20261204'),r)
    def test_quarter_and_cohort_checks(self):
        with self.assertRaises(ValueError):infer(self.bundle,self.pool,'20270104')
        with self.assertRaises(ValueError):infer(self.bundle,self.pool+self.pool,'20261204')
        with self.assertRaises(ValueError):infer(self.bundle,[dict(date='20261204',ts_code='B',features={'next_close':99})],'20261204')

    def test_execution_changes_without_changing_frozen_model_or_ranks(self):
        self.bundle['as_of']='20261202'
        historical=infer(self.bundle,[dict(v,date='20261202') for v in self.pool],'20261202',planned_exit_date='20261204')
        future=infer(self.bundle,self.pool,'20261204',planned_exit_date='20261208')
        self.assertEqual(historical[0]['planned_exit_clock'],'10:00')
        self.assertEqual((future[0]['profit_model_target_exit_clock'],future[0]['planned_exit_clock'],future[0]['first_exit_bar_end']),('10:00','13:01','13:02'))
        self.assertEqual([(v['order_score'],v['profit_rank']) for v in historical],[(v['order_score'],v['profit_rank']) for v in future])
        self.assertIsNone(infer(self.bundle,self.pool,'20261204')[0]['planned_exit_clock'])
        with self.assertRaisesRegex(ValueError,'Conflicting'):infer(self.bundle,[dict(v,U='20261208') for v in self.pool],'20261204',planned_exit_date='20261209')
        self.bundle['profit_model_target_exit_clock']='13:01'
        d='20261214';after=infer(self.bundle,[dict(v,date=d) for v in self.pool],d)
        self.assertEqual((after[0]['profit_model_target_exit_clock'],after[0]['planned_exit_clock']),('13:01','10:19'))
