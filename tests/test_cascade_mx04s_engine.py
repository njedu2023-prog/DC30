"""D-only inference parity, without touching the official historical lists."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from cascade import mx04s

FOLDER = Path(__file__).resolve().parents[1] / "docs/data/forward-training/features"


class MX04SInference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = [json.loads(p.read_bytes()) for p in sorted(FOLDER.glob("202612*.json"))
                    if "20261207" <= p.stem <= "20261229"]

    def test_frozen_walk_parity(self):
        # Historical diagnostics before activation. Digest computed from the
        # original 12 independent D snapshots of S and C using all 413 stocks.
        self.assertEqual(len(self.docs), 17)
        reference = []
        for i, doc in enumerate(self.docs[5:], 5):
            prior = {row["code"] for d in self.docs[i-5:i] for row in d["rows"]}
            scores = mx04s.score(doc["D"], doc["rows"], prior)
            for row in doc["rows"]:
                code = row["code"]
                pred = row["prediction"]
                result = scores[code]
                reference.append((doc["D"], code, result["profit_rank"], result["mx04s_c_rank"]))
                self.assertEqual(pred["profit_rank"], result["sd01_profit_rank"])
                self.assertAlmostEqual(pred["profit_score"], result["sd01_profit_score"], places=12)
                if result["mx04s_score_source"] == "SD01":
                    self.assertEqual(result["profit_score"], result["sd01_profit_score"])
        self.assertEqual(len(reference), 413)
        raw = json.dumps(sorted(reference), separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "6cd44a9fe64f706dded694d48dc15523041e3173518f7fc099010c1c5bd8556b")

    def test_tiny_pools_and_input_order(self):
        self.assertEqual(mx04s.score("20261230", [], set()), {})
        for n in (1, 2, 3, 4, 5, 6, 9):
            rows = self.docs[-1]["rows"][:n]
            pred = mx04s.score("20261230", rows, set())
            self.assertEqual(set(pred), {r["code"] for r in rows})
            self.assertEqual(sorted(r["profit_rank"] for r in pred.values()), list(range(1, n + 1)))
            self.assertEqual([r["mx04s_role"] for r in pred.values()],
                             ["稳健席", "综合席", "大赢家席"] + [None] * (n - 3) if n >= 3 else [None] * n)
            rest = list(pred.values())[3 if n >= 3 else 0:]
            ranks = [r["mx04s_c_rank"] for r in rest]
            self.assertEqual(ranks, sorted(ranks))
            altered = [dict(r, exit_price=90, y=.20) for r in reversed(rows)]
            self.assertEqual(pred, mx04s.score("20261230", altered, set()))
            json.dumps(pred, allow_nan=False)

    def test_reject_invalid_inputs_and_artifact(self):
        item = self.docs[-1]["rows"][0]
        malformed = dict(item, prediction=dict(item["prediction"], sd01_t=float("nan")))
        for rows, history in [([item, item], set()), ([malformed], set()), ([item], None)]:
            with self.assertRaises(ValueError):
                mx04s.score("20261230", rows, history)
        with patch.object(mx04s, "MANIFEST_SHA256", "1" * 64), self.assertRaisesRegex(ValueError, "digest"):
            mx04s.verify()
