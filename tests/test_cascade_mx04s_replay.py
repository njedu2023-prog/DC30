"""Published historical rankings are immutable. Settlements are joined separately."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from cascade import forward_training as ft, mx04s_replay as replay

DATA = replay.DATA


class ReplayTests(unittest.TestCase):
    def test_reproduce_published_ranks_without_labels(self):
        read = ft.read
        def only_features(path):
            self.assertIn(path.relative_to(DATA).parent.as_posix(),
                          ('days', 'forward-training', 'forward-training/features'))
            return read(path)
        with patch.object(ft, 'read', side_effect=only_features):
            generated = replay.build(DATA)
            published = replay.load_replays(DATA)
        self.assertEqual(len(published), 12)
        self.assertEqual((min(published), max(published)), ('20261214','20261229'))
        self.assertEqual(sum(len(d['rows']) for d in published.values()), 413)
        replay.check_reproduction(generated, published)
        for day in published.values():
            self.assertEqual([r['mx04s_role'] for r in day['rows'][:3]], ['稳健席','综合席','大赢家席'])
            self.assertTrue(all(e['D'] < day['D'] for e in day['mx04s_history']))
            for row in day['rows']:
                self.assertEqual(set(row), {'code','profit_rank','profit_score','mx04s_role',
                                            'mx04s_c_rank','mx04s_score_source',
                                            'sd01_profit_rank','sd01_profit_score'})

    def test_read_only_without_inference_or_artifact(self):
        with patch.object(replay.mx04s, 'score', side_effect=AssertionError):
            self.assertEqual(len(replay.load_replays(DATA)), 12)
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(replay.load_replays(folder), {})
            (Path(folder) / replay.FILE).write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, 'digest'):
                replay.load_replays(folder)

    def test_reject_stale_feature_or_shifted_history(self):
        read = ft.read
        for filename, key in [('forward-training/features/20261214.json', 'pool_sha256'),
                              ('days/20261214.json', 'model_sha256'),
                              ('days/20261211.json', 'U')]:
            def altered(path):
                result = read(path)
                if path == DATA / filename:
                    result[key] = 'invalid'
                return result
            with self.subTest(filename=filename), patch.object(ft, 'read', side_effect=altered):
                with self.assertRaises(ValueError):
                    replay.load_replays(DATA)
