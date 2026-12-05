"""Offline research only. Fund a fixed D/T/U schedule from two alternating cash accounts.
No data downloads, no fills reconstructed, no production ranking or ledger changes.

python3 -B scripts/offline_tech_equity.py --schedule S.jsonl --calendar C.json \
    --daily-dir D/daily --asof 20261204 --out OUT.json
Run separately for strict-U and actual first-sellable exit schedules.
"""
import argparse
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

VERSION = 'dc30.offline.two_accounts.v1'


def positive(x):
    return type(x) in (float, int) and math.isfinite(x) and x > 0


def finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def valid_ret(x):
    return finite(x) and x >= -1


def read_lines(path):
    with (gzip.open if str(path).endswith('.gz') else open)(path, 'rt', encoding='utf8') as f:
        return [json.loads(line) for line in f if line.strip()]


def quote_store(rows, cal, asof, root):
    """Read local files for exposed names only. No network or new quotes."""
    nday = {d:i for i,d in enumerate(cal)}
    need = defaultdict(set)
    for r in rows:
        t = r.get('T')
        if not t or t > asof:
            continue
        for s in r['seats']:
            if s.get('filled') in (True,1):
                end = min(asof,s.get('exit_date') or r.get('U') or asof)
                for d in cal[nday[t]:nday[end]+1]:
                    need[d].add(s['code'])
    store = {}
    for d, codes in need.items():
        p = Path(root)/(d+'.json.gz')
        if not p.is_file():
            continue
        with gzip.open(p,'rt',encoding='utf8') as f:
            data = json.load(f)
        for row in data['rows']:
            c = row['ts_code']
            if c in codes and row.get('trade_date')==d:
                if (d,c) in store:
                    raise ValueError('duplicate price '+d+' '+c)
                store[d,c] = row
    return store


def validate(rows,cal,asof):
    if cal != sorted(set(cal)) or asof not in cal:
        raise ValueError('calendar must be unique sorted and contain asof')
    dates = [x['D'] for x in rows]
    if not dates or dates!=sorted(set(dates)) or dates[-1]>asof:
        raise ValueError('schedule must be unique and sorted, ending by asof')
    nday = {d:i for i,d in enumerate(cal)}
    for r in rows:
        d=r['D'];i=nday[d];t=r.get('T');u=r.get('U')
        for day, offset in [(t,1),(u,2)]:
            exp=cal[i+offset] if i+offset<len(cal) else None
            if day is None and (exp is None or exp>asof):
                continue
            if day!=exp:
                raise ValueError('T/U differs from trading calendar on '+d)
        seats=r['seats']
        if len(seats)>2 or len({s['code'] for s in seats})!=len(seats):
            raise ValueError('invalid two-seat roster on '+d)
        for s in seats:
            fill=s.get('filled');ret=s.get('slot_return');ex=s.get('exit_date')
            if fill not in (None,True,False,0,1):
                raise ValueError('invalid fill flag')
            if ret is not None and not valid_ret(ret):
                raise ValueError('invalid return')
            if fill in (False,0) and ret not in (None,0):
                raise ValueError('nonfill has return')
            if fill is None and ret is not None:
                raise ValueError('unknown fill has return')
            if fill in (True,1) and ret is not None and (not ex or not u or ex<u or ex not in nday):
                raise ValueError('settled without a legal dated exit')
            if fill in (True,1) and (not t or not positive(s.get('entry_price'))):
                raise ValueError('filled position lacks actual opening price')


def equity_stats(points, start_nav, start_date):
    """Daily close drawdown includes opening capital; missing marks invalidate max drawdown."""
    if not points:
        return {'bars':0,'end_nav':start_nav,'return':None,'max_drawdown':None}
    v=points[-1]['nav'];complete=start_nav is not None and all(x['nav'] is not None for x in points)
    dd=peak=trough=None
    if complete:
        h=start_nav;hd=start_date;dd=0.;peak=trough=start_date
        for p in points:
            if p['nav']>h:
                h,hd=p['nav'],p['date']
            draw=(1-p['nav']/h) if h else 0.
            if draw>dd:
                dd,peak,trough=draw,hd,p['date']
    return dict(first=points[0]['date'],last=points[-1]['date'],bars=len(points),start_nav=start_nav,
                end_nav=v,known_marks=sum(p['nav'] is not None for p in points),
                **{'return':v/start_nav-1 if v is not None and positive(start_nav) else None},
                max_drawdown=dd,drawdown_peak=peak,drawdown_trough=trough,complete_marks=complete)


def replay(rows,cal,asof,quotes,suspended=(),estimate_missing_close=False):
    """Unknown execution breaks the full cash path permanently; missing marks alone can recover at a dated exit."""
    validate(rows,cal,asof)
    idx={d:i for i,d in enumerate(cal)}; first=rows[0]['D']
    buys={r['T']:r for r in rows if r.get('T') and r['T']<=asof}
    # At first D both sleeves hold cash. From first D+1, alternate even on no-score market days.
    cash=[.5,.5];active=[];counts=Counter();points=[];blocked=None
    first_gap=None;issues=[];archive_unknowns=[];estimates=[]
    for r in rows:
        for s in r['seats']:
            if (not r.get('T') or r['T']>asof):
                counts['pending_entry_seats']+=1
            elif s.get('filled') is None:
                archive_unknowns.append((r['D'],s['code'],'FILL_UNKNOWN'))
            elif s.get('filled') in (True,1) and r.get('U') and r['U']<=asof and s.get('slot_return') is None:
                archive_unknowns.append((r['D'],s['code'],'EXIT_UNKNOWN'))
    for day in cal[idx[first]:idx[asof]+1]:
        account=(idx[day]-idx[first]-1)%2
        allocation=0.;sold=0.;mark_issues=[];day_buys=[]
        if buys.get(day) and not blocked:
            batch=buys[day];half=cash[account]/2
            for s in batch['seats']:
                if half==0:counts['no_funded_seat']+=1;continue
                if s.get('filled') is None:
                    blocked={'date':day,'D':batch['D'],'code':s['code'],'reason':'T_FILL_UNKNOWN'};break
                if s['filled'] in (False,0):
                    counts['nonfill_kept_cash']+=1;continue
                active.append(dict(code=s['code'],D=batch['D'],T=day,U=batch.get('U'),a=account,notional=half,
                                   price=s['entry_price'],ex=s.get('exit_date'),ret=s.get('slot_return'),mark=None))
                allocation+=half;cash[account]-=half;counts['funded_buys']+=1;day_buys.append(s['code'])
        if not blocked:
            kept=[]
            for pos in active:
                if pos['ex']==day and pos['ret'] is not None:
                    proceeds=pos['notional']*(1+pos['ret']);cash[pos['a']]+=proceeds;sold+=proceeds
                    counts['funded_exits']+=1
                    if pos['U'] and day>pos['U']:counts['deferred_exits']+=1
                    continue
                if pos['U'] and day>=pos['U'] and pos['ret'] is None:
                    blocked={'date':day,'D':pos['D'],'code':pos['code'],'reason':'U_EXIT_UNKNOWN'};break
                q=quotes.get((day,pos['code']),{}) or {}
                if positive(q.get('close')) and (positive(q.get('pre_close')) or pos['T']==day):
                    if pos['T']==day:
                        if positive(q.get('open')) and abs(pos['price']-q['open'])>.005:
                            raise ValueError('entry inconsistent with raw T open: '+day+'/'+pos['code'])
                        pos['mark']=pos['notional']*q['close']/pos['price']
                    elif pos['mark'] is not None:
                        pos['mark']*=q['close']/q['pre_close']
                elif (day,pos['code']) in suspended and pos['T']!=day:
                    counts['confirmed_suspension_carry_marks']+=1
                elif estimate_missing_close and not q and pos['T']!=day and pos['mark'] is not None:
                    estimates.append({'date':day,'D':pos['D'],'code':pos['code'],'rule':'retain prior economic mark on missing daily row; hypothetical only'})
                else:
                    pos['mark']=None
                if pos['mark'] is None:
                    mark_issues.append({'date':day,'D':pos['D'],'code':pos['code'],'reason':'CLOSE_OR_REFERENCE_UNKNOWN'})
                kept.append(pos)
            if not blocked:active=kept
        if blocked and blocked['date']==day:issues.append(blocked)
        if mark_issues:issues.extend(mark_issues)
        nav=None if blocked or mark_issues else sum(cash)+sum(p['mark'] for p in active)
        if nav is None and first_gap is None:first_gap=day
        points.append(dict(date=day,nav=nav,account_at_open=account if day!=first else None,
                           account_cash=None if blocked else list(cash),
                           open_notional=allocation if not blocked else None,close_proceeds=sold if not blocked else None,
                           held_after_close=None if blocked else len(active),bought_codes=day_buys))
    by_year={};last_nav=1.;prev=first
    for y in sorted(set(x['date'][:4] for x in points)):
        ps=[x for x in points if x['date'].startswith(y)]
        by_year[y]=equity_stats(ps,last_nav,prev);last_nav=ps[-1]['nav'];prev=ps[-1]['date']
    hold=None if blocked else [{k:p[k] for k in ('code','D','T','U','a','notional','mark')} for p in active]
    return dict(daily=points,overall=equity_stats(points,1.,first),years=by_year,counts=dict(counts),
                first_unknown_nav_date=first_gap,blocked_execution=blocked,archive_unknown_seats=archive_unknowns,
                marks_or_execution_issues=issues,estimated_marks=estimates,asof_open_positions=hold)


def closed_segment(rows,cal,asof,quotes,suspended):
    """Choose the longest independently funded, entirely closed span by calendar length, never by returns.
    No internal cohort is skipped. Prior exposures are excluded by resetting opening capital to cash."""
    # Forbidden spans are D-cohorts without a verifiable fill/settlement by the cutoff, or missing marks.
    groups=[];segment=[]
    def finish():
        if segment:groups.append(list(segment));segment.clear()
    for r in rows:
        t,u=r.get('T'),r.get('U');ok=bool(t and t<=asof)
        for s in r['seats']:
            fill=s.get('filled');ex=s.get('exit_date')
            if fill is None:ok=False;continue
            if fill in (False,0):continue
            if s.get('slot_return') is None or not ex or ex>asof:ok=False;continue
            for i in range(cal.index(t),cal.index(ex)):
                d=cal[i];q=quotes.get((d,s['code']),{}) or {}
                if not (positive(q.get('close')) and (d==t or positive(q.get('pre_close'))) or (d!=t and (d,s['code']) in suspended)):
                    ok=False;break
        if ok:segment.append(r)
        else:finish()
    finish()
    def until(rs):
        return max([r['T'] for r in rs]+[s['exit_date'] for r in rs for s in r['seats'] if s.get('filled') in (True,1)])
    if not groups:return None
    selected=max(groups,key=lambda g:(cal.index(g[-1]['D'])-cal.index(g[0]['D']),len(g),-cal.index(g[0]['D'])))
    end=until(selected)
    sim=replay(selected,cal,end,quotes,suspended)
    if sim['asof_open_positions']!=[] or not sim['overall']['complete_marks']:
        raise AssertionError('selected complete segment unexpectedly failed')
    return dict(signal_start=selected[0]['D'],signal_end=selected[-1]['D'],settled_through=end,signal_days=len(selected),
                independent_cash_restart=True,overall=sim['overall'],years=sim['years'],counts=sim['counts'])


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for arg in ('schedule','calendar','daily-dir','asof','out'):ap.add_argument('--'+arg,required=True)
    ap.add_argument('--suspensions',help='optional date:code mapping to explicit full-day S suspension evidence')
    a=ap.parse_args();raw=Path(a.schedule);rows=read_lines(raw);cal=json.loads(Path(a.calendar).read_text())
    validate(rows,cal,a.asof);quotes=quote_store(rows,cal,a.asof,a.daily_dir)
    susp=set()
    if a.suspensions:
        for k,es in json.loads(Path(a.suspensions).read_text()).items():
            d,c=k.split(':')
            if any(z.get('suspend_type')=='S' and not z.get('suspend_timing') and z.get('trade_date')==d and z.get('ts_code')==c for z in es):
                susp.add((d,c))
    sim=replay(rows,cal,a.asof,quotes,susp)
    scenario=None
    if sim['marks_or_execution_issues'] and not sim['blocked_execution']:
        z=replay(rows,cal,a.asof,quotes,susp,estimate_missing_close=True)
        if z['estimated_marks']:
            scenario={k:z[k] for k in ('overall','years','daily','estimated_marks')}
            scenario['assumption']='Unobserved held-session daily close is marked at previous economic value; never infers a fill or changes cash. Separate scenario only.'
    observed=[pt for pt in sim['daily'] if pt['nav'] is not None]
    out=dict(schema=VERSION,estimated_prior_close_scenario=scenario,
             observed_marks_drawdown_lower_bound=equity_stats(observed,1.,rows[0]['D'])['max_drawdown'],asof=a.asof,schedule_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),
             calendar_sha256=hashlib.sha256(Path(a.calendar).read_bytes()).hexdigest(),
             contract={'initial_capital':1,'accounts':2,'fixed_slots_per_active_account':2,'roundtrip_decimal':.0045,
                       'fees':'Gross close mark while held, full archived net fee settled on sale exactly once.',
                       'valuation':'T mark equals notional * close/open, subsequent marks multiply by close/pre_close. Confirmed full-day halt only: previous economic value.',
                       'funding':'Use active account opening cash only. Unfilled/absent seats stay cash. No same-open reuse of later sale proceeds, no borrowed funds.',
                       'scope':'Offline modeled account, fractional economic shares, no size/impact/lot-rounding or broker fills. Only supplied scored signal days place entries; other sessions hold cash or carried positions.',
                       'max_drawdown':'Positive loss fraction at daily closes, from peak incl initial NAV; null when an interior mark is not established.'},
             longest_closed_segment=closed_segment(rows,cal,a.asof,quotes,susp),**sim)
    dest=Path(a.out);dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,indent=2)+'\n')
    print(json.dumps(dict(overall=sim['overall'],counts=sim['counts'],first_gap=sim['first_unknown_nav_date'],
                          longest=out['longest_closed_segment']['overall'] if out['longest_closed_segment'] else None),ensure_ascii=False))


if __name__=='__main__':main()
