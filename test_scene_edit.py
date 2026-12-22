import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import intent
import library
import remix
import scene_tags
import story


class GeneralEdit(unittest.TestCase):
    def test_negative_phrases_and_actions(self):
        for phrase in ['不要放煎蛋','不要加一个荷包蛋','不用鸡蛋','去掉煎蛋','不能有炒鸡蛋','不需要打蛋']:
            goal='商品名称：面条，'+phrase+'，但要切葱'
            self.assertIn('鸡蛋',intent.restrictions(goal))
            self.assertFalse(remix.matches('煎蛋',goal))
            self.assertTrue(remix.matches('切葱',goal))
        self.assertTrue(remix.matches('煎蛋','不要辣椒，配一个煎蛋'))
        self.assertNotIn('鸡蛋',intent.restrictions('不要蛋挞'))
        self.assertNotIn('鸡蛋',intent.restrictions('不要打蛋过程'))

    def test_roster_does_not_prove_sku(self):
        with TemporaryDirectory() as tmp,patch.object(library,'BASE',Path(tmp)):
            key='f'*64
            video=dict(id=key,video=True,archived=False,name='盘子.mp4',tags='',bytes=5,category='餐具')
            (Path(tmp)/'operations-20261217.json').write_text(json.dumps({'ids':[key]}),'utf8')
            self.assertTrue(library.licensed(video))
            self.assertFalse(library.licensed(dict(video,id='a'*64)))
            self.assertFalse(library.licensed(dict(video,tags='已授权 已撤销授权')))
            self.assertFalse(library.licensed(dict(video,archived=True)))
            with patch('library.rank',return_value=[(42,video)]):
                def select(goal):
                    return library.select(library.Search(goal=goal,strict_sources=True,preview_fallback=True))
                self.assertFalse(select('商品名称：餐具')[0].get('previewOnly'))
                with self.assertRaisesRegex(ValueError,'货号'):
                    select('商品名称：餐具，货号：PC-B')
                video['tags']='同款:PC-A'
                with self.assertRaisesRegex(ValueError,'货号'):
                    select('商品名称：餐具，货号：PC-B')
                self.assertEqual(select('商品名称：餐具，货号：pc-a')[0]['id'],key)
                with patch('library.entry',return_value=video),self.assertRaisesRegex(ValueError,'货号'):
                    scene_tags.verify(None,'货号：PC-B',[{'assetId':key}],[])

    def test_cake_scope_keeps_specific_flavors_and_rejects_pastries(self):
        def video(category,*variants):
            return dict(video=True,name='录制.mp4',category=category,products=[category,*variants],
                        tags='已授权',reviewed=True,bytes=3,archived=False,id=hashlib.sha256(category.encode()).hexdigest())
        def pick(goal):
            return library.select(library.Search(goal=goal,strict_sources=True,preview_fallback=True))
        unrelated=[(52,video('糕点')),(50,video('蛋挞'))]
        cakes=[(45,video('蛋糕','草莓蛋糕')),(44,video('蛋糕','芒果蛋糕'))]
        with patch('library.rank',return_value=unrelated+cakes):
            self.assertEqual(len(pick('帮我剪一条蛋糕视频')),2)
            self.assertEqual([i['products'][-1] for i in pick('商品名：芒果蛋糕')],['芒果蛋糕'])
            for goal in ('蛋糕粉','蛋糕模具','巧克力蛋糕','蛋糕，货号：ZZ99'):
                with self.subTest(goal=goal),self.assertRaises(ValueError):
                    pick(goal)
        with patch('library.rank',return_value=unrelated):
            with self.assertRaisesRegex(ValueError,'已识别商品「蛋糕」'):
                pick('蛋糕')

    def test_nested_products_and_inferred_single_product_use_visible_windows(self):
        rows=[dict(start=0,end=2,objects=['蛋糕','草莓蛋糕'],actions=[]),
              dict(start=2,end=4,objects=['蛋糕','芒果蛋糕'],actions=[]),
              dict(start=4,end=6,objects=['碗'],actions=[])]
        item=dict(products=['蛋糕','草莓蛋糕','芒果蛋糕'])
        with patch('scene_tags.segments',return_value=rows):
            self.assertEqual(scene_tags.windows(item,'芒果蛋糕'),[dict(start=2,end=4)])
            single=dict(products=['蛋糕'],categorySource='多片段推测')
            self.assertEqual(scene_tags.windows(single,'蛋糕'),[dict(start=0,end=4)])

    def test_cross_category_corrections(self):
        with TemporaryDirectory() as tmp,patch.object(library,'BASE',Path(tmp)):
            key=hashlib.sha256(b'not the original file').hexdigest()
            video=dict(id=key,video=True,name='录制.mp4',tags='',bytes=5,category='地皮菜',
                       linked=True,archived=False,revision=1)
            with patch('library.indexed',return_value=({key:video},None)),patch('scene_tags.segments',return_value=[{}]):
                payload=library.Update(tags='',archived=False,revision=1,product='蛋挞',
                    shot=library.ShotTags(index=0,objects='蛋挞 奶油 蓝莓',actions='装饰'))
                item=library.update(key,payload)
                self.assertEqual(library.product_tags(item),['蛋挞'])
                self.assertEqual(item['shotEdits']['0']['objects'],['蛋挞','奶油','蓝莓'])
                self.assertEqual(library.catalog()[0]['group'],'零食糕点')
                with self.assertRaisesRegex(ValueError,'更新'):
                    library.update(key,payload)
                restored=library.update(key,library.Update(tags='',archived=False,revision=2,product='',
                    shot=library.ShotTags(index=0,objects='',actions='',restore=True)))
                self.assertEqual(restored['category'],'地皮菜')
                self.assertFalse(restored['shotEdits'])

    def test_avoid_file_specific_story(self):
        rows=[dict(assetId='v1',objects=['杯子'],actions=[a]) for a in ['手持展示','开盖','倒水','搅拌','冲泡']]
        goal='商品名称：水杯，12秒'
        lines=story.captions(rows,goal,0)
        self.assertGreaterEqual(sum(bool(s) for s in lines),3)
        self.assertEqual(lines,story.captions([dict(r,assetId='v2') for r in rows],goal,0))
        self.assertFalse(any('吃' in s for s in lines))

    def test_segments_must_overlap(self):
        rows=[dict(objects=['鸡蛋','锅'],actions=['煎蛋']),dict(objects=['碗'],actions=[])]
        self.assertFalse(scene_tags.match_filter(rows,'鸡蛋 碗 锅'))
        rows[0]['objects'].append('碗')
        self.assertEqual(scene_tags.match_filter(rows,'鸡蛋 碗 锅'),[rows[0]])
        with patch('scene_tags.segments',return_value=rows):
            self.assertTrue(scene_tags.conflict({'tags':''},'不要放煎蛋'))
            self.assertFalse(scene_tags.conflict({'tags':''},'配一个煎蛋'))

    def test_approved_cutaway_does_not_bypass_forbidden_object(self):
        item=dict(tags='已授权',video=True)
        row=dict(start=2,end=4,objects=['鸡蛋','锅'],actions=['翻炒'])
        with patch('scene_tags.segments',return_value=[row]):
            self.assertFalse(remix.safe_cue(item,'翻炒，不要鸡蛋',('翻炒',2,4)))
            self.assertTrue(remix.safe_cue(item,'翻炒，不要鸡蛋',('翻炒',5,8)))

    def test_two_products_keep_their_own_windows(self):
        item={'video':True,'tags':'','id':'b'*64}
        library.apply_product(item,'黄油 爆米花','人工修正')
        self.assertEqual(library.product_tags(item),['黄油','爆米花'])
        segments=[dict(start=0,end=2,objects=['黄油','锅'],actions=[]),
                  dict(start=2,end=5,objects=['爆米花','锅'],actions=[])]
        with patch('scene_tags.segments',return_value=segments):
            self.assertEqual(scene_tags.windows(item,'商品名称：爆米花，6秒'),[dict(start=2,end=5)])
            self.assertEqual(scene_tags.windows(item,'黄油'),[dict(start=0,end=2)])
            self.assertFalse(scene_tags.windows(item,'商品名称：黄油，不要锅'))
        self.assertNotIn('炒蛋',library.product_tags(item))

    def test_multiple_labels_without_filename_or_review(self):
        item={'id':'d'*64,'video':True,'category':'炒蛋','name':'随机文件.mp4'}
        with patch('scene_tags.detected_products',return_value=('黄油','爆米花')):
            self.assertEqual(library.product_tags(scene_tags.enrich(dict(item))),['黄油','爆米花'])
        with patch('scene_tags.detected_products',return_value=('黑豆','杯子')):
            updated=scene_tags.enrich(dict(item,category='黑豆'))
            self.assertEqual(library.product_tags(updated),['黑豆'])
            self.assertIn('杯子',updated['sceneProducts'])


    def test_repeated_video_text_is_corroboration(self):
        from autoindex import repeated_label
        self.assertEqual(repeated_label(['酥皮蛋挞怎么做','蛋挞液加入七分满']),'蛋挞')
        self.assertEqual(repeated_label(['黑豆','黑豆','不用黑豆']),'')
        self.assertEqual(repeated_label(['核桃仁','一盘核桃','花生酱','烤花生']),'')
        self.assertEqual(repeated_label(['玉米爆米花','焦糖爆米花']),'爆米花')

    def test_only_excluded_version_is_dropped(self):
        versions=[(k,dict(sources=[]),dict(export=[],inspection=dict(problems=[]))) for k in ['A','B']]
        batch=dict(requested=2,accepted=2,attempts=[])
        with patch('scene_tags.verify',side_effect=[scene_tags.ExcludedContent('排除'),None]):
            keep,status=scene_tags.verified_takes(versions,batch,'不要鸡蛋')
            self.assertEqual([v[0] for v in keep],['B'])
            self.assertEqual(status['accepted'],1)
        with patch('scene_tags.verify',side_effect=ValueError('授权变化')),self.assertRaisesRegex(ValueError,'授权变化'):
            scene_tags.verified_takes(versions,batch,'不要鸡蛋')

