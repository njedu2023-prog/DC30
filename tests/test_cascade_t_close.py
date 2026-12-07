import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from cascade.daily import save
from cascade.t_close import refresh_t_closes
from cascade.source import rawkey


class CloseChangeTests(unittest.TestCase):
    def test_matches_frozen_codes_on_T_and_never_reads_a_future_close(self):
        t = '20261207'
        key = rawkey(t, 'daily')
        src = Mock(head='1'*40, index={key:'2'*40})
        src.read.return_value = (
            'trade_date,ts_code,pre_close,open,high,low,close,vol\n'
            '20261207,B,10,10,10,9,9,100\n'
            '20261207,A,10,9,11,9,11,100\n'
            '20261207,F,10,9,10,9,10,100\n'
            '20261207,S,10,10,10,10,10,0\n'
            '20261207,X,0,9,11,9,11,100\n'
            '20261204,Q,10,10,11,10,11,100\n').encode()
        day = dict(D='20261204', T=t, rows=[{'code':c} for c in 'ABFSXQ'], status='BACKTEST')
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/'t-close/20261204.json'
            def run(as_of):
                refresh_t_closes([day],src,as_of,Path(tmp),save)
                return json.loads(dest.read_bytes())
            self.assertEqual(run('20261204')['status'], 'PENDING')
            src.read.assert_not_called()
            result = run(t)
            self.assertEqual(result['changes'], dict(A=.1,B=-.1,F=0,S=None,X=None,Q=None))
            self.assertEqual(result['source_blob'],'2'*40)
            run('20261208')
            src.read.assert_called_once_with(key)
            src.index.clear()
            self.assertEqual(run(t)['status'], 'MISSING')
            self.assertTrue(all(x is None for x in run(t)['changes'].values()))
