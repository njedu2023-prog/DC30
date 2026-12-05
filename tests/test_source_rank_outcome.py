import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from source_rank_outcome import label_day, _sell_grid, _daily_file


class Outcomes(unittest.TestCase):
    D='20261201'; T='20261202'; U='20261203'; C='000001.SZ'
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        for d in [self.D,self.T,self.U]:self.day(d).mkdir(parents=True)
        self.daily(self.T);self.daily(self.U)
        self.limit(self.T);self.limit(self.U)
    def day(self,d):
        return self.root/'data'/'raw'/d[:4]/d
    @staticmethod
    def write(p, rows, names):
        p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=names);w.writeheader();w.writerows(rows)
        _daily_file.cache_clear()
    def daily(self,d,**kwargs):
        r=dict(ts_code=self.C,trade_date=d,open=10,low=8,high=12,close=10,pre_close=10,vol=100,amount=1000)
        r.update(kwargs);self.write(self.day(d)/'daily.csv',[r],list(r))
    def limit(self,d,**kwargs):
        r=dict(ts_code=self.C,trade_date=d,up_limit=11,down_limit=9)
        r.update(kwargs);self.write(self.day(d)/'stk_limit.csv',[r],list(r))
    def bars(self,a):
        fields=['ts_code','trade_time','open','high','low','close','vol']
        r=[dict(ts_code=self.C,trade_time='2026-12-03 '+t,open=p,high=p,low=p,close=p,vol=v) for t,p,v in a]
        self.write(self.day(self.U)/'minute'/'1min'/(self.C+'.csv'),r,fields)
    def label(self,**kwargs):
        return label_day(self.root,self.D,[self.C],**kwargs)[self.C]
    def test_first_sell_minute_even_reverse_order(self):
        self.bars([('13:03:00',11,5),('13:02:00',10.4,1),('13:01:00',9.1,1)])
        o=self.label();self.assertEqual(o['status'],'CLOSED')
        self.assertAlmostEqual(o['slot_return'],.0355);self.assertEqual(o['known_date'],self.U)
        self.assertEqual(o['exit_time'],'13:02:00')
    def test_missing_minute_not_deferred(self):
        self.bars([('13:03:00',10.4,1)])
        o=self.label();self.assertEqual(o['status'],'U_MINUTE_GAP');self.assertIsNone(o['slot_return'])
    def test_explicit_zero_volume_and_limit_bound_can_defer(self):
        self.bars([('13:02:00',10.2,0),('13:03:00',9,1),('13:04:00',9.3,2)])
        self.assertEqual(self.label()['exit_time'],'13:04:00')
    def test_duplicate_bar_unknown(self):
        self.bars([('13:02:00',10,1),('13:02:00',10.2,1)])
        self.assertIsNone(self.label()['slot_return'])
    def test_bad_bar_not_an_execution(self):
        self.bars([('13:02:00',8,3)])
        self.assertEqual(self.label()['status'],'U_MINUTE_INVALID')
    def test_default_ignores_morning_and_previous_minute(self):
        self.bars([('10:01:00',10.9,1),('13:01:00',10.8,1)])
        r=self.label()
        self.assertEqual((r['status'],r['exit_price']),('U_MINUTE_GAP',None))
        self.assertEqual((r['planned_exit_clock'],r['first_exit_bar_end'],r['exit_timezone']),
                         ('13:01','13:02','Asia/Shanghai'))
        self.bars([('10:01:00',10.9,1),('13:01:00',10.8,1),('13:02:00',10.4,1)])
        r=self.label()
        self.assertEqual((r['exit_price'],r['exit_bar_end'],r['exit_time']),(10.4,'13:02:00','13:02:00'))
    def test_legacy_replay_and_dated_policy(self):
        self.bars([('10:01:00',10.2,1),('13:02:00',10.4,1)])
        for clock in ['10:00','by-exit-date']:
            r=self.label(exit_clock=clock)
            self.assertEqual((r['planned_exit_clock'],r['first_exit_bar_end'],r['exit_price']),('10:00','10:01',10.2))
        r=self.label(exit_clock='by-exit-date',calendar=[self.D,self.T])
        self.assertIsNone(r['planned_exit_clock']);self.assertIsNone(r['slot_return'])
        with self.assertRaises(ValueError): self.label(exit_clock='12:15')
    def test_dated_policy_uses_planned_exit_not_signal_date(self):
        # Thursday's ranking, Friday purchase, first Monday under the new policy.
        ds=['20261203','20261204','20261207']
        for d in ds[1:]: self.daily(d);self.limit(d)
        p=self.day(ds[-1])/'minute'/'1min'/(self.C+'.csv')
        rs=[dict(ts_code=self.C,trade_time='2026-12-07 '+tm,open=px,high=px,low=px,close=px,vol=1)
            for tm,px in [('10:01:00',10.2),('13:02:00',10.4)]]
        self.write(p,rs,list(rs[0]))
        r=label_day(self.root,ds[0],[self.C],calendar=ds,exit_clock='by-exit-date')[self.C]
        self.assertEqual((r['planned_exit_clock'],r['first_exit_bar_end'],r['exit_price']),('13:01','13:02',10.4))
    def test_legacy_lunch_and_no_allocated_later_sale(self):
        self.bars([(t,9 if t<'13:01:00' else 9.4,1) for t in _sell_grid('10:00')])
        self.assertEqual(self.label(exit_clock='10:00')['exit_time'],'13:01:00')
    def test_afternoon_can_defer_to_verified_closing_match(self):
        grid=list(_sell_grid())
        self.assertEqual(grid[0],'13:02:00');self.assertEqual(grid[-2:],['14:57:00','15:00:00'])
        self.bars([(t,9,10) for t in grid[:-1]]+[('14:58:00',10.9,1),('14:59:00',10.8,1)])
        self.assertEqual(self.label()['status'],'U_MINUTE_GAP')
        self.bars([(t,9,10) for t in grid[:-1]]+[('15:00:00',10.5,2)])
        self.assertEqual(self.label()['status'],'U_CLOSING_AUCTION_UNVERIFIED')
        self.bars([(t,9,10) for t in grid[:-1]]+[('15:00:00',10,2)])
        self.assertEqual((self.label()['exit_time'],self.label()['exit_price']),('15:00:00',10))
        self.daily(self.U,close=9);self.bars([(t,9,10) for t in grid])
        self.assertEqual(self.label()['status'],'U_NO_VERIFIED_EXIT_THROUGH_CLOSE')
    def test_adjustment_bridge(self):
        self.daily(self.U,pre_close=5,low=4.5,high=5.5)
        self.limit(self.U,up_limit=5.5,down_limit=4.5)
        self.bars([('13:02:00',5.2,1)])
        self.assertEqual(self.label()['reference_multiplier'],2)
        self.assertAlmostEqual(self.label()['slot_return'],.0355)
    def test_reconstruct_unique_U_reference_only_when_both_limits_match(self):
        self.daily(self.U,pre_close='',close=10.4,pct_chg='4.0000')
        self.bars([('13:02:00',10.4,1)])
        out=self.label()
        self.assertEqual(out['reference_origin'],'inferred_unique_cent_and_limit_pair')
        self.assertAlmostEqual(out['slot_return'],.0355)
        self.limit(self.U,down_limit=9.01)
        out=self.label();self.assertIsNone(out['slot_return'])
        self.assertEqual(out['status'],'U_REFERENCE_UNKNOWN')
        self.assertEqual(out['reference_origin'],'rejected_unmatched_limit_pair')

    def test_unverifiable_return_is_not_rounded_into_a_quote(self):
        self.daily(self.U,pre_close='',close=10.4,pct_chg=4.05432)
        self.bars([('13:02:00',10.4,1)])
        self.assertEqual(self.label()['status'],'U_REFERENCE_UNKNOWN')

    def test_documented_nonfills_are_zero_known_T(self):
        self.daily(self.T,open=11);o=self.label()
        self.assertEqual((o['status'],o['slot_return'],o['known_date']),('T_OPEN_LIMIT_UP',0,self.T))
        self.daily(self.T,vol=0,amount=0);self.assertEqual(self.label()['status'],'T_CONFIRMED_ZERO_VOLUME')
    def test_empty_daily_absent_and_ambiguous_are_unknown(self):
        self.daily(self.T,vol=0,amount=1);self.assertIsNone(self.label()['slot_return'])
        self.daily(self.T,trade_date='20261207');self.assertEqual(self.label()['status'],'T_DAILY_UNKNOWN')
    def test_gaps_and_asof(self):
        self.bars([('13:02:00',10.2,1)]);self.assertIsNone(self.label(asof=self.T)['slot_return'])
        r=label_day(self.root,'20261130',[self.C],calendar=['20261130',self.T,self.U])[self.C]
        self.assertEqual(r['status'],'T_DATE_UNKNOWN')
        r=label_day(self.root,'20261130',[self.C],calendar=['20261130',self.T,self.U],calendar_verified=True)[self.C]
        self.assertEqual(r['status'],'CLOSED')
    def test_missing_file_preserves_all_keys(self):
        (self.day(self.U)/'stk_limit.csv').unlink()
        o=label_day(self.root/'data'/'raw',self.D,[self.C,'999999.SZ'])
        self.assertEqual(set(o),{self.C,'999999.SZ'});self.assertIsNone(o[self.C]['slot_return'])
    def test_no_T_data_before_asof(self):
        self.daily(self.T,open=11)
        self.assertIsNone(self.label(asof=self.D)['slot_return'])


if __name__=='__main__': unittest.main()
