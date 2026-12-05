"""Offline tests for the independent exit-component ranking experiment."""
import math
import unittest
import numpy as np
from scripts import exit_legs_rank as m

def row():
    e=dict(date='20241017',ts_code='000001.SZ',T='20241018',U='20241021',fill_label=1,
           entry_price=10.,exit_date='20241022',net_known_date='20241022',net_return=.0755,status='CLOSED')
    t=dict(date=e['date'],ts_code=e['ts_code'],T=e['T'],T_c2o_net=.0955,gross_return=.08)
    return e,t

def bundle():
    def a(cols):
        n=len(cols)
        return dict(cols=cols,median=[0.]*n,mean=[0.]*n,sd=[1.]*n,coef=[0.]*n,intercept=.025,n=100)
    return dict(format=m.VERSION,quarter_start='20241001',cost=.0045,a=a(m.A),b=a(m.B))

class TestExitLegs(unittest.TestCase):
    def test_gross_on_common_entry_notional_and_actual_exit(self):
        e,t=row()
        x,T,y,V=m.targets(e,t)
        self.assertAlmostEqual(x,.1);self.assertAlmostEqual(y,-.02)
        self.assertAlmostEqual(x+y-m.COST,e['net_return'])
        self.assertEqual(T,'20241018');self.assertEqual(V,'20241022')
    def test_pending_exit_teaches_only_first_component(self):
        e,t=row();e.update(exit_date=None,net_return=None,status='U_PENDING')
        self.assertEqual(m.targets(e,t)[1:],('20241018',None,None))
    def test_no_fill_is_not_a_zero_return_target(self):
        e,t=row();e.update(fill_label=0,exit_date=None,net_return=None,entry_price=None,status='T_SUSPENDED')
        with self.assertRaises(ValueError):m.targets(e,t)
        t['T_c2o_net']=None
        self.assertEqual(m.targets(e,t),(None,None,None,None))
    def test_ridge_ignores_an_all_null_training_column(self):
        x=np.array([[np.nan,1.],[np.nan,2.],[np.nan,3.]])
        model=m.fit(x,np.array([.01,.02,.03]),['x','y'])
        self.assertEqual(model['coef'][0],0.)
        self.assertEqual(m.predict(model,np.array([[3.,2.],[np.nan,2.]])).tolist(),[.02,.02])
    def test_replay_uses_only_d_features_and_matches_gross_minus_one_fee(self):
        f=dict.fromkeys(m.KEYS,0.1);f['d_day_firstboards_log1p']=math.log1p(2)
        one=dict(date='20241101',ts_code='A.SH',features=f,p_fill=1.)
        two={**one,'ts_code':'B.SZ','p_fill':.8}
        result=m.rank_day(bundle(),[two,one])
        self.assertEqual([v['ts_code'] for v in result],['A.SH','B.SZ'])
        self.assertAlmostEqual(result[0]['order_score'],.05-.0045)
        self.assertAlmostEqual(result[1]['order_score'],.8*(.05-.0045))
        with self.assertRaises(ValueError):m.rank_day(bundle(),[{**one,'net_return':.88},two])
        with self.assertRaises(ValueError):m.rank_day(bundle(),[{**one,'features':{**f,'net_return':.88}},two])
        with self.assertRaises(ValueError):m.rank_day(bundle(),[one])
        with self.assertRaises(ValueError):m.rank_day({**bundle(),'quarter_start':'20250101'},[one,two])
if __name__=='__main__':unittest.main()
