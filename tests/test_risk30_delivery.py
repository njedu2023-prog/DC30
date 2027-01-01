from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from cascade.forward_training import read
from risk30.limits import limits
from risk30.policy import label, tasks, vector, SPECS
from risk30.publish import changes, timely
from risk30.run import build, can_seal, collect, digest, encode, load, source, write

DATA = Path(__file__).resolve().parents[1] / 'docs/data'
D = '20261231'
NIGHT = datetime.fromisoformat('2026-12-31T21:00:00+08:00')
LATE = datetime.fromisoformat('2027-01-01T00:00:00+08:00')


class DeliveryTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = read(DATA/'forward-training/index.json')
        cls.entries = {e['D']:e for e in cls.index['days']}
        cls.board = read(DATA/'days/20261231.json')
        cls.root = DATA/'risk'

    def test_vectors_have_no_profit_or_future_input_and_only_three_current_seats(self):
        b, fs = source(DATA, self.entries[D])
        f = deepcopy(fs[b['rows'][0]['code']])
        expected = vector(f, 54)
        f['prediction'] = {'profit_rank': 900, 'promotion_rank': 999}
        f['inputs'].update(net_return=-1, sell_price=1, t_close_change=1)
        self.assertEqual(vector(f, 54), expected)
        f['inputs']['opens'] = None
        self.assertIsNone(vector(f, 54))
        self.assertEqual([k for r in b['rows'] for k in tasks(b, r['profit_rank']) if k.startswith('X3')],
                         ['X3-1','X3-2','X3-3'])
        self.assertEqual(len(list(tasks(dict(b, model_version='SD01'), 1))), 5)

    def test_invalid_roster_and_foreign_features_rejected(self):
        entry = self.entries[D]
        for b in (dict(self.board, status='EMPTY'), dict(self.board, pool_size=0),
                  dict(self.board, upstream_repository='other'), dict(self.board,T=D)):
            with patch('risk30.run.ft.read', return_value=b), self.assertRaises(ValueError):
                source(DATA,entry)
        with self.assertRaises(ValueError):
            source(DATA,dict(entry,feature_sha256='0'*64))

    def test_no_fill_excludes_loss_and_overnight_needs_both_legs(self):
        self.assertEqual(label('R1',dict(filled=False,entry_known='20261231'))[0],1)
        for key in set(SPECS)-{'R1'}:
            self.assertEqual(label(key,dict(filled=False)), (None,None,None))
        self.assertEqual(label('R4',dict(filled=True,overnight=None)), (None,None,None))
        self.assertEqual(label('R4',dict(filled=True,overnight=-.04,overnight_known='20261231')),
                         (1,'20261231',None))
        self.assertEqual(label('R5',dict(filled=True,net_return=-.06,exit_known='20261231'))[0],1)

    def test_changed_caps_and_future_limits_rejected(self):
        e = self.entries['20261228']
        b = read(DATA/'days/20261228.json')
        self.assertIsNone(limits(DATA,b,e,b['D'],None,lambda _: self.fail('future request')))
        with self.assertRaisesRegex(ValueError, 'blob'):
            limits(DATA,b,e,D,None,lambda _:b'bad')
        cap = read(self.root/'limits/20261228.json')
        with self.assertRaisesRegex(ValueError, 'changed'):
            limits(DATA,b,e,D,dict(cap,blob='a'*40),None)

    def test_new_night_repeat_and_late_run_never_rewrite(self):
        # In-memory isolated clock fixture. No forecast is saved to the live ledger.
        e = self.entries[D]
        idx = dict(self.index,as_of=D,days=[e])
        def at_snapshot(path):
            if path == DATA/'forward-training/index.json':
                return idx
            if path == DATA/'latest.json':
                return self.board
            return read(path)
        with patch('risk30.run.ft.read',side_effect=at_snapshot):
            old = build(DATA,{},NIGHT)
            old.pop('audit.json')
            self.assertFalse(old['days/'+D+'.json']['frozen'])
            late = build(DATA,old,LATE,advance=True)
            self.assertIsNone(late['latest.json']['latest_frozen'])
            with patch('risk30.run.receipt',return_value=(False,'missing')), self.assertRaises(ValueError):
                build(DATA,old,NIGHT,advance=True)
            with patch('risk30.run.receipt',return_value=(True,'test')):
                first = build(DATA,old,NIGHT,advance=True)
            self.assertEqual(first['latest.json']['latest_frozen'],D)
            self.assertEqual(len(first['frozen/'+D+'.json']['tasks']['R1']),54)
            repeat = build(DATA,{p:v for p,v in first.items() if p!='audit.json'},NIGHT,advance=True)
            self.assertEqual(first,repeat)
            tamper = deepcopy(first)
            tamper.pop('audit.json')
            tamper['frozen/'+D+'.json']['tasks']['R1'].pop()
            with self.assertRaises(ValueError):
                build(DATA,tamper,LATE)
        self.assertFalse(can_seal(self.board,'pinned_reconstruction',NIGHT))
        self.assertFalse(can_seal(self.board,'at_freeze',NIGHT.replace(hour=18)))

    def test_cannot_change_prior_outcomes_or_mark_reconstruction_as_training(self):
        e = self.entries['20261207']
        old = load(self.root)
        path = 'days/20261207.json'
        first = old[path]['rows'][0]
        old[path]['rows'][0]['filled'] = not first['filled']
        with self.assertRaisesRegex(ValueError, 'changed confirmed'):
            collect(DATA,e,D,old,{}, {k:[] for k in SPECS},None)
        rows = {k:[] for k in SPECS}
        collect(DATA,e,D,{}, {}, rows,None)
        self.assertTrue(all(r['x'] is None for r in rows['R1']))

    def test_integrity_and_publication_boundary(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            old = load(self.root)
            write(root,dict(old,**{'audit.json':read(self.root/'audit.json')}))
            self.assertEqual(old,load(root))
            (root/'latest.json').write_bytes(encode({}))
            with self.assertRaisesRegex(ValueError,'changed'):
                load(root)
        with patch('risk30.publish.subprocess.check_output',return_value=b'docs/data/latest.json\0'):
            with self.assertRaises(ValueError):
                changes()
        with self.assertRaisesRegex(ValueError,'missed'):
            timely(['docs/data/risk/frozen/20261231.json'],LATE)

    def test_public_index_explains_every_dated_row(self):
        old = load(self.root)
        idx = old['latest.json']
        for day in idx['days']:
            page = old['days/'+day['d']+'.json']
            self.assertEqual(digest(page),day['sha256'])
            self.assertEqual(len(page['rows']),day['n'])
            if day['d'] <= D:
                self.assertFalse(page['frozen'])
                self.assertTrue(all(t['base'] is None and not t['active'] and not t['candidate']
                                    for row in page['rows'] for t in row['tasks'].values()))
        self.assertEqual(idx['tasks']['R3']['historical']['rows'],490)
