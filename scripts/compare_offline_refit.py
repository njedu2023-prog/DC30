"""Compare two already-frozen offline DC30 walk-forwards on one roster and one exit ledger.

Run: python3 -B scripts/compare_offline_refit.py --help
Input files are never modified. All stored returns and confidence limits are fractions.
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import gzip
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import fmean, median

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / '研究结果' / 'DC30五年离线技术版-20261204'
NEW = ROOT / '研究结果' / 'DC30补齐数据重训-20261204' / 'retrained'
ARMS = {**{f'rank_{i}': (i-1, i) for i in range(1, 11)}, 'equal_top2': (0, 2), 'equal_top10': (0, 10)}


def check(condition, msg):
    if not condition:
        raise ValueError(str(msg))


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1048576), b''):
            h.update(b)
    return h.hexdigest()


def lines(path):
    with (gzip.open if path.suffix == '.gz' else open)(path, 'rt', encoding='utf-8') as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def finite(x):
    return type(x) in (float, int) and math.isfinite(x)


def label(row, asof):
    o = row['outcome']
    ret, known, fill = row['eventual_slot_return'], row['eventual_known_date'], o['filled']
    if ret is None:
        check(known is None, ('known date without return', row['date'], row['ts_code']))
        return None, fill
    check(finite(ret) and ret >= -1 and known and known > row['date'], ('invalid outcome', row['date'], row['ts_code']))
    if fill is False:
        check(ret == 0 and known == o['T'] and not row['eventual_exit_date'], 'invalid unfilled seat')
    else:
        check(fill is True and row['eventual_exit_date'] == known and known >= o['U'], 'invalid closed seat')
    return (ret if known <= asof else None), fill


def load_feature_masks(path, cols):
    out = {}
    for r in lines(path):
        k = r['date'], r['ts_code']
        check(k not in out and set(cols).issubset(r['f']), ('duplicate key or missing column', k))
        v = [r['f'][c] for c in cols]
        check(all(x is None or finite(x) for x in v), ('non-numeric feature', k))
        out[k] = sum(1 << i for i, x in enumerate(v) if x is not None)
    return out


def feature_stats(ds, pool, old, new, cols):
    full = (1 << len(cols))-1
    result = {'input_days': len(ds), 'input_rows': sum(len(pool[d]) for d in ds)}
    for ver, masks in [('old', old), ('new', new)]:
        counts = [sum(masks[d,c] == full for c in pool[d]) for d in ds]
        n = sum(counts)
        result[ver] = dict(complete_candidates=n, complete_share=n/result['input_rows'] if ds else None,
                           days_with_any_complete=sum(v > 0 for v in counts),
                           days_with_entire_pool_complete=sum(v == len(pool[d]) for v,d in zip(counts,ds)),
                           feature_observed={col: sum(bool(masks[d,c] & (1 << i)) for d in ds for c in pool[d])
                                             for i,col in enumerate(cols)})
    result['gained_complete'] = sum(old[d,c] != full and new[d,c] == full for d in ds for c in pool[d])
    result['lost_complete'] = sum(old[d,c] == full and new[d,c] != full for d in ds for c in pool[d])
    return result


def unique_by_date(path):
    out = {}
    for row in lines(path):
        d = row['D']
        check(d not in out, ('duplicate ranking or schedule date', path, d))
        out[d] = row
    return out


def verified_arm(directory, outcomes_sha, cols, pools, returns, executed, calendar):
    paths = {n: directory/n for n in ('backtest.json','features.jsonl.gz','full-rankings.jsonl.gz','schedule-actual-exit.jsonl')}
    hashes = {k: digest(v) for k,v in paths.items()}
    b = json.loads(paths['backtest.json'].read_bytes())
    check(b['features_sha256'] == hashes['features.jsonl.gz'] and b['rank_file_sha256'] == hashes['full-rankings.jsonl.gz']
          and b['outcomes_sha256'] == outcomes_sha and b['model_columns'] == cols, ('archived fingerprints', directory))
    check(math.isclose(b['round_trip_cost'], .0045) and b['input_rows'] == len(returns) and b['input_dates'] == len(pools), 'archive contract')
    ranks = unique_by_date(paths['full-rankings.jsonl.gz'])
    schedule = unique_by_date(paths['schedule-actual-exit.jsonl'])
    check(ranks.keys() == schedule.keys() and len(ranks) == b['scored_dates'], 'scored-date mismatch')
    for d, lists in ranks.items():
        p, promo, s = lists['profit'], lists['promotion'], schedule[d]
        check(len(p) == len(promo) == len(pools[d]) == s['pool_size'] and set(p) == set(promo) == pools[d], ('pool mismatch', d))
        check((s['T'],s['U']) == calendar[d] and len(s['seats']) == len(p[:2]), ('mismatched top two or calendar',d))
        for i,seat in enumerate(s['seats']):
            c = p[i]
            ret, fill = returns[d,c]
            check((seat['rank'],seat['code'],seat['filled']) == (i+1,c,fill), ('seat vs rank or label',d,c))
            check(seat['slot_return'] == ret, ('seat vs outcome return',d,c))
            check((seat.get('exit_date'),seat.get('exit_time'),seat.get('exit_price'),seat.get('entry_price')) == executed[d,c],
                  ('actual schedule vs dated entry and exit observations',d,c))
    return ranks, hashes


def quantile(sorted_values, q):
    i = (len(sorted_values)-1)*q
    z = int(i)
    return sorted_values[z] + (sorted_values[min(z+1,len(sorted_values)-1)]-sorted_values[z])*(i-z)


def boot_ci(pairs, *, size, reps, seed):
    """Circular moving blocks on all calendar signal dates, keeping old/new paired; ratio of totals."""
    n = len(pairs)
    if not n or sum(b for _,b in pairs) == 0:
        return {'low':None,'high':None,'valid_replicates':0}
    g = random.Random(seed)
    a, b = [0.], [0]
    for x,y in pairs+pairs:
        a.append(a[-1]+x)
        b.append(b[-1]+y)
    size = min(size, n)
    whole, tail = divmod(n,size)
    vals = []
    for _ in range(reps):
        den, num = 0, 0.
        for j in range(whole + bool(tail)):
            i = g.randrange(n)
            k = size if j < whole else tail
            num += a[i+k]-a[i]
            den += b[i+k]-b[i]
        if den:
            vals.append(num/den)
    vals.sort()
    return {'low':quantile(vals,.025) if vals else None,'high':quantile(vals,.975) if vals else None,
            'valid_replicates':len(vals)}


@dataclass(frozen=True)
class Comparison:
    matured: bool
    n: int
    old: tuple
    new: tuple
    paired: bool
    delta: float | None
    old_sum: float | None
    new_sum: float | None
    full_old: float | None
    full_new: float | None


def compare_day(old, new, rets, width, matured):
    """Equal slots. Common names cancel even where their own absolute return is not observable."""
    so, sn = set(old), set(new)
    check(len(so)==len(old)==len(sn)==len(new) and len(old)<=width,'inconsistent slice')
    lo, ln = tuple(c for c in old if c not in sn), tuple(c for c in new if c not in so)
    known = matured and all(rets[c] is not None for c in lo+ln)
    full = matured and all(rets[c] is not None for c in so | sn)
    x,y = (sum(rets[c] for c in lo),sum(rets[c] for c in ln)) if known else (None,None)
    return Comparison(matured,len(old),lo,ln,known,(y-x)/width if known else None,x,y,
                      math.fsum(rets[c] for c in old)/width if full else None,
                      math.fsum(rets[c] for c in new)/width if full else None)


def summarize(cs, width, reps, size, seed, with_ci):
    avail = [c for c in cs if c.n]
    changed = [c for c in avail if c.old]
    swaps = [c for c in changed if c.paired]
    all_paired = [c for c in avail if c.paired]
    gross = [c for c in avail if c.full_new is not None]
    k = sum(len(c.old) for c in swaps)
    os = sum(c.old_sum for c in swaps)
    ns = sum(c.new_sum for c in swaps)
    r = dict(nominal_slots=width, scored_days=len(cs),rank_present_days=len(avail),
             matured_rank_present_days=sum(c.matured for c in avail),
             changed_membership_days=len(changed),changed_immature_days=sum(not c.matured for c in changed),
             changed_unknown_among_matured=sum(c.matured and not c.paired for c in changed),
             paired_changed_days=len(swaps),paired_replaced_stocks_per_version=k,
             removed_old_mean_per_replaced_stock=os/k if k else None,added_new_mean_per_replaced_stock=ns/k if k else None,
             delta_per_replaced_stock=(ns-os)/k if k else None,
             delta_per_nominal_seat_on_changed_days=fmean(c.delta for c in swaps) if swaps else None,
             changed_day_win_tie_loss=dict(wins=sum(c.delta>1e-12 for c in swaps),ties=sum(abs(c.delta)<=1e-12 for c in swaps),
                                         losses=sum(c.delta< -1e-12 for c in swaps)),
             all_distinguishable_days=len(all_paired),delta_per_nominal_seat_all_distinguishable_days=fmean(c.delta for c in all_paired) if all_paired else None,
             both_whole_baskets_known_days=len(gross),old_whole_basket_mean=fmean(c.full_old for c in gross) if gross else None,
             new_whole_basket_mean=fmean(c.full_new for c in gross) if gross else None)
    if with_ci:
        masks = {'changed_days':[(c.delta,1) if c.n and c.old and c.paired else (0.,0) for c in cs],
                 'all_distinguishable_days':[(c.delta,1) if c.n and c.paired else (0.,0) for c in cs],
                 'per_replaced_stock':[(c.new_sum-c.old_sum,len(c.old)) if c.n and c.old and c.paired else (0.,0) for c in cs]}
        r['ci95']={name:boot_ci(v,size=size,reps=reps,seed=seed) for name,v in masks.items()}
    return r


def rank_stats(ds, rnk, returns):
    by_rank={}
    for j in range(10):
        pairs=[(d,rnk[d]['profit'][j]) for d in ds if len(rnk[d]['profit'])>j]
        rr=[returns[k] for k in pairs]
        known=[r for r,f in rr if r is not None]
        closed=[r for r,f in rr if f is True and r is not None]
        by_rank[str(j+1)]=dict(rank_present=len(rr),closed=len(closed),closed_median=median(closed) if closed else None,
            closed_mean=fmean(closed) if closed else None,closed_win_rate=fmean(r>0 for r in closed) if closed else None,
            confirmed_nonfills=sum(f is False and r is not None for r,f in rr),unsettled_or_unknown=len(rr)-len(known),
            known_seat_mean=fmean(known) if known else None)
    return by_rank


def run(old, new, outcomes, asof, reps, size, seed):
    osig = digest(outcomes)
    cols = json.loads((old/'backtest.json').read_bytes())['model_columns']
    check(len(cols)==len(set(cols))==20 and size>0 and reps>0, 'invalid design')
    om,nm = (load_feature_masks(x/'features.jsonl.gz',cols) for x in (old,new))
    pool,ret,executed,cal = defaultdict(set),{},{},{}
    for row in lines(outcomes):
        d,c = k = row['date'],row['ts_code']
        check(k not in ret and d<=asof,('date range or duplicate', k))
        pool[d].add(c)
        ret[k]=label(row,asof)
        executed[k]=(row['eventual_exit_date'],row['eventual_exit_time'],row['eventual_exit_price'],row['outcome']['entry_price'])
        dates=(row['outcome']['T'],row['outcome']['U'])
        check(d<dates[0]<dates[1] and cal.setdefault(d,dates)==dates,('trading dates',d))
    check(om.keys()==nm.keys()==ret.keys() and max(pool)==asof,'feature and ledger keys or as-of mismatch')
    ro,oh=verified_arm(old,osig,cols,pool,ret,executed,cal)
    rn,nh=verified_arm(new,osig,cols,pool,ret,executed,cal)
    check(ro.keys()==rn.keys(),'two runs disagree on which days are scored')
    days=sorted(ro)
    samples={arm:[] for arm in ARMS}
    for d in days:
        r0,r1=ro[d]['profit'],rn[d]['profit']
        rd={c:ret[d,c][0] for c in r0}
        for arm,(lo,hi) in ARMS.items():
            samples[arm].append(compare_day(r0[lo:hi],r1[lo:hi],rd,hi-lo,cal[d][1]<=asof))
    def report(y):
        ids=[i for i,d in enumerate(days) if not y or d.startswith(y)]
        sds=[days[i] for i in ids]
        ds=sorted(d for d in pool if not y or d.startswith(y))
        return dict(
            coverage=feature_stats(ds,pool,om,nm,cols),
            ranking_changes=dict(scored_days=len(ids),profit_full_order_changed=sum(ro[d]['profit']!=rn[d]['profit'] for d in sds),
                promotion_full_order_changed=sum(ro[d]['promotion']!=rn[d]['promotion'] for d in sds),
                top2_order_changed=sum(ro[d]['profit'][:2]!=rn[d]['profit'][:2] for d in sds),
                top2_membership_changed=sum(set(ro[d]['profit'][:2])!=set(rn[d]['profit'][:2]) for d in sds),
                top10_order_changed=sum(ro[d]['profit'][:10]!=rn[d]['profit'][:10] for d in sds),
                top10_membership_changed=sum(set(ro[d]['profit'][:10])!=set(rn[d]['profit'][:10]) for d in sds)),
            paired={arm:summarize([samples[arm][i] for i in ids],hi-lo,reps,size,seed,True)
                    for arm,(lo,hi) in ARMS.items()},
            realized_per_rank={'old':rank_stats(sds,ro,ret),'new':rank_stats(sds,rn,ret)})
    return dict(schema='DC30.offline_refit_comparison.v1',asof=asof,units='fraction, e.g. 0.01 = 1 percentage point of return',
        source={'old':{'dir':old.name,'sha256':oh},'new':{'dir':new.name,'sha256':nh},'shared_outcomes':{'name':outcomes.name,'sha256':osig}},
        model_columns=cols,
        protocol=dict(coverage='20 个 D 特征均非空且为有限数，分别报告至少一只全齐与全池每只全齐的日数，包含热身期。',
            ranks='两版须有相同逐日全候选池、打分日及标签 SHA。逐项将旧、新前二排程核对同一份实际退出标签。其余名次取对应全榜代码、同一标签。',
            label='T 开盘模拟买入后，在 U 起首个有证据的卖出价格结算，净率已扣每笔买入名义金额 0.45%。已确认未成交为零，未到期或无法核实为空。部分延迟路径的缺失交易日不能证明更早卖出一定不可能。非券商成交。',
            pairing='同 D 同名义席位比较，固定分母 1、2 或 10，缺少候选的篮子空席为现金，单一名次不存在时跳过。只在 U 已到数据截止日且所有换入、换出股票均已知时纳入。共有股票抵消，单列两篮子都完整的日期与各自净率。',
            effects='差=新版减旧版。换股日口径只看成员不同的可辨日。每只替换票的差按实际替换数加权。全部可辨日期口径同时纳入相同组合的零差日。名次中位数仅统计已买且已结算，未买与未结均剔除。',
            boot=f'{reps} 次配对循环移动块自助法，块长 {size} 个连续已打分 D，固定种子 {seed}。每次连同无换股、待结及不可比日一起抽样，再按相同规则计算分子与分母。区间为 2.5% 与 97.5% 分位，未校正多重比较。总体与各年度分别在相应已打分日期内抽样，各席位均给区间。',
            limitations='比较同一历史样本上的数据补齐加重训整体变化，不能拆解因果；回放未模拟容量、资金复利，也不是独立实盘或全新样本外验证。'),
        recorded_days=[min(pool),max(pool)],scored_days=[days[0],days[-1]],overall=report(None),
        by_year={y:report(y) for y in sorted({d[:4] for d in pool})})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--old',type=Path,default=OLD)
    p.add_argument('--new',type=Path,default=NEW)
    p.add_argument('--outcomes',type=Path,default=OLD/'outcomes.jsonl.gz')
    p.add_argument('--out',type=Path,help='Defaults to NEW/old-new-comparison.json')
    p.add_argument('--asof',default='20261204')
    p.add_argument('--reps',type=int,default=5000)
    p.add_argument('--block-size',type=int,default=20)
    p.add_argument('--seed',type=int,default=20261206)
    a=p.parse_args(); r=run(a.old,a.new,a.outcomes,a.asof,a.reps,a.block_size,a.seed)
    dest=a.out or a.new/'old-new-comparison.json'
    tmp=dest.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    tmp.replace(dest)
    print(dest,r['overall']['ranking_changes'],flush=True)


if __name__=='__main__':
    main()
