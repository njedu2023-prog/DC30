import unittest
from cascade.model_metrics import ModelMetrics


class ModelMetricsTest(unittest.TestCase):
    def test_scopes_versions_missing_cash_and_baseline(self):
        obs = [{'code': str(i), 'promoted': i % 2 == 0} for i in range(11)]
        pool = [dict(code=str(i), profit_rank=i+1, promotion_rank=11-i, promotion_probability=0.5,
                     status='SETTLED', net_return=0.1) for i in range(11)]
        pool[0].update(status='NO_FILL', net_return=None)
        pool[-1].update(net_return=-0.2)
        met = ModelMetrics({'daily':[dict(D='20261201',T='20261202', observations=obs)]})
        known = dict(D='20261201',T='20261202', model_version='v1',status='READY',forward=True,rows=pool)
        met.add(known)
        met.add(dict(known, model_version='v2', D='20261203', rows=[dict(r,status='EXIT_UNKNOWN',net_return=None) for r in pool]))
        met.add(dict(known, status='BACKTEST', forward=False, D='20261106'))
        a,b,c = sorted(met.rows(), key=lambda r:(r['scope']!='forward',r['version']))
        self.assertEqual((a['wins'],a['settled'],a['cash'],a['known'],a['top']),(9,9,1,10,10))
        self.assertAlmostEqual(a['mean'],.09)
        self.assertAlmostEqual(a['spread'],.09-.7/11)
        self.assertEqual((a['promo10_hits'],a['promo_hits'],a['brier']), (5,6,.25))
        self.assertEqual((b['mean'],b['brier'],b['spread'],b['known']), (None,None,None,0))
        self.assertEqual((c['scope'],c['promo_known']), ('replay',0))
