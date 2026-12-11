"""Export a local full-cohort capture request. This script does not fetch data, place orders or settle returns."""
import argparse
import datetime
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

try:
    from dc30.exit_policy import CURRENT_EXIT_CLOCK, EFFECTIVE_DATE, AFTERNOON_FROM, AFTERNOON_EXIT_CLOCK, TIMEZONE, first_bar_end, policy_for_exit_date
except ModuleNotFoundError as exc:
    if exc.name != 'dc30':
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    from dc30.exit_policy import CURRENT_EXIT_CLOCK, EFFECTIVE_DATE, AFTERNOON_FROM, AFTERNOON_EXIT_CLOCK, TIMEZONE, first_bar_end, policy_for_exit_date

SOURCE = 'njedu2023-prog/a-share-top3-data'
# The original comparison freeze identified its only upstream by commit, without a repo field.
LEGACY_SINGLE_SOURCE_HEAD = '4f2e677b933deda1ff67fe3229ca004b5172c9ed'
RANKS = ('promotion_score_rank', 'base_10_rank', 'tech_10_rank', 'base_1301_rank', 'tech_1301_rank', 'base_1019_rank', 'tech_1019_rank', 'tech_Uopen_rank')


def digest(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
        return h.hexdigest()


def read_json(path):
    with (gzip.open if path.suffix == '.gz' else open)(path, 'rt', encoding='utf-8-sig') as f:
        return json.load(f)


def capture_plan(planned_exit_date=None):
    clock = policy_for_exit_date(planned_exit_date) if planned_exit_date is not None else CURRENT_EXIT_CLOCK
    first = first_bar_end(clock)
    windows = ([[first + ':00','11:30:00'],['13:01:00','15:00:00']] if clock < '12:00'
               else [[first + ':00','15:00:00']])
    dayfiles = {
        'daily.csv': ['ts_code', 'trade_date', 'open', 'high', 'low', 'close', 'pre_close', 'vol', 'amount', 'pct_chg'],
        'stk_limit.csv': ['ts_code', 'trade_date', 'up_limit', 'down_limit'],
    }
    minutes = {'path': 'minute/1min/{ts_code}.csv',
               'fields': ['ts_code', 'trade_time', 'open', 'high', 'low', 'close', 'vol', 'amount'],
               'timestamp': 'Asia/Shanghai, one-minute bar END; use open of qualifying bar',
               'coverage': 'require each scheduled minute or explicit source evidence of no trading; never skip an unobserved earlier opportunity'}
    return {
        'scheduled_exit_clock': clock, 'effective_on_planned_exit_date': (EFFECTIVE_DATE if clock==CURRENT_EXIT_CLOCK else AFTERNOON_FROM if clock==AFTERNOON_EXIT_CLOCK else None),
        'session_calendar': {'timezone': TIMEZONE, 'T': None, 'U': planned_exit_date,
                             'resolve': 'T = first actual exchange session after D; U = first actual session after T. Confirm adjacency from this upstream. No presumed dates.'},
        'T': {'scope': 'entire D pool, fixed before observing T', 'daily_files': dayfiles,
              'opening': 'Collect official open plus limits and turnover. Open at upper limit or confirmed zero volume and zero amount = no-buy under the research rule; missing data = unknown. Daily open is a proxy, not a broker fill.'},
        'U': {'scope': 'entire D pool, including uncertain T entries, independently of U outcome',
              'daily_files': dayfiles, 'minute_file': minutes,
              'ending_stamp_intervals_inclusive': windows,
              'first_minute': f'Instruction at {clock}, use the {first} end-stamped bar open with positive volume, above down_limit, consistent with daily/bar range and limits',
              'price_reference': 'Keep actual T close and U pre_close for the return adjustment, and both daily limits to cross-check a uniquely inferred reference if pre_close is absent.'},
        'later_sessions': {'dates': None,
                           'scope': 'Carry unresolved codes. After a documented unavailable exit on U, archive every subsequent confirmed session until the first legally sellable minute can be established.',
                           'daily_files': dayfiles,'minute_file': minutes,
                           'ending_stamp_intervals_inclusive': [['09:31:00', '11:30:00'], ['13:01:00', '15:00:00']],
                           'opening': 'Capture official open separately plus opening minute. Archive full sessions to support downstream policy without guessing exit time.',
                           'price_reference': 'Retain daily close and next-session pre_close across every carry date.',
                           'missing_evidence': 'Missing file, price, bar or status leaves the earlier exit unknown. A later bar cannot confirm that an earlier sell was impossible.',
                           'effect': 'Acquisition specification only. Does not extend the current U-only settlement engine or assert any future fills.'},
    }


def export(path, d, audit_path=None, *, planned_exit_date=None):
    path = Path(path)
    if not re.fullmatch(r'\d{8}', d):
        raise ValueError('D must be YYYYMMDD')
    datetime.datetime.strptime(d, '%Y%m%d')
    if planned_exit_date is not None and planned_exit_date <= d:
        raise ValueError('planned exit date must follow signal date')
    source_hash = digest(path)
    if '.jsonl' in path.suffixes:
        if audit_path is None:
            raise ValueError('JSONL panel needs its source completeness audit')
        audit_path = Path(audit_path)
        audit = read_json(audit_path)
        meta = audit.get('input_manifest') or {}
        if meta.get('repository') != SOURCE or audit.get('sha256') != source_hash:
            raise ValueError('panel source or SHA mismatch')
        info = audit['dates'].get(d) or {}
        if info.get('pool_complete_under_snapshots') is not True:
            raise ValueError('panel D pool unverified')
        count = info['counts'].get('candidates', 0)
        with (gzip.open if path.suffix == '.gz' else open)(path, 'rt', encoding='utf8') as f:
            rows = []
            for line in f:
                if line.strip():
                    r = json.loads(line)
                    if r['date'] == d:
                        rows.append(r)
        ev = {'type':'complete_source_panel', 'audit_sha256':digest(audit_path), 'source_head':meta['head']}
    else:
        data = read_json(path)
        if data.get('D') != d or data.get('mode') != 'RESEARCH_COMPARISON_NOT_PRODUCTION':
            raise ValueError('wrong date or research freeze format')
        repo = data.get('source_repo')
        if not (repo == SOURCE or (repo is None and data.get('source_head') == LEGACY_SINGLE_SOURCE_HEAD)):
            raise ValueError('freeze upstream is not identified as the sole authorized source')
        count, rows = data['pool_size'], data['rows']
        ev = {'type':'full_research_rank_freeze', 'source_head':data['source_head']}
    if type(count) is not int or count < 0 or len(rows) != count:
        raise ValueError('incomplete whole-day pool')
    codes = []
    for r in rows:
        c = r['ts_code']
        if r.get('date') != d or not re.fullmatch(r'\d{6}\.(SH|SZ)', c):
            raise ValueError('mixed date or invalid exchange code')
        codes.append({'ts_code':c, 'name':r.get('name'), **{k:r[k] for k in RANKS if k in r}})
    if len({v['ts_code'] for v in codes}) != count:
        raise ValueError('duplicate code')
    if ev['type'] == 'full_research_rank_freeze':
        clock=data.get('profit_model_target_exit_clock') or data.get('target_exit_clock') or data.get('training_exit_clock')
        if clock not in (None, '10:00', '13:01', '10:19'):
            raise ValueError('unrecognized research target')
        # The captured members stay the same even for legacy-model orderings.
        suffixes={suffix for suffix in ('10','1301','1019') if any('base_'+suffix+'_rank' in r or 'tech_'+suffix+'_rank' in r for r in codes)}
        suffix=('10' if clock=='10:00' else clock.replace(':','')) if clock else next(iter(suffixes),'10')
        if count and suffixes!={suffix}:
            raise ValueError('exit-target metadata and research rank fields disagree')
        required=['promotion_score_rank','base_'+suffix+'_rank']
        for k in required:
            if any(k not in r for r in codes):
                raise ValueError('missing required ranking '+k)
    for k in RANKS:
        if any(k in r for r in codes):
            ranks = [r.get(k) for r in codes]
            if not all(type(x) is int for x in ranks) or set(ranks) != set(range(1,count+1)):
                raise ValueError('invalid or partial full-day ranking '+k)
    codes.sort(key=lambda r:r['ts_code'])
    return {'schema':'dc30.single-source.exit-watchlist.v2', 'D':d, 'source_repo':SOURCE,
            'purpose':'Full D-pool market-data capture only. No trade, upstream write or return estimate.',
            'input':{'file':path.name, 'sha256':source_hash, **ev}, 'pool_size':count,
            'codes':[r['ts_code'] for r in codes], 'members':codes, 'capture':capture_plan(planned_exit_date)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', required=True, type=Path)
    p.add_argument('--audit', type=Path, help='paired build_source_rank_panel completeness audit for JSONL')
    p.add_argument('--date', required=True)
    p.add_argument('--planned-exit-date', help='U from the verified upstream calendar when known. Omit for a current prospective capture plan.')
    p.add_argument('--out', required=True, type=Path)
    args = p.parse_args()
    data = export(args.input,args.date,args.audit,planned_exit_date=args.planned_exit_date)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    print(f"{args.date} | {data['pool_size']} codes | {args.out}")


if __name__ == '__main__':
    main()
