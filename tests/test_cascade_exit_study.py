import csv
import datetime as dt
import json
import tempfile
import unittest
from copy import deepcopy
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
    def test_mx04s_exit_preserves_frozen_role_and_sd01_before_entry(self):
        row=dict(code=C,profit_rank=1,base_profit_rank=7,promotion_rank=2,mx04s_role='稳健席',mx04s_c_rank=4,
                 mx04s_score_source='MX02-C',sd01_profit_rank=10,sd01_profit_score=.04)
        day=dict(D='20261230',T='20261231',U='20270104',model_version=s.MX04S_ID,rows=[row])
        result=s.observation(day,row,dict(status='PENDING',reason='AWAITING_ENTRY_DAY'),None,None,None,day['D'])
        self.assertIsNone(result['filled_net'])
        for key in s.MX04S_COLS:
            self.assertEqual(result[key],row[key])
        stamp='2026-12-30T20:00:00+08:00'
        doc=dict(D=day['D'],T=day['T'],U=day['U'],schema=s.VERSION,model=s.MX04S_ID,rows=[result],
                 upstream=s.REPO,as_of=day['D'],observed_at=stamp,simulation_only=True,frozen_hash=digest(day))
        result.update(mx04s_role='大赢家席')
        with self.assertRaisesRegex(ValueError,'MX04-S comparison'):
            s.history_snapshot(doc,dict(as_of=day['D'],observed_at=stamp,sha256=digest(doc)),day)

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
    def test_history_uses_latest_correction_per_cutoff_and_keeps_exit_dates(self):
        data=Path(__file__).resolve().parents[1]/'docs/data'
        root=data/'exit-study'; entry=next(d for d in s.ft.read(root/'index.json')['days'] if d['D']=='20261207')
        day=s.ft.read(data/'days'/'20261207.json')
        # The initial three revisions are immutable; later corrections are additional vintages.
        revisions=entry['revisions'][:3]
        first_run=s.exit_history(root,day,revisions,'20261211')
        snapshots=first_run['snapshots']
        self.assertEqual([x['as_of'] for x in snapshots],sorted(set(r['as_of'] for r in revisions)))
        market_day=next(x for x in snapshots if x['as_of']=='20261209')
        correction=[r for r in revisions if r['as_of']=='20261209'][-1]
        self.assertEqual(market_day['sha256'],correction['sha256'])
        self.assertEqual(market_day['exit_dates'],['20261209'])
        self.assertEqual(market_day['groups']['profit10']['holding'],1)
        self.assertEqual(market_day['groups']['profit10']['closed'],9)
        rolled=next(x for x in snapshots if x['as_of']=='20261210')
        group=rolled['groups']['profit10']
        self.assertEqual((group['closed'],group['positive'],group['holding']),(10,1,0))
        self.assertAlmostEqual(group['net_sum']/group['closed'],-.04448956975352568)
        self.assertEqual(rolled['exit_dates'],['20261209','20261210'])
        # Re-running checks the immutable revision identities without re-reading old minute payloads.
        with tempfile.TemporaryDirectory() as empty:
            again=s.exit_history(Path(empty),day,revisions,'20261211',first_run)
            self.assertEqual(again,first_run)

    def test_history_refuses_reranked_or_future_outcomes(self):
        data=Path(__file__).resolve().parents[1]/'docs/data'
        root=data/'exit-study'; entry=next(d for d in s.ft.read(root/'index.json')['days'] if d['D']=='20261207')
        day=s.ft.read(data/'days'/'20261207.json');rev=entry['revisions'][0]
        doc=s.ft.read(root/rev['path'])
        for change,error in ((dict(profit_rank=99),'rank mismatch'),(dict(exit_date='20261214'),'settlement')):
            altered=deepcopy(doc)
            next(r for r in altered['rows'] if r['final_status']=='SETTLED').update(change)
            with self.assertRaisesRegex(ValueError,error):
                s.history_snapshot(altered,dict(rev,sha256=digest(altered)),day)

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
