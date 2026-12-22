import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

import library
import subtitle_product as sub


def source(*frames,voice=''):
    return dict(ocr='ready',audio='ready',speech=[dict(text=voice)],screens=[
        dict(time=round(.3+2*i,2),lines=[dict(text=line) for line in text.split('|')])
        for i,text in enumerate(frames)])


def row(label='待确认',**extra):
    return dict(id='a'*64,category=label,video=True,indexState='ready',name='1.mp4',
                tags='',archived=False,revision=1,**extra)


class TestSubtitles(unittest.TestCase):
    def setUp(self):
        # A real shop may enable import-wide authorization. Use an empty library
        # so these tests can detect any rights accidentally added by inference.
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(library,'BASE',self.root))

    def test_import_policy_is_independent_of_subtitle_inference(self):
        (self.root/'import-authorization.json').write_text('{"importedVideos":true}',encoding='utf8')
        item=row()
        self.assertEqual(library.usage(item),'导入授权')
        result=sub.apply(item,source('桂圆抱莲子','桂圆抱莲子'))
        self.assertEqual(library.usage(result),'导入授权')
        self.assertFalse(library.licensed(dict(result,tags='未授权')))
        self.assertFalse(library.product_group(result))

    def test_repeated_silent_title_and_anchors(self):
        result=sub.apply(row(),source('桂圆抱莲子','桂圆抱莲子|里面有莲子'))
        self.assertEqual(library.product_tags(result),['桂圆抱莲子'])
        self.assertFalse(library.product_group(result))
        self.assertFalse(library.licensed(result))
        self.assertEqual(result['subtitleProduct']['points'][1],dict(time=2.3,name='桂圆抱莲子'))

    def test_not_a_recipe_or_a_comparison(self):
        for text in ('黄焖酱150g','放入酱油','不用核桃','这不是黄油','相比黄油','配料表|黄油',
                     '核桃|红枣|芝麻','花生味饼干','花生味','蘸饺子、蒸鱼都行'):
            with self.subTest(text=text):
                self.assertEqual(library.product_tags(sub.apply(row(),source(text,text))),[])

    def test_ambiguity_and_same_frame(self):
        for info in (source('核桃|核桃'),source('核桃','核桃','花生','花生'),
                     source('核桃','核桃',voice='这不是核桃')):
            result=sub.apply(row(),info)
            self.assertEqual(result['subtitleProduct']['state'],'candidate')
            self.assertFalse(library.product_tags(result))

    def test_complete_name_and_conflict(self):
        result=sub.apply(row('小米',categorySource='Astra 多帧核验'),
                         source('免炖小米粥','免炖小米粥',voice='这款免炖小米粥'))
        self.assertEqual(library.product_tags(result),['免炖小米粥','小米粥'])
        self.assertEqual(library.target_category('小米粥，15秒'),'小米粥')
        result=sub.apply(row('椰蓉',categorySource='Astra 多帧核验'),
                         source('我们家的椰蓉小方','椰蓉小方','做椰蓉小方',voice='椰蓉小方'))
        self.assertEqual(result['subtitleProduct']['state'],'conflict')
        self.assertEqual(library.product_tags(result),['椰蓉'])

    def test_manual_protection_and_new_name(self):
        info=source('品名：荞麦脆卷','产品名称：荞麦脆卷')
        self.assertEqual(library.product_tags(sub.apply(row(),info)),['荞麦脆卷'])
        for fields in [dict(reviewed=True),dict(productOverride='手工脆卷'),
                       dict(categorySource='已有标签')]:
            item=sub.apply(row('手工脆卷',**fields),info)
            self.assertEqual(item['category'],'手工脆卷')
            self.assertEqual(item['subtitleProduct']['state'],'retained')

    def test_catalog_and_rights(self):
        info=source('松花蛋','松花蛋')
        with patch('clip_evidence.cached',return_value=info),patch('scene_tags.enrich',side_effect=lambda x:x):
            for archived,tag in [(True,''),(False,'未授权')]:
                item=row()
                item.update(archived=archived,tags=tag)
                self.assertNotIn('subtitleProduct',library.describe_video(item,{}))
            result=library.describe_video(row(),{})
            self.assertEqual(library.product_tags(result),['松花蛋','皮蛋'])
            self.assertFalse(library.licensed(result))

    def test_search_oom_returns_retryable_response_and_releases_lock(self):
        import app
        from types import SimpleNamespace
        with patch('library.select',side_effect=MemoryError),self.assertRaises(app.HTTPException) as error:
            app.choose_media(library.Search(goal='核桃'),SimpleNamespace(headers={}))
        self.assertEqual(error.exception.status_code,503)
        self.assertFalse(app.analysis_lock.locked())

    def test_repeated_recipe_ingredient_is_not_a_listing(self):
        for info in [source('粉蒸肉怎么做','加入蒸肉米粉','裹满了米粉','米粉','米粉'),
                     source('鸡蛋红糖水','锅中加入水','姜片，鸡蛋','大火煮开','鸡蛋'),
                     source('开心果奶油教程','奶油300g','开心果奶油就完成了',voice='开心果奶油教程')]:
            row_out=sub.apply(row(),info)
            self.assertTrue(row_out['subtitleProduct']['recipe'])
            self.assertFalse(library.product_tags(row_out))
        explicit=source('品名：荞麦粉','品名：荞麦粉','教程','下锅煮开')
        self.assertEqual(library.product_tags(sub.apply(row(),explicit)),['荞麦粉'])

    def test_ingredient_and_comparator_cannot_override_product(self):
        for term in ('芝麻叶','开心果酱','黄瓜籽粉','烤鸭蛋','蒸肉米粉'):
            result=sub.apply(row(),source(term,term))
            self.assertEqual(result['category'],term)
            self.assertEqual(library.target_category(term),term)
        self.assertFalse(sub.detect(source('比普通的咸鸭蛋更香','比平时吃的咸鸭蛋好')))
        self.assertFalse(sub.detect(source('开心果可颂','开心果吐司','开心果拿铁')))

    def test_raw_ingredients_and_comparisons_are_not_titles(self):
        info=source('精选优质小麦粉','精选优质小麦粉','食用玫瑰入馅')
        self.assertFalse(library.product_tags(sub.apply(row(),info)))
        self.assertFalse(sub.detect(source('泡发量和木耳一样高',voice='和木耳一样高')))
        noodles=source('竹升面','正宗的竹升面来啦','鸡蛋款','鸡蛋和面')
        self.assertEqual(library.product_tags(sub.apply(row(),noodles)),['竹升面','面条'])
        self.assertEqual(sub.extract('用我这个海鸭蛋黄酱')[0],'海鸭蛋黄酱')

    def test_confirmed_form_overrides_only_an_unreviewed_guess(self):
        info=source('免炖煮小米粥嘛','免炖小米粥颗粒饱满',voice='热水冲泡的免炖煮小米粥，来一碗小米粥')
        def guess(label='豆浆',**kwargs):
            return row(label,categorySource='双模型推测',**kwargs)
        self.assertEqual(sub.apply(guess(),info)['category'],'小米粥')
        self.assertIn('免炖小米粥',library.product_tags(sub.apply(guess(),info)))
        self.assertEqual(sub.apply(guess(reviewed=True),info)['category'],'豆浆')
        self.assertEqual(sub.apply(guess(productOverride='豆浆'),info)['category'],'豆浆')
        info['speech'][0]['text']+='，搭配豆浆'
        self.assertEqual(sub.apply(guess(),info)['category'],'豆浆')
        lone=source('精选芝麻叶','芝麻叶现采',voice='芝麻叶')
        self.assertEqual(sub.apply(guess('蔬菜'),lone)['category'],'蔬菜')
        snack=source('这款苹果冻干脆片真的好吃','这款苹果冻干脆片真的好吃',
                     '苹果圈圈','苹果圈圈','苹果圈圈',voice='这款苹果冻干脆片真的好吃')
        corrected=sub.apply(guess('薯片'),snack)
        self.assertEqual(corrected['category'],'苹果冻干脆片')
        self.assertEqual(corrected['group'],'坚果与果干')

    def test_reviewed_mismatch_remains_searchable_but_is_flagged(self):
        import editorial
        info=source('这个鲜肉酥皮月饼','酥皮鲜肉月饼',voice='这个鲜肉酥皮月饼，酥皮鲜肉月饼')
        protected=sub.apply(row('蛋挞',reviewed=True),info)
        self.assertTrue(protected['subtitleProduct']['reviewMismatch'])
        self.assertEqual(library.product_tags(protected),['蛋挞'])
        self.assertTrue(editorial.source_profile(info,'蛋挞')['reason'])
        self.assertFalse(editorial.source_profile(info,'月饼')['reason'])
        same=sub.apply(row('皮蛋',reviewed=True),source('松花蛋','松花蛋',voice='松花蛋'))
        self.assertFalse(same['subtitleProduct'].get('reviewMismatch'))
        self.assertFalse(editorial.source_profile(source('松花蛋','松花蛋',voice='松花蛋'),'皮蛋')['reason'])

    def test_search_accepts_new_evidence(self):
        one=sub.apply(row(),source('桂圆抱莲子','桂圆抱莲子'))
        two=row('桂圆抱莲子',categorySource='Astra 多帧核验')
        two['id']='b'*64
        scores=library.preview_candidates([(8,two),(7,one)],'桂圆抱莲子')
        self.assertEqual(len(scores),2)
        self.assertTrue(all(item['previewOnly'] for _,item in scores))
