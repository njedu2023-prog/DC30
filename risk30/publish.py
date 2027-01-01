"""DC30-only atomic Git Data publication from a clean Actions checkout."""
import datetime as dt
import json
import os
import subprocess
from pathlib import Path

from cascade.publish import ROOT, gh
from cascade.source import BJ
from .run import ALLOWED, PATH, load, require

PREFIX = 'docs/data/risk/'


def changes():
    raw = subprocess.check_output(['git', 'ls-files', '-moz', '--exclude-standard', '--', PREFIX])
    paths = sorted({p.decode() for p in raw.split(b'\0') if p})
    for path in paths:
        f = Path(path)
        require(path.startswith(PREFIX) and ALLOWED.fullmatch(path[len(PREFIX):])
                and f.is_file() and not f.is_symlink() and f.resolve().is_relative_to((PATH/'risk').resolve()),
                'unexpected risk publication path')
    return paths


def timely(paths, now):
    for path in paths:
        if path.startswith(PREFIX+'frozen/'):
            require(Path(path).stem == now.astimezone(BJ).strftime('%Y%m%d'), 'risk freeze missed D evening')


def publish():
    require(ROOT == 'njedu2023-prog/DC30' and os.environ.get('GITHUB_REPOSITORY') == ROOT
            and os.environ.get('GITHUB_REF') == 'refs/heads/main', 'wrong risk destination')
    paths = changes()
    if not paths:
        print('Risk ledger unchanged')
        return
    load(PATH/'risk')
    timely(paths, dt.datetime.now(BJ))
    current = subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip()
    parent = gh('GET','/git/ref/heads/main')['object']['sha']
    require(current == parent, 'concurrent publication, rebuild from fresh main')
    base = gh('GET','/git/commits/'+parent)['tree']['sha']
    entries = [dict(path=p, mode='100644', type='blob', content=Path(p).read_text('utf8')) for p in paths]
    tree = gh('POST','/git/trees', dict(base_tree=base, tree=entries))['sha']
    asof = json.loads((PATH/'risk/latest.json').read_bytes())['asof']
    commit = gh('POST','/git/commits', dict(parents=[parent], tree=tree,
        message='research: DC30 first-board risk ledger '+asof))['sha']
    timely(paths, dt.datetime.now(BJ))
    updated = gh('PATCH','/git/refs/heads/main',dict(sha=commit, force=False))
    require(updated['object']['sha'] == commit, 'risk publication readback failed')
    print('Risk data commit', commit)


if __name__ == '__main__':
    publish()
