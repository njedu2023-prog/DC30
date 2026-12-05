import datetime as dt
import unittest
import numpy as np
from scripts import compare_source_rankers as m


def row(d,c,v,known):
    return dict(date=d,ts_code=c,name=c,f={k:v for k in m.FEATURES},
                promoted=v>0,promotion_known_date=known,aux_net=v*.03,aux_known_date=known,
                outcome=dict(status='CLOSED',filled=True,T=known,known_date=known,slot_return=v*.01))


class RankTest(unittest.TestCase):
    def test_cross_section_rank(self):
        z,missing=m.ordinal([4,1,None,1,7]);np.testing.assert_allclose(z,[1/3,-2/3,0,-2/3,1])
        self.assertEqual(missing.tolist(),[0,0,1,0,0])
        np.testing.assert_equal(m.ordinal([3,3])[0],[0,0])
    def test_pairwise_unequal_missing_matters_common_missing_does_not(self):
        d='20260202'; raw=[row(d,str(n),n,'20260203') for n in range(3)]
        raw[0]['outcome']['slot_return']=None
        ranked=[dict(ts_code=str(n),**{a:float(-n) for a in m.ARMS},base_10_rank=n+1,tech_10_rank=[1,3,2][n],tech_Uopen_rank=n+1) for n in range(3)]
        ev=m.evaluate({d:ranked},raw)
        self.assertEqual(ev['10']['paired_vs_base']['tech_10']['resolvable'],1)
        self.assertAlmostEqual(ev['10']['paired_vs_base']['tech_10']['changed_deltas_mean'],.005)
        self.assertAlmostEqual(ev['aux']['paired_vs_base']['tech_10']['changed_deltas_mean'],.015)
        self.assertEqual(ev['10']['both_top_groups_settled_days']['tech_10'],0)
        self.assertEqual(ev['10']['paired_vs_base']['tech_Uopen']['identical'],1)
        raw[2]['outcome']['slot_return']=None
        self.assertEqual(m.evaluate({d:ranked},raw)['10']['paired_vs_base']['tech_10']['unk'],1)
    def test_only_matured_labels_and_full_order(self):
        rows=[]
        for n in list(range(22))+[32,34]:
            date=dt.date(2026,1,1)+dt.timedelta(days=n)
            for j,v in enumerate([-2.,-.8,-.2]):rows.append(row(date.strftime('%Y%m%d'),str(j),v,(date+dt.timedelta(days=2)).strftime('%Y%m%d')))
        out,fold=m.scoring(rows);self.assertEqual(len(out),2)
        for d,z in out.items():
            self.assertEqual(sorted(q['tech_10_rank'] for q in z),[1,2,3])
            self.assertTrue(all(q['tech_10']<0 for q in z))
        for r in rows:
            if r['date'].startswith('202602'):r['outcome']['slot_return']=200;r['aux_net']=300
        self.assertEqual(out,m.scoring(rows)[0]);self.assertLess(fold['202602']['training']['tech_10']['last_known'],'20260202')
    def test_only_explicit_nonfill_is_zero(self):
        r=row('20260105','a',1,'20260107');r['outcome'].update(filled=None,slot_return=None)
        self.assertIsNone(m.ret(r,'10'));r['outcome']['filled']=False
        self.assertEqual(m.ret(r,'aux'),0)
    def test_forbid_label_timestamp_leak(self):
        with self.assertRaises(ValueError):m.scoring([row('20260106','A',1,'20260106')])

    def test_afternoon_comparison_does_not_rebrand_legacy_weights(self):
        rows=[]
        for n in list(range(22))+[32,34]:
            d=dt.date(2026,1,1)+dt.timedelta(days=n);fmt=lambda n:(d+dt.timedelta(days=n)).strftime('%Y%m%d')
            for j in range(3):
                r=row(fmt(0),str(j),float(j),fmt(2));r['outcome'].update(planned_exit_clock='13:01',T=fmt(1),U=fmt(2),exit_date=fmt(2),exit_bar_end='13:02:00')
                rows.append(r)
        out,fold=m.scoring(rows,clock='13:01')
        self.assertIn('tech_1301',fold['202602']['training']);self.assertNotIn('tech_10',fold['202602']['training'])
        scores=next(iter(out.values()));self.assertEqual(sorted(z['tech_1301_rank'] for z in scores),[1,2,3])
        self.assertEqual(m.evaluate(out,rows,clock='13:01')['1301']['universe'],6)
        with self.assertRaisesRegex(ValueError,'does not match'):m.scoring(rows,clock='10:00')
        rows[0]['outcome']['exit_bar_end']='10:01:00'
        with self.assertRaisesRegex(ValueError,'execution evidence'):m.scoring(rows,clock='13:01')
