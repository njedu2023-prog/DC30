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
    def test_new_target_requires_matched_columns_and_training(self):
        d=Path(__file__).resolve().parents[1]/'reports/20261204/rank-research'
        a=json.loads((d/'latest-research.json').read_bytes());folds=json.loads((d/'folds.json').read_bytes())
        self.assertEqual(rr.rank_keys(a)[0],'10:00')
        a['profit_model_target_exit_clock']='13:01'
        with self.assertRaises(ValueError):rr.rank_keys(a)
        # Synthetic, explicitly retagged fixture to exercise the afternoon schema.
        for r in a['rows']:
            for k in ('tech_10','base_10','tech_10_rank','base_10_rank'):
                r[k.replace('_10','_1301')]=r.pop(k)
        training=folds[a['D'][:6]]['training'];training['tech_1301']=training.pop('tech_10')
        doc=rr.render(a,folds)
        self.assertIn('盈利排序目标均为 T+1 13:01',doc)
        self.assertEqual(sum(l.startswith('| ') and l[2:3].isdigit() for l in doc.splitlines()),a['pool_size'])
        self.assertEqual(rr.chart_table(json.loads((d/'chart-context.json').read_bytes()),a),(d/'chart-review.md').read_text())
    def test_chart_uses_latest_knowable_snapshot_not_equal_to_training_warmup(self):
        d=Path(__file__).resolve().parents[1]/'reports/20261204/rank-research'
        s=json.loads((d/'chart-context.json').read_bytes());r=json.loads((d/'latest-research.json').read_bytes())
        self.assertEqual(rr.chart_table(s,r),(d/'chart-review.md').read_text(encoding='utf8'))
        self.assertEqual(sum(q['technicals']['ma60'] is not None for q in s['rows']),22)
        s['date']='20261203'
        with self.assertRaises(ValueError):rr.chart_table(s,r)
