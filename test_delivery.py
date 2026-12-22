"""Regression checks for the two rejected deliveries and independent new footage."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Item
from unittest import TestCase
from unittest.mock import patch

import library
import quality
import matching
import fieldcuts


class Delivery(TestCase):
    def test_recheck_photo_only_sausage(self):
        lines = ['腊肠啥样？', '拆开看整根', '整体都拍到了', '整根就是这样']
        rec = {'export': [{'text': line} for line in lines]}
        review = quality.assess(rec, [{'type': '图片', 'from': '上传'} for _ in lines])
        self.assertEqual(review['status'], '图文预览')
        self.assertEqual(len(review['blockers']), 4)
        self.assertIn('第2镜', review['blockers'][1])
        self.assertIn('静态', review['blockers'][1])

    def test_old_noodle_and_generated_media(self):
        sources = [{'type': '视频', 'from': '素材库'}, {'type': '图片', 'from': '上传'}]
        self.assertEqual(quality.assess(None, sources)['status'], '同款待核')
        sources[0]['identity'] = '同类示意'
        self.assertEqual(quality.classify(sources), '场景示意')
        self.assertTrue(quality.copy_issues([dict(text='这款面条下锅')], sources))
        self.assertFalse(quality.copy_issues([dict(text='把细面放入热汤')], sources))
        sources[1]['from'] = '生成'
        self.assertEqual(quality.classify(sources), '合成预览')

    def test_identity_checks_every_used_file(self):
        with TemporaryDirectory() as temp:
            files = [Path(temp) / str(i) for i in range(2)]
            for f in files:
                f.write_bytes(f.name.encode())
            for tags, status in [('同款:A', '同款标签一致'), ('同款:B', '同类示意'),
                                 ('同款:A 同款:B', '同类示意'), ('', '同类示意')]:
                sources = [{'slot': i, 'from': '素材库'} for i in range(2)]
                with patch('library.entry', side_effect=[dict(tags='同款：A'), dict(tags=tags)]):
                    quality.identify(sources, files)
                self.assertEqual([s['identity'] for s in sources], [status, status])
                self.assertNotEqual(sources[0]['assetId'], sources[1]['assetId'])

    def test_post_crop_blocks_two_contradictions_and_flags_ambiguity(self):
        shot = Item(text='整根腊肠', query='腊肠', purpose='外观')
        def check(diff):
            scores = matching.np.zeros((8, 3))
            scores[0] = diff
            with patch('matching.similarities', return_value=scores):
                return quality.inspect_cropped([shot], list(range(8)), [0, 24], 24)
        with self.assertRaisesRegex(ValueError, '第1镜'):
            check([-6, 5, -7])
        self.assertTrue(check([0, 0, 5]))
        self.assertFalse(check([3, 4, -5]))

    def test_blank_voice_is_stopped_after_refinement(self):
        edit = Item(shots=[Item(text='拆开看整根', query='腊肠', anchor=None)],
                    voice=True, narration='')
        with patch('flowtrace.record'):
            with self.assertRaisesRegex(ValueError, '已停止导出'):
                quality.refine(dict(edit=edit, strategy={}, notes=[]), '')

    def test_reclassification_requires_exact_file(self):
        rows = [dict(id='2c46a6385a974b7919194adf972c35f656c8c3f13efdb646d41da6ce5baf3cc0', category='红枣'),
                dict(id='a' * 64, category='红枣')]
        library.reviewed_categories(rows)
        self.assertEqual([r['category'] for r in rows], ['腊肠', '红枣'])
        self.assertNotIn('reviewed', rows[1])

    def test_recipe_prefers_one_continuous_take(self):
        rows = [(18, dict(reviewed=True, bytes=1)), (17, dict(bytes=2))]
        with patch('library.rank', return_value=rows):
            self.assertEqual(len(library.select(library.Search(goal='早餐汤面'))), 1)
            self.assertEqual(len(library.select(library.Search(goal='多种汤面对比'))), 2)

    def test_no_preset_for_arbitrary_file(self):
        with patch('library.entry', return_value={'tags': ''}), patch('library.source', return_value=Path('one')):
            with self.assertRaisesRegex(ValueError, '不一致'):
                fieldcuts.local_plan('腊肠', [Path('two')])

    def test_no_source_cannot_be_a_verified_video(self):
        q = quality.assess({'planning': {'goal': '拍一条短片'}}, [])
        self.assertEqual(q['status'], '来源待核')
        self.assertTrue(q['warnings'])

    def test_constrained_product_clip_must_not_be_inserted(self):
        import hashlib
        with TemporaryDirectory() as temp:
            photo = Path(temp) / 'pic.jpg'
            photo.write_bytes(b'still')
            rows = [dict(id=hashlib.sha256(b'still').hexdigest(), tags='同款:白面', video=False, archived=False),
                    dict(id='a', tags='同款:绿面', video=True, bytes=8, archived=False),
                    dict(id='b', tags='同款:白面 不补镜', video=True, bytes=8, archived=False),
                    dict(id='c', tags='同款:白面', video=True, bytes=8, archived=False)]
            with patch('library.catalog', return_value=rows), patch('library.source', return_value=photo):
                self.assertEqual([r['id'] for r in library.companions([photo], 100)], ['c'])
                rows.pop()
                self.assertEqual(library.companions([photo], 100), [])

