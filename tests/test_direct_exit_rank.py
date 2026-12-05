import math
import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import direct_exit_rank as model

class DirectTests(unittest.TestCase):
    def test_missing_and_tied_ranks(self):
        np.testing.assert_allclose(model.rank_col(np.array([4.,2.,4.,np.nan])),[.5,-1,.5,0])
        np.testing.assert_equal(model.rank_col(np.array([np.nan,2.])),[0,0])
    def test_unfilled_is_zero_pending_is_unknown_and_not_a_loss(self):
        r=dict(date='20260201',fill_label=0,fill_known_date='20260202',net_return=None,exit_date=None)
        self.assertEqual(model.target(r,'20260204'),(0.,'20260202','unfilled'))
        self.assertEqual(model.target(dict(r,fill_label=1),'20260204'),(None,None,'pending_exit'))
        self.assertEqual(model.target(dict(r,fill_label=1,net_return=-.55,exit_date='20260206'),'20260204'),(None,None,'pending_exit'))
        self.assertEqual(model.target(dict(r,fill_label=1,net_return=-.55,exit_date='20260206'),'20260206'),(-.55,'20260206','closed'))
    def test_entire_day_excluded_until_after_last_exit(self):
        a=dict(dates=np.array(['20250901','20250902','20250903','20251008']),
               day_known=np.array(['20250930','20251008','99999999','20251009']),dmean=np.array([.1,-.01,np.nan,-.09]))
        np.testing.assert_equal(model.chronology(a,'20251008'),[True,False,False,False])
    def test_equal_day_weight_and_zero_variance(self):
        # Replicating each member of day 2 three times must not triple its training influence.
        x=np.array([[1,2],[4,2],[3,2],[7,2]],float);y=np.array([-1,1,-3,3],float);group=np.array([0,0,1,1])
        base=model.ridge_fit(x,y,np.array([.5,.5,.5,.5]),group=group)
        i=np.array([0,1,2,2,2,3,3,3]);w=np.array([.5,.5]+[1/6]*6)
        twin=model.ridge_fit(x[i],y[i],w,group=group[i])
        np.testing.assert_allclose(base['coefficients'],twin['coefficients'])
        self.assertEqual(base['coefficients'][1],0)
        self.assertEqual(model.transform(np.array([[5.,1e5]]),base['preprocessing'])[0][1],0.)
    def test_centered_excess_zero_for_a_complete_d(self):
        x=np.array([[0.,5.],[3.,1.],[1.,6.],[2.,-3.]])
        g=np.array([0,0,1,1]);st=model.ridge_fit(x,np.array([-.05,.05,-.02,.02]),np.ones(4),g)
        m=model.ridge_fit(x,np.array([-.02,.03,-.06,.07]),np.ones(4));level,e=model.parts(x[0],x,dict(stock=st,market=m))
        self.assertAlmostEqual(e.mean(),0);self.assertAlmostEqual((level+e).mean(),level)
    def test_only_individual_base_columns_ranked(self):
        self.assertEqual(len(model.COLS),27);self.assertEqual(len(model.INDIVIDUAL),14)
        self.assertNotIn('d_day_firstboards_log1p',model.INDIVIDUAL)
        self.assertNotIn('venue_promotion_20d',model.INDIVIDUAL)
    def test_last_quarter_target_mutation_does_not_move_scores(self):
        import datetime as dt
        first=dt.date(2023,1,1);dates=np.array([(first+dt.timedelta(days=i)).strftime('%Y%m%d') for i in range(130)])
        known=np.array([(first+dt.timedelta(days=i+2)).strftime('%Y%m%d') for i in range(130)])
        rng=np.random.default_rng(7);n=260
        a=dict(dates=dates,day_known=known,y=rng.normal(0,.1,n),groups=np.repeat(np.arange(130),2),slices=[(2*i,2*i+2) for i in range(130)],codes=np.tile(['A','B'],130),stock=rng.normal(size=(n,4)),market=rng.normal(size=(130,2)))
        a['dmean']=a['y'].reshape(130,2).mean(1)
        x,_,_=model.run(a,'20230401')
        a['y'][2*90:]=-.7;a['dmean']=a['y'].reshape(130,2).mean(1)
        y,fold,_=model.run(a,'20230401')
        self.assertEqual(x,y)
        self.assertLess(fold[0]['latest_used_confirmation_or_exit'],fold[0]['first_quarter_signal'])
