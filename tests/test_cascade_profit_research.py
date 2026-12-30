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

    def test_release_card_follows_signal_day(self):
        bundle = model.load_model()
        historical = r.model_card(bundle,'20261211')
        active = r.model_card(bundle,'20261214')
        self.assertEqual(historical['official_profit_release'], active['rank4_release'])
        self.assertEqual(historical['id'], active['rank4_release']['id'])
        upgraded = r.model_card(bundle, model.MX04S_START)
        self.assertEqual(historical['deployed_profit_release'], upgraded['official_profit_release'])
        self.assertEqual(upgraded['id'], model.MX04S_ID)
        self.assertEqual(upgraded['artifact_sha256'], model.MX04S_SHA256)
        self.assertEqual(upgraded['sd01_release'], active['official_profit_release'])
        self.assertEqual(upgraded['mx04s_release'], upgraded['official_profit_release'])
        self.assertEqual(r.model_card(bundle, model.MX04S_START, model.SD01_ID), active)
        self.assertEqual(active['id'], 'SD01')
        self.assertEqual(active['artifact_sha256'], model.SD01_SHA256)
        self.assertEqual(active['base_artifact_sha256'], historical['artifact_sha256'])
        self.assertEqual(active['sd01_release']['feature_count'], 413)
        self.assertEqual(set(active['sd01_release']['training_rows']), {'t', 'night', 'morning'})
        self.assertIsNone(active['ridge_alpha'])
        self.assertEqual((active['training_end'], active['exit_clock'], active['scheduled_exit_clock']),
                         ('20260930','10:19','10:19'))
        legacy = r.model_card(bundle, '20261214', model.ORIGINAL_057_ID)
        self.assertEqual(historical['original_057_release'], legacy['official_profit_release'])
        self.assertEqual(legacy['id'], '+0.57/20261211')
        self.assertEqual(legacy['artifact_sha256'], model.ORIGINAL_057_SHA256)
        self.assertEqual((legacy['profit_training_rows'],legacy['profit_training_days'],
                          legacy['verified_sells'],legacy['verified_no_fills']),(243,61,243,0))
        self.assertEqual((legacy['training_end'], legacy['exit_clock'], legacy['scheduled_exit_clock']),
                         ('20261130','13:01','10:19'))
        for field in ('promotion_fit_rows','promotion_calibration_rows','promotion_features','promotion_trees'):
            self.assertEqual(active[field],historical[field])

    def test_sd01_components_are_frozen_and_reconcile_cost_once(self):
        day, ex = fixtures()
        day.update(D='20261214', T='20261215', U='20261216', model_version=model.SD01_ID, exit_clock='10:19')
        ex.update(D=day['D'], T=day['T'], U=day['U'], as_of=day['U'], exit_clock='10:19')
        ex['rows'][1].update(sell_date=day['U'], sell_time='10:19:00', bar_end='10:20:00')
        for row in day['rows']:
            row.update(sd01_t=row['profit_score'], sd01_night=.01, sd01_morning=-.0055, sd01_minute_available=True)
        merged = r.merge_day(day, ex, day['U'])
        self.assertEqual(merged['rows'][0]['sd01_night'], .01)
        day['rows'][0]['profit_score'] -= .0045
        with self.assertRaisesRegex(ValueError, 'SD01 score'):
            r.merge_day(day, ex, day['U'])

    def test_mx04s_reference_scores_are_distinct_from_sd01_and_do_not_rerank(self):
        day, ex = fixtures()
        day.update(D=model.MX04S_START,T='20261231',U='20270104',model_version=model.MX04S_ID,exit_clock='10:19',
                   model_sha256=model.MX04S_SHA256,sd01_sha256=model.SD01_SHA256)
        ex.update(D=day['D'],T=day['T'],U=day['U'],as_of=day['U'],exit_clock='10:19')
        ex['rows'][1].update(sell_date=day['U'],sell_time='10:19:00',bar_end='10:20:00')
        day['rows'].append(dict(day['rows'][0],code='600003.SH',profit_rank=3,promotion_rank=3))
        ex['rows'].append(dict(ex['rows'][0],code='600003.SH'))
        for i, row in enumerate(day['rows']):
            row.update(sd01_t=.01*i,sd01_night=.01,sd01_morning=-.0055,sd01_minute_available=True,
                       sd01_profit_rank=3-i,sd01_profit_score=.01*i,mx04s_role=['稳健席','综合席','大赢家席'][i],
                       mx04s_c_rank=3-i,mx04s_score_source='MX02-C',profit_score=.05*i)
        merged = r.merge_day(day, ex, day['U'])
        self.assertEqual([v['mx04s_role'] for v in merged['rows']], ['稳健席','综合席','大赢家席'])
        self.assertEqual([v['sd01_profit_rank'] for v in merged['rows']], [3,2,1])
        self.assertEqual([v['profit_score'] for v in merged['rows']], [0,.05,.1])
        for change in (dict(mx04s_role=None),dict(mx04s_c_rank=1),dict(sd01_profit_score=.09)):
            wrong = copy.deepcopy(day)
            wrong['rows'][0].update(change)
            with self.assertRaises(ValueError):
                r.merge_day(wrong, ex, day['U'])

    def test_rolled_exit_reaches_historical_month_and_coverage_after_verification(self):
        from cascade.forward_training import digest
        original,maturity=fixtures()
        dt=original['D']
        original.update(U=maturity['U'], status='READY',forward=True)
        maturity.update(ranking_status='READY', round_trip_cost=.0045)
        deferred=next(x for x in maturity['rows'] if x['code']=='600001.SH')
        deferred.update(status='DEFERRED', net_return=None, reason='NO_SELLABLE_MINUTE',
                        sell_date=None,sell_time=None,sell_price=None,bar_end=None)
        source=dict(code='600001.SH',entry_price=10,exit_price=10.32,exit_date='20261204',
                    exit_time='09:30:00',filled_net=.0275,seat_net=.0275,final_status='SETTLED',
                    maturity_status='DEFERRED',maturity_net=None,reason='VERIFIED_MINUTE_PROXY',
                    roll_evidence={'20261204':{'minute.csv':'a'*40}})
        read=lambda p:json.loads(p.read_bytes())
        rev=dict(as_of='20261205',observed_at='2026-12-05T20:00:00+08:00')
        entry=dict(D=dt,exit_clock='13:01')
        study=dict(schema='dc30.profit-exit-study.v1',D=dt,T=original['T'],U=original['U'],
                   model=original['model_version'],upstream=model.SOURCE,simulation_only=True,
                   frozen_hash=digest(original),maturity_report_sha256=digest(maturity),round_trip_cost=.0045,
                   rows=[source,dict(code='600002.SH')],**rev)
        pending=dict(original,D='20270104',T=None,U=None,rows=[],status='DATA_PENDING',forward=False)

        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            daily.save(out/'exits'/f'{dt}.json',maturity)
            def refresh(evidence):
                sig=digest(evidence)
                path=dt+'-'+sig[:20]+'.json'
                daily.save(out/'exit-study'/path,evidence)
                v=dict(rev,path=path,sha256=sig)
                daily.save(out/'exit-study/index.json',dict(days=[dict(entry,revisions=[v])]))
                r.refresh_research([original,pending],model.load_model(),'20270104',out,save=daily.save)
                idx=read(out/'profit-research.json')
                arc=idx['archives'][0]
                obj=read(out/arc['path'])['days'][0]
                self.assertEqual(arc['sha256'],hashlib.sha256((out/arc['path']).read_bytes()).hexdigest())
                return next(x for x in obj['rows'] if x['code']=='600001.SH'), idx['final_coverage'][dt]
            row,counts=refresh(study)
            self.assertEqual((row['maturity_status'],row['status'],row['sell_date']),('DEFERRED','SETTLED','20261204'))
            self.assertEqual(row['net_return'],source['filled_net'])
            self.assertEqual(counts,dict(n=2,settled=1,no_fill=1,unknown_profit=0))
            row,counts=refresh(dict(study,maturity_report_sha256='f'*64))
            self.assertEqual(row['status'],'DEFERRED')
            self.assertIsNone(row['net_return'])
            self.assertEqual(counts['unknown_profit'],1)
            corrupt=copy.deepcopy(study)
            next(x for x in corrupt['rows'] if x['code']=='600001.SH')['roll_evidence']={}
            with self.assertRaisesRegex(ValueError,'missing verified later exit'):refresh(corrupt)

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
