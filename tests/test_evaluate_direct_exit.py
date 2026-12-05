import importlib.util
import unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('direct_eval',Path(__file__).resolve().parents[1]/'scripts/evaluate_direct_exit.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def fixtures():
    scores={'v1':{'A':.08,'B':.01,'C':-.1},'v2':{'A':-.08,'B':.01,'C':.11}}
    led=[];sources={k:[] for k in scores}
    for d in ['20260105','20260106','20260107']:
        for c in ['A','B','C']:
            if c=='A':status='T_OPEN_LIMIT_BROKE';ret=None
            elif c=='B':status='CLOSED';ret=.02
            else:status='U_PENDING' if d=='20260107' else 'CLOSED';ret=None if d=='20260107' else -.01
            led.append(dict(date=d,ts_code=c,status=status,net_return=ret,gross_return=ret+.0045 if ret is not None else None,T='20260108',U='20260109',exit_date='20260109' if status=='CLOSED' else None))
        for nm,r in scores.items():
            for i,(c,s) in enumerate(sorted(r.items(),key=lambda v:(-v[1],v[0])),1):
                sources[nm].append(dict(date=d,ts_code=c,profit_rank=i,order_score=s))
    return led,sources
class DirectEvalTest(unittest.TestCase):
    def test_rebuild_blend_and_no_substitution(self):
        t,ss=fixtures();pool,ms=m.build(t,ss,'20260101','20260131')
        self.assertEqual([r['code'] for r in m.keep(pool['20260105'],'blend',2,True)],['B','C'])
        self.assertEqual([r['code'] for r in m.keep(pool['20260105'],'v1',2,True)],['A','B'])
        o=m.compute(pool,ms,10);x=o['policies']['positive2']['v1']['overall'];self.assertEqual(o['excluded_dates'],['20260107'])
        self.assertEqual((x['picks'],x['closed'],x['known_no_fill']),(6,3,3));self.assertEqual(x['reserved_opportunities'],4);self.assertAlmostEqual(x['avg_reserved'],.01);self.assertAlmostEqual(x['avg_closed_net'],.02)
        bb=o['policies']['positive2']['blend'];self.assertAlmostEqual(bb['overall']['avg_reserved'],.005);self.assertEqual(bb['ci_vs_blend']['low'],0.)
    def test_strict_positive_and_past_availability(self):
        t,ss=fixtures();pool,ms=m.build(t,ss,'20260101','20260131');dd=pool['20260105']
        self.assertNotIn('A',[r['code'] for r in m.keep(dd,'blend',3,True)])
        self.assertEqual(m.classified(t[1],'20260108'),('pending_exit',None));self.assertEqual(m.classified(t[1],'20260107'),('pending_entry',None))
    def test_require_same_universe_correct_ranks_and_fees(self):
        t,ss=fixtures()
        with self.assertRaises(ValueError):m.build(t,{'v1':ss['v1'][1:],'v2':ss['v2']},'20260101','20260131')
        bad=[dict(v,profit_rank=1) for v in ss['v1']]
        with self.assertRaises(ValueError):m.build(t,{'v1':bad,'v2':ss['v2']},'20260101','20260131')
        with self.assertRaises(ValueError):m.classified(dict(t[1],gross_return=.9),'20260131')
    def test_block_difference_per_seat(self):
        x=m.paired([.2]*40,[.1]*40,2,100)
        for k in ('estimate','low','high'):self.assertAlmostEqual(x[k],.05)
if __name__=='__main__':unittest.main()
