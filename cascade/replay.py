"""Seed display-only history from the exact verified single-source research panel."""
import argparse,gzip,hashlib,json
from collections import defaultdict
from pathlib import Path
from .daily import ROOT,save,prove,LAUNCH
from .model import load_model,score
from .source import REPO
def seed(panel,audit,out):
    proof=json.loads((ROOT/'reports/20261204/profit-feasibility/target-clock-test.json').read_bytes())
    model=load_model()
    if hashlib.sha256(panel.read_bytes()).hexdigest()!=proof['panel_1301_sha256']:raise ValueError('unexpected panel')
    au=json.loads(audit.read_bytes()); source=au['input_manifest']
    if source['repository']!=REPO or source['head']!=proof['upstream_head']:raise ValueError('unexpected upstream')
    groups=defaultdict(list)
    for row in map(json.loads,gzip.open(panel,'rt')):
        d=row['date']
        if model['effective_from']<=d<LAUNCH and au['dates'][d]['pool_complete_under_snapshots']:groups[d].append(row)
    for d,rs in groups.items():
        p=out/'days'/(d+'.json');rated=prove(score(model,rs,d),d);t,u=rs[0]['outcome']['T'],rs[0]['outcome']['U']
        if len(rs)!=au['dates'][d]['counts']['candidates']:raise ValueError('incomplete historical roster')
        record=dict(D=d,T=t,U=u,status='BACKTEST',forward=False,rows=rated,pool_size=len(rated),frozen_at=None,as_of=d,
                    upstream_repository=REPO,upstream_sha=source['head'],model_version=model['model_id'],simulation_only=True,exit_clock='13:01',note='按当时可知数据回放，仅供研究，不进入前瞻账本。')
        if p.exists() and json.loads(p.read_bytes())!=record:raise ValueError('would alter existing rank')
        save(p,record)
if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--panel',type=Path,required=True);a.add_argument('--audit',type=Path,required=True);a.add_argument('--out',type=Path,default=ROOT/'docs/data');v=a.parse_args();seed(v.panel,v.audit,v.out)
