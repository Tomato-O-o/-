import unittest
from unittest.mock import patch

import autocut
import library
from planner import Request


def clip(key,tags='',category='甘草金桔',name='测试.mp4'):
    return dict(id=key,video=True,bytes=100,tags=tags,category=category,
                name=name,reviewed=True,archived=False)


class PreviewTests(unittest.TestCase):
    def pick(self,rows,goal='我要给推荐金桔',limit=6):
        spec=library.Search(goal=goal,strict_sources=True,preview_fallback=True,limit=limit)
        with patch('library.rank',return_value=[(20,item) for item in rows]):
            return library.select(spec)

    def test_no_unrelated_or_restricted_items(self):
        rows=[clip('loquat','同款:枇杷 已授权','枇杷'),clip('light'),clip('dark'),
              dict(clip('old'),archived=True)]
        rows.extend(clip(str(i),tag) for i,tag in enumerate(
            ('未授权','授权到期','不补镜','禁用','禁止使用','同款:甲 同款:乙','已授权 禁用 同款:甲')))
        result=self.pick(rows)
        self.assertEqual(['light','dark'],[x['id'] for x in result])
        self.assertTrue(all(x['previewOnly'] and not library.licensed(x) for x in result))
        self.assertNotIn('previewOnly',rows[1])
        self.assertEqual(1,len(self.pick(rows,'推荐金橘',1)))

    def test_explicit_restrictions(self):
        for target in ('新鲜金桔','鲜金橘','蜂蜜金桔','金桔柠檬茶','金桔，仅同款','金桔，只用已授权'):
            with self.subTest(target=target),self.assertRaises(ValueError):
                self.pick([clip('dark')],target)
        with self.assertRaises(ValueError):
            self.pick([clip('dark','禁用')])

    def test_authorized_group_first(self):
        rows=[clip('unknown'),clip('A','同款:甲 已授权'),clip('B','同款:乙 已授权')]
        self.assertEqual([rows[1]],self.pick(rows))
        rows=[clip('A','同款:甲'),clip('B','同款:乙'),clip('unknown')]
        self.assertEqual(['A'],[x['id'] for x in self.pick(rows)])

    def test_non_kumquat_and_unmatched(self):
        self.assertEqual('腊肠',self.pick([clip('A','','腊肠')],'推荐广式香肠')[0]['previewCategory'])
        self.assertEqual('芒果干',self.pick([clip('B','','','芒果干.mp4')],'推荐芒果干')[0]['previewCategory'])
        with self.assertRaises(ValueError):
            self.pick([clip('dark')],'推荐芒果干')
        rows=[clip('wrong','','果干','葡萄干.mp4'),clip('right','','果干','芒果干_特写.mp4')]
        picked,=self.pick(rows,'商品名称：云南芒果干 250g，15秒')
        self.assertEqual((picked['id'],picked['previewCategory']),('right','芒果干'))

    def test_product_information_and_rights(self):
        rows=[clip('a','已授权 同款:甲','核桃'),clip('b','','爆米花'),clip('c','禁用','爆米花')]
        for goal in ['爆米花','商品名称：焦糖爆米花，搭配核桃，15秒','给大家推荐爆玉米花','Popcorn']:
            picked,=self.pick(rows,goal)
            self.assertEqual(picked['id'],'b')
            self.assertEqual(picked['previewCategory'],'爆米花')
            self.assertTrue(picked['previewOnly'])
        with self.assertRaises(ValueError):
            self.pick(rows,'爆米花，仅同款')
        with self.assertRaises(ValueError):
            self.pick(rows[:1],'爆米花')

    def test_product_trace_reports_candidates_before_preview_limit(self):
        import flowtrace
        key='e'*32
        clips=[clip(str(i),'','爆米花') for i in range(6)]
        with patch.object(flowtrace,'searches',{}),patch('library.rank',return_value=[(20,x) for x in clips]):
            spec=library.Search(goal='爆米花',strict_sources=True,preview_fallback=True)
            picked=library.select(spec,key)
            self.assertEqual(len(picked),4)
            trace=flowtrace.searches[key][2]
            self.assertEqual((trace['count'],trace['picked'],trace['product']),(6,4,'爆米花'))
            self.assertEqual(trace['items'][0]['productTags'],['爆米花'])

    def test_comparison_binds_content_and_respects_ratio(self):
        req=Request(prompt='推荐金桔 9:16',names=['浅','深'],placement='feed',
                    strict_sources=True,local_cut=True,preview_only=True)
        rows=[dict(assetId=k,source=i,anchor=1) for i,k in enumerate(
            [library.KUMQUAT_LIGHT,library.KUMQUAT_DARK])]
        plan=autocut.local_plan(req,rows)['edit']
        self.assertEqual('9:16',plan.ratio)
        self.assertEqual(1,plan.shots[0].source)
        self.assertEqual({0,1},{s.source for s in plan.shots})
        self.assertIsNone(autocut.fruit_comparison(req,rows[:1],req.prompt,{}))

    def test_confirmation_cannot_upgrade_preview(self):
        edit=autocut.Edit(shots=[autocut.Shot(source=0,text='果皮')],confirmed_inputs=True)
        assets=[dict(identity='同类示意',licensed=False,type='视频')]
        with patch('quality.identify'):
            result=autocut.material_rows(edit,assets,[],dict(inputs=[{}],previewOnly=True))
        self.assertFalse(result[0]['licensed'])
        self.assertTrue(edit.shots[0].illustration)

