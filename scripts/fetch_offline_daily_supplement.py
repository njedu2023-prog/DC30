"""Read-only Tushare daily history for an explicitly authorized local DC30 backtest.
Run with a byte-identical, untracked adapter copy; never logs keys, vendor text or raw errors.
Historical retrievals are retrospective. They do not certify data vintages available on D.
"""
import argparse
import concurrent.futures
import csv
import datetime
import gzip
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import sys
import threading
import time
from collections import Counter,deque
from pathlib import Path
sys.dont_write_bytecode=True
FIELDS='ts_code,trade_date,open,high,low,close,pre_close,vol,amount'.split(',')
BOARD=re.compile(r'(?:60[0135][0-9]{3}\.SH|00[0123][0-9]{3}\.SZ)\Z')
PAGE=5500


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def sha(b):
    return hashlib.sha256(b).hexdigest()


def write_json(p,x):
    pp=p.with_suffix('.partial')
    pp.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8');pp.replace(p)


def load_adapter(copy,original):
    copy=copy.resolve();original=original.resolve()
    if copy==original or copy.suffix!='.py' or copy.read_bytes()!=original.read_bytes():
        raise ValueError('UNVERIFIED_ADAPTER_COPY')
    spec=importlib.util.spec_from_file_location('offline_dc30_private_transport',copy)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    if getattr(mod,'ENDPOINT',None)!='https://api.tushare.pro':
        raise ValueError('NOT_OFFICIAL_HTTPS')
    # Restore the adapter's original resource location for its read-only query method.
    # Do not copy or inspect private credential material.
    mod.CREDENTIAL=original.parent/mod.CREDENTIAL.relative_to(copy.parent)
    return mod


class Rate:
    def __init__(self,n):
        self.n=n;self.hits=deque();self.lock=threading.Lock()

    def take(self):
        while True:
            with self.lock:
                t=time.monotonic()
                while self.hits and t-self.hits[0]>=60.1:self.hits.popleft()
                if len(self.hits)<self.n:self.hits.append(t);return
                wait=self.hits[0]+60.1-t
            time.sleep(max(.01,wait))


def sanitized(e):
    s=str(e)
    # Only admit locally generated status constants or vendor numerical error codes.
    if re.fullmatch(r'(?:TUSHARE_API_CODE_-?[0-9]+|TRANSPORT_OR_PARSE_[A-Za-z_]+|[A-Z_]{3,60})',s):
        return s
    return type(e).__name__


def history_rows(ask,d):
    seen={};pages=[];offset=0
    while True:
        page=ask(d,offset)
        if page.get('fields')!=FIELDS:
            # The endpoint may return empty schema when offset is beyond the end.
            if not (offset>0 and page.get('fields')==[] and page.get('items')==[]):raise ValueError('BAD_RESPONSE_SCHEMA')
        rs=page['items'];pages.append(len(rs))
        if len(rs)>PAGE:raise ValueError('IGNORED_PAGE_LIMIT')
        if not rs:break
        for r in rs:
            if len(r)!=len(FIELDS) or not isinstance(r[0],str) or r[1]!=d or r[0] in seen:raise ValueError('MISDATED_OR_DUPLICATE')
            seen[r[0]]=r
        offset+=len(rs)
        if offset>9000:raise ValueError('UNEXPECTED_A_SHARE_COUNT')
    if not (2700<=len(seen)<=9000):raise ValueError('INCOMPLETE_MARKET_DAY')
    saved=[];zero=0;null_amount=0
    for c,r in sorted(seen.items()):
        if not BOARD.fullmatch(c):continue
        op,hi,lo,cl,pc,vol,amount=r[2:]
        if not all(type(x) in (int,float) and math.isfinite(x) for x in (op,hi,lo,cl,pc,vol)):
            raise ValueError('INVALID_QUOTE')
        if vol==0:zero+=1;continue
        if min(op,cl,pc,lo)<=0 or vol<0 or hi+1e-6<max(op,cl,lo) or lo-1e-6>min(op,cl):raise ValueError('INVALID_OHLCV')
        if amount is not None and (type(amount) not in (int,float) or not math.isfinite(amount) or amount<0):
            raise ValueError('INVALID_AMOUNT')
        if not amount:null_amount+=1
        saved.append(r)
    if len(saved)<2500:raise ValueError('INCOMPLETE_BOARD_DAY')
    return saved,dict(unique_market_rows=len(seen),page_sizes=pages,positive_volume_mainboard_rows=len(saved),
                      zero_volume_mainboard_not_saved=zero,missing_or_zero_amount=null_amount)


def main():
    q=argparse.ArgumentParser(description=__doc__)
    for k in ('adapter','original-adapter','out','market','warm'):q.add_argument('--'+k,required=True,type=Path)
    q.add_argument('--start',default='20211108');q.add_argument('--end',default='20261204')
    q.add_argument('--workers',type=int,default=10);q.add_argument('--rpm',type=int,default=330)
    a=q.parse_args()
    if not 1<=a.workers<=25 or not 1<=a.rpm<=450:raise ValueError('UNSAFE_RATE')
    mod=load_adapter(a.adapter,a.original_adapter);lim=Rate(a.rpm)
    present={p.name[:8] for p in a.warm.glob('????????.json.gz')}
    cal=set(json.loads((a.market/'cal.json').read_text()));days=sorted(d for d in present|cal if a.start<=d<=a.end)
    if not days or days[0]!=a.start or days[-1]!=a.end:raise ValueError('INCOMPLETE_CALENDAR')
    a.out.mkdir(exist_ok=True,parents=True)
    def ask(d,offset):
        lim.take()
        return mod.query('daily',dict(trade_date=d,limit=PAGE,offset=offset),','.join(FIELDS))
    def get(d):
        base=a.out/d;fp=base/'daily.csv.gz';receipt=base/'daily-receipt.json'
        if receipt.exists() and fp.exists():
            r=json.loads(receipt.read_text())
            if r.get('date')==d and r.get('sha256_csv_gz')==sha(fp.read_bytes()) and r.get('page_sizes',[-1])[-1]==0:
                return r
        for n in range(5):
            try:
                rows,info=history_rows(ask,d)
                # Independently compare mainboard key coverage against the previously saved OHLCV,
                # whose files intentionally lack amount. Report genuine corrections; never synthesize.
                comp=(a.market/'daily'/f'{d}.json.gz')
                if not comp.is_file():comp=a.warm/f'{d}.json.gz'
                with gzip.open(comp,'rt',encoding='utf8') as f:prev=json.load(f)
                pv=prev['rows'] if isinstance(prev,dict) else prev
                old={z['ts_code']:z for z in pv if BOARD.fullmatch(z['ts_code']) and (z.get('vol') or 0)>0}
                new={r[0]:r for r in rows};diff=[]
                for c in new.keys()&old.keys():
                    if any(abs(float(new[c][j])-float(old[c][k]))>tol for j,k,tol in [(2,'open',.00011),(3,'high',.00011),(4,'low',.00011),(5,'close',.00011),(6,'pre_close',.00011),(7,'vol',.011)]):
                        diff.append(c)
                buf=io.StringIO(newline='');w=csv.writer(buf,lineterminator='\n');w.writerow(FIELDS);w.writerows(rows)
                csvbytes=buf.getvalue().encode();out=io.BytesIO()
                with gzip.GzipFile(filename='',mode='wb',fileobj=out,mtime=0,compresslevel=4) as f:f.write(csvbytes)
                blob=out.getvalue();base.mkdir(parents=True,exist_ok=True)
                temp=fp.with_suffix('.partial');temp.write_bytes(blob);temp.replace(fp)
                obj=dict(date=d,source='https://api.tushare.pro',api='daily',obtained_utc=now(),fields=FIELDS,amount_unit='thousands of CNY',
                         volume_unit='lots',sha256_csv=sha(csvbytes),sha256_csv_gz=sha(blob),**info,old_rows=len(old),
                         old_missing_from_new=sorted(old.keys()-new.keys()),new_missing_from_old=sorted(new.keys()-old.keys()),
                         prior_ohlcv_mismatch=sorted(diff))
                write_json(receipt,obj);return obj
            except Exception as e:
                status=sanitized(e)
                if status.startswith(('LOCAL_TOKEN','INVALID_LOCAL_TOKEN','UNSAFE_CREDENTIAL','TUSHARE_API_CODE_-2001','TUSHARE_API_CODE_-2002')):break
                if n<4:time.sleep([1,4,12,30][n])
        return {'date':d,'error':status}
    results=[]
    # Test a real first day once before scheduling the rest to avoid load on auth failures.
    first=get(days[0]);results.append(first)
    if first.get('error'):
        print('FIRST_DATE_ERROR',first['error'],flush=True)
    persistent=bool(first.get('error')) and first['error'].startswith(('TUSHARE_API_CODE','LOCAL_TOKEN','UNSAFE_CREDENTIAL','INVALID_LOCAL_TOKEN'))
    if not persistent:
        with concurrent.futures.ThreadPoolExecutor(a.workers) as ex:
            fut={ex.submit(get,d):d for d in days[1:]}
            for obj in concurrent.futures.as_completed(fut):
                r=obj.result();results.append(r)
                if len(results)%100==0 or 'error' in r:print('done',len(results),'/',len(days),r['date'],r.get('error','OK'),flush=True)
    ok=sorted((x for x in results if 'error' not in x),key=lambda x:x['date']);errors={x['date']:x['error'] for x in results if 'error' in x}
    allsha=hashlib.sha256()
    for x in ok:allsha.update((x['date']+'\t'+x['sha256_csv_gz']+'\n').encode())
    out=dict(scope='offline supplementary retrospective, historical original publication time not claimed',api='daily',source='https://api.tushare.pro',
             start=a.start,end=a.end,expected_days=len(days),completed_days=len(ok),first_completed=ok[0]['date'] if ok else None,last_completed=ok[-1]['date'] if ok else None,
             rows=sum(x['positive_volume_mainboard_rows'] for x in ok),missing_or_zero_amount=sum(x['missing_or_zero_amount'] for x in ok),
             prior_ohlcv_mismatch=sum(len(x['prior_ohlcv_mismatch']) for x in ok),old_missing_from_new=sum(len(x['old_missing_from_new']) for x in ok),
             new_missing_from_old=sum(len(x['new_missing_from_old']) for x in ok),verified_empty_page_count=sum(x['page_sizes'][-1]==0 for x in ok),
             amount_unit='thousands of CNY',volume_unit='lots',fields=FIELDS,page_size=PAGE,workers=a.workers,request_limit_per_minute=a.rpm,
             dates_and_sha256_digest=allsha.hexdigest(),files=[{'date':x['date'],'rows':x['positive_volume_mainboard_rows'],'sha256':x['sha256_csv_gz']} for x in ok],
             incomplete=sorted(set(days)-{x['date'] for x in ok}),errors=errors)
    write_json(a.out/'daily-manifest.json',out)
    print('completed',len(ok),'/',len(days),'rows',out['rows'],'fingerprint',allsha.hexdigest(),flush=True)
    if len(ok)!=len(days):raise SystemExit(1)


if __name__=='__main__':main()
