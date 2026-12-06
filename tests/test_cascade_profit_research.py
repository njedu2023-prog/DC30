import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from cascade import daily, model, profit_research as r
from cascade.publish import ALLOWED


def fixtures():
    d=dict(D='20261201',T='20261202',U=None,status='BACKTEST',forward=False,model_version='test',exit_clock='13:01',
           upstream_repository=model.SOURCE,upstream_sha='1'*40,rows=[
        dict(code='600001.SH',name='甲',profit_rank=1,promotion_rank=2,profit_score=.02,promotion_probability=.3),
        dict(code='600002.SH',name='乙',profit_rank=2,promotion_rank=1,profit_score=-.03,promotion_probability=.4)])
    e=dict(D=d['D'],T=d['T'],U='20261203',ranking_status=d['status'],exit_clock='13:01',schema=r.EXIT_SCHEMA,
           as_of='20261205',upstream_repository=model.SOURCE,upstream_sha='2'*40,archive_sha='3'*40,
           simulation_only=True,rows=[dict(code='600002.SH',status='NO_FILL',reason='OPEN_AT_UPPER_LIMIT',net_return=None),
           dict(code='600001.SH',status='SETTLED',reason='VERIFIED_MINUTE_PROXY',buy_price=10,sell_price=10.32,
                sell_date='20261203',sell_time='13:01:00',bar_end='13:02:00',net_return=.0275)])
    return d,e


class Research(unittest.TestCase):
    def test_code_join_nulls_and_calendar(self):
        day,ex=fixtures()
        val=r.merge_day(day,ex,'20261206')
        self.assertEqual([x['code'] for x in val['rows']],['600001.SH','600002.SH'])
        self.assertEqual([x['net_return'] for x in val['rows']],[.0275,None])
        self.assertEqual((val['U'],val['forward']),('20261203',False))
        self.assertEqual((val['rows'][0]['bar_end'],val['rows'][1]['status']),('13:02:00','NO_FILL'))
        self.assertIsNone(day['U'])

    def test_corrupt_or_future_evidence_is_rejected(self):
        d,e=fixtures()
        for mutation in [lambda x:x.update(D='20261202'),lambda x:x.update(as_of='20261207'),
                         lambda x:x['rows'].pop(),lambda x:x['rows'].append(dict(x['rows'][0])),
                         lambda x:x['rows'][1].update(sell_date='20261204'),lambda x:x['rows'][0].update(net_return=0.0)]:
            bad=copy.deepcopy(e);mutation(bad)
            with self.assertRaises(ValueError):r.merge_day(d,bad,'20261206')

    def test_real_frozen_model_card(self):
        m=model.load_model();card=r.model_card(m)
        self.assertEqual(card['id'],m['model_id'])
        self.assertEqual(card['features'],m['ridge']['features'])
        self.assertEqual(card['promotion_features'],m['features'])
        self.assertEqual(card['verified_sells']+card['verified_no_fills'],card['profit_training_rows'])
        self.assertEqual(len(card['artifact_sha256']),64)

    def test_closed_month_archive_and_pending_day(self):
        old,ex=fixtures();pending=dict(old,D='20270104',T=None,U=None,rows=[],status='DATA_PENDING',forward=False)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);daily.save(out/'exits/20261201.json',ex)
            r.refresh_research([pending,old],model.load_model(),'20270104',out,save=daily.save)
            idx=json.loads((out/'profit-research.json').read_bytes())
            self.assertEqual([(d['D'],d['status']) for d in idx['days']],[('20270104','DATA_PENDING')])
            a,=idx['archives'];file=out/a['path']
            self.assertTrue(ALLOWED.fullmatch('docs/data/'+a['path']))
            self.assertEqual(a['sha256'],hashlib.sha256(file.read_bytes()).hexdigest())
            self.assertEqual(json.loads(file.read_bytes())['days'][0]['D'],old['D'])
            self.assertEqual((a['day_count'],a['row_count']),(1,2))
            self.assertFalse(ALLOWED.fullmatch('docs/data/profit-research/frozen.json'))

if __name__=='__main__':unittest.main()
