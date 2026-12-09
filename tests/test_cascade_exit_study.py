import csv
import datetime as dt
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from cascade import exit_study as s, quant_export as export
from cascade.forward_training import digest
from test_cascade_ledger import BookQuotes, C

class Repo:
    def __init__(self,path):self.path=path;self.index={}
    def read(self,k):return (self.path/k).read_bytes()

class StudyTests(unittest.TestCase):
    def test_complete_partial_and_conflicting_minutes(self):
        t='20261208';keys=s.minute_keys(t,C)
        with tempfile.TemporaryDirectory() as folder:
            a,b=[Repo(Path(folder)/v) for v in ('main','archive')]
            def write(repo,key,times,price=10):
                path=repo.path/key;path.parent.mkdir(parents=True,exist_ok=True);repo.index[key]='a'*40
                with path.open('w') as f:
                    w=csv.writer(f);w.writerow(('ts_code','trade_time','open','high','low','close','vol'))
                    for tm in times:w.writerow([C,'2026-12-08 '+tm,price,12,9,11,100])
            self.assertEqual(s.minute_stats(t,C,10,a,b)['status'],'MISSING')
            write(a,keys[0],['09:31:00'])
            self.assertIsNone(s.minute_stats(t,C,10,a,b)['high_from_entry'])
            write(b,keys[2],s.GRID)
            v=s.minute_stats(t,C,10,a,b);self.assertEqual((v['status'],v['minutes']),('COMPLETE',240))
            self.assertAlmostEqual(v['high_from_entry'],.2)
            write(a,keys[0],['09:31:00'],11)
            self.assertEqual(s.minute_stats(t,C,10,a,b)['status'],'CONFLICT_OR_INVALID')
    def test_rolled_net_after_cost_only_when_demonstrated(self):
        q=BookQuotes();n=Decimal
        q.x['20261209',C]=dict(state='BLOCKED',suspended=True,reason='HALTED')
        q.x['20261210',C]=dict(state='SOLD',reason='MINUTE',bar_end='09:31:00',price=n('5.5'),reference=n('5'),close=n('5.6'))
        args=(q,'20261208','20261209',C,'13:01')
        self.assertNotIn('net_return',s.final_exit(*args,'20261209'))
        pos=s.final_exit(*args,'20261210')
        self.assertEqual((pos['sell_date'],pos['sell_time']),('20261210','09:30:00'))
        self.assertAlmostEqual(pos['net_return'],.0955)
        q.x['20261209',C]=dict(state='UNKNOWN',reason='MINUTE_GAP')
        self.assertEqual(s.final_exit(*args,'20261210')['status'],'EXIT_UNKNOWN')
    def test_cash_pending_and_full_group_baseline(self):
        rows=[dict(final_status=k,filled_net=y,seat_net=v) for k,y,v in
              [('SETTLED',.1,.1),('SETTLED',-.04,-.04),('NO_FILL',None,0),('DEFERRED',None,None)]]
        a=s.stats(rows);self.assertEqual((a['positive'],a['closed'],a['no_fill'],a['deferred'],a['unknown']),(1,2,1,1,1))
        self.assertIsNone(a['seat_mean']);self.assertAlmostEqual(a['closed_mean'],.03)
        self.assertAlmostEqual(s.stats(rows[:3])['seat_mean'],.02)
        self.assertIsNone(s.stats([])['seat_mean'])
    def test_no_post_decision_input_and_asof_export(self):
        data=Path(__file__).resolve().parents[1]/'docs/data'
        if not (data/'exit-study/index.json').exists():self.skipTest('no published study yet')
        si=json.loads((data/'exit-study/index.json').read_text())
        j=next(x for x in si['days'] if x['D']=='20261207')['revisions'][0]
        cutoff=dt.datetime.fromisoformat(j['observed_at']);opts=dict(start='20261207',end='20261207',reconstructed=True)
        _,base=export.build(data,cutoff,**opts);_,rows=export.build(data,cutoff,exit_study=True,**opts)
        _,before=export.build(data,cutoff-dt.timedelta(microseconds=1),exit_study=True,**opts)
        self.assertEqual([r['X'] for r in rows],[r['X'] for r in base]);self.assertTrue(rows)
        self.assertTrue(all(r['post_decision_audit'] is None for r in before))
        self.assertEqual(sum(r['target_available']['final_exit'] for r in rows),36)
        self.assertEqual(si['days'][0]['revisions'][0]['sha256'],digest(json.loads((data/'exit-study'/j['path']).read_text())))
