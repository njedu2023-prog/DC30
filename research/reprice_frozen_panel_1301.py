"""Reprice frozen D-measurements using the local point-in-time source tree."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from source_rank_outcome import _calendar,label_day

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def build(rank_dir,vintage,out):
    old=rank_dir/'panel.jsonl.gz'
    audit=json.loads((rank_dir/'panel-audit.json').read_bytes())
    manifest=json.loads((vintage/'manifest.json').read_bytes())
    assert audit['input_manifest']['repository']==manifest['upstream']=='njedu2023-prog/a-share-top3-data'
    assert digest(vintage/'manifest.json')==audit['input_manifest']['sha256'] and digest(old)==audit['sha256']
    root=vintage/'data/raw'
    attested={}
    for d,v in manifest['dates'].items():
        for name,proof in v['files'].items():
            key=root/d[:4]/d/name
            attested[key]=proof['git_blob_sha']
    actual=set(root.rglob('*.csv'))
    assert actual==set(attested), 'unexpected or missing source files'
    for path,expected in attested.items():
        payload=path.read_bytes()
        blob=hashlib.sha1(b'blob '+str(len(payload)).encode()+b'\0'+payload).hexdigest()
        assert blob==expected, 'upstream snapshot content mismatch: '+str(path)
    dates=_calendar(root)
    by=defaultdict(list)
    for line in gzip.open(old,'rt',encoding='utf8'):
        row=json.loads(line)
        by[row['date']].append(row)
    temp=out.with_suffix('.partial')
    with temp.open('wb') as raw,gzip.GzipFile(filename='',fileobj=raw,mode='wb',mtime=0) as f:
        for d,rows in sorted(by.items()):
            labels=label_day(root,d,[r['ts_code'] for r in rows],calendar=dates,exit_clock='13:01',asof=audit['last_date'])
            for r in rows:
                e=labels[r['ts_code']]
                assert all(r['outcome'][field]==e[field] for field in ['T','U','filled','entry_price'])
                r['outcome']=e
                f.write((json.dumps(r,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode())
    temp.replace(out)
    print(len(by),sum(map(len,by.values())),digest(out))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--vintage',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--rank-dir',type=Path,default=ROOT/'研究结果/DC30单源排序-20261204')
    a=p.parse_args();build(a.rank_dir,a.vintage,a.out)
