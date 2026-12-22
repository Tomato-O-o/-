import unittest
from pathlib import Path
from unittest.mock import patch

import product_coverage as coverage
import product_story as story
import visual_proof


def item(idx=1,**changes):
    value=dict(id=str(idx),video=True,revision=0,category='核桃',name='原片'+str(idx),
               indexState='ready',tags='已授权',archived=False)
    value.update(changes)
    return value


def row(i,topic='果仁形态',name='核桃'):
    return dict(source=i,anchor=2,length=2,coverZoom=1.55,
                takeQuality=dict(low=2.8),proof=dict(focus=name,feature=topic),
                visualProof=dict(topic=topic,supported=True))


class CoverageTests(unittest.TestCase):
    def test_denied_and_stale(self):
        for source,version in [(item(archived=True),0),(item(tags='禁用'),0),(item(indexState='waiting'),0),
                               (item(),1),(item(video=False),0)]:
            with self.assertRaises(ValueError):
                coverage.validate(source,version)
        with self.assertRaises(ValueError):
            coverage.inspect(item(),[],'4:3',{})

    def test_refresh_during_inspection(self):
        with patch.object(coverage.library,'entry',side_effect=[item(),item(revision=1)]), \
                patch.object(coverage.library,'source',return_value=Path(__file__)), \
                patch.object(coverage.library,'catalog',return_value=[]), \
                patch.object(coverage.smart_pick,'published_ranges',return_value={}), \
                patch.object(coverage,'inspect',return_value={'count':0}):
            with self.assertRaisesRegex(ValueError,'更新'):
                coverage.report('1',0,'3:4',Path('.'))

    def test_coverage_intersection_and_rights(self):
        def identity(r,goal,name):
            return {},dict(heard=r['id']!='2'),dict(topic='果仁形态',form='去皮' if r['id']=='3' else ''),r['id']=='4'
        def assess(r,info,size,used):
            return dict(adjacent=0 if used else 2,complete=True,registered=bool(used))
        with patch.object(coverage,'identity',side_effect=identity), \
                patch.object(coverage.library,'source',return_value=Path(__file__)), \
                patch.object(coverage.smart_pick,'assess',side_effect=assess), \
                patch.object(coverage.intake_quality,'frames',return_value=dict(count=4,soft=0,similar=0)), \
                patch.object(coverage.scene_tags,'segments',return_value=[dict(actions=['翻转'])]):
            rows=[item(),item(),item(2),item(3),item(4),item(5,tags='已授权 同款:A'),item(6,archived=True),
                  item(7,tags='禁用'),item(8)]
            result=coverage.inspect(item(),rows,'9:16',{'8':[(0,2)]})
            self.assertEqual((result['count'],result['ready'],result['clear'],result['confirmed']),(3,1,2,0))
            self.assertEqual(sum(result['excluded'].values()),3)
            self.assertNotIn('原片7',str(result))
            self.assertIn('未确认',result['scope'])

    def test_claims_and_negations(self):
        self.assertFalse(story.unsupported('冲泡变化','小米粥，15秒，不要提养胃'))
        self.assertIn('30秒冲',story.unsupported('冲泡变化','小米粥，主打30秒冲好'))
        self.assertEqual(story.shot_plan([row(0)],'果仁形态','核桃，主打整仁率')['unsupported'],['整仁率'])
        self.assertIsNone(story.brief('枣夹核桃','果仁形态'))
        self.assertIsNone(story.brief('黑芝麻丸','颗粒外观'))

    def test_same_shot_after_export(self):
        sources=[dict(inPoint=0,outPoint=1),dict(inPoint=1,outPoint=3,picture=dict(zoom=1.56)),
                 dict(inPoint=1,outPoint=3,picture=dict(zoom=1.55))]
        plan=story.shot_plan([row(i) for i in range(3)],'果仁形态','核桃',sources=sources)
        self.assertEqual(plan['details'],[2,3])
        self.assertEqual(plan['clear'],[3])

    def test_goal_changes_question(self):
        rows=[row(i) for i in range(6)]
        self.assertIn('厚',visual_proof.captions(rows,'果仁形态','核桃','关注厚度')[0])
        self.assertIn('整',visual_proof.captions(rows,'果仁形态','核桃','关注完整度')[0])

    def test_keep_manual_duration_and_evidence(self):
        t='冲泡变化'
        rows=[row(i%2,t,'小米粥') for i in range(5)]
        rows[0]['pouring']=True
        rows[-1]['takeQuality']['low']=1.5
        self.assertEqual(len(story.detail_pool(rows,'小米粥')),4)
        self.assertEqual(story.preview_length(rows[1],'小米粥，15秒',2),2)
        self.assertLess(story.preview_length(rows[1],'小米粥',2),2)
        rows[-1]['verified']=True
        self.assertEqual(story.detail_pool(rows,'小米粥'),rows)
        rows[-1]['verified']=False
        rows[-1]['source']=3
        self.assertEqual(story.detail_pool(rows,'小米粥'),rows)
