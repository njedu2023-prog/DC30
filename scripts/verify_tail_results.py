"""Independently rebuild top-two return, tail events, and daily hits from raw tables in SQLite."""
import argparse
import gzip,json,math,sqlite3
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RS=ROOT/'研究结果'
BASE=ROOT/'reports/20261204/tail-risk'
def load(p):
    with gzip.open(p,'rt',encoding='utf8') as f:
        return (json.loads(l) for l in f.readlines())
def audit(dir_,report):
    db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
    for n,path in [('a',RS/'DC30首板盈1至盈10-20261204/continuous_predictions.jsonl.gz'),('b',RS/'DC30条件盈利模型-20261204/predictions.jsonl.gz')]:
        db.execute(f'create table {n}(d text,c text,s real not null,primary key (d,c))')
        db.executemany(f'insert into {n} values (?,?,?)',((r['date'],r['ts_code'],r['order_score']) for r in load(path)))
    db.executescript('create table e(d text,c text,st text,net real,delay int,primary key (d,c)); create table p(d text,c text,p real,ready int,primary key (d,c));')
    def rows():
        for r in load(RS/'DC30首板-20261204/模拟交易.jsonl.gz'):
            st=r['status'];closed=st=='CLOSED' and r['exit_date']<=report['window'][1]
            if st=='CLOSED' and not closed:st='U_PENDING'
            yield r['date'],r['ts_code'],st,r['net_return'] if closed else None,int(bool(r.get('delay_sessions') or r.get('delay_minutes_in_session')))
    db.executemany('insert into e values(?,?,?,?,?)',rows())
    sql="""
    with j as(select e.*,p.p,p.ready,(a.s+b.s)*0.5 s from e join p using(d,c) join a using(d,c) join b using(d,c)),
    ranked as(select *,
       row_number() over(partition by d order by s desc,c) sr,
       row_number() over(partition by d order by p,c) ri,
       count(*) over(partition by d) n,
       rank() over(partition by d order by net desc) ret_rank
      from j),
    day as(select d,count(net) closed_n,
       min(case when st in ('CLOSED','T_OPEN_LIMIT_BROKE','T_ONE_PRICE_UP','T_SUSPENDED','T_DELISTED') then 1 else 0 end) complete,
       max(net) maxnet,
       case when min(ready)=1 and min(p)<max(p) and max(n)>=5 then max(case when ri=(4*n+4)/5 then p end) end cut
      from ranked group by d),
    marked as(select *,iif(sr<=2 and s>0,1,0) pick,
       iif(sr<=2 and s>0 and (?=1 or cut is null or p<cut),1,0) kept
      from ranked join day using(d)),
    results as(select d,max(complete) complete,
       iif(max(pick)=1 and max(maxnet)>0 and max(complete)=1,1,0) active,
       sum(iif(kept=1 and net is not null,1,0)) nc,
       sum(iif(kept=1 and net is not null and (net<=-.09 or delay=1),1,0)) bad,
       sum(iif(kept=1 and net is not null,net,0)) pnl,
       max(iif(kept=1 and net is not null and ret_rank<=(closed_n+4)/5,1,0)) strong,
       max(iif(kept=1 and ret_rank=1 and net is not null,1,0)) champ from marked group by d)
    select count(*) days,2*sum(complete) seats,sum(nc) closed,sum(bad) bad,
       sum(complete*pnl)/(2.0*sum(complete)) per_seat,sum(active) active,sum(active*strong) strong,sum(active*champ) champ from results
    """
    out={}
    for arm,f in [('baseline','risk'),('main','risk'),('core','risk-core')]:
        db.execute('delete from p')
        db.executemany('insert into p values(?,?,?,?)',((r['date'],r['ts_code'],r['p_bad'],int(r['ready'])) for r in load(dir_/(f+'.jsonl.gz'))))
        n=db.execute('select count(*) from a join b using(d,c) join e using(d,c) join p using(d,c)').fetchone()[0]
        if n!=report['pool_rows'] or any(db.execute(f'select count(*) from {tab}').fetchone()[0]!=n for tab in ['a','b','p','e']):
            raise ValueError('Universe mismatch')
        r=dict(db.execute(sql,(int(arm=='baseline'),)).fetchone());v=report['overall'][arm]
        expected=dict(days=v['all_days'],seats=v['reserved_seats'],closed=v['all_ticket_results']['closed'],bad=v['all_ticket_results']['bad_union'],
            per_seat=v['mean_net_per_reserved'],active=v['common_baseline_active_days'],strong=v['strong']['top_fifth']['hit_days'],champ=v['strong']['best']['hit_days'])
        if not all(math.isclose(r[k],x,rel_tol=0,abs_tol=1e-12) for k,x in expected.items()):raise ValueError((r,expected))
        out[arm]=r
    db.close()
    return dict(implementation='Independent SQL windows over two score archives, settled ledger and model risk scores',verified=out)
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--dir',type=Path,default=RS/'DC30尾部风险-20261204');ap.add_argument('--report',type=Path,default=BASE/'evaluation.json');ap.add_argument('--out',type=Path,default=BASE/'verification.json');a=ap.parse_args()
    a.out.write_text(json.dumps(audit(a.dir,json.loads(a.report.read_bytes())),indent=2,allow_nan=False)+'\n')
