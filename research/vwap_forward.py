"""Once-daily, research-only prospective comparison. Never writes to either upstream checkout."""
import argparse, datetime as dt, hashlib,json,os,re,subprocess,sys,tempfile
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from research import forward_loss_book as bk
from scripts import compare_source_rankers as m, build_source_rank_panel as panel
from research.vwap_residual_rank import OUTPUT, SOURCE
from research.forward_loss_metrics import report_book
BOOK=Path('reports/forward/vwap-residual-v1')
def gh(*args,payload=None):
    args=['gh','api',*args];data=None
    if payload is not None:args+=['--input','-'];data=json.dumps(payload).encode()
    return json.loads(subprocess.check_output(args,input=data))
def publish(files):
    if not files:return
    for p in files:
        if p.name=='freeze.json':bk.validate_stamp(p.parent.name,dt.datetime.now(bk.BJ))
    repo='njedu2023-prog/DC30';rev=os.environ['GITHUB_SHA']
    bk.need(os.getenv('GITHUB_REPOSITORY')==repo and os.getenv('GITHUB_REF')=='refs/heads/main','wrong workflow identity')
    api='/repos/'+repo+'/git/'
    head=gh(api+'ref/heads/main')['object']['sha']
    if head!=rev:
        diff=gh('/repos/'+repo+'/compare/'+rev+'...'+head)
        changed=diff.get('files',[])
        data_only=diff.get('status')=='ahead' and 0<len(changed)<300 and all(
            item['filename'].startswith('docs/data/') and
            item.get('previous_filename',item['filename']).startswith('docs/data/')
            for item in changed)
        bk.need(data_only,'research inputs changed on main; rerun from latest')
    for p in files:bk.need(p.is_relative_to(BOOK) and re.fullmatch(r'\d{8}/(?:freeze\.json|settlements/\d{8}-[0-9a-f]{16}\.json)',p.relative_to(BOOK).as_posix()) and not subprocess.check_output(['git','ls-files','--',str(p)]),'only new evidence files are allowed')
    base=gh(api+'commits/'+head)['tree']['sha']
    tree=gh('-X','POST',api+'trees',payload=dict(base_tree=base,tree=[dict(path=str(p),mode='100644',type='blob',content=p.read_text()) for p in files]))['sha']
    h=gh('-X','POST',api+'commits',payload=dict(message='research: record prospective DC30 comparison',parents=[head],tree=tree))['sha']
    result=gh('-X','PATCH',api+'refs/heads/main',payload={'sha':h,'force':False});bk.need(result['object']['sha']==h,'ref mismatch')
def make_freeze(d,rec,src,archive,now,calendar):
    params=bk.read(OUTPUT/'december-model.json'); oldfile=ROOT/'reports/20261204/rank-research/folds.json';old=bk.read(oldfile)['202612']['training']
    # Fixed December weights persist for this prospective arm, including later months.
    if d=='20261204':
        raw=bk.read(OUTPUT/'latest.json')['rows'];rows=[dict(x,new_rank=x['profit_rank']) for x in raw];feature_head=SOURCE
    else:
        feature_head=src.head
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'p.gz';audit=panel.build_panel(src.repo,p,Path(td)/'audit.json',start=d,end=d)
            bk.need(audit['dates'][d]['pool_complete_under_snapshots'],'source pool incomplete');rs=m.read(p)
        rows=[]
        if rs:
            x=m.design(rs,{d:list(range(len(rs)))})
            scores={'new':m.pred(params['proxy'],x)+.5*m.pred(params['residual'],x),'old':np.clip(m.pred(old['fill']['params'],x),.001,.999)*m.pred(old['tech_10']['params'],x),'promotion':m.pred(old['promotion']['params'],x)}
            rows=[dict(ts_code=r['ts_code'],name=r['name']) for r in rs]
            for k,a in scores.items():
                for rank,i in enumerate(sorted(range(len(rs)),key=lambda i:(-a[i],rs[i]['ts_code'])),1):rows[i].update({k+'_rank':rank,k+'_score':float(a[i])})
    bk.need(rec['complete'] and not rec['unresolved'] and set(rec['codes'])=={x['ts_code'] for x in rows} and len(rows)==len(rec['codes']),'archive and D universe differ')
    bk.validate_stamp(d,now); t,u=calendar[1:3]
    bk.verified_ranks(rows,{x['ts_code']:x['name'] for x in rows})
    return dict(schema=bk.FREEZE,D=d,T=t,U=u,calendar_status='CONFIRMED_SOURCE_TRADE_CAL',created_at=now.isoformat(timespec='seconds'),source_repo=bk.REPO,source_head=feature_head,archive_head=archive.head,pool_size=len(rows),timing='PRE_ENTRY',model='dc30-vwap-residual-v1',model_sha256=bk.sha((OUTPUT/'december-model.json').read_bytes()),baseline_folds_sha256=bk.sha(oldfile.read_bytes()),cost=.0045,**bk.planned_exit_fields(u),rows=sorted(rows,key=lambda x:x['new_rank']))
class ArchiveEvidence(bk.Snapshot):
    def get(self,name):
        # The independent archive is the primary exit evidence. Do not silently
        # access unfetched minutes from the standard, activity-selected collection.
        if name.startswith('data/raw/') and '/minute/' in name and not (self.cache/name).is_file():return None
        return super().get(name)

def decision(book,today):
    # Evaluate the first 60 nonempty prospective trading dates exactly once as a cohort.
    folders=[p.parent for p in sorted(book.glob('*/freeze.json')) if bk.read(p)['rows']][:60]
    metrics=report_book(folders,today)
    ds=metrics['daily']
    out=dict(frozen=len(folders),paired=metrics['paired_dates'],gate='AWAIT_FIXED_60_FULLY_PAIRED',mean_new=metrics['mean_new_on_paired'],mean_old=metrics['mean_old_on_paired'])
    if len(ds)==60 and metrics['paired_dates']==60:
        v=np.array([[d['new'],d['new']-d['old']] for d in ds])
        # Circular 5-day blocks reflect short-run dependence; descriptive interval.
        idx=np.random.default_rng(1301).integers(0,60,(5000,12,1))
        b=v[((idx+np.arange(5))%60).reshape(5000,60)].mean(axis=1)
        lo=np.quantile(b,.025,axis=0);out['lower_bounds_net_and_increment']=lo.tolist()
        out['gate']='ELIGIBLE_FOR_MANUAL_REVIEW' if min(lo)>0 else 'INSUFFICIENT_EVIDENCE_FOR_PROMOTION'
    return out

def run(repo,ar,book,now):
    def snap(path):return ArchiveEvidence(path,subprocess.check_output(['git','-C',str(path),'rev-parse','HEAD']).decode().strip(),path)
    main,archive=snap(repo),snap(ar);new=[];today=bk.fmt(now.date())
    poolfiles=sorted((ar/bk.PREFIX/'pools').glob('*.json'))
    if not poolfiles:raise ValueError('missing upstream D pools')
    d=poolfiles[-1].stem
    if d>today:raise ValueError('future input')
    if now.weekday()<5 and now.hour>=16 and d!=today:
        print('Upstream has no new confirmed pool for',today,'latest',d,flush=True)
    fpath=book/d/'freeze.json'
    if not fpath.exists():
        rec=json.loads(archive.get(bk.PREFIX+'/pools/'+d+'.json'));calendar=bk.official(json.loads(archive.get(bk.PREFIX+'/calendar/'+d+'.json')),d)
        if d<=today and now.strftime('%Y%m%d%H%M')<min(calendar[1],bk.expected(d)[0])+'0915':
            f=make_freeze(d,rec,main,archive,now,calendar);stamp=dt.datetime.now(bk.BJ);bk.validate_stamp(d,stamp);f["created_at"]=stamp.isoformat(timespec="seconds");new.append(bk.publish_once(fpath,bk.packed(f)))
    for path in sorted(book.glob('*/freeze.json')):
        f=bk.read(path);receipts=path.parent/'settlements'
        if any(all(r['net_return'] is not None for r in bk.read(p)['rows']) for p in receipts.glob('*.json')):continue
        if now.weekday()<5 and now.hour<16:continue
        with tempfile.TemporaryDirectory() as tmp:r=bk.settle_body(f,today,main,archive,Path(tmp))
        r['freeze_sha256']=bk.sha(path.read_bytes());b=bk.packed(r);p=receipts/(today+'-'+bk.sha(b)[:16]+'.json')
        if not p.exists():new.append(bk.publish_once(p,b))
    return new
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--archive',type=Path,required=True);p.add_argument('--publish',action='store_true');a=p.parse_args()
    files=run(a.source,a.archive,BOOK,dt.datetime.now(bk.BJ))
    print('New research records',*[str(f) for f in files])
    today=bk.fmt(dt.datetime.now(bk.BJ).date());result={'fixed':decision(BOOK,today)};print(result)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write('DC30 forward comparison\n\n'+json.dumps(result)+'\n') 
    if a.publish:publish(files)
