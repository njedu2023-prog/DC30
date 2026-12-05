import tempfile
import unittest
from pathlib import Path
from scripts import materialize_rank_vintages as v


class Cutoff(unittest.TestCase):
    def test_future_commit_excluded(self):
        d=v.bound('20261204');s=int(d.timestamp());self.assertEqual(d.isoformat(),'2026-12-04T23:59:59+08:00')
        self.assertEqual(v.asof([('later',s+1),('exact',s),('older',s-60)],d),('exact',s))
        self.assertEqual(v.asof([('later',s+1)],d),(None,None))

    def test_git_blob_uses_raw_bytes_and_length(self):
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/'x';f.write_bytes(b'hello\n')
            self.assertEqual(v.blob_file(f),('ce013625030ba8dba906f756967f9e9ca394464a',6))
            self.assertEqual(v.blob_bytes(f.read_bytes()),v.blob_file(f)[0])
