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

class Adaptive(unittest.TestCase):
 def test_no_available_future_cohort(self):
    from research import forward_calibration as a
    from pathlib import Path
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        b=Path(t);p=b/'20261207';p.mkdir();(p/'freeze.json').write_text('invalid future content')
        self.assertEqual(a.observations(b,'20261207'),[])
 def test_cold_start_and_fit(self):
    from research import forward_calibration as a
    rs=[dict(ts_code=str(k),old_rank=k,new_rank=26-k,promotion_rank=k) for k in range(1,26)]
    x=a.design(rs);y=x[:,0]*-.10
    cold=a.fit([(x,y,{})]*19);self.assertFalse(cold['active']);a.apply(rs,cold)
    self.assertEqual([r['adaptive_rank'] for r in rs],list(range(1,26)))
    fit=a.fit([(x,y,{})]*20);self.assertTrue(fit['active']);a.apply(rs,fit)
    self.assertEqual(rs[-1]['adaptive_rank'],1)
