"""Cross-category retrieval contracts. No real shop or remote connections."""
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import product_query
import related_preview as rp
import sku_match as sm
from test_sku_match import distinct_views, independent_pair


class RetrievalTest(unittest.TestCase):
    def setUp(self):
        self.raw = dict(id='c' * 64, name='sample.mp4', revision=1, indexState='ready',
                        tags='已授权', canonical_product='黑豆', canonical_source=sm.labels.ASTRA)
        distinct_views(self, self.raw)
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('create table material_audit(shop,asset,data)')
        self.saved = {'name': '黑豆'}
        self.held = set()
        self.vector = np.eye(1, 768)[0]
        self.views = {self.raw['id']: independent_pair(self.vector)}
        for module, name, result in (
            (rp.b, 'connect', db), (rp.b, 'products', {'123': self.saved}),
            (rp.service, 'scope', 'S'), (rp.material_match, 'shops', ['S']),
            (rp.library, 'catalog', [self.raw]), (rp.material_match, 'edit_links', ({}, self.held)),
            (rp.material_match, 'delivery_groups', {}), (rp.sku_images, 'views', self.views),
            (rp, 'trial_priority', (1, True)),
        ):
            self.enterContext(patch.object(module, name, return_value=result))
        self.photo = self.enterContext(patch.object(rp, 'photo', return_value=None))

    def pick(self, title):
        self.saved['name'] = title
        return rp.picker('S', SimpleNamespace(name=title, id='123', imageUrl=''))

    def test_primary_and_roles(self):
        query = product_query.parse('荞麦面干拌面家用酱料包袋装')
        self.assertIn('荞麦面', query.terms)
        self.assertIn('酱料包', query.accessories)
        self.assertIn('袋装', query.attributes)
        self.assertTrue(query.uses)
        self.assertEqual(sm.profile(query.title)[1:], ('荞麦面', '主食面条'))
        self.assertEqual(sm.profile('紫小豆粒新货杂粮')[1], '紫小豆')
        self.assertEqual(sm.profile('黄豆搭配酱料包')[2], '未明确')
        self.assertNotEqual(sm.profile('黑芝麻糖')[1], '黑芝麻')

    def test_gallery_scored_before_disagreement_but_different_product_cannot_pass(self):
        self.photo.return_value = self.vector
        with patch.object(rp.sku_images, 'independent_scores',
                          wraps=rp.sku_images.independent_scores) as score:
            result = self.pick('黄豆')
        score.assert_called_once()
        self.assertFalse(result['rows'])
        self.assertEqual(result['sourceGapCounts'], {'identity': 1})

    def test_longer_visual_subject_and_mixed_selection(self):
        self.raw['canonical_product'] = '香酥黑豆'
        result = self.pick('香酥黑豆')
        self.assertEqual(result['sourceTerm'], '香酥黑豆')
        self.assertEqual(len(result['rows']), 1)
        self.assertFalse(result['sourceGapCode'])
        self.assertFalse(result['rows'][0]['deliveryGroup'])
        self.assertFalse(self.pick('黄豆搭配香酥黑豆')['rows'])
        with self.assertRaises(ValueError):
            rp.shared_target('黑豆', ['a', 'b'], {'a': sm.profile('黑豆'), 'b': sm.profile('黄豆')})

    def test_distinct_reasons_and_history_veto(self):
        for title, code in [('官方旗舰店', 'UNKNOWN'), ('黑豆宠物专用', 'RESTRICTED'),
                            ('黄豆', 'NO_MATCH')]:
            with self.subTest(title=title):
                self.assertEqual(self.pick(title)['sourceGapCode'], code)
        self.held.add(self.raw['id'])
        self.assertEqual(self.pick('黑豆')['sourceGapCode'], 'HISTORY')
        self.held.clear()
        self.raw['canonical_source'] = 'OCR'
        self.assertEqual(self.pick('黑豆')['sourceGapCode'], 'EVIDENCE')
        self.raw['tags'] = '禁止使用'
        self.assertNotEqual(self.pick('黑豆')['sourceGapCode'], 'HISTORY')
        self.assertEqual(rp.gap_reason(sm.profile('黑豆'), {'a': 'history', 'b': 'photo'})[0],
                         'EVIDENCE')

    def test_generic_name_does_not_auto_start_qualified_trial(self):
        target = ('烘焙黑豆', '黑豆', '未明确')
        self.assertTrue(rp.needs_review(self.raw, target, (None, None)))
        self.raw['canonical_evidence'] = ['多角度展示烘焙黑豆']
        self.assertFalse(rp.needs_review(self.raw, target, None))

    def test_category_cannot_prove_colour_or_flavour(self):
        self.assertTrue(product_query.parse('紫色豆粒').missing_variant('豆粒', '白色豆粒'))
        self.assertFalse(product_query.parse('紫色豆粒').missing_variant('豆粒', '紫豆粒'))
        self.assertFalse(product_query.parse('青白调味粉').missing_variant('调味粉', '调味粉'))
        self.assertTrue(product_query.parse('香草味饼干').missing_variant('饼干', '原味饼干'))

    def test_opposite_forms_and_photo_threshold(self):
        self.raw['canonical_evidence'] = ['多个镜头展示带壳和剥壳过程']
        self.assertTrue(sm.variant_problem(self.raw, sm.profile('黑豆去壳')))
        self.assertEqual(sm.form('不带壳'), '去壳')
        self.photo.return_value = -self.vector
        self.assertEqual(self.pick('黑豆')['sourceGapCounts'], {'photo': 1})
