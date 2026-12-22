import unittest
from types import SimpleNamespace
from unittest.mock import patch

import editorial
import selling_evidence as rules
from test_editorial import source


class SellingEvidenceTests(unittest.TestCase):
    def test_mixing_is_not_brewing(self):
        for name,line in [('蛋糕','做蛋糕时用蛋抽搅匀，加入奶油搅拌'),
                          ('蛋糕','冲泡咖啡后用来做蛋糕'),('咖啡','咖啡不用冲泡，直接喝'),
                          ('小麦粉','小麦粉与糖搅匀')]:
            with self.subTest(name=name):
                proof=editorial.source_profile(source(line),name)
                self.assertNotEqual(proof['feature'],'冲泡变化')
                self.assertTrue(rules.mismatch(name+'冲开后有多稠？',proof,{}))
        for name,line in [('免炖小米粥','免炖小米粥，加热水冲泡'),('奶粉','这款奶粉温水冲调')]:
            proof=editorial.source_profile(source(line),name)
            self.assertEqual(proof['feature'],'冲泡变化')
            self.assertFalse(rules.mismatch('冲开看一看',proof,{}))

    def test_preparation_across_sentences_and_comparison(self):
        proof=editorial.source_profile(source('免炖小米粥不用开火，直接热水就能喝。出门带一份冲泡。'),'小米粥')
        self.assertTrue(proof['brewSupported'])
        comparison=source('这款烘焙奶粉，以前买的奶粉冲泡后总是结块。',['烘焙奶粉','冲泡后总是结块'])
        self.assertFalse(editorial.source_profile(comparison,'烘焙奶粉')['brewSupported'])

    def test_cross_category_accessories(self):
        for target,line in [('蛋糕','这款芒果红西柚果酱太适配各类蛋糕烘焙了'),
                            ('面包','这袋预拌粉可以做面包'),('运动鞋','这款鞋垫适合各类运动鞋')]:
            self.assertTrue(editorial.source_profile(source(line),target)['reason'])
        self.assertFalse(rules.accessory('这款果酱适合做蛋糕',['果酱']))
        self.assertFalse(rules.accessory('这款草莓蛋糕搭配奶油',['蛋糕']))

    def test_verified_specific_products_do_not_mix(self):
        one=dict(reviewed=True,products=['蛋糕','草莓蛋糕'])
        self.assertEqual(rules.specific(one,'蛋糕','蛋糕'),'草莓蛋糕')
        self.assertFalse(rules.specific(one,'蛋糕','多款蛋糕对比'))
        self.assertFalse(rules.specific(dict(one,reviewed=False),'蛋糕','蛋糕'))
        rows=[dict(verified=True,proof=dict(specific=name),length=2,confirmedActions=[action])
              for name,action in [('草莓蛋糕','成品'),('芒果蛋糕','成品'),('芒果蛋糕','裱花')]]
        self.assertEqual(rules.one_variant(rows),rows[1:])

    def test_verified_actions_and_same_shot_ingredients(self):
        rows=[dict(verified=True,confirmedActions=[a],objects=o) for a,o in [
            ('成品',['蛋糕']),('裱花',['奶油']),('夹层展示',['果酱']),('铺层',[]),('淋面',['果酱'])]]
        lines=rules.decoration_script(rows,'芒果蛋糕')
        self.assertIn('夹',lines[0])
        self.assertIn('果酱',lines[2])
        self.assertEqual(lines[4],'表面淋上果酱')
        self.assertTrue(rules.mismatch(lines[4],{},dict(rows[4],objects=[])))
        self.assertFalse(rules.mismatch(lines[4],{},rows[4]))
        self.assertTrue(rules.mismatch(lines[2],{},rows[1]))
        self.assertFalse(rules.mismatch(lines[2],{},rows[2]))
        rows[2]['objects']=[]
        self.assertTrue(rules.mismatch(lines[2],{},rows[2]))
        self.assertNotIn('果酱',rules.decoration_script(rows,'蛋糕')[2])
        rows[2]['verified']=False
        self.assertNotIn('中间夹了什么',rules.decoration_script(rows,'蛋糕')[0])

    def test_review_rejects_old_copy_and_mixed_variants(self):
        sources=[dict(start=0,end=1),dict(start=1,end=2)]
        shots=[dict(source=0,anchor=1,text='蛋糕冲开后有多稠？'),dict(source=1,anchor=2,text='看看夹层')]
        checks=[dict(editorial.source_profile(source('蛋糕搅匀'),'蛋糕'),source=i,specific=t)
                for i,t in enumerate(['草莓蛋糕','芒果蛋糕'])]
        report=dict(problems=[],warnings=[])
        with patch('clip_evidence.read_frame',return_value=[]):
            editorial.review(None,sources,shots,dict(inventory=shots,sourceChecks=checks,editorialPlan=True,goal='蛋糕'),
                             SimpleNamespace(voice=False,subtitles=True),report)
        self.assertTrue(any('冲泡' in p for p in report['problems']))
        self.assertTrue(any('款式' in p for p in report['problems']))
