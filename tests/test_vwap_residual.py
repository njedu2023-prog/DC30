import unittest
import numpy as np
from research.vwap_residual_rank import estimate,train_before
class Vwap(unittest.TestCase):
 def test_cash_and_unknown(self):
    self.assertEqual(estimate(dict(filled=False,T='T'),None,None,None),(0.,'T'))
    self.assertEqual(estimate(dict(filled=None),None,None,None),(None,None))
 def test_units_and_locked_exit(self):
    o=dict(filled=True,entry_price=10.,U='U');t=dict(open=10,close=10)
    u=dict(pre_close=10,low=9,high=11,vol=250,amount=250)
    l=dict(down_limit=9,up_limit=11)
    self.assertAlmostEqual(estimate(o,t,u,l)[0],-.0045)
    self.assertIsNone(estimate(o,t,dict(u,low=9,high=9),l)[0])
    self.assertIsNone(estimate(o,t,dict(u,amount=25000),l)[0])
 def test_release_on_cutoff_excluded(self):
    self.assertEqual(train_before(np.array(['01','01']),np.array(['02','03']),np.array([0.,1.]),'03').tolist(),[True,False])
