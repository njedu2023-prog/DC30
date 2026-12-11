"""Publish only derived JSON to DC30/main using GitHub's Git Data API, no git push."""
import datetime as dt,json,os,re,subprocess
from pathlib import Path
from .source import BJ
ROOT='njedu2023-prog/DC30'; API='/repos/'+ROOT
ALLOWED=re.compile(r'docs/data/(shadow-ranks/[0-9]{8}|exit-study/(?:index|shadow-comparison|comparisons/[0-9]{8}|[0-9]{8}-[0-9a-f]{20})|latest|history|feature-vintages|model-profile|ledger|promotion|profit-research|profit-research/[0-9]{6}|forward-training/(?:index|(?:features|windows)/[0-9]{8}|labels/[0-9]{8}-[0-9a-f]{20})|(?:days|exits|industries|t-close)/[0-9]{8})\.json\Z')
def gh(method,path,body=None):
    args=['gh','api','--method',method,API+path]
    if body is not None:args+=['--input','-']
    return json.loads(subprocess.check_output(args,input=json.dumps(body).encode() if body is not None else None) or b'{}')
def paths():
    b=subprocess.check_output(['git','ls-files','-moz','--exclude-standard','--','docs/data'])
    out=sorted({p.decode() for p in b.split(b'\0') if p})
    if any(not ALLOWED.fullmatch(p) or not Path(p).is_file() for p in out):raise ValueError('Unexpected publication path')
    return out
def timely(names):
    for p in names:
        if '/days/' not in p and '/shadow-ranks/' not in p:continue
        v=json.loads(Path(p).read_bytes())
        if not v.get('forward') and '/shadow-ranks/' not in p:continue
        cut=dt.datetime.strptime(v['T']+'0915','%Y%m%d%H%M').replace(tzinfo=BJ)
        if dt.datetime.now(BJ)>=cut:raise ValueError('Auction deadline passed before publication; rebuild')
def publish(*, study_only=False):
    if(os.environ.get('GITHUB_REPOSITORY'),os.environ.get('GITHUB_REF'))!=(ROOT,'refs/heads/main'):raise ValueError('Wrong repository/branch')
    initial=subprocess.check_output(['git','rev-parse','HEAD']).decode().strip(); ps=paths()
    if study_only and any(not re.fullmatch(r"docs/data/(?:exit-study/.+|model-profile|profit-research(?:/[0-9]{6})?)\.json", p)
                          for p in ps):raise ValueError("Unexpected non-research change")
    if not ps:return None
    timely(ps)
    ref=gh('GET','/git/ref/heads/main')['object']['sha']
    if ref!=initial:
        diff=gh('GET','/compare/'+initial+'...'+ref)
        if diff.get('status')!='ahead' or len(diff['files'])>=300 or any(x['filename'].startswith(('cascade/','scripts/','src/','.github/','docs/')) for x in diff['files']):raise ValueError('Competing publication; rebuild on current main')
    base=gh('GET','/git/commits/'+ref)['tree']['sha']
    entries=[dict(path=p,mode='100644',type='blob',content=Path(p).read_text()) for p in ps]
    tid=gh('POST','/git/trees',dict(base_tree=base,tree=entries))['sha']
    sha=gh('POST','/git/commits',dict(message=('research: refresh DC30 verified exit outcomes' if study_only else 'data: update DC30 research rankings and ten paper accounts'),parents=[ref],tree=tid))['sha']
    timely(ps);result=gh('PATCH','/git/refs/heads/main',dict(sha=sha,force=False))
    if result['object']['sha']!=sha:raise ValueError('Publication readback mismatch')
    print('DC30 data commit',sha);return sha
if __name__=='__main__':publish()
