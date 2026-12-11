import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BASE=Path(__file__).resolve().parents[1]/'research/upstream_capture'
def readmod(name):
    spec=importlib.util.spec_from_file_location(name,BASE/(name+'.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=readmod('dc30_exit_archive');pub=readmod('dc30_exit_archive_publish')
class ArchiveTest(unittest.TestCase):
    def test_archive_starts_at_the_execution_policy_minute(self):
        from src.dc30.exit_policy import planned_exit_fields
        for u in ("20261211", "20261214", "20261215"):
            self.assertEqual(m.first_exit_bar(u,u),planned_exit_fields(u)["first_exit_bar_end"]+":00")
        self.assertEqual(m.first_exit_bar("20261211","20261214"),"09:31:00")

    def test_full_daily_calendar_required_and_holiday(self):
        vals=[{'exchange':'SSE','cal_date':'2026120'+str(i),'is_open':(0 if i in (5,6) else 1)} for i in range(3,9)]
        q=mock.Mock();q.query.return_value=vals
        ds=m.calendar(q,'20261203','20261208')
        cal=m.days_json(ds,'20261204','20261207','20261208')
        self.assertEqual([r['is_open'] for r in cal['days']],[1,0,0,1,1])
        q.query.return_value=vals[:-1]
        with self.assertRaises(m.Stop):m.calendar(q,'20261203','20261208')
    def test_target_no_earlier_price_and_missing_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            c,d='600001.SH','20261204';p=m.path_min(Path(tmp),d,c)
            def bar(tm,price):
                return dict(ts_code=c,trade_time='2026-12-04 '+tm,open=price,close=price,high=price,low=price,vol=1,amount=1)
            def save(rows):m.store_bars(p,m.normalized(rows,d,[c])[c])
            def state():return m.anchor_state(p,c,d,'13:02:00',{'high':12,'low':10,'close':12},{'up_limit':12,'down_limit':10})
            save([bar('13:01:00',12),bar('13:03:00',12)]);self.assertEqual(state(),'MISSING_MINUTES')
            save([bar('13:02:00',10)]);self.assertEqual(state(),'VERIFIED_OPPORTUNITY')
            with self.assertRaises(m.Stop):save([bar('13:02:00',12)])
            with self.assertRaises(m.Stop):m.normalized([bar('13:02:00',12)]*2,d,[c])
            with self.assertRaises(m.Stop):m.normalized([bar('13:02:00',12)],'20261203',[c])
    def test_cap_and_write_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'budget.json';m.write(p,{'requests':m.DAILY_BUDGET})
            with self.assertRaises(m.Stop):m.API(p,'20261206').query('trade_cal',{},[])
        self.assertEqual(pub.BRANCH,'dc30-minute-archive')
        self.assertFalse(pub.ALLOWED.fullmatch('data/raw/2026/20261204/daily.csv'));self.assertFalse(pub.ALLOWED.fullmatch('.github/workflows/daily_fetch.yml'))
        self.assertTrue(pub.ALLOWED.fullmatch('data/dc30_exit_archive/sessions/20261204/minute/1min/600001.SH.csv'))
    def test_weekend_after_friday_freezes_future_exits_without_querying_future_minutes(self):
        from types import SimpleNamespace
        class LocalFixture:
            def __init__(self):self.minutes=[]
            def query(self,name,params,fields):
                if name=='trade_cal':
                    b=m.day(params['start_date']);end=m.day(params['end_date'])
                    return [{'exchange':'SSE','cal_date':(b+m.dt.timedelta(days=i)).strftime('%Y%m%d'),
                             'is_open':int((b+m.dt.timedelta(days=i)).weekday()<5)} for i in range((end-b).days+1)]
                self.minutes.append(params)
                return []
        with tempfile.TemporaryDirectory() as tmp:
            a=SimpleNamespace(out=Path(tmp)/'out',raw=Path(tmp)/'raw',main_sha='a'*40)
            fixture=LocalFixture()
            group=dict(codes=['000001.SZ'],complete=True,unresolved=[],input_hashes={})
            with mock.patch.object(m,'pool',return_value=group):
                res=m.scan(a,fixture,'20261206')
            self.assertEqual(res['status'],'ARCHIVE_SCANNED')
            self.assertEqual(m.fetchj(a.out/'calendar/20261203.json')['U'],'20261207')
            self.assertEqual(m.fetchj(a.out/'calendar/20261204.json')['U'],'20261208')
            self.assertEqual(len(fixture.minutes),1)
            self.assertTrue(fixture.minutes[0]['start_date'].startswith('2026-12-04'))
            z=m.fetchj(a.out/'coverage/20261202.json');self.assertFalse(z['complete'])
            self.assertEqual(z['earlier_unverified'],['000001.SZ'])
            self.assertFalse((a.out/'sessions/20261207').exists())
    def test_workflow_isolation(self):
        y=(BASE/'dc30_exit_archive.yml').read_text();self.assertIn('branches: [main]',y);self.assertIn('ref: dc30-minute-archive',y)
        self.assertNotIn('git push', y);self.assertNotIn('workflow_run:',y);self.assertNotIn('data/dc30_exit_archive/',y.split('permissions:')[0])

    def test_prior_gap_retried_after_later_opportunity(self):
        from types import SimpleNamespace
        class ClosedSession(m.dt.datetime):
            @classmethod
            def now(cls,tz=None):
                fixed=cls(2026,12,7,20,15,tzinfo=m.TZ)
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
        self.enterContext(mock.patch.object(m.dt,'datetime',ClosedSession))
        c='600001.SH'
        dates=['20261201','20261202','20261203','20261204','20261207','20261208','20261209']
        ds={d:1 for d in dates}
        class Fake:
            def __init__(self):self.calls=[];self.backfill=False
            def query(self,name,params,fields):
                if name!='stk_mins':raise AssertionError(name)
                sd=params['start_date'][:10];self.calls.append(sd)
                if sd=='2026-12-04' and not self.backfill:return []
                tm='13:02:00' if sd=='2026-12-04' else '09:31:00'
                return [dict(ts_code=c,trade_time=sd+' '+tm,open=11,close=11,high=11,low=11,vol=1,amount=11)]
        def group(raw,d,prev,opens):return dict(codes=[c] if d=='20261202' else [],complete=True,unresolved=[],input_hashes={})
        def dailies(*args):
            return {'daily':{c:dict(open=11,high=12,low=10,close=11,vol=1,amount=11)},'stk_limit':{c:dict(up_limit=12,down_limit=10)}},{}
        with tempfile.TemporaryDirectory() as tmp:
            a=SimpleNamespace(out=Path(tmp)/'out',raw=Path(tmp)/'raw',main_sha='a'*40);api=Fake()
            path=a.out/'coverage/20261202.json'
            with mock.patch.object(m,'pool',side_effect=group),mock.patch.object(m,'calendar',return_value=ds),mock.patch.object(m,'load_day',side_effect=dailies):
                m.scan(a,api,'20261207')
                rec=m.fetchj(path)
                self.assertEqual(api.calls,['2026-12-04','2026-12-07'])
                self.assertEqual(rec['per_session']['20261207'][c]['state'],'VERIFIED_OPPORTUNITY')
                self.assertFalse(rec['complete']);self.assertEqual(rec['earlier_unverified'],[c])
                self.assertEqual(rec['still_tracking'],[])
                api.calls.clear();api.backfill=True
                m.scan(a,api,'20261207')
                rec=m.fetchj(path);self.assertEqual(api.calls,['2026-12-04'])
                self.assertTrue(rec['complete']);self.assertEqual(rec['earlier_unverified'],[])
