import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from cascade.daily import save
from cascade.industries import refresh_industries
from cascade.industry_heat import market, prior_point
from cascade.source import rawkey


def pool(d, rows):
    header = "trade_date,ts_code,limit_type,industry,close,up_limit,limit_times\n"
    return (header + "".join(f"{d},{r}\n" for r in rows)).encode("utf-8-sig")


class HeatTests(unittest.TestCase):
    def test_market_not_just_roster_and_streaks_count_once(self):
        d = "20261230"
        rows = ["000001.SZ,U,电池,9,9,2.0", "600003.SH,U,电池,7,7,",
                "600004.SH,U,软件开发,7,7,1", "000002.SZ,D,金融,3,4,"]
        x = market(pool(d, rows), d)
        self.assertEqual(x["sectors"], [
            dict(name="电池", run=1, pending=1, codes=["000001.SZ","600003.SH"]),
            dict(name="软件开发", run=0, pending=0, codes=["600004.SH"])])
        self.assertEqual(prior_point(d, x, {"软件开发", "金融"})["scores"], {"软件开发": 50})
        self.assertIsNone(prior_point(d, None, set())["scores"])
        for bad in [[], rows + rows[:1], ["000001.SZ,U,,5,5,2"], ["000001.SZ,U,电池,4,5,1"]]:
            with self.assertRaises(ValueError):
                market(pool(d, bad), d)
        with self.assertRaises(ValueError):
            market(pool(d, rows), "20261229")
        # 12.5 rounds to 13, not ties-to-even.
        large = market(pool(d,[f"60000{i}.SH,U,电池,8,8,1" for i in range(8)] + [rows[0].replace("电池","其他")]),d)
        self.assertEqual(prior_point(d,large,{"其他"})["scores"], {"其他":13})

    def test_daily_refresh_date_gaps_and_recovery(self):
        dates = ["20261223", "20261224", "20261225", "20261228", "20261229", "20261230"]
        src = SimpleNamespace(head="a"*40, index={})
        src.read = Mock(side_effect=src.index.__getitem__)
        days = []
        for d in dates:
            src.index[rawkey(d,"stock_basic")] = b"ts_code,industry\n000001.SZ,old\n"
            src.index[rawkey(d,"limit_list_d")] = pool(d, ["000001.SZ,U,电池,9,9,1", "600001.SH,U,电池,6,6,3"])
            days.append(dict(D=d, status="READY", upstream_sha=src.head, rows=[dict(code="000001.SZ")]))
        days[2]["status"]="DATA_PENDING"
        src.index.pop(rawkey(dates[4],"limit_list_d"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"industries"
            def read(i):
                return json.loads((path/(dates[i]+".json")).read_bytes())
            before = deepcopy(days)
            refresh_industries(days[:5],src,tmp,save)
            self.assertIsNone(read(4)["heat"])
            self.assertFalse((path/(dates[2]+".json")).exists())
            src.read.reset_mock()
            refresh_industries(days[::-1],src,tmp,save)
            self.assertEqual(days,before)
            self.assertEqual(src.read.call_count,2)
            report = read(5)
            self.assertEqual(report["rows"][0]["industry"],"old")
            sector, = report["heat"]["sectors"]
            self.assertEqual(len(sector["codes"]),2)
            prior = report["heat"]["prior"]
            self.assertEqual([p["D"] for p in prior],dates[1:5])
            self.assertEqual([p["scores"] for p in prior],[{"电池":100},None,{"电池":100},None])
            days[2]["status"]="READY"
            refresh_industries(days,src,tmp,save)
            self.assertEqual(read(5)["heat"]["prior"][1]["scores"],{"电池":100})
            refresh_industries(days,src,tmp,Mock(side_effect=AssertionError("unnecessary rewrite")))
