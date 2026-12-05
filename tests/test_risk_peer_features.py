"""Check nothing after the D close enters the sector measurements."""
import math
import unittest
from scripts import risk_peer_features as m

def interval(c,sector,lo='20000101',hi=None,v='SW2021'):
    return dict(version=v,ts_code=c,sector=sector,start=lo,end=hi)

def tape(c,typ,amount,d='20261204'):
    return dict(date=d,ts_code=c,kind=typ,amount=amount)

class TestRiskPeerFeatures(unittest.TestCase):
    def test_ignore_new_index_taxonomy_before_its_real_launch(self):
        mem=m.mkindex([interval('A','OldMining',v='SW2014'),interval('A','NewCoal')])
        self.assertEqual(m.asof(mem,'20211210','A'),('OldMining','unique'))
        self.assertEqual(m.asof(mem,'20211213','A'),('NewCoal','unique'))
        mem=m.mkindex([interval('A','NewCoal')])
        self.assertEqual(m.asof(mem,'20211210','A'),(None,'no_interval'))

    def test_require_unique_current_interval_without_boundary_guessing(self):
        hist=[interval('A','coal','20200101','20220104'),interval('A','gas','20220104'),
              interval('A','third','20270104')]
        m1=m.mkindex(hist)
        self.assertEqual(m.asof(m1,'20220103','A'),('coal','unique'))
        self.assertEqual(m.asof(m1,'20220104','A'),(None,'boundary'))
        self.assertEqual(m.asof(m1,'20220105','A'),('gas','unique'))
        self.assertEqual(m.asof(m1,'20270105','A'),(None,'ambiguous'))

    def test_all_peer_measures_exclude_the_target_stock(self):
        mem=m.mkindex([interval(c,s) for c,s in [('A','1'),('B','1'),('C','1'),('D','2')]])
        y=[tape('A','U',80),tape('B','Z',10),tape('C','U',30),tape('D','U',100000)]
        r=m.for_day('20261204',['A'],y,mem)[0][0]['features']
        self.assertEqual([r[k] for k in m.FEATURES[:3]],[1,1,.5])
        self.assertAlmostEqual(r['peer_log_amount_vs_median'],math.log(80/20))
        y[0]['amount']=40
        r2=m.for_day('20261204',['A'],y,mem)[0][0]['features']
        self.assertAlmostEqual(r2['peer_log_amount_vs_median'],math.log(40/20))
        self.assertEqual([r2[k] for k in m.FEATURES[:3]],[1,1,.5])

    def test_no_peers_vs_unknown_membership_vs_missing_amount(self):
        m0=m.mkindex([interval('A','1')])
        r=m.for_day('20261204',['A','B'],[tape('A','U',200),tape('B','U',10)],m0)
        self.assertEqual(list(r[0][0]['features'].values()),[0,0,None,None])
        self.assertEqual(list(r[1][0]['features'].values()),[None]*4)
        m1=m.mkindex([interval('A','1'),interval('B','1')])
        r=m.for_day('20261204',['A'],[tape('A','U',200),tape('B','Z',None)],m1)
        self.assertEqual(list(r[0][0]['features'].values()),[0,1,0.,None])

    def test_reject_mixed_dates_duplicate_events_and_nonsealed_target(self):
        m0=m.mkindex([interval('A','1')])
        with self.assertRaises(ValueError):m.for_day('20261204',['A'],[tape('A','U',10,d='20261207')],m0)
        with self.assertRaises(ValueError):m.for_day('20261204',['A'],[tape('A','U',10)]*2,m0)
        with self.assertRaises(ValueError):m.for_day('20261204',['A'],[tape('A','Z',10)],m0)
        with self.assertRaises(ValueError):m.for_day('20261204',['A'],[tape('A','U',float('nan'))],m0)
        with self.assertRaises(ValueError):m.for_day('20261204',['A','A'],[tape('A','U',10)],m0)

    def test_frozen_day_detects_removed_replaced_stock_and_tape_change(self):
        d='20261204';pool=['A','C'];bars=[tape('A','U',80),tape('B','Z',10),tape('C','U',30),tape('E','U',25)]
        members=[interval(c,'1') for c in 'ABCE'];manifest=m.freeze_day_evidence(d,pool,bars)
        original=m.score_frozen_day(d,pool,bars,members,manifest)
        self.assertEqual(len(original),2)
        self.assertEqual(original,m.score_frozen_day(d,pool[::-1],bars[::-1],members,manifest))
        for bad in (['A'],['A','E']):
            with self.assertRaisesRegex(ValueError,'manifest mismatch'):
                m.score_frozen_day(d,bad,bars,members,manifest)
        with self.assertRaisesRegex(ValueError,'manifest mismatch'):
            m.score_frozen_day(d,pool,[b for b in bars if b['ts_code']!='B'],members,manifest)
        changed=[dict(x,amount=999) if x['ts_code']=='B' else x for x in bars]
        with self.assertRaisesRegex(ValueError,'manifest mismatch'):
            m.score_frozen_day(d,pool,changed,members,manifest)

    def test_nonstandard_limit_is_excluded(self):
        q={'pre_close':10.}
        self.assertTrue(m.ordinary(dict(pre_close=None,up_limit=11.,down_limit=9.),q))
        for hi,lo in [(12.,8.),(10.5,9.5),(14.4,6.4)]:
            self.assertFalse(m.ordinary(dict(pre_close=10.,up_limit=hi,down_limit=lo),q))
if __name__=='__main__':unittest.main()
