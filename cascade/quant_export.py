"""Export date-grouped DC30 research examples as known at an explicit cutoff. Never fits a model."""
import argparse
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

from . import forward_training as ft, quant_features as q
from .source import BJ, REPO
from . import research_windows as rw


def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def stamp(s):
    d=dt.datetime.fromisoformat(s)
    if d.utcoffset() is None:raise ValueError('timezone required')
    return d


def build(data, cutoff, *, start='20261207', end=None, evaluation_start=None, reconstructed=False, exit_study=False, profit_target="final-exit", verified_windows=False):
    if cutoff.utcoffset() is None:raise ValueError('timezone required')
    data=Path(data);root=data/'forward-training';last=cutoff.astimezone(BJ).strftime('%Y%m%d')
    end=end or last
    for s in (start,end,evaluation_start):
        if s is not None:dt.datetime.strptime(s,'%Y%m%d')
    if not '20261207'<=start<=end<=last:raise ValueError('invalid D window')
    if evaluation_start and (last>=evaluation_start or end>=evaluation_start):
        raise ValueError('training observations must precede evaluation dates')
    index=ft.read(root/'index.json');records=[];lineage=[];skipped={};seen=set()
    if profit_target not in ('maturity','final-exit'):raise ValueError('unknown profit target')
    exit_study = exit_study or profit_target=='final-exit'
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
        if 'base_model_sha256' in f:
            lineage[-1].update(base_model_sha256=f['base_model_sha256'], rank4_sha256=f['rank4_sha256'])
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
                if (doc['schema']!='dc30.profit-exit-study.v1' or doc['simulation_only'] is not True or doc['round_trip_cost']!=0.0045
                    or doc['T']!=f['T'] or doc['U']!=f['U'] or doc['model']!=f['model_version']):
                    raise ValueError('final target contract mismatch')
                paths={r['code']:r for r in doc['rows']}
                for post in paths.values():
                    net=post.get('seat_net'); state=post['final_status']
                    if state=='SETTLED':
                        if q.num(net) is None or isinstance(net,str) or net!=post.get('filled_net') or not (f['U']<=str(post.get('exit_date') or '')<=v['as_of']):
                            raise ValueError('invalid final exit')
                    elif state=='NO_FILL':
                        if net!=0 or f['T']>v['as_of']:raise ValueError('invalid final no fill')
                    elif net is not None:raise ValueError('unsettled final return')
                if set(paths)!=codes or len(doc['rows'])!=len(codes):raise ValueError('incomplete exit study')
                lineage[-1]['exit_study']=v
        supplements={}
        wp=root/'windows'/(day+'.json')
        if verified_windows and wp.exists():
            win=ft.read(wp)
            if (win['schema']!=rw.SCHEMA or win['upstream_repository']!=REPO or win['upstream_sha']!=f['upstream_sha']
                or win['D']!=day or win['feature_sha256']!=ft.digest(f) or set(win['rows'])!=codes
                or win['origin'] not in ('reconstructed_after_freeze','daily_capture') or stamp(win['observed_at'])<recorded):
                raise ValueError('window evidence identity mismatch')
            if stamp(win['observed_at'])<=cutoff and (reconstructed or win['origin']=='daily_capture'):
                supplements=win['rows']
                lineage[-1]['windows']=dict(sha256=ft.digest(win),origin=win['origin'],observed_at=win['observed_at'])
        for row,X in q.cohort_vectors(f):
            if verified_windows:
                X.update({'window.'+k:supplements.get(row['code'],{}).get(k) for k in rw.FIELDS})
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
                             else 'window_not_admitted' if k.startswith('window.') and not supplements
                             else 'insufficient_verified_window' if k.startswith(('window.','ext.return_','ext.volatility_','ext.max_drawdown_'))
                             else 'not_observed_or_not_applicable') for k,v in X.items() if v is None},
                         prediction_audit=row['prediction'],y={'promoted':promoted,'seat_net_return':seat,
                         'filled_net_return':y.get('net_return')},status=y.get('status','UNOBSERVED'),
                         reason=y.get('reason'),target_available={'promotion':promoted is not None,'profit':seat is not None}))
            if exit_study:
                post=paths.get(row['code'],{})
                records[-1]['y']['final_seat_net_return']=post.get('seat_net')
                records[-1]['target_available']['final_exit']=post.get('seat_net') is not None
                records[-1]['post_decision_audit']=post or None
            result=seat if profit_target=='maturity' else paths.get(row['code'],{}).get('seat_net')
            records[-1]['y']['profit_target_return']=result
            records[-1]['target_available']['profit']=result is not None
            records[-1]['profit_target_status']=paths.get(row['code'],{}).get('final_status','UNOBSERVED') if profit_target=='final-exit' else status
    manifest=dict(profit_target=profit_target,profit_label="profit_target_return",verified_windows=verified_windows,contract=q.VERSION,upstream=REPO,cutoff=cutoff.isoformat(),D_from=start,D_through=end,
                  evaluation_start=evaluation_start,include_reconstructed=reconstructed,cohorts=lineage,skipped=skipped,
                  fields_sha256=ft.digest({**q.FAMILIES,**({'window.'+k:dict(q.FAMILIES['input.'+k],source='D 上游提交中的连续日行情',group='研究补充窗口') for k in rw.FIELDS} if verified_windows else {})}),row_count=len(records),labelled_promotion=sum(r['target_available']['promotion'] for r in records),
                  labelled_profit=sum(r['target_available']['profit'] for r in records))
    return manifest,records


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,default=Path('docs/data'));p.add_argument('--cutoff',required=True,type=stamp)
    p.add_argument('--start',default='20261207');p.add_argument('--end');p.add_argument('--evaluation-start')
    p.add_argument('--profit-target',choices=('final-exit','maturity'),default='final-exit',help='Final ledger-compatible after-cost seat return, or the maturity-day diagnostic')
    p.add_argument('--verified-windows',action='store_true',help='Include separately timestamped D-vintage long indicators')
    p.add_argument('--exit-study',action='store_true',help='Join observed full-pool exit targets and post-decision evidence outside X');p.add_argument('--include-reconstructed',action='store_true');p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();manifest,rows=build(a.data,a.cutoff,start=a.start,end=a.end,evaluation_start=a.evaluation_start,reconstructed=a.include_reconstructed,exit_study=a.exit_study,profit_target=a.profit_target,verified_windows=a.verified_windows)
    payload=''.join(canonical(r)+'\n' for r in rows).encode();manifest['rows_file_sha256']=hashlib.sha256(payload).hexdigest()
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/'rows.jsonl').write_bytes(payload);(a.out/'manifest.json').write_text(canonical(manifest)+'\n')
    print('DC30 research rows:',len(rows),'feature days:',len(manifest['cohorts']),'SHA-256:',manifest['rows_file_sha256'])


if __name__=='__main__':main()
