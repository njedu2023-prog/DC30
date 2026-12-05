import importlib.util
import unittest
from pathlib import Path
p=Path(__file__).resolve().parents[1]/'scripts/report_rankings.py'
s=importlib.util.spec_from_file_location('report_rankings',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class ReportTest(unittest.TestCase):
    def test_pending_is_not_a_loss(self):
        g={'20260101':[dict(r=i,fill_label=f,fill_known_date=fd,net_return=a,exit_date=ed,promotion_label=None,promotion_known_date=None) for i,f,fd,a,ed in [(1,1,'20260102',.10,'20260103'),(2,0,'20260102',None,None),(3,1,'20260102',-.30,'20260106'),(4,None,None,None,None)]]}
        r=m.measures(g,lambda v:True,'20260105');self.assertEqual((r['closed'],r['no_fill'],r['pending_entry'],r['pending_exit']),(1,1,1,1));self.assertAlmostEqual(r['realized_per_resolved_slot'],.05)
        self.assertAlmostEqual(r['mean_closed'],.10);self.assertAlmostEqual(r['lift_vs_matched_random'],0)
    def test_same_day_random_weights(self):
        def v(i,x):return dict(rank=i,fill_label=1,fill_known_date='20260101',net_return=x,exit_date='20260102',promotion_label=0,promotion_known_date='20260101')
        g={'1':[v(1,.1),v(2,.3)],'2':[v(1,-.4)]};r=m.measures(g,lambda t:t['rank']==1,'20260105')
        self.assertAlmostEqual(r['matched_random_mean_closed'],-.1);self.assertAlmostEqual(r['mean_closed'],-.15)

    def test_report_distinguishes_trade_plan_and_training_target(self):
        self.assertEqual(m.displayed_exit({'U':'20261207','profit_model_target_exit_clock':'10:00'}),
                         ['13:01','Asia/Shanghai','13:02','10:00'])
        self.assertEqual(m.displayed_exit({'U':'20261204'})[0],'10:00')
        self.assertEqual(m.displayed_exit({}),[None,None,None,'未标注'])
    def test_new_exit_income_requires_dated_clock_evidence(self):
        row={'U':'20261207','net_return':.03,'exit_date':'20261207'}
        self.assertIsNone(m.published_return(row,'20261207'))
        self.assertIsNone(m.published_return(dict(row,exit_date='20261204'),'20261207'))
        row.update(planned_exit_clock='10:00',exit_bar_end='10:01')
        self.assertIsNone(m.published_return(row,'20261207'))
        row.update(planned_exit_clock='13:01',exit_bar_end='13:02')
        self.assertEqual(m.published_return(row,'20261207'),.03)
        self.assertIsNone(m.published_return(row,'20261204'))
