"""Point-in-time DC30 research records. Never trains, scores, or changes the live book."""
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from . import quant_features as quant
from . import model as m
from . import source as s

FEATURE_SCHEMA='dc30.forward.features.v1'
LABEL_SCHEMA='dc30.forward.labels.v1'
INDEX_SCHEMA='dc30.forward.index.v1'


def digest(obj):
    b=json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return hashlib.sha256(b).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def immutable(path, obj, save):
    if path.exists():
        if read(path)!=obj:raise ValueError('immutable training artifact differs: '+str(path))
    else:save(path,obj)


def recent_pools(out, d, t):
    """Read only membership of the five immediately preceding D pools, never labels."""
    paths = sorted(p for p in (Path(out)/'days').glob('????????.json') if p.stem < d)[-5:]
    s.require(len(paths)==5, 'MX04-S 缺前五个交易日名册')
    codes = set()
    trail = []
    for path in reversed(paths):
        prior = read(path)
        rows = prior['rows']
        roster = sorted(r['code'] for r in rows)
        s.require(prior['D']==path.stem and prior.get('upstream_repository')==s.REPO
                  and prior['status'] in ('READY','EMPTY','BACKTEST')
                  and (prior.get('T'),prior.get('U'))==(d,t)
                  and len(set(roster))==len(roster)==prior.get('pool_size')
                  and (prior['status']=='BACKTEST' or bool(rows)==(prior['status']=='READY')),
                  'MX04-S 历史首板池不完整或交易日不连续 '+path.stem)
        codes.update(roster)
        trail.append(dict(D=path.stem, size=len(roster), roster_sha256=digest(roster)))
        t,d=d,path.stem
    return codes, list(reversed(trail))


def freeze(day, candidates, context, model, captured_at, origin, out, save):
    """Preserve the exact pre-imputation vector and original decision, for the whole roster."""
    if not day['forward'] or day['status'] not in ('READY','EMPTY'):raise ValueError('not a forward freeze')
    check_time=dt.datetime.fromisoformat(captured_at)
    frozen=dt.datetime.fromisoformat(day['frozen_at'])
    if check_time.utcoffset() is None or frozen.utcoffset() is None or check_time<frozen:raise ValueError('invalid capture date')
    if origin not in ('at_freeze','pinned_reconstruction') or (origin=='at_freeze' and captured_at!=day['frozen_at']):
        raise ValueError('invalid feature origin')
    by_code={r['ts_code']:r for r in candidates}
    if (len(candidates)!=len(by_code) or len(day['rows'])!=len(by_code)
        or set(by_code)!={r['code'] for r in day['rows']}):raise ValueError('feature universe mismatch')
    rows=[]
    for r in sorted(day['rows'],key=lambda r:r['code']):
        c=by_code[r['code']]
        if c['date']!=day['D']:raise ValueError('feature day mismatch')
        rows.append(dict(code=r['code'],inputs={k:c['f'][k] for k in m.FEATURES},context=c['context'],
                         prediction={k:v for k,v in r.items() if k not in ('code','name')},name=r['name']))
    obj=dict(schema=FEATURE_SCHEMA,D=day['D'],T=day['T'],U=day['U'],origin=origin,recorded_at=captured_at,
             frozen_at=day['frozen_at'],model_version=day['model_version'],model_sha256=model['_artifact_sha256'],
             rank4_sha256=m.R4_SHA256 if day['D']>=m.R4_START else None,
             upstream_repository=s.REPO,upstream_sha=day['upstream_sha'],archive_sha=day['archive_sha'],
             frozen_list_sha256=digest(day),pool_sha256=day['source_pool_digest'],context=context,rows=rows)
    if day['model_version'] == m.MX04S_ID:
        obj.update(base_model_sha256=model['_artifact_sha256'], model_sha256=m.MX04S_SHA256,
                   sd01_sha256=m.SD01_SHA256, original057_sha256=m.ORIGINAL_057_SHA256,
                   mx04s_history=day['mx04s_history'])
    elif day['model_version'] == m.SD01_ID:
        obj.update(base_model_sha256=model['_artifact_sha256'], model_sha256=m.SD01_SHA256,
                   original057_sha256=m.ORIGINAL_057_SHA256)
    elif day['model_version'] == m.ORIGINAL_057_ID:
        obj.update(base_model_sha256=model['_artifact_sha256'], model_sha256=m.ORIGINAL_057_SHA256)
    immutable(Path(out)/'forward-training/features'/(day['D']+'.json'),obj,save)


def label_rows(day, observation, exits, closes, as_of):
    d,t,u=day['D'],day['T'],day['U']
    aligned=(exits['T'],exits['U'])==(t,u)
    calendar_pending=all(e['status']=='CALENDAR_PENDING' and e['net_return'] is None for e in exits['rows'])
    if not (observation['D']==exits['D']==closes['D']==d and observation['T']==closes['T']==t
            and (aligned or calendar_pending) and exits['as_of']<=as_of and closes['as_of']<=as_of):
        raise ValueError('evidence cohort/date mismatch')
    def keyed(rows):
        vals={r['code']:r for r in rows}
        if len(vals)!=len(rows):raise ValueError('duplicate label code')
        return vals
    promo=keyed(observation['observations']);ex=keyed(exits['rows']);tc=closes['changes']
    if not set(promo)==set(ex)==set(tc)=={r['code'] for r in day['rows']}:raise ValueError('incomplete label universe')
    rows=[]
    for code in sorted(ex):
        e=ex[code];status=e['status'];promoted=promo[code]['promoted']
        if (promoted is not None and type(promoted) is not bool) or (t>as_of and (promoted is not None or tc[code] is not None)):
            raise ValueError('invalid T label')
        if status not in ('SETTLED','NO_FILL','PENDING','ENTRY_UNKNOWN','EXIT_UNKNOWN','CALENDAR_PENDING','DEFERRED'):
            raise ValueError('unknown exit state')
        if status=='SETTLED' and (type(e['net_return']) not in (float,int) or not math.isfinite(e['net_return']) or u>as_of or e.get('sell_date')!=u or not e.get('buy_price') or not e.get('sell_price') or e['net_return'] is None):
            raise ValueError('invalid settled label')
        if status!='SETTLED' and e['net_return'] is not None:raise ValueError('unverified return')
        if t>as_of and (e.get('buy_price') is not None or status=='NO_FILL'):raise ValueError('early entry evidence')
        rows.append(dict(**e,promoted=promoted,t_close_change=tc[code],
                         seat_net_return=0.0 if status=='NO_FILL' else e['net_return']))
    return rows


def refresh(days, verification, out, as_of, observed_at, save, *, source=None, evidence=None, market_archive_sha=None):
    out=Path(out);root=out/'forward-training';idx=root/'index.json'
    previous={i['D']:i for i in read(idx)['days']} if idx.exists() else {}
    stamp=dt.datetime.fromisoformat(observed_at)
    if stamp.utcoffset() is None or stamp.astimezone(s.BJ).strftime('%Y%m%d')<as_of:
        raise ValueError('observation time precedes outcome cutoff')
    obs={d['D']:d for d in verification['daily']};entries=[]
    if set(previous)-{d['D'] for d in days if d['forward']}:raise ValueError('would drop an archived cohort')
    if verification['as_of']!=as_of:raise ValueError('promotion evidence cutoff mismatch')
    for day in sorted(days,key=lambda d:d['D']):
        if not day['forward'] or day['status'] not in ('READY','EMPTY'):continue
        d=day['D']; fp=root/'features'/(d+'.json')
        ft=read(fp) if fp.exists() else None
        if ft and (ft['schema']!=FEATURE_SCHEMA or ft['D']!=d or ft['frozen_list_sha256']!=digest(day)):
            raise ValueError('feature archive does not match frozen list')
        ex=read(out/'exits'/(d+'.json'));tc=read(out/'t-close'/(d+'.json'))
        pr=obs.get(d,{'D':d,'T':day['T'],'observations':[]}) # EMPTY days have no promotion observations.
        rows=label_rows(day,pr,ex,tc,as_of)
        revisions=list(previous.get(d,{}).get('revisions',[]))
        t=day['T']
        auction_blob=source.index.get(s.rawkey(t,'stk_auction')) if source and t<=as_of else None
        auction={}
        if auction_blob:
            prior=read(root/revisions[-1]['path']) if revisions else {}
            if prior.get('t_auction_blob')==auction_blob:
                auction={r['code']:r.get('t_auction') for r in prior['rows']}
            else:
                for code,r in s.optional_rows(source,t,'stk_auction',{row['code'] for row in rows}).items():
                    vals={k:s.p.pos(r.get(k)) for k in ('price','vol','amount')}
                    if all(v is not None for v in vals.values()):auction[code]=vals
        for r in rows:
            r['t_auction']=auction.get(r['code'])
            if evidence is not None:
                # References to the as-observed minute/daily source objects, never a fill claim.
                r['market_evidence']={stage:evidence(session,r['code'],True)
                    for stage,session in [('T',day['T']),('U',day['U'])] if session and session<=as_of}
        content=digest(rows)
        if revisions and (revisions[-1]['as_of']>as_of or dt.datetime.fromisoformat(revisions[-1]['observed_at'])>stamp):
            raise ValueError('cannot backdate a label revision')
        if not revisions or revisions[-1]['rows_sha256']!=content:
            item=dict(schema=LABEL_SCHEMA,D=d,T=day['T'],U=day['U'],as_of=as_of,observed_at=observed_at,
                      upstream_repository=s.REPO,exit_upstream_sha=ex['upstream_sha'],exit_archive_sha=ex['archive_sha'],
                      t_auction_blob=auction_blob,t_close_blob=tc['source_blob'],promotion_upstream_sha=verification.get('upstream_sha'),
                      market_main_sha=source.head if evidence is not None and source else None,
                      market_archive_sha=market_archive_sha if evidence is not None else None,
                      exit_fingerprint=ex['input_fingerprint'],exit_clock=ex['exit_clock'],round_trip_cost=ex['round_trip_cost'],
                      rows_sha256=content,rows=rows)
            path='labels/'+d+'-'+digest(item)[:20]+'.json'
            immutable(root/path,item,save)
            revisions.append(dict(path=path,as_of=as_of,observed_at=observed_at,rows_sha256=content))
        prev=previous.get(d,{})
        feature_hash=digest(ft) if ft else None
        if prev.get('feature_sha256') and feature_hash!=prev['feature_sha256']:
            raise ValueError('frozen feature content changed')
        coverage=prev.get('quant_coverage') if prev.get('feature_path') and prev.get('quant_contract')==quant.VERSION else None
        if coverage is None and ft:coverage=quant.coverage(ft)
        entries.append(dict(D=d,n=len(rows),feature_sha256=feature_hash,quant_contract=quant.VERSION,quant_coverage=coverage,
            quant_native=bool(ft and ft['context'].get('quant_contract')==quant.VERSION),
            origin=ft['origin'] if ft else 'missing',
            feature_path='features/'+d+'.json' if ft else None,feature_rows=len(ft['rows']) if ft else 0,
            input_known={k:sum(r['inputs'][k] is not None for r in ft['rows']) for k in m.FEATURES} if ft else {},
            auction_observed=sum(r['t_auction'] is not None for r in rows),
            promoted_known=sum(r['promoted'] is not None for r in rows),
            settled=sum(r['status']=='SETTLED' for r in rows),no_fill=sum(r['status']=='NO_FILL' for r in rows),
            unknown_profit=sum(r['seat_net_return'] is None for r in rows), revisions=revisions))
    save(idx,dict(schema=INDEX_SCHEMA,as_of=as_of,days=entries))


def reconstruct(day, source, archive, out, recorded_at, save):
    """Explicit import only from the two original Git revisions; never upgrade its origin."""
    if (source.head,archive.head)!=(day['upstream_sha'],day['archive_sha']):
        raise ValueError('requires original upstream revisions')
    path=Path(out)/'forward-training/features'/(day['D']+'.json')
    pins=read(Path(out)/'feature-vintages.json')
    ctx={};d=day['D'];model=m.load_model()
    candidates,_=s.candidates(source,archive,d,{k:v for k,v in pins.items() if k<d},research=ctx,
                              extensions=day['model_version'] in (m.SD01_ID,m.MX04S_ID))
    sd01_inputs = {}
    codes = None
    if day['model_version'] == m.MX04S_ID and candidates:
        codes, history = recent_pools(out, d, day['T'])
        if history != day['mx04s_history']:
            raise ValueError('MX04-S history does not reproduce the frozen pools')
    if day['model_version'] in (m.SD01_ID,m.MX04S_ID) and candidates:
        from . import sd01_features
        sd01_inputs = sd01_features.build(source, archive, d, candidates)
        m.archive_sd01_inputs(candidates, sd01_inputs)
    if (hashlib.sha256(archive.read(f'{s.PREFIX}/pools/{d}.json')).hexdigest()!=day['source_pool_digest']
        or day['model_version']!=m.version_for_day(model,d) or m.score(model,candidates,d,sd01_inputs=sd01_inputs,recent_codes=codes)!=day['rows']):
        raise ValueError('reconstruction does not reproduce the entire frozen ranking')
    stamp=read(path)['recorded_at'] if path.exists() else recorded_at
    freeze(day,candidates,ctx,model,stamp,'pinned_reconstruction',out,save)


def samples_asof(out, cutoff, *, include_reconstructed=False):
    """Read only records actually collected by this timezone-aware time; no model fitting."""
    if cutoff.utcoffset() is None:raise ValueError('training cutoff requires timezone')
    root=Path(out)/'forward-training'
    for d in read(root/'index.json')['days']:
        if d['origin']!='at_freeze' and not (include_reconstructed and d['origin']=='pinned_reconstruction'):continue
        feature=read(root/d['feature_path'])
        if (dt.datetime.fromisoformat(feature['recorded_at'])>cutoff
            or dt.datetime.fromisoformat(feature['frozen_at'])>cutoff):continue
        available=[r for r in d['revisions'] if dt.datetime.fromisoformat(r['observed_at'])<=cutoff]
        if not available:continue
        rev=available[-1];lab=read(root/rev['path'])
        if (lab['D']!=feature['D'] or lab['observed_at']!=rev['observed_at']
            or digest(lab['rows'])!=rev['rows_sha256']):raise ValueError('invalid label version')
        labels={r['code']:r for r in lab['rows']}
        for r in feature['rows']:
            y=labels[r['code']]
            yield dict(D=d['D'],code=r['code'],origin=feature['origin'],inputs=r['inputs'],context=r['context'],
                       market=feature['context'].get('market_main_board'),prediction=r['prediction'],
                       promoted=y['promoted'],seat_net_return=y['seat_net_return'],outcome_status=y['status'])
