import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import app
import autocut
import editorial
import guanghe_check as check
import quality


class GuangheChecks(unittest.TestCase):
    def test_cropped_single_blur_band_requires_stationary_seam(self):
        import numpy as np
        frames=np.random.default_rng(8).integers(30,220,(3,224,224),dtype=np.uint8)
        frames[:,:32]=np.linspace(35,92,224).astype(np.uint8)
        self.assertEqual(autocut.suspect_borders(frames),'顶部')
        self.assertEqual(autocut.suspect_borders(frames[:,::-1]),'底部')
        self.assertEqual(autocut.suspect_borders(frames.transpose(0,2,1)),'左侧')
        frames[2]=np.roll(frames[2],8,axis=0)
        self.assertEqual(autocut.suspect_borders(frames),'')

    def test_preflight_uses_only_measured_shots(self):
        shots=[SimpleNamespace(source=0,anchor=t) for t in (1,2,3)]
        pool=[dict(source=0,anchor=1,coverZoom=1.55),dict(source=0,anchor=2,coverZoom=2.31)]
        self.assertEqual(check.footage_gap([],shots),'')
        self.assertEqual(check.footage_gap(pool,shots[:1]),'')
        self.assertIn('第2镜',check.footage_gap(pool,shots))
        self.assertIn('均需过度放大',check.footage_gap(pool[1:],shots))

    def test_rejected_first_attempt_and_damaged_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            movie=folder/('成片-20261219-110000-'+'b'*32+'.mp4')
            movie.touch()
            movie.with_suffix('.platform.json').write_text(json.dumps(dict(state='通过',firstDecision='驳回')),'utf8')
            movie.with_suffix('.workflow.json').write_text('{"export":[null]}','utf8')
            payload=[dict(assetId='raw',inPoint='x',outPoint=1,fingerprint='broken'),
                     dict(assetId='raw',inPoint=1,outPoint=2)]
            movie.with_suffix('.sources.json').write_text(json.dumps(payload),'utf8')
            past=autocut.folder_history(folder,submitted_only=True)
            self.assertEqual(len(past),1)
            self.assertTrue(past[0][1][0]['previouslyRejected'])
            now=[dict(type='视频',assetId='raw',inPoint=0,outPoint=2,start=0,end=2,fingerprint='ab')]
            self.assertEqual(autocut.overlap(now,past[0][1]),50)

    def test_promises_and_redirects(self):
        for text in ('全网最低价', '加 微 信下单', '扫码支付', '治愈失眠', '7天瘦10斤', '私下付款'):
            with self.subTest(text=text):
                self.assertTrue(check.copy_risk(text))
                self.assertTrue(quality.copy_issues([{'text':text}],[dict(type='视频')]))
        for text in ('看果仁的厚度','不要扫码支付','不能治疗失眠','不支持私下付款','低于30元','第一步，打开袋子'):
            self.assertFalse(check.copy_risk(text))

    def test_residue_at_end_and_split_risk(self):
        shot=dict(text='看切面',source=0,anchor=1)
        trace=dict(sourceChecks=[dict(source=0,reason='',caution='',complete=True,seen=True,heard=True)],
                   inventory=[shot])
        edit=SimpleNamespace(subtitles=True,voice=False)
        report=dict(problems=[],warnings=[])
        def box(text):
            return dict(text=text,top=.2,bottom=.28)
        with patch('clip_evidence.read_frame',side_effect=[[box('看切面')],[],[box('全网'),box('最低价')]]):
            editorial.review(None,[dict(start=0,end=2)],[shot],trace,edit,report)
        self.assertEqual(len(report['editorial'][0]['textChecks']),3)
        self.assertTrue(report['editorial'][0]['replace'])
        self.assertIn('1.60秒',report['problems'][0])
        self.assertIn('价格',report['problems'][0])

    def test_ocr_failure_does_not_pass(self):
        row=dict(text='',source=0,anchor=1)
        trace=dict(sourceChecks=[dict(source=0,reason='',caution='',complete=True,seen=True,heard=True)],
                   inventory=[row])
        report=dict(problems=[],warnings=[])
        with patch('clip_evidence.read_frame',side_effect=[[],ValueError('未读到')]):
            editorial.review(None,[dict(start=0,end=2)],[row],trace,SimpleNamespace(voice=False),report)
        self.assertIn('抽检未完成',report['problems'][0])

    def test_trim_only_when_enough_evidence(self):
        base=dict(visualProof=dict(topic='颗粒外观',margin=3,supported=True),
                  overlay=0,coverZoom=1.5,texture=10,length=2,source=0)
        pool=[dict(base,source=n%2) for n in range(4)]
        dirty=[dict(base,overlay=1),dict(base,texture=2),dict(base,coverZoom=2.3)]
        self.assertEqual(check.clean_candidates(pool+dirty,'芝麻'),pool)
        for goal in ('芝麻，15秒','芝麻制作过程','芝麻教程'):
            self.assertEqual(check.clean_candidates(pool+dirty,goal),pool+dirty)
        self.assertEqual(check.clean_candidates(pool[:3]+dirty,'芝麻'),pool[:3]+dirty)
        self.assertEqual(check.clean_candidates([dict(base,verified=True)]+pool+dirty,'芝麻'),
                         [dict(base,verified=True)]+pool+dirty)

    def test_only_registered_other_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            self.assertFalse(check.related_folders(folder))
            movie=folder/('成片-20261219-110000-'+'a'*32+'.mp4')
            movie.write_bytes(b'test')
            payload=[dict(type='视频',assetId='raw',start=0,end=2,inPoint=0,outPoint=2)]
            movie.with_suffix('.sources.json').write_text(json.dumps(payload),'utf8')
            self.assertEqual(autocut.folder_history(folder,submitted_only=True),[])
            for state in ('未送审','审核中','驳回','通过'):
                movie.with_suffix('.platform.json').write_text(json.dumps(dict(state=state)),'utf8')
                out=autocut.folder_history(folder,submitted_only=True)
                self.assertEqual(len(out),int(state!='未送审'))
                if out:
                    self.assertEqual(bool(out[0][1][0].get('previouslyRejected')),state=='驳回')
            self.assertFalse((folder/'.review-cache').exists())

    def test_manual_checks_are_not_platform_results(self):
        sources=[dict(type='视频',identity='运营素材',**{'from':'素材库'})]
        info=quality.assess(dict(planning={'goal':'芝麻'},voiced=True),sources)
        self.assertIn('挂载商品',''.join(info['warnings']))
        self.assertIn('AI',''.join(info['warnings']))
        self.assertNotIn('platform',info)
