"""Unit tests of the frozen market overlay and its simulated opportunity accounting."""
import copy
import datetime as dt
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from scripts import market_exit_check as m


def day(base,i):
    return (dt.date.fromisoformat(base)+dt.timedelta(days=i)).strftime('%Y%m%d')

def market():
    return dict(breadth=.4,seal_fraction=.6,prior_limit_followthrough=.01)

def add(payload,d,c,a,b,fill,ret=None,known=None):
    tapes,aa,bb,ev=payload
    tapes.setdefault(d,market())
    aa.append(dict(date=d,ts_code=c,order_score=a))
    bb.append(dict(date=d,ts_code=c,order_score=b))
    ev.append(dict(date=d,ts_code=c,fill_label=fill,fill_known_date=known if fill is not None else None,
                   net_return=ret,exit_date=known if ret is not None else None))

def setup_quarters():
    payload=({},[],[],[])
    # Each early signal day has TWO selected tickets with an equal known residual of -4 points.
    for i in range(64):
        d=day('2024-01-01',i)
        k=day('2024-01-01',i+1)
        add(payload,d,'A',.1,.02,1,.02,k)
        # Four prior D groups fail the quarter-boundary date gate. The second ticket can
        # prevent the *whole group* from entering training even when the first is mature.
        known=k if i<60 else ['20240401','20240402','20240620',None][i-60]
        add(payload,d,'B',.00,.02,1,-.03 if known else None,known)
        add(payload,d,'C',.009,.009,1,.8,k)
    for c,a,b,r in [('A',.1,.02,.02),('B',0,.02,-.03),('C',.009,.009,.9)]:
        add(payload,'20240401',c,a,b,1,r,'20240403')
    return payload

def summary_fixture():
    p=({},[],[],[])
    add(p,'20260302','A',.12,.08,1,.04,'20260304')
    add(p,'20260302','B',.10,0,0,None,'20260303')
    add(p,'20260302','C',.01,.01,1,-.5,'20260304')
    add(p,'20260303','A',-.02,-.02,1,.3,'20260305')
    add(p,'20260304','A',.11,.11,1,.02,'20260306')
    add(p,'20260304','B',.07,.07,1,None,None)
    add(p,'20260304','C',.01,.01,0,None,'20260305')
    return p


class TestMarketExitCheck(unittest.TestCase):
    def test_no_complete_date_returns_unknown(self):
        p=({},[],[],[])
        add(p,'20261204','A',.12,.08,None,None,None)
        r=m.evaluate(*p)
        self.assertEqual(0,r['common_two_slots'])
        self.assertIsNone(r['summary']['blend_score']['mean_on_common_two_slots'])
        self.assertEqual({'delta':None,'ci95':None},r['market_minus_comparison_per_common_slot']['blend_score'])
        self.assertEqual(1,r['summary']['market_score']['full']['pending'])

    def test_neutral_cold_fit_and_downward_only_adjustments(self):
        x=[.2,.5,-.02]
        cold=m.fit([(x,-.12)]*59,True)
        self.assertFalse(cold['ready'])
        self.assertEqual(m.adjustment(cold,x),0)
        ready=m.fit([(x,-.10)]*60,False)
        self.assertTrue(ready['ready'])
        self.assertAlmostEqual(ready['intercept'],-.06)
        self.assertAlmostEqual(m.adjustment(ready,x),-.06)
        self.assertEqual(m.adjustment(ready,[None,.5,-.02]),0)
        strong=m.fit([(x,.12)]*60,True)
        self.assertEqual(m.adjustment(strong,x),0)
        manual=dict(ready=True,intercept=0.,mean=[0.,0.,0.],scale=[1.,1.,1.],beta=[1.,0.,0.])
        self.assertEqual(m.adjustment(manual,[100.,0.,0.]),0)
        self.assertEqual(m.adjustment(manual,[-100.,0.,0.]),-5.)

    def test_train_prior_groups_per_date_with_strict_known_cutoff(self):
        p=setup_quarters();r=m.evaluate(*p)
        f=r['folds'][-1]
        self.assertEqual(f['first_d'],'20240401')
        self.assertEqual(f['last_known'],day('2024-01-01',60))
        self.assertLess(f['last_known'],f['first_d'])
        self.assertEqual(f['market']['n'],60)  # Not 120 positions, nor 64 groups.
        self.assertAlmostEqual(f['market']['intercept'],-.024)
        self.assertEqual(f['market']['beta'],[0.,0.,0.])
        self.assertEqual([x['code'] for x in r['latest']],['A','B'])
        self.assertAlmostEqual(r['latest'][0]['market_score'],.06-.024)
        self.assertAlmostEqual(r['latest'][1]['market_score'],.01-.024)
        self.assertEqual([x['code'] for x in r['latest'] if x['market_score']>0],['A'])
        # Alter current/future or still unresolved outcome values; scores and fit must not change.
        poisoned=copy.deepcopy(p)
        for e in poisoned[3]:
            if (e['exit_date'] or '')>='20240401':
                e['net_return']=.99
        changed=m.evaluate(*poisoned)
        self.assertEqual(f,changed['folds'][-1]);self.assertEqual(r['latest'],changed['latest'])
        self.assertTrue(all(not {'realized','date_known','closed'}&set(x) for x in changed['latest']))

    def test_incomplete_market_context_abstains_from_adjustment_and_training(self):
        p=setup_quarters()
        p[0]['20240401']['prior_limit_followthrough']=None
        r=m.evaluate(*p)
        self.assertTrue(r['folds'][-1]['market']['ready'])
        self.assertTrue(all(x['blend_score']==x['market_score']==x['intercept_score'] for x in r['latest']))
        p[0]['20240108']['breadth']=None
        r=m.evaluate(*p)
        self.assertEqual(r['folds'][-1]['market']['n'],59)
        self.assertFalse(r['folds'][-1]['market']['ready'])

    def test_common_slots_no_fill_is_zero_pending_is_not_zero_and_no_refill(self):
        r=m.evaluate(*summary_fixture())
        self.assertEqual(r['common_dates'],2);self.assertEqual(r['common_two_slots'],3)
        for name in ['blend_score','intercept_score','market_score']:
            sums=r['summary'][name];full=sums['full']
            self.assertEqual((full['selected'],full['closed'],full['pending'],full['days_active']),(4,2,1,2))
            self.assertEqual(full['selected']-full['closed']-full['pending'],1)  # Known refused buy.
            self.assertAlmostEqual(full['mean_closed'],.03)
            self.assertAlmostEqual(full['net_sum'],.06)
            self.assertAlmostEqual(sums['mean_on_common_two_slots'],.04/3)
        for comp in r['market_minus_comparison_per_common_slot'].values():
            self.assertEqual(comp,{'delta':0.,'ci95':[0.,0.]})
        self.assertEqual([x['code'] for x in r['latest']],['A','B'])

    def test_unsettled_unselected_stock_excludes_whole_day_from_paired_denominator(self):
        p=summary_fixture()
        for r in p[3]:
            if r['date']=='20260302' and r['ts_code']=='C':
                r.update(net_return=None,exit_date=None)
        z=m.evaluate(*p)
        # A and B are both known on 03-02, but C makes their date ineligible for this
        # particular full-universe complete-date comparison. Full reports retain A, B.
        self.assertEqual((z['common_dates'],z['common_two_slots']),(1,1))
        self.assertEqual(z['summary']['blend_score']['mean_on_common_two_slots'],0)
        self.assertEqual(z['summary']['blend_score']['full']['selected'],4)
        self.assertEqual(z['summary']['blend_score']['full']['closed'],2)

    def test_negative_scores_are_discarded_after_ranking_and_ties_are_by_code(self):
        p=({},[],[],[])
        for c in ('Z','B','A'):add(p,'20260302',c,.15,-.05,1,.01,'20260304')
        r=m.evaluate(*p)
        self.assertEqual([x['code'] for x in r['latest']],['A','B'])
        self.assertAlmostEqual(r['latest'][0]['blend_score'],.05)
        self.assertEqual(r['summary']['market_score']['full']['closed'],2)
        p=({},[],[],[])
        for c,score in [('A',.1),('B',0),('C',-.1)]:add(p,'20260302',c,score,score,0,None,'20260303')
        r=m.evaluate(*p)
        self.assertEqual(r['summary']['blend_score']['full']['selected'],1)
        self.assertIsNone(r['summary']['market_score']['full']['mean_closed'])
        self.assertEqual(r['summary']['market_score']['mean_on_common_two_slots'],0)

    def test_schema_keys_maturity_and_context_date(self):
        p=summary_fixture();p[3][0]['exit_date']=p[3][0]['date']
        with self.assertRaisesRegex(ValueError,'invalid outcome maturity'):m.evaluate(*p)
        p=summary_fixture();p[2].pop()
        with self.assertRaisesRegex(ValueError,'Different ranked pools'):m.evaluate(*p)
        p=summary_fixture();p[1].append(p[1][0])
        with self.assertRaisesRegex(ValueError,'duplicate security/date'):m.evaluate(*p)
        p=summary_fixture();p[0].pop('20260302')
        with self.assertRaisesRegex(ValueError,'Missing market date'):m.evaluate(*p)

    def test_market_tape_uses_only_current_and_previous_session_and_past_eligibility(self):
        ds=['20260302','20260303','20260304'];codes=['A','B','ST','DELIST','IPO','L20']
        def make(p,o):
            p.parent.mkdir(exist_ok=True,parents=True)
            if p.suffix=='.gz':
                with gzip.open(p,'wt') as f:json.dump(o,f)
            else:p.write_text(json.dumps(o))
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);make(p/'cal.json',ds)
            basic={c:dict(list_date=ds[0] if c=='IPO' else '20180101',delist_date=None,market='主板') for c in codes}
            make(p/'basic.json',basic)
            for name,mask in [('st_by_day',['ST']),('name_st_by_day',[]),('delist_by_day',['DELIST'])]:
                make(p/'validation'/(name+'.json'),{d:mask for d in ds})
            for i,d in enumerate(ds):
                rows=[];limits=[]
                for c in codes:
                    cl,hh=({'A':(11.,11.),'B':(9.8,11.)} if i==0 else {'A':(9.5,10.3),'B':(10.2,10.4)}).get(c,(11.,11.))
                    rows.append(dict(ts_code=c,vol=5,pre_close=10.,high=hh,close=cl))
                    limits.append(dict(ts_code=c,pre_close=10.,up_limit=12. if c=='L20' else 11.,down_limit=8. if c=='L20' else 9.))
                make(p/'daily'/(d+'.json.gz'),{'rows':rows});make(p/'stk_limit'/(d+'.json.gz'),{'rows':limits})
            x=m.tape(p,ds[1])
            self.assertEqual(list(x),ds[:2]);self.assertEqual(x[ds[0]]['n'],2)
            self.assertEqual((x[ds[0]]['touch'],x[ds[0]]['sealed'],x[ds[0]]['up']),(2,1,1))
            self.assertEqual(x[ds[0]]['seal_fraction'],.5);self.assertIsNone(x[ds[0]]['prior_limit_followthrough'])
            self.assertEqual(x[ds[1]]['prior_sealed_observed'],1)
            self.assertAlmostEqual(x[ds[1]]['prior_limit_followthrough'],-.05)
            make(p/'daily'/(ds[2]+'.json.gz'),{'rows':[]})
            self.assertEqual(x,m.tape(p,ds[1]))


if __name__=='__main__':unittest.main()
