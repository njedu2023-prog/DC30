import unittest
from scripts.export_daily_allrank_returns import stat, status
from scripts.report_daily_allrank_returns import cell

class TestAllRankReturns(unittest.TestCase):
    def test_cash_open_and_delayed_have_distinct_denominators(self):
        g=[dict(filled=f,n10=n,s10=s) for f,n,s in [
            (False,0,'开盘涨停未买'),(True,.10,'已平仓'),(True,-.04,'顺延平仓'),
            (True,None,'持仓待退出'),(None,None,'待买入')]]
        x=stat(g,'10')
        self.assertEqual([x[k] for k in ['candidates','known','closed','cash','unknown','wins','delayed']],[5,3,2,1,2,1,1])
        self.assertAlmostEqual(x['seat_mean'],.02)
        self.assertAlmostEqual(x['closed_mean'],.03)
        self.assertEqual(x['win_rate'],.5)
    def test_unknown_never_printed_as_cash_and_delayed_shows_actual_day(self):
        self.assertEqual(cell({'s13':'待买入','n13':None},'13'),'待买入')
        self.assertIn('2026-12-08',cell({'s13':'顺延平仓','n13':-.15,'e13':'20261208'},'13'))
        with self.assertRaises(ValueError):
            status(False,None,None,'20261208','20261207','T_OPEN_LIMIT_UP','20261204')
        self.assertEqual(status(True,None,None,'20261207','20261204','UNMATURED','20261204'),'持仓待退出')
