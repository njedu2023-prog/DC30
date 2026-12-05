import datetime as dt
import math
import unittest

from scripts.dclose_technicals import MA_WINDOWS, compute_dclose


def make(n=64):
    start=dt.date(2024,1,2)
    return [dict(ts_code='000001.SZ',trade_date=(start+dt.timedelta(days=i)).strftime('%Y%m%d'),
                 open=10.+i,close=10.+i,high=11.+i,low=9.+i,pre_close=9.+i,vol=100.+i,amount=1000+3*i) for i in range(n)]


class DCloseTechnicals(unittest.TestCase):
    def test_mas_bias_ratios_and_market_shares(self):
        rows=make(60);rows[-1].update(vol=20000,amount=35000)
        r=compute_dclose(rows,rows[-1]['trade_date'],pool_vol=100000,pool_amount=100000)
        for n in MA_WINDOWS:
            ma=sum(x['close'] for x in rows[-n:])/n
            self.assertEqual(r[f'ma{n}'],ma);self.assertAlmostEqual(r[f'bias{n}'],69/ma-1)
        for n in (5,20):
            for k in ('vol','amount'):
                self.assertAlmostEqual(r[f'{k}_ratio{n}'],rows[-1][k]/(sum(x[k] for x in rows[-n-1:-1])/n))
        self.assertEqual((r['vol_share'],r['amount_share']),(.2,.35));self.assertIsNone(r['large_order_net_volume'])
        self.assertEqual(r['price_adjustments'],0); self.assertEqual(r['price_bars'],60)

    def test_macd_matches_independent_closed_form_for_linear_price(self):
        rows=make(64);r=compute_dclose(rows,rows[-1]['trade_date']);end=len(rows)-1
        def ema(period,t):
            a=2/(period+1);return 10+t-(1-a)/a*(1-(1-a)**t)
        def dif(t):return ema(12,t)-ema(26,t)
        dea=sum(.2*.8**(end-i)*dif(i) for i in range(end+1));c=rows[-1]['close']
        self.assertAlmostEqual(r['macd_dif_pct'],dif(end)/c)
        self.assertAlmostEqual(r['macd_dea_pct'],dea/c)
        self.assertAlmostEqual(r['macd_hist_pct'],2*(dif(end)-dea)/c)

    def test_kdj_initialization_flat_range_and_missing_midseries_high(self):
        rows=make(9);r=compute_dclose(rows,rows[-1]['trade_date']); k=(2*50+90)/3; d=(2*50+k)/3
        self.assertAlmostEqual(r['kdj_k'],k);self.assertAlmostEqual(r['kdj_d'],d);self.assertAlmostEqual(r['kdj_j'],3*k-2*d)
        flat=[{**a,**{z:12 for z in ('open','high','low','close','pre_close')}} for a in make(64)]
        flat_result=compute_dclose(flat,flat[-1]['trade_date']);self.assertTrue(all(flat_result['kdj_'+v]==50 for v in 'kdj'));self.assertAlmostEqual(flat_result['macd_hist_pct'],0)
        flat[-9]['high']=None
        r=compute_dclose(flat,flat[-1]['trade_date']);self.assertEqual(r['kdj_bars'],8);self.assertIsNone(r['kdj_k']);self.assertEqual(r['ma60'],12)

    def test_split_adjusted_using_reference_close_on_all_prior_ohlc(self):
        truth=make(64);split_at=34; raw=[dict(v) for v in truth]
        for r in raw[:split_at]:
            for k in ('open','high','low','close','pre_close'):r[k]*=2
        d=raw[-1]['trade_date'];a=compute_dclose(raw,d);b=compute_dclose(truth,d)
        self.assertEqual(a['price_adjustments'],1);self.assertEqual(a['price_break'],None)
        for k in [*(f'ma{i}' for i in MA_WINDOWS),*(f'bias{i}' for i in MA_WINDOWS),'macd_dif_pct','macd_dea_pct','macd_hist_pct','kdj_k','kdj_d','kdj_j','vol_ratio20','amount_ratio20']:
            self.assertAlmostEqual(a[k],b[k],msg=k)
        # A split after D must not restate an earlier D's prices.
        d0=raw[split_at-1]['trade_date'];self.assertEqual(compute_dclose(raw,d0),compute_dclose(raw[:split_at],d0));self.assertEqual(compute_dclose(raw,d0)['ma5'],compute_dclose(truth,d0)['ma5']*2)

    def test_unordered_prefix_future_rows_and_multiple_issuers(self):
        rows=make(30);d=rows[20]['trade_date'];base=compute_dclose(rows[:21],d)
        noisy=[dict(r,ts_code='000002.SZ',vol='bad') for r in rows]+list(reversed(rows))+[dict(rows[-1],high=-100)]
        self.assertEqual(base,compute_dclose(noisy,d,ts_code='000001.sz'))
        with self.assertRaisesRegex(ValueError,'multiple stock codes'):compute_dclose(noisy,d)
        with self.assertRaisesRegex(ValueError,'duplicate bar'):compute_dclose(rows+[rows[0]],d)
        self.assertEqual(compute_dclose(rows[:2],d)['status'],'missing_signal_bar')
        with_bom=[{'\ufeffts_code':r['ts_code'],**{k:v for k,v in r.items() if k!='ts_code'}} for r in rows];self.assertEqual(base,compute_dclose(with_bom,d,ts_code='000001.SZ'))

    def test_missing_link_calendar_gap_and_zero_activity(self):
        rows=make(30);d=rows[-1]['trade_date'];seq=[r['trade_date'] for r in rows]
        rows[-3]['pre_close']='';rows[-2]['amount']='NaN';a=compute_dclose(rows,d)
        self.assertEqual(a['price_bars'],3);self.assertEqual(a['price_break']['date'],rows[-3]['trade_date']);self.assertIsNone(a['ma5']);self.assertIsNone(a['amount_ratio5']);self.assertIsNotNone(a['vol_ratio5'])
        rows=make(30);a=compute_dclose(rows[:-4]+rows[-3:],d,sessions=seq)
        self.assertEqual(a['calendar_break_after'],seq[-4]);self.assertEqual(a['price_bars'],3);self.assertIsNone(a['vol_ratio5'])
        rows[-4]['vol']=0;rows[-3]['pre_close']=rows[-5]['close'];a=compute_dclose(rows,d,sessions=seq)
        self.assertEqual(a['price_bars'],29);self.assertIsNone(a['calendar_break_after']);self.assertEqual(a['price_adjustments'],0)
        rows[-1]['vol']=0;self.assertEqual(compute_dclose(rows,d)['status'],'nontrading_signal_bar')

    def test_warmup_invalid_close_and_missing_activity_denominators(self):
        rows=make(64)
        for n,fields,absent in [(4,[],['ma5','vol_ratio5']),(5,['ma5'],['vol_ratio5']),(25,['ma20'],['macd_dif_pct']),
                                (26,['macd_dif_pct'],['macd_dea_pct','macd_hist_pct']),(34,['macd_dea_pct'],['ma60'])]:
            result=compute_dclose(rows,rows[n-1]['trade_date']); self.assertTrue(all(result[k] is not None for k in fields));self.assertTrue(all(result[k] is None for k in absent))
        r=compute_dclose(rows,rows[-1]['trade_date'],pool_vol=1,pool_amount=float('inf'));self.assertIsNone(r['vol_share']);self.assertIsNone(r['amount_share'])
        rows[-1].update(high=1,low=10,large_order_net_volume='-162');r=compute_dclose(rows,rows[-1]['trade_date']);self.assertEqual(r['status'],'invalid_signal_price');self.assertIsNone(r['ma5']);self.assertEqual(r['large_order_net_volume'],-162.)
        for v in rows[-6:-1]:v['amount']=0
        self.assertIsNone(compute_dclose(rows,rows[-1]['trade_date'])['amount_ratio5'])

if __name__=='__main__':unittest.main()
