import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cascade import daily, forward_training, model

DATA = Path(__file__).resolve().parents[1] / "docs/data"


class Original057Tests(unittest.TestCase):
    def setUp(self):
        self.base = model.load_model()
        self.archive = json.loads((DATA / "forward-training/features/20261211.json").read_bytes())

    def candidates(self, d):
        return [dict(ts_code=r["code"], name=r["name"], date=d, f=r["inputs"], context={})
                for r in self.archive["rows"]]

    def test_reference_full_pool_and_release_boundary(self):
        old_d = "20261211"
        new_d = model.ORIGINAL_057_START
        official = json.loads((DATA / "days/20261211.json").read_bytes())
        previous = model.score(self.base, self.candidates(old_d), old_d)
        self.assertEqual([r["code"] for r in previous], [r["code"] for r in official["rows"]])
        self.assertEqual(model.version_for_day(self.base, old_d), official["model_version"])
        self.assertEqual(model.version_for_day(self.base, new_d), model.SD01_ID)
        ranked = model._score_legacy(self.base, reversed(self.candidates(new_d)), new_d)
        # Reference scores from the independent original 057 evaluator (all 38 rows).
        encoded = "\n".join(f"{r['code']} {r['profit_score']:.10f}" for r in ranked)
        self.assertEqual(hashlib.sha256(encoded.encode()).hexdigest(),
                         "c33a3535640a8c9406bbcdd84c6bf80f784948a539272f21287cb28e2655eb17")
        research = model.score_original_057(self.base, self.candidates(old_d), old_d)
        old = {r["code"]: r for r in previous}
        for row, replay in zip(ranked, research, strict=True):
            self.assertEqual({k: row[k] for k in replay}, replay)
            ref = old[row["code"]]
            self.assertEqual((row["rank4_profit_rank"], row["rank4_profit_score"]),
                             (ref["profit_rank"], ref["profit_score"]))
            for k in ("promotion_probability", "promotion_rank", "base_profit_score", "base_profit_rank"):
                self.assertEqual(row[k], ref[k])

    def test_empty_pool_and_integrity(self):
        date = model.ORIGINAL_057_START
        self.assertEqual(model.score(self.base, [], date), [])
        with patch.object(model, "ORIGINAL_057_SHA256", "0"*64):
            with self.assertRaisesRegex(ValueError, "057 artifact digest mismatch"):
                model.score(self.base, [], date)

    def test_feature_freeze_records_each_model_hash(self):
        d = model.ORIGINAL_057_START
        candidates = self.candidates(d)
        day = dict(D=d, T="20261215", U="20261216", status="READY", forward=True,
                   frozen_at="2026-12-14T20:00:00+08:00", model_version=model.ORIGINAL_057_ID,
                   rows=model._score_legacy(self.base, candidates, d), upstream_sha="a"*40,
                   archive_sha="b"*40, source_pool_digest="f"*64)
        with tempfile.TemporaryDirectory() as root:
            forward_training.freeze(day, candidates, {}, self.base, day["frozen_at"], "at_freeze", root, daily.save)
            freeze = json.loads((Path(root)/"forward-training/features"/(d+".json")).read_bytes())
        self.assertEqual(freeze["model_sha256"], model.ORIGINAL_057_SHA256)
        self.assertEqual(freeze["base_model_sha256"], self.base["_artifact_sha256"])
        self.assertEqual(freeze["rank4_sha256"], model.R4_SHA256)
