import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from cascade import schedule_guard as g
from cascade.source import BJ

def when(s):return dt.datetime.fromisoformat(s).replace(tzinfo=BJ)
F={'20261204':True,'20261205':False,'20261206':False,'20261207':True,'20261208':True}

class ScheduleGuard(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.out=Path(self.tmp.name)/'data'
        d='20261204';frozen='2026-12-04T19:31:00+08:00'
        rows=[dict(code=f'600{i:03d}.SH',profit_rank=i,promotion_rank=12-i) for i in range(1,12)]
        day=dict(D=d,T='20261207',U='20261208',rows=rows,forward=True,status='READY',pool_size=len(rows),
                 frozen_at=frozen,upstream_repository=g.s.REPO,model_version='v',source_pool_digest='a'*64)
        orders=[dict(rank=r['profit_rank'],trades=[dict(D=d,planned_exit_clock='13:01',code=r['code'],rank=r['profit_rank'],
                    freeze=dict(model_version='v',frozen_at=frozen))]) for r in rows[:10]]
        files={'days/'+d:day,'latest':day,'history':dict(dates=[d]),
               'exits/'+d:dict(D=d,ranking_status='READY',exit_clock='13:01',rows=rows),'ledger':dict(schema=g.LEDGER_SCHEMA,funding_policy=g.FUNDING,as_of=d,accounts=orders)}
        for name,obj in files.items():
            p=self.out/(name+'.json');p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj))
    def test_skip_same_valid_release_and_run_next_date(self):
        self.assertTrue(g.receipt(self.out,'20261204')[0])
        self.assertEqual('skip',g.decision(when('2026-12-04 20:15'),F,self.out)[0])
        self.assertEqual(('run','20261207'),g.decision(when('2026-12-07 19:30'),F,self.out)[:2])
    def test_ledger_migration_runs_once(self):
        p=self.out/'ledger.json';b=g.read(p); good=p.read_bytes()
        b.pop('funding_policy');p.write_text(json.dumps(b))
        self.assertEqual('run',g.decision(when('2026-12-04 20:15'),F,self.out)[0])
        p.write_bytes(good)
        self.assertEqual('skip',g.decision(when('2026-12-04 20:15'),F,self.out)[0])
    def test_holiday_and_late_recovery(self):
        self.assertEqual('skip',g.decision(when('2026-12-07 19:30'),dict(F,**{'20261207':False}),self.out)[0])
        self.assertEqual(('run','20261207'),g.decision(when('2026-12-08 07:40'),F,self.out,'20261207')[:2])
        self.assertEqual('skip',g.decision(when('2026-12-08 09:15'),F,self.out,'20261207')[0])
        with self.assertRaises(ValueError):g.decision(when('2026-12-08 20:15'),F,self.out,'20261207')
    def test_partial_or_duplicate_paper_delivery_is_never_a_success(self):
        p=self.out/'ledger.json'; b=g.read(p);a=b['accounts'][0]
        a['trades'].append(next(o.copy() for o in a['trades'] if o['D']=='20261204'));p.write_text(json.dumps(b))
        self.assertFalse(g.receipt(self.out,'20261204')[0])
        p=self.out/'days/20261204.json';v=g.read(p);v.update(status='DATA_PENDING',forward=False,rows=[]);p.write_text(json.dumps(v))
        self.assertIn('DATA_PENDING',g.receipt(self.out,'20261204')[1])
    def test_verified_empty_is_final(self):
        d='20261204';p=self.out/'days'/f'{d}.json';v=g.read(p);v.update(status='EMPTY',pool_size=0,rows=[])
        for dest in (p,self.out/'latest.json'):dest.write_text(json.dumps(v))
        p=self.out/'exits'/f'{d}.json';v=g.read(p);v.update(ranking_status='EMPTY',rows=[]);p.write_text(json.dumps(v))
        p=self.out/'ledger.json';v=g.read(p)
        for a in v['accounts']:a['trades']=[t for t in a['trades'] if t['D']!=d]
        p.write_text(json.dumps(v));self.assertTrue(g.receipt(self.out,d)[0])
