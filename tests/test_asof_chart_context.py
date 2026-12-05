import datetime as dt
import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from asof_chart_context import Upstream, BJ, RESOLVER, RESOLVER_PATH, missed, verify


class ChartTests(unittest.TestCase):
    def test_choose_first_parent_cutoff(self):
        u=Upstream.__new__(Upstream)
        def stamp(d):return int(dt.datetime.fromisoformat(d).replace(tzinfo=BJ).timestamp())
        u.hist=[('late',stamp('2026-12-05 00:00:00')),('visible',stamp('2026-12-04 23:59:59'))]
        self.assertEqual(u.choose('20261204'),'visible')
    def test_hash_validation(self):
        b=b'a';sha=hashlib.sha1(b'blob 1\0a').hexdigest()
        self.assertTrue(verify(b,sha));self.assertFalse(verify(b'b',sha))
    def test_calendar_backward_resolution_at_0114_covers_prior_natural_day(self):
        prev='20260930';nxt='20261008';gap=missed(prev,nxt)
        self.assertEqual(gap,['20261001','20261002','20261005','20261006','20261007'])
        p='data/raw/2026/20260930/_meta.json'
        src=json.dumps(dict(resolved_trade_date=prev,requested_trade_date=None,generated_at_bj='2026-10-08 01:14:05')).encode()
        u=Upstream.__new__(Upstream);u.load=lambda c,path,sha:src if path==p else b'code'
        u.tree=lambda c,*paths:{p:'blob',RESOLVER_PATH:RESOLVER}
        stamp=dt.datetime(2026,10,8,1,20,tzinfo=BJ)
        u.hist=[('c',stamp.timestamp())]
        res=u.attested_calendar('dcommit',prev,nxt,gap,{p:'blob'},stamp)
        self.assertEqual(res['calendar_target'],'20261007')
        u.tree=lambda c,*paths:{p:'blob',RESOLVER_PATH:'unreviewed'}
        self.assertIsNone(u.attested_calendar('dcommit',prev,nxt,gap,{p:'blob'},stamp))
    def test_no_artificial_weekdays_for_weekend(self):
        self.assertEqual(missed('20261127','20261130'),[])

if __name__=='__main__':unittest.main()
