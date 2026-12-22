import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app
import autocut
import editorial
import library
import smart_pick
import visual_proof
from test_editorial import source


class SmartPickTests(unittest.TestCase):
    def test_recheck_full_frame_across_joined_caption_strips(self):
        candidate=SimpleNamespace(anchor=1.58,begin=1,end=2.17,safe_top=.23,safe_bottom=1)
        previous=[dict(time=.993,lines=[])]
        actual=[dict(text='超棒的零食',top=.73,bottom=.77)]
        with patch('clip_evidence.read_frame',return_value=actual) as read:
            frames=editorial.candidate_screens(candidate,'clip',previous)
            result=editorial.annotate(candidate,[],[],[],{},frames)
            self.assertEqual(result['overlay'],1)
            self.assertEqual(editorial.candidate_screens(candidate,'clip',frames),frames)
            read.assert_called_once_with('clip',1.58)

    def test_zoom_depends_on_target_and_caption_crop(self):
        item=dict(width=720,height=960)
        info=source('芝麻',['芝麻','芝麻'])
        info['screens'][0]['lines']=[]
        info['screens'][1]['lines']=[dict(top=.78,bottom=.84,text='芝麻')]
        target=smart_pick.dimensions('15秒，3：4','9:16')
        check=smart_pick.assess(item,info,target)
        self.assertEqual(check['usable'],1)
        self.assertEqual(check['times'],[0,1])
        self.assertEqual(check['bestZoom'],1.5)
        self.assertEqual(smart_pick.assess(item,info,(1080,1920))['state'],'放大预警')
        self.assertEqual(smart_pick.assess({},info,target)['state'],'尺寸待核实')
        self.assertEqual(smart_pick.assess(item,None,None)['state'],'待分析')
        self.assertEqual(smart_pick.assess(item,info,None)['state'],'有候选')

    def test_dont_recommend_risky_or_submitted_points(self):
        item=dict(width=1080,height=1920)
        info=source('芝麻',['加微信','芝麻','产品','营业'])
        info['screens'][1]['lines']=info['screens'][3]['lines']=[]
        card=smart_pick.assess(item,info,(1080,1920),[(1,2)])
        self.assertEqual((card['times'],card['risk'],card['used']),([3],1,1))
        self.assertTrue(card['registered'])
        self.assertEqual(smart_pick.assess(item,info,(1080,1920),[(0,4)])['state'],'需复核')

    def test_reject_compound_keep_plain_and_avoid_flavour_mix(self):
        spec=library.Search(goal='核桃',strict_sources=True,preview_fallback=True)
        clips=['无花果干夹核桃','核桃仁和无花果干完美组合','原味核桃仁','原味核桃仁','椒盐核桃仁','蜂蜜核桃仁']
        data={str(i):source(text,[text]) for i,text in enumerate(clips)}
        candidates=[(22,dict(name=str(i)+'.mp4',id=str(i),tags='已授权',category='核桃',
                             video=True,bytes=10,width=1080,height=1920)) for i in range(len(clips))]
        with patch('clip_evidence.cached',side_effect=data.get):
            ranked,excluded=smart_pick.prioritize(candidates,spec,'核桃',{})
            self.assertEqual([i['id'] for _,i in ranked],['2','3'])
            self.assertEqual(len(excluded),4)
            self.assertNotIn('selection',candidates[2][1])
            with self.assertRaisesRegex(ValueError,'主商品'):
                smart_pick.prioritize(candidates[:2],spec,'核桃',{})

    def test_prioritize_fresh_evidence_without_mutating_tags(self):
        spec=library.Search(goal='芝麻',strict_sources=True,preview_fallback=True)
        items=[dict(name='芝麻.mp4',id=str(i),tags='已授权',category='芝麻',video=True,bytes=10,
                    width=1080,height=1920) for i in range(2)]
        info=source('芝麻',['芝麻'])
        info['screens'][0]['lines']=[]
        with patch('clip_evidence.cached',return_value=info),patch('library.rank',return_value=[(15,i) for i in items]):
            result=library.select(spec,used={'0':[(0,3)]})
        self.assertEqual(result[0]['id'],'1')
        self.assertFalse(library.product_group(result[0]))
        self.assertNotIn('selection',items[1])

    def test_keep_sequence_and_time_constraints(self):
        row=dict(visualProof=dict(topic='切面状态',margin=4,supported=True),length=2,texture=14,source=0)
        good=[dict(row) for _ in range(4)]
        pool=good+[dict(row,objects=['人物'])]
        self.assertEqual(smart_pick.focus_pool(pool,'柿饼'),good)
        for goal in ['柿饼 15秒','柿饼试吃','柿饼制作过程']:
            self.assertEqual(smart_pick.focus_pool(pool,goal),pool)

    def test_avoid_submitted_intervals_inside_source(self):
        row=dict(movement=.5,match=0,length=2,description='近景',texture=20)
        self.assertGreater(autocut.preference(row),autocut.preference(dict(row,submittedFraction=.8)))

    def test_pour_follows_opening_and_wet_close(self):
        base=dict(proof=dict(focus='小米粥',feature='冲泡变化'),source=0,length=2,texture=8)
        clips=[dict(base,anchor=i,visualProof=dict(topic='冲泡变化',supported=i<2,margin=7),
                    pouring=i==4) for i in range(5)]
        result=visual_proof.sequence(clips,'冲泡变化',0)
        self.assertTrue(result[1]['pouring'])
        self.assertTrue(visual_proof.supports(result[-1],'冲泡变化'))
        self.assertCountEqual([r['anchor'] for r in result],list(range(5)))

    def test_avoid_blurry_grains_only_if_enough_clear_alternatives(self):
        base=dict(visualProof=dict(topic='颗粒外观',margin=4,supported=True),length=2,
                  texture=11,movement=.5,source=0)
        clear=[dict(base,source=n%2) for n in range(4)]
        self.assertEqual(smart_pick.focus_pool(clear+[dict(base,texture=6)],'芝麻'),clear)
        few=clear[:2]+[dict(base,texture=6)]
        self.assertEqual(smart_pick.focus_pool(few,'芝麻'),few)

    def test_porridge_required_cues(self):
        base=dict(visualProof=dict(topic='冲泡变化',margin=4,supported=True,dryMargin=8),
                  texture=12,length=1.6,source=0)
        wet=[dict(base,source=i%2) for i in range(3)]
        pour=dict(base,pouring=True,visualProof=dict(topic='冲泡变化',margin=-1,supported=False))
        clips=wet+[pour,dict(base,toppingCue=1),dict(base,visualProof=dict(topic='冲泡变化',dryMargin=-2))]
        self.assertEqual(smart_pick.focus_pool(clips,'免炖小米粥'),wet+[pour])
        self.assertEqual(smart_pick.focus_pool(clips,'免炖小米粥的制作过程'),clips)

    def test_neighbour_check_needs_both_frames(self):
        import engine
        row=dict(proof=dict(focus='小米粥'),visualProof=dict(topic='冲泡变化',margin=1,
                 dryMargin=6,supported=False),length=2,start=1,end=3,source=0,crop=dict(top=0,bottom=1))
        wet=[44,40,39,37,37,37,37,37,36,36,36]
        dry=wet[:-1]+[46]
        for other,expected in ((wet,True),(dry,False)):
            now=dict(row)
            with patch('engine.source',return_value=[]),patch('engine.ff',return_value=bytes(720*900*3)),patch(
                    'matching.similarities',return_value=engine.np.array([wet,other]).T):
                visual_proof.confirm_porridge([now],['test'])
            self.assertEqual(now['visualProof']['supported'],expected)
