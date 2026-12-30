"""Generate research-only rankings and a virtual ledger. No brokerage or order interface."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, re, tempfile
from pathlib import Path
from . import source as s
from . import model as m, shadow
from . import forward_training as ft, research_windows
from .ledger import build_ledger
from .quotes import SourceQuotes
from .exits import refresh_exit_reports
from src.dc30.exit_policy import policy_for_exit_date
from .profit_research import refresh_research
from .industries import refresh_industries
from .t_close import refresh_t_closes
ROOT=Path(__file__).resolve().parents[1]
LAUNCH='20261207'  # First included D for published rankings and all forward statistics.
def jread(p):return json.loads(p.read_bytes())
def save(p,v):
    b=(json.dumps(v,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))+'\n').encode()
    if p.exists() and p.read_bytes()==b:return False
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:f.write(b);tmp=f.name
    os.replace(tmp,p);return True

def prove(rows,D):
    codes=[r['code'] for r in rows]
    if len(codes)!=len(set(codes)) or any(not re.fullmatch(r'(?:60\d{4}\.SH|00\d{4}\.SZ)',c) for c in codes):raise ValueError('重复或无效股票代码 '+D)
    for col in ['profit_rank','promotion_rank']:
        if sorted(r[col] for r in rows)!=list(range(1,len(rows)+1)):raise ValueError('名次不连续 '+D)
    return rows

def promotion(days,source,as_of):
    counts={};hist=[]
    for d in days:
        if not d.get('forward') or d['status']!='READY':continue
        t=d['T'];q={};l={};obs=[]
        if t and t<=as_of:
            q=s.daily(source.read(s.rawkey(t,'daily')) or b'',t);l=s.daily(source.read(s.rawkey(t,'stk_limit')) or b'',t)
        for r in d['rows']:
            k=r['promotion_rank'];c=r['code'];v=None
            row=q.get(c,{});cap=l.get(c,{})
            if s.p.valid_bar(row) and s.p.pos(cap.get('up_limit')) and s.p.pos(cap.get('down_limit')) and float(row['high'])<=float(cap['up_limit'])+s.p.CENT and float(row['low'])>=float(cap['down_limit'])-s.p.CENT:
                v=s.p.cents(row['close'])==s.p.cents(cap['up_limit'])
            b=counts.setdefault(k,dict(rank=k,signals=0,known=0,promoted=0));b['signals']+=1
            if v is not None:b['known']+=1;b['promoted']+=int(v)
            obs.append(dict(code=c,promotion_rank=k,promoted=v))
        hist.append(dict(D=d['D'],T=t,observations=obs))
    for b in counts.values():b['rate']=b['promoted']/b['known'] if b['known'] else None
    return dict(scope='FORWARD_ONLY',method='T_CLOSE_LIMIT',as_of=as_of,by_rank=[counts[i] for i in sorted(counts)],daily=hist)

def build(source,archive,out,now=None,*,expected_date=None):
    live_clock=now is None
    now=(now or dt.datetime.now(s.BJ)).astimezone(s.BJ); today=now.strftime('%Y%m%d'); flags,windows=s.cal(archive); D=s.target(now,flags)
    if expected_date is not None and D!=m.date(expected_date):raise ValueError('eligible signal date changed before scoring')
    if D<LAUNCH:raise ValueError('before new system launch')
    model=m.load_model();out=Path(out); dst=out/'days'
    dst.mkdir(parents=True,exist_ok=True)
    days={p.stem:jread(p) for p in dst.glob('????????.json') if p.stem>=LAUNCH}
    for k,v in days.items():
        if v['D']!=k:raise ValueError('历史日期不匹配')
        prove(v.get('rows',[]),k)
    key=out/'feature-vintages.json'; pins=jread(key) if key.exists() else {}
    # Missing source days are displayed as pending until data arrives, never as an empty pool.
    catchup={D}|{d for d,flag in flags.items() if flag and LAUNCH<=d<=D}|{d for d,x in days.items() if x['status']=='DATA_PENDING' and d<=D}
    for d in sorted(catchup):
        prior=days.get(d)
        if prior and prior['status'] in ('READY','EMPTY','BACKTEST'):continue
        t,u=windows.get(d,(None,None)); st=now.isoformat(timespec='seconds')
        day=dict(D=d,T=t,U=u,rows=[],status='DATA_PENDING',forward=False,as_of=st,model_version=m.version_for_day(model,d),
                 upstream_repository=s.REPO,upstream_sha=source.head,archive_sha=archive.head,exit_clock=policy_for_exit_date(u) if u else None,simulation_only=True)
        # Capture daily input version even if the later pool attestation has not arrived.
        pin=s.rawkey(d,'daily')
        early=t and now<dt.datetime.combine(dt.datetime.strptime(t,'%Y%m%d').date(),dt.time(9,15),s.BJ)
        if (d==today or early) and d not in pins and pin in source.index:
            pins[d]=dict(ref=source.head,blob=source.index[pin])
        try:
            s.require(t and u,'上游交易日历未齐')
            research_context={}
            rows,rec=s.candidates(source,archive,d,pins,research=research_context,extensions=True)
            s.require((rec.get('T'),rec.get('U'))==(t,u),'首板池与交易日历不一致')
            vectors = {}
            if d >= m.SD01_START and rows:
                from . import sd01_features
                vectors = sd01_features.build(source, archive, d, rows)
            recent, history = None, []
            if d >= m.MX04S_START and rows:
                recent, history = ft.recent_pools(out, d, t)
                s.require(all(s.p.pos(r['context'].get('low')) and s.p.pos(r['context'].get('close'))
                              and r['context']['low'] <= r['context']['close'] for r in rows),
                          'MX04-S 缺有效 D 日价格')
            ranked = prove(m.score(model, rows, d, sd01_inputs=vectors, recent_codes=recent), d)
            if d >= m.SD01_START:
                m.archive_sd01_inputs(rows, vectors)
                day.update(model_sha256=m.SD01_SHA256,
                           sd01_minute_count=sum(r['sd01_minute_available'] for r in ranked))
                if d >= m.MX04S_START:
                    day.update(model_sha256=m.MX04S_SHA256, sd01_sha256=m.SD01_SHA256, mx04s_history=history)
                if day['sd01_minute_count'] < len(ranked):
                    print(f"::warning::SD01 {d} minute data {day['sd01_minute_count']}/{len(ranked)}. Missing inputs preserved.")
            stamp=dt.datetime.now(s.BJ) if live_clock else now
            cutoff=dt.datetime.combine(dt.datetime.strptime(t,'%Y%m%d').date(),dt.time(9,15),s.BJ)
            captured=dt.datetime.fromisoformat(rec['captured_at']); s.require(captured.tzinfo and captured<=stamp,'候选池时间凭证未就绪')
            eligible=stamp<cutoff and stamp>=dt.datetime.combine(dt.datetime.strptime(d,'%Y%m%d').date(),dt.time(15),s.BJ)
            day.update(status=('READY' if ranked else 'EMPTY') if eligible else 'BACKTEST',
                       forward=bool(eligible),frozen_at=stamp.isoformat(timespec='seconds') if eligible else None,
                       rows=ranked,pool_size=len(ranked),source_pool_digest=hashlib.sha256(archive.read(s.PREFIX+'/pools/'+d+'.json')).hexdigest(),
                       note='交易日前冻结。仅模拟，无真实委托。' if eligible else '事后回放，不进入模拟账户。')
        except s.Incomplete as e:day['note']=str(e)
        if day['forward']:
            ft.freeze(day,rows,research_context,model,day['frozen_at'],'at_freeze',out,save)
            snapshot=None
            if d>=shadow.START:
                try:
                    feature=jread(out/'forward-training'/'features'/(d+'.json'))
                    snapshot=shadow.freeze(day,feature,source,archive,model,out,save,
                                  (lambda:dt.datetime.now(s.BJ)) if live_clock else (lambda:now))
                    shadow.save_windows(snapshot,out,save)
                except (ValueError, OSError, KeyError) as exc:
                    print(f"::warning::DC30 shadow freeze unavailable for {d}: {exc}")
            if snapshot is None and rows and 'history_pins' in research_context:
                root=out/'forward-training'
                try:
                    research_windows.capture(jread(root/'features'/(d+'.json')),source,root,save,
                                             reconstructed=False,clock=None if live_clock else lambda:now)
                except (ValueError, OSError) as exc:
                    print(f"::warning::DC30 research window unavailable for {d}: {exc}")
        days[d]=day;save(dst/(d+'.json'),day)
    save(key,pins)
    all_days=[days[d] for d in sorted(days)]; save(out/'latest.json',days[D]);save(out/'history.json',dict(dates=sorted(days,reverse=True)))
    # Morning/evening scheduling never exposes future closes or unobserved fills.
    as_of=D  # Last eligible trading session, including recovery across holidays.
    quotes=SourceQuotes(source,archive)
    book=build_ledger(all_days,quotes,as_of=as_of,visible_at=dt.datetime.now(s.BJ) if live_clock else now)
    book.update(upstream_sha=source.head,archive_sha=archive.head,simulation_only=True,updated_at=now.isoformat(timespec='seconds'))
    verification=promotion(all_days,source,as_of)
    save(out/'ledger.json',book);save(out/'promotion.json',verification)
    refresh_exit_reports(all_days,quotes,as_of,out,upstream_sha=source.head,archive_sha=archive.head,save=save)
    refresh_industries(all_days,source,out,save)
    refresh_t_closes(all_days,source,as_of,out,save)
    refresh_research(all_days,model,as_of,out,save=save,promotion=verification)
    observed_at=(dt.datetime.now(s.BJ) if live_clock else now).isoformat(timespec='seconds')
    ft.refresh(all_days,dict(verification,upstream_sha=source.head),out,as_of,observed_at,save,source=source,evidence=getattr(quotes,"evidence",None),market_archive_sha=archive.head)
    return days[D],book

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--upstream',type=Path,required=True);a.add_argument('--archive',type=Path,required=True);a.add_argument('--out',type=Path,default=ROOT/'docs/data')
    a.add_argument('--expected-date',help='Abort if the eligible ranking day changed while queued')
    c=a.parse_args();d,b=build(s.Source(c.upstream),s.Source(c.archive),c.out,expected_date=c.expected_date)
    print(d['D'],d['status'],len(d['rows']),'profit paper accounts',len(b['accounts']))
if __name__=='__main__':main()
