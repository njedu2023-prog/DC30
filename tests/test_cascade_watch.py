import datetime as dt
import unittest
from scripts import dc30_watch as watch

D = "20261218"
NEXT = ["20261221", "20261222"]


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 12, 18, 19, 30, tzinfo=watch.BJ)
        self.latest = {"D": "20261217", "status": "READY", "forward": True}
        self.pool = dict(D=D, T=NEXT[0], U=NEXT[1], complete=True, unresolved=[], timing="PRE_ENTRY",
                         captured_at="2026-12-18T19:14:00+08:00")
        self.calls = []
        self.closed = False
        self.active = False

    def read(self, path):
        self.calls.append((self.now, path))
        if "latest.json" in path:
            return self.latest
        if "calendar/20261217" in path:
            return dict(D="20261217", provider="trade_cal", exchange="SSE",
                        days=[dict(cal_date=D, is_open=int(not self.closed))])
        if "/git/ref/" in path:
            return {"object": {"sha": "c" * 40}}
        if "/actions/workflows/" in path:
            return {"workflow_runs": [{"status": "in_progress" if self.active else "completed"}]}
        self.assertTrue(path.endswith("?ref=" + "c" * 40))
        if "/calendar/" in path:
            return dict(D=D, T=NEXT[0], U=NEXT[1], exchange="SSE", provider="trade_cal",
                        days=[dict(cal_date=d, is_open=1) for d in [D] + NEXT])
        self.assertIn("/pools/", path)
        return self.pool

    def sleep(self, seconds):
        self.now += dt.timedelta(seconds=seconds)

    def run_watch(self, check=False):
        return watch.watch(check, lambda: self.now, self.sleep, self.read)

    def test_missed_cron_can_wake_early_but_never_publish_early(self):
        self.now = self.now.replace(hour=18, minute=50)
        self.assertEqual(self.run_watch(), D)
        self.assertEqual(self.calls[0][0].time(), dt.time(19, 30))

    def test_out_of_hours_and_weekend_never_contact_market_or_repository(self):
        for day, hour, minute in [(18, 0, 57), (18, 1, 18), (18, 15, 59), (18, 18, 44),
                                  (18, 20, 10), (19, 19, 30), (20, 19, 45)]:
            self.now = self.now.replace(day=day, hour=hour, minute=minute)
            self.assertIsNone(self.run_watch())
        self.assertFalse(self.calls)

    def test_already_frozen_only_verifies_on_explicit_check(self):
        self.latest["D"] = D
        self.assertIsNone(self.run_watch())
        self.assertEqual(self.run_watch(check=True), D)
        self.latest["status"] = "DATA_PENDING"
        with self.assertRaises(ValueError):
            self.run_watch(check=True)
        self.assertEqual(self.run_watch(), D)

    def test_recheck_missing_or_active_then_stop(self):
        self.pool["complete"] = False
        self.assertIsNone(self.run_watch())
        self.assertEqual(self.now.time(), dt.time(20, 10))
        self.now = self.now.replace(hour=19, minute=55)
        self.pool["complete"] = True
        self.active = True
        self.assertIsNone(self.run_watch())
        self.assertEqual(self.now.time(), dt.time(20, 10))

    def test_dated_receipt_rejects_stale_calendar_and_early_pool(self):
        self.closed = True
        self.assertIsNone(self.run_watch())
        for change in (dict(D="20261217"), dict(T="20261219"), dict(unresolved=["X"]),
                       dict(captured_at="2026-12-18T18:49:59+08:00"), dict(timing="RETROSPECTIVE")):
            previous = self.pool.copy()
            self.pool.update(change)
            self.assertFalse(watch.archive_ready(D, self.read))
            self.pool = previous
