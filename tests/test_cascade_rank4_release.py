"""Release cutover and nomination invariants. No price service or vendor data required."""
import copy
import random
import unittest
from unittest.mock import patch
from cascade import daily, model as m, profit_research
from cascade.ledger import build_ledger


def pool(d):
    rng = random.Random(0)
    return [dict(date=d, ts_code=f'600{i:03d}.SH', name='fixture',
                 f={f: None if rng.randrange(8)==0 else rng.randrange(7) for f in m.FEATURES})
            for i in range(32)]


class Calendar:
    sessions = []
    def schedule(self, d): return '20261208','20261209'


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.model = m.load_model()

    def test_cutover_on_signal_date_and_unchanged_promotion(self):
        prior = m.score(self.model, pool('20261204'), '20261204')
        current = m.score(self.model, pool(m.R4_START), m.R4_START)
        old = {r['code']: r for r in prior}
        self.assertEqual(m.version_for_day(self.model,'20261204'),self.model['model_id'])
        self.assertNotEqual(m.version_for_day(self.model,m.R4_START),self.model['model_id'])
        self.assertEqual(set(old),{r['code'] for r in current})
        self.assertTrue(all('base_profit_score' not in r for r in prior))
        for r in current:
            b=old[r['code']]
            for k in ('promotion_rank','promotion_probability'):
                self.assertEqual(r[k],b[k])
            self.assertEqual((r['base_profit_score'],r['base_profit_rank']),(b['profit_score'],b['profit_rank']))
            self.assertAlmostEqual(r['profit_score'],b['profit_score']+r['rank4_score_adjustment'], places=15)
        self.assertEqual(current,m.score(self.model,reversed(pool(m.R4_START)),m.R4_START))

    def test_official_nominations_and_receipts_come_from_new_top_ten(self):
        rows = m.score(self.model, pool(m.R4_START), m.R4_START)
        version = m.version_for_day(self.model,m.R4_START)
        d=dict(D=m.R4_START,T='20261208',U='20261209',frozen_at='2026-12-07T18:00:00+08:00',
               rows=rows,forward=True,status='READY',model_version=version)
        orders=[a['trades'][0] for a in build_ledger([d],Calendar(),m.R4_START)['accounts']]
        self.assertEqual([o['code'] for o in orders],[r['code'] for r in rows[:10]])
        self.assertTrue(all(o['freeze']['model_version']==version for o in orders))
        self.assertTrue(any(r['base_profit_rank']>10 for r in rows[:10]))
        self.assertEqual(profit_research.model_card(self.model,m.R4_START)['id'],version)

    def test_integrity_and_unusable_inputs(self):
        self.assertEqual(m.score(self.model,[],m.R4_START),[])
        with patch.object(m,'R4_SHA256','0'*64),self.assertRaisesRegex(ValueError,'digest mismatch'):
            m.score(self.model,[],m.R4_START)
        with self.assertRaisesRegex(ValueError,'base/version mismatch'):
            m.score(dict(self.model,_artifact_sha256='0'*64),[],m.R4_START)
        one = pool(m.R4_START)[0]
        one['f'] = dict.fromkeys(m.FEATURES,None)
        rows=m.score(self.model,[one,dict(one,ts_code='000001.SZ')],m.R4_START)
        self.assertEqual([r['code'] for r in rows],['000001.SZ',one['ts_code']])
        self.assertEqual(rows[0]['rank4_score_adjustment'],rows[1]['rank4_score_adjustment'])

if __name__=='__main__':unittest.main()
