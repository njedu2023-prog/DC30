import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from cascade.industries import build_report, refresh_industries
from cascade.source import rawkey


class IndustryTests(unittest.TestCase):
    def setUp(self):
        self.raw = "ts_code,industry\nB, 白酒 \nA,金属\nA,材料\nC,\n".encode("utf-8-sig")
        self.key = rawkey("20261204", "stock_basic")
        self.src = Mock(head="a"*40, index={self.key: "blob"}, path="repo")
        self.src.read.return_value = self.raw
        self.day = dict(D="20261204", upstream_sha=self.src.head, status="READY",
                        rows=[dict(code=c) for c in ("C","B","A","D")])

    def test_matched_missing_duplicate_and_source(self):
        report = build_report(self.day, self.src)
        self.src.read.assert_called_once_with(self.key)
        self.assertEqual(report["rows"], [dict(code=c, industry=x) for c,x in
                                          (("C",None), ("B","白酒"), ("A",None), ("D",None))])
        self.assertEqual(set(report), {"D", "rows", "upstream_sha", "source_blob"})
        self.assertEqual(report["source_blob"], hashlib.sha1(b"blob "+str(len(self.raw)).encode()+b"\0"+self.raw).hexdigest())
        self.assertIs(build_report(self.day, self.src, report), report)
        self.assertEqual(self.src.read.call_count, 1)

    def test_missing_file_keeps_all_tickers(self):
        self.src.index = {}
        report = build_report(self.day, self.src)
        self.assertIsNone(report["source_blob"])
        self.assertEqual([r["code"] for r in report["rows"]], [r["code"] for r in self.day["rows"]])
        self.assertTrue(all(r["industry"] is None for r in report["rows"]))
        self.src.read.assert_not_called()

    def test_replay_reads_frozen_ref_never_current(self):
        self.day["upstream_sha"] = "f"*40
        with patch("cascade.industries.s.git", return_value=self.raw) as git:
            report = build_report(self.day, self.src)
        git.assert_called_once_with(self.src.path, "show", self.day["upstream_sha"]+":"+self.key)
        self.src.read.assert_not_called()
        self.assertEqual(report["upstream_sha"], self.day["upstream_sha"])

    def test_pending_day_writes_nothing(self):
        save = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            refresh_industries([dict(self.day,status="DATA_PENDING")], self.src, Path(tmp), save)
        save.assert_not_called()
