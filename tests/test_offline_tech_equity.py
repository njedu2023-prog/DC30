import unittest
from scripts.offline_tech_equity import replay,closed_segment,equity_stats

CAL=['20251230','20251231','20260102','20260105','20260106','20260107','20260108','20260109']
def seat(c='A',fill=True,ret=0.,ex=None,entry=10):
    return dict(code=c,filled=fill,slot_return=ret,exit_date=ex,entry_price=entry if fill else None)
def batch(i,seats):
    return dict(D=CAL[i],T=CAL[i+1],U=CAL[i+2],seats=seats)
def quote(px=10,prev=10,op=10):
    return dict(close=px,pre_close=prev,open=op)


class EquityTest(unittest.TestCase):
    def test_day_overlap_cash_locked_delayed_sale_and_half_seat(self):
        rows=[batch(0,[seat('A',ret=.2,ex=CAL[3]),seat('B',ret=0.,ex=CAL[2])]),
              batch(1,[seat('C',ret=.1,ex=CAL[3])]),batch(2,[seat('E',ret=0.,ex=CAL[4])])]
        prices={(CAL[1],'A'):quote(),(CAL[1],'B'):quote(),(CAL[2],'A'):quote(),(CAL[2],'C'):quote(),(CAL[3],'E'):quote()}
        v=replay(rows,CAL,CAL[4],prices);p=v['daily']
        self.assertEqual([z['open_notional'] for z in p],[0,.5,.25,.125,0])
        self.assertEqual(v['counts']['deferred_exits'],1)
        self.assertAlmostEqual(v['overall']['end_nav'],1.075)
        self.assertAlmostEqual(v['years']['2026']['return'],.075)
        self.assertEqual(v['asof_open_positions'],[])

    def test_reference_bridge_and_exit_net_once(self):
        rows=[batch(0,[seat('A',ret=.1955,ex=CAL[3])])]
        prices={(CAL[1],'A'):quote(11),(CAL[2],'A'):quote(6,5.5)}
        v=replay(rows,CAL,CAL[3],prices)
        self.assertAlmostEqual(v['daily'][1]['nav'],1.025)
        self.assertAlmostEqual(v['daily'][2]['nav'],1.05)
        self.assertAlmostEqual(v['overall']['end_nav'],1+.25*.1955)
        self.assertAlmostEqual(v['overall']['max_drawdown'],1-v['overall']['end_nav']/1.05)

    def test_missing_mark_can_recover_but_full_drawdown_unknown(self):
        rows=[batch(0,[seat(ex=CAL[2],ret=-.2)])]
        v=replay(rows,CAL,CAL[2],{})
        self.assertIsNone(v['daily'][1]['nav'])
        self.assertAlmostEqual(v['overall']['return'],-.05)
        self.assertIsNone(v['overall']['max_drawdown'])
        self.assertIsNone(closed_segment(rows,CAL,CAL[2],{},set()))

    def test_unsettled_exit_does_not_silently_reuse_cash_or_future_return(self):
        rows=[batch(0,[dict(seat(ret=None),eventual_slot_return=.9)]),batch(1,[seat('B',ex=CAL[3])])]
        p={(CAL[1],'A'):quote(),(CAL[2],'B'):quote()}
        v=replay(rows,CAL,CAL[3],p)
        self.assertEqual(v['blocked_execution']['date'],CAL[2])
        self.assertIsNone(v['overall']['end_nav']);self.assertIsNone(v['overall']['max_drawdown'])
        seg=closed_segment(rows,CAL,CAL[3],p,set())
        self.assertEqual(seg['signal_start'],CAL[1]);self.assertTrue(seg['independent_cash_restart'])

    def test_asof_pending_buy_and_pending_sell_are_distinct(self):
        r=batch(0,[seat(ret=None)])
        later=dict(D=CAL[1],T=None,U=None,seats=[seat('X',fill=None,ret=None)])
        v=replay([r,later],CAL,CAL[1],{(CAL[1],'A'):quote(9)})
        self.assertAlmostEqual(v['overall']['end_nav'],.975)
        self.assertAlmostEqual(v['overall']['max_drawdown'],.025)
        self.assertEqual(v['counts']['pending_entry_seats'],1)
        self.assertEqual(len(v['asof_open_positions']),1)
        self.assertEqual(v['archive_unknown_seats'],[])

    def test_unknown_open_is_not_a_nonfill_and_halt_needs_proof(self):
        rows=[batch(0,[seat(fill=None,ret=None)])]
        self.assertIsNone(replay(rows,CAL,CAL[1],{})['overall']['end_nav'])
        rows=[batch(0,[seat(ex=CAL[3])])]
        q={(CAL[1],'A'):quote()}
        self.assertIsNone(replay(rows,CAL,CAL[2],q)['overall']['end_nav'])
        self.assertEqual(replay(rows,CAL,CAL[2],q,{(CAL[2],'A')})['overall']['end_nav'],1.)
        estimate=replay(rows,CAL,CAL[2],q,estimate_missing_close=True)
        self.assertEqual(estimate['overall']['end_nav'],1.)
        self.assertEqual(estimate['estimated_marks'][0]['date'],CAL[2])

    def test_unfilled_reserve_and_drawdown_from_opening_cash(self):
        rows=[batch(0,[seat('B',fill=False,ret=0),seat('A',ret=-.1,ex=CAL[2])])]
        v=replay(rows,CAL,CAL[2],{(CAL[1],'A'):quote(8)})
        self.assertAlmostEqual(v['daily'][1]['open_notional'],.25)
        self.assertAlmostEqual(v['overall']['max_drawdown'],.05)
        self.assertAlmostEqual((1+v['years']['2025']['return'])*(1+v['years']['2026']['return']),v['overall']['end_nav'])

    def test_early_or_undated_final_sale_rejected(self):
        for day in [None,CAL[1]]:
            with self.assertRaises(ValueError):
                replay([batch(0,[seat(ex=day)])],CAL,CAL[2],{})


if __name__=='__main__':unittest.main()
