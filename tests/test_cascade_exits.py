import json
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
import tempfile
import unittest

from cascade.daily import save
from cascade.exits import build_exit_report, refresh_exit_reports
from cascade.publish import ALLOWED


class Quotes:
    def __init__(self):
        self.t, self.u = "20261202", "20261203"
        self.fills = {}
        self.sales = {}
        self.queried = []
        self.blob = '0' * 40

    def schedule(self, d):
        return self.t, self.u

    def entry(self, day, code):
        self.queried.append(("entry", day, code))
        return self.fills.get(code, dict(state="FILLED", price=D("10"), close=D("11"), upper=D("12")))

    def exit(self, day, code, clock):
        self.queried.append(("exit", day, code, clock))
        return self.sales.get(code, dict(state="SOLD", price=D("12"), reference=D("11"), close=D("12"),
                                         bar_end="13:02:00", reason="VERIFIED_MINUTE_PROXY"))

    def evidence(self, d, c, minutes):
        return {d + "/" + c: self.blob}


class ExitTests(unittest.TestCase):
    def setUp(self):
        self.quotes = Quotes()
        self.day = dict(D="20261201", T="20261202", U="20261203", status="BACKTEST", exit_clock="13:01",
                        rows=[dict(code=f"600{i:03}.SH", profit_rank=i+1) for i in range(12)])
        self.sha = dict(upstream_sha="a" * 40, archive_sha="b" * 40)

    def report(self, as_of="20261206"):
        return build_exit_report(self.day, self.quotes, as_of, **self.sha)

    def test_all_rows_including_rank_12_frozen_and_forward(self):
        before = deepcopy(self.day)
        for status in ("BACKTEST", "READY"):
            self.day["status"] = status
            r = self.report()
            self.assertEqual([x["code"] for x in r["rows"]], [x["code"] for x in before["rows"]])
            self.assertEqual(len(r["rows"]), 12)
            self.assertEqual(r["exit_clock"], "13:01")
            self.assertEqual(r["round_trip_cost"], .0045)
            self.assertEqual(r["rows"][-1]["net_return"], .1955)
            self.assertEqual((r["rows"][-1]["sell_time"], r["rows"][-1]["bar_end"]), ("13:01:00", "13:02:00"))
            self.assertTrue(all(q[3] == "13:01" for q in self.quotes.queried if q[0] == "exit"))
        self.day["status"] = before["status"]
        self.assertEqual(self.day, before)

    def test_legacy_clock_and_corporate_action(self):
        c = self.day["rows"][0]["code"]
        self.day["exit_clock"] = "10:00"
        self.quotes.sales[c] = dict(state="SOLD", reason="VERIFIED_MINUTE_PROXY", price=D("5.2"),
                                    reference=D("5.5"), close=D("5.3"), bar_end="10:01:00")
        row = self.report()["rows"][0]
        self.assertEqual(row["reference_multiplier"], 2)
        self.assertEqual(row["net_return"], .0355)
        self.assertIn(("exit", self.day["U"], c, "10:00"), self.quotes.queried)

    def test_distinguishes_maturity_status_without_probing_future(self):
        cs = [r["code"] for r in self.day["rows"]]
        self.assertTrue(all(r["status"] == "PENDING" and r["net_return"] is None
                            for r in self.report(self.day["D"])["rows"]))
        self.assertEqual(self.quotes.queried, [])
        self.quotes.fills[cs[0]] = dict(state="NO_FILL", reason="OPEN_AT_UPPER_LIMIT")
        self.quotes.fills[cs[1]] = dict(state="UNKNOWN", reason="ENTRY_EVIDENCE_MISSING")
        self.quotes.sales[cs[2]] = dict(state="BLOCKED", reason="ALL_DAY_AT_LOWER_LIMIT")
        self.quotes.sales[cs[3]] = dict(state="UNKNOWN", reason="MINUTE_GAP")
        stages = self.report(self.day["T"])["rows"]
        self.assertEqual([r["status"] for r in stages[:3]], ["NO_FILL","ENTRY_UNKNOWN","PENDING"])
        self.assertFalse(any(q[0] == "exit" for q in self.quotes.queried))
        rows = self.report()["rows"]
        self.assertEqual([r["status"] for r in rows[:4]], ["NO_FILL","ENTRY_UNKNOWN","DEFERRED","EXIT_UNKNOWN"])
        self.assertTrue(all(r["net_return"] is None for r in rows[:4]))
        self.assertTrue(all(q[1] == self.day["U"] for q in self.quotes.queried if q[0] == "exit"))

    def test_only_use_verified_calendar(self):
        self.day["U"] = None
        self.assertEqual(self.report()["U"], "20261203")
        self.day["U"] = "20261204"
        self.assertTrue(all(r["status"] == "CALENDAR_PENDING" for r in self.report()["rows"]))
        self.quotes.u = None
        self.assertTrue(all(r["net_return"] is None for r in self.report()["rows"]))

    def test_new_rule_updates_open_frozen_list_by_planned_exit_date(self):
        self.quotes.t, self.quotes.u = "20261211", "20261214"
        self.day.update(D="20261210", T=self.quotes.t, U=self.quotes.u, forward=True, status="READY")
        c = self.day["rows"][0]["code"]
        self.quotes.sales[c] = dict(state="SOLD", price=D("12"), reference=D("11"), close=D("12"),
                                    bar_end="10:20:00", reason="VERIFIED_MINUTE_PROXY")
        report = self.report("20261214")
        self.assertEqual((report["exit_clock"], report["rows"][0]["sell_time"]), ("10:19", "10:19:00"))
        self.assertEqual(self.day["exit_clock"], "13:01")
        self.assertTrue(all(x[3] == "10:19" for x in self.quotes.queried if x[0] == "exit"))

    def test_recompute_new_evidence_only_and_allowlist(self):
        d = self.day["D"]
        self.assertIsNotNone(ALLOWED.fullmatch(f'docs/data/exits/{d}.json'))
        self.assertIsNone(ALLOWED.fullmatch('docs/data/exits/../../bad.json'))
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "exits" / (d+".json")
            refresh = lambda as_of: refresh_exit_reports([self.day], self.quotes, as_of, t, save=save, **self.sha)
            refresh(d)
            self.assertTrue(all(r["status"]=="PENDING" for r in json.loads(f.read_bytes())["rows"]))
            refresh("20261206")
            r = f.read_bytes()
            self.assertTrue(all(x["status"]=="SETTLED" for x in json.loads(r)["rows"]))
            self.quotes.queried.clear()
            refresh("20261207")
            self.assertEqual(self.quotes.queried, [])
            self.assertEqual(f.read_bytes(), r)
            self.quotes.blob = "1" * 40
            refresh("20261207")
            self.assertNotEqual(f.read_bytes(), r)
