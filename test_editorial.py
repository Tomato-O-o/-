import hashlib
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import clip_evidence
import editorial
import library


def source(text='',words=()):
    return dict(audio='ready',ocr='ready',speech=[dict(text=text)],
                screens=[dict(time=i,lines=[dict(text=word,top=.65,bottom=.74)]) for i,word in enumerate(words)])


class EditorialTest(unittest.TestCase):
    def test_use_names_require_matching_original_evidence_in_both_channels(self):
        for target,short,form in [('花生拌面酱','花生酱','调味料'),('芝麻拌饭酱','芝麻酱','调味料'),
                                  ('可可烘焙粉','可可粉','粉类')]:
            row=dict(canonical_product=target,product_form=form,canonical_source='OCR+口播',
                     canonical_evidence=[short,short])
            def check(audio,screen,item):
                return editorial.source_profile(source(audio,[screen]),target,canonical_product=target,
                                                product_form=form,item=item)
            profile=check('介绍这款'+short,short,row)
            self.assertTrue(profile['heard'] and profile['seen'])
            for audio,screen,item in [('不是这款'+short,short,row),(short,'成品展示',row),
                                      ('详细介绍',short,row),(short,short,dict(row,canonical_source='人工绑定')),
                                      (short,short,dict(row,_beforeBinding=dict(row,canonical_product='其他'))),
                                      (short+'味饼干',short,row)]:
                self.assertFalse(check(audio,screen,item)['heard'])
        self.assertFalse(editorial.corroborated_names(
            dict(canonical_product='花生夹心饼干',canonical_source='OCR+口播',product_form='夹心',
                 canonical_evidence=['花生饼干']),'花生夹心饼干','夹心','花生饼干','花生饼干'))

    def test_brand_or_ingredient_is_not_the_product(self):
        for goal,text,labels in [('酱油','它可不是普通的生抽酱油',['酱油醋']),
                                 ('蚝油','',['黄豆酱20克','黄豆酱20克']),
                                 ('牛奶','牛奶饮料',['牛奶饮料']),
                                 ('豆沙','',['这不是豆沙'])]:
            with self.subTest(goal=goal):
                self.assertTrue(editorial.source_profile(source(text,labels),goal)['reason'])
        self.assertFalse(editorial.source_profile(source('酱油醋','酱油醋'.split()),'酱油醋')['reason'])

    def test_filling_needs_two_sources_and_unconfirmed_form_is_flagged(self):
        a=editorial.source_profile(source('桂圆肉里面是莲子',['桂圆肉裹着莲子']),'龙眼')
        self.assertEqual(a['inside'],'莲子')
        self.assertTrue(a['caution'])
        b=editorial.source_profile(source('红枣夹着核桃仁',['红枣']),'红枣')
        self.assertFalse(b['inside'])
        self.assertFalse(editorial.source_profile(source('草莓里面是奶油',['奶油']),'草莓夹心')['caution'])

    def test_flavour_and_filling_boundaries(self):
        rows=[]
        for i,text in enumerate(['原味花生','椒盐花生','原味花生']):
            p=editorial.source_profile(source(text),'花生')
            rows.append(dict(id=i,proof=p,verified=False,confirmedActions=[],overlay=0))
        self.assertEqual([0,2],[r['id'] for r in editorial.coherent(rows)])
        self.assertTrue(editorial.source_profile(source('椒盐花生'),'商品名称：花生，原味')['reason'])

    def test_ambiguous_action_and_tasting_without_person(self):
        frame=SimpleNamespace(anchor=2,begin=1,end=3,safe_top=0,safe_bottom=1)
        actions=['夹起','舀起','试吃']
        row=dict(start=1,end=3,objects=['勺子','筷子'],actions=actions)
        result=editorial.annotate(frame,[],actions,[row],{},[])
        self.assertEqual(result['confirmedActions'],[])
        row.update(manual=True,actions=['舀起'])
        self.assertEqual(editorial.annotate(frame,[],[],[row],{},[])['confirmedActions'],['舀起'])

    def test_source_sidecar_reuse_and_failure_recovery(self):
        with tempfile.TemporaryDirectory() as name,patch.object(library,'BASE',Path(name)):
            path=Path(name)/'a.mp4'
            path.write_bytes(b'demo')
            key=hashlib.sha256(b'demo').hexdigest()
            with patch('clip_evidence.read_frame',return_value=[]) as ocr,patch('clip_evidence.transcribe',
                    side_effect=[ValueError('failed'),('ready',[dict(text='test')])]) as audio:
                self.assertFalse(clip_evidence.ready(clip_evidence.collect(path,key,6)))
                info=clip_evidence.collect(path,key,6)
                self.assertEqual(clip_evidence.collect(path,key,6),info)
                self.assertEqual((audio.call_count,ocr.call_count),(2,3))
                with self.assertRaisesRegex(ValueError,'变更'):
                    with patch('clip_evidence.transcribe',return_value=('silent',[])):
                        clip_evidence.collect(path,'a'*64,6)
                self.assertIsNone(clip_evidence.cached('a'*64))

    def test_output_voice_overlay_and_claims(self):
        p=editorial.source_profile(source('核桃仁', ['核桃仁']),'核桃')
        trace=dict(sourceChecks=[dict(p,source=0)],inventory=[dict(source=0,anchor=1,confirmedActions=[])])
        shots=[dict(text='尝一口',source=0,anchor=1)]
        sources=[dict(start=1.2,end=2.3)]
        edit=SimpleNamespace(voice=True,subtitles=True)
        report=dict(problems=[],warnings=[])
        with patch('clip_evidence.read_frame',return_value=[dict(top=.3,bottom=.5,text='直播间下单')]), \
             patch('clip_evidence.transcribe',return_value=('ready',[dict(text='完全无关')])):
            editorial.review(None,sources,shots,trace,edit,report)
        self.assertEqual(len(report['problems']),3)
        self.assertTrue(all('1.2秒' in line for line in report['problems']))
        self.assertTrue(report['editorial'][0]['replace'])
        self.assertTrue(editorial.overlap_caption('掰开看里面','掰开，看里面！'))
        self.assertFalse(editorial.overlap_caption('其他品牌','掰开，看里面！'))

    def test_normal_voice_and_no_promotion(self):
        p=editorial.source_profile(source('核桃仁',['核桃仁']),'核桃')
        trace=dict(sourceChecks=[dict(p,source=0)],inventory=[dict(source=0,anchor=1)])
        shots=[dict(text='挑核桃先看果仁',source=0,anchor=1)]
        report=dict(problems=[],warnings=[])
        with patch('clip_evidence.read_frame',return_value=[dict(top=.7,bottom=.8,text='挑核桃，先看果仁')]), \
                patch('clip_evidence.transcribe',return_value=('ready',[dict(text='挑核桃，先看果仁。')])):
            editorial.review(None,[dict(start=0,end=3)],shots,trace,SimpleNamespace(voice=True,subtitles=True),report)
        self.assertFalse(report['problems'])
        self.assertEqual(report['editorial'][0]['voiceMatch'],100)

    def test_primary_subject_and_processed_form(self):
        row=source('玉米碴、玉米粥、玉米茶',['黄小米','玉米碴','玉米碴'])
        self.assertTrue(editorial.source_profile(row,'小米')['reason'])
        porridge=source('免炖小米粥',['小米粥'])
        self.assertTrue(editorial.source_profile(porridge,'小米')['reason'])
        self.assertFalse(editorial.source_profile(porridge,'小米粥')['reason'])
        self.assertEqual(editorial.focus('蛋挞皮'),'蛋挞皮')

    def test_explicit_angle_requires_evidence(self):
        goal='核桃，重点突出开袋'
        self.assertEqual(editorial.source_profile(source('核桃仁，开袋即食'),goal)['feature'],'包装细节')
        self.assertEqual(editorial.source_profile(source('核桃仁'),goal)['feature'],'果仁形态')
        self.assertFalse(editorial.requested_topic('核桃，不要突出开袋'))

    def test_one_notice_for_one_source_and_unproven_second_file(self):
        p=editorial.source_profile(source('桂圆肉里面是莲子',['桂圆肉裹着莲子']),'龙眼')
        other=editorial.source_profile(source(),'龙眼')
        checks=[dict(p,source=0),dict(other,source=1)]
        rows=[dict(source=slot,anchor=i,text='') for i,slot in enumerate([0,0,1])]
        report=dict(problems=[],warnings=[])
        with patch('clip_evidence.read_frame',return_value=[]):
            editorial.review(None,[dict(start=i,end=i+1) for i in range(3)],rows,
                             dict(sourceChecks=checks,inventory=rows),
                             SimpleNamespace(voice=False,subtitles=True),report)
        self.assertEqual(len(report['problems']),2)
        self.assertEqual(report['evidenceSources'],1)
        self.assertIn('第3镜',report['problems'][1])

    def test_opening_then_process_and_result(self):
        rows=[dict(phase=i,source=0,description='局部细节',anchor=i,length=2,movement=0,
                   reveal=8 if i==2 else -4) for i in (3,1,2,0)]
        self.assertEqual([r['phase'] for r in editorial.arrange(rows,0)],[2,0,1,3])

    def test_detail_has_an_answer_and_a_spaced_middle_line(self):
        p=editorial.source_profile(source('溏心皮蛋',['皮蛋']),'皮蛋')
        rows=[dict(proof=p,phase=i,description='特写',length=2,reveal=1) for i in (2,0,1,1,1,2,3,3)]
        script=editorial.script(rows,'皮蛋',0)
        self.assertIn('皮蛋',script[0])
        self.assertIn('蛋白',script[2])
        self.assertIn('蛋黄',script[5])
        self.assertIn('溏心',script[-1])

    def test_crunch_is_not_a_pastry_feature(self):
        profile=editorial.source_profile(source('酥脆的坚果核桃仁'),'核桃')
        self.assertEqual(profile['feature'],'果仁形态')


if __name__=='__main__':
    unittest.main()
