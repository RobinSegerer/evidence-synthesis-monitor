import unittest,tempfile
from pathlib import Path
import numpy as np
from analysis import flags_for, prepare, normalized, fit_nb
from storage import Store
from demo import demo
from collect import get_slice

class TestCore(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(flags_for('A systematic review and meta-analysis')['both'],1)
        self.assertEqual(flags_for('Adherence to CBT protocols: A systematic review')['sr_only'],1)
        self.assertIsNone(flags_for('A systematic review protocol'))
        self.assertEqual(flags_for('Network meta-analysis')['ma_only'],1)
        self.assertEqual(flags_for('A scoping review')['other'],1)
        self.assertEqual(flags_for('A systematic literature review')['sr'],1)
    def test_demo(self):
        d,s=demo(); f,w,q=prepare(d,s); a=normalized(f)
        self.assertEqual(q['included'],24)
        self.assertTrue((a.sr+a.ma==a.sr_only+a.ma_only+2*a.both).all())
        self.assertTrue((a.all_syntheses==a.sr_only+a.ma_only+a.both+a.other).all())
        for m in ('sr','ma','all_syntheses'): self.assertAlmostEqual(a[m].sum(),a['exp_'+m].sum())
        self.assertAlmostEqual((a.adjusted_gap_pp*a.n).sum(),0,places=7)
        score,curve,stats=fit_nb(a,'ma'); self.assertTrue(np.isfinite(score.mid_quantile).all()); self.assertTrue((curve.pi_low<=curve.pi_high).all())
        f2,w2,q2=prepare(d,s[1:]); self.assertEqual(q2['missing'],1); self.assertEqual(q2['included'],23)
    def test_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'test.sqlite',dsn=''); d,s=demo(); store.put_dataset(d['id'],d['config'],d['institutions']); r=s[0]; payload={k:v for k,v in r.items() if k not in ('institution','year')}; store.put_slice(d['id'],r['institution'],r['year'],payload); self.assertEqual(store.done(d['id']),{(r['institution'],r['year'])}); self.assertEqual(store.slices(d['id'])[0]['n'],r['n']); store.put_slice(d['id'],r['institution'],r['year'],payload); self.assertEqual(len(store.slices(d['id'])),1)
    def test_incomplete_groups(self):
        class Mock:
            def get(self,endpoint,params):
                return {'group_by':[{'key':'3201','count':8}]} if 'group_by' in params else {'meta':{'count':10}}
        cfg=dict(field_id=32,language='en',extra_affiliations={},search_terms=['review'])
        with self.assertRaises(RuntimeError): get_slice(Mock(),cfg,'I1',2025)
if __name__=='__main__': unittest.main()
