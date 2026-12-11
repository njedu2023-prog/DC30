import gzip
import json
import tempfile
import unittest
from pathlib import Path
from scripts import export_exit_watchlist as w


class CaptureList(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.d = '20261204'
        self.rows = [{'date':self.d,'ts_code':c,'promotion_score_rank':i,'base_10_rank':3-i,
                      'outcome': {'filled': False, 'status':'NO_BUY'}, 'base_10':-i}
                     for i,c in enumerate(['600001.SH','000001.SZ'],1)]

    def freeze(self,**kw):
        p = self.root/'rank.json'
        obj = dict(D=self.d,pool_size=2,mode='RESEARCH_COMPARISON_NOT_PRODUCTION',
                   source_head=w.LEGACY_SINGLE_SOURCE_HEAD,rows=self.rows)
        obj.update(kw)
        p.write_text(json.dumps(obj))
        return p

    def test_whole_universe_even_negative_and_no_fill(self):
        v = w.export(self.freeze(),self.d)
        self.assertEqual(v['codes'],['000001.SZ','600001.SH'])
        self.assertEqual([x['base_10_rank'] for x in v['members']],[1,2])
        self.assertNotIn('outcome',v['members'][0])
        cap = v['capture']
        self.assertIsNone(cap['session_calendar']['T'])
        self.assertIsNone(cap['session_calendar']['U'])
        self.assertEqual(cap['U']['ending_stamp_intervals_inclusive'],[['10:20:00','11:30:00'],['13:01:00','15:00:00']])
        self.assertEqual(cap['later_sessions']['ending_stamp_intervals_inclusive'][0][0],'09:31:00')

    def test_capture_uses_planned_exit_session_when_known(self):
        self.assertEqual(w.capture_plan('20261204')['U']['ending_stamp_intervals_inclusive'][0][0],'10:01:00')
        self.assertEqual(w.capture_plan('20261207')['scheduled_exit_clock'],'13:01')
        self.assertEqual(w.capture_plan('20261207')['session_calendar']['U'],'20261207')

    def test_new_target_ranks_preserved_alongside_unchanged_pool(self):
        rows=[dict(r,base_1301_rank=r['base_10_rank'],tech_1301_rank=r['base_10_rank']) for r in self.rows]
        for r in rows:del r['base_10_rank']
        v=w.export(self.freeze(rows=rows,profit_model_target_exit_clock='13:01'),self.d)
        self.assertEqual([r['tech_1301_rank'] for r in v['members']],[1,2])
        self.assertEqual(v['capture']['scheduled_exit_clock'],'10:19')

    def test_partial_duplicate_malformed_or_other_repo_refused(self):
        for change in [dict(pool_size=20),dict(D='20261203'),dict(source_repo='other'),
                       dict(rows=[self.rows[0]]*2),
                       dict(rows=[self.rows[0],dict(self.rows[1],base_10_rank=2)]),
                       dict(rows=[self.rows[0],dict(self.rows[1],date='20261203')])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                w.export(self.freeze(**change),self.d)

    def test_panel_audit_matching_and_complete(self):
        p=self.root/'panel.jsonl.gz'
        with gzip.open(p,'wt') as f:
            for row in self.rows+[dict(self.rows[0],date='20261203')]:
                f.write(json.dumps({k:row[k] for k in ('date','ts_code','outcome')})+'\n')
        a=self.root/'audit.json'
        au=dict(input_manifest=dict(repository=w.SOURCE,head='abc'),sha256=w.digest(p),
                dates={self.d:dict(counts={'candidates':2},pool_complete_under_snapshots=True)})
        a.write_text(json.dumps(au))
        self.assertEqual(w.export(p,self.d,a)['pool_size'],2)
        au['dates'][self.d]['pool_complete_under_snapshots']=False
        a.write_text(json.dumps(au))
        with self.assertRaises(ValueError):w.export(p,self.d,a)
        au['sha256']='wrong'
        a.write_text(json.dumps(au))
        with self.assertRaises(ValueError):w.export(p,self.d,a)


if __name__=='__main__':unittest.main()
