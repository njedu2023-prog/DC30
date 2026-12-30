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
from .model import date, SD01_START, SD01_ID, SD01_SHA256, MX04S_START, MX04S_ID, MX04S_SHA256, mx04s_release
from . import forward_training as ft
from src.dc30.exit_policy import exit_evidence_matches, policy_for_exit_date

def read(path):
    return json.loads(path.read_bytes()) if path.is_file() else None

def t_close_delivered(out, day, session, codes, results):
    close = read(out / 't-close' / (day['D'] + '.json')) or {}
    changes = close.get('changes', {})
    if (close.get('D') != day['D'] or close.get('T') != session
            or close.get('as_of', '') < session or set(changes) != codes):
        return False
    if any(value is None and results[code].get('buy_price') for code, value in changes.items()):
        return False
    if close.get('status') == 'MISSING':
        return not close.get('source_blob') and all(v is None for v in changes.values())
    return (close.get('status') == 'OBSERVED' and bool(close.get('source_blob'))
            and all(v is None or type(v) in (float, int) for v in changes.values()))


def promotion_delivered(out, day, session, results):
    if day['status'] == 'EMPTY':
        return True  # The promotion ledger contains only READY forward lists.
    stats = read(out / 'promotion.json') or {}
    batches = [b for b in stats.get('daily', []) if b['D'] == day['D']]
    if stats.get('as_of', '') < session or len(batches) != 1 or batches[0].get('T') != session:
        return False
    observations = batches[0].get('observations', [])
    ranks = {r['code']: r['promotion_rank'] for r in day['rows']}
    if len(observations) != len(ranks) or {r['code']: r.get('promotion_rank') for r in observations} != ranks:
        return False
    for row in observations:
        if type(row.get('promoted')) is bool:
            continue
        # A filled entry, an auction at the upper limit, and a verified zero-lot
        # ticket all required a valid daily bar and both limits in SourceQuotes.
        result = results[row['code']]
        if ('promoted' not in row or row['promoted'] is not None or result.get('buy_price')
                or result['reason'] in ('OPEN_AT_UPPER_LIMIT', 'NO_LOT')):
            return False
    return True


def processed_row(row, entry_day, u):
    status = row.get('status')
    if not row.get('reason'):
        return False
    if status == 'NO_FILL':
        return row['reason'] in ('OPEN_AT_UPPER_LIMIT', 'HALTED', 'NO_LOT')
    if status == 'ENTRY_UNKNOWN':
        return row['reason'] == 'ENTRY_EVIDENCE_MISSING'
    if entry_day:
        return (status == 'PENDING' and row['reason'] == 'AWAITING_EXIT_DAY'
                and (row.get('buy_price') or 0) > 0)
    if status == 'DEFERRED':
        return row['reason'] in ('HALTED', 'ALL_DAY_AT_LOWER_LIMIT', 'NO_SELLABLE_MINUTE')
    if status == 'EXIT_UNKNOWN':
        return row['reason'] not in ('AWAITING_ENTRY_DAY', 'AWAITING_EXIT_DAY')
    return (status == 'SETTLED' and row.get('sell_date') == u and bool(row.get('bar_end'))
            and exit_evidence_matches(dict(exit_date=u, planned_exit_clock=policy_for_exit_date(u),
                                           exit_bar_end=row['bar_end'], exit_clock=row.get('sell_time')), u)
            and (row.get('sell_price') or 0) > 0 and row.get('net_return') is not None)


def order_matches_result(order, row, day, rank):
    status = row['status']
    expected = {'PENDING': 'OPEN', 'ENTRY_UNKNOWN': 'ENTRY_UNKNOWN', 'NO_FILL': 'NO_FILL',
                'DEFERRED': 'HELD_BLOCKED', 'EXIT_UNKNOWN': 'EXIT_UNKNOWN', 'SETTLED': 'CLOSED'}
    expected_status = 'NO_LOT' if row['reason'] == 'NO_LOT' else expected[status]
    if (order.get('rank') != rank or order.get('code') != row['code']
            or (order.get('T'), order.get('U')) != (day['T'], day['U'])
            or order.get('planned_exit_clock') != policy_for_exit_date(day['U'])
            or order.get('status') != expected_status or order.get('buy_price') != row.get('buy_price')):
        return False
    if status in ('SETTLED', 'DEFERRED', 'EXIT_UNKNOWN') and day['U'] not in order.get('exit_evidence', {}):
        return False
    if status == 'SETTLED':
        return all(order.get(k) == row.get(k) for k in ('sell_date', 'bar_end', 'sell_price'))
    return expected_status in ('OPEN', 'NO_LOT') or order.get('reason') == row['reason']


def prior_sessions_receipt(out, session, accounts):
    for path in (out / 'days').glob('????????.json'):
        if path.stem >= session:
            continue
        day = read(path)
        if not day.get('forward') or day.get('status') not in ('READY', 'EMPTY'):
            continue
        if session not in (day.get('T'), day.get('U')):
            continue
        d = day['D']
        entry_day = day['T'] == session
        codes = {r['code'] for r in day['rows']}
        report = read(out / 'exits' / (d + '.json')) or {}
        rows = report.get('rows', [])
        by_code = {r['code']: r for r in rows}
        if (any(report.get(k) != day[k] for k in ('D', 'T', 'U'))
                or report.get('as_of', '') < session or report.get('ranking_status') != day['status']
                or report.get('exit_clock') != policy_for_exit_date(day['U'])
                or len(rows) != len(codes) or set(by_code) != codes
                or not all(processed_row(r, entry_day, day['U']) for r in rows)):
            return False, f'{d} full-pool results incomplete for {session}'
        if entry_day and not t_close_delivered(out, day, session, codes, by_code):
            return False, f'{d} T close incomplete for {session}'
        if entry_day and not promotion_delivered(out, day, session, by_code):
            return False, f'{d} T promotion incomplete for {session}'

        top = {r['profit_rank']: r['code'] for r in day['rows'] if r['profit_rank'] <= 10}
        for account in accounts:
            rank = account['rank']
            orders = [t for t in account.get('trades', []) if t.get('D') == d]
            if rank not in top and not orders:
                continue
            if rank not in top or len(orders) != 1 or not order_matches_result(orders[0], by_code[top[rank]], day, rank):
                return False, f'{d} paper rank {rank} does not match full-pool result for {session}'
    return True, 'published and reconciled'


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
        upgraded = d >= MX04S_START
        if (day['model_version'] != (MX04S_ID if upgraded else SD01_ID)
                or day.get('model_sha256') != (MX04S_SHA256 if upgraded else SD01_SHA256)
                or day.get('sd01_minute_count') != sum(r.get('sd01_minute_available') is True for r in rows)):
            return False,'SD01 release or minute coverage mismatch'
        if any(not all(k in r for k in ('sd01_t','sd01_night','sd01_morning','sd01_minute_available',
                                        'original057_profit_rank','rank4_profit_rank')) or
               abs(r['sd01_t']+r['sd01_night']+r['sd01_morning']-.0045-r['sd01_profit_score' if upgraded else 'profit_score']) > 1e-12 for r in rows):
            return False,'SD01 leg or comparison mismatch'
        if upgraded:
            meta = mx04s_release()
            feature = read(out/'forward-training'/'features'/(d+'.json')) or {}
            history = ft.recent_pools(out, d, t)[1] if rows else []
            if (day.get('sd01_sha256') != SD01_SHA256 or day.get('mx04s_history') != history
                    or feature.get('mx04s_history') != history or feature.get('sd01_sha256') != SD01_SHA256
                    or feature.get('model_sha256') != MX04S_SHA256 or feature.get('model_version') != MX04S_ID
                    or feature.get('frozen_list_sha256') != ft.digest(day)):
                return False,'MX04-S provenance mismatch'
            ranks = list(range(1,len(rows)+1))
            if any(sorted(r[key] for r in rows)!=ranks for key in ('sd01_profit_rank','mx04s_c_rank')):
                return False,'MX04-S comparison ranks incomplete'
            for r in rows:
                rank = r['profit_rank']
                expected_role = meta['roles'][rank-1] if rank <= 3 <= len(rows) else None
                if (r.get('mx04s_role') != expected_role or r.get('mx04s_score_source') not in ('SD01','MX02-C')
                        or (rank<=6 and r['mx04s_c_rank']>6)
                        or (rank>6 and r['mx04s_c_rank']!=rank)):
                    return False,'MX04-S role or original rank mismatch'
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
    return prior_sessions_receipt(out, d, accounts)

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
