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
        self.enterContext(patch.object(rp.scene_mix, "observed_events", return_value=[]))
        self.photo = self.enterContext(patch.object(rp, 'photo', return_value=None))

    def pick(self, title):
        self.saved['name'] = title
        return rp.picker('S', SimpleNamespace(name=title, id='123', imageUrl=''))

    def test_claims_cannot_replace_vision_or_override_history(self):
        self.assertTrue(self.pick("特级有机黑豆")["rows"][0]["selectedMatch"]["strong"])
        self.raw.update(canonical_source="OCR+口播", canonical_evidence=["有机黑豆"] * 2)
        self.assertFalse(self.pick("特级有机黑豆")["rows"])
        self.raw["_visualProduct"] = "黑豆"
        self.assertTrue(self.pick("特级有机黑豆")["rows"][0]["sourceFit"]["trial"])
        self.held.add(self.raw["id"])
        self.assertEqual(self.pick("有机黑豆")["sourceGapCode"], "HISTORY")

    def test_sales_suffix_is_not_a_finished_product_and_location_needs_support(self):
        self.assertFalse(product_query.parse("黄豆无蔗糖").auxiliary_for("黄豆"))
        self.assertTrue(product_query.parse("产自东北黄豆").presentation_prefix("黄豆"))
        self.assertFalse(product_query.parse("产自东北烘烤黄豆").presentation_prefix("黄豆"))
        self.assertFalse(product_query.parse("产自东北原味黄豆").presentation_prefix("黄豆"))
        self.assertIn("果蔬干", sm.visual_requirements(("果蔬干", "果蔬", "未明确")))

    def test_role_spans_and_phrase_boundaries(self):
        query = product_query.parse("特级烘烤腰果搭配酱料包")
        self.assertIn("工艺", [role for role, *_ in query.spans])
        for _, start, stop, word in query.spans:
            self.assertEqual(query.title[start:stop], word)
        for title in ("黄豆搭配去壳果仁", "天然黄豆赠送调料包", "黄豆官方旗舰店果仁"):
            self.assertEqual(sm.profile(title)[1:], ("黄豆", "未明确"))
        self.assertTrue(product_query.parse("玉米专用粉").auxiliary_for("玉米"))

    def test_source_conflicts_cannot_be_restored_by_delivery_or_exact_photo(self):
        self.photo.return_value = self.vector
        for title, name, seen in (
            ("木耳开袋即食", "木耳", "泡发后入汤"),
            ("月牙饼干", "饼干", "普通条状"),
            ("烘烤腰果", "腰果", "剥开生果"),
            ("手工螺旋形面条", "面条", "细长面条"),
            ("紫色饼干", "饼干", "白色饼干"),
            ("玉米专用粉", "玉米", "玉米"),
        ):
            with self.subTest(title=title), patch.object(
                rp.material_match, "delivery_groups", return_value={self.raw["id"]: "old"}
            ):
                self.raw.update(canonical_product=name, canonical_source="OCR+口播",
                                canonical_evidence=[seen, "OCR " + title, "口播 " + title])
                result = self.pick(title)
                self.assertEqual(result["rows"], [])
                self.assertEqual(result["sourceGapCode"], "EVIDENCE")
                self.assertEqual(sum(result["sourceEvidence"].values()), 1)

    def test_photo_and_text_cannot_override_visual_counterevidence(self):
        self.photo.return_value = self.vector
        self.raw.update(canonical_source="OCR+口播", canonical_evidence=["黑豆"] * 2,
                        _visualProduct="水杯")
        self.assertEqual(self.pick("黑豆")["sourceEvidence"], {"conflict": 1})
        self.raw.update(_visualProduct="黑豆")
        self.assertFalse(self.pick("黑豆干片")["rows"])

    def test_short_form_needs_independent_same_object_views(self):
        self.raw.update(canonical_product="柠檬", canonical_source="OCR+口播",
                        canonical_evidence=["柠檬脆片"] * 3, _visualProduct="柠檬")
        with patch.object(rp.scene_mix, "observed_events", return_value=[]):
            self.assertFalse(self.pick("柠檬脆片")["rows"])
        with patch.object(rp.scene_mix, "visual_detail", return_value="柠檬脆片"):
            row = self.pick("柠檬脆片")["rows"][0]
            self.assertTrue(row["sourceFit"]["trial"])
            self.assertTrue(row["selectedMatch"]["strong"])
            self.assertFalse(row["deliveryGroup"])
            self.assertEqual(row["sourceFit"]["visualLabel"], "柠檬脆片")
            self.raw["canonical_evidence"] = ["面团加工"]
            self.assertFalse(self.pick("柠檬脆片")["rows"])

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
        self.assertEqual(result['sourceEvidence'], {'conflict': 1})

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

    def test_audience_and_use_words_do_not_skip_evidence(self):
        for suffix in ("婴儿", "幼儿", "宝宝", "孕妇专用", "儿童专用", "药用", "宠物专用"):
            title = "黑豆" + suffix
            with self.subTest(title=title):
                result = self.pick(title)
                self.assertEqual(result["sourceGapCode"], "")
                self.assertEqual([r["id"] for r in result["rows"]], [self.raw["id"]])
                target = sm.profile(title)
                self.assertIsNotNone(rp.compatible(self.raw, set(), target, None, {}))
                matcher = SimpleNamespace(targets={"123": target}, products={"123": self.saved},
                                          photos={}, indexed={})
                self.assertEqual(rp.material_match.subject_gate(self.raw, "123", matcher).role, "primary")
                with patch.dict(self.raw, tags="禁止使用"):
                    self.assertEqual(self.pick(title)["sourceEvidence"], {"usage": 1})
                    self.assertIsNone(rp.compatible(self.raw, set(), target, None, {}))
                with patch.dict(self.raw, canonical_source="OCR+口播", canonical_evidence=[title] * 2):
                    self.assertEqual(self.pick(title)["sourceGapCode"], "EVIDENCE")
                self.held.add(self.raw["id"])
                self.assertEqual(self.pick(title)["sourceGapCode"], "HISTORY")
                self.held.clear()

    def test_audience_does_not_override_subject_or_shape_conflicts(self):
        self.assertEqual(self.pick("黄豆宝宝")["sourceGapCode"], "NO_MATCH")
        self.raw.update(canonical_product="核桃", product_form="带壳")
        self.photo.return_value = self.vector
        self.assertEqual(self.pick("去壳核桃儿童专用")["sourceEvidence"], {"conflict": 1})

    def test_distinct_reasons_and_history_veto(self):
        for title, code in [('官方旗舰店', 'UNKNOWN'), ('黄豆', 'NO_MATCH')]:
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
