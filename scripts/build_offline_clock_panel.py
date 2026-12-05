"""Replay fixed DC30 seats at each executable clock, with identical costs and open entries."""
import argparse, collections, functools, gzip, hashlib, io, json, math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
ASOF='20261204'
FEE=.0045
EPS=1e-7
def fmt(k):return f'{k//60:02}:{k%60:02}'
CONT=list(range(570,690))+list(range(780,897))
CLOCKS=['09:25']+[fmt(k) for k in CONT]+['15:00']
LATER=object()

def ispos(x):return isinstance(x,(int,float)) and math.isfinite(x) and x>0
def hsh(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def loads(p):return json.loads(p.read_bytes())
def read_lines(p):
    with (gzip.open if str(p).endswith('.gz') else open)(p,'rt',encoding='utf8') as f:
        return [json.loads(l) for l in f if l.strip()]

def day_path(s,lim,bars):
    """For each clock return (execution clock, observed price), LATER for confirmed inability, None if unknown."""
    floor,cap=lim['down_limit'],lim['up_limit']
    if not all(ispos(v) for v in (s.get('high'),s.get('low'),floor,cap,s.get('open'),s.get('close'))):raise ValueError('invalid session')
    if abs(s['high']-floor)<EPS:return dict.fromkeys(CLOCKS,LATER)
    def at(px):
        if not ispos(px) or not s['low']-EPS<=px<=s['high']+EPS or not floor-EPS<=px<=cap+EPS:raise ValueError(('minute outside daily range',px,s,lim))
        return px>floor+EPS
    final=bars.get('15:00');nxt=None
    if final:
        if final['vol']<0:raise ValueError('negative volume')
        if not final['vol']:nxt=LATER
        else:
            px=final.get('close')
            # Only a positive-volume closing print that matches the official close qualifies.
            if ispos(px) and abs(px-s['close'])<EPS:
                nxt=('15:00',px) if at(px) else LATER
    paths={'15:00':nxt}
    for k in reversed(CONT):
        clock=fmt(k);bar=bars.get(fmt(k+1))
        if bar is None:nxt=None
        elif bar['vol']<0 or not math.isfinite(bar['vol']):raise ValueError('invalid bar volume')
        elif bar['vol']>0 and at(bar.get('open')):nxt=(clock,bar['open'])
        paths[clock]=nxt
    # Order pre-submitted for the opening process; official open may be first continuous print.
    paths['09:25']=('09:25',s['open']) if at(s['open']) else paths['09:30']
    return paths


def make(a,bar_reader):
    cal=loads(a.market/'cal.json');ix={d:i for i,d in enumerate(cal)};susp=loads(a.suspensions);rawh={}
    @functools.lru_cache(48)
    def day(kind,d):
        p=a.market/kind/(d+'.json.gz');blob=p.read_bytes();rawh[kind,d]=hashlib.sha256(blob).hexdigest()
        x=json.loads(gzip.decompress(blob));ls=x if isinstance(x,list) else x['rows']
        return {r['ts_code']:r for r in ls}
    def is_susp(d,c):return any(r.get('trade_date')==d and r.get('ts_code')==c and r.get('suspend_type')=='S' and not r.get('suspend_timing') for r in susp.get(d+':'+c,[]))
    sched=read_lines(a.schedule);ct=collections.Counter();diffs=[];rows=[];missing=[];per=collections.defaultdict(collections.Counter)
    for group in sched:
        D,T,U=[group[k] for k in ('D','T','U')]
        if cal[ix[D]+1:ix[D]+3]!=[T,U]:raise ValueError(('calendar',D,T,U))
        for seat in group['seats']:
            c=seat['code'];ct['seats']+=1
            head=dict(D=D,T=T,U=U,rank=seat['rank'],code=c,name=seat['name'],filled=seat['filled'],entry_price=seat.get('entry_price'))
            out=dict.fromkeys(CLOCKS);ex=dict.fromkeys(CLOCKS);when=dict.fromkeys(CLOCKS)
            if seat['filled'] is False:
                ct['nonfill']+=1;out=dict.fromkeys(CLOCKS,0.);ex=dict.fromkeys(CLOCKS,T)
            elif seat['filled'] is True and U<=a.asof:
                ct['mature_buys']+=1
                t=day('daily',T)[c];ep=seat['entry_price']
                if abs(t['open']-ep)>EPS:raise ValueError('T opening price')
                mult=1.;pc=t['close'];pending=None
                for date in cal[ix[U]:ix[a.asof]+1]:
                    q=day('daily',date).get(c)
                    if not q or not q.get('vol'):
                        choices=dict.fromkeys(CLOCKS,LATER if is_susp(date,c) else None)
                    else:
                        lim=day('stk_limit',date)[c];mult*=pc/q['pre_close'];pc=q['close']
                        locked=abs(q['high']-lim['down_limit'])<=EPS
                        bars={} if locked else bar_reader(a.minutes,date,c)
                        choices=day_path(q,lim,bars)
                    if date==U:todo=CLOCKS;pending=[]
                    else:todo=pending;pending=[]
                    for clk in todo:
                        # Consistent with baseline: on later days resume at 09:30 continuous bar.
                        val=choices[clk if date==U else '09:30']
                        if val is LATER:pending.append(clk)
                        elif val is not None:
                            sale,px=val;out[clk]=px*mult/ep-1-FEE;ex[clk]=date;when[clk]=sale
                    if not pending:break
                nn=[k for k,v in out.items() if v is None]
                if nn:missing.append(dict(D=D,U=U,code=c,unknown_clocks=nn))
                for k in CLOCKS:
                    if out[k] is None:per[k]['unknown']+=1
                    else:
                        per[k]['closed']+=1;per[k]['later_day']+=ex[k]>U;per[k]['same_day_later_time']+=ex[k]==U and when[k]!=k
            else:ct['unmatured']+=1
            old=seat.get('slot_return');new=out['10:00']
            if (old is None)!=(new is None) or old is not None and (abs(old-new)>1e-8 or (seat['filled'] and seat.get('exit_date')!=ex['10:00'])):
                diffs.append(dict(D=D,U=U,code=c,expected=old,recomputed=new,old_date=seat.get('exit_date'),observed_date=ex['10:00']))
            rows.append(dict(**head,returns=out,exit_dates=ex,exit_clocks=when))
    a.out.mkdir(exist_ok=True,parents=True)
    def savej(n,v):(a.out/n).write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    savej('execution-audit.json',dict(asof=a.asof,clocks=CLOCKS,counts=dict(ct),by_clock=dict(per),unknown_mature_seats=missing,
        baseline_mismatches=diffs,schedule_sha256=hsh(a.schedule),calendar_sha256=hsh(a.market/'cal.json'),suspension_sha256=hsh(a.suspensions),
        raw_price_hashes_digest=hashlib.sha256(''.join(k[0]+' '+k[1]+' '+v+'\n' for k,v in sorted(rawh.items())).encode()).hexdigest()))
    path=a.out/'exit-panel.jsonl.gz';tmp=path.with_suffix('.partial')
    with tmp.open('wb') as f,gzip.GzipFile(filename='',fileobj=f,mode='wb',mtime=0) as g:
        for r in rows:g.write((json.dumps(r,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode())
    tmp.replace(path);print(ct,'unknown mature seats',len(missing),'10:00 differences',len(diffs),flush=True)

if __name__=='__main__':
    from prepare_offline_exit_minutes import read_bars
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('schedule','minutes','suspensions','out'):p.add_argument('--'+n,required=True,type=Path)
    p.add_argument('--market',type=Path,default=Path('/tmp/a5limit'));p.add_argument('--asof',default=ASOF)
    make(p.parse_args(),read_bars)
