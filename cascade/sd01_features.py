"""SD01 2026Q4. All transforms use only D and its observed 60-session prefix.

Preserve float32 rounding *before* ranking raw daily features. Minute ranks
are taken at float64 precision, then cast. Column order matches the fitted
three SD01 trees. Neither future prices nor any other model's scores enter.
"""
import csv
import io
import re

import numpy as np
import pandas as pd

from .source import Incomplete, PREFIX, rawkey, records, require

WIDTH = 413
MINUTE_WIDTH = 49
BAR = 'open high low close pre_close vol amount'.split()
TIMES = [f'{t//60:02d}:{t%60:02d}:00' for t in (*range(570, 691), *range(781, 901))]
ACTIVE = 'd_gap opens first last seal_ratio turnover log_amount vol_ratio5 amount_ratio5 bias5 bias10 kdj_j'.split()
DAILY = 'd_tr close_open low_open one_price vwap_ref close_vwap volume_shares price_level'.split()
KEYS = ACTIVE+DAILY

WINDOW = (
    "pre_ret5 pre_up5 pre_high5 pre_vol5 pre_range5 pre_down5 pre_avg_amount5 pre_amount_cv5 "
    "pre_ret20 pre_up20 pre_high20 pre_vol20 pre_range20 pre_down20 pre_avg_amount20 "
    "pre_amount_cv20 pre_ret60 pre_up60 pre_high60 pre_vol60 pre_range60 pre_down60 "
    "pre_avg_amount60 pre_amount_cv60 prev_day break_high20 range_expansion prior_gap20 "
    "prior_oc20 prior_min20 prior_max20 drawdown60 efficiency20 liquidity_cost20 "
    "vol_price_corr20 vol_at_low20 amount_acceleration short_long_vol beta20 corr_market20 "
    "idio20 beta60 corr_market60 idio60 "
).split()


def safe_ratio(x, y):
    x, y = np.broadcast_arrays(x, y)
    return np.divide(x, y, where=np.isfinite(y) & (y != 0), out=np.full(x.shape, np.nan))


def board_time(v):
    # Archive counts minutes since 09:30, including the 90-minute lunch break.
    return np.where(v >= 210, v-90, np.minimum(v, 120))


def stock_stats(frame, market):
    """frame is time × candidate × [open,high,low,close,reference,volume,amount]."""
    o, h, l, c, p, v, a = frame.T
    # .T presents stock × time in each field. All subsequent window axes are time.
    simple = c/p-1
    logret = np.log(c/p)
    gap = o/p-1
    amplitude = (h-l)/p
    if np.any((c[:, -1] <= 0) | (v[:, -1] <= 0)):
        raise ValueError('Invalid signal-day trade')
    out = dict(prev_day=simple[:, -2],
               amount_acceleration=safe_ratio(a[:, -6:-1].mean(1), a[:, -21:-6].mean(1))-1)
    for w in (5, 20, 60):
        window = slice(-w-1, -1)
        r = logret[:, window]
        sr = simple[:, window]
        am = a[:, window]
        # Convert each past high to the scale of the last pre-D close using reference-close links.
        relative_high = (h[:, window]/c[:, window])*np.exp(np.cumsum(r, 1)-r.sum(1)[:, None])
        out.update({f'pre_ret{w}': np.expm1(r.sum(1)),
                    f'pre_up{w}': np.where(np.isfinite(r).all(1), (r > 0).mean(1), np.nan),
                    f'pre_high{w}': 1/relative_high.max(1)-1,
                    f'pre_vol{w}': r.std(1), f'pre_down{w}': np.sqrt(np.minimum(0, r).__pow__(2).mean(1)),
                    f'pre_range{w}': amplitude[:, window].mean(1), f'pre_avg_amount{w}': np.log1p(am.mean(1)*1000),
                    f'pre_amount_cv{w}': safe_ratio(am.std(1), am.mean(1))})
        if w in (20, 60):
            bm = market[window]
            centered = bm-bm.mean()
            cov = ((sr-sr.mean(1)[:, None])*centered).mean(1)
            beta = safe_ratio(cov, bm.var())
            out.update({f'beta{w}': beta, f'corr_market{w}': safe_ratio(cov, bm.std()*sr.std(1)),
                        f'idio{w}': (sr-beta[:, None]*bm).std(1)})
        if w == 20:
            norm = np.log(am)
            corr = safe_ratio(((norm-norm.mean(1)[:, None])*(sr-sr.mean(1)[:, None])).mean(1), norm.std(1)*sr.std(1))
            out.update(break_high20=(1+simple[:, -1])/relative_high.max(1)-1,
                       range_expansion=safe_ratio(amplitude[:, -1], out['pre_range20']),
                       prior_gap20=gap[:, window].mean(1), prior_oc20=(c[:, window]/o[:, window]-1).mean(1),
                       prior_min20=sr.min(1), prior_max20=sr.max(1), efficiency20=safe_ratio(r.sum(1), np.abs(r).sum(1)),
                       liquidity_cost20=(np.abs(sr)/(am/1e5)).mean(1), vol_price_corr20=corr,
                       vol_at_low20=np.where(np.isfinite(sr).all(1), safe_ratio((am*(sr < 0)).sum(1), am.sum(1)), np.nan))
        if w == 60:
            series = np.column_stack((np.zeros(len(r)), np.cumsum(r, 1)))
            out['drawdown60'] = 1-np.exp((series-np.maximum.accumulate(series, 1)).min(1))
    out['short_long_vol'] = safe_ratio(out['pre_vol5'], out['pre_vol20'])
    return out


def extend(raw, hist, active):
    data = {k:v.astype(float) for k, v in zip(active+WINDOW, np.column_stack([raw, hist]).T, strict=True)}
    get = data.__getitem__
    x = get('seal_ratio')
    al = get('log_amount')
    with np.errstate(invalid='ignore', divide='ignore'):
        data.update(seal_value=np.log1p(x*np.expm1(al)), seal_float=x*get('turnover'),
              open_span=board_time(get('last'))-board_time(get('first')),
              float_proxy=al-np.log(get('turnover')), d_relative_gap=get('d_gap')-get('prior_gap20'),
              past_seal=x*np.exp(al-get('pre_avg_amount20')), break60=1.1*(1+get('pre_high60'))-1,
              relative_turnover=al-get('pre_avg_amount60'), recent_risk=get('pre_vol20')/get('pre_vol60'),
              amount_trend=get('pre_avg_amount5')-get('pre_avg_amount60'),
              price_trend=get('pre_ret20')-get('pre_ret5'), relative_strength=get('pre_ret60')/(get('pre_vol60')+.003),
              prior_skew=get('pre_down20')/(get('pre_vol20')+.0001),
              seal_to_risk=x/(get('pre_vol20')+.005), vwap_relative=get('close_vwap')/(get('pre_range20')+.001))
    a = np.column_stack(list(data.values())).astype(np.float32)
    a[~np.isfinite(a)] = np.nan
    return a, list(data)


def history(frames, bench):
    if len(frames) != 61 or len(bench) != 61:
        raise ValueError('需截至D的连续61个交易日')
    with np.errstate(invalid='ignore', divide='ignore'):
        v = stock_stats(np.stack(frames), np.array(bench))
    a = np.column_stack([v[k] for k in WINDOW]).astype('f4')
    a[~np.isfinite(a)] = np.nan
    return a


def from_rows(rows, today):
    data = []
    for r, values in zip(rows, today, strict=True):
        x = r['f']
        op, hi, lo, cl, ref, vol, amt = values
        if not all(np.isfinite(v) and v > 0 for v in [op, hi, lo, cl, ref, vol, amt]):
            raise ValueError('缺少 D 日行情')
        vwap = amt*10/vol
        if abs(np.log1p(amt*1000)-x['log_amount']) > 0.005 or not lo*.98 <= vwap <= hi*1.02: raise ValueError('D 日成交金额或成交量单位不一致')
        data.append([x[k] for k in ACTIVE]+[(hi-lo)/ref, cl/op-1, lo/op-1, float(hi == lo), vwap/ref-1, cl/vwap-1, np.log1p(vol*100), np.log(cl)])
    return np.array(data, dtype=np.float32)


def pct(x):
    """Centered midranks, with zero assigned to missing and singleton values."""
    a = np.asarray(x, float)
    ranks = pd.DataFrame(a).rank(method='average').to_numpy().reshape(a.shape)
    n = np.isfinite(a).sum(axis=0)
    return np.nan_to_num((2 * ranks - n - 1) / np.maximum(1, n - 1))


def factors(a):
    z = pct(np.array(a)[:, [4, 3, 6]])*np.array([-1., 1., 1.])
    return np.column_stack((z, np.round(z.mean(axis=1), 12)))


def cos(x, y):
    return float(x @ y/max(1e-12, np.linalg.norm(x)*np.linalg.norm(y)))


def pool_features(a):
    f = factors(a)
    a = np.asarray(a, float)
    state = {'log_n': np.log(len(a))}
    for j, k in enumerate(ACTIVE):
        g = a[:, j]
        g = g[np.isfinite(g)]
        if len(g):
            l, med, h = np.quantile(g, [.25, .5, .75])
        else:l, med, h = np.nan, np.nan, np.nan
        state[k+'_median'] = med
        if j in [3, 4, 5, 6, 8, 10]:
            state[k+'_iqr'] = h-l
    state.update(solid=(a[:, 1] == 0).mean(), sealed_early=(a[:, 3] < 30).mean(),
                 sealed_late=(a[:, 3] >= 270).mean(), up_gap=(a[:, 0] > .03).mean(),
                 share_max=np.exp(a[:, 6]-np.max(a[:, 6])).sum()**-1,
                 agreement_seal_last=cos(f[:, 0], f[:, 1]), agreement_amount_last=cos(f[:, 2], f[:, 1]),
                 agreement_amount_seal=cos(f[:, 2], f[:, 0]), dispersion_combo=np.std(f[:, 3]))
    return state


def daily_design(x, paths):
    """79 values, their 79 relative ranks, and 28 shared pool features."""
    a, keys = extend(x, paths, KEYS)
    env = pool_features(x[:, :12])
    pool = np.tile(list(env.values()), (len(a), 1))
    z = np.column_stack([a, pct(a), pool]).astype('f4')
    return z, keys+['pct_'+k for k in keys]+['pool_'+k for k in env]

TAPE = [
 'gap_up_freq', 'gap_up_body', 'gap_up_fade', 'gap_up_hold', 'gap_down_recover',
 'gap_body_opposition', 'gap_body_beta', 'gap_body_swing',
 'strong_count_rate', 'strong_next_gap', 'strong_next_body', 'strong_next_close', 'strong_next_loss',
 'wick_upper', 'wick_lower', 'wick_rejection', 'wick_next_return', 'wick_next_gap',
 'value_clv', 'value_clv_recent', 'volume_up_hold', 'volume_down_recover', 'volume_next_gap',
 'body_gap_disagreement'
]


def tape_features(frame):
    """61 sessions × stocks × [open, high, low, close, pre_close, vol, amount] -> float32 stocks × features."""
    f = np.asarray(frame)
    if f.ndim != 3 or f.shape[0] != 61 or f.shape[2] != 7:
        raise ValueError('expected [61,N,7]')
    raw = f[:60].astype(np.float64, copy=False)
    valid = np.isfinite(raw).all(axis=2) & (raw > 0).all(axis=2)
    valid &= (raw[:, :, 1] >= np.maximum(raw[:, :, 0], raw[:, :, 3])) & (raw[:, :, 2] <= np.minimum(raw[:, :, 0], raw[:, :, 3]))
    o, h, l, c, ref, vol, amount = np.moveaxis(np.where(valid[:, :, None], raw, np.nan), 2, 0)
    # Never divide unadjusted prices from different dates. pre_close is the trade-date reference.
    gap = (o/ref-1).clip(-.20, .20)
    body = (c/o-1).clip(-.20, .20)
    ret = (c/ref-1).clip(-.20, .20)
    span = np.maximum(h-l, .005*ref)
    up = (h-np.maximum(o, c))/span
    down = (np.minimum(o, c)-l)/span
    clv = (2*c-h-l)/span
    gap_up = valid & (gap >= .01)
    gap_down = valid & (gap <= -.01)
    strong = valid & (ret >= .04) & (body >= .02)
    rejection = valid & ((h-c)/ref >= .025) & (up >= .35)
    # Only adjacent calendar sessions qualify for continuation features.
    nxt = valid[:-1] & valid[1:]
    post_strong = nxt & strong[:-1]
    post_wick = nxt & rejection[:-1]
    def shrink(mask, v, prior=0., n0=4.):
        return (np.where(mask, v, 0.).sum(axis=0)+n0*prior)/(mask.sum(axis=0)+n0)
    def frequency(mask):
        return shrink(valid, mask, n0=0.001)
    def weighted_clv(k):
        a = np.nan_to_num(amount[-k:], nan=0.)
        return np.sum(a*np.nan_to_num(clv[-k:]), axis=0)/np.maximum(a.sum(axis=0), 1.e-12)
    # Amount expansions use the ten complete calendar rows immediately before each event.
    prior = np.lib.stride_tricks.sliding_window_view(amount, 10, axis=0)[:-1].mean(axis=2)
    volume = np.zeros_like(valid)
    volume[10:] = valid[10:] & (amount[10:] > 1.5*prior)
    vol_up = volume & (ret > 0)
    vol_down = volume & (ret < 0)
    vg = valid & (np.abs(gap) >= .005)
    g0 = gap-shrink(valid, gap, n0=.001)
    b0 = body-shrink(valid, body, n0=.001)
    beta = np.nansum(g0*b0, axis=0)/(.001+np.nansum(g0*g0, axis=0))
    parts = [
        frequency(gap_up), shrink(gap_up, body), shrink(gap_up, ret <= 0, .5), shrink(gap_up, clv),
        shrink(gap_down, body), shrink(vg, gap*body < 0, .5), beta,
        shrink(valid, (np.abs(gap)+np.abs(body)-np.abs(gap+body))*.5),
        frequency(strong), shrink(post_strong, gap[1:]), shrink(post_strong, body[1:]),
        shrink(post_strong, ret[1:]), shrink(post_strong, ret[1:] < 0, .5),
        shrink(valid, up, .20), shrink(valid, down, .20), frequency(rejection),
        shrink(post_wick, ret[1:]), shrink(post_wick, gap[1:]),
        weighted_clv(60), weighted_clv(20), shrink(vol_up, clv), shrink(vol_down, clv),
        shrink(nxt & volume[:-1], gap[1:]),
        shrink(nxt & (np.abs(body[:-1]) >= .015), body[:-1]*gap[1:] < 0, .5)
    ]
    out = np.column_stack(parts).astype('f4')
    out[valid.sum(axis=0) < 15] = np.nan
    require(out.shape == (f.shape[1], len(TAPE)) and not np.isinf(out).any(), 'SD01 日线特征无效')
    return out


def peer_bar(df):
    df = df[df.ts_code.str.fullmatch(r'(?:(?:000|001|002|003)\d{3}\.SZ|(?:600|601|603|605)\d{3}\.SH)')].sort_values('ts_code').set_index('ts_code')
    df = df[(df[['open', 'high', 'low', 'close', 'pre_close', 'vol', 'amount']] > 0).all(axis=1)]
    require(len(df) > 1000, 'SD01 主板行情不足')
    out = pd.DataFrame(index=df.index)
    out['ret'] = df.close/df.pre_close-1
    out['gap'] = df.open/df.pre_close-1
    out['oc'] = df.close/df.open-1
    out['amp'] = (df.high-df.low)/df.pre_close
    out['high'] = df.high/df.pre_close-1
    out['wick'] = (df.high-df.close)/df.pre_close
    out['ln'] = np.log1p(df.amount*1000)
    out['vv'] = df.close/(df.amount*10/df.vol)-1
    return out


def build_one(win, cs):
    """Find 12 peers using only the 20 prior sessions, then observe them at D."""
    if len(win) != 21:
        raise ValueError('要求连续 21 个开市日')
    prev = win[:-1]
    today = win[-1]
    cur = today.reindex(cs)
    require(np.isfinite(cur.values).all(), 'SD01 当日行情不齐')
    universe = sorted(set.intersection(*(set(a.index) for a in prev)))
    y = np.stack([a.ret.reindex(universe).to_numpy() for a in prev], 1)
    require(len(y) > 1000, 'SD01 同类股窗口不全')
    center = np.median(y, axis=0)
    def norm(x):
        v = x-center
        v -= v.mean(1)[:, None]
        return v/np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    hist = np.stack([a.reindex(cs).values for a in prev], axis=1)
    ret, gap, oc, amp, high, wick, ln, vv = hist.transpose(2, 0, 1)
    cor = norm(ret) @ norm(y).T
    loc = {c:i for i, c in enumerate(universe)}
    for i, c in enumerate(cs):
        if c in loc:
            cor[i, loc[c]] = -10
    # select directly from prior eligible stocks, even if a name has no D bar
    ids = np.argsort(-cor, axis=1, kind='stable')[:, :12]
    sim = np.take_along_axis(cor, ids, axis=1)
    peer = today.reindex(universe).values[ids]
    peer[~np.isfinite(sim[:, 0]), :, :] = np.nan
    a = peer[:, :, 0]
    b = peer[:, :, 1]
    z = peer[:, :, 2]
    def av(x):
        return x.mean(1)
    v = {'peer_sim': av(sim), 'peer_ret': av(a), 'peer_gap': av(b), 'peer_oc': av(z),
      'peer_big': av(np.where(np.isfinite(a), (a > .07)*1., np.nan)), 'peer_std': a.std(1),
      'peer_max': a.max(1), 'peer_liq': av(peer[:, :, 6]), 'ex_gap': cur.gap.values-av(b),
      'peer_pool': av(np.where(np.isfinite(sim), np.isin(np.array(universe)[ids], cs), np.nan))}
    for k, f in [('ret', ret), ('gap', gap), ('oc', oc), ('wick', wick), ('amp', amp), ('vv', vv)]:
        v[k+'_prev'] = f[:, -1]
        v[k+'_3d'] = av(f[:, -3:])
    v.update(ln_delta=cur.ln.values-ln[:, -1], ln_yday=ln[:, -1]-av(ln),
             vol_vs3=cur.ln.values-av(ln[:, -3:]), pressure=av((high > .096)*1.),
             bigdrop=av((ret < -.065)*1.), biggap=av((gap > .03)*1.),
             yesterday_dry=cur.gap.values+vv[:, -1], max_vol_ret=ret[np.arange(len(cs)), np.argmax(ln, 1)],
             ret_absorption=av(np.where(ret < 0, -ret, 0)*np.exp((ln-av(ln)[:, None]).clip(-4, 4))))
    return np.column_stack(list(v.values())).astype('f4'), list(v)


def design(x, peer, path):
    """Append peer and prior-path features to the raw D block."""
    # Individual histories, related securities selected before D, relative gaps, seal stability.
    r = pct(np.column_stack([peer, path]))
    h = x[:, 79:158]
    s = h[:, 4]
    v = h[:, 31]
    late = h[:, 3]
    size = h[:, 6]
    over = h[:, 5]
    prs = pct(peer[:, 1])
    lead = pct(x[:, 0])-prs
    extra = np.column_stack([s*late, v*s, v*late, size*over, (late-s+size)*v,
              peer[:, 1]*x[:, 6], (peer[:, 2]-peer[:, 3])*v, lead, lead*v, lead*size,
              peer[:, 0]*peer[:, 1], h[:, 16]*over, h[:, 17]*v, h[:, 9]*peer[:, 1],
              h[:, 52]*h[:, 17], h[:, 39]*h[:, 0], h[:, 63]*late, s*over, late*prs])
    return np.column_stack([x, peer, path, r, extra]).astype('f4')


def minute_features(v, u):
    """Compute 49 D features on 241 bars including the opening auction."""
    o, h, l, c, vol, amt = v.T
    t = np.arange(len(c))
    trade = vol > 0
    # Only a traded minute can change the close state. Preserve zero-volume time in durations.
    index = np.maximum.accumulate(np.where(trade, t, -1))
    p = np.where(index >= 0, c[index], o[np.argmax(trade)])
    touch = int(np.argmax(trade & (h == u)))
    seal = int(np.argmax(trade & (c == u)))
    under = (p < u) & (index >= 0)
    last = 1+int(np.max(np.where(under | (index < 0), t, -1)))
    require(p[-1] == u and touch <= seal <= last, 'SD01 封板状态异常')
    w = amt/amt.sum()
    dv = vol/vol.sum()
    vr = (u-p)/u
    inside = t > seal
    off = inside & under
    opened = inside & trade & (l < u)
    breaks = np.where(np.diff(off.astype(int), prepend=0) == 1)[0]
    repairs = np.where(np.diff(off.astype(int), prepend=0) == -1)[0]
    require(len(breaks) == len(repairs), 'SD01 回封状态异常')
    n = len(breaks)
    durations = repairs-breaks
    dip = np.where(opened, 1-l/u, 0.)
    late = t > 210
    pre = w[:touch]
    move = np.diff(p, prepend=o[np.argmax(trade)])/u
    val = dict(
      A_首触序号=touch, A_首次封收序号=seal, A_首触至封收=seal-touch,
      A_首触前成交占比=pre.sum(), A_首触前集中度=(pre @ pre)/max(1e-12, pre.sum()**2),
      A_首触前五分钟占比=w[max(0, touch-5):touch].sum(), A_首触分钟占比=w[touch],
      A_触板前最大分钟占比=pre.max(initial=0.), A_触板前回落量=w[:touch] @ (move[:touch] < 0),
      A_触板前累计回撤=np.maximum(-move[:touch], 0).sum(),
      A_封收前五分钟涨幅=(u-p[max(0, seal-5)])/u if seal else (u-o[0])/u,
      B_收离次数=n, B_收离分钟=off.sum(), B_收离最长时长=durations.max(initial=0),
      B_触及板下分钟=opened.sum(), B_收离段成交占比=w[off].sum(),
      B_封收后板下分钟成交占比=w[opened].sum(), B_回封分钟成交占比=w[repairs].sum(),
      B_封收后最大回撤=dip.max(), B_离板累计深度=vr[off].sum(),
      B_板下成交加权深度=w @ dip, B_同分钟回板数=(opened & ~under).sum(),
      B_最后一段离板时长=durations[-1] if n else 0,
      C_最后封收序号=last, C_首封到末封=last-seal,
      C_末封后成交占比=w[last+1:].sum(), C_末封后日内相对速度=240*w[last+1:].sum()/max(1, 240-last),
      C_末封后峰值占比=w[last+1:].max(initial=0.), C_末封后五分钟占比=w[last+1:last+6].sum(),
      C_末封后有量分钟比=trade[last+1:].sum()/max(1, 240-last), C_末封当分钟占比=w[last],
      C_纯板价分钟成交占比=w[trade & (l == u)].sum(), C_尾盘半小时成交占比=w[late].sum(),
      C_末十分钟占比=w[-10:].sum(), C_收盘集合时段占比=w[-3:].sum(), C_尾盘离板分钟=under[late].sum(),
      C_尾盘相对抬升=vr[210], C_最后三十分钟板下量=w[late & (l < u)].sum(),
      D_全天集中度=w @ w, D_全天最大分钟占比=w.max(), D_前五分钟占比=w[:6].sum(),
      D_午后成交占比=w[121:].sum(), D_价格路径总长=abs(move).sum(), D_价格波动=np.sqrt(move @ move),
      D_收盘相对均价=1-amt.sum()/vol.sum()/u, D_下行分钟量占比=dv[move < 0].sum(),
      D_上行分钟量占比=dv[move > 0].sum(), D_午间价差=vr[120], D_前半小时距板=vr[30])
    require(len(val) == MINUTE_WIDTH and np.isfinite(list(val.values())).all(), 'SD01 分钟特征无效')
    return list(val.values())


def _valid_minutes(payload, d, code, today):
    """Unavailable or inconsistent D tape stays missing for this stock only."""
    if not payload:
        return None
    try:
        bars = sorted(records(payload), key=lambda r: r['trade_time'])
        prefix = f'{d[:4]}-{d[4:6]}-{d[6:]} '
        if [r['trade_time'] for r in bars] != [prefix + t for t in TIMES]:
            return None
        if any(r['ts_code'] != code for r in bars):
            return None
        v = np.array([[r[k] for k in ('open', 'high', 'low', 'close', 'vol', 'amount')]
                      for r in bars], float)
    except (KeyError, TypeError, ValueError, csv.Error):
        return None
    tr = v[:, 4] > 0
    if not tr.any() or not np.isfinite(v).all() or (v[:, 4:] < 0).any():
        return None
    o, h, l, c, _, _ = v[tr].T
    # source.candidates already proved D.close == upper_limit.
    op, hi, lo, cap, _, vol, amount = today
    if (o[0], h.max(), l.min(), c[-1]) != (op, hi, lo, cap) or hi != cap:
        return None
    if not ((l > 0) & (l <= o) & (l <= c) & (h >= o) & (h >= c)).all():
        return None
    if abs(v[:, 4].sum() / (vol*100) - 1) > .001 or abs(v[:, 5].sum() / (amount*1000) - 1) > .001:
        return None
    return minute_features(v, cap)


def _minutes(source, archive, d, codes, today):
    raw = np.full((len(codes), MINUTE_WIDTH), np.nan)
    for i, code in enumerate(codes):
        for repo, root in ((source, f'data/raw/{d[:4]}/{d}'), (archive, f'{PREFIX}/sessions/{d}')):
            key = f'{root}/minute/1min/{code}.csv'
            if key not in repo.index:
                continue
            payload = repo.read(key)
            values = _valid_minutes(payload, d, code, today[i])
            if values is not None:
                raw[i] = values
                break
    # Missing raw bars stay NaN, missing within-pool percentile is neutral.
    return np.column_stack([raw, pct(raw)]).astype('f4')


def _market(source, day, codes):
    payload = source.read(rawkey(day, 'daily'))
    require(payload, f'SD01 缺日线 {day}')
    df = pd.read_csv(io.BytesIO(payload), dtype={'trade_date': str}, float_precision='round_trip')
    require(df.ts_code.is_unique and df.ts_code.notna().all() and (df.trade_date == day).all(),
            f'SD01 日线日期或股票代码异常 {day}')
    valid = (df[BAR[:6]] > 0).all(axis=1) & (df.high >= df[['open', 'close']].max(axis=1)) & (
            df.low <= df[['open', 'close']].min(axis=1))
    require(valid.sum() >= 1000, f'SD01 缺全市场行情 {day}')
    market = float(np.median((df.close[valid] / df.pre_close[valid] - 1).to_numpy()))
    data = df.loc[valid].set_index('ts_code').reindex(codes)[BAR].to_numpy(float, copy=True)
    data[data[:, 6] <= 0, 6] = np.nan
    return data, market, df


def _window(source, archive, d):
    days = sorted(k.split('/')[3] for k in source.index
                  if re.fullmatch(r'data/raw/[0-9]{4}/[0-9]{8}/daily\.csv', k)
                  and k.split('/')[3] <= d)[-61:]
    require(len(days) == 61 and len(set(days)) == 61 and days[-1] == d, 'SD01 缺少截至 D 日的 61 日日线')
    # New cohorts have an authoritative 120-session SSE calendar. In particular,
    # never substitute a 62nd, earlier session for an absent recent daily file.
    if f'{PREFIX}/window_calendar/{d}.json' in archive.index:
        calendar = archive.record('window_calendar', d)
        require(calendar and (calendar.get('schema'), calendar.get('D'),
                calendar.get('provider'), calendar.get('exchange')) ==
                ('dc30.window-calendar.v1', d, 'trade_cal', 'SSE'),
                'SD01 历史交易日历元数据不符')
        sessions = calendar['sessions']
        require(61 <= len(sessions) <= 120 and sessions == sorted(set(sessions))
                and sessions[-61:] == days, 'SD01 日线与最近 61 个交易日不符')
    # Verify all published session flags without looking at later D archives.
    for key in archive.index:
        if not re.fullmatch(PREFIX+r'/calendar/[0-9]{8}\.json', key):
            continue
        date = key.split('/')[-1][:8]
        if days[0] <= date <= d:
            for item in archive.record('calendar', date)['days']:
                session = item['cal_date']
                if days[0] <= session <= d:
                    require((session in days) == (str(item['is_open']) == '1'),
                            f'SD01 日线与交易日历不符 {session}')
    return days


def build(source, archive, d, candidates):
    """Return 413 frozen D inputs per eligible stock, with no rank preselection."""
    require(isinstance(d, str) and re.fullmatch('[0-9]{8}', d), 'SD01 日期格式错误')
    rows = sorted(candidates, key=lambda row: row['ts_code'])
    codes = [row['ts_code'] for row in rows]
    pool = archive.record('pools', d)
    require(pool and pool.get('complete') is True and pool.get('D') == d
            and sorted(pool.get('codes', [])) == codes and pool.get('unresolved') == []
            and len(set(codes)) == len(rows) and all(r['date'] == d for r in rows),
            'SD01 需要经核对的完整 D 日首板池')
    if not rows:
        return {}
    try:
        frames, bench, peer_bars = [], [], []
        for i, day in enumerate(_window(source, archive, d)):
            data, center, df = _market(source, day, codes)
            frames.append(data)
            bench.append(center)
            if i >= 40:
                peer_bars.append(peer_bar(df))
        today = frames[-1]
        require(np.isfinite(today).all(), 'SD01 缺当日价格或成交额')
        # Daily columns 0..185. Missing history stays NaN for suspensions and
        # recent listings, including when a small pool has no full 60-day member.
        raw = from_rows(rows, today)
        hist = history(frames, bench)
        daily, _ = daily_design(raw, hist)
        # Columns 186..314 concatenate prior peer/path observations, their
        # within-pool ranks and the fitted 19 cross terms.
        peers, _ = build_one(peer_bars, codes)
        tape = tape_features(np.stack(frames))
        x = design(daily, peers, tape)
        # Columns 315..363 are minute features. Columns 364..412 are their ranks.
        m = _minutes(source, archive, d, codes, today)
        matrix = np.column_stack((x, m)).astype('f4', copy=False)
        require(matrix.shape == (len(codes), WIDTH) and not np.isinf(matrix).any(),
                'SD01 输入维度或数值不符')
        return dict(zip(codes, matrix, strict=True))
    except Incomplete:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise Incomplete(f'SD01 输入未齐 {d} {error}') from error
