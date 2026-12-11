import csv
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build_source_rank_panel import build_panel, reference, normal_limits, regular_name, ipo_state, make_f
from source_rank_outcome import _daily_file


class Panel(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.raw=self.root/'data'/'raw'
        self.days=['20261201','20261202','20261203','20261204']
        self.cs=['000001.SZ','000002.SZ','000003.SZ','000004.SZ']
        for i,d in enumerate(self.days):
            snap=lambda c:dict(ts_code=c,trade_date=d)
            stocks=[dict(ts_code=c,name=n,market='主板',list_date='20100101') for c,n in zip(self.cs,['甲','乙','*ST丙','丁'])]
            prs=[];limits=[]
            for c in self.cs:
                p=[10,11,10.5,10.6][i]
                if i==0 and c==self.cs[3]:p=11
                ref=[10,10,11,10.5][i]
                op=[10,10.8,10.7,10.6][i]
                if i==2 and c==self.cs[1]:op=12.10
                prs.append(dict(snap(c),open=op,high=max(op,p),low=min(op,p),close=p,vol=100,amount=1000,
                                pre_close='' if i==1 else ref,pct_chg=round((p/ref-1)*100,4)))
                limits.append(dict(snap(c),up_limit=[11,11,12.10,11.55][i],down_limit=[9,9,9.9,9.45][i]))
            self.w(d,'stock_basic.csv',stocks);self.w(d,'daily.csv',prs);self.w(d,'stk_limit.csv',limits)
            self.w(d,'daily_basic.csv',[dict(snap(c),turnover_rate=8) for c in self.cs])
            # Only one first board appears in that optional listing. Both belong.
            self.w(d,'limit_list_d.csv',[dict(snap(self.cs[0]),limit_type='U',close=11,fd_amount=100000,first_time=93000,last_time=100000,open_times=1)])
    def w(self,d,n,rs):
        p=self.raw/d[:4]/d/n;p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('w',newline='',encoding='utf-8-sig') as f:
            w=csv.DictWriter(f,fieldnames=list(rs[0]));w.writeheader();w.writerows(rs)
        _daily_file.cache_clear()
    def runpanel(self,**kw):
        o=self.root/'panel.gz';a=build_panel(self.root,o,self.root/'a.json',start='20261202',end='20261202',**kw)
        with gzip.open(o,'rt') as f:
            return a,{r['ts_code']:r for r in map(json.loads,f)}
    def test_full_pool_with_known_nonfill_and_independent_aux(self):
        audit,x=self.runpanel();self.assertEqual(set(x),set(self.cs[:2]));a,b=(x[c] for c in self.cs[:2])
        self.assertEqual(a['f']['first'],0);self.assertEqual(a['f']['last'],30);self.assertAlmostEqual(a['f']['seal_ratio'],.1)
        self.assertAlmostEqual(a['f']['turnover'],.08);self.assertIsNone(b['f']['seal_ratio'])
        self.assertEqual(a['tech']['pre_close'],10);self.assertIsNone(a['f']['bias60']);self.assertIsNone(a['f']['large_order_net_volume'])
        self.assertEqual(a['outcome']['status'],'U_MINUTE_GAP');self.assertIsNone(a['outcome']['slot_return']);self.assertIsNotNone(a['aux_net'])
        self.assertEqual(a['aux_known_date'],self.days[-1]);self.assertEqual(b['outcome']['slot_return'],0);self.assertIsNone(b['aux_net'])
        self.assertEqual(a['promotion_known_date'],self.days[2]);self.assertEqual(a['promoted'],0)
        self.assertEqual(a['u_limit_known_date'],self.days[3]);self.assertEqual(a['u_closed_at_limit'],0)
        coverage=audit['u_close_limit_coverage_bias'];self.assertEqual(coverage['all_confirmed_D_candidates']['U_close_known'],2)
        self.assertEqual(coverage['T_bought_but_exit_unknown']['all_rows'],1);self.assertEqual(coverage['confirmed_T_nonfills']['all_rows'],1)
        self.assertTrue(audit['dates']['20261202']['pool_complete_under_snapshots'])
        self.assertEqual(audit['counts']['absent_from_confirming_limit_list'],1)
    def test_panel_labels_clock_identity_and_audit(self):
        c=self.cs[0];u=self.days[-1]
        bars=[dict(ts_code=c,trade_time='2026-12-04 '+t,open=10.6,high=10.6,low=10.6,close=10.6,vol=2)
              for t in ['10:01:00','10:20:00','13:02:00']]
        self.w(u,'minute/1min/'+c+'.csv',bars)
        for mode,clk,end in [(None,'10:19','10:20'),('13:01','13:01','13:02'),('10:00','10:00','10:01'),('by-exit-date','10:00','10:01')]:
            audit,rows=self.runpanel(**({'exit_clock':mode} if mode else {}));o=rows[c]['outcome']
            self.assertEqual(audit['exit_clock'],mode or '10:19')
            self.assertTrue(all(r['outcome']['planned_exit_clock']==clk for r in rows.values()))
            self.assertEqual((o['exit_time'],o['first_exit_bar_end']),(end+':00',end))
            self.assertEqual(audit['u_close_limit_coverage_bias']['verified_'+clk.replace(':','')+'_exits']['all_rows'],1)
    def test_absent_prev_not_known_unsealed(self):
        p=self.raw/'2026'/'20261201'/'daily.csv'
        with p.open(encoding='utf-8-sig') as f:r=list(csv.DictReader(f))[1:]
        self.w('20261201','daily.csv',r);a,x=self.runpanel()
        self.assertNotIn(self.cs[0],x);self.assertFalse(a['dates']['20261202']['pool_complete_under_snapshots'])
        self.assertIn([self.cs[0],'PREV_TRADE_OR_LIMIT_UNKNOWN'],a['dates']['20261202']['unresolved'])
    def test_gap_is_not_treated_as_a_predecessor(self):
        p=self.raw/'2026';(p/'20261201').rename(p/'20261130')
        a,x=self.runpanel();self.assertFalse(x);self.assertFalse(a['dates']['20261202']['adjacent_previous'])
    def test_feature_side_ignores_changes_to_future(self):
        _,x=self.runpanel()
        self.w('20261203','daily.csv',[dict(ts_code=self.cs[0],trade_date='20261203',open=5,high=5,low=5,close=5,vol=0,amount=0,pre_close=11)])
        _,y=self.runpanel()
        self.assertEqual(x[self.cs[0]]['tech'],y[self.cs[0]]['tech']);self.assertEqual(x[self.cs[0]]['f'],y[self.cs[0]]['f'])
        self.assertIsNone(y[self.cs[0]]['aux_net'])
    def test_refs_half_up_and_names(self):
        self.assertEqual(reference(dict(close=11,pct_chg=10)),(10,'inferred_verified'))
        self.assertIsNone(reference(dict(close=11,pct_chg=10.1))[0])
        self.assertTrue(normal_limits(10.05,dict(up_limit=11.06,down_limit=9.05)))
        self.assertFalse(regular_name('XD*ST测试'));self.assertTrue(regular_name('S佳通'))
    def test_new_issue(self):
        self.assertEqual(ipo_state('20261201','20261202',self.days),'unlimited')
        self.assertEqual(ipo_state('20261201','20261203',['20261201','20261203']),'unknown')

if __name__=='__main__':unittest.main()
