import base64
import gzip
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts.render_allrank_history import LAYOUT, NULL, SCALE, compact, encode, render


class TestAllRankHistory(unittest.TestCase):
    def fixture(self, root):
        d='20260107'
        dates=[dict(D='20260106',state='预热未排名',n=3),dict(D=d,state='已出榜',n=3)]
        rows=[dict(D=d,T='20260108',U='20260109',pool=3,
                   code='00000'+str(i)+'.SZ',name='测试'+str(i),rank=i,promotion_rank=4-i,
                   filled=f,s10=s10,s13=s13,n10=x,n13=y,e10=a,e13=b)
              for i,f,s10,s13,x,y,a,b in [
                  (1,True,'已平仓','顺延平仓',-.123456781,.214567892,'20260109','20260112'),
                  (2,False,'开盘涨停未买','开盘涨停未买',0.0,0.0,None,None),
                  (3,True,'未核实','持仓待退出',None,None,None,None)]]
        rp=root/'rows.jsonl.gz';dp=root/'dates.json'
        dp.write_text(json.dumps(dates))
        with gzip.open(rp,'wt') as z:
            for r in rows:z.write(json.dumps(r)+'\n')
        return rp,dp

    def test_all_statuses_counts_and_embedded_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            files=self.fixture(Path(tmp));m,by=encode(*files)
            self.assertEqual(m['dates'][1][7:9],[2,2])
            self.assertEqual(m['dates'][0][4],0)
            self.assertEqual(m['extra'],{'20260107:1:1':'20260112'})
            data=base64.b64decode(by['2026'])
            rec=[LAYOUT.unpack_from(data,i*LAYOUT.size) for i in range(3)]
            self.assertEqual([v[1] for v in rec],[3,2,1])
            self.assertEqual(rec[0][-2:],(round(-.123456781*SCALE),round(.214567892*SCALE)))
            self.assertEqual(rec[1][-2:],(0,0));self.assertEqual(rec[2][-2:],(NULL,NULL))
            self.assertEqual(m['summary'][0][1][:4],[1,1,1,1]);self.assertEqual(m['summary'][1][1][8:], [1,0]);self.assertEqual(m['summary'][2][1][8:], [0,1])

    def test_files_are_self_contained(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);files=self.fixture(root);out=root/'逐日全排名.html';site=root/'site'
            render(*files,out,site_dir=site,zipped=True)
            self.assertTrue(out.exists());self.assertNotIn('<script src=',out.read_text())
            self.assertIn('<script src="data-2026.js">',(site/'index.html').read_text())
            with zipfile.ZipFile(out.with_suffix('.zip')) as z:self.assertEqual(z.read(out.name),out.read_bytes())
            self.assertNotIn('</script>',compact('</script>alert(1)'))
