"""Human-only D-close chart context from one first-parent Git snapshot of a-share-top3-data.

Earlier files may already have been backfilled by this observation date. They never amend
the separately frozen historical model or its metrics. Every consumed file matches a blob
in the chosen Git tree. No external market or holiday service is consulted.
"""
import argparse
import collections
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request

try:
    from .dclose_technicals import compute_dclose
    from .build_source_rank_panel import reference, normal_limits, regular_name, ipo_state, prior_class, valid_bar, MAIN_CODE
except ImportError:
    from dclose_technicals import compute_dclose
    from build_source_rank_panel import reference, normal_limits, regular_name, ipo_state, prior_class, valid_bar, MAIN_CODE

ORIGIN='njedu2023-prog/a-share-top3-data'
BJ=dt.timezone(dt.timedelta(hours=8))
# This audited version queries SSE trade_cal and returns its latest open <= target.
# No-data branches return target itself, so a STRICT backward resolution is informative.
RESOLVER='1bdbc17432dd1519670296e6770ee094a8a4032d'
RESOLVER_PATH='scripts/fetch_daily_snapshots.py'
def day(s):return dt.datetime.strptime(s,'%Y%m%d').date()
def fmt(d):return d.strftime('%Y%m%d')
def missed(a,b):
    cur=day(a)+dt.timedelta(days=1);ret=[]
    while cur<day(b):
        if cur.weekday()<5:ret.append(fmt(cur))
        cur+=dt.timedelta(days=1)
    return ret

def verify(data,sha):
    measured=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    return measured==sha

class Upstream:
    def __init__(self,repo,head,caches):
        self.repo=Path(repo);self.caches=list(map(Path,caches));self.head=head
        if self.git('config','--get','remote.origin.url').decode().strip().removesuffix('.git')!='https://github.com/'+ORIGIN:
            raise ValueError('expected the single authorized upstream HTTPS clone')
        if not re.fullmatch('[0-9a-f]{40}',head):raise ValueError('pin a full first-parent head SHA')
        hist=self.git('log','--first-parent','--format=%H%x20%ct',head).decode().splitlines()
        self.hist=[(s,int(t)) for s,t in (x.split() for x in hist)]
        self.used={}
    def git(self,*args):
        env=dict(os.environ);env['GIT_TERMINAL_PROMPT']='0'
        return subprocess.check_output(['git','-C',str(self.repo),*args],env=env,stderr=subprocess.PIPE)
    def choose(self,D):
        t=dt.datetime.combine(day(D),dt.time.max,BJ).timestamp()
        return next((c for c,s in self.hist if s<=t),None)
    def tree(self,commit,*paths):
        raw=self.git('ls-tree','-r',commit,*paths).decode()
        v={}
        for line in raw.splitlines():
            desc,p=line.split('\t',1);mode,kind,sha=desc.split()
            if kind=='blob':v[p]=sha
        return v
    def load(self,commit,path,sha):
        if not sha:raise KeyError(path)
        for c in self.caches:
            f=c/path
            if f.is_file():
                d=f.read_bytes()
                if verify(d,sha):break
        else:
            url=f'https://raw.githubusercontent.com/{ORIGIN}/{commit}/{path}'
            with urllib.request.urlopen(url,timeout=40) as r:d=r.read()
            if not verify(d,sha):raise ValueError(f'Git blob mismatch {commit} {path}')
        self.used[path]=sha
        return d
    def attested_calendar(self,commit,previous,nxt,gaps,tree,cutoff):
        p=f'data/raw/{previous[:4]}/{previous}/_meta.json';blob=tree.get(p)
        if not blob:return None
        meta=json.loads(self.load(commit,p,blob))
        if meta.get('resolved_trade_date')!=previous:return None
        generated=dt.datetime.strptime(meta['generated_at_bj'],'%Y-%m-%d %H:%M:%S').replace(tzinfo=BJ)
        target=meta.get('requested_trade_date')
        if not target:
            # Generator calls resolve_trade_date before recording generated_at.
            # Avoid evidence close to the 09:25 selection boundary.
            if (9,20)<=(generated.hour,generated.minute)<=(9,30):return None
            target=fmt(generated.date()-dt.timedelta(days=int((generated.hour,generated.minute)<(9,25))))
        if previous>=target or max(gaps)>target or target>=nxt or generated>cutoff:return None
        latest=min(cutoff.timestamp(),generated.timestamp()+2*86400)
        # Find a commit serializing THIS dated metadata under the audited resolver.
        for c,s in reversed(self.hist):
            if not generated.timestamp()-300<=s<=latest:continue
            tab=self.tree(c,p,RESOLVER_PATH)
            if tab.get(p)==blob and tab.get(RESOLVER_PATH)==RESOLVER:
                self.load(c,RESOLVER_PATH,RESOLVER)
                return dict(previous_open=previous,next_open=nxt,weekdays=gaps,calendar_target=target,
                            calendar_resolved_last_open=previous,generated_at_bj=meta['generated_at_bj'],
                            source_blob=blob,path=p,producer_witness_commit=c,resolver_blob=RESOLVER)
        return None

def records(data):
    return csv.DictReader(io.StringIO(data.decode('utf-8-sig'),newline=''))
def load_rows(u,tree,commit,d,f,codes=None):
    p=f'data/raw/{d[:4]}/{d}/{f}'
    if p not in tree:return {}
    result={}
    for r in records(u.load(commit,p,tree[p])):
        c=r.get('ts_code')
        if not c or ('trade_date'in r and r['trade_date']!=d) or (codes is not None and c not in codes):continue
        result[c]=None if c in result else r
    return result

def chart(repo,head,caches,D,panel,out):
    u=Upstream(repo,head,caches);commit=u.choose(D)
    tree=u.tree(commit,'data/raw')
    target={}
    with gzip.open(panel,'rt',encoding='utf8') as f:
        for l in f:
            r=json.loads(l)
            if r['date']==D:target[r['ts_code']]=r['name']
    if not target:raise ValueError('no frozen candidates for D')
    dates=sorted({p.split('/')[3] for p in tree if re.fullmatch(r'data/raw/\d{4}/\d{8}/daily.csv',p) and p.split('/')[3]<=D})
    if D not in dates:raise ValueError('no same-day daily in D snapshot')
    prev=dates[-2];now=load_rows(u,tree,commit,D,'daily.csv');previous=load_rows(u,tree,commit,prev,'daily.csv')
    dlim=load_rows(u,tree,commit,D,'stk_limit.csv');plim=load_rows(u,tree,commit,prev,'stk_limit.csv')
    basic=load_rows(u,tree,commit,D,'stock_basic.csv');rebuilt={}
    for c,r in now.items():
        b=basic.get(c) or {};lim=dlim.get(c) or {}
        if not MAIN_CODE.match(c) or not valid_bar(r) or b.get('market')!='主板' or not regular_name(b.get('name')):continue
        ref=reference(r)[0]
        if not normal_limits(ref,lim) or abs(float(r['close'])-float(lim['up_limit']))>1e-7 or float(r['low'])<float(lim['down_limit'])-1e-7 or abs(float(r['high'])-float(r['close']))>1e-7:continue
        if ipo_state(b.get('list_date'),D,dates)!='seasoned' or prior_class(c,b['list_date'],prev,previous.get(c),plim.get(c),dates)!='open':continue
        rebuilt[c]=b['name']
    if rebuilt!=target:raise ValueError(f'D full-pool reconciliation failed; missing={set(target)-set(rebuilt)}, extra={set(rebuilt)-set(target)}')
    dseq=dates[-120:];evidence=[];breaks=[];sstart=0
    cutoff=dt.datetime.combine(day(D),dt.time.max,BJ)
    # Identify the most recent unproved market gap. At most 120 verified dates feed
    # an oscillator, and no issuer-level gap is backfilled with synthetic OHLC.
    for i,(a,b) in enumerate(zip(dseq,dseq[1:])):
        gaps=missed(a,b)
        if not gaps:continue
        proof=u.attested_calendar(commit,a,b,gaps,tree,cutoff)
        if proof:evidence.append(proof)
        else:breaks.append(dict(previous=a,next=b,unverified_weekdays=gaps));sstart=i+1
    if missed(prev,D) and not any(p['previous_open']==prev and p['next_open']==D for p in evidence):
        raise ValueError('previous market day is not certified for D pool')
    sessions=dseq[sstart:];hist={c:[] for c in target};unknown_rows=collections.defaultdict(list)
    for i,d in enumerate(sessions):
        rs=(now if d==D else previous if d==prev else load_rows(u,tree,commit,d,'daily.csv',set(target)))
        for c in sorted(target):
            r=rs.get(c)
            if not r:unknown_rows[c].append(d);continue
            r=dict(r);r['pre_close']=reference(r)[0]
            hist[c].append(r)
    obs=[dict(ts_code=c,name=target[c],technicals=compute_dclose(hist[c],D,ts_code=c,sessions=sessions),
              unobserved_issuer_dates=unknown_rows[c]) for c in sorted(target)]
    coverage={f'ma{n}':sum(r['technicals'][f'ma{n}'] is not None for r in obs) for n in (5,10,20,30,60)}
    result=dict(purpose='manual chart context only; excluded from frozen ranking, training and validation',
                date=D,upstream=ORIGIN,pinned_head=head,first_parent_asof_commit=commit,
                asof_commit_time_bj=dt.datetime.fromtimestamp(dict(u.hist)[commit],BJ).isoformat(),
                asof_cutoff_bj=cutoff.replace(microsecond=0).isoformat(),
                time_evidence='Git first-parent committer timestamps; no independent push timestamps',
                candidates=len(obs),pool_matches_frozen_codes_and_names=True,coverage=coverage,
                source_date_range=[sessions[0],sessions[-1]],market_sessions=len(sessions),
                calendar_files_present=sorted(p for p in tree if re.search(r'/(?:trade_cal|trading_calendar|trade_calendar|holiday)[^/]*\.(?:csv|json|parquet)$',p)),
                calendar_rollback_evidence=evidence,unproved_boundaries=breaks,
                limits='No use of current real-time market or independent calendar. Missing issuer rows cut continuity. Earlier backfills visible by D are allowed for this chart only. No large-order tape or broker executions.',
                verified_tree_paths=dict(sorted(u.used.items())),rows=obs)
    p=Path(out);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--repo',required=True);p.add_argument('--head',required=True);p.add_argument('--cache',action='append',default=[])
    p.add_argument('--date',required=True);p.add_argument('--panel',required=True);p.add_argument('--out',required=True);a=p.parse_args()
    r=chart(a.repo,a.head,a.cache,a.date,a.panel,a.out);print(r['coverage'],r['source_date_range'],r['candidates'],r['market_sessions'])
if __name__=='__main__':main()
