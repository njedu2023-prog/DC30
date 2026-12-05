"""Read-only provider queries for authorized offline research. No daily bars or remote repository writes.

Use --adapter pointing at a temporary copy of the authorized adapter and a read-only
--credential-file path. Credentials never enter the outputs, command line or logs as values.
"""
import argparse,collections as C,concurrent.futures as cf,csv,datetime as dt,gzip,hashlib,importlib.util,io,json,math,os,re,sys,threading,time,statistics
from pathlib import Path

HERE=Path(__file__).resolve().parents[1]
BY={'opens':'open_times','first':'first_time','last':'last_time','seal_ratio':'fd_amount'}
TH={'open_times':'open_num','first_time':'first_lu_time','last_time':'last_lu_time','fd_amount':'limit_amount'}
FIELDS={'daily_basic':'ts_code,trade_date,turnover_rate','limit_list_d':'trade_date,ts_code,close,amount,turnover_ratio,open_times,first_time,last_time,fd_amount,limit','limit_list_ths':'trade_date,ts_code,price,open_num,first_lu_time,last_lu_time,limit_amount,lu_limit_order,limit_type',
        'suspend_d':'ts_code,trade_date,suspend_timing,suspend_type'}
CF=['trade_date','ts_code','close','limit_type','open_times','first_time','last_time','fd_amount','amount','turnover_ratio']+[f'{k}_source' for k in list(TH)+['amount','turnover_ratio']]
def writej(p,v):
 p.parent.mkdir(parents=True,exist_ok=True);t=p.with_name(p.name+'.partial');t.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8');t.replace(p)
def writecsv(p,rs,fields):
 p.parent.mkdir(parents=True,exist_ok=True);t=p.with_name(p.name+'.partial')
 with t.open('w',encoding='utf8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rs)
 t.replace(p)
def blob(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def parseclock(v,d):
 s=str(v or '').strip()
 if ' ' in s:
  ds,s=s.split(' ',1)
  if ds.replace('-','')!=d:return None
 s=s.replace(':','')
 if s.endswith('.0'):s=s[:-2]
 if not s.isdigit() or not 5<=len(s)<=6:return None
 s=s.zfill(6)
 return s if (('092500'<=s<='113000' or '130000'<=s<='150000') and int(s[2:4])<60 and int(s[4:])<60) else None
def number(v):
 try:v=float(v);return v if math.isfinite(v) else None
 except (TypeError,ValueError):return None
def norm(k,v,d):
 if k in ('first_time','last_time'):return parseclock(v,d)
 v=number(v)
 if v is None or v<0:return None
 if k=='open_times':return int(v) if v.is_integer() else None
 return v
def main(a):
 spec=importlib.util.spec_from_file_location('approved_market_adapter',a.adapter);ad=importlib.util.module_from_spec(spec);spec.loader.exec_module(ad)
 if ad.ENDPOINT!='https://api.tushare.pro':raise ValueError('unexpected provider endpoint')
 if a.credential_file:ad.CREDENTIAL=a.credential_file
 o=a.out;o.mkdir(parents=True,exist_ok=True);lock=threading.Lock();nextkey=C.defaultdict(float)
 def call(api,args):
  for j in range(3):
   with lock:
    now=time.monotonic();start=max(now,nextkey[api]);nextkey[api]=start+.36
   time.sleep(max(0,start-now))
   try:
    v=ad.query(api,args,FIELDS[api]);fields=v['fields']
    if not set(FIELDS[api].split(','))<=set(fields):raise ValueError('missing returned fields')
    rows=[dict(zip(fields,r)) for r in v['items']]
    if len(rows)>=dict(daily_basic=6000,limit_list_d=2500,limit_list_ths=4000,suspend_d=5000)[api]:raise ValueError('uncertain truncated provider response')
    return rows
   except Exception as e:
    if j==2:raise RuntimeError(str(e) if re.fullmatch(r'[A-Z0-9_\-]+',str(e)) else type(e).__name__) from None
    time.sleep(1+j)
 if a.z_diagnostic_only:
  # Separate diagnostics: fields from the vendor's failed-seal class must never enter
  # U-normalized primary event files, even if this research roster passed its own
  # independently frozen end-of-day exchange-price-limit test.
  aud=json.loads((o/'event-supplement-audit.json').read_text());ds=aud['by_day'];counts=C.Counter()
  def zdiag(item):
   d,z=item;pending=z['unrecovered'];snap=json.load(gzip.open(a.limits/(d+'.json.gz'),'rt'));caps={r['ts_code']:r['up_limit'] for r in snap['rows'] if r['ts_code'] in pending}
   try:rs=call('limit_list_d',dict(trade_date=d,limit_type='Z'));err=None
   except Exception as e:rs=[];err=str(e)
   found={r['ts_code']:r for r in rs if r['trade_date']==d and r['ts_code'] in pending and r['limit']=='Z'}
   return [dict(date=d,ts_code=c,missing_U_fields=names,official_upper_limit=caps.get(c),Z_vendor_row=found.get(c),
                same_close=bool(c in found and caps.get(c) and abs(float(found[c]['close'])-caps[c])<1e-7),
                provider_error=err,production_allowed=False) for c,names in sorted(pending.items())]
  with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
   zv=[r for rs in ex.map(zdiag,sorted(ds.items())) for r in rs]
  dest=o/'z-classification-sensitivity.jsonl.gz'
  with dest.open('wb') as raw:
   with gzip.GzipFile(fileobj=raw,mode='wb',filename='',mtime=0) as g:
    for r in zv:
     rec=r['Z_vendor_row'] if r['same_close'] else None
     counts['still_missing_1plus_U_field']+=1;counts['same_price_Z_row']+=bool(rec)
     if rec:
      for k in r['missing_U_fields']:
       if k in BY and norm(BY[k],rec.get(BY[k]),r['date']) is not None:counts['has_Z_only_'+k]+=1
     if r['provider_error']:counts['error_rows']+=1
     g.write((json.dumps(r,sort_keys=True,ensure_ascii=False)+'\n').encode())
  writej(o/'z-classification-sensitivity-audit.json',dict(counts=dict(counts),sha256=blob(dest),notes='Separate retrospective evidence; no file in date directories is altered. Price equality at the close defines the candidate roster. Z is a different vendor class, and Z first touch/count are not imputed as sealed-board statistics. 1min OHLC cannot recover exact seconds or every opening. End-of-day queue cash requires a time-stamped order-book knowledge of size, not merely OHLC/volume.'))
  print('Z diagnostic only',dict(counts),flush=True);return
 # Verify units and field identity on comparable names before using THS limit_amount.
 # No substitution of raw daily turnover or maximum orders for ending sealed cash.
 dsample=('20231110','20240401','20240930','20250312','20260316','20261204')
 def paired(d):
  n={x['ts_code']:x for x in call('limit_list_d',{'trade_date':d,'limit_type':'U'})}
  h={x['ts_code']:x for x in call('limit_list_ths',{'trade_date':d,'limit_type':'涨停池'})}
  return [dict(date=d,ts_code=c,close=n[c]['close'],native_fd_cny=n[c]['fd_amount'],ths_ending_limit_amount=h[c]['limit_amount'],native_daily_amount_cny=n[c]['amount']) for c in sorted(n.keys()&h.keys()) if n[c].get('close')==h[c].get('price') and (number(n[c].get('fd_amount')) or 0)>0 and (number(h[c].get('limit_amount')) or 0)>0]
 try:
  with cf.ThreadPoolExecutor(4) as t: pr=[i for g in t.map(paired,dsample) for i in g]
  ratios=[r['ths_ending_limit_amount']/r['native_fd_cny'] for r in pr]
  matched=sum(abs(v-1)<.00005 for v in ratios)
  use_ths_fd=len(pr)>=100 and matched>=.99*len(pr)
  writej(o/'ths-seal-unit-validation.json',dict(dates=dsample,n=len(pr),max_abs_relative_diff=max(abs(v-1) for v in ratios),median_ratio=statistics.median(ratios),within_0005_percent=matched,pass_gate=use_ths_fd,threshold='>=100 pairs and >=99% within 0.005 percent. Different datasets; pairs do not guarantee individual missing values.',docs=['https://tushare.pro/document/2?doc_id=298','https://tushare.pro/document/2?doc_id=355'],pairs=pr))
 except Exception as e:
  use_ths_fd=False;writej(o/'ths-seal-unit-validation.json',dict(pass_gate=False,error=str(e)))
 if a.validation_only:return
 # Save the raw historical dated trading-status evidence first.
 args={'ts_code':'600811.SH','start_date':'20250314','end_date':'20250318'}
 try:
  rr=call('suspend_d',args);ss=C.defaultdict(list)
  for r in rr:
   if r['ts_code']!='600811.SH' or not '20250314'<=r['trade_date']<='20250318':raise ValueError('wrong suspension record')
   ss[r['trade_date']+':'+r['ts_code']].append(r)
  writej(o/'suspensions-600811.json',ss);writej(o/'suspensions-600811-source.json',{'source_endpoint':ad.ENDPOINT,'api':'suspend_d','params':args,'fields':FIELDS['suspend_d'],'rows':rr,'issuer_filing':{'title':'东方集团股份有限公司关于实施退市风险警示暨停牌的公告','id':'临2025-034','url':'https://static.cninfo.com.cn/finalpage/2025-03-17/1222816222.PDF','verified_pages':[1,2],'event':'2025-03-17 full-day suspension, resuming 2025-03-18'},'notes':'S=suspended; R=resumed; no intraday timing specified. The next trade date explicitly reports R.'})
 except Exception as e:writej(o/'suspensions-600811-source.json',{'status':'unknown','error':str(e)})
 ds=C.defaultdict(dict)
 with gzip.open(a.features,'rt',encoding='utf8') as f:
  for l in f:
   r=json.loads(l);missing=[k for k in list(BY)+['turnover'] if r['f'][k] is None]
   if missing:ds[r['date']][r['ts_code']]=missing
 def process(arg):
  d,target=arg;folder=o/d
  snap=json.load(gzip.open(a.limits/(d+'.json.gz'),'rt'));caps={r['ts_code']:r['up_limit'] for r in snap['rows'] if r['ts_code'] in target}
  # Uses only the pinned official daily upper price, never fetches new OHLC.
  stats=C.Counter();err={};tbl={}
  def obtain(api,params):
   try:
    r=call(api,params);stats[api+'_raw']=len(r);ind={}
    for x in r:
     c=x['ts_code']
     if x.get('trade_date')!=d or c in ind:raise ValueError('date or duplicate identity')
     ind[c]=x
    tbl[api]=ind
   except Exception as e:err[api]=str(e);tbl[api]={}
  obtain('limit_list_d',dict(trade_date=d,limit_type='U'))
  if any('turnover' in miss for miss in target.values()):obtain('daily_basic',dict(trade_date=d))
  def match(r,px,cl):
   q=number(r.get(cl));return bool(q is not None and px and abs(q-px)<1e-7)
  if d>='20231101' and any(any(k in BY and (not match(tbl['limit_list_d'].get(c,{}),caps.get(c),'close') or norm(BY[k],tbl['limit_list_d'].get(c,{}).get(BY[k]),d) is None) for k in miss) for c,miss in target.items()):
   obtain('limit_list_ths',dict(trade_date=d,limit_type='涨停池'))
  limrows=[];baserows=[];missing_after={};proofs={}
  for c,req in sorted(target.items()):
   n=tbl['limit_list_d'].get(c,{});h=tbl.get('limit_list_ths',{}).get(c,{});b=tbl.get('daily_basic',{}).get(c,{})
   q=caps.get(c);n=n if n.get('limit')=='U' and match(n,q,'close') else {};h=h if h.get('limit_type')=='涨停池' and match(h,q,'price') else {}
   if n or h:
    rec=dict(ts_code=c,trade_date=d,close=q,limit_type='U')
    for k in list(TH)+['amount','turnover_ratio']:
     v=norm(k,n.get(k),d);source='limit_list_d' if v is not None else None
     if v is None and k in TH and (k!='fd_amount' or use_ths_fd):
      v=norm(k,h.get(TH[k]),d);source='limit_list_ths.'+TH[k] if v is not None else None
     rec[k]=v;rec[k+'_source']=source
    # Never use an alternate vendor's final-time clock that precedes the chosen initial clock.
    if rec.get('first_time') and rec.get('last_time') and rec['first_time']>rec['last_time']:
     rec['last_time']=rec['last_time_source']=None
    limrows.append(rec)
   else:rec={}
   turn=norm('turnover_rate',b.get('turnover_rate'),d)
   if turn is not None:baserows.append(dict(trade_date=d,ts_code=c,turnover_rate=turn))
   rem=[]
   for k in req:
    stats[k+'_missing_before']+=1
    source=(('daily_basic' if turn is not None else rec.get('turnover_ratio_source')) if k=='turnover' else rec.get(BY[k]+'_source'))
    if not source:rem.append(k)
    else:stats[k+'_available_after']+=1;stats['recovered_'+source]+=1
   if rem:missing_after[c]=rem
   if n or h:proofs[c]={'cap':q,'primary':n,'alternative':h}
  writecsv(folder/'limit_list_d.csv',limrows,CF)
  if 'daily_basic'in tbl:writecsv(folder/'daily_basic.csv',baserows,['trade_date','ts_code','turnover_rate'])
  # Keep original vendor rows of target names to make alternative mappings independently auditable.
  writej(folder/'event-evidence.json',dict(target_rows_only=True,raw_rows=proofs,provider_errors=err))
  return d,{'counts':dict(stats),'target_count':len(target),'unrecovered':missing_after,'errors':err,
    'limit_csv_sha256':blob(folder/'limit_list_d.csv'),'basic_csv_sha256':blob(folder/'daily_basic.csv') if 'daily_basic'in tbl else None}
 audit={};tot=C.Counter()
 with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
  for d,z in ex.map(process,sorted(ds.items())):audit[d]=z;tot.update(z['counts'])
 report={'reconstructed_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'offline_research_only':True,
         'upstream_D_original_bytes_available':False,'record_time':'Dated historical rows fetched retrospectively today, not original publication snapshots.',
         'source':'https://api.tushare.pro','docs':{'limit_list_d':'https://tushare.pro/document/2?doc_id=298','limit_list_ths':'https://tushare.pro/document/2?doc_id=355','daily_basic':'https://tushare.pro/document/2?doc_id=32','suspend_d':'https://tushare.pro/document/2?doc_id=214'},
         'contract':'Only targeted missing historical features. Use untouched existing observed values first. D was verified as strict first-board in fixed roster. Require matching session, security and raw observed close equal to official upper price for event rows. Alternative THS observations are distinct sources and not guaranteed equivalent. amount/fd_amount in CNY; THS limit_amount in the limit-up pool is monetary closing order size, never use maximum lu_limit_order. No KPL next-morning publication, pricing proxies, backward filling, OHLC requests or intraday guess.',
         'base_features_sha256':blob(a.features),'targets':sum(map(len,ds.values())),'days':len(ds),'counts':dict(tot),'dates_with_errors':{d:z['errors'] for d,z in audit.items() if z['errors']},'by_day':audit}
 writej(o/'event-supplement-audit.json',report);print('finished',report['targets'],len(ds),dict(tot),flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--adapter',type=Path,required=True);p.add_argument('--credential-file',type=Path);p.add_argument('--features',type=Path,default=HERE/'研究结果/DC30五年离线技术版-20261204/features.jsonl.gz');p.add_argument('--limits',type=Path,default=Path('/tmp/a5limit/stk_limit'));p.add_argument('--out',type=Path,default=HERE/'研究结果/DC30补齐数据重训-20261204/supplement');p.add_argument('--workers',type=int,default=8);p.add_argument('--validation-only',action='store_true');p.add_argument('--z-diagnostic-only',action='store_true');main(p.parse_args())
