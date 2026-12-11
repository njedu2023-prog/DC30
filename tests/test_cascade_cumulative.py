import unittest

from cascade.shadow_review import cumulative_summary, measure, SIZES


def seat(status, net=None, *, price=None, reason=None, score=.04, share=.1):
    return dict(final_status=status, filled_net=net, entry_price=price, reason=reason,
                score=score, budget_share=share)


def day(d, group, origin='official', pool=None):
    groups = {str(n):measure(group[:n]) for n in SIZES}
    return dict(D=d, pool=measure(group if pool is None else pool),
                origins=dict(base='unavailable', rank4='unavailable', original057=origin, shadow='unavailable'),
                groups=dict(original057=groups, official=groups))


class CumulativeComparison(unittest.TestCase):
    def test_weighted_outcomes_pending_capacity_and_complete_daily_spread(self):
        small = day('20261214',[seat('SETTLED', .12, score=.02, share=1.3)])
        large = day('20261215',[seat('SETTLED', -.04, score=None, share=None),
                                seat('SETTLED', -.01), seat('SETTLED', .02), seat('NO_FILL'),
                                seat('PENDING',price=20), seat('DEFERRED',price=20),
                                seat('PENDING',reason='AWAITING_ENTRY_DAY'), seat('EXIT_UNKNOWN')])
        complete = day('20261216',[seat('NO_FILL')],pool=[seat('NO_FILL'),seat('SETTLED',.04)])
        hist = day('20261207',[seat('SETTLED',.60)],origin='replay')
        data = cumulative_summary([hist,large,small,complete])
        r = data['forward']['10']['original057']
        self.assertEqual((r['days'],r['first'],r['last'],r['n']),(3,'20261214','20261216',10))
        self.assertEqual((r['closed'],r['positive'],r['no_fill'],r['known']),(4,2,2,6))
        self.assertEqual((r['holding'],r['awaiting_entry'],r['unverified'],r['unknown']),(2,1,1,4))
        self.assertAlmostEqual(r['win_rate'],.5)
        self.assertAlmostEqual(r['closed_mean'],.09/4)
        self.assertAlmostEqual(r['known_seat_mean'],.09/6)
        self.assertAlmostEqual(r['realized_equal_budget_cny'],9000)
        self.assertEqual(r['predicted_n'],9)
        self.assertAlmostEqual(r['predicted_mean'],(.02+8*.04)/9)
        self.assertEqual((r['auction_known'],r['auction_below_budget'],r['max_budget_share']),(9,1,1.3))
        self.assertEqual(r['paired_days'],2)
        self.assertAlmostEqual(r['excess'],-.01)
        self.assertEqual(data['replay']['10']['original057']['known'],1)
        self.assertEqual(data['forward']['1']['original057']['n'],3)
        empty = data['forward']['1']['shadow']
        self.assertEqual(empty['days'],0)
        for k in ('win_rate','closed_mean','known_seat_mean','predicted_mean','excess','realized_equal_budget_cny'):
            self.assertIsNone(empty[k])

    def test_latest_observation_replaces_pending_without_adding_a_day(self):
        initial = day('20261214',[seat('DEFERRED',price=15)])
        resolved = day('20261214',[seat('SETTLED', .10)])
        before = cumulative_summary([initial])['forward']['1']['original057']
        after = cumulative_summary([resolved])['forward']['1']['original057']
        self.assertEqual((before['n'],before['holding'],before['closed']),(1,1,0))
        self.assertEqual((after['n'],after['holding'],after['closed'],after['days']),(1,0,1,1))
        self.assertAlmostEqual(after['realized_equal_budget_cny'],10000)
        with self.assertRaisesRegex(ValueError,'duplicate signal date'):
            cumulative_summary([initial,resolved])
