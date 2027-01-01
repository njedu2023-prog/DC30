"""DC30 research learner adapted from the portable risk kit. No market or order I/O."""
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
import hashlib
import json
import math
import re


def require(condition, description):
    if not condition:
        raise ValueError(description)


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf8') + b'\n'


def digest(obj):
    return hashlib.sha256(encode(obj)).hexdigest()


@lru_cache(maxsize=4096)
def date(s):
    require(isinstance(s, str) and re.fullmatch('[0-9]{8}', s), 'invalid day')
    datetime.strptime(s, '%Y%m%d')
    return s


def vector(x, n):
    return (isinstance(x, (list, tuple)) and len(x) == n and
            all(type(v) in (int, float) and math.isfinite(v) for v in x))


def validate(rows, spec, asof):
    date(asof)
    require(spec['objective'] in ('loss', 'event') and spec['maturity'] in ('t', 'u') and
            (spec['objective'] != 'loss' or spec['maturity'] == 'u'), 'invalid maturity')
    names = spec['features']
    require(names and len(set(names)) == len(names), 'invalid feature order')
    require(0 < spec['tail'] < 1 and 0 <= spec['score_floor'] <= 1, 'invalid threshold')
    require(0 < spec['check_days'] <= spec['stop_days'] and spec['check_alerts'] >= 1
            and 0 <= spec.get('wilson_floor', 0) <= 1
            and 0 <= spec.get('min_alert_days', 0) <= spec['stop_days'], 'invalid research gate')
    keys = set()
    sessions = {}
    for q in rows:
        key = date(q['d']), q['code']
        require(key not in keys and isinstance(key[1], str) and key[1], 'duplicate or missing name')
        keys.add(key)
        require(q['d'] <= asof and q['d'] < date(q['t']) < date(q['u']), 'invalid session order')
        dates = q['t'], q['u']
        require(sessions.setdefault(q['d'], dates) == dates, 'conflicting sessions for D')
        require(isinstance(q['receipt'], str) and re.fullmatch('[0-9a-f]{64}', q['receipt']), 'receipt')
        require(q['base'] is None or type(q['base']) is bool, 'baseline type')
        if q['x'] is not None:
            require(vector(q['x'], len(names)), 'bad D input')
        if q['y'] is None:
            require(q['known'] is None and q['net_fen'] is None, 'partial label')
        else:
            require(type(q['y']) is int and q['y'] in (0, 1), 'binary target')
            require(q[spec['maturity']] <= date(q['known']) <= asof, 'invalid outcome time')
            if spec['objective']=='loss':
                require(type(q['net_fen']) is int and q['y']==int(q['net_fen'] < 0), 'net loss target')


def counts(rows):
    n = len(rows)
    hits = sum(r['y'] for r in rows)
    return dict(ready=n, positive=hits, negative=n-hits, days=len({r['d'] for r in rows}))


def sufficient(c, spec):
    m = spec['minimum']
    return c['ready'] >= m['rows'] and all(c[k] >= max(1, m[k]) for k in ('days','positive','negative'))


def normalize(values, mean, scale):
    return [max(-4., min(4., (a-b)/s)) for a,b,s in zip(values, mean, scale)]


def score(weights, x):
    z = weights[0]+sum(w*v for w,v in zip(weights[1:], x))
    return 1/(1+math.exp(-max(-35., min(35., z))))


def fit(system, task, spec, train, d):
    """One fixed regularized logistic classifier. No threshold search on the validation set."""
    validate(train, spec, d)
    require(all(r['x'] is not None and r['known'] and r['known'] < d for r in train)
            and sufficient(counts(train), spec), 'immature training set')
    n = len(train)
    cols = list(zip(*(r['x'] for r in train)))
    mean = [sum(x)/n for x in cols]
    scale = [max(1e-8, math.sqrt(sum((v-u)**2 for v in x)/n)) for u,x in zip(mean,cols)]
    x = [normalize(r['x'],mean,scale) for r in train]
    pos = sum(r['y'] for r in train)
    weights = [math.log(pos/(n-pos))]+[0.]*len(mean)
    for _ in range(180):
        err = [score(weights, v)-r['y'] for v,r in zip(x,train)]
        gradient = [sum(err)/n]+[sum(e*v for e,v in zip(err,col))/n + 0.05*w
                                for col,w in zip(zip(*x),weights[1:])]
        weights = [w-0.35*g for w,g in zip(weights,gradient)]
    # A fixed upper-tail share per endpoint. The score is not a calibrated probability.
    levels = sorted(score(weights,v) for v in x)
    # Select the last included score, not the first excluded one when n*tail is integral.
    cut = max(spec['score_floor'], levels[-math.ceil(n*spec['tail'])])
    require(all(math.isfinite(v) for v in weights+mean+scale+[cut]), 'invalid fit')
    return dict(schema=1,system=system,task=task,recipe=digest(spec),trained_on=d,
                last_label=max(r['known'] for r in train),sample=digest(train),counts=counts(train),
                features=list(spec['features']),mean=mean,scale=scale,weights=weights,threshold=cut)


def verify_model(model, system, task, spec, d):
    require(model.get('schema') == 1 and model.get('system') == system
            and model.get('task') == task and model.get('recipe') == digest(spec)
            and date(model.get('last_label')) < date(model.get('trained_on')) <= date(d),
            'foreign or future model')
    n = len(spec['features'])
    c = model.get('counts', {})
    require(model.get('features') == list(spec['features'])
            and all(type(c.get(k)) is int for k in ('ready', 'positive', 'negative', 'days'))
            and c['ready'] == c['positive'] + c['negative'] >= c['days'] and sufficient(c, spec)
            and vector(model.get('weights'), n+1) and vector(model.get('mean'), n)
            and vector(model.get('scale'), n) and min(model['scale']) > 0
            and vector([model.get('threshold')], 1)
            and spec['score_floor'] <= model['threshold'] <= 1
            and isinstance(model.get('sample'), str)
            and re.fullmatch('[0-9a-f]{64}', model['sample']), 'malformed model')


def predict(model, system, task, spec, d, x):
    verify_model(model, system, task, spec, d)
    require(vector(x, len(spec['features'])), 'bad D input')
    value = score(model['weights'],normalize(x,model['mean'],model['scale']))
    return dict(score=value,alert=value>=model['threshold'])


def wilson(hits, n):
    """Two-sided, 95% binomial interval. Same-day alerts can still be correlated."""
    if not n:
        return None, None
    z = 1.959963984540054
    p = hits / n
    center = p + z*z/(2*n)
    radius = z * math.sqrt((p*(1-p) + z*z/(4*n))/n)
    denominator = 1 + z*z/n
    return max(0., (center-radius)/denominator), min(1., (center+radius)/denominator)


def evaluate(samples, spec):
    """Paired, out-of-time alerts. Keep denominators even if nobody was flagged."""
    n = len(samples)
    positives = sum(r['y'] for r in samples)
    alerts = sum(r['alert'] for r in samples)
    hits = sum(r['y'] for r in samples if r['alert'])
    days = len({r['d'] for r in samples})
    alert_days = len({r['d'] for r in samples if r['alert']})
    base_hits = sum(r['y'] for r in samples if r['base'])
    base_n = sum(r['base'] for r in samples)
    low, high = wilson(hits, alerts)
    report = dict(
        days=days, rows=n, positive=positives, negative=n-positives,
        alerts=alerts, hits=hits, alert_days=alert_days, missed=positives-hits,
        false_alarms=alerts-hits, prevalence=positives/n if n else None,
        precision=hits/alerts if alerts else None, precision_low=low, precision_high=high,
        recall=hits/positives if positives else None, base_hits=base_hits, base_alerts=base_n,
        base_precision=base_hits/base_n if base_n else None,
        base_recall=base_hits/positives if positives else None,
        minimum_days=spec['check_days'], minimum_alerts=spec['check_alerts'],
        minimum_alert_days=spec.get('min_alert_days', 0), wilson_floor=spec.get('wilson_floor', 0),
        passed=False, without_top_month=None, without_top_stock=None, without_top_day=None)
    if spec['objective'] == 'loss':
        # No replacement trades. Gains are integer fen after fees, including false alarms.
        gains = [-r['net_fen']*(r['alert']-r['base']) for r in samples]
        skip = -sum(r['net_fen'] for r in samples if r['alert'])
        report.update(delta_fen=sum(gains) if n else None, skip_fen=skip if n else None)
        quality = (alerts and hits/alerts >= spec['precision_floor'] and skip > 0
                   and sum(gains) > 0 and (not base_n or hits/alerts >= base_hits/base_n))
    else:
        # Preserve full-sample class weights for additive contribution diagnostics.
        report['balanced_gain'] = None
        if not 0 < positives < n:
            return report
        gains = [(r['alert']-r['base'])*(.5/positives if r['y'] else -.5/(n-positives))
                 for r in samples]
        report['balanced_gain'] = sum(gains)
        quality = report['balanced_gain'] >= spec['gain_floor']
    if not n:
        return report
    robust = True
    for key, column in [('month', 'd'), ('stock', 'code'), ('day', 'd')]:
        totals = Counter()
        for row, gain in zip(samples, gains):
            group = row[column][:6] if key == 'month' else row[column]
            totals[group] += gain
        remainder = sum(gains) - max(totals.values())
        report['without_top_'+key] = remainder
        robust &= len(totals) > 1 and remainder > 1e-8
    report['passed'] = (0 < positives < n and alerts > 0 and days >= spec['check_days']
                        and alerts >= spec['check_alerts'] and alert_days >= report['minimum_alert_days']
                        and low >= report['wilson_floor'] and hits/alerts > positives/n
                        and hits >= base_hits and quality and robust)
    return report


def verify_history(system, task, spec, history, observations, models, previous):
    """Check even retired calls and unscored rows. Today's labels may still be missing."""
    rosters = Counter(d for d, _ in observations)
    events = defaultdict(list)
    for event in (previous or {}).get('events', []):
        events[event['d']].append(event)
    active = candidate = activated = None
    for day in sorted(history, key=lambda h: h['d']):
        d = date(day['d'])
        # A promotion changes which alert a subsequent challenger must outperform.
        for event in events.pop(d, []):
            key, kind = event['model'], event['action']
            if kind == 'train':
                require(not candidate and key in models and digest(models[key]) == key,
                        'missing or modified model')
                verify_model(models[key], system, task, spec, d)
                require(models[key]['trained_on'] == d, 'misdated model')
                candidate = key
            elif kind == 'rollback':
                require(active and key == active, 'unexpected rollback')
                active = activated = None
            else:
                require(candidate and key == candidate and kind in ('promote', 'reject', 'retire'),
                        'unexpected challenger event')
                if kind == 'promote':
                    require(event['validation']['passed'], 'unverified upgrade')
                    active, activated = candidate, d
                candidate = None
        require(task in day['tasks'], 'missing task in history')
        items = day['tasks'][task]
        require(len(items) == rosters[d] == len({p['code'] for p in items}), 'changed frozen roster')
        for item in items:
            actual = observations.get((d, item['code']))
            require(actual and item['proof'] == digest(inputs(actual))
                    and item['baseline'] is actual['base'], 'changed frozen predictor')
            keys = [k for k in (active, candidate) if k and actual['x'] is not None]
            require(set(item['scores']) == set(keys), 'unexpected model on frozen date')
            against = bool(actual['base'])
            research = actual['base']
            for key in keys:
                call = item['scores'][key]
                m = models[key]
                value = score(m['weights'], normalize(actual['x'], m['mean'], m['scale']))
                require(call['against'] is against and vector([call['score']], 1)
                        and math.isclose(call['score'], value, rel_tol=0, abs_tol=1e-12)
                        and call['alert'] is (call['score'] >= m['threshold']), 'invalid frozen call')
                against = call['alert']
                if key == active:
                    research = against
            require(item['research_alert'] is research, 'changed research alert')
    require(not events and (not previous or (active, candidate, activated) ==
            (previous['active'], previous['challenger'], previous.get('activated'))), 'registry drift')


def paired(history, task, model_id, observations, before, since=''):
    rows = []
    for day in history:
        if not since <= day['d'] < before:
            continue
        for item in day['tasks'].get(task,[]):
            call = item.get('scores',{}).get(model_id)
            if call is None:
                continue
            actual = observations.get((day['d'],item['code']))
            require(actual and item['proof']==digest(inputs(actual)), 'changed frozen predictor')
            if actual['y'] is None or actual['known'] >= before:
                continue
            rows.append(dict(d=day['d'],code=item['code'],y=actual['y'],alert=call['alert'],
                             base=call['against'],net_fen=actual['net_fen']))
    return rows


def inputs(row):
    return {k:row[k] for k in ('d','code','t','u','receipt','x','base')}


def run_task(system, task, spec, rows, d, previous, history, models, advance):
    """Advance only on a new D-night seal. A repeat may refresh labels, never predictions."""
    date(d)
    require(all(h['system']==system and h['d']<=d for h in history),'wrong forecast series')
    require(len(history)==len({h['d'] for h in history}) and
            (not advance or all(h['d']<d for h in history)), 'duplicate seal')
    identity=dict(system=system,task=task,recipe=digest(spec))
    require(not previous or all(previous.get(k)==v for k,v in identity.items()),'incompatible registry')
    validate(rows,spec,d)
    obs = {(r['d'],r['code']):r for r in rows}
    verify_history(system, task, spec, history, obs, models, previous)
    mature = sorted((r for r in rows if r['x'] is not None and r['y'] is not None),
                    key=lambda r:(r['d'],r['code']))
    train = [r for r in mature if r['known']<d]
    eligible = counts(train)
    ready = counts(mature)
    state = dict(previous or dict(**identity,active=None,challenger=None,events=[],next_after=0))
    state['events'] = list(state['events'])
    def event(kind, model, stats):
        state['events'].append(dict(d=d,action=kind,model=model,validation=stats))
    active, candidate = state['active'], state['challenger']
    if active:
        require(models[active]['trained_on'] < state['activated'], 'premature activation')
    def check(key,since=''):
        return evaluate(paired(history,task,key,obs,d,since) if key else [],spec)
    evidence = check(candidate)
    live = check(active,state.get('activated',''))
    if advance:
        # A degraded research model falls back to the comparison policy. Never edit past calls.
        checked = (live['days']>=spec['check_days'] and live['alerts']>=spec['check_alerts']
                   and live['alert_days']>=spec.get('min_alert_days', 0)
                   or live['days']>=spec['stop_days'])
        if active and checked and not live['passed']:
            event('rollback',active,live)
            if candidate:
                event('retire',candidate,evidence)
            active=candidate=None
            state.pop('activated', None)
            state['next_after']=len(train)+spec['cooldown']
        elif candidate and evidence['days']>=spec['check_days']:
            if evidence['passed']:
                event('promote',candidate,evidence)
                active,candidate=candidate,None
                state['activated']=d
                state['next_after']=len(train)+spec['cooldown']
            elif evidence['days']>=spec['stop_days']:
                event('reject',candidate,evidence)
                candidate=None
                state['next_after']=len(train)+spec['cooldown']
        if (not candidate and (not active or live['passed']) and len(train)>=state['next_after'] and sufficient(eligible,spec)
                and any(r['d']==d and r['x'] is not None for r in rows)):
            model=fit(system,task,spec,train,d)
            candidate=digest(model)
            models[candidate]=model
            event('train',candidate,{})
            evidence=check(candidate)
    state.update(active=active,challenger=candidate)
    calls=[]
    if advance:
        for q in sorted((q for q in rows if q['d']==d),key=lambda r:r['code']):
            scores={}
            base=bool(q['base'])
            if q['x'] is not None:
                for key in (active,candidate):
                    if key:
                        scores[key]=dict(**predict(models[key],system,task,spec,d,q['x']),against=base)
                        base=scores[key]['alert']
            calls.append(dict(code=q['code'],proof=digest(inputs(q)),scores=scores,
                              baseline=q['base'],research_alert=(scores[active]['alert'] if active in scores else q['base'])))
    stage='challenger' if candidate else 'active' if active else 'paused' if state['events'] else 'collecting'
    reasons=dict(collecting='积累已核标签，达到门槛后用下一信号日前的数据试训。',challenger='候选已锁定，使用后续独立模拟记录验证。',
                 active='已通过研究准入，继续监测。原榜规则不变。',paused='候选未通过或已回退，等待新样本。')
    # Reset live monitoring on promotion. Never reuse the qualifying candidate interval.
    if not previous or active != previous['active']:
        live = check(active, state.get('activated', ''))
    if not candidate:
        evidence = check(None)
    review = evidence if candidate else live
    summary=dict(**ready,rows=len(rows),minimum=spec['minimum'],stage=stage,active=active,challenger=candidate,
                 eligible=eligible,active_validation=live,challenger_validation=evidence,
                 validation=review,reason=reasons[stage],pending=sum(r['y'] is None for r in rows),
                 missing=sum(r['x'] is None for r in rows),last_event=state['events'][-1] if state['events'] else None)
    return state,summary,calls

