import csv,gzip,tempfile,unittest
from pathlib import Path
from scripts import build_offline_tech_features as join
from scripts import refit_offline_asof as refit
from scripts import compare_source_rankers as model


class TestOfflineRetrain(unittest.TestCase):
    def test_daily_amount_checks(self):
        r=dict(open=10,high=11,low=9,close=10,pre_close=10,vol=1000)
        self.assertEqual(join.checked_amount(dict(r,amount=1000),r),1000)
        for bad in (dict(amount=1000000),dict(pre_close=11),dict(close=11),dict(vol=990),dict(amount=0)):
            self.assertIsNone(join.checked_amount({**r,'amount':1000,**bad},r))

    def test_duplicate_gz_daily(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'d.csv.gz'
            with gzip.open(p,'wt',newline='') as f:
                w=csv.writer(f);w.writerows([('trade_date','ts_code'),('20260105','A'),('20260105','A'),('20260106','B')])
            self.assertEqual(join.csv_rows(p,'20260105'),{'A':None})

    def test_complete_train_keeps_pool_and_real_outcomes(self):
        row=dict(date='20260105',ts_code='A',f=dict.fromkeys(model.FEATURES,1.),promoted=1,aux_net=.1,
                 outcome=dict(filled=True,slot_return=.1,status='CLOSED'))
        import copy
        b=copy.deepcopy(row);b['ts_code']='B';b['f']['first']=None
        v=refit.complete_training_view([row,b])
        self.assertEqual([r['ts_code'] for r in v],['A','B'])
        self.assertIs(v[0],row);self.assertIsNone(v[1]['outcome']['filled'])
        self.assertIsNone(v[1]['promoted']);self.assertIsNone(v[1]['aux_net'])
        self.assertEqual(b['outcome']['slot_return'],.1)

    def test_cutoff(self):
        rows=[]
        for k in range(1,16):
            d='202601%02d'%k;nxt='202601%02d'%(k+1);later='202601%02d'%(k+2)
            for c in range(5):
                rows.append(dict(date=d,ts_code=str(c),name=str(c),f=dict.fromkeys(model.FEATURES,float(c)),
                    promoted=c%2,promotion_known_date=nxt,outcome=dict(filled=True,T=nxt,slot_return=.001*(c-1),status='CLOSED',known_date=later)))
        w,r=refit.fit_and_rank(rows,'20260114')
        self.assertEqual(w['profit_if_filled']['observations'],60)
        self.assertEqual(w['fill']['observations'],65)
        self.assertEqual(w['profit_if_filled']['last_label_available'],'20260114')
        self.assertEqual(len(r),5)
        for row in rows:
            if row['outcome']['known_date']>'20260114':row['outcome']['slot_return']=1234.
        w2,r2=refit.fit_and_rank(rows,'20260114');self.assertEqual(w,w2);self.assertEqual(r,r2)

if __name__=='__main__':unittest.main()
