import json
from pathlib import Path
from unittest import TestCase
from scripts import render_rank_review as rr
from scripts import compare_source_rankers as m


class HumanReview(TestCase):
    def test_two_scores_explained_including_fill_and_missing(self):
        rows=[dict(f={k:1 for k in m.FEATURES},fill_score=.8),dict(f={k:3 for k in m.FEATURES},fill_score=.6)]
        rows[0]['f']['bias5']=None
        n=len(m.FEATURES);model=dict(mean=.04,columns=[0,n+list(m.FEATURES).index('bias5')],coef=[.1,.04],mu=[0,0])
        x=m.design(rows,{'D':[0,1]})
        for q,z in zip(rows,m.pred(model,x)):q['tech_10']=q['fill_score']*z
        contrib=rr.explain(rows,model,0,1)
        self.assertAlmostEqual(sum(contrib.values()),rows[0]['tech_10']-rows[1]['tech_10'])
        self.assertNotEqual(contrib['字段缺失情况'],0.);self.assertNotEqual(contrib['预计可买性差异'],0.)
    def test_frozen_latest_table_full(self):
        d=Path(__file__).resolve().parents[1]/'reports/20261204/rank-research'
        a=json.loads((d/'latest-research.json').read_bytes())
        folds=json.loads((d/'folds.json').read_bytes());doc=rr.render(a,folds,json.loads((d/'buyable-seal.json').read_bytes()))
        self.assertEqual(doc,(d/'manual-review.md').read_text(encoding='utf8'))
        self.assertEqual(sum(1 for line in doc.splitlines() if line.startswith('| ') and line[2:3].isdigit()),a['pool_size'])
        a['rows'].pop()
        with self.assertRaises(ValueError):rr.render(a,folds)
    def test_chart_uses_latest_knowable_snapshot_not_equal_to_training_warmup(self):
        d=Path(__file__).resolve().parents[1]/'reports/20261204/rank-research'
        s=json.loads((d/'chart-context.json').read_bytes());r=json.loads((d/'latest-research.json').read_bytes())
        self.assertEqual(rr.chart_table(s,r),(d/'chart-review.md').read_text(encoding='utf8'))
        self.assertEqual(sum(q['technicals']['ma60'] is not None for q in s['rows']),22)
        s['date']='20261203'
        with self.assertRaises(ValueError):rr.chart_table(s,r)
