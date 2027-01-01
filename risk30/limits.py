"""Retrieve just the T price limits pinned by DC30 evidence. No floating upstream refs."""
import csv
from datetime import datetime
from decimal import Decimal
from hashlib import sha1
from io import StringIO
import re
from time import sleep
from urllib.request import urlopen

from cascade.forward_training import read
from cascade.source import BJ, REPO, rawkey
from .core import require


def pin(data, board, entry, asof):
    t = board['T']
    if t > asof:
        return None
    key = rawkey(t, 'stk_limit')
    for revision in reversed(entry['revisions']):
        stamp = datetime.fromisoformat(revision['observed_at'])
        require(stamp.utcoffset() is not None, 'missing T observation timezone')
        if revision['as_of'] > asof or stamp.astimezone(BJ).strftime('%Y%m%d') > asof:
            continue
        name = revision['path']
        require(re.fullmatch('labels/'+board['D']+r'-[a-f0-9]{20}\.json', name), 'invalid label path')
        obj = read(data/'forward-training'/name)
        sha = obj.get('market_main_sha')
        blobs = {q.get('market_evidence', {}).get('T', {}).get(key) for q in obj['rows']} - {None}
        if not blobs or not sha:
            continue
        require(obj['upstream_repository'] == REPO and len(blobs) == 1 and
                all(re.fullmatch('[a-f0-9]{40}', oid) for oid in [sha, *blobs]), 'ambiguous price limit')
        return dict(t=t, path=key, commit=sha, blob=blobs.pop())


def download(proof):
    url = f"https://raw.githubusercontent.com/{REPO}/{proof['commit']}/{proof['path']}"
    for attempt in range(3):
        try:
            with urlopen(url, timeout=30) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            sleep(2 ** attempt)


def limits(data, board, entry, asof, previous, fetch):
    proof = pin(data, board, entry, asof)
    if previous:
        require(proof and previous['t'] == board['T'] and previous['blob'] == proof['blob'],
                'T limit evidence changed')
        return previous
    if not proof or not fetch:
        return None
    raw = fetch(proof)
    require(sha1(b'blob %d\0' % len(raw)+raw).hexdigest() == proof['blob'], 'wrong upstream limit blob')
    codes = {q['code'] for q in board['rows']}
    upper = {}
    for q in csv.DictReader(StringIO(raw.decode('utf-8-sig'))):
        code = q['ts_code']
        if code not in codes:
            continue
        require(q['trade_date'] == board['T'] and code not in upper, 'invalid limit row')
        if q['up_limit']:
            value = Decimal(q['up_limit'])
            require(value.is_finite() and value > 0, 'bad upper price')
            upper[code] = str(value)
    return dict(**proof, upper=upper)
