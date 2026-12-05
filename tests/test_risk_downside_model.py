import sys
import math
import unittest
from copy import deepcopy
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import risk_downside_model as risk

class RiskTests(unittest.TestCase):
    def test_union_includes_exact_nine_and_small_intradate_delay(self):
        z=dict(date='20260203',fill_label=1,fill_known_date='20260204',U='20260205',exit_date='20260205',
               net_return=-.09,delay_sessions=0,delay_minutes_in_session=0)
        for r,y in [(z,1),(dict(z,net_return=-.089),0),(dict(z,net_return=.2,delay_minutes_in_session=True),2),
                    (dict(z,exit_date='20260206',delay_sessions=1),3)]:
            self.assertEqual(risk.label(r,'20261204')[0],y)
        self.assertEqual(risk.label(z,'20260204'),(None,None))
        self.assertEqual(risk.label(dict(z,net_return=None,exit_date=None,fill_label=0),'20261204'),(None,None))
    def test_union_probability_consistent_and_cold_start_is_marked(self):
        x=np.zeros((4,2))
        head,c=risk.fit(x,np.array([0,1,2,3]),['20260101']*4)
        self.assertFalse(head['ready'])
        p=risk.probabilities({'model':head},x)
        self.assertEqual(p[0],(.75,.50,.50,.75,.50,.50))
        empty,_=risk.fit(x[:0],np.array([],dtype='int'),[])
        self.assertEqual(risk.probabilities({'model':empty},x)[0],(None,)*6)
    def test_risk_prior_observes_releases_strictly_before_each_D(self):
        def z(d,exit,cls):
            return dict(date=d,ts_code='000001.SZ',features=dict(traded_amount_log1p_10k_cny=3,last_seal_minutes_from_0930=37,d_open_times=0),risk_label=cls,risk_known=exit)
        dates=['20260203','20260204','20260205','20260206']
        g={dates[0]:[z(dates[0],dates[2],3)],dates[1]:[z(dates[1],None,None)],dates[2]:[z(dates[2],None,None)],dates[3]:[z(dates[3],None,None)]}
        risk.lag_context(g,dates)
        self.assertIsNone(g[dates[2]][0]['features']['risk_120d_bad'])
        for k in ['risk_similar_120d_delay','risk_120d_loss9','risk_120d_bad']:
            self.assertEqual(g[dates[3]][0]['features'][k],1)
    def test_120_exchange_sessions_expire(self):
        from datetime import date,timedelta
        ds=[(date(2023,1,1)+timedelta(days=i)).strftime('%Y%m%d') for i in range(125)]
        def row(d,e=None,y=None):return dict(date=d,ts_code='a',risk_label=y,risk_known=e,features=dict(traded_amount_log1p_10k_cny=1,last_seal_minutes_from_0930=5,d_open_times=1))
        g={ds[0]:[row(ds[0],ds[1],1)],ds[121]:[row(ds[121])],ds[122]:[row(ds[122])]}
        risk.lag_context(g,ds)
        self.assertEqual(g[ds[121]][0]['features']['risk_120d_bad'],1)
        self.assertIsNone(g[ds[122]][0]['features']['risk_120d_bad'])
    def test_core_feature_and_date_guard(self):
        day='20261008';freq=[.8,.10,.08,.02]
        model={'format':risk.FORMAT,'quarter':20264,'first_eligible_signal':day,'latest_training_label':'20260930',
               'features':list(risk.CORE),'model':dict(training_frequency=freq,estimator=None,ready=False)}
        z=dict(date=day,ts_code='A',features={k:None for k in risk.CORE});z['features']['d_day_firstboards_log1p']=math.log(2)
        p=risk.infer_day(model,[z],day,1)[0];self.assertAlmostEqual(p['p_bad'],.2);self.assertAlmostEqual(p['p_loss9'],.12);self.assertEqual(p['latest_label_date'],'20260930')
        with self.assertRaises(ValueError):risk.infer_day(model,[z],day,2)
        with self.assertRaises(ValueError):risk.infer_day(model,[z],'20270104')
        with self.assertRaises(ValueError):risk.infer_day(model,[dict(z,features={**z['features'],'future_return':.2})],day,1)
    def test_training_latest_maturity_strict_to_quarter(self):
        dates=['20260928','20260929','20261008']
        rows=[]
        for i,(d,known,c) in enumerate(zip(dates,['20260930','20261008','20261010'],[0,3,2])):
            rows.append(dict(date=d,ts_code='A',risk_known=known,risk_label=c,features=dict.fromkeys(risk.CORE)))
        p,fold,_=risk.train(rows,'core','20261008')
        self.assertEqual(fold[0]['rows'],1);self.assertEqual(fold[0]['latest_training_label'],'20260930')
        self.assertEqual(p[0]['base_bad'],0.);self.assertFalse(p[0]['ready'])
    def test_future_quarter_labels_do_not_change_predictor(self):
        import datetime as dt
        rng=np.random.default_rng(30);rows=[]
        dates=[(dt.date(2022,1,1)+dt.timedelta(days=i)).strftime('%Y%m%d') for i in range(120)]
        for i,d in enumerate(dates):
            for j in range(7):
                f=dict.fromkeys(risk.CORE,0.);f['d_open_gap']=float(rng.normal())
                rows.append(dict(date=d,ts_code=f'A{j}',features=f,risk_label=(0,0,0,1,2,3,0)[j],
                                 risk_known=(dt.datetime.strptime(d,'%Y%m%d').date()+dt.timedelta(days=3)).strftime('%Y%m%d')))
        altered=deepcopy(rows)
        for z in altered:
            if z['date']>='20220401':z['risk_label']=3
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=1):
            p,_,_=risk.train(rows,'core','20220401')
            q,_,_=risk.train(altered,'core','20220401')
        self.assertEqual(p,q);self.assertTrue(all(z['ready'] for z in p))
