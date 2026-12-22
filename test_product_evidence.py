import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import library
import product_evidence as pe
from engine import np


class ProductEvidence(unittest.TestCase):
    def votes(self,name='莲子'):
        en=np.zeros((3,len(pe.LABELS)))
        cn=np.zeros((4,len(pe.LABELS)))
        en[:,pe.LABELS.index(name)]=3
        cn[:,pe.LABELS.index(name)]=2
        return en,cn

    def test_must_have_two_independent_aligned_views(self):
        en,cn=self.votes()
        row={'category':'黑豆','tags':'运营','actions':['展示']}
        pe.apply(row,pe.decide(en,cn))
        self.assertEqual(library.product_tags(dict(row,video=True)),['莲子'])
        self.assertEqual(row['tags'],'运营')
        en[1:]=0
        pe.apply(row,pe.decide(en,cn))
        self.assertEqual(row['category'],'待确认')
        self.assertEqual(library.product_tags(dict(row,video=True)),[])

    def test_hints_are_not_product_or_usage_proof(self):
        en,cn=self.votes()
        en[:,pe.LABELS.index('黄豆')]=2.95
        cn[:,pe.LABELS.index('黄豆')]=2.
        row={'category':'服装','video':True}
        pe.apply(row,pe.decide(en,cn))
        self.assertEqual(row['productHint'],'莲子')
        self.assertEqual(library.product_tags(row),[])
        library.apply_product(row,'核桃','人工修正')
        self.assertNotIn('productHint',row)
        for key in ['usage','tags','sku']:
            self.assertNotIn(key,row)

    def test_preserve_review_ocr_and_overrides(self):
        en,cn=self.votes()
        for flags in [dict(reviewed=True),dict(productOverride='核桃'),dict(products=['花生','黄油']),
                      dict(categorySource='画面文字'),dict(categorySource='已有标签')]:
            row=dict(category='核桃',**flags)
            pe.apply(row,pe.decide(en,cn))
            self.assertEqual(row['category'],'核桃')
        en,cn=self.votes('试吃')
        row=dict(category='服装')
        pe.apply(row,pe.decide(en,cn))
        self.assertEqual(row['category'],'待确认')

    def test_no_partial_snapshot_on_bad_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            (path/pe.VERSION).write_bytes(b'previous')
            with self.assertRaises(ValueError):
                pe.publish(path,['one'],np.zeros((1,3,768)),np.zeros((1,4,512)),None,None)
            self.assertEqual((path/pe.VERSION).read_bytes(),b'previous')

    def test_no_inference_for_unavailable_model_or_fewer_than_four_frames(self):
        with tempfile.TemporaryDirectory() as folder,patch('multiframe.encode') as encode:
            row={'category':'面条'}
            pe.uploaded(Path(folder),row,[None]*4,None)
            (Path(folder)/pe.VERSION).touch()
            pe.uploaded(Path(folder),row,[None]*3,None)
            encode.assert_not_called()
            self.assertEqual(row['category'],'面条')
