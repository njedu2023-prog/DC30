import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from cascade import daily,forward_training as ft,quant_export as export,quant_features as q

ROOT=Path(__file__).resolve().parents[1]


class QuantPanel(unittest.TestCase):
    def test_registry_units_roster_and_windows(self):
        official=json.loads((ROOT/'docs/data/forward-training/contract-v1.json').read_bytes())
        self.assertEqual(official,q.contract())
        self.assertEqual(set(ft.m.FEATURES),{k[6:] for k in q.FAMILIES if k.startswith('input.')})
        self.assertFalse(any(k.startswith(('y.','prediction.','T.','U.')) for k in q.FAMILIES))
        days=['2026120'+str(i) for i in range(1,6)]
        rows=[{'trade_date':d,'close':11,'pre_close':10,'vol':1000} for d in days]
        self.assertAlmostEqual(q.window_features(rows,days)['return_5'],1.1**5-1)
        self.assertIsNone(q.window_features(rows[1:],days)['return_5'])
        self.assertEqual(q.window_features(rows,days)['max_drawdown_5'],0)
        rows[-1]['close']=9
        self.assertAlmostEqual(q.window_features(rows,days)['max_drawdown_5'],-.1)
        s=q.industry_context([('A',.1),('A',-.2),('B',.3),('',.1)],['A','A'])
        self.assertEqual(s['A']['industry_up_share'],.5);self.assertEqual(s['B']['industry_firstboards'],0)

    def test_rank_ties_and_mask(self):
        f={'rows':[dict(code=str(i),inputs={'turnover':v},context={'industry':'A'}) for i,v in enumerate([1,1,2,None])]}
        vectors=[v for _,v in q.cohort_vectors(f)]
        for i in (0,1):self.assertAlmostEqual(vectors[i]['pool.turnover_pct'],1/3)
        self.assertIsNone(vectors[3]['pool.turnover_pct']);self.assertEqual(vectors[2]['pool.industry_share'],1)
        self.assertEqual(q.coverage(f)['中期动量与风险'],dict(observed=0,possible=36))

    def test_asof_join_lineage_and_unknown(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);root=base/'forward-training';day='20261207';t0='2026-12-07T19:30:00+08:00';t1='2026-12-08T18:30:00+08:00'
            code='000001.SZ';r={'code':code,'name':'sample','inputs':{},'context':{},'prediction':{}}
            d=dict(D=day,T='20261208',U='20261209',forward=True,rows=[{'code':code}],frozen_at=t0,model_version='test',upstream_sha='a'*40)
            daily.save(base/'days'/(day+'.json'),d)
            f=dict(**{k:v for k,v in d.items() if k!='rows'},schema=ft.FEATURE_SCHEMA,origin='at_freeze',recorded_at=t0,
                   upstream_repository=ft.s.REPO,model_sha256='b'*64,frozen_list_sha256=ft.digest(d),rows=[r],context={})
            fp='features/'+day+'.json';daily.save(root/fp,f)
            y=[dict(code=code,promoted=False,seat_net_return=0.,net_return=None,status='NO_FILL',reason='OPEN_AT_UPPER_LIMIT')]
            lab=dict(D=day,T=d['T'],U=d['U'],schema=ft.LABEL_SCHEMA,upstream_repository=ft.s.REPO,rows=y,
                     rows_sha256=ft.digest(y),observed_at=t1,as_of='20261208')
            lp='labels/'+day+'-'+ft.digest(lab)[:20]+'.json';daily.save(root/lp,lab)
            entry=dict(D=day,n=1,feature_path=fp,origin=f['origin'],revisions=[dict(path=lp,as_of='20261208',observed_at=t1,rows_sha256=ft.digest(y))])
            daily.save(root/'index.json',dict(days=[entry]))
            before=export.stamp(t0);after=export.stamp(t1)
            m,rows=export.build(base,before,profit_target="maturity",evaluation_start='20261208')
            self.assertEqual(m['labelled_profit'],0);self.assertIsNone(rows[0]['y']['promoted'])
            self.assertEqual(rows[0]['missing']['ext.return_5'],'not_collected_in_vintage');self.assertNotIn('t_auction',rows[0]['X'])
            self.assertEqual(export.build(base,after,profit_target="maturity")[1][0]['y']['seat_net_return'],0)
            with self.assertRaises(ValueError):export.build(base,after,profit_target="maturity",evaluation_start='20261208')
            bad=dict(lab,rows=[dict(y[0],promoted=True)]);daily.save(root/lp,bad)
            with self.assertRaisesRegex(ValueError,'integrity'):export.build(base,after,profit_target="maturity")
            daily.save(root/lp,lab)
            f.update(origin='pinned_reconstruction',recorded_at=t1);daily.save(root/fp,f)
            entry['origin']=f['origin'];daily.save(root/'index.json',dict(days=[entry]))
            self.assertEqual(export.build(base,before,profit_target="maturity",reconstructed=True)[1],[])
            self.assertEqual(export.build(base,after,profit_target="maturity")[1],[])
            self.assertEqual(len(export.build(base,after,profit_target="maturity",reconstructed=True)[1]),1)


if __name__=='__main__':unittest.main()
