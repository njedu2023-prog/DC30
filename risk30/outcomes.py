"""Read only DC30 point-in-time paper evidence. No market requests or book changes."""
from datetime import datetime
from decimal import Decimal
from math import isclose, isfinite
from pathlib import Path
import re

from cascade.exits import SCHEMA as EXIT_SCHEMA
from cascade.forward_training import LABEL_SCHEMA, digest, read
from cascade.ledger import CAP, CN, COST, date8
from cascade.source import REPO, require
from src.dc30.exit_policy import exit_evidence_matches, first_bar_end, policy_for_exit_date


def _observed(stamp):
    instant = datetime.fromisoformat(stamp)
    require(instant.utcoffset() is not None, 'missing observation timezone')
    return instant.astimezone(CN).strftime('%Y%m%d')


def _positive(value):
    return type(value) in (float, int) and isfinite(value) and value > 0


def _versions(root, board, revisions, asof, *, study=False):
    """A later evidence refresh must not move the original date of knowledge."""
    d = board['D']
    codes = {row['code'] for row in board['rows']}
    previous = ''
    for rev in revisions:
        seen = _observed(rev['observed_at'])
        require(previous <= seen and rev['as_of'] <= seen, 'backdated risk evidence')
        previous = seen
        if seen > asof:
            continue
        prefix = ('' if study else 'labels/') + d + '-'
        require(re.fullmatch(prefix + r'[0-9a-f]{20}\.json', rev['path']), 'untrusted evidence path')
        doc = read(root / rev['path'])
        sha = digest(doc)
        require(rev['path'] == prefix + sha[:20] + '.json'
                and all(doc[k] == rev[k] for k in ('as_of', 'observed_at'))
                and all(doc[k] == board[k] for k in ('D', 'T', 'U'))
                and doc['round_trip_cost'] == float(COST), 'wrong risk evidence version')
        if study:
            require(sha == rev['sha256'] and doc['schema'] == 'dc30.profit-exit-study.v1'
                    and doc['simulation_only'] is True and doc['upstream'] == REPO
                    and doc['frozen_hash'] == digest(board) and doc['model'] == board['model_version'],
                    'wrong exit study source')
        else:
            require(doc['schema'] == LABEL_SCHEMA and doc['upstream_repository'] == REPO
                    and digest(doc['rows']) == rev['rows_sha256'] == doc['rows_sha256'],
                    'wrong label source')
        rows = {row['code']: row for row in doc['rows']}
        require(rows.keys() == codes and len(rows) == len(doc['rows']), 'risk evidence cohort mismatch')
        yield seen, doc, rows


def _daily(blobs, day):
    return all(re.fullmatch('[0-9a-f]{40}', blobs.get(f'data/raw/{day[:4]}/{day}/{name}.csv', ''))
               for name in ('daily', 'stk_limit'))


def _minute(blobs, day, code):
    return _daily(blobs, day) and any(
        re.fullmatch('[0-9a-f]{40}', blobs.get(f'{prefix}/{day}/minute/1min/{code}.csv', ''))
        for prefix in (f'data/raw/{day[:4]}', 'data/dc30_exit_archive/sessions'))


def _bar(time):
    if not time or not time.endswith(':00'):
        return None
    if time == '15:00:00':
        return time
    try:
        return first_bar_end(time[:5]) + ':00'
    except ValueError:
        return None


def _clock(u, sale, time, end):
    if not end or end != _bar(time):
        return False
    event = dict(exit_date=sale, planned_exit_clock=policy_for_exit_date(u), exit_clock=time, exit_bar_end=end)
    return exit_evidence_matches(event, u)


def _settle(out, known, sale, time, price, net, multiplier):
    require(_positive(price) and _positive(multiplier) and type(net) in (float, int)
            and isclose(price * multiplier / out['buy_price'] - 1 - float(COST), net, abs_tol=1e-12),
            'inconsistent after-cost result')
    if out['exit_known']:
        require((out['sell_date'], out['sell_time'], out['sell_price'], out['net_return']) ==
                (sale, time, price, net), 'changed confirmed exit')
        return
    out.update(status='SETTLED', exit_known=known, sell_date=sale, sell_time=time, sell_price=price,
               net_return=net, multiplier=multiplier)


def _maturity_digest(board, doc, rows):
    # Reconstruct that revision's maturity report, never bind a historical roll
    # to today's possibly refreshed exits/D.json. The study stores this hash.
    extra = {'promoted', 't_close_change', 'seat_net_return', 't_auction', 'market_evidence'}
    report = dict(schema=EXIT_SCHEMA, D=board['D'], T=board['T'], U=board['U'], exit_clock=doc['exit_clock'],
                  as_of=doc['as_of'], ranking_status=board['status'], round_trip_cost=doc['round_trip_cost'],
                  scope='FULL_POOL_PER_STOCK_PROXY', simulation_only=True, upstream_repository=REPO,
                  upstream_sha=doc['exit_upstream_sha'], archive_sha=doc['exit_archive_sha'],
                  input_fingerprint=doc['exit_fingerprint'],
                  rows=[{k: v for k, v in rows[r['code']].items() if k not in extra} for r in board['rows']])
    return digest(report)


def _labels(out, board, versions):
    t, u = board['T'], board['U']
    maturities = {}
    for seen, doc, rows in versions:
        if doc['as_of'] < t:
            continue
        if doc['as_of'] < u or doc['exit_clock'] == policy_for_exit_date(u):
            maturities.setdefault(_maturity_digest(board, doc, rows), (seen, rows))
        for code, row in rows.items():
            result = out[code]
            evidence = row.get('market_evidence', {})
            status = row['status']
            if not _daily(evidence.get('T', {}), t):
                if result['filled'] is None:
                    result['status'] = 'ENTRY_UNKNOWN'
                continue
            if not result['exit_known']:
                result['status'] = 'EXIT_UNKNOWN' if status == 'SETTLED' else status
            if status == 'NO_FILL':
                require(result['filled'] is not True and not row.get('buy_price')
                        and row.get('net_return') is None, 'conflicting non-fill evidence')
                result.update(filled=False, entry_known=result['entry_known'] or seen)
                continue
            if status not in ('PENDING', 'SETTLED', 'DEFERRED', 'EXIT_UNKNOWN') or not _positive(row.get('buy_price')):
                continue
            require(result['filled'] is not False and result.get('buy_price', row['buy_price']) == row['buy_price'],
                    'changed simulated entry')
            result.update(filled=True, entry_known=result['entry_known'] or seen, buy_price=row['buy_price'])
            if (status == 'SETTLED' and doc['as_of'] >= u and doc['exit_clock'] == policy_for_exit_date(u)
                    and row.get('sell_date') == u and row.get('reason') == 'VERIFIED_MINUTE_PROXY'
                    and _minute(evidence.get('U', {}), u, code)
                    and _clock(u, u, row.get('sell_time'), row.get('bar_end'))):
                _settle(result, seen, u, row['sell_time'], row['sell_price'], row['net_return'],
                        row['reference_multiplier'])
    return maturities


def _study(data, board, asof, out, maturities):
    directory = data / 'exit-study'
    index = directory / 'index.json'
    if not index.exists():
        return
    d, t, u = board['D'], board['T'], board['U']
    studies = [s for s in read(index)['days'] if s['D'] == d]
    if not studies:
        return
    require(len(studies) == 1, 'duplicate exit study')
    study = studies[0]
    for seen, doc, rows in _versions(directory, board, study['revisions'], asof, study=True):
        maturity = maturities.get(doc['maturity_report_sha256'])
        if doc['as_of'] < t or not maturity:
            continue
        for code, row in rows.items():
            result = out[code]
            if not result['filled'] or result['buy_price'] != row.get('entry_price'):
                continue
            # t_close_change uses the exchange reference, NOT our simulated T entry.
            change = row.get('entry_to_t_close')
            if change is not None:
                require(isfinite(change) and change > -1 and result['intraday'] in (None, change),
                        'changed T close evidence')
                result.update(intraday=change, close_known=result['close_known'] or max(seen, maturity[0], result['entry_known']))
            sale, time = row.get('exit_date'), row.get('exit_time')
            if (maturity[1][code]['status'] != 'DEFERRED'
                    or row.get('maturity_status') != 'DEFERRED' or row.get('final_status') != 'SETTLED'
                    or row.get('reason') != 'VERIFIED_MINUTE_PROXY' or not time or not sale
                    or not u < sale <= doc['as_of'] or result['status'] not in ('DEFERRED', 'SETTLED')
                    or doc.get('exit_clock', study['exit_clock']) != policy_for_exit_date(u)
                    or not _minute(row.get('roll_evidence', {}).get(sale, {}), sale, code)):
                continue
            # The roll document records execution start and source-minute hashes.
            if not _clock(u, sale, time, _bar(time)):
                continue
            net = row['filled_net']
            require(net == row['seat_net'] and _positive(row['exit_price']), 'invalid deferred amount')
            factor = (1 + net + float(COST)) * result['buy_price'] / row['exit_price']
            _settle(result, max(seen, maturity[0]), sale, time, row['exit_price'], net,
                    1 if isclose(factor, 1, rel_tol=0, abs_tol=1e-12) else factor)


def _tickets(data, board, asof):
    path = data / 'ledger.json'
    if not path.is_file():
        return None
    book = read(path)
    if book['as_of'] != asof or _observed(book['updated_at']) > asof:
        return None
    require(book['source_repo'] == REPO and book['simulation_only'] is True and book['broker_execution'] is False
            and book['ticket_budget'] == CAP and book['round_trip_cost_rate'] == float(COST), 'wrong risk book')
    tickets = {}
    for account in book['accounts']:
        for trade in account['trades']:
            if trade['D'] != board['D'] or trade['status'] != 'CLOSED':
                continue
            require(trade['rank'] == account['rank'] and trade['code'] not in tickets
                    and all(trade[k] == board[k] for k in ('T', 'U'))
                    and all(trade['freeze'][k] == board[k] for k in ('archive_sha', 'upstream_sha', 'frozen_at', 'model_version')),
                    'mismatched paper ticket')
            tickets[trade['code']] = trade
    return tickets


def _amount(result, row, ticket, upper):
    entry = Decimal(str(result['buy_price']))
    if upper is not None:
        cap = Decimal(str(upper))
        require(cap.is_finite() and cap > entry, 'bad T upper limit')
        qty = int(CAP / (cap * (1 + COST) * 100)) * 100
    elif ticket:
        qty = ticket['qty']
    else:
        return
    require(qty > 0 and qty % 100 == 0, 'ineligible lot')
    pnl = qty * (Decimal(str(result['sell_price'])) * Decimal(str(result['multiplier'])) - entry * (1 + COST))
    fen = int(round(pnl, 2) * 100)
    if ticket:
        require(ticket['rank'] == row['profit_rank'] and ticket['qty'] == qty
                and all(ticket[k] == result[k] for k in ('buy_price', 'sell_date', 'sell_time', 'sell_price', 'net_return'))
                and Decimal(str(ticket['pnl'])) * 100 == fen, 'paper P&L mismatch')
    result.update(net_fen=fen, net_known=result['exit_known'], qty=qty)


def outcomes(data: Path, board: dict, entry: dict, asof: str, *, upper=None):
    """Use the earliest independently evidenced outcomes visible by Beijing day asof."""
    date8(asof)
    require(board['upstream_repository'] == REPO and board['D'] == entry['D'] <= asof
            and board['D'] < board['T'] < board['U'], 'wrong risk cohort')
    out = {r['code']: dict(filled=None, entry_known=None, intraday=None, close_known=None, overnight=None,
                          overnight_known=None, net_return=None, net_fen=None, exit_known=None, net_known=None,
                          sell_date=None, status='PENDING') for r in board['rows']}
    require(len(out) == len(board['rows']) == entry['n'], 'duplicate or missing risk name')
    maturities = _labels(out, board, _versions(data / 'forward-training', board, entry['revisions'], asof))
    _study(data, board, asof, out, maturities)
    tickets = _tickets(data, board, asof)
    for row in board['rows']:
        code = row['code']
        result = out[code]
        if result['exit_known'] is None:
            continue
        if result['intraday'] is not None:
            # Gross adjusted exit relative to T close, including deferred sessions.
            result['overnight'] = (1 + result['net_return'] + float(COST)) / (1 + result['intraday']) - 1
            result['overnight_known'] = max(result['exit_known'], result['close_known'])
        if tickets is not None and row['profit_rank'] <= 10:
            require(code in tickets, 'missing verified paper close')
        _amount(result, row, (tickets or {}).get(code), (upper or {}).get(code))
    return out
