"""The path column describes observed board-to-board changes, including missing evidence."""
import copy
import csv
import hashlib
import io
import unittest

from cascade.paths import build_report, classify


D, T, U = "20261204", "20261207", "20261208"
A, B, C, E = "600001.SH", "600002.SH", "600003.SH", "600004.SH"
HEAD = "d" * 40
BASE = dict(gap=.02, first=55, opens=2, seal=.12)


class Raw:
    head = HEAD

    def __init__(self):
        self.data, self.index, self.reads = {}, {}, []

    def write(self, d, filename, rows):
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        raw = out.getvalue().encode("utf-8-sig")
        key = f"data/raw/{d[:4]}/{d}/{filename}.csv"
        self.data[key] = raw
        self.index[key] = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest()

    def read(self, key):
        self.reads.append(key)
        return self.data.get(key)


def fixture():
    raw = Raw()
    rows = [dict(code=c, name=c, promotion_rank=i, profit_rank=5-i) for i, c in enumerate((C, B, A, E), 1)]
    day = dict(D=D, T=T, U=U, status="READY", pool_size=4, upstream_sha=HEAD, rows=rows)
    for d in (D, T):
        daily, limits, details = [], [], []
        ref = 10 if d == D else 11
        cap, floor = round(ref*1.1, 2), round(ref*.9, 2)
        for c in (A, B, C, E):
            if d == T and c == E:  # no verified T bar, even though that stock traded on D
                continue
            won = d == D or c != B
            close = cap if won else ref
            op = ref if d == D else round(ref*1.05, 2)
            daily.append(dict(ts_code=c, trade_date=d, open=op, high=cap, low=ref,
                              close=close, pre_close=ref, change=round(close-ref, 2),
                              pct_chg=round((close/ref-1)*100, 3), vol=6000, amount=1000))
            limits.append(dict(ts_code=c, trade_date=d, up_limit=cap, down_limit=floor))
            if won:
                # Flat seal ratio; open gap, earlier seal and fewer reopens all strengthen.
                details.append(dict(ts_code=c, trade_date=d, name=c, limit_type="U", close=cap,
                                    up_limit=cap, down_limit=floor, first_time="104000" if d == D else "100000",
                                    last_time="110000", open_times=2 if d == D else 0,
                                    amount=1000000, fd_amount="" if d == T and c == C else 100000,
                                    limit_times=1 if d == D else 2, industry="测试行业"))
        raw.write(d, "daily", daily)
        raw.write(d, "stk_limit", limits)
        raw.write(d, "limit_list_d", details)
        if d == D:
            raw.write(d, "stock_basic", [dict(ts_code=c, name=c, market="主板", industry="测试行业",
                                             list_date="20000101") for c in (A, B, C, E)])
    return day, raw


class PathTests(unittest.TestCase):
    def test_regime_and_counts(self):
        for changes, want in [
            ({}, ("LIMITED", 0, 0, 4)),
            (dict(gap=.07), ("LIMITED", 1, 0, 4)),
            (dict(gap=.07, first=15, opens=0), ("UP", 3, 0, 4)),
            (dict(gap=-.02, seal=.05), ("DOWN", 0, 2, 4)),
            (dict(first=25, opens=4), ("MIXED", 1, 1, 4)),
            (dict(first=25, gap=.025), ("BOUNDARY", None, None, 4)),
            (dict(gap=None), ("UNKNOWN", None, None, 3)),
            (dict(first=None, seal=None), ("UNKNOWN", None, None, 2)),
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(classify(BASE, dict(BASE, **changes)), want)

    def test_before_t_only_baseline(self):
        day, raw = fixture()
        initial = copy.deepcopy(day)
        report = build_report(day, raw, "20261206")
        self.assertEqual({r["code"] for r in report["rows"]}, {A, B, C, E})
        self.assertTrue(all(r["label"] == "BASELINE" and r["up"] is None and r["down"] is None
                            for r in report["rows"]))
        self.assertTrue(raw.reads)
        self.assertTrue(all(f"/{D}/" in k for k in raw.reads), raw.reads)
        self.assertEqual(initial, day)

    def test_cached_baseline_advances_only_when_t_is_observable(self):
        day, raw = fixture()
        initial = build_report(day, raw, D)
        raw.reads.clear()
        same = build_report(day, raw, "20261206", previous=initial)
        self.assertEqual(same["rows"], initial["rows"])
        observed = build_report(day, raw, T, previous=same)
        self.assertTrue(any(r["label"] == "UP" for r in observed["rows"]))
        self.assertTrue(all(r["label"] == "BASELINE" for r in initial["rows"]))

    def test_empty_frozen_pool_and_invalid_dates(self):
        day, raw = fixture()
        day.update(rows=[], pool_size=0, status="EMPTY")
        self.assertEqual(build_report(day, raw, D)["rows"], [])
        self.assertEqual(raw.reads, [])
        with self.assertRaises(ValueError):
            build_report(dict(day, T=D), raw, D)

    def test_seal_alias_fallback_and_yuan_denominator(self):
        day, raw = fixture()
        key = f"data/raw/2026/{T}/limit_list_d.csv"
        source_rows = list(csv.DictReader(io.StringIO(raw.data[key].decode("utf-8-sig"))))
        for seal, fd, expected in [
            (20000, 100000, ("MIXED", 3, 1, 4)),
            ("", 100000, ("UP", 3, 0, 4)),
            (0, 0, ("UNKNOWN", None, None, 3)),
            (0, 100000, ("UNKNOWN", None, None, 3)),
        ]:
            with self.subTest(seal=seal, fd=fd):
                # Detail amount missing -> daily.amount 1000 thousand CNY, hence denominator 1,000,000.
                rows = [dict(r, seal_amount=seal, fd_amount=fd, amount="") for r in source_rows]
                raw.write(T, "limit_list_d", rows)
                row = next(r for r in build_report(day, raw, T)["rows"] if r["code"] == A)
                self.assertEqual(tuple(row[k] for k in ("label", "up", "down", "known")), expected)

    def test_duplicate_detail_or_absent_industry_remain_unverified(self):
        day, raw = fixture()
        key = f"data/raw/2026/{T}/limit_list_d.csv"
        details = list(csv.DictReader(io.StringIO(raw.data[key].decode("utf-8-sig"))))
        raw.write(T, "limit_list_d", details+[dict(details[0], open_times=5)])
        raw.write(D, "stock_basic", [dict(ts_code=c, industry="--") for c in (A,B,C,E)])
        row = next(r for r in build_report(day, raw, T)["rows"] if r["code"] == A)
        self.assertIsNone(row["industry"])
        self.assertEqual((row["label"], row["up"], row["down"], row["known"]), ("UNKNOWN", None, None, 1))

    def test_second_board_broken_and_unverified_remain_distinct(self):
        day, raw = fixture()
        initial = copy.deepcopy(day)
        report = build_report(day, raw, T)
        by_code = {r["code"]: r for r in report["rows"]}
        self.assertEqual(len(by_code), 4)
        for c, expected in [(A, "UP"), (B, "BROKEN"), (C, "UNKNOWN"), (E, "UNKNOWN")]:
            self.assertEqual(by_code[c]["label"], expected, by_code[c])
            self.assertEqual(by_code[c]["industry"], "测试行业")
        self.assertEqual((by_code[A]["up"], by_code[A]["down"], by_code[A]["known"]), (3, 0, 4))
        for c in (B, C, E):
            self.assertIsNone(by_code[c]["up"])
            self.assertIsNone(by_code[c]["down"])
        self.assertEqual(by_code[C]["known"], 3)
        self.assertEqual(initial, day)
        self.assertTrue(all(f"/{D}/" in k or f"/{T}/" in k for k in raw.reads), raw.reads)


if __name__ == "__main__":
    unittest.main()
