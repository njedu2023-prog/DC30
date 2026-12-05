import copy
from datetime import date,timedelta
import math
import unittest

from scripts import compare_joint_profit as j


def ticket(d,c,which):
    day=date.fromisoformat(d[:4]+'-'+d[4:6]+'-'+d[6:8]);after=lambda n:(day+timedelta(days=n)).strftime('%Y%m%d');filled=which!=2;sealed=which!=1
    value=(.1 if sealed else -.04) if filled else None
    return {'date':d,'ts_code':c,'name':c,'f':{k:(ord(c)-65+i%2) for i,k in enumerate(j.event.FIELDS)},
            'promoted':int(sealed),'promotion_known_date':after(1),'aux_net':value,'aux_known_date':after(2) if filled else None,
            'outcome':{'T':after(1),'U':after(2),'status':'CLOSED' if filled else 'T_OPEN_LIMIT_UP','filled':filled,'known_date':after(2) if filled else after(1),'net_return':value}}


def data():
    dates=[(date(2026,8,1)+timedelta(days=i)).strftime('%Y%m%d') for i in range(12)]+['20261008','20261204'];rows=[];audit={'dates':{}};refs={}
    for d in dates:
        names='ABCDEF';rows.extend([ticket(d,c,i%3) for i,c in enumerate(names)]); audit['dates'][d]={'pool_complete_under_snapshots':True,'counts':{'candidates':6}}
        refs[d]={c:{k+'_rank':idx for k in j.REFS} for idx,c in enumerate(names,1)}
    return rows,audit,refs


class SingleJointProfitTests(unittest.TestCase):
    def test_joint_projection_conserves_probability_and_is_least_squares(self):
        for raw in ((-.1,-1,.1),(1.5,.8,-.5),(.7,-.6,1),(.7,.9,.1),(.6,.15,.45)):
            p,a,b=j.project(*raw);self.assertTrue(0<=a<=p<=1 and 0<=b<=p);self.assertAlmostEqual(a+b,p)
            val=(a-raw[1])**2+(b-raw[2])**2
            for i in range(101):
                t=p*i/100;self.assertLessEqual(val,(t-raw[1])**2+(p-t-raw[2])**2+1e-12)
        with self.assertRaises(ValueError):j.project(.9,float('nan'),.7)

    def test_no_fill_is_zero_for_both_branches_and_older_inputs_only(self):
        r=[ticket('20260925','A',i) for i in range(3)];q=j.training_labels(r,'20260930');self.assertEqual([x['y'] for x in q['bought_close_limit']],[True,False,False]);self.assertEqual([x['y'] for x in q['bought_close_not_limit']],[False,True,False])
        self.assertEqual([x['y'] for x in q['fill']],[True,True,False]);r[0]['promoted']=None;r[0]['promotion_known_date']=None
        self.assertIsNone(j.training_labels(r,'20260930')['bought_close_not_limit'][0]['y'])

    def test_equal_date_prior_and_when_unobserved_return_is_excluded(self):
        rows=[ticket('20260901',c,0) for c in 'ABC']+[ticket('20260901','D',1),ticket('20260902','B',0),ticket('20260902','C',1)]
        for r in rows:
            if r['date']=='20260902':r['aux_net']=.5 if r['promoted'] else -.7
        # U date equals cutoff, so cannot enter either branch.
        extra=ticket('20260929','X',0);extra['aux_net']=1000.;rows+= [extra]
        br=j.conditional_means(rows,'20261001')['branches'];self.assertAlmostEqual(br['bought_close_limit']['raw_equal_date_mean'],.3);self.assertEqual(br['bought_close_limit']['observed_trades'],4)
        prior=((.3-.04)/4+(.5-.7)/2)/2;self.assertAlmostEqual(prior,br['all']['raw_equal_date_mean']);self.assertAlmostEqual(br['bought_close_limit']['fixed_shrunken_mean'],(.6+10*prior)/12)

    def test_no_future_payoff_changes_any_ranking_and_all_names_ranked(self):
        rows,audit,refs=data();a=j.compare(rows,audit,refs);rows2=copy.deepcopy(rows)
        for r in rows2:
            if r['date']>=j.CUTOFF and r['outcome']['filled']:r['aux_net']=9.;r['outcome']['net_return']=-.9
        b=j.compare(rows2,audit,refs);self.assertEqual(a['all_dates_full_ranked_codes'],b['all_dates_full_ranked_codes']);self.assertEqual(a['training_heads'],b['training_heads']);self.assertEqual(a['return_estimates'],b['return_estimates']);self.assertEqual(a['latest_full_ranking'],b['latest_full_ranking']);self.assertEqual(a['complete_scored_candidates'],12)
        self.assertEqual(list(range(1,7)),[r['rank'] for r in a['latest_full_ranking']]);self.assertTrue(all(len(rs)==6 for rs in a['all_dates_full_ranked_codes'].values()))
        self.assertEqual(a['comparisons']['U_open_aux']['base_10']['common_nomination_dates'],2);self.assertEqual(a['comparisons']['U_10_verified']['tech_10']['both_fully_observed_days'],1)
        for r in a['latest_full_ranking']:
            self.assertAlmostEqual(r['p_fill_score'],r['p_buy_and_seal_score']+r['p_buy_and_no_seal_score']);g=a['return_estimates']['branches']
            self.assertAlmostEqual(r['expected_aux_slot_net_score'],r['p_buy_and_seal_score']*g['bought_close_limit']['fixed_shrunken_mean']+r['p_buy_and_no_seal_score']*g['bought_close_not_limit']['fixed_shrunken_mean'])

    def test_missing_baseline_or_invalid_inventory_is_rejected(self):
        rows,audit,refs=data();del refs['20261204']['A'];
        with self.assertRaisesRegex(ValueError,'missing contemporaneous'):j.compare(rows,audit,refs)
        audit['dates']['20261204']['counts']['candidates']-=1
        with self.assertRaisesRegex(ValueError,'inventory mismatch'):j.compare(rows,audit,refs)

if __name__=='__main__':unittest.main()
