import unittest
from types import SimpleNamespace
from unittest.mock import patch

import engine
import autocut
import editorial
import visual_proof
from test_editorial import source


class VisualProofTests(unittest.TestCase):
    def test_grain_advice_does_not_establish_a_cut(self):
        p = editorial.source_profile(source('挑选黑芝麻，掰开看看里面是不是白色的'), '芝麻')
        self.assertEqual(p['feature'], '颗粒外观')
        for goal in ['芝麻糊', '黑芝麻饼', '黑芝麻丸', '芝麻酱']:
            with self.subTest(goal=goal):
                self.assertFalse(visual_proof.GRAINS.fullmatch(goal))
        self.assertNotEqual(editorial.source_profile(source('芝麻糊冲泡'), '芝麻糊')['feature'], '颗粒外观')
        self.assertNotEqual(editorial.source_profile(source('无关画面'), '芝麻')['feature'], '颗粒外观')
        for goal in ['黑芝麻丸', '芝麻油', '黑芝麻饼', '芝麻糊']:
            self.assertEqual(editorial.focus(goal), goal)
            self.assertTrue(editorial.source_profile(source('这款' + goal), '芝麻')['reason'])
        self.assertEqual(editorial.focus('核桃乳'), '核桃乳')

    def test_ingredient_use_requires_coating_evidence(self):
        p = editorial.source_profile(source('椰蓉小方切块，在椰蓉里打个滚'), '椰蓉')
        self.assertEqual(p['feature'], '裹料展示')
        self.assertNotEqual(editorial.source_profile(source('椰蓉小方，搅拌牛奶'), '椰蓉')['feature'], '裹料展示')

    def rows(self, goal='柿饼', speech='柿饼掰开看看'):
        profile = editorial.source_profile(source(speech), goal)
        topic = visual_proof.topic_for(profile)
        result = []
        margins = [-2, 4, 0, 1.99, 3, 2, -4, 6]
        if topic == '冲泡变化':
            margins = [-2, 7, 0, 4.99, 6, 5, -4, 8]
        for i, margin in enumerate(margins):
            row = dict(proof=profile, source=0, anchor=i + .5, description='局部特写',
                       length=2, movement=0, verified=False, confirmedActions=[], overlay=0)
            scores = [40+margin, 20, 40, 38]
            if topic == '冲泡变化':
                scores.extend([37, 35, 35, 34, 40, 39, 38])
            row['visualProof'] = visual_proof.classify(row, topic, engine.np.array(scores))
            result.append(row)
        return result

    def test_distractors_excluded_and_clips_retained(self):
        rows = self.rows()
        for variant in range(3):
            clips = editorial.arrange(rows, variant)
            self.assertCountEqual([r['anchor'] for r in rows], [r['anchor'] for r in clips])
            captions = editorial.script(clips, '柿饼', variant)
            self.assertIn('柿饼', captions[0])
            self.assertIn('颜色', captions[2])
            for row, line in zip(clips, captions):
                if line:
                    self.assertGreaterEqual(row['visualProof']['margin'], 2)
        rows[1]['overlay'] = 1
        self.assertFalse(visual_proof.supports(rows[1], '切面状态'))

    def test_grain_and_porridge_and_kernel(self):
        for goal, speech, answer in [('芝麻', '黑芝麻掰开', '颗粒'),
                                     ('小米粥', '小米粥热水冲泡', '米粒'),
                                     ('核桃', '核桃仁特写', '厚度')]:
            clips = editorial.arrange(self.rows(goal, speech), 0)
            lines = editorial.script(clips, goal, 0)
            self.assertIn(answer, lines[2])
            self.assertNotIn('切面', ''.join(lines))

    def test_no_detail_no_unsubstantiated_claims(self):
        for size in (1, 2, 3):
            clips = editorial.arrange(self.rows()[:size], 0)
            lines = editorial.script(clips, '柿饼', 0)
            self.assertEqual([x for x in lines if x], ['柿饼实拍'])

    def test_dry_grains_are_not_prepared_porridge(self):
        scores = engine.np.array([43, 44, 30, 31, 30, 29, 32, 31, 42, 36, 34])
        result = visual_proof.classify({}, '冲泡变化', scores)
        self.assertFalse(result['supported'])
        self.assertEqual(result['rival'], visual_proof.DRY[0])
        wet = scores.copy()
        wet[8] = 39
        self.assertTrue(visual_proof.classify({}, '冲泡变化', wet)['supported'])
        wet[5] = 42
        self.assertTrue(visual_proof.classify({}, '冲泡变化', wet)['supported'])
        self.assertFalse(visual_proof.classify({}, '冲泡变化', wet[:-3])['supported'])
        clips = self.rows('小米粥', '小米粥热水冲泡')
        self.assertFalse(visual_proof.supports(clips[3], '冲泡变化'))
        self.assertTrue(visual_proof.supports(clips[5], '冲泡变化'))

    def test_clarity_and_retake_recommendations(self):
        rows = self.rows()
        rows[7].update(texture=3, cropCost=2.3)
        rows[1].update(texture=21, cropCost=.5)
        clips = editorial.arrange(rows, 0)
        self.assertIs(clips[0], rows[1])
        lines = editorial.script(clips, '柿饼', 0)
        shots = [SimpleNamespace(source=0, anchor=r['anchor'], text=t) for r,t in zip(clips,lines)]
        sources = [dict(assetId='one', picture=dict(zoom=zoom)) for zoom in (1.55, 1.56)]
        plan = editorial.strategy(clips, shots, '柿饼', sources=sources)
        self.assertIn('另一机位', plan['missing'])
        self.assertIn('第2镜放大过多', plan['missing'])
        self.assertIn('切开后内部纹理', plan['missing'])
        self.assertNotIn('第1镜放大过多', plan['missing'])
        self.assertIn('近景匹配（模型）', plan['evidence'])

    def test_wrong_anchor_and_unanswered_question_block_export(self):
        rows = self.rows()
        trace = dict(inventory=rows, sourceChecks=[dict(rows[0]['proof'], source=0)],
                     editorialPlan=True, goal='柿饼')
        shots = [dict(source=0, anchor=r['anchor'], text='柿饼什么样？') for r in rows[:2]]
        sources = [dict(start=i, end=i+1, inPoint=3, outPoint=4) for i in (0, 1)]
        report = dict(warnings=[], problems=[])
        with patch('clip_evidence.read_frame', return_value=[]):
            editorial.review(None, sources, shots, trace, SimpleNamespace(subtitles=True, voice=False), report)
        issues = ''.join(report['problems'])
        for term in ['近景支持', '未落在实际选段内', '只有提问']:
            self.assertIn(term, issues)

    def test_cover_zoom_preference_respects_evidence_and_avoidance(self):
        rows = self.rows('核桃', '核桃仁特写')
        clear = dict(rows[1], assetId='a', texture=9, match=-3, fingerprint='00', coverZoom=1.55)
        soft = dict(rows[7], assetId='b', texture=18, match=0, fingerprint='ff', coverZoom=2.7)
        def first(other, avoid=()):
            return autocut.rank_pool([soft, other], avoid, 1, 0)[0]['assetId']
        self.assertEqual(first(clear), 'a')
        self.assertEqual(first(dict(clear, coverZoom=1.56)), 'b')
        self.assertEqual(first(dict(clear, visualProof={})), 'b')
        self.assertEqual(first(dict(clear, proof=dict(clear['proof'], caution='未确认'))), 'b')
        self.assertEqual(first(clear, [dict(assetId='a', inPoint=1, outPoint=2)]), 'b')


if __name__ == '__main__':
    unittest.main()
