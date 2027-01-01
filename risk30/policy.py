"""Locked FB-risk-v1 protocol. Ranks select the seat, never enter the classifier."""
from math import isfinite
from cascade.model import MX04S_ID, MX04S_SHA256

SYSTEM = 'DC30'
VERSION = 'FB-risk-v1'
FEATURES = ['d_gap', 'first', 'last', 'opens', 'seal_ratio', 'turnover',
            'log_amount', 'amount_ratio5', 'bias5', 'range', 'log_pool_size']
CUTS = {'R2': -.04, 'R4': -.04, 'R5': -.06}
TITLES = {
    'R1': ('竞价未买', 'T 日竞价确认未买入。包含开盘涨停、停牌和预算不足一手。'),
    'R2': ('买入日走弱', '已模拟买入，从 T 日买价至当日收盘下跌至少 4%。'),
    'R3': ('全池净亏', '全榜逐股按独立预算模拟买入，实际可卖时退出，扣费后净额小于零。'),
    'R4': ('隔夜再跌', '从 T 日收盘至首次可卖的模拟退出，调整价格基准后再跌至少 4%。'),
    'R5': ('扣费重亏', '从模拟买入至实际可卖日退出，扣费后收益率不高于 −6%。'),
    **{f'X3-{i}': (f'盈{i}净亏', f'仅 MX04-S 盈{i}，独立预算模拟退出后净额小于零。')
       for i in (1, 2, 3)}
}


def recipe(key):
    seat = key.startswith('X3-')
    loss = seat or key == 'R3'
    return dict(version=VERSION, title=TITLES[key][0], definition=TITLES[key][1],
                source='njedu2023-prog/a-share-top3-data', learner='FB-logit-v1',
                cohort=MX04S_SHA256 if seat else 'whole-first-board', features=FEATURES,
                event_cut=CUTS.get(key), baseline='first-board-checks-v1',
                budget=100000, cost=.0045, maturity='t' if key in ('R1', 'R2') else 'u',
                objective='loss' if loss else 'event',
                minimum=(dict(rows=90, days=90, positive=22, negative=22) if seat else
                         dict(rows=800, days=30, positive=35, negative=35)),
                tail=.18 if seat else .12 if key == 'R1' else .25, score_floor=0.,
                check_days=90 if seat else 45, check_alerts=30 if seat else 75,
                min_alert_days=25 if seat else 18, stop_days=180 if seat else 95,
                precision_floor=.80 if seat else .65, wilson_floor=.60 if seat else .50 if loss else 0.,
                gain_floor=.025, cooldown=25 if seat else 350)


SPECS = {k: recipe(k) for k in TITLES}


def tasks(board, rank):
    yield from CUT_ORDER
    if (board['model_version'] == MX04S_ID and board.get('model_sha256') == MX04S_SHA256
            and rank <= 3):
        yield f'X3-{rank}'


CUT_ORDER = ('R1', 'R2', 'R3', 'R4', 'R5')


def vector(feature, n):
    """The only path from a D snapshot to the model. No fitted rank, return or T evidence."""
    from math import log1p
    f, c = feature['inputs'], feature['context']
    vals = [f.get(k) for k in FEATURES[:-2]]
    lo, hi, ref = (c.get(k) for k in ('low', 'high', 'pre_close'))
    if any(type(z) not in (int, float) or not isfinite(z) for z in [*vals, lo, hi, ref]):
        return None
    if not (hi >= lo > 0 and ref > 0 and f['first'] <= f['last'] and
            min(f[k] for k in ('opens', 'turnover', 'seal_ratio', 'amount_ratio5')) >= 0):
        return None
    return [*vals, (hi-lo)/ref, log1p(n)]


def describe(x):
    if x is None:
        return ['D 日特征不全'], {k: None for k in SPECS}
    f = dict(zip(FEATURES, x))
    tags = [f"开板 {f['opens']:.0f} 次", f"换手 {f['turnover']:.1%}", f"振幅 {f['range']:.1%}"]
    if f['last'] >= 270:
        tags.append('14 时后封板')
    if f['amount_ratio5'] >= 2:
        tags.append(f"成交额 {f['amount_ratio5']:.1f} 倍")
    # Fixed comparisons, never presented as calibrated probabilities.
    weak = sum([f['opens'] >= 2, f['turnover'] >= .20, f['last'] >= 270,
                f['range'] >= .12, f['amount_ratio5'] >= 2])
    base = {k: weak >= 2 for k in SPECS}
    base['R1'] = f['d_gap'] >= .095 and f['opens'] == 0
    base['R2'] = f['range'] >= .12 or f['turnover'] >= .20
    base['R4'] = f['opens'] >= 2 and f['last'] >= 270
    base['R5'] = weak >= 3
    return tags, base


def label(key, outcome):
    """Return (event, earliest observed session, after-cost fen). No-fill is not a loss trial."""
    if key == 'R1':
        if outcome['filled'] is not None:
            return int(not outcome['filled']), outcome['entry_known'], None
    elif outcome['filled'] is True:
        if key in CUTS:
            value = outcome[{'R2': 'intraday', 'R4': 'overnight', 'R5': 'net_return'}[key]]
            if value is not None:
                return int(value <= CUTS[key] + 1e-12), outcome[
                    {'R2': 'close_known', 'R4': 'overnight_known', 'R5': 'exit_known'}[key]], None
        elif outcome['net_fen'] is not None:
            return int(outcome['net_fen'] < 0), outcome['net_known'], outcome['net_fen']
    return None, None, None
