"""One GitHub publisher; validate the D-specific receipt before doing any ranking work."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
from . import source as s
from .daily import prove
from .ledger import SCHEMA as LEDGER_SCHEMA, FUNDING
from .model import date, SD01_START, SD01_ID, SD01_SHA256
from src.dc30.exit_policy import policy_for_exit_date

def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else None

def receipt(out, d):
    day = read(out / 'days' / (d+'.json'))
    if not day or day.get('D') != d:
        return False, 'missing dated list'
    if day.get('status') not in ('READY','EMPTY') or day.get('forward') is not True:
        return False, str(day.get('status'))+' '+str(day.get('note',''))
    rows = day['rows']
    t = date(day['T']); u = date(day['U'])
    stamp = dt.datetime.fromisoformat(day['frozen_at'])
    if (not d<t<u or stamp.utcoffset() is None or not
            dt.datetime.fromisoformat(d+'T15:00:00+08:00')<=stamp<dt.datetime.fromisoformat(t+'T09:15:00+08:00')
            or day.get('pool_size')!=len(rows) or (day['status']=='READY')!=bool(rows)
            or day.get('upstream_repository')!=s.REPO or not day.get('model_version')
            or not re.fullmatch('[0-9a-f]{64}',day.get('source_pool_digest',''))):
        raise ValueError('invalid frozen date, pool or provenance; preserve evidence and investigate')
    prove(rows,d)
    if d >= SD01_START:
        if (day['model_version'] != SD01_ID or day.get('model_sha256') != SD01_SHA256
                or day.get('sd01_minute_count') != sum(r.get('sd01_minute_available') is True for r in rows)):
            return False,'SD01 release or minute coverage mismatch'
        if any(not all(k in r for k in ('sd01_t','sd01_night','sd01_morning','sd01_minute_available',
                                        'original057_profit_rank','rank4_profit_rank')) or
               abs(r['sd01_t']+r['sd01_night']+r['sd01_morning']-.0045-r['profit_score']) > 1e-12 for r in rows):
            return False,'SD01 leg or comparison mismatch'
    if (read(out/'latest.json') != day or d not in (read(out/'history.json') or {}).get('dates',[])):
        return False,'missing current index or latest pointer'
    exits = read(out/'exits'/(d+'.json')) or {}
    if (exits.get('D')!=d or exits.get('ranking_status')!=day['status'] or exits.get('exit_clock')!=policy_for_exit_date(u)
            or sorted(x['code'] for x in exits.get('rows',[])) != sorted(x['code'] for x in rows)):
        return False,'exit report not delivered for this pool'
    book = read(out/'ledger.json') or {}; accounts=book.get('accounts',[])
    if book.get('schema')!=LEDGER_SCHEMA or book.get('funding_policy')!=FUNDING:
        return False,'paper ledger uses a retired funding policy'
    if any(t.get('status') in ('SKIPPED_OCCUPIED','PRIOR_EVIDENCE_MISSING') for a in accounts for t in a.get('trades',[])):
        return False,'legacy occupied-funds skip in paper ledger'
    if book.get('as_of','')<d or sorted(a['rank'] for a in accounts)!=list(range(1,11)):
        return False,'paper ledger is missing or stale'
    expected={r['profit_rank']:r['code'] for r in rows if r['profit_rank']<=10}
    for account in accounts:
        rank=account['rank']; orders=[o for o in account.get('trades',[]) if o.get('D')==d]
        if [o.get('code') for o in orders] != ([expected[rank]] if rank in expected else []):
            return False,'paper nominations differ from frozen top ten'
        if any(o.get('rank')!=rank or o.get('planned_exit_clock')!=policy_for_exit_date(u) or o.get('freeze',{}).get('model_version')!=day['model_version']
               or o.get('freeze',{}).get('frozen_at')!=day['frozen_at'] for o in orders):
            return False,'paper nomination receipt mismatch'
    return True,'published and reconciled'

def decision(now, flags, out, requested=''):
    now=now.astimezone(s.BJ); today=now.strftime('%Y%m%d'); clock=now.time()
    if requested:date(requested)
    if clock >= dt.time(19,30):
        if flags.get(today) is False or (today not in flags and now.weekday()>=5):
            return 'skip',today,'exchange closed'
        d=today
    elif clock < dt.time(9,15):
        d=s.target(now,flags)
    else:
        return 'skip',today,'outside the evening or pre-auction recovery window'
    if requested and requested!=d:
        raise ValueError('requested signal day differs from the eligible day; no backdating')
    ok,note=receipt(out,d)
    return ('skip' if ok else 'run'),d,note

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('mode',choices=['plan','verify'])
    ap.add_argument('--requested',default='');ap.add_argument('--archive',type=Path);ap.add_argument('--out',type=Path,default=Path('docs/data'))
    a=ap.parse_args()
    if a.mode=='verify':
        ok,note=receipt(a.out,date(a.requested));print(a.requested,note)
        if not ok:raise SystemExit('Official delivery not complete: '+note)
    else:
        flags,_=s.cal(s.Source(a.archive))
        state,d,note=decision(dt.datetime.now(s.BJ),flags,a.out,a.requested)
        print(d,state,note)
        if os.getenv('GITHUB_OUTPUT'):
            with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write(f'action={state}\nsignal_date={d}\n')

if __name__=='__main__':main()
