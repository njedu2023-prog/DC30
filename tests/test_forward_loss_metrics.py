import hashlib,json,tempfile,unittest
from pathlib import Path
from research.forward_loss_metrics import report_book

class ProspectiveMetrics(unittest.TestCase):
    def fixture(self,base,returns,asof='20261208'):
        (base/'settlements').mkdir()
        ranks=[dict(ts_code=c,old_rank=a,new_rank=b) for c,a,b in [('A',1,1),('B',2,3),('C',3,2)]]
        f=dict(schema='dc30.forward-loss.freeze.v1',D='20261204',T='20261207',U='20261208',timing='PRE_ENTRY',rows=ranks)
        p=base/'freeze.json';p.write_text(json.dumps(f))
        r=dict(D=f['D'],T=f['T'],U=f['U'],asof=asof,freeze_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
               rows=[dict(x,status='CLOSED' if y is not None else 'MISSING',net_return=y) for x,y in zip(ranks,returns)])
        p=base/'settlements'/'receipt.json';p.write_text(json.dumps(r));return p,r
    def test_shared_unknown_cancels_only_in_difference(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);self.fixture(base,[None,-.02,.06])
            r=report_book([base],'20261208')
            self.assertEqual(r['paired_dates'],0);self.assertIsNone(r['mean_new_on_paired'])
            self.assertAlmostEqual(r['mean_delta_on_identified_changes'],.04)
    def test_absent_price_not_cash_and_pre_due_not_settled(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);p,r=self.fixture(base,[.02,0,None],asof='20261207')
            self.assertEqual(report_book([base],'20261207')['at_or_past_planned_exit_days'],0)
            r['asof']='20261208';r['rows'][2].update(status='NO_FILL')
            p.write_text(json.dumps(r))
            with self.assertRaises(ValueError):report_book([base],'20261208')
