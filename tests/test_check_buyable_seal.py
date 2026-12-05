from datetime import date, timedelta
import unittest

from scripts import check_buyable_seal as s


def bar(i=0,c='A',filled=True,promoted=1,state='CLOSED',main=.12,aux=.03):
    d=date(2026,8,1)+timedelta(days=i);day=lambda n:(d+timedelta(days=n)).strftime('%Y%m%d')
    x=float(ord(c)-65)
    return dict(date=day(0),ts_code=c,f={k:x for k in s.FIELDS},promoted=promoted,promotion_known_date=day(1) if promoted is not None else None,
                aux_net=aux,aux_known_date=day(2) if aux is not None else None,outcome=dict(T=day(1),U=day(2),status=state,filled=filled,net_return=main,known_date=day(2) if main is not None else None))


class BuyableSealTests(unittest.TestCase):
    def test_bought_event_operational_and_open_limit_at_close_is_not_bought(self):
        a=s.observed(bar(),'20261204');b=s.observed(bar(c='B',promoted=0),'20261204')
        c=s.observed(bar(c='C',filled=False,promoted=1,state='T_OPEN_LIMIT_UP',main=None,aux=None),'20261204')
        self.assertEqual((a['group'],b['group'],c['group']),s.GROUPS[:3]);self.assertEqual([a['y'],b['y'],c['y']],[True,False,False]);self.assertIsNone(c['main']);self.assertIsNone(c['aux'])
        z=s.group_summary([a,b,c]);self.assertEqual(z[s.GROUPS[2]]['U_10_verified_bought']['observed'],0);self.assertEqual(z[s.GROUPS[2]]['U_10_slots_including_confirmed_nonfills']['mean_net'],0.)
        self.assertEqual(z['all']['U_10_slots_including_confirmed_nonfills']['mean_net'],.08)

    def test_unknown_buy_promotion_and_exit_do_not_become_losses(self):
        x=s.observed(bar(filled=True,promoted=None,state='U_MINUTE_GAP',main=None),'20261204')
        y=s.observed(bar(filled=None,promoted=0,state='T_DAILY_UNKNOWN',main=None,aux=None),'20261204')
        self.assertIsNone(x['y']);self.assertIsNone(y['y']);self.assertIsNone(x['main']);self.assertEqual(x['aux'],.03)
        self.assertEqual(s.group_summary([x,y])['all']['U_10_slots_including_confirmed_nonfills']['observed'],0)
        a=s.observed(bar(),'20260801');self.assertIsNone(a['filled']);self.assertIsNone(a['prom']);self.assertIsNone(a['aux'])

    def test_excludes_incomplete_inventory_and_checks_duplicate_count(self):
        rows=[bar(),bar(1)];audit={'dates':{rows[0]['date']:{'pool_complete_under_snapshots':True,'counts':{'candidates':1}},rows[1]['date']:{'pool_complete_under_snapshots':False,'counts':{'candidates':1}}}}
        out=s.evaluate(rows,audit,'20261204');self.assertEqual(out['selected_panel_rows'],1);self.assertEqual(out['event_diagnostics']['all']['candidates'],1)
        with self.assertRaises(ValueError):s.evaluate(rows+[rows[0]],audit,'20261204')
        audit['dates'][rows[0]['date']]['counts']['candidates']=2
        with self.assertRaises(ValueError):s.evaluate(rows,audit,'20261204')

    def test_frozen_head_uses_only_mature_outcomes_never_tests_on_realized_T(self):
        rows=[bar(i,c,promoted=int(c in 'DE')) for i in range(14) for c in 'ABCDE'];vec=s.features(rows);lab=[s.observed(r,'20261204') for r in rows];model,info=s.fit(lab,vec,'20260813');self.assertIsNotNone(model)
        # Aug 12 labels are revealed exactly on cutoff and must not enter training.
        self.assertEqual(info['known_train'],11*5);self.assertEqual(info['last_training_known'],'20260812')
        altered=[dict(r,y=not r['y']) if r['known']>='20260813' else r for r in lab]
        self.assertEqual(model,s.fit(altered,vec,'20260813')[0]);self.assertEqual(len(s.score(model,lab[-5:],vec)),5)
        self.assertEqual([(v,b) for _,v,b in s.score(model,lab[-5:],vec)],[(v,b) for _,v,b in s.score(model,altered[-5:],vec)])
        self.assertEqual(len(rows),sum(v['nominated'] for k,v in s.summarize_scores(s.score(model,lab,vec)).items() if k!='all'))

    def test_planned_returns_cash_unknowns_equal_dates_and_shared_cancellation(self):
        bar0=lambda c,v,filled,rank:dict(d='20261105',c=c,aux=v,main=v,filled=filled,y=bool(filled) if filled is not None else None,event_rank=rank)
        rows=[bar0('A',None,True,1),bar0('B',.1,True,2),bar0('C',None,False,3)]
        scored=[(r,.1,'middle') for r in rows];base={'20261105':{'A':1,'C':2,'B':3}}
        stats=s.held_portfolios(scored,base)['U_open_aux'];head=stats['arms']['event_top2'];pool=stats['arms']['whole_pool_equal_weight']
        self.assertEqual(head['known_ticket_results']['observed'],1);self.assertEqual(pool['known_ticket_results']['observed'],2)
        self.assertEqual(head['fully_observed_portfolio_days'],0);self.assertAlmostEqual(pool['known_ticket_results']['mean_net'],.05)
        p=stats['paired_same_fully_observed_dates']['source_base_10_top2'];self.assertEqual(p['both_fully_observed_days'],0)
        self.assertEqual(p['swap']['resolved_changed_days'],1);self.assertAlmostEqual(p['swap']['mean_changed_identifiable'],.05)
        with self.assertRaises(ValueError):s.held_portfolios(scored,{'20261105':{'A':1,'B':2}})

    def test_tied_scores_and_unknown_bounds(self):
        self.assertEqual(s.percentiles([1,1,1,None]),[.5,.5,.5,None]);self.assertEqual(s.percentiles([3,1,2]),[1.,0.,.5]);self.assertAlmostEqual(s.solve([[3.,1.],[1.,2.]],[7.,4.])[1],1.)
        rs=[({'d':'20261204','y':y},.2,'highest') for y in [True,False,None]];summary=s.summarize_scores(rs)['highest'];self.assertEqual(summary['rate_among_known'],.5);self.assertEqual(summary['all_rows_lower_bound'],1/3);self.assertEqual(summary['all_rows_upper_bound'],2/3)

if __name__=='__main__':unittest.main()
