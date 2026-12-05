import unittest

from scripts import evaluate_tail_veto as e


def row(c,score,ret,state='closed',delay=False,cross=False):
    return dict(code=c,scores={'blend':score},state=state,ret=ret,delayed=(delay or cross),crossday=cross)


def pmap(ps,ready=True):
    return {chr(65+i):(ready,p) for i,p in enumerate(ps)}


def make_day(d='20251201', full=True, missing=False):
    rs=[row('A',.3,.15),row('B',.2,0,'unfilled'),row('C',.13,-.1),row('D',-.01,.01,delay=True),row('E',-.02,-.03)]
    if not full: rs[-1]=row('E',-.02,None,'pending_exit')
    mask=pmap([.8,.8,.5,.3,.1]); core=pmap([.1,.1,.1,.1,.1]);
    if missing: mask['E']=(False,None)
    return e.one_day(d,rs,{'main':mask,'core':core})


class TailVetoTests(unittest.TestCase):
    def test_nearest_rank_ties_and_small_constant_partial(self):
        self.assertEqual(e.cutoff_gate(pmap([.9,.8,.8,.1,.3])),(.8,'applied'))
        self.assertEqual(e.cutoff_gate(pmap([0,.2,.4,.6,.8,1.])),(.8,'applied'))
        self.assertEqual(e.cutoff_gate(pmap([.2]*5)),(None,'constant'))
        self.assertEqual(e.cutoff_gate(pmap([0,0,0,1])),(None,'small_pool'))
        mask=pmap([.8,.7,.4,.1,.0]); mask['C']=(False,None)
        self.assertEqual(e.cutoff_gate(mask),(None,'not_ready'))
        with self.assertRaises(ValueError):e.cutoff_gate({'A':(True,None)})
        with self.assertRaises(ValueError):e.cutoff_gate({'A':(1,1.)})
        with self.assertRaises(ValueError):e.cutoff_gate({'A':(True,float('nan'))})

    def test_veto_is_not_replaced_and_no_trade_fails_shared_winner(self):
        d=make_day(); base=e.summarize([d],'baseline');main=e.summarize([d],'main')
        self.assertEqual(main['all_ticket_results']['picks'],0);self.assertEqual(main['reserved_seats'],2)
        self.assertEqual(main['common_baseline_active_days'],1);self.assertEqual(main['own_active_eligible_days'],0)
        self.assertEqual(main['strong']['best']['rate_common'],0);self.assertIsNone(main['strong']['best']['rate_own_participation'])
        self.assertEqual(base['strong']['best']['rate_common'],1);self.assertEqual(main['removed_from_baseline']['winning_closed'],1)
        self.assertEqual(main['removed_from_baseline']['known_no_fill'],1);self.assertEqual(main['removed_from_baseline']['best_tickets_on_common_eligible_days'],1)
        cis=e.intervals([d]*20,'main',draws=20)
        self.assertAlmostEqual(cis['net_vs_baseline_per_reserved']['difference'],-.075)
        self.assertAlmostEqual(cis['best_hit_rate_vs_baseline']['difference'],-1)
        self.assertAlmostEqual(cis['best_hit_rate_vs_baseline']['high'],-1)

    def test_unready_days_preserve_existing_selection_and_unknown_excluded(self):
        a=make_day(missing=True); b=make_day(d='20251202',full=False,missing=True)
        s=e.summarize([a,b],'main');self.assertEqual(s['reserved_seats'],2)
        self.assertEqual(s['common_baseline_active_days'],1); self.assertEqual(s['all_ticket_results']['closed'],2)
        self.assertAlmostEqual(s['mean_net_per_reserved'],.075);self.assertEqual(s['strong']['best']['rate_common'],1)

    def test_closed_bad_union_with_overlap_and_tied_auc(self):
        rs=[row('A',1,-.09,delay=True),row('B',1,.02,cross=True),row('C',1,-.099),row('D',1,0,'unfilled')]
        s=e.summarize_tickets(rs);self.assertEqual((s['bad_union'],s['loss_at_least_9pct'],s['delayed'],s['crossday']),(3,2,2,1))
        self.assertEqual(e.auc([(0,False),(0,True),(1,True)]),(1.5,2))
        d=make_day();di=e.diagnostics([d],'main'); self.assertEqual(di['closed_groups']['high']['closed'],1)
        self.assertEqual(di['closed_groups']['others']['bad_union'],2);self.assertAlmostEqual(di['observed_high_minus_others'],-2/3)

    def test_no_missing_risk_record_and_incomplete_day_cannot_count(self):
        d=make_day();dr=d['rows']; dat={d['d']:dr}
        risks={arm:{(d['d'],k):v for k,v in z['score'].items()} for arm,z in d['filters'].items()}
        res=e.run(dat,risks,10);self.assertEqual(res['pool_rows'],5)
        del risks['main'][(d['d'],'C')]
        with self.assertRaises(ValueError):e.run(dat,risks,10)
        self.assertFalse(make_day(full=False)['active'])

    def test_bad_rate_gap_handles_missing_coverage_and_sums_counts(self):
        self.assertIsNone(e.group_gap_interval([[0,0,1,2]],20))
        ci=e.group_gap_interval([[2,4,2,20],[0,0,0,0]]*10,draws=40)
        for k in ('difference','low','high'): self.assertAlmostEqual(ci[k],.4)
        days=[make_day()]*20
        main=e.intervals(days,'main',20,reference='core')
        self.assertAlmostEqual(main['net_vs_core_per_reserved']['difference'],-.075)
        self.assertEqual(main['top_fifth_hit_rate_vs_core']['difference'],-1)

    def test_random_number_matches_retained_subset_and_strong_analytic(self):
        d=make_day();scores={'main':pmap([.01,1,.9,.05,.04]),'core':pmap([.1]*5)}
        a=e.one_day(d['d'],d['rows'],scores)['arms']['main']
        self.assertEqual([r['code'] for r in a['kept']],['A']);self.assertAlmostEqual(a['random_within'],.075)
        self.assertAlmostEqual(a['random_whole_hits']['best'],.2);self.assertAlmostEqual(a['random_within_hits']['best'],.5)

if __name__=='__main__':unittest.main()
