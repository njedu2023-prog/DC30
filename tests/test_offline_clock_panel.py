import unittest
from scripts.build_offline_clock_panel import day_path,LATER,CLOCKS
class TestExitClocks(unittest.TestCase):
    def setUp(self):
        self.s=dict(open=10,high=12,low=9,close=11);self.l=dict(up_limit=12,down_limit=9)
    def test_minute_open_and_auction(self):
        b={'10:01':dict(vol=100,open=9.5,close=10.8),'14:57':dict(vol=3,open=9,close=10),'14:58':dict(vol=8,open=10,close=10),'15:00':dict(vol=90,open=11,close=11)}
        p=day_path(self.s,self.l,b);self.assertEqual(len(CLOCKS),239)
        self.assertEqual(p['10:00'],('10:00',9.5));self.assertEqual(p['14:56'],('15:00',11))
        self.assertIsNone(p['09:59']);self.assertEqual(p['09:25'],('09:25',10))
    def test_locks_and_missing_auction(self):
        s=dict(open=9,high=9,low=9,close=9)
        self.assertTrue(all(x is LATER for x in day_path(s,self.l,{}).values()))
        self.assertIsNone(day_path(self.s,self.l,{})['15:00'])
        self.assertIs(day_path(self.s,self.l,{'15:00':dict(vol=0,open=11,close=11)})['15:00'],LATER)
        self.assertIsNone(day_path(self.s,self.l,{'15:00':dict(vol=10,open=11,close=9.1)})['15:00'])
    def test_wait_when_zero_and_locked(self):
        p=day_path(self.s,self.l,{'09:31':dict(vol=100,open=9),'09:32':dict(vol=0,open=11),'09:33':dict(vol=80,open=9.6)})
        self.assertEqual(p['09:30'],('09:32',9.6))
if __name__=='__main__':unittest.main()
