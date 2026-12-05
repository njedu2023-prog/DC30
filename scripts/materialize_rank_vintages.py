#!/usr/bin/env python3
"""Materialize each D from the latest existing first-parent Git commit by D midnight.

Only njedu2023-prog/a-share-top3-data is permitted. A cached HEAD file may be
hardlinked only after its actual Git blob hash matches the historical blob.
No HEAD file is substituted for a file absent at the specified cutoff.
"""
import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

REPO='njedu2023-prog/a-share-top3-data'
HEAD='4f2e677b933deda1ff67fe3229ca004b5172c9ed'
BASE=('daily.csv','stk_limit.csv','stock_basic.csv','limit_list_d.csv','daily_basic.csv')
BZ=dt.timezone(dt.timedelta(hours=8));UTC=dt.timezone.utc

def git(repo,*args):
    return subprocess.check_output(['git','-C',str(repo),*args],text=True,encoding='utf8')
def tree(repo,commit,prefix):
    files={}
    for line in git(repo,'ls-tree','-r','--full-tree',commit,'--',prefix).splitlines():
        md,path=line.split('\t',1);mode,kind,sha=md.split()
        if kind!='blob' or mode!='100644' or not path.startswith(prefix+'/'):continue
        path=path[len(prefix)+1:]
        if path in BASE or re.fullmatch(r'minute/1min/[a-zA-Z0-9._-]+\.csv',path):
            files[path]=sha
    return files
def bound(d):
    return dt.datetime.strptime(d+'235959','%Y%m%d%H%M%S').replace(tzinfo=BZ)
def asof(log,cut):
    return next(((sha,ts) for sha,ts in log if ts<=int(cut.timestamp())),(None,None))
def blob_file(path):
    n=path.stat().st_size;h=hashlib.sha1(('blob '+str(n)+'\0').encode())
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''):h.update(chunk)
    return h.hexdigest(),n
def blob_bytes(data):
    return hashlib.sha1(('blob '+str(len(data))+'\0').encode()+data).hexdigest()
def writej(p,obj):
    t=p.with_name('.'+p.name+'.part');t.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf8');t.replace(p)
def link_or_copy(src,dst):
    try:os.link(src,dst);return 'hardlink'
    except OSError:shutil.copyfile(src,dst);return 'copy'
def get_blob(ref,path,sha):
    u='https://raw.githubusercontent.com/'+REPO+'/'+ref+'/'+urllib.parse.quote(path,safe='/')
    err=None
    for retry in range(5):
        try:
            req=urllib.request.Request(u,headers={'User-Agent':'DC30-local-vintage-archive'})
            with urllib.request.urlopen(req,timeout=25) as resp:data=resp.read()
            if blob_bytes(data)!=sha:raise ValueError('Historical Git blob hash mismatch: '+path)
            return data
        except Exception as e:
            err=e
            if retry<4:time.sleep(min(5,1+retry))
    raise RuntimeError(f'Failed pinned historical blob for {ref}/{path}: {err}')
def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--repo',type=Path,default=Path('/tmp/dc30-20view-probe/repo'))
    ap.add_argument('--head',default=HEAD);ap.add_argument('--head-cache',type=Path,default=Path('/tmp/dc30-20view-rootcache')/('a-share-top3-data-'+HEAD))
    ap.add_argument('--out',type=Path,default=Path('/tmp/dc30-20view-vintage'));ap.add_argument('--workers',type=int,default=8)
    opt=ap.parse_args(argv);repo=opt.repo;head=opt.head
    if not re.fullmatch('[a-f0-9]{40}',head):raise ValueError('A pinned 40-character commit is required')
    if git(repo,'rev-parse','--is-shallow-repository').strip()!='false':raise ValueError('Full first-parent history required; unshallow this upstream clone')
    origin=git(repo,'remote','get-url','origin').strip().removesuffix('.git').rstrip('/')
    if origin not in ('https://github.com/'+REPO,'https://github.com:443/'+REPO):raise ValueError('Unexpected origin '+origin)
    log=[]
    for ln in git(repo,'log','--first-parent','--format=%H %ct',head).splitlines():
        sh,unix=ln.split();log.append((sh,int(unix)))
    headfiles=git(repo,'ls-tree','-r','--name-only',head,'--','data/raw').splitlines()
    dates=sorted({m.group(2) for path in headfiles for m in [re.match(r'^data/raw/(\d{4})/(\d{8})/',path)] if m and m.group(2).startswith(m.group(1))})
    if not dates:raise ValueError('No date universe in pinned repository')
    opt.out.mkdir(parents=True,exist_ok=True);datespec={};tasks=[]
    def select(d):
        cut=bound(d);sha,unix=asof(log,cut);prefix=f'data/raw/{d[:4]}/{d}'
        files=tree(repo,sha,prefix) if sha else {}
        return d,dict(cutoff_bj=cut.isoformat(),asof_commit=sha,first_parent_commit_time_utc=dt.datetime.fromtimestamp(unix,UTC).isoformat() if sha else None,
                      first_parent_commit_time_bj=dt.datetime.fromtimestamp(unix,BZ).isoformat() if sha else None,
                      missing_core_files=[k for k in BASE if k not in files],files={p:dict(git_blob_sha=s) for p,s in sorted(files.items())})
    with concurrent.futures.ThreadPoolExecutor(max_workers=opt.workers) as ex:
        for d,s in ex.map(select,dates):
            datespec[d]=s
            prefix=f'data/raw/{d[:4]}/{d}';target=opt.out/prefix;target.mkdir(parents=True,exist_ok=True)
            # Existing archived files must not silently enter a newly requested vintage.
            old={str(p.relative_to(target)) for p in target.rglob('*') if p.is_file()}
            if old-set(s['files']):raise ValueError(f'Stale files in destination {d}: {sorted(old-set(s["files"]))[:4]}')
            tasks.extend((d,k,v['git_blob_sha']) for k,v in s['files'].items())
    print('Planned',len(dates),'dates,',sum(bool(s['files']) for s in datespec.values()),'nonempty,',len(tasks),'files',flush=True)
    def export(job):
        d,k,sha=job;prefix=f'data/raw/{d[:4]}/{d}';rel=prefix+'/'+k;dst=opt.out/rel;src=opt.head_cache/rel
        if dst.exists():
            got,n=blob_file(dst)
            if got!=sha:raise ValueError('Wrong preexisting destination '+str(dst))
            return d,k,dict(bytes=n,materialized_via='already_verified')
        dst.parent.mkdir(parents=True,exist_ok=True)
        if src.is_file():
            got,n=blob_file(src)
            if got==sha:
                how=link_or_copy(src,dst);return d,k,dict(bytes=n,materialized_via='identical_cache_'+how)
        data=get_blob(datespec[d]['asof_commit'],rel,sha)
        with tempfile.NamedTemporaryFile(dir=dst.parent,prefix='.blob-',delete=False) as f:
            f.write(data);tmp=Path(f.name)
        tmp.replace(dst);return d,k,dict(bytes=len(data),materialized_via='historical_raw_verified')
    with concurrent.futures.ThreadPoolExecutor(max_workers=opt.workers) as ex:
        for n,(d,k,details) in enumerate(ex.map(export,tasks),1):
            datespec[d]['files'][k].update(details)
            if n%2500==0:print(n,'/',len(tasks),flush=True)
    modes=Counter(f['materialized_via'] for v in datespec.values() for f in v['files'].values())
    stats=dict(dates=len(dates),nonempty_dates=sum(bool(v['files']) for v in datespec.values()),
             all_five_core_dates=sum(not v['missing_core_files'] for v in datespec.values()),dates_without_commit=sum(v['asof_commit'] is None for v in datespec.values()),
             all_files=len(tasks),core_file_date_counts={k:sum(k in v['files'] for v in datespec.values()) for k in BASE},
             minute_files=sum(k.startswith('minute/') for v in datespec.values() for k in v['files']),
             minute_files_over_header=sum(k.startswith('minute/') and f['bytes']>53 for v in datespec.values() for k,f in v['files'].items()),
             materialized=dict(modes))
    record=dict(upstream=REPO,head=head,first_parent_commits=len(log),algorithm='For D, first ancestor while traversing first-parent from pinned head with committer timestamp <= 23:59:59 Asia/Shanghai on D. Only the five named CSVs and minute/1min/*.csv in that historical tree. Missing stays missing.',
        time_evidence='Git committer timestamps on the pinned first-parent history; independent push/reception timestamps are not available. The file evidence is its actual Git blob SHA-1.',
        base_files=list(BASE),summary=stats,dates=datespec)
    writej(opt.out/'manifest.json',record);print(json.dumps(stats),flush=True)
if __name__=='__main__':main()
