"""Point-in-time checks against immutable DC30 cohorts. No network or file writes."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from cascade.forward_training import digest, read
from risk30.outcomes import _clock, outcomes


DATA = Path(__file__).resolve().parents[1] / 'docs/data'


def cohort(d):
    board = read(DATA / 'days' / (d + '.json'))
    days = read(DATA / 'forward-training/index.json')['days']
    entry = next(entry for entry in days if entry['D'] == d)
    entry['revisions'] = [r for r in entry['revisions'] if r['as_of'] <= '20261231']
    return board, entry


class OutcomeTests(TestCase):
    def test_entry_close_and_exit_use_separate_observation_dates(self):
        args = cohort('20261228')
        first = '000555.SZ'
        self.assertIsNone(outcomes(DATA, *args, '20261228')[first]['filled'])
        at_t = outcomes(DATA, *args, '20261229')
        self.assertAlmostEqual(at_t[first]['intraday'], 14.74 / 14.04 - 1)
        self.assertIsNone(at_t[first]['net_return'])
        self.assertIsNone(at_t[first]['overnight'])
        self.assertIs(at_t['600135.SH']['filled'], False)
        self.assertIsNone(at_t['600135.SH']['net_fen'])
        sale = outcomes(DATA, *args, '20261230', upper={first: '15.55'})[first]
        self.assertEqual((sale['entry_known'], sale['close_known'], sale['exit_known']),
                         ('20261229', '20261229', '20261230'))
        self.assertAlmostEqual(sale['overnight'], 14.88 / 14.74 - 1)
        self.assertEqual((sale['qty'], sale['net_fen']), (6400, 497165))

    def test_u_clock_overrides_old_board_and_missing_minute_stays_unknown(self):
        board, entry = cohort('20261210')
        self.assertEqual(board['exit_clock'], '13:01')
        row = outcomes(DATA, board, entry, '20261214')['002199.SZ']
        self.assertEqual(row['sell_time'], '10:19:00')
        self.assertFalse(_clock('20261214', '20261214', '10:18:00', '10:19:00'))
        self.assertFalse(_clock('20261214', '20261214', '10:19:00', '10:21:00'))
        self.assertFalse(_clock('20261211', '20261211', '10:19:00', '10:20:00'))
        self.assertTrue(_clock('20261211', '20261211', '13:01:00', '13:02:00'))
        missing = outcomes(DATA, *cohort('20261218'), '20261231')['603360.SH']
        self.assertTrue(missing['filled'])
        self.assertIsNone(missing['net_return'])
        self.assertIsNone(missing['exit_known'])

    def test_deferred_result_waits_for_roll_and_not_later_refresh(self):
        args = cohort('20261223')
        code = '002242.SZ'
        due = outcomes(DATA, *args, '20261225')[code]
        self.assertEqual(due['status'], 'DEFERRED')
        self.assertIsNone(due['sell_date'])
        for cutoff in ('20261228', '20261231'):
            sold = outcomes(DATA, *args, cutoff)[code]
            self.assertEqual((sold['sell_date'], sold['exit_known']), ('20261228', '20261228'))
            self.assertEqual(sold['sell_time'], '09:30:00')
            self.assertAlmostEqual(sold['net_return'], 27.61 / 36 - 1 - .0045)

    def test_reference_adjustment_and_full_pool_amount(self):
        adjusted = outcomes(DATA, *cohort('20261208'), '20261231')['001282.SZ']
        self.assertNotEqual(adjusted['multiplier'], 1)
        self.assertAlmostEqual(adjusted['overnight'], 16.27 / 15.94 - 1)
        args = cohort('20261228')
        code = '603115.SH'  # Outside the ten paper books
        self.assertIsNone(outcomes(DATA, *args, '20261231')[code]['net_fen'])
        result = outcomes(DATA, *args, '20261231', upper={code: '40.17'})[code]
        self.assertEqual((result['qty'], result['net_fen']), (2400, -586717))

    def test_no_future_or_cross_project_revision_and_no_backdating(self):
        board, entry = cohort('20261228')
        rev = entry['revisions'][-1]
        # An observation after midnight is not usable on the previous day.
        rev['observed_at'] = '2026-12-30T16:01:00+00:00'
        self.assertIsNone(outcomes(DATA, board, entry, '20261230')['000555.SZ']['net_return'])
        with self.assertRaises(ValueError):
            outcomes(DATA, board, entry, '20261231')
        with self.assertRaises(ValueError):
            outcomes(DATA, dict(board, upstream_repository='other'), entry, '20261231')

    def test_coherent_revision_without_minute_hash_is_not_exit_proof(self):
        board, entry = cohort('20261228')
        rev = entry['revisions'][-1]
        doc = read(DATA / 'forward-training' / rev['path'])
        code = '000555.SZ'
        row = next(r for r in doc['rows'] if r['code'] == code)
        row['market_evidence']['U'] = {}
        rev['rows_sha256'] = doc['rows_sha256'] = digest(doc['rows'])
        rev['path'] = 'labels/20261228-' + digest(doc)[:20] + '.json'
        path = DATA / 'forward-training' / rev['path']
        with patch('risk30.outcomes.read', side_effect=lambda p: doc if p == path else read(p)):
            result = outcomes(DATA, board, entry, '20261231')[code]
        self.assertIsNone(result['exit_known'])
        self.assertTrue(result['filled'])

    def test_paper_account_conflict_is_rejected(self):
        args = cohort('20261228')
        ticket = next(t for t in read(DATA / 'ledger.json')['accounts'][0]['trades'] if t['D'] == '20261228')
        with patch('risk30.outcomes._tickets', return_value={'000555.SZ': ticket}):
            with self.assertRaisesRegex(ValueError, 'paper P&L mismatch'):
                outcomes(DATA, *args, '20261231', upper={'000555.SZ': '20'})
