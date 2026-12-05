"""Leakage, risk label, ranking and common-denominator tests for the shadow candidate."""
import unittest
import numpy as np
from research.forward_loss_rank import t_targets, scored, compare, train_mask

class ForwardLossTests(unittest.TestCase):
    def row(self, filled, promoted, known='20261204'):
        return dict(outcome=dict(filled=filled,T='20261204',entry_price=10),promoted=promoted,promotion_known_date=known)
    def bar(self, close):return dict(open=10,close=close,low=min(close,10),high=max(close,10),vol=100)

    def test_auxiliary_is_only_negative_part_of_unsealed_entry_day(self):
        v,s,st=t_targets(self.row(True,0),self.bar(9)); self.assertAlmostEqual(v,-.1);self.assertEqual(s,v);self.assertEqual(st,'unsealed')
        v,s,_=t_targets(self.row(True,0),self.bar(11));self.assertEqual(v,0);self.assertAlmostEqual(s,.1)
        self.assertEqual(t_targets(self.row(True,1),None),(0,None,'sealed'))
        self.assertEqual(t_targets(self.row(False,None,None),None),(0,None,'cash'))
        self.assertEqual(t_targets(self.row(True,None,None),None),(None,None,'unknown'))
        self.assertEqual(t_targets(self.row(True,0,'20261207'),self.bar(9)),(None,None,'unknown'))
        with self.assertRaises(ValueError):t_targets(self.row(True,0),dict(self.bar(9),open=11))
    def test_maturity_excludes_month_start_or_later_result(self):
        d=np.array(['20260929','20260930','20261008','20261010'])
        known=np.array(['20260930','20261009','20261012','20260930'])
        self.assertEqual(train_mask(d,known,'20261009').tolist(),[True,False,False,False])
    def test_correction_is_centered_downside_weighted_and_preserves_baseline(self):
        def f(offset,coef):return dict(columns=[0],mu=[0],mean=offset,coef=[coef])
        mat=np.array([[-1.],[1.]])
        base,new,delta,raw=scored(mat,f(.8,0.),f(.25,0.),f(-.03,.01),[-.01,.10])
        np.testing.assert_allclose(base,[.014,.014])
        np.testing.assert_allclose(delta,[-.003,.003]);np.testing.assert_allclose(new,base+delta)
        np.testing.assert_allclose(raw,[-.04,-.02])
    def test_unrealized_actual_exits_never_count_auxiliary_as_actual(self):
        d='20261201';r={'old':{d:['A','B']},'new':{d:['A','C']}}
        z={(d,c):dict(net=(None if c=='B' else .4),seat=-.01,signed=-.01,status='unsealed') for c in 'ABC'}
        q=compare([d],r,z,'old','new')
        self.assertEqual(q['exit_1301']['paired_complete_dates'],0)
        self.assertEqual(q['identified_changed_net_delta']['n'],0)
        self.assertEqual(q['T_loss_per_seat']['paired_complete_dates'],1)
