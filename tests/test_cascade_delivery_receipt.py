import json
from pathlib import Path
import tempfile
import unittest

from cascade.schedule_guard import prior_sessions_receipt


class PriorSessionsReceipt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.session = '20261218'
        self.day = dict(D='20261217', T=self.session, U='20261221', status='READY', forward=True,
                        rows=[dict(code='600001.SH', profit_rank=1, promotion_rank=1)])
        self.code = self.day['rows'][0]['code']
        self.row = dict(code=self.code, status='PENDING', reason='AWAITING_EXIT_DAY', buy_price=10)
        self.trade = dict(D=self.day['D'], T=self.day['T'], U=self.day['U'], code=self.code,
                          rank=1, status='OPEN', buy_price=10, planned_exit_clock='10:19')
        self.accounts = [dict(rank=1, trades=[self.trade])]
        self.close = dict(D=self.day['D'], T=self.day['T'], as_of=self.session,
                          status='OBSERVED', source_blob='a'*40, changes={self.code: 0.025})
        self.observation = dict(code=self.code, promotion_rank=1, promoted=False)
        self.promotion = dict(as_of=self.session, daily=[dict(D=self.day['D'], T=self.day['T'],
                                                              observations=[self.observation])])
        self.report = dict(D=self.day['D'], T=self.day['T'], U=self.day['U'], as_of=self.session,
                           exit_clock='10:19', ranking_status='READY', rows=[self.row])

    def receipt(self):
        d = self.day['D']
        for name, value in [('days/'+d, self.day), ('t-close/'+d, self.close),
                            ('promotion', self.promotion), ('exits/'+d, self.report)]:
            path = self.out / (name+'.json')
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(value))
        return prior_sessions_receipt(self.out, self.session, self.accounts)

    def test_entry_day_requires_the_frozen_codes_and_current_close_and_promotion(self):
        self.assertTrue(self.receipt()[0])
        self.close['as_of'] = self.day['D']
        self.assertIn('T close', self.receipt()[1])
        self.close['as_of'] = self.session
        self.close['changes'] = {'000001.SZ': 0.025}
        self.assertIn('T close', self.receipt()[1])
        self.close['changes'] = {self.code: 0.025}
        self.promotion['as_of'] = self.day['D']
        self.assertIn('T promotion', self.receipt()[1])
        self.promotion['as_of'] = self.session
        self.observation['promotion_rank'] = 2
        self.assertIn('T promotion', self.receipt()[1])

    def test_valid_entry_with_unknown_promotion_is_stale(self):
        self.close['changes'][self.code] = None
        self.assertIn('T close', self.receipt()[1])
        self.close['changes'][self.code] = 0.025
        self.observation['promoted'] = None
        self.assertIn('T promotion', self.receipt()[1])

    def test_entry_day_accepts_attempted_missing_data_and_detects_pending_orders(self):
        self.close.update(status='MISSING', source_blob=None, changes={self.code: None})
        self.observation['promoted'] = None
        self.row.update(status='ENTRY_UNKNOWN', reason='ENTRY_EVIDENCE_MISSING', buy_price=None)
        self.trade.update(status=self.row['status'], reason=self.row['reason'], buy_price=None)
        self.assertTrue(self.receipt()[0])
        self.trade['status'] = 'PENDING_T'
        self.assertIn('paper rank', self.receipt()[1])
        self.row.update(status='PENDING', reason='AWAITING_ENTRY_DAY')
        self.assertIn('full-pool', self.receipt()[1])

    def test_exit_day_reconciles_settled_blocked_unknown_and_unfilled(self):
        self.session = self.day['U']
        self.row.update(status='SETTLED', reason='VERIFIED_MINUTE_PROXY', sell_date=self.session,
                        bar_end='10:20:00', sell_price=11, net_return=0.0955)
        self.trade.update(status='CLOSED', sell_date=self.session, bar_end='10:20:00', sell_price=11,
                          exit_evidence={self.session: {'minute': 'a'*40}})
        self.assertIn('full-pool', self.receipt()[1])
        self.report['as_of'] = self.session
        self.assertTrue(self.receipt()[0])
        self.row['bar_end'] = self.trade['bar_end'] = '10:19:00'
        self.assertIn('full-pool', self.receipt()[1])
        self.row['bar_end'] = self.trade['bar_end'] = '10:20:00'
        self.trade['sell_date'] = self.day['T']
        self.assertIn('paper rank', self.receipt()[1])
        for row_status, order_status, reason in [('DEFERRED', 'HELD_BLOCKED', 'ALL_DAY_AT_LOWER_LIMIT'),
                                               ('EXIT_UNKNOWN', 'EXIT_UNKNOWN', 'MINUTE_GAP'),
                                               ('NO_FILL', 'NO_FILL', 'OPEN_AT_UPPER_LIMIT'),
                                               ('NO_FILL', 'NO_LOT', 'NO_LOT')]:
            with self.subTest(status=order_status):
                price = 10 if row_status in ('DEFERRED', 'EXIT_UNKNOWN') else None
                self.row = dict(code=self.code, status=row_status, reason=reason, buy_price=price)
                self.report['rows'] = [self.row]
                self.trade.update(status=order_status, reason=reason, buy_price=price, sell_date=None)
                self.assertTrue(self.receipt()[0])
        self.row['status'] = 'PENDING'
        self.row['reason'] = 'AWAITING_EXIT_DAY'
        self.assertIn('full-pool', self.receipt()[1])

    def test_empty_list_has_no_promotion_batch_or_paper_nomination(self):
        self.day.update(status='EMPTY', rows=[])
        self.report.update(ranking_status='EMPTY', rows=[])
        self.close['changes'] = {}
        self.promotion['daily'] = []
        self.accounts[0]['trades'] = []
        self.assertTrue(self.receipt()[0])
