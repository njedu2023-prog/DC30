from unittest import TestCase
from dc30.exit_policy import CURRENT_EXIT_CLOCK, FIRST_BAR_END, first_bar_end, policy_for_exit_date, exit_evidence_matches
from dc30.shadow_v2 import settle

class ExitPolicyTest(TestCase):
    def test_signal_before_switch_can_have_new_exit(self):
        self.assertEqual(policy_for_exit_date('20261204'),'10:00')
        self.assertEqual(policy_for_exit_date('20261207'),'13:01')
        self.assertEqual(policy_for_exit_date('20261211'),'13:01')
        self.assertEqual(policy_for_exit_date('20261214'),CURRENT_EXIT_CLOCK)
        self.assertEqual((CURRENT_EXIT_CLOCK,FIRST_BAR_END),('10:19','10:20'))
        with self.assertRaises(ValueError):policy_for_exit_date('20260230')
        with self.assertRaises(ValueError):first_bar_end('12:05')

    def test_frozen_positions_and_unmarked_legacy_returns(self):
        f=dict(schema='dc30-shadow-v2.1',signal_date='20261203',planned_entry='20261204',planned_exit='20261207',
               rows=[dict(ts_code='A',profit_rank=1,order_score=0.02,eligible_trade=True)])
        e=dict(ts_code='A',date='20261203',T='20261204',U='20261207',fill_label=1,fill_known_date='20261204',
               exit_date='20261207',net_return=.05)
        cases=[({},False),({'planned_exit_clock':'10:00','exit_bar_end':'13:02:00'},False),
               ({'planned_exit_clock':'13:01','exit_bar_end':'13:01:00'},False),
               ({'planned_exit_clock':'13:01','exit_bar_end':'13:02:00'},True),
               ({'planned_exit_clock':'13:01','exit_clock':'13:01:00'},True),
               ({'planned_exit_clock':'13:01','exit_bar_end':'13:02:22'},False),
               ({'planned_exit_clock':'13:01','exit_clock':'14:58'},False),
               ({'planned_exit_clock':'13:01','exit_clock':'15:00'},True)]
        for edit,valid in cases:
            with self.subTest(edit=edit):
                r=settle(f,[dict(e,**edit)],'20261207')
                self.assertEqual(r['planned_exit_clock'],'13:01')
                self.assertEqual(r['rows'][0]['status'],'CLOSED' if valid else 'UNVERIFIED_EXIT_POLICY')
                self.assertEqual(r['known_slots'],int(valid))
        self.assertTrue(exit_evidence_matches(dict(exit_date='20261204'),'20261204'))
        self.assertFalse(exit_evidence_matches(dict(exit_date='20261204'),'20261207'))

    def test_upstream_nested_outcome_settles_only_when_due(self):
        f=dict(schema='dc30-shadow-v2.1',signal_date='20261203',planned_entry='20261204',planned_exit='20261207',
               rows=[dict(ts_code='A',profit_rank=1,order_score=.01,eligible_trade=True)])
        e=dict(ts_code='A',date='20261203',T='20261204',U='20261207',filled=True,
               exit_date='20261207',exit_time='13:02:00',planned_exit_clock='13:01',net_return=-.02)
        panel=dict(ts_code='A',date='20261203',outcome=e)
        self.assertEqual(settle(f,[panel],'20261204')['known_slots'],0)
        self.assertEqual(settle(f,[panel],'20261207')['rows'][0]['net_per_order'],-.02)
