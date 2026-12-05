import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scripts.evaluate_offline_exit_times import evaluate,read_panel,intervals


class ClockEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.clocks=['09:25','10:00','15:00']
        self.ds=np.array(['20220104','20220105','20230103','20241227','20250102','20250103','20260105','20260106'])
        self.x=np.zeros((8,2,3));self.x[:,:,0]=.01;self.x[:,:,2]=-.01
        self.x[3,:,2]=.9 # This December return only became known after the 2025 split
        self.x[4:,:,0]=-.01;self.x[4:,:,2]=.03
        self.x[5,0,2]=np.nan # Whole D is ineligible in every arm, regardless of which clock won.
        self.k=np.repeat(np.repeat((self.ds.astype(int)+2)[:,None,None],2,axis=1),3,axis=2)
        self.k[3,0,2]=20250103;self.k[5,0,2]=99999999
        self.fill=np.ones((8,2),dtype=bool)
        self.u=self.ds.astype(int)+2
    def test_training_cutoff_and_heldout_pair_mask(self):
        v=evaluate(self.ds,self.clocks,self.x,self.k,self.fill,self.u,asof='20261204',seed=1,repeats=20,block=2)
        h=v['fixed_holdout'];self.assertEqual(v['matured_common_days'],7)
        self.assertEqual(h['winners_selected_in_train']['top2']['clock'],'09:25')
        self.assertEqual(v['full_sample_winners']['top2']['clock'],'15:00')
        self.assertEqual(h['excluded_at_split'],1)
        self.assertEqual(h['test_policies']['top2']['selected']['days'],3)
        self.assertAlmostEqual(h['test_policies']['top2']['paired_delta']['mean_net'],-.01)
        self.assertLess(h['last_known_used_in_train'],h['test_start_D'])
        self.assertAlmostEqual(v['all_clocks']['10:00']['top2']['pairwise_10_days'],8)
    def test_nonfill_vs_closed_denominator(self):
        self.x[0,0,:]=0;self.fill[0,0]=False
        v=evaluate(self.ds,self.clocks,self.x,self.k,self.fill,self.u,seed=2,repeats=8,block=1)
        r=v['all_clocks']['10:00']['top2'];self.assertEqual(r['closed_trades'],13)
        self.assertEqual(v['all_clocks']['10:00']['rank1']['closed_trades'],6)
    def test_ties_earliest_and_reproducible_ci(self):
        self.x[:]=0
        v=evaluate(self.ds,self.clocks,self.x,self.k,self.fill,self.u,seed=2,repeats=12,block=2)
        self.assertEqual(v['full_sample_winners']['top2']['clock'],'09:25')
        h=v['fixed_holdout']['test_policies']['top2'];self.assertEqual(h['delta_ci95'],{'low':0.,'high':0.,'valid_repeats':12})
        mask=np.array([True,False,True,True]);a=np.array([1.,np.nan,2.,3.])[:,None];period=np.ones(4,dtype=bool)
        self.assertEqual(intervals(a,mask,period,seed=3,repeats=600,block=2),intervals(a,mask,period,seed=3,repeats=600,block=2))
    def test_nonfill_known_on_T_and_duplicate_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'panel.jsonl'
            base={'D':'20230104','T':'20230105','U':'20230106','rank':1,'code':'A','filled':False,'returns':{'10:00':0.},'exit_dates':{'10:00':None}}
            r=[base,{**base,'rank':2,'code':'B','filled':True,'returns':{'10:00':.1},'exit_dates':{'10:00':'20230106'}}]
            p.write_text('\n'.join(map(json.dumps,r)))
            d,c,x,k,f,u=read_panel(p,'20261204');self.assertEqual(k[0,0,0],20230105);self.assertEqual(f.tolist(),[[False,True]])
            p.write_text('\n'.join(map(json.dumps,r+[base])))
            with self.assertRaises(ValueError):read_panel(p,'20261204')

if __name__=='__main__':unittest.main()
