"""Synthetic signal sessions and tiny gates only. No production decisions or data."""
from copy import deepcopy
from datetime import date, timedelta
import unittest

from risk30 import core


SYSTEM = 'SYNTHETIC'
TASK = 'fixture'
RULE = dict(features=['x'], maturity='u', objective='loss',
            minimum=dict(rows=4, days=4, positive=2, negative=2), tail=.25,
            score_floor=.51, precision_floor=.8, gain_floor=.02, check_days=4,
            check_alerts=2, min_alert_days=2, wilson_floor=.3, stop_days=6, cooldown=2)


def day(i, offset=0):
    # One artificial signal a month to test concentration across months.
    return (date(2023+i//12, i%12+1, 1) + timedelta(days=offset)).strftime('%Y%m%d')


def rows(i, invert_after=999):
    out = []
    for j in range(i+1):
        label = ((j % 2) ^ int(j >= invert_after)) if j < i else None
        out.append(dict(d=day(j), t=day(j, 1), u=day(j, 2), code=f'stock-{j%5}',
                        receipt=core.digest([day(j), j%2]), x=[j%2], base=False, y=label,
                        known=day(j, 2) if j < i else None,
                        net_fen=(-25 if label else 30) if j < i else None))
    return out


class Cycle:
    def __init__(self):
        self.state, self.history, self.models = None, [], {}

    def seal(self, i, invert_after=999):
        self.state, report, calls = core.run_task(
            SYSTEM, TASK, RULE, rows(i, invert_after), day(i), self.state, self.history, self.models, True)
        self.history.append(dict(d=day(i), system=SYSTEM, tasks={TASK: calls}))
        return report, calls[0]


class RiskCoreTests(unittest.TestCase):
    def test_upper_tail_does_not_admit_the_next_lower_score(self):
        sample = rows(4)[:-1]
        spec = dict(RULE, tail=.50, score_floor=0.)
        model = core.fit(SYSTEM, TASK, spec, sample, day(4))
        alerts = [core.predict(model, SYSTEM, TASK, spec, day(4), r['x'])['alert'] for r in sample]
        self.assertEqual(alerts, [False, True, False, True])

    def test_seal_promote_monitor_rollback_and_retrain(self):
        cycle = Cycle()
        for i in range(8):
            report, call = cycle.seal(i)
            if i < 4:
                self.assertEqual(report['stage'], 'collecting')
                self.assertEqual(call['scores'], {})
            else:
                self.assertEqual(report['validation']['days'], i-4)
                self.assertFalse(call['research_alert'])  # candidate is still blinded
                self.assertEqual(call['scores'][report['challenger']]['alert'], bool(i%2))
        candidate = report['challenger']
        self.assertLess(cycle.models[candidate]['last_label'], day(4))
        first = core.digest(cycle.history)
        report, _ = cycle.seal(8)
        self.assertEqual(report['active'], candidate)
        self.assertEqual(report['last_event']['action'], 'promote')
        self.assertEqual(report['active_validation']['rows'], 0)
        for i in range(9, 13):
            report, call = cycle.seal(i, 8)
        self.assertEqual(report['stage'], 'paused')
        self.assertEqual(call['scores'], {})
        self.assertEqual(report['last_event']['action'], 'rollback')
        self.assertLess(report['last_event']['validation']['skip_fen'], 0)
        self.assertEqual(cycle.seal(13, 8)[0]['stage'], 'paused')
        new, _ = cycle.seal(14, 8)
        self.assertIsNotNone(new['challenger'])
        self.assertNotEqual(new['challenger'], candidate)
        self.assertEqual(core.digest(cycle.history[:8]), first)

    def test_reject_failed_challenger_and_compare_with_active(self):
        failed, active = Cycle(), Cycle()
        for i in range(11):
            bad, _ = failed.seal(i, 4)
        self.assertEqual(bad['last_event']['action'], 'reject')
        for i in range(14):
            report, call = active.seal(i)
        self.assertEqual(report['active_validation']['days'], 5)
        self.assertEqual(report['challenger_validation']['days'], 1)
        self.assertEqual(set(call['scores']), {report['active'], report['challenger']})
        self.assertTrue(call['scores'][report['challenger']]['against'])
        self.assertFalse(call['scores'][report['active']]['against'])
        self.assertEqual(report['validation']['delta_fen'], 0)

    def test_known_today_is_visible_but_cannot_fit_or_score_validation(self):
        data = rows(4)
        data[0]['known'] = day(4)
        models = {}
        _, summary, _ = core.run_task(SYSTEM, TASK, RULE, data, day(4), None, [], models, True)
        self.assertEqual(summary['ready'], 4)
        self.assertEqual(summary['eligible']['ready'], 3)
        self.assertFalse(models)
        with self.assertRaisesRegex(ValueError, 'immature'):
            core.fit(SYSTEM, TASK, RULE, data[:-1], day(4))
        cycle = Cycle()
        for i in range(5):
            cycle.seal(i)
        data = rows(5)
        data[4]['known'] = day(5)
        _, summary, calls = core.run_task(SYSTEM, TASK, RULE, data, day(5), cycle.state,
                                           cycle.history, cycle.models, False)
        self.assertEqual(summary['validation']['days'], 0)
        self.assertEqual(calls, [])

    def test_repeat_missing_feature_and_duplicate_day(self):
        data = rows(4)
        data[-1].update(x=None, base=None)
        state, _, calls = core.run_task(SYSTEM, TASK, RULE, data, day(4), None, [], {}, True)
        self.assertEqual(calls[0]['scores'], {})
        self.assertIsNone(calls[0]['research_alert'])
        hist = [dict(system=SYSTEM, d=day(4), tasks={TASK: calls})]
        previous, _, retry = core.run_task(SYSTEM, TASK, RULE, data, day(4), state, hist, {}, False)
        self.assertEqual(previous, state)
        self.assertEqual(retry, [])
        with self.assertRaisesRegex(ValueError, 'duplicate seal'):
            core.run_task(SYSTEM, TASK, RULE, data, day(4), state, hist, {}, True)
        with self.assertRaisesRegex(ValueError, 'changed frozen predictor'):
            core.run_task(SYSTEM, TASK, RULE, rows(4), day(4), state, hist, {}, False)

    def test_no_alerts_and_empty_denominators(self):
        report = core.evaluate([], RULE)
        for k in ('precision', 'precision_low', 'precision_high', 'prevalence', 'recall',
                  'base_precision', 'skip_fen', 'delta_fen'):
            self.assertIsNone(report[k])
        batch = [dict(r, alert=False, base=True) for r in rows(4)[:-1]]
        report = core.evaluate(batch, RULE)
        self.assertIsNone(report['precision'])
        self.assertEqual((report['alert_days'], report['missed'], report['false_alarms']), (0, 2, 0))
        self.assertEqual((report['skip_fen'], report['delta_fen']), (0, 10))
        self.assertEqual((report['base_precision'], report['prevalence'], report['recall']), (.5, .5, 0))
        self.assertFalse(report['passed'])
        event = core.evaluate(batch, dict(RULE, objective='event'))
        self.assertAlmostEqual(event['balanced_gain'], 0)
        single = core.evaluate(batch[:1], RULE)
        self.assertEqual(single['prevalence'], 0)
        self.assertIsNone(single['recall'])

    def test_wilson_and_concentration_gates(self):
        batch = [dict(r, alert=bool(r['y'])) for r in rows(4)[:-1]]
        report = core.evaluate(batch, RULE)
        self.assertAlmostEqual(report['precision_low'], .3423802)
        self.assertAlmostEqual(report['precision_high'], 1)
        self.assertEqual(report['alert_days'], 2)
        self.assertEqual(report['without_top_day'], 25)
        self.assertTrue(report['passed'])
        self.assertFalse(core.evaluate(batch, dict(RULE, wilson_floor=.4))['passed'])
        self.assertFalse(core.evaluate(batch, dict(RULE, min_alert_days=3))['passed'])
        self.assertTrue(core.evaluate(batch, dict(RULE, objective='event'))['passed'])
        for change in [dict(d=day(1)), dict(d=day(1, 1)), dict(code=batch[1]['code'])]:
            concentrated = deepcopy(batch)
            concentrated[-1].update(change)
            self.assertFalse(core.evaluate(concentrated, dict(RULE, check_days=2, min_alert_days=1))['passed'])

    def test_reject_bad_evidence_or_leakage(self):
        for change in [dict(x=[True]), dict(x=[float('nan')]), dict(x=[]), dict(receipt='oops'),
                       dict(known=day(0, 1)), dict(known=day(5)), dict(net_fen=-1), dict(y=None)]:
            data = rows(4)
            data[0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                core.run_task(SYSTEM, TASK, RULE, data, day(4), None, [], {}, True)
        for change in [{}, dict(code='new', u=day(0, 3), known=day(0, 4))]:
            data = rows(4)
            data.append(dict(data[0], **change))
            with self.assertRaises(ValueError):
                core.run_task(SYSTEM, TASK, RULE, data, day(4), None, [], {}, True)

    def test_reject_malformed_model_registry_and_call(self):
        cycle = Cycle()
        cycle.seal(4)
        key = cycle.state['challenger']
        m = cycle.models[key]
        for change in [dict(system='OTHER'), dict(task='OTHER'), dict(trained_on=day(6)),
                       dict(weights=[1]), dict(scale=[0]), dict(features=['x2']),
                       dict(mean=[float('inf')]), dict(threshold=1.5)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                core.predict(dict(m, **change), SYSTEM, TASK, RULE, day(5), [1])
        with self.assertRaisesRegex(ValueError, 'incompatible registry'):
            core.run_task(SYSTEM, TASK, dict(RULE, tail=.4), rows(5), day(5), cycle.state,
                          cycle.history, cycle.models, True)
        for bad in ['call', 'roster', 'model', 'against', 'upgrade', 'research', 'counts']:
            modified = deepcopy(cycle)
            item = modified.history[0]['tasks'][TASK][0]
            if bad == 'call':
                item['scores'][key]['alert'] = True
            elif bad == 'against':
                item['scores'][key]['against'] = True
            elif bad == 'research':
                item['research_alert'] = True
            elif bad == 'upgrade':
                modified.state.update(active=key, challenger=None)
            elif bad == 'counts':
                modified.models[key]['counts']['days'] = 0
            elif bad == 'roster':
                modified.history[0]['tasks'][TASK].clear()
            else:
                modified.models[key]['weights'][0] += 1
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                modified.seal(5)


if __name__ == '__main__':
    unittest.main()
