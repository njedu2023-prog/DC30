import unittest
from scripts.check_risk_calibration import aggregate,summarize

class CalibrationTest(unittest.TestCase):
    def test_half_brier_and_labels(self):
        s=summarize([(.5,1,.25),(.5,0,.25)])
        self.assertEqual(s['brier'],.25);self.assertEqual(s['brier_past_frequency'],.3125)
        keys={'ts_code':'a','date':'20261102'}
        r=dict(keys,ready=True,cutoff='20261008',latest_label_date='20260930',p_bad=.2,p_delay=.1,p_loss9=.13,base_bad=.1,base_delay=.05,base_loss9=.08)
        e=dict(keys,T='20261103',U='20261104',exit_date='20261104',status='CLOSED',delay_sessions=0,delay_minutes_in_session=False,net_return=-.09)
        a=[dict(keys,order_score=.01)]
        out=aggregate([r],[e],a,a,'20261104')
        self.assertEqual(out['original_positive_two']['bad']['20_to_30']['events'],1)
        self.assertEqual(out['all_closed']['delay']['all']['events'],0)
        self.assertEqual(aggregate([r],[e],a,a,'20261103'),{})
