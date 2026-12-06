import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from cascade.model import FEATURES, ROOT, load_model, percentiles, score


class CascadeModelTest(unittest.TestCase):
    def setUp(self):
        self.m = load_model()
        self.d = "20261204"
        self.rows = [
            dict(date=self.d, ts_code=c, name="fixture", f={
                f: None if (i+j) % 5 == 0 else .01*(i+1)*(j-3) for j, f in enumerate(FEATURES)
            }) for i,c in enumerate(("000001.SZ", "600123.SH", "000333.SZ"))
        ]

    def test_frozen_independent_head_values_and_order(self):
        ranked = score(self.m, self.rows, self.d)
        self.assertEqual([r["code"] for r in ranked], ["600123.SH", "000001.SZ", "000333.SZ"])
        self.assertEqual([r["promotion_rank"] for r in ranked], [2,3,1])
        self.assertEqual([r["profit_rank"] for r in ranked], [1,2,3])
        for r,p,s in zip(ranked, [.31884695381988215,.28478847205231966,.33276454168917113],
                         [.12105467000694321,.1149051689228271,.029543723180597517]):
            self.assertAlmostEqual(r["promotion_probability"],p,places=13)
            self.assertAlmostEqual(r["profit_score"],s,places=13)

    def test_pool_order_and_membership(self):
        before = copy.deepcopy(self.rows)
        self.assertEqual(score(self.m,self.rows,self.d), score(self.m,list(reversed(self.rows)),self.d))
        self.assertEqual(self.rows,before)
        empty = {f:None for f in FEATURES}
        rows=[dict(ts_code=f"600{i:03d}.SH",name="平分",date=self.d,f=empty) for i in reversed(range(12))]
        self.assertEqual([r["code"] for r in score(self.m,rows,self.d)], sorted(r["ts_code"] for r in rows))
        self.assertEqual(score(self.m, [], self.d), [])
        self.assertEqual(percentiles([6,3,3,None]), [1,.25,.25,.5])

    def test_reject_bad_features_dates_or_duplicate(self):
        with self.assertRaises(ValueError):
            score(self.m,self.rows+self.rows,self.d)
        with self.assertRaises(ValueError):
            score(self.m,[], "20261130")
        for edit in (lambda r:r.update(date="20261203"), lambda r:r.update(ts_code="300001.SZ"),
                     lambda r:r["f"].pop("bias60"), lambda r:r["f"].update(opens=float("nan")),
                     lambda r:r["f"].update(turnover=False)):
            r=copy.deepcopy(self.rows[0]);edit(r)
            with self.assertRaises(ValueError):
                score(self.m,[r],self.d)

    def test_freeze_dates_and_targets(self):
        tr=self.m["training"]
        self.assertEqual(tr["ridge_labels"],tr["ridge_closed"]+tr["ridge_cash"])
        self.assertEqual(self.m["exit_clock"],"13:01")
        for f in tr["promotion_folds"]:
            self.assertLess(f["fit_max_label"], f["calibration_first_signal"])
            self.assertLess(f["calibration_max_label"], f["asof"])
        self.assertLess(tr["max_label_date"],self.m["effective_from"])

    def test_model_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            b=(ROOT/"artifacts/frozen-model.json").read_bytes()
            p=Path(d)/"weights.json";p.write_bytes(b+b" ")
            with self.assertRaisesRegex(ValueError,"digest mismatch"):
                load_model(p, expected_sha256=hashlib.sha256(b).hexdigest())
            with self.assertRaisesRegex(ValueError,"trusted model digest"):
                load_model(p)
