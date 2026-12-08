import datetime as dt,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from cascade import daily
from cascade.source import BJ,Incomplete,cal,target,historical_daily

class Archive:
    head='b'*40
    def __init__(self):
        self.obj={'D':'20261204','T':'20261207','U':'20261208','provider':'trade_cal','exchange':'SSE','days':[dict(cal_date=str(20261204+i),is_open=int(i in (0,3,4))) for i in range(5)]}
        self.index={'data/dc30_exit_archive/calendar/20261204.json':'x'}
    def record(self,k,d):return self.obj
    def read(self,k):return b'{}'
class Main:
    head='a'*40;index={}
class Quotes:
    sessions=[]
    def __init__(self,*_):pass
    def schedule(self,d):return '20261208','20261209'

class DailyTests(unittest.TestCase):
    def test_closed_and_missing_calendar(self):
        a=Archive();f,w=cal(a)
        self.assertEqual(target(dt.datetime(2026,12,6,19,tzinfo=BJ),f),'20261204')
        self.assertEqual(target(dt.datetime(2026,12,7,18,tzinfo=BJ),f),'20261207')
        a.obj['days'].pop(1)
        with self.assertRaises(Incomplete):cal(a)
    def test_missing_daily_at_time_stays_missing(self):
        self.assertEqual(historical_daily(Main(),'20261204',{}),b'')
    def test_ready_empty_pending_and_replay(self):
        a=self.launch_calendar()
        r=dict(D='20261207',T='20261208',U='20261209',captured_at='2026-12-07T19:00:00+08:00')
        with tempfile.TemporaryDirectory() as t,patch('cascade.daily.SourceQuotes',Quotes),patch('cascade.daily.s.candidates',return_value=([],r)):
            out=Path(t)
            old=out/'days/20261204.json'
            daily.save(old,dict(D='20261204',T='20261207',U='20261208',rows=[],status='READY',forward=True))
            original=old.read_bytes()
            d,book=daily.build(Main(),a,out,dt.datetime(2026,12,7,20,tzinfo=BJ))
            self.assertEqual((d['D'],d['status'],d['pool_size']),('20261207','EMPTY',0))
            self.assertEqual(book['forward_dates'],0)  # EMPTY has no nominations; old READY is outside scope.
            self.assertFalse(any(a['trades'] for a in book['accounts']))
            self.assertEqual(old.read_bytes(),original)
            frozen=(out/'days/20261207.json').read_bytes()
            nxt,_=daily.build(Main(),a,out,dt.datetime(2026,12,8,19,tzinfo=BJ))
            self.assertEqual((nxt['D'],nxt['status']),('20261208','DATA_PENDING'))
            self.assertEqual((out/'days/20261207.json').read_bytes(),frozen)
            self.assertEqual(daily.jread(out/'history.json')['dates'],['20261208','20261207'])
            self.assertEqual([d['D'] for d in daily.jread(out/'profit-research.json')['days']],['20261207','20261208'])
        with tempfile.TemporaryDirectory() as t,patch('cascade.daily.SourceQuotes',Quotes),patch('cascade.daily.s.candidates',return_value=([],r)):
            daily.build(Main(),a,Path(t),dt.datetime(2026,12,8,19,tzinfo=BJ))
            replay=json.loads((Path(t)/'days/20261207.json').read_bytes())
            self.assertEqual((replay['status'],replay['forward']),('BACKTEST',False))
    def launch_calendar(self):
        a=Archive()
        a.obj.update(D='20261207',T='20261208',U='20261209',days=[dict(cal_date=str(20261207+i),is_open=1) for i in range(3)])
        a.index={'data/dc30_exit_archive/calendar/20261207.json':'x'}
        return a
    def test_incomplete_pool_is_not_empty(self):
        with tempfile.TemporaryDirectory() as t,patch('cascade.daily.SourceQuotes',Quotes),patch('cascade.daily.s.candidates',side_effect=Incomplete('missing')):
            d,_=daily.build(Main(),self.launch_calendar(),Path(t),dt.datetime(2026,12,7,19,tzinfo=BJ))
            self.assertEqual(d['status'],'DATA_PENDING');self.assertNotIn('pool_size',d)
    def test_rank_contiguity(self):
        with self.assertRaises(ValueError):daily.prove([dict(code='600001.SH',profit_rank=2,promotion_rank=1)],'20261204')
if __name__=='__main__':unittest.main()
