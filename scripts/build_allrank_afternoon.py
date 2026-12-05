"""Offline-only DC30 all-ranks 13:01 replay using frozen ranks, observed minute opens, and dated caps.
Historical source files with vendor quotes stay local. No production dependencies or orders.
"""
import argparse,collections,concurrent.futures,csv,datetime,functools,gzip,hashlib,io,json,math,time
from pathlib import Path
try:
    from .build_offline_clock_panel import day_path,LATER,fmt
    from .fetch_offline_daily_supplement import load_adapter,Rate,sanitized
    from .prepare_offline_exit_minutes import read_bars, iso
except ImportError:
    from build_offline_clock_panel import day_path,LATER,fmt
    from fetch_offline_daily_supplement import load_adapter,Rate,sanitized
    from prepare_offline_exit_minutes import read_bars, iso

ROOT=Path(__file__).resolve().parents[1]; P=ROOT/'研究结果'; ASOF='20261204'; FEE=.0045; EPS=1e-7
RF=P/'DC30补齐数据重训-20261204/retrained/full-rankings.jsonl.gz'
OF=P/'DC30五年离线技术版-20261204/outcomes.jsonl.gz'
PRIOR=P/'DC30五年退出时点-20261204'
FIELDS='ts_code,trade_time,open,close,vol'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def wj(p,x):
    p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.part')
    s=json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    tmp.write_bytes(gzip.compress(s,compresslevel=4,mtime=0) if p.suffix=='.gz' else s+b'\n');tmp.replace(p)
def rj(p):return json.loads(gzip.decompress(p.read_bytes()) if p.suffix=='.gz' else p.read_bytes())
def lines(p):
    with gzip.open(p,'rt',encoding='utf8') as f:return [json.loads(l) for l in f]
def chunks(v,n):
    v=sorted(v)
    for i in range(0,len(v),n):yield v[i:i+n]

class Study:
    def __init__(self,a):
        self.a=a;self.out=a.out;self.out.mkdir(parents=True,exist_ok=True)
        self.mod=load_adapter(a.adapter,a.original_adapter) if a.adapter else None;self.rate=Rate(a.rpm)
        self.cal=rj(a.market/'cal.json');self.ix={d:j for j,d in enumerate(self.cal)}
        self.ranks={z['D']:z['profit'] for z in lines(RF)}
        self.oc={(r['date'],r['ts_code']):r for r in lines(OF) if r['date'] in self.ranks}
        assert len(self.oc)==sum(len(v) for v in self.ranks.values())
        self.req=collections.defaultdict(set)
        for (d,c),r in self.oc.items():
            o=r['outcome']
            if o['filled'] is True and o['U']<=ASOF:self.req[o['U']].add(c)
        self.susp=rj(PRIOR/'all-confirmed-suspensions.json')
        self.extra_susp=self.out.parent/'延迟退出停牌证据.json'
        if self.extra_susp.is_file():
            add=rj(self.extra_susp)
            for key in add['confirmed_date_codes']:
                d,c=key.split(':');matches=[r for r in add['raw'][c] if r.get('ts_code')==c and r.get('trade_date')==d and r.get('suspend_type')=='S' and not r.get('suspend_timing')]
                if not matches:raise ValueError('INVALID_ADDITIONAL_SUSPENSION')
                self.susp[key]=matches
        self.price_sources={}
    def request(self,api,arg,fields):
        if not self.mod:raise ValueError('MISSING_AUTHORIZED_SOURCE')
        for n in range(5):
            self.rate.take()
            try:
                z=self.mod.query(api,arg,fields)
                if set(z['fields'])!=set(fields.split(',')) or len(z['items'])>=8000:raise ValueError('SCHEMA_OR_RESPONSE_LIMIT')
                return [dict(zip(z['fields'],v)) for v in z['items']]
            except Exception as e:
                if n==4:raise ValueError(sanitized(e)) from None
                time.sleep(1+n*2)
    def read_local(self,d,c,clock):
        z=PRIOR/'minutes'/d/(c+'.json.gz')
        if z.exists():
            data=rj(z);assert data['d']==d and data['code']==c
            return {x[0]:{'open':x[1],'close':x[4],'vol':x[5]} for x in data['rows']},str(z)
        up=Path('/tmp/dc30-20view-vintage/data/raw')/d[:4]/d/'minute/1min'/(c+'.csv')
        cache=Path('/tmp/dc30-20view-probe/minutes')/d/(c+'.csv.gz')
        for path in (up,cache):
            if path.is_file():
                with (gzip.open if path.suffix=='.gz' else open)(path,'rt',encoding='utf-8-sig',newline='') as f:
                    data=list(csv.DictReader(f))
                if not data:continue
                bars=self.parsed(data,d,[c]).get(c,{})
                if clock in bars:return bars,str(path)
        return {},None
    @staticmethod
    def parsed(rows,d,codes):
        out=collections.defaultdict(dict);prefix=iso(d)+' '
        for r in rows:
            c,t=r['ts_code'],r['trade_time']
            if c not in codes or not t.startswith(prefix) or len(t)!=19 or t[16:]!=':00':raise ValueError('INVALID_MINUTE_ID')
            k=t[11:16];px,close,v=(float(r[n]) for n in ('open','close','vol'))
            if k in out[c] or not all(math.isfinite(x) for x in (px,close,v)) or v<0 or (v and min(px,close)<=0):raise ValueError('INVALID_MINUTE_VALUES')
            out[c][k]=dict(open=px,close=close,vol=v)
        return out
    def getbars(self,d,cs,start,end):
        return self.parsed(self.request('stk_mins',dict(ts_code=','.join(sorted(cs)),freq='1min',start_date=iso(d)+' '+start+':00',end_date=iso(d)+' '+end+':00'),FIELDS),d,cs)
    def first(self,d):
        path=self.out/'first'/f'{d}.json.gz';codes=self.req[d]
        if path.is_file():
            z=rj(path)
            if z['d']==d and z['requested']==sorted(codes):return z
        first={};sources={};miss=[]
        for c in sorted(codes):
            b,src=self.read_local(d,c,'13:02')
            if '13:02' in b:first[c]=b['13:02'];sources[c]='local:'+sha(Path(src))
            else:miss.append(c)
        for cs in chunks(miss,65):
            rows=self.getbars(d,cs,'13:02','13:02')
            for c,b in rows.items():
                if set(b)!={'13:02'}:raise ValueError('INVALID_VENDOR_TIME')
                first[c]=b['13:02'];sources[c]='vendor_stk_mins'
        z=dict(d=d,requested=sorted(codes),bars=first,sources=sources)
        wj(path,z);return z
    def collect(self):
        with concurrent.futures.ThreadPoolExecutor(self.a.workers) as ex:
            fs={ex.submit(self.first,d):d for d in self.req}
            for i,f in enumerate(concurrent.futures.as_completed(fs),1):
                f.result()
                if i%100==0:print('first minute date',i,'/',len(fs),flush=True)
        print('FIRST MINUTES COMPLETE',len(self.req),flush=True)

    @functools.lru_cache(18)
    def day(self,d):
        """Only a few recent days of the large, immutable daily archive are cached."""
        ret=[]
        for kind in ('daily','stk_limit'):
            p=self.a.market/kind/(d+'.json.gz');doc=rj(p);self.price_sources[kind,d]=sha(p)
            ret.append({v['ts_code']:v for v in doc['rows']})
        return ret
    def susp_record(self,d,c):
        key=d+':'+c
        if key in self.susp:return self.susp[key]
        p=self.out/'susp'/f'{d}-{c}.json'
        if p.is_file():return rj(p)
        return None
    def fetch_susp(self,key):
        d,c=key
        rows=self.request('suspend_d',dict(trade_date=d,ts_code=c),'ts_code,trade_date,suspend_type,suspend_timing')
        if any(r['ts_code']!=c or r['trade_date']!=d for r in rows):raise ValueError('INVALID_SUSPENSION_KEY')
        wj(self.out/'susp'/f'{d}-{c}.json',rows)
    def fetch_full(self,task):
        (d,start),codes=task
        wait=[]
        for c in sorted(codes):
            p=self.out/'path'/d/f'{c}-{start}.json.gz'
            if p.exists():continue
            bs,src=self.read_local(d,c,start)
            if bs:
                wj(p,dict(d=d,code=c,start=start,source='local:'+sha(Path(src)),bars=bs))
            else:wait.append(c)
        for cs in chunks(wait,28 if start=='09:31' else 50):
            rs=self.getbars(d,cs,start,'15:00')
            for c in cs:
                wj(self.out/'path'/d/f'{c}-{start}.json.gz',dict(d=d,code=c,start=start,source='vendor_stk_mins',bars=rs.get(c,{})))
    @functools.lru_cache(12)
    def saved_first(self,d):
        p=self.out/'first'/(d+'.json.gz')
        return rj(p)['bars']
    def try_one(self,d,c,o,wait,unknown_susp):
        T,U,filled,ep=(o[k] for k in ('T','U','filled','entry_price'))
        head=dict(D=d,code=c,filled=filled,T=T,U=U,net=None,exit_date=None,exit_clock=None,exit_price=None,
                  status=None,evidence=None)
        if filled is False:return dict(head,net=0.,status='NONFILL',evidence=o['status'])
        if filled is None or U>ASOF:return dict(head,status='PENDING_T' if filled is None else 'PENDING_U',evidence='beyond_asof')
        t=self.day(T)[0][c];mult=1.;pc=t['close']
        if abs(t['open']-ep)>EPS:raise ValueError('ENTRY_MISMATCH')
        path_evidence=[]
        for sid in self.cal[self.ix[U]:self.ix[ASOF]+1]:
            raw,caps=self.day(sid);q=raw.get(c)
            if not q or not q['vol']:
                records=self.susp_record(sid,c)
                if records is None:
                    unknown_susp.add((sid,c));return head
                if not any(r.get('ts_code')==c and r.get('trade_date')==sid and r.get('suspend_type')=='S' and not r.get('suspend_timing') for r in records):
                    return dict(head,status='UNKNOWN_SESSION',evidence=sid+' no trade row or verified full-session suspension')
                path_evidence.append(sid+'/S');continue
            lim=caps[c];floor=lim['down_limit'];cap=lim['up_limit']
            assert q['pre_close']>0 and pc>0
            mult*=pc/q['pre_close'];pc=q['close']
            if abs(q['high']-floor)<EPS:
                path_evidence.append(sid+'/whole_day_floor');continue
            clock='13:01' if sid==U else '09:30';start='13:02' if sid==U else '09:31';choice=None
            first=self.saved_first(sid).get(c) if sid==U else None
            if first:
                px=first['open']
                if first['vol'] and not (q['low']-EPS<=px<=q['high']+EPS and floor-EPS<=px<=cap+EPS):raise ValueError(('FIRST_OUTSIDE_SESSION',d,c,px))
                if first['vol'] and px>floor+EPS:choice=(clock,px)
            if choice is None:
                p=self.out/'path'/sid/f'{c}-{start}.json.gz'
                if not p.exists():
                    wait[sid,start].add(c);return head
                z=rj(p);bs=z['bars']
                assert z['d']==sid and z['code']==c and z['start']==start
                if first and bs.get(start)!=first:raise ValueError(('ANCHOR_PATH_MISMATCH',sid,c))
                choice=day_path(q,lim,bs)[clock]
                if choice is None:return dict(head,status='UNKNOWN_MINUTE',evidence=sid+' minute gap or unverified close match')
                if choice is LATER:
                    path_evidence.append(sid+'/no_sellable_bar');continue
            sale,px=choice
            return dict(head,status='CLOSED' if sid==U else 'DEFERRED',net=px*mult/ep-1-FEE,exit_date=sid,exit_clock=sale,exit_price=px,
                        evidence='observed_minute' if not path_evidence else ';'.join(path_evidence))
        return dict(head,status='PENDING_EXIT',evidence='no verified exit by asof')
    def settle(self):
        for seq in range(45):
            wait=collections.defaultdict(set);us=set();rows=[];counts=collections.Counter()
            for d,cs in sorted(self.ranks.items()):
                for c in cs:
                    o=self.oc[d,c]['outcome'];rec=self.try_one(d,c,o,wait,us);rows.append(rec);counts[rec['status'] or 'WAIT']+=1
            print('pass',seq,'requested paths',sum(map(len,wait.values())),'suspensions',len(us),dict(counts),flush=True)
            if not wait and not us:break
            with concurrent.futures.ThreadPoolExecutor(self.a.workers) as ex:
                list(ex.map(self.fetch_susp,sorted(us)));list(ex.map(self.fetch_full,sorted(wait.items())))
        else:raise ValueError('RESOLUTION_LOOP_LIMIT')
        assert all(r['status'] for r in rows)
        top={(q['D'],q['code']):q for q in lines(PRIOR/'primary/exit-panel.jsonl.gz')}
        checked=0
        for r in rows:
            old=top.get((r['D'],r['code']))
            if not old:continue
            ref=old['returns']['13:01'];rd=old['exit_dates']['13:01'];rt=old['exit_clocks']['13:01']
            assert r['filled']==old['filled'] and (r['net'] is None)==(ref is None), ('TOP2_NULL',r)
            if ref is not None:
                assert abs(r['net']-ref)<1e-12 and (not r['filled'] or (r['exit_date']==rd and r['exit_clock']==rt)), ('TOP2_SALE',r,ref,rd,rt)
            checked+=1
        assert checked==len(top) and len(rows)==len(self.oc)
        p=self.out/'labels.jsonl.gz';temp=p.with_suffix('.partial')
        with temp.open('wb') as raw,gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as f:
            for r in rows:f.write((json.dumps(r,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode())
        temp.replace(p)
        hashes={}
        for k in ['first','path','susp']:
            files=sorted(p for p in (self.out/k).rglob('*') if p.is_file());h=hashlib.sha256()
            for fp in files:h.update((str(fp.relative_to(self.out))+' '+sha(fp)+'\n').encode())
            hashes[k]=dict(files=len(files),digest=h.hexdigest())
        h=hashlib.sha256()
        for k,v in sorted(self.price_sources.items()):h.update((' '.join(k)+' '+v+'\n').encode())
        source_counts=collections.Counter()
        for fp in sorted((self.out/'first').glob('*.json.gz')):
            z=rj(fp);source_counts['target_stock_days']+=len(z['requested']);source_counts['actual_first_bars']+=len(z['bars'])
            source_counts.update('archive_first_bars' if t.startswith('local:') else 'supplemental_first_bars' for t in z['sources'].values())
        audit=dict(asof=ASOF,produced_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),provider='Tushare via previously authorized offline-only transport; historical minute re-fetch may reflect later data revisions',
                   sources=dict(source_counts),rows=len(rows),days=len(self.ranks),first_D=min(self.ranks),last_D=max(self.ranks),counts=dict(counts),
                   fixed_cost=FEE,minute_target='13:02 bar OPEN for decision at 13:01',full_path='Continuous sufficient volume and open above floor; close auction positive/matches official close; exact earlier suspensions; subsequently 09:30 onward.',
                   verified_top2_seats=checked,model_rank_sha256=sha(RF),frozen_entry_labels_sha256=sha(OF),prior_suspension_sha256=sha(PRIOR/'all-confirmed-suspensions.json'),
                   extra_suspension_sha256=sha(self.extra_susp) if self.extra_susp.is_file() else None,local_input_fingerprints=hashes,daily_market_file_count=len(self.price_sources),daily_market_digest=h.hexdigest(),labels_sha256=sha(p))
        wj(self.out/'audit.json',audit);print('COMPLETE',len(rows),checked,audit['labels_sha256'],flush=True)

def parse():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--out',type=Path,default=P/'DC30逐日全排名-20261204/afternoon')
    a.add_argument('--market',type=Path,default=Path('/tmp/a5limit'));a.add_argument('--adapter',type=Path);a.add_argument('--original-adapter',type=Path)
    a.add_argument('--rpm',type=int,default=345);a.add_argument('--workers',type=int,default=16)
    a.add_argument('--phase',choices=['collect','settle','all'],default='all');return a.parse_args()

if __name__=='__main__':
    a=parse();s=Study(a)
    if a.phase in ('collect','all'):s.collect()
    if a.phase in ('settle','all'):s.settle()
