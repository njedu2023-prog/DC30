"""T-session close-to-reference change for display only. Never an input to D ranking."""
import json
from decimal import Decimal
from pathlib import Path

from . import source as s
from .ledger import date8


def refresh_t_closes(days, source, as_of, out, save):
    date8(as_of)
    for day in days:
        if day['status'] not in ('READY', 'BACKTEST', 'EMPTY'):
            continue
        d, t = day['D'], day.get('T')
        if not t or t <= d:
            continue
        date8(t)
        codes = [r['code'] for r in day['rows']]
        key = s.rawkey(t, 'daily')
        blob = source.index.get(key) if t <= as_of else None
        state = 'PENDING' if t > as_of else ('OBSERVED' if blob else 'MISSING')
        dest = Path(out) / 't-close' / (d + '.json')
        prev = json.loads(dest.read_bytes()) if dest.is_file() else {}
        if ((prev.get('D'), prev.get('T'), prev.get('status'), prev.get('source_blob')) == (d, t, state, blob)
                and set(prev.get('changes', {})) == set(codes)):
            continue
        quotes = s.daily(source.read(key), t, set(codes)) if blob else {}
        changes = dict.fromkeys(codes)
        for code, row in quotes.items():
            if s.p.valid_bar(row) and s.p.pos(row.get('pre_close')):
                changes[code] = float(Decimal(row['close']) / Decimal(row['pre_close']) - 1)
        save(dest, dict(D=d, T=t, status=state, changes=changes, as_of=as_of,
                        upstream_sha=source.head, source_blob=blob))
