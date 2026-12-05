import csv,datetime as dt,io,json,tempfile,unittest
from pathlib import Path
from research import forward_loss_book as b
C='600001.SH';K='000001.SZ'
D,T,U,W='20261204','20261207','20261208','20261209'
NOW=dt.datetime(2026,12,6,6,tzinfo=b.BJ)
class Snap:
    head='1'*40
    def __init__(self,files):self.files=files;self.index={k:b.blob(v) for k,v in files.items()};self.used={}
    def get(self,k):
        v=self.files.get(k)
        if v is not None:self.used[k]=self.index[k]
        return v
def rows(data):
    f=io.StringIO();w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data);return f.getvalue().encode()
def q(d,c,lo,hi,op,cl,pc):
    return dict(ts_code=c,trade_date=d,low=lo,high=hi,open=op,close=cl,pre_close=pc,vol=100,amount=100)
def market(extra_day=False):
    files={}
    for d in ([D,T,U,W] if extra_day else [D,T,U]):
        rr=[q(d,C,9,11,10,10,10),q(d,K,9,11,11,11,10)]
        files[f'data/raw/{d[:4]}/{d}/daily.csv']=rows(rr)
        files[f'data/raw/{d[:4]}/{d}/stk_limit.csv']=rows([dict(ts_code=c,trade_date=d,down_limit=9,up_limit=11) for c in (C,K)])
    return files
def bar(d,t,px=10.5):
    return rows([dict(ts_code=C,trade_time=b.date(d).isoformat()+' '+t+':00',open=px,high=px,low=px,close=px,vol=10)])
def frozen():
    return dict(schema=b.FREEZE,D=D,T=T,U=U,timing='PRE_ENTRY',created_at=NOW.isoformat(),pool_size=2,source_repo=b.REPO,d_asof_commit='2'*40,
                rows=[dict(ts_code=c,name=c,promotion_rank=i,old_rank=i,new_rank=3-i) for i,c in enumerate((C,K),1)])
class BookTest(unittest.TestCase):
    def calc(self,raw,asof,extra=None):
        with tempfile.TemporaryDirectory() as td:return b.settle_body(frozen(),asof,Snap(raw),Snap(extra) if extra else None,Path(td))
    def test_pre_entry_limits_and_immutability(self):
        b.validate_stamp(D,NOW)
        with self.assertRaises(ValueError):b.validate_stamp(D,dt.datetime(2026,12,4,14,tzinfo=b.BJ))
        with self.assertRaises(ValueError):b.validate_stamp(D,dt.datetime(2026,12,7,10,tzinfo=b.BJ))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'fr';b.publish_once(p,b'one');b.publish_once(p,b'one')
            with self.assertRaises(ValueError):b.publish_once(p,b'two')
            self.assertEqual(p.read_bytes(),b'one')
    def test_unique_set_and_complete_rank(self):
        r=frozen()['rows'];u={C:C,K:K}
        self.assertEqual(len(b.verified_ranks(r,u)),2)
        with self.assertRaises(ValueError):b.verified_ranks(r[:1],u)
        with self.assertRaises(ValueError):b.verified_ranks([r[0],dict(r[1],new_rank=2)],u)
    def test_prematurity_cash_and_bar(self):
        files=market()
        pre=self.calc(files,'20261206');self.assertEqual(pre['coverage'],{'PENDING_ENTRY':2});self.assertEqual(pre['arms']['new_rank']['known'],0)
        at=self.calc(files,T);self.assertEqual(at['coverage'],{'PENDING_EXIT':1,'NO_FILL':1});self.assertIsNone(at['arms']['new_rank']['daily_mean'])
        late=self.calc(files,U);self.assertEqual(late['coverage'],{'U_MINUTE_GAP':1,'NO_FILL':1})
        e={b.PREFIX+'/sessions/'+U+'/minute/1min/'+C+'.csv':bar(U,'13:02')}
        done=self.calc(files,U,e);self.assertEqual(done['coverage'],{'CLOSED':1,'NO_FILL':1})
        self.assertAlmostEqual(done['arms']['new_rank']['daily_mean'],(.05-.0045)/2);self.assertEqual(done['rows'][0]['exit_time'],'13:02:00')
    def test_missing_earlier_minute_not_crossed(self):
        files=market(True)
        files[f'data/raw/2026/{U}/minute/1min/{C}.csv']=bar(U,'13:03')
        files[f'data/raw/2026/{W}/minute/1min/{C}.csv']=bar(W,'09:31')
        v=self.calc(files,W);self.assertEqual(v['rows'][0]['status'],'U_MINUTE_GAP');self.assertIsNone(v['rows'][0]['net_return'])
    def test_verified_floor_carries_to_0931(self):
        f=market(True);f[f'data/raw/2026/{U}/daily.csv']=rows([q(U,C,9,9,9,9,10)])
        f[f'data/raw/2026/{W}/daily.csv']=rows([q(W,C,9,10,9.5,9.5,9)])
        f[f'data/raw/2026/{W}/minute/1min/{C}.csv']=bar(W,'09:31',9.5)
        r=self.calc(f,W)['rows'][0];self.assertEqual((r['status'],r['exit_date'],r['exit_time']),('CLOSED',W,'09:31:00'))
        self.assertAlmostEqual(r['net_return'],-.0545)
    def test_gapped_calendar_requires_official_source(self):
        d='20261209';f=market();f.pop('data/raw/2026/'+T+'/daily.csv')
        v=self.calc(f,U);self.assertEqual(v['coverage'],{'T_CALENDAR_UNVERIFIED':2})
        days=[{'cal_date':b.fmt(b.date(D)+dt.timedelta(days=i)),'is_open':int(i in (0,4,5))} for i in range(6)]
        doc=dict(D=D,T=U,U=d,provider='trade_cal',exchange='SSE',days=days)
        e={b.PREFIX+'/calendar/'+D+'.json':json.dumps(doc).encode()};v=self.calc(f,U,e)
        self.assertEqual((v['T'],v['U'],v['calendar_status']),(U,d,'CONFIRMED_SOURCE_TRADE_CAL'))
        doc['days'].pop(1)
        with self.assertRaises(ValueError):b.official(doc,D)
