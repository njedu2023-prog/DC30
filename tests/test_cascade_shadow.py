import copy
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cascade import model, shadow, shadow_review as review, forward_training as ft, source
from cascade.daily import save
from cascade.publish import ALLOWED

DATA=Path(__file__).resolve().parents[1]/'docs/data'
STAMP=dt.datetime(2026,12,11,20,tzinfo=source.BJ)
class Reader:
    def __init__(self,head,payload):
        self.head=head;self.payload=payload;self.index={k:'a'*40 for k in payload}
    def read(self,k):return self.payload[k]
    def record(self,k,d):return self.payload.get(f'{source.PREFIX}/{k}/{d}.json')

def fixture():
    d='20261211';ds=[(STAMP.date()-dt.timedelta(days=i)).strftime('%Y%m%d') for i in range(100,-1,-1) if (STAMP.date()-dt.timedelta(days=i)).weekday()<5]
    ds.remove('20261001')  # An exchange-verified holiday
    codes=['600001.SH','600002.SH']
    def csv(k):
        return ('ts_code,trade_date,open,high,low,close,pre_close,vol,amount\n'+''.join(f'{c},{k},10,11,9,10,10,100,20\n' for c in codes if not (c==codes[1] and k==ds[-5]))).encode()
    main=Reader('a'*40,{source.rawkey(k,'daily'):csv(k) for k in ds})
    key=f'{source.PREFIX}/window_calendar/{d}.json'
    arc=Reader('b'*40,{key:dict(schema='dc30.window-calendar.v1',provider='trade_cal',exchange='SSE',D=d,sessions=ds)})
    mod=model.load_model();x={k:None for k in model.FEATURES};r=[dict(name=c,ts_code=c,date=d,f=x.copy()) for c in codes]
    official=model.score(mod,r,d)
    day=dict(D=d,T='20261214',U='20261215',frozen_at=STAMP.isoformat(),forward=True,status='READY',
             archive_sha=arc.head,upstream_sha=main.head,model_version='official',rows=official)
    feature=dict(origin='at_freeze',frozen_list_sha256=ft.digest(day),model_sha256=mod['_artifact_sha256'],upstream_repository=source.REPO,
                 archive_sha=arc.head,upstream_sha=main.head,rows=[dict(code=c,name=c,inputs=x.copy()) for c in codes])
    return day,feature,main,arc,mod

def baseline_review():
    """Limit historical assertions to the two settled cohorts they exercise.

    During publication, newer cohorts can have labels beyond the last exit
    study. The full production review must still reject that mixed snapshot.
    """
    read = ft.read
    def historical_read(path):
        doc = read(path)
        if path == DATA / 'exit-study/index.json':
            doc['days'] = [row for row in doc['days'] if row['D'] in ('20261207', '20261208')]
        return doc

    with patch.object(ft, 'read', historical_read):
        return review.build(DATA)


class ShadowTests(unittest.TestCase):
    def test_preauction_freeze_full_pool_and_training_windows(self):
        args=fixture();day,f,*_=args;before=copy.deepcopy((day,f))
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            r=shadow.freeze(*args,root,save,lambda:STAMP)
            self.assertEqual((day,f),before);self.assertEqual(r['coverage']['bias60'],1)
            self.assertEqual(r['original_coverage']['bias60'],0)
            self.assertEqual(sorted(x['shadow_rank'] for x in r['rows']),[1,2])
            self.assertNotIn('seat_net',r['rows'][0]);self.assertEqual(r['coverage']['macd_hist_pct'],1)
            shadow.save_windows(r,root,save)
            w=ft.read(root/'forward-training/windows/20261211.json')
            self.assertEqual(w['coverage']['bias60'],1);self.assertEqual(w['origin'],'daily_capture')
            self.assertEqual(r,shadow.freeze(*args,root,save,lambda:STAMP+dt.timedelta(days=1)))
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(ValueError,'freeze window'):
                shadow.freeze(*args,t,save,lambda:dt.datetime(2026,12,14,9,15,tzinfo=source.BJ))
            self.assertFalse(list(Path(t).rglob('*.json')))
    def test_no_reconstruction_mismatched_cohort_or_missing_calendar(self):
        d,f,m,a,mod=fixture()
        for wrong in [dict(f,origin='pinned_reconstruction'),dict(f,upstream_sha='z'),dict(f,rows=f['rows'][:1])]:
            with self.assertRaises(ValueError):shadow.calculate(d,wrong,m,a,mod)
        with self.assertRaisesRegex(ValueError,'calendar'):shadow.calculate(d,f,m,Reader(a.head,{}),mod)
        key=next(iter(a.index));a.payload[key]['sessions'].append('20261214')
        with self.assertRaisesRegex(ValueError,'sessions'):shadow.calculate(d,f,m,a,mod)
    def test_cash_and_undetermined(self):
        def row(st,net):return dict(final_status=st,filled_net=net,score=.03,budget_share=None)
        rows=[row('SETTLED',-.04),row('SETTLED',0),row('SETTLED',.1),row('NO_FILL',None)]
        v=review.measure(rows);self.assertAlmostEqual(v['seat_mean'],.015);self.assertAlmostEqual(v['closed_mean'],.02)
        self.assertAlmostEqual(v['win_rate'],1/3)
        self.assertIsNone(review.measure(rows+[row('DEFERRED',None)])['seat_mean'])
        self.assertIsNone(review.measure([])['closed_mean'])
        self.assertEqual(review.measure([row('NO_FILL',None)])['seat_mean'],0)
        self.assertEqual(review.budget_share(dict(price=10,vol=20000,amount=200000)),.5)
        self.assertIsNone(review.budget_share(dict(price=10,vol=20000,amount=200)))
    def test_complete_review_respects_published_cutoff(self):
        study = ft.read(DATA / 'exit-study/index.json')
        labels = {r['D']: r for r in ft.read(DATA / 'forward-training/index.json')['days']}
        ahead = False
        for day in study['days']:
            rev = labels[day['D']]['revisions'][-1]
            lab = ft.read(DATA / 'forward-training' / rev['path'])
            self.assertEqual(ft.digest(lab['rows']), rev['rows_sha256'])
            self.assertEqual(lab['as_of'], rev['as_of'])
            ahead |= lab['as_of'] > study['as_of']
        if ahead:
            with self.assertRaisesRegex(ValueError, 'label cutoff or digest mismatch'):
                review.build(DATA)
        else:
            result = review.build(DATA)
            self.assertEqual([r['D'] for r in result['days']], [r['D'] for r in study['days']])

    def test_review_rejects_future_labels_and_invalid_digests(self):
        # The same failure can occur between ranking and research commits.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = dict(D='20261207', T='20261208', U='20261209')
            save(root / 'days/20261207.json', day)
            obs = dict(day, frozen_hash=ft.digest(day), as_of=day['U'])
            save(root / 'exit-study/obs.json', obs)
            save(root / 'exit-study/index.json', dict(as_of=day['U'], days=[
                dict(D=day['D'], revisions=[dict(path='obs.json', sha256=ft.digest(obs))])]))
            save(root / 'forward-training/index.json', dict(days=[
                dict(D=day['D'], revisions=[dict(path='lab.json', rows_sha256=ft.digest([]))])]))
            for cutoff, rows in [('20261210', []), (day['U'], [dict(code='600001.SH')])]:
                with self.subTest(cutoff=cutoff):
                    save(root / 'forward-training/lab.json', dict(day, as_of=cutoff, rows=rows))
                    with self.assertRaisesRegex(ValueError, 'label cutoff or digest mismatch'):
                        review.build(root)

    def test_baseline_dates_have_no_invented_shadow(self):
        j=baseline_review(); days={v['D']:v for v in j['days']}
        self.assertAlmostEqual(days['20261208']['groups']['official']['10']['seat_mean'],-.011537,places=5)
        self.assertNotIn('shadow',days['20261208']['groups']);self.assertEqual(days['20261208']['groups']['official']['10']['auction_known'],10)
        self.assertTrue(ALLOWED.fullmatch('docs/data/shadow-ranks/20261211.json'))
        self.assertFalse(ALLOWED.fullmatch('docs/data/shadow-ranks/misc.json'))
    def test_historical_replay_and_official_selection_are_distinguishable(self):
        data = baseline_review()
        day = next(d for d in data['days'] if d['D'] == '20261207')
        self.assertEqual(day['origins']['rank4'], 'official')
        self.assertEqual(day['origins']['original057'], 'replay')
        self.assertEqual(day['origins']['sd01'], 'unavailable')
        self.assertNotIn('sd01', day['groups'])
        self.assertEqual(data['deployed_profit_release']['id'], model.MX04S_ID)
        self.assertEqual(day['origins']['mx04s'], 'unavailable')
        self.assertNotIn('mx04s', day['groups'])
        self.assertEqual(data['paired_mx04s']['3']['days'], 0)
        self.assertEqual(data['cumulative']['forward']['3']['mx04s']['days'], 0)
        self.assertEqual(data['cumulative']['replay']['10']['sd01']['days'], 0)
        self.assertEqual(day['groups']['rank4'], day['groups']['official'])
        self.assertEqual(day['groups']['original057']['10']['n'], 10)
        # Replayed rankings must not contribute to a prospective head-to-head.
        result = review.paired_summary([day], ('rank4', 'original057'))
        self.assertEqual(result['10']['days'], 0)
        simulated = copy.deepcopy(day)
        simulated['origins'].update(rank4='prospective', original057='official')
        simulated['pool']['seat_mean'] = 0.01
        for key in ('rank4', 'original057'):
            for group in simulated['groups'][key].values():
                group.update(seat_mean=0.02, predicted_mean=0.03)
        result = review.paired_summary([day, simulated], ('rank4', 'original057'))
        self.assertEqual(result['10']['days'], 1)
        self.assertAlmostEqual(result['10']['versions']['original057']['excess'], 0.01)

    def test_sd01_and_057_share_frozen_universe_and_final_outcomes(self):
        self._check_frozen_review(False)

    def test_mx04s_preserves_sd01_comparison_but_does_not_average_reference_scores(self):
        self._check_frozen_review(True)

    def test_mx04s_replay_updates_by_code_without_changing_forward_results(self):
        # Use a single frozen SD01 day. Vary only the observation revision in memory.
        d = model.SD01_START
        idx_path = DATA / 'exit-study/index.json'
        study = ft.read(idx_path)
        study['days'] = [v for v in study['days'] if v['D'] == d]
        revision = study['days'][0]['revisions'][-1]
        obs_path = idx_path.parent / revision['path']
        obs = ft.read(obs_path)
        obs['rows'].reverse()
        first, second, third = review.load_replays(DATA)[d]['rows'][:3]
        codes = {r['code']:r for r in obs['rows']}
        codes[first['code']].update(final_status='SETTLED', filled_net=.12)
        codes[second['code']].update(final_status='NO_FILL', filled_net=None)
        codes[third['code']].update(final_status='DEFERRED', filled_net=None)
        read = ft.read
        def historical_read(path):
            if path == idx_path:
                revision['sha256'] = ft.digest(obs)
                return study
            if path == obs_path:
                return obs
            return read(path)

        with patch.object(ft, 'read', historical_read):
            detail, old_detail = {}, {}
            with patch.object(review, 'load_replays', return_value={}):
                baseline = review.build(DATA, save_detail=old_detail.__setitem__)
            result = review.build(DATA, save_detail=detail.__setitem__)
            self.assertEqual(detail, old_detail)
            self.assertEqual(result['cumulative']['forward'], baseline['cumulative']['forward'])
            day, = result['days']
            self.assertEqual(day['origins']['sd01'], 'official')
            self.assertEqual(day['origins']['mx04s'], 'replay')
            self.assertEqual(day['replay_path'], 'mx04s-replay.json')
            group = day['groups']['mx04s']['3']
            self.assertIsNone(group['seat_mean'])
            self.assertEqual((group['closed'],group['no_fill'],group['holding']), (1,1,1))
            self.assertEqual(group['closed_sum'], .12)
            self.assertIsNone(group['predicted_mean'])
            codes[third['code']].update(final_status='SETTLED', filled_net=-.03)
            refreshed = review.build(DATA)
            replay = refreshed['cumulative']['replay']['3']['mx04s']
            self.assertEqual((replay['days'], replay['known']), (1,3))
            self.assertAlmostEqual(replay['realized_equal_budget_cny'], 9000)
            self.assertEqual(refreshed['paired_mx04s']['3']['days'], 0)

    def _check_frozen_review(self, mx04s):
        day, feature, main, _, mod = fixture()
        if mx04s:
            day.update(D=model.MX04S_START, T='20261231', U='20270104', model_version=model.MX04S_ID,
                       frozen_at='2026-12-30T20:00:00+08:00', model_sha256=model.MX04S_SHA256,
                       sd01_sha256=model.SD01_SHA256, mx04s_history=[])
        else:
            day.update(D=model.SD01_START, T='20261215', U='20261216', model_version=model.SD01_ID,
                       frozen_at='2026-12-14T20:00:00+08:00')
        d = day['D']
        day.update(source_pool_digest='d'*64)
        codes = [r['code'] for r in day['rows']]
        candidates = [dict(date=d, ts_code=r['code'], f=r['inputs'], name=r['name'], context={})
                      for r in feature['rows']]
        for i, row in enumerate(day['rows']):
            row.update(rank4_profit_rank=2-i, rank4_profit_score=.01*i,
                       original057_profit_rank=2-i, original057_profit_score=.02*i,
                       profit_rank=i+1, profit_score=.03-.01*i)
            if mx04s:
                row.update(mx04s_role=None, mx04s_c_rank=2-i, mx04s_score_source='MX02-C',
                           sd01_profit_rank=i+1, sd01_profit_score=row['profit_score'],
                           profit_rank=2-i, profit_score=.1*i)
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            ft.freeze(day, candidates, {}, mod, day['frozen_at'], 'at_freeze', root, save)
            feature=ft.read(root/'forward-training/features'/(d+'.json'))
            self.assertEqual(feature['model_sha256'], model.MX04S_SHA256 if mx04s else model.SD01_SHA256)
            self.assertEqual(feature['original057_sha256'], model.ORIGINAL_057_SHA256)
            self.assertEqual(feature['base_model_sha256'], mod['_artifact_sha256'])
            arc=Reader(day['archive_sha'], {f'{source.PREFIX}/window_calendar/{d}.json':
                       dict(schema='dc30.window-calendar.v1',provider='trade_cal',exchange='SSE',D=d,sessions=[d])})
            with self.assertRaisesRegex(ValueError,'unmatched'):
                shadow.calculate(day,dict(feature,model_sha256=model.ORIGINAL_057_SHA256),main,arc,mod)
            frozen=shadow.freeze(day,feature,main,arc,mod,root,save,lambda:dt.datetime.fromisoformat(day['frozen_at']))
            self.assertEqual(frozen['official_model_sha256'], feature['model_sha256'])
            if mx04s:
                self.assertEqual(frozen['sd01_sha256'], model.SD01_SHA256)
                with self.assertRaisesRegex(ValueError,'unmatched'):
                    shadow.calculate(day,dict(feature,sd01_sha256=model.MX04S_SHA256),main,arc,mod)
            save(root/'days'/(d+'.json'),day)
            keys={k:day[k] for k in ('D','T','U')}
            obs=dict(**keys,as_of=day['U'],frozen_hash=ft.digest(day),rows=[
                dict(code=codes[0],final_status='SETTLED',filled_net=.12),
                dict(code=codes[1],final_status='SETTLED',filled_net=-.04)])
            save(root/'exit-study/x.json',obs)
            save(root/'exit-study/index.json',dict(as_of=day['U'],days=[
                dict(D=d,revisions=[dict(path='x.json',sha256=ft.digest(obs))])]))
            lab=dict(**keys,as_of=day['U'],rows=[dict(code=c) for c in codes])
            save(root/'forward-training/l.json',lab)
            save(root/'forward-training/index.json',dict(days=[dict(D=d,feature_sha256=ft.digest(feature),
                revisions=[dict(path='l.json',rows_sha256=ft.digest(lab['rows']))])]))
            v=review.build(root,save_detail=save)
            result=v['days'][0]
            official = 'mx04s' if mx04s else 'sd01'
            self.assertEqual(result['origins'][official],'official')
            self.assertEqual(result['origins']['original057'],'prospective')
            self.assertEqual(result['groups'][official],result['groups']['official'])
            self.assertEqual(v['paired_sd01']['1']['days'],1)
            self.assertEqual(v['paired_sd01']['1']['versions']['sd01']['seat_mean'],.12)
            self.assertEqual(v['paired_sd01']['1']['versions']['original057']['seat_mean'],-.04)
            self.assertEqual(v['paired']['1']['versions']['official']['seat_mean'],-.04 if mx04s else .12)
            self.assertEqual(v['cumulative']['forward']['1']['sd01']['days'],1)
            self.assertEqual(v['cumulative']['replay']['1']['original057']['days'],0)
            detail=ft.read(root/result['comparison_path'])
            self.assertEqual(detail['rows'][0]['rankings']['sd01']['rank'],1)
            self.assertEqual(detail['rows'][0]['rankings']['original057']['rank'],2)
            if mx04s:
                self.assertEqual(result['origins']['sd01'],'prospective')
                self.assertEqual(v['paired_mx04s']['1']['days'],1)
                head=v['paired_mx04s']['1']['versions']
                self.assertEqual((head['mx04s']['seat_mean'],head['sd01']['seat_mean']),(-.04,.12))
                self.assertIsNone(head['mx04s']['prediction_gap'])
                self.assertIsNone(v['cumulative']['forward']['1']['mx04s']['predicted_mean'])
                self.assertEqual(detail['rows'][0]['rankings']['mx04s'],
                                 dict(rank=2,score=0.,role=None,c_rank=2,score_source='MX02-C'))
            else:
                self.assertNotIn('mx04s',detail['origins'])
                self.assertNotIn('mx04s',detail['rows'][0]['rankings'])

    def test_paired_analysis_and_rejects_late_snapshot(self):
        day,feature,main,arc,mod=fixture()
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);sh=shadow.freeze(day,feature,main,arc,mod,root,save,lambda:STAMP)
            d=day['D'];keys={'D':d,'T':day['T'],'U':day['U']}
            save(root/'days'/(d+'.json'),day)
            rows=[dict(code=r['code'],final_status='SETTLED',filled_net=.05) for r in day['rows']]
            doc=dict(**keys,as_of=day['U'],frozen_hash=ft.digest(day),rows=rows)
            save(root/'exit-study'/('x.json'),doc)
            save(root/'exit-study/index.json',dict(as_of=day['U'],days=[dict(D=d,revisions=[dict(path='x.json',sha256=ft.digest(doc))])]))
            lab=dict(**keys,as_of=day['U'],rows=[{'code':r['code']} for r in rows])
            save(root/'forward-training/l.json',lab)
            save(root/'forward-training/index.json',dict(days=[dict(D=d,feature_sha256=ft.digest(feature),revisions=[dict(path='l.json',rows_sha256=ft.digest(lab['rows']))])]))
            v=review.build(root);self.assertEqual(v['paired']['10']['days'],1)
            self.assertEqual(v['paired']['3']['versions']['shadow']['excess'],0)
            self.assertEqual(v['days'][0]['groups']['base']['10']['n'],2)
            sh['frozen_at']='2026-12-14T09:16:00+08:00';save(root/'shadow-ranks'/(d+'.json'),sh)
            with self.assertRaises(ValueError):review.build(root)
