import copy
import datetime as dt
import tempfile
import unittest
from pathlib import Path

from cascade import daily, forward_training as ft, model, publish


class ForwardTrainingTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.out=Path(tmp.name);self.root=self.out/'forward-training';self.D='20261207'
        self.t=dt.datetime.fromisoformat('2026-12-07T19:33:00+08:00')
        self.d=dict(D=self.D,T='20261208',U='20261209',forward=True,status='READY',
                    model_version='test',upstream_sha='a'*40,archive_sha='b'*40,source_pool_digest='c'*64,
                    frozen_at=self.t.isoformat(),rows=[])
        self.c=[]
        for i in range(12):
            code=f'6000{i:02d}.SH'
            self.d['rows'].append(dict(code=code,name=code,profit_rank=i+1,promotion_rank=12-i,profit_score=0.01))
            self.c.append(dict(date=self.D,ts_code=code,f=dict.fromkeys(model.FEATURES),context=dict(industry=None)))
        self.e=dict(D=self.D,T=self.d['T'],U=self.d['U'],upstream_sha='c'*40,archive_sha='d'*40,
                    input_fingerprint='abc',exit_clock='13:01',round_trip_cost=.0045,
                    rows=[dict(code=r['code'],status='PENDING',net_return=None) for r in self.d['rows']])
        self.p=dict(D=self.D,T=self.d['T'],observations=[dict(code=r['code'],promoted=None) for r in self.d['rows']])
        self.tc=dict(D=self.D,T=self.d['T'],source_blob=None,changes={r['code']:None for r in self.d['rows']})

    def snap(self,origin='at_freeze',t=None):
        ft.freeze(self.d,self.c,{},dict(_artifact_sha256='e'*64),(t or self.t).isoformat(),
                  origin,self.out,daily.save)

    def refresh(self,t,source=None):
        asof=t.strftime('%Y%m%d'); self.e['as_of']=self.tc['as_of']=asof
        daily.save(self.out/'exits'/(self.D+'.json'),self.e);daily.save(self.out/'t-close'/(self.D+'.json'),self.tc)
        ft.refresh([self.d],dict(as_of=asof,upstream_sha='a'*40,daily=[self.p]),self.out,asof,t.isoformat(),daily.save,source=source)

    def test_immutable_full_pool_asof_and_revisions(self):
        self.snap();self.refresh(self.t)
        self.refresh(self.t)
        self.assertEqual(len(list((self.root/'labels').glob('*.json'))),1)
        tomorrow=self.t+dt.timedelta(days=1);due=self.t+dt.timedelta(days=2)
        self.p['observations'][0]['promoted']=False
        self.e['rows'][1].update(status='NO_FILL',reason='OPEN_AT_UPPER_LIMIT')
        self.refresh(tomorrow)
        self.e['rows'][0].update(status='SETTLED',sell_date='20261209',buy_price=10,sell_price=11,net_return=.0955)
        self.refresh(due)
        self.assertEqual(len(list((self.root/'labels').glob('*.json'))),3)
        self.assertEqual(list(ft.samples_asof(self.out,self.t-dt.timedelta(seconds=1))),[])
        early=list(ft.samples_asof(self.out,self.t));self.assertEqual(len(early),12)
        self.assertTrue(all(r['seat_net_return'] is None and r['promoted'] is None for r in early))
        later=list(ft.samples_asof(self.out,tomorrow));self.assertIs(later[0]['promoted'],False)
        self.assertIsNone(later[0]['seat_net_return']);self.assertEqual(later[1]['seat_net_return'],0)
        self.assertEqual(next(ft.samples_asof(self.out,due))['seat_net_return'],.0955)
        self.c[0]['f']['bias5']=.5
        with self.assertRaisesRegex(ValueError,'immutable'): self.snap()
        for path in self.root.rglob('*.json'):
            self.assertRegex('docs/data/'+path.relative_to(self.out).as_posix(),publish.ALLOWED)

    def test_reconstruction_admission_and_no_future_or_foreign_labels(self):
        t=self.t+dt.timedelta(days=1);self.snap('pinned_reconstruction',t);self.refresh(t)
        self.assertEqual(list(ft.samples_asof(self.out,t)),[])
        self.assertEqual(list(ft.samples_asof(self.out,self.t,include_reconstructed=True)),[])
        self.assertEqual(len(list(ft.samples_asof(self.out,t,include_reconstructed=True))),12)
        self.e['rows'][0]['status']='SETTLED';self.e['rows'][0]['net_return']=.5
        with self.assertRaisesRegex(ValueError,'settled label'):self.refresh(t)
        self.e['rows'].pop()
        with self.assertRaisesRegex(ValueError,'label universe'):self.refresh(t)
        with self.assertRaises(ValueError):ft.freeze(self.d,self.c[:-1],{}, {},self.t.isoformat(),'at_freeze',self.out,daily.save)
        historical=copy.deepcopy(self.d);historical['forward']=False
        with self.assertRaises(ValueError):ft.freeze(historical,self.c,{}, {},self.t.isoformat(),'at_freeze',self.out,daily.save)


    def test_auction_observation_is_a_later_label_not_a_fill(self):
        k=self.c[0]['ts_code'];key='data/raw/2026/20261208/stk_auction.csv'
        class Market:
            index={key:'f'*40}
            def read(self,path):
                assert path==key
                return ('ts_code,trade_date,vol,price,amount\n'+k+',20261208,100,11,1100\n').encode()
        self.snap();self.refresh(self.t,Market())
        idx=lambda:daily.jread(self.root/'index.json')['days'][0]
        self.assertEqual(idx()['auction_observed'],0)
        self.e['rows'][0].update(status='NO_FILL')
        self.refresh(self.t+dt.timedelta(days=1),Market())
        label=daily.jread(self.root/idx()['revisions'][-1]['path'])['rows'][0]
        self.assertEqual(label['t_auction']['price'],11)
        self.assertEqual((label['status'],label['net_return'],label['seat_net_return']),('NO_FILL',None,0))
        self.assertEqual(idx()['auction_observed'],1)
        self.assertNotIn('t_auction',daily.jread(self.root/idx()['feature_path'])['rows'][0])
