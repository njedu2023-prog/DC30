"""Check whether frozen 50/50 positive top-two picks caught the day's best closed trades."""
from __future__ import annotations

import argparse
from collections import defaultdict
import gzip
import hashlib
import json
import math
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / '研究结果'
SOURCES = {
    'v1': RESEARCH / 'DC30首板盈1至盈10-20261204/continuous_predictions.jsonl.gz',
    'v2': RESEARCH / 'DC30条件盈利模型-20261204/predictions.jsonl.gz',
    'trades': RESEARCH / 'DC30首板-20261204/模拟交易.jsonl.gz',
}
OUT = ROOT / 'reports/20261204/direct-exit/winner-check.json'
NOFILL = {'T_OPEN_LIMIT_BROKE', 'T_ONE_PRICE_UP', 'T_SUSPENDED', 'T_DELISTED'}
PENDING = {'T_PENDING', 'U_PENDING'}
TARGETS = ('best', 'top_fifth')


def records(path):
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def keyindex(rows, start, asof):
    result = {}
    for row in rows:
        k = row['date'], row['ts_code']
        if start <= k[0] <= asof:
            if k in result:
                raise ValueError(f'duplicate {k}')
            result[k] = row
    return result


def resolved(row, asof):
    status = row['status']
    if status == 'CLOSED':
        if not row['date'] < row['T'] < row['U'] <= row['exit_date']:
            raise ValueError('invalid trade chronology')
        if row['exit_date'] > asof:
            return 'pending', None
        x = row['net_return']
        if type(x) not in (float, int) or not math.isfinite(x):
            raise ValueError('invalid closed trade')
        return 'closed', x
    if status in NOFILL:
        return ('no_fill', None) if row['T'] <= asof else ('pending', None)
    if status in PENDING:
        return 'pending', None
    raise ValueError(f'unrecognized trade status {status}')


def joined(v1, v2, trades, start, asof):
    a, b, t = (keyindex(x, start, asof) for x in (v1, v2, trades))
    if not t or a.keys() != t.keys() or b.keys() != t.keys():
        raise ValueError('source universes do not match')
    days = defaultdict(list)
    for (d, code), row in t.items():
        x, y = a[d, code]['order_score'], b[d, code]['order_score']
        if not all(type(z) in (float, int) and math.isfinite(z) for z in (x, y)):
            raise ValueError('invalid raw score')
        state, net = resolved(row, asof)
        days[d].append((code, (x+y)/2, state, net))
    return days


def random_hit(n, h, k):
    if not 0 <= h <= n or not 0 <= k <= n:
        raise ValueError('invalid population counts')
    return 1-math.comb(n-h, k)/math.comb(n, k)


def daily(pool):
    n = len(pool)
    selected = [r for r in sorted(pool, key=lambda r: (-r[1], r[0]))[:2] if r[1] > 0]
    k = len(selected)
    closed = sorted((r[3] for r in pool if r[2] == 'closed'), reverse=True)
    full = all(r[2] != 'pending' for r in pool)
    eligible = bool(full and closed and closed[0] > 0)
    d = dict(n=n, closed=len(closed), k=k, complete=full, eligible=eligible,
             no_fill_picks=sum(r[2] == 'no_fill' for r in selected))
    if eligible:
        base = (len(closed)+4)//5
        d['nominal_top_fifth'] = base
        for name, cutoff in zip(TARGETS, (closed[0], closed[base-1])):
            h = sum(v >= cutoff for v in closed)
            hit = any(r[2] == 'closed' and r[3] >= cutoff for r in selected)
            d[name] = dict(h=h,hit=int(hit),random=random_hit(n,h,k))
    return d


def ratio(a,b):
    return a/b if b else None


def summary(days):
    active = [r for r in days if r['eligible'] and r['k']]
    n = len(active)
    result = dict(all_days=len(days), universe_tickets=sum(r['n'] for r in days),
                  all_signal_days=sum(bool(r['k']) for r in days), all_no_signal_days=sum(not r['k'] for r in days),
                  all_no_signal_rate=ratio(sum(not r['k'] for r in days),len(days)),
                  complete_days=sum(r['complete'] for r in days), eligible_days=sum(r['eligible'] for r in days),
                  complete_days_without_positive_closed_trade=sum(r['complete'] and not r['eligible'] for r in days),
                  eligible_with_no_signal=sum(r['eligible'] and not r['k'] for r in days), participating_days=n,
                  one_pick_days=sum(r['k']==1 for r in active),two_pick_days=sum(r['k']==2 for r in active),
                  picks=sum(r['k'] for r in active),no_fill_picks=sum(r['no_fill_picks'] for r in active),
                  all_selected_unfilled_days=sum(r['no_fill_picks']==r['k'] for r in active))
    for name in TARGETS:
        actual=sum(r[name]['hit'] for r in active)
        expected=math.fsum(r[name]['random'] for r in active)
        result[name] = dict(hit_days=actual, eligible_participating_days=n, actual_rate=ratio(actual,n),
                            random_expected_hit_days=expected, random_rate=ratio(expected,n),
                            paired_difference=ratio(actual-expected,n),
                            boundary_tie_extra_days=sum(r[name]['h']>(1 if name=='best' else r['nominal_top_fifth']) for r in active))
    return result


def percentile(values,q):
    xs=sorted(values); f=(len(xs)-1)*q; a=int(f)
    return xs[a]+(xs[min(a+1,len(xs)-1)]-xs[a])*(f-a)


def paired_intervals(days, draws=3000, width=20, seed=20261204):
    if draws < 1 or width < 1:
        raise ValueError('invalid bootstrap configuration')
    series=[]
    for r in days:
        if r['complete']:
            active=bool(r['eligible'] and r['k'])
            series.append(([1]+[r[q]['hit']-r[q]['random'] for q in TARGETS]) if active else [0,0,0])
    n=len(series)
    if not any(r[0] for r in series):
        return {q:None for q in TARGETS}
    prefix=[[0,0.,0.]]
    for row in series*2:
        prefix.append([a+b for a,b in zip(prefix[-1],row)])
    rng=random.Random(seed); samples={q:[] for q in TARGETS}
    for _ in range(draws):
        left=n; totals=[0,0.,0.]
        while left:
            j=rng.randrange(n); size=min(width,left,n)
            for i in range(3):
                totals[i]+=prefix[j+size][i]-prefix[j][i]
            left-=size
        if totals[0]:
            for i,q in enumerate(TARGETS,1):
                samples[q].append(totals[i]/totals[0])
    return {q:{'low':percentile(v,.025),'high':percentile(v,.975),'valid_draws':len(v)} if v else None for q,v in samples.items()}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out',type=Path,default=OUT)
    args=ap.parse_args(); start='20211206'; asof='20261204'; draws=3000; width=20; seed=20261204
    pools=joined(*(records(SOURCES[name]) for name in ('v1','v2','trades')),start,asof)
    days={d:daily(pools[d]) for d in sorted(pools)}; all_rows=list(days.values())
    report=dict(window=[min(days),max(days)],asof=asof,source_files={name:{'path':str(p.relative_to(ROOT)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for name,p in SOURCES.items()},
                contract={'selection':'Mean of the two raw order scores, descending then ascending stock code. Select strictly positive scores among ranks 1 and 2. No replacement of unfilled selections.',
                          'eligible':'Every D-universe outcome resolved by cutoff and at least one closed net return strictly positive.',
                          'denominator':'Equal weight per eligible day with one or two selections. A no-fill selection cannot hit. No-signal days excluded in both arms.',
                          'best':'Highest archived net return among closed tickets. Include all tied at top.',
                          'top_fifth':'Sort all closed tickets by net return. Include returns >= rank ceil(n_closed/5) cutoff, with ties. The cutoff can be nonpositive.',
                          'random':'Uniform without replacement from the whole original D universe, including no-fills. Draw the same k as the model. Probability = 1 - C(N-H,k)/C(N,k).',
                          'ci':'Paired circular block bootstrap over all complete signal dates. Inactive dates carry zero weight. Recompute the active-day ratio in each draw, with analytical random expectation treated as known.',
                          'bootstrap_draws':draws,'bootstrap_width':width,'bootstrap_seed':seed,'rate_units':'fraction (multiply by 100 for % or percentage-point differences)'},
                overall=summary(all_rows),paired_95ci=paired_intervals(all_rows,draws,width,seed),
                annual={yr:summary([r for d,r in days.items() if d.startswith(yr)]) for yr in sorted({d[:4] for d in days})},
                incomplete_dates=[d for d,r in days.items() if not r['complete']])
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('overall','paired_95ci')},ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
