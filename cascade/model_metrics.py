"""Small per-version summaries from verified results joined to frozen nominations."""
from collections import Counter


class ModelMetrics:
    def __init__(self, promotion):
        self.observed = {d['D']: (d['T'], {v['code']: v['promoted'] for v in d['observations']})
                         for d in promotion['daily']}
        self.versions = {}

    def add(self, d):
        if not d['rows'] or d['status'] not in ('READY', 'BACKTEST'):
            return
        forward = d['status'] == 'READY' and d['forward'] is True
        scope = 'forward' if forward else 'replay'
        key = (d['model_version'], scope)
        dates, n = self.versions.setdefault(key, ([], Counter()))
        dates.append(d['D'])
        t, obs = self.observed.get(d['D'], (None, {})) if forward else (None, {})
        full, top = [], []
        for r in d['rows']:
            head = r['profit_rank'] <= 10
            n['pool'] += 1
            n['top'] += int(head)
            v = obs.get(r['code']) if t and t == d['T'] else None
            if isinstance(v, bool):
                n['promo_known'] += 1
                n['promo_hits'] += int(v)
                n['brier_total'] += (r['promotion_probability'] - int(v)) ** 2
                if r['promotion_rank'] <= 10:
                    n['promo10_known'] += 1
                    n['promo10_hits'] += int(v)
            state = r['status']
            if state not in ('SETTLED', 'NO_FILL'):
                continue
            gain = r['net_return'] if state == 'SETTLED' else 0.0
            full.append(gain)
            if head:
                top.append(gain)
                n['top_sum'] += gain
                n['settled'] += int(state == 'SETTLED')
                n['cash'] += int(state == 'NO_FILL')
                n['wins'] += int(gain > 0)
        if top and len(full) == len(d['rows']):
            n['paired_days'] += 1
            n['spread_sum'] += sum(top)/len(top) - sum(full)/len(full)

    def rows(self):
        def ratio(a, b):
            return a/b if b else None
        out = []
        for (version, scope), (dates, n) in sorted(self.versions.items(), key=lambda e:min(e[1][0])):
            known = n['settled'] + n['cash']
            out.append(dict(version=version, scope=scope, first=min(dates), last=max(dates), days=len(dates),
                            pool=n['pool'], top=n['top'], known=known, settled=n['settled'], cash=n['cash'],
                            wins=n['wins'], mean=ratio(n['top_sum'], known), win_rate=ratio(n['wins'], n['settled']),
                            paired_days=n['paired_days'], spread=ratio(n['spread_sum'], n['paired_days']),
                            promo_known=n['promo_known'], promo_hits=n['promo_hits'],
                            promo10_known=n['promo10_known'], promo10_hits=n['promo10_hits'],
                            brier=ratio(n['brier_total'], n['promo_known'])))
        return out
