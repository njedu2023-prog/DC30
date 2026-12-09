"""Export date-grouped DC30 research examples as known at an explicit cutoff. Never fits a model."""
import argparse
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

from . import forward_training as ft, quant_features as q
from .source import BJ, REPO


def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def stamp(s):
    d=dt.datetime.fromisoformat(s)
    if d.utcoffset() is None:raise ValueError('timezone required')
    return d


def build(data, cutoff, *, start='20261207', end=None, evaluation_start=None, reconstructed=False, exit_study=False):
    if cutoff.utcoffset() is None:raise ValueError('timezone required')
    data=Path(data);root=data/'forward-training';last=cutoff.astimezone(BJ).strftime('%Y%m%d')
    end=end or last
    for s in (start,end,evaluation_start):
        if s is not None:dt.datetime.strptime(s,'%Y%m%d')
    if not '20261207'<=start<=end<=last:raise ValueError('invalid D window')
    if evaluation_start and (last>=evaluation_start or end>=evaluation_start):
        raise ValueError('training observations must precede evaluation dates')
    index=ft.read(root/'index.json');records=[];lineage=[];skipped={};seen=set()
    study={}
    if exit_study:
        si=ft.read(data/'exit-study/index.json')
        if si['schema']!='dc30.profit-exit-study.v1':raise ValueError('exit study contract mismatch')
        study={r['D']:r for r in si['days']}
    for d in sorted(index['days'],key=lambda e:e['D']):
        day=d['D']
        if day in seen:raise ValueError('duplicate signal date')
        seen.add(day)
        if not start<=day<=end:continue
        if not d['feature_path'] or d['origin'] not in (('at_freeze','pinned_reconstruction') if reconstructed else ('at_freeze',)):
            skipped[day]='no_eligible_feature_vintage';continue
        if d['feature_path']!='features/'+day+'.json':raise ValueError('unexpected feature path')
        f=ft.read(root/d['feature_path']);official=ft.read(data/'days'/(day+'.json'))
        if (d.get('feature_sha256') is not None and d['feature_sha256']!=ft.digest(f)):
            raise ValueError('feature integrity mismatch')
        if (f['schema']!=ft.FEATURE_SCHEMA or f['D']!=day or f['origin']!=d['origin'] or
            f['upstream_repository']!=REPO or f['frozen_list_sha256']!=ft.digest(official)
            or not official['forward'] or f['model_version']!=official['model_version']
            or f['upstream_sha']!=official['upstream_sha'] or f['frozen_at']!=official['frozen_at']):
            raise ValueError('frozen identity mismatch')
        frozen,recorded=map(stamp,(f['frozen_at'],f['recorded_at']))
        if recorded<frozen or (f['origin']=='at_freeze' and recorded!=frozen):raise ValueError('invalid freeze ordering')
        if recorded>cutoff:skipped[day]='feature_not_yet_observed';continue
        revs=[r for r in d['revisions'] if stamp(r['observed_at'])<=cutoff and r['as_of']<=last]
        lab=None;rev=None;labels={};codes={r['code'] for r in f['rows']}
        if len(codes)!=len(f['rows']) or codes!={r['code'] for r in official['rows']} or d['n']!=len(codes):raise ValueError('incomplete frozen universe')
        if revs:
            rev=max(enumerate(revs),key=lambda kv:(stamp(kv[1]['observed_at']),kv[0]))[1]
            if not re.fullmatch('labels/'+day+r'-[a-f0-9]{20}\.json',rev['path']):raise ValueError('invalid revision path')
            lab=ft.read(root/rev['path']);labels={r['code']:r for r in lab['rows']}
            if (lab['schema']!=ft.LABEL_SCHEMA or (lab['D'],lab['T'],lab['U'])!=(day,f['T'],f['U'])
                  or lab['upstream_repository']!=REPO or lab['observed_at']!=rev['observed_at'] or lab['as_of']!=rev['as_of']
                  or rev['path']!='labels/'+day+'-'+ft.digest(lab)[:20]+'.json' or lab['rows_sha256']!=rev['rows_sha256']
                  or ft.digest(lab['rows'])!=rev['rows_sha256'] or set(labels)!=codes or len(labels)!=len(lab['rows'])):
                raise ValueError('label integrity or universe mismatch')
        lineage.append(dict(D=day,feature=d['feature_path'],feature_sha256=ft.digest(f),label=rev,
                            origin=f['origin'],frozen_at=f['frozen_at'],recorded_at=f['recorded_at'],
                            model_version=f['model_version'],model_sha256=f['model_sha256'],upstream_sha=f['upstream_sha']))
        paths={}
        if exit_study:
            rs=[v for v in study.get(day,{}).get('revisions',[]) if stamp(v['observed_at'])<=cutoff and v['as_of']<=last]
            if rs:
                v=max(rs,key=lambda e:stamp(e['observed_at']))
                if not re.fullmatch(day+r'-[0-9a-f]{20}\.json',v['path']):raise ValueError('invalid exit study revision')
                doc=ft.read(data/'exit-study'/v['path'])
                if (ft.digest(doc)!=v['sha256'] or doc['frozen_hash']!=ft.digest(official) or doc['D']!=day
                    or doc['observed_at']!=v['observed_at'] or doc['as_of']!=v['as_of']
                    or doc['upstream']!=REPO):raise ValueError('unverified exit study')
                paths={r['code']:r for r in doc['rows']}
                if set(paths)!=codes or len(doc['rows'])!=len(codes):raise ValueError('incomplete exit study')
                lineage[-1]['exit_study']=v
        for row,X in q.cohort_vectors(f):
            y=labels.get(row['code'],{});seat=y.get('seat_net_return');promoted=y.get('promoted')
            if promoted is not None and (type(promoted) is not bool or f['T']>lab['as_of']):raise ValueError('early promotion label')
            status=y.get('status','UNOBSERVED')
            if status=='SETTLED':
                if (q.num(seat) is None or seat!=y.get('net_return') or f['U']>lab['as_of']
                        or y.get('sell_date')!=f['U']):raise ValueError('invalid maturity return')
            elif status=='NO_FILL':
                if seat!=0 or y.get('net_return') is not None or f['T']>lab['as_of']:raise ValueError('invalid cash seat')
            elif seat is not None or y.get('net_return') is not None:raise ValueError('pending outcome has return')
            records.append(dict(D=day,T=f['T'],U=f['U'],code=row['code'],origin=f['origin'],X=X,
                         missing={k:('not_collected_in_vintage' if k.startswith('ext.') and 'research_v1' not in row['context']
                             else 'insufficient_verified_window' if k.startswith(('ext.return_','ext.volatility_','ext.max_drawdown_'))
                             else 'not_observed_or_not_applicable') for k,v in X.items() if v is None},
                         prediction_audit=row['prediction'],y={'promoted':promoted,'seat_net_return':seat,
                         'filled_net_return':y.get('net_return')},status=y.get('status','UNOBSERVED'),
                         reason=y.get('reason'),target_available={'promotion':promoted is not None,'profit':seat is not None}))
            if exit_study:
                post=paths.get(row['code'],{})
                records[-1]['y']['final_seat_net_return']=post.get('seat_net')
                records[-1]['target_available']['final_exit']=post.get('seat_net') is not None
                records[-1]['post_decision_audit']=post or None
    manifest=dict(contract=q.VERSION,upstream=REPO,cutoff=cutoff.isoformat(),D_from=start,D_through=end,
                  evaluation_start=evaluation_start,include_reconstructed=reconstructed,cohorts=lineage,skipped=skipped,
                  fields_sha256=ft.digest(q.FAMILIES),row_count=len(records),labelled_promotion=sum(r['target_available']['promotion'] for r in records),
                  labelled_profit=sum(r['target_available']['profit'] for r in records))
    return manifest,records


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,default=Path('docs/data'));p.add_argument('--cutoff',required=True,type=stamp)
    p.add_argument('--start',default='20261207');p.add_argument('--end');p.add_argument('--evaluation-start')
    p.add_argument('--exit-study',action='store_true',help='Join observed full-pool exit targets and post-decision evidence outside X');p.add_argument('--include-reconstructed',action='store_true');p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();manifest,rows=build(a.data,a.cutoff,start=a.start,end=a.end,evaluation_start=a.evaluation_start,reconstructed=a.include_reconstructed,exit_study=a.exit_study)
    payload=''.join(canonical(r)+'\n' for r in rows).encode();manifest['rows_file_sha256']=hashlib.sha256(payload).hexdigest()
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/'rows.jsonl').write_bytes(payload);(a.out/'manifest.json').write_text(canonical(manifest)+'\n')
    print('DC30 research rows:',len(rows),'feature days:',len(manifest['cohorts']),'SHA-256:',manifest['rows_file_sha256'])


if __name__=='__main__':main()
