import datetime as dt
import unittest
from copy import deepcopy
from dataclasses import replace

import numpy as np
from threadpoolctl import threadpool_limits

from dc30.models import Config, day, mature, prepare, rank_pool, run, summarise

def fixture():
    rows=[]
    for y in (2021,2022,2023):
        for m in (1,4,7,10):
            for i in range(5):
                date=dt.date(y,m,4+i*3)
                f=lambda n:(date+dt.timedelta(days=n)).strftime('%Y%m%d')
                for j in range(8):
                    p=int((j+i+y)%3==0);fill=int((j+i)%4!=0)
                    rows.append(dict(date=f(0),ts_code=f'{j:06d}.SZ',features={'ret_5d_raw':j/20+i%2/10,'d_range':None if j==0 else 500+j},
                        promotion_label=p,promotion_known_date=f(1),fill_label=fill,fill_known_date=f(1),
                        net_return=(.01*j-.025-i/100) if fill else None,exit_date=f(2) if fill else None))
    return rows

CONF=Config(eval_start='20210701',min_classifier_dates=3,min_classifier_rows=20,min_regression_dates=2,min_regression_rows=10,
            max_iter=6,min_samples_leaf=3)
NAMES=['d_range','ret_5d_raw']

class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=fixture()
        with threadpool_limits(limits=1):
            cls.pred,cls.folds,cls.artifact,cls.arr=run(cls.rows,NAMES,'20231231',CONF)
    def test_cold_start_is_explicit_and_every_row_is_kept(self):
        self.assertEqual(len(self.pred),len(self.rows)); self.assertIsNone(self.pred[0]['profit_rank'])
        self.assertEqual(self.pred[0]['execution_status'],'NOT_SCORED')
        self.assertTrue(any(z['status']=='SCORED' for z in self.pred))
    def test_chronology_stack_and_equal_sample(self):
        for fold in self.folds:
            for field in ['promotion_training','fill_training','regression_training_same_rows_both_heads']:
                latest=fold[field]['latest_label_available']
                if latest:self.assertLess(latest,fold['first_signal_date'])
            if fold['return_fit']:
                self.assertLess(fold['return_oof_max_source_quarter'],fold['quarter'])
                self.assertGreater(fold['regression_training_same_rows_both_heads']['rows'],0)
    def test_boundary_label_becomes_eligible_only_after_release(self):
        d=np.array([20220908,20220930,20221010,20220930,20220930])
        k=np.array([20220909,20221010,20221011,20221012,0])
        y=np.array([.01,.02,.03,.04,np.nan])
        self.assertEqual(mature(d,k,y,20221010).tolist(),[True,False,False,False,False])
        self.assertEqual(mature(d,k,y,20230103).tolist(),[True,True,True,True,False])
    def test_no_peeking_at_test_labels(self):
        modified=deepcopy(self.rows)
        for t in modified:
            if t['date']>='20231001':
                t['promotion_label']=1-t['promotion_label']
                if t['fill_label']==1:t['net_return']=.99
        with threadpool_limits(limits=1):alt,*_=run(modified,NAMES,'20231231',CONF)
        self.assertEqual(self.pred,alt)
    def test_score_and_ties(self):
        ranks,pct=rank_pool(np.array([.5,.5,.2]),np.array(['B','A','C']))
        self.assertEqual(list(ranks),[2,1,3]);self.assertEqual(list(pct),[.75,.75,0.])
        for r in self.pred:
            if r['status']=='SCORED':
                self.assertAlmostEqual(r['order_score'],r['p_fill']*r['expected_net_if_filled'])
                self.assertEqual(r['candidate_top10'],r['profit_rank']<=10)
                self.assertEqual(r['execution_status']=='TRADE',r['profit_rank']<=10 and r['order_score']>0)
    def test_unknown_outcomes_excluded_from_metrics(self):
        a={k:v.copy() for k,v in self.arr.items()};a['r'][:]=np.nan
        d=summarise(self.pred,a,CONF)['combined']
        self.assertEqual(d['closed_trades'],0);self.assertIsNone(d['mean_after_cost_filled'])
        self.assertGreater(d['pending_or_unknown'],0);self.assertLess(d['unfilled'],d['opportunities'])
    def test_reject_leaking_columns_duplicate_identities_and_impossible_label_dates(self):
        x=deepcopy(self.rows[0]);x['features']['next_close']=12
        with self.assertRaisesRegex(ValueError,'manifest'):prepare([x],NAMES,day('20231231'))
        with self.assertRaisesRegex(ValueError,'Unregistered'):prepare([x],['next_close'],day('20231231'))
        x=deepcopy(self.rows[0])
        with self.assertRaisesRegex(ValueError,'duplicate'):prepare([x,x],NAMES,day('20231231'))
        x['promotion_known_date']=x['date']
        with self.assertRaisesRegex(ValueError,'chronology'):prepare([x],NAMES,day('20231231'))
    def test_late_outcome_and_positive_only_gate(self):
        x=deepcopy(self.rows[0]);x['promotion_known_date']='20240101'
        a=prepare([x],NAMES,day('20231231'));self.assertTrue(np.isnan(a['p'][0]))
        rows=deepcopy(self.rows)
        for z in rows:
            if z['fill_label']==1:z['net_return']=-.012
        with threadpool_limits(limits=1):p,*_=run(rows,NAMES,'20231231',replace(CONF,top_k=2))
        self.assertTrue(any(x['candidate_top10'] for x in p))
        self.assertFalse(any(x['execution_status']=='TRADE' for x in p))
        self.assertTrue(any(x['execution_status']=='NO_TRADE_NONPOSITIVE' for x in p))
    def test_afternoon_target_requires_matching_evidence_and_mature_dates(self):
        x=deepcopy(next(r for r in self.rows if r['fill_label']==1))
        x.update(planned_exit_clock='13:01',U=x['exit_date'],exit_bar_end='13:02:00')
        y=prepare([x],NAMES,day('20261207'))
        self.assertEqual(y['r'][0],x['net_return'])
        with self.assertRaisesRegex(ValueError,'execution evidence'):
            prepare([dict(x,exit_bar_end='13:01:00')],NAMES,day('20261207'))
        with self.assertRaisesRegex(ValueError,'matching planned_exit_clock'):
            prepare([dict(x,planned_exit_clock='10:00')],NAMES,day('20261207'))
        self.assertTrue(np.isnan(prepare([x],NAMES,day(x['fill_known_date']),profit_target_clock='13:01')['r'][0]))
if __name__=='__main__':unittest.main()
