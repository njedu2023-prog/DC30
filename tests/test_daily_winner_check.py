import itertools
import math
import unittest

from scripts import daily_winner_check as w


class WinnerCheckTests(unittest.TestCase):
    def test_random_from_whole_pool_matches_enumeration(self):
        for n in range(1,12):
            for h in range(n+1):
                for k in range(min(n,2)+1):
                    picks=list(itertools.combinations(range(n),k))
                    exact=sum(any(i<h for i in p) for p in picks)/len(picks)
                    self.assertAlmostEqual(w.random_hit(n,h,k),exact)

    def test_ties_and_no_fill_stays_in_pool_and_picks(self):
        rows=[('X',1,'no_fill',None),('Y',.1,'closed',.5),('Z',-.1,'closed',.5)]
        rows += [(str(i),-i-1,'closed',.1 if i<=1 else -.15) for i in range(9)]
        day=w.daily(rows)  # 11 closed, top 3 enlarged to 4 by a tie
        self.assertTrue(day['eligible']); self.assertEqual(day['nominal_top_fifth'],3)
        self.assertEqual((day['best']['h'],day['top_fifth']['h']),(2,4))
        self.assertEqual(day['best']['hit'],1); self.assertEqual(day['no_fill_picks'],1)
        self.assertAlmostEqual(day['best']['random'],1-math.comb(10,2)/math.comb(12,2))

    def test_score_ties_positive_only_incomplete_and_zero_winner(self):
        t=w.daily([('C',1,'closed',.1),('B',1,'closed',-.1),('A',1,'no_fill',None)])
        self.assertEqual(t['best']['hit'],0)
        zero=w.daily([('B',1,'closed',0)])
        skipped=w.daily([('B',0,'closed',.05)])
        unfinished=w.daily([('A',1,'closed',.1),('X',0,'pending',None)])
        all_unfilled=w.daily([('B',1,'no_fill',None),('A',0,'closed',.2)])
        s=w.summary([t,zero,skipped,unfinished,all_unfilled]); self.assertFalse(zero['eligible'])
        self.assertEqual((s['complete_days'],s['eligible_days'],s['participating_days']),(4,3,2))
        self.assertEqual(s['all_no_signal_days'],1); self.assertEqual(s['all_selected_unfilled_days'],1)
        self.assertEqual(s['best']['hit_days'],0); self.assertEqual(skipped['k'],0)

    def test_quintile_boundary_can_be_negative(self):
        day=w.daily([(str(i),.2 if i==1 else -.1,'closed',.1 if i==0 else -.1*i) for i in range(8)])
        self.assertEqual(day['top_fifth']['h'],2); self.assertEqual(day['top_fifth']['hit'],1)
        self.assertEqual(day['best']['hit'],0)

    def test_strict_keys_and_cutoff(self):
        d='20261201'; k={'date':d,'ts_code':'A'}; trades={**k,'T':'20261202','U':'20261203','exit_date':'20261207','status':'CLOSED','net_return':.1}
        score={**k,'order_score':.1}
        self.assertEqual(w.resolved(trades,'20261204'),('pending',None))
        with self.assertRaises(ValueError): w.joined([score],[],[trades],d,'20261204')
        with self.assertRaises(ValueError): w.joined([score,score],[score],[trades],d,'20261204')
        self.assertFalse(w.daily(w.joined([score],[score],[trades],d,'20261204')[d])['complete'])

    def test_paired_intervals_on_deterministic_identical_selections(self):
        ok=w.daily([('A',1,'closed',.1)]); skip=w.daily([('A',0,'closed',.1)])
        rows=[ok,skip]*20
        s=w.paired_intervals(rows,draws=50)
        for q in w.TARGETS: self.assertEqual(s[q],{'low':0.0,'high':0.0,'valid_draws':50})
        self.assertEqual(w.paired_intervals([skip]),dict.fromkeys(w.TARGETS))

if __name__=='__main__':
    unittest.main()
