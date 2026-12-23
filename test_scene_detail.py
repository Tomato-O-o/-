import unittest
from pathlib import Path
from unittest.mock import patch

from engine import np
import multiframe
import scene_tags
import scene_lexicon
import shot_index


class SceneDetailTests(unittest.TestCase):
    def test_short_insert_and_continuous_take(self):
        delta=np.zeros(300)
        delta[45]=65
        delta[58]=80
        cuts=shot_index.boundaries(delta,30,300,fine=True)
        self.assertIn(1.5,cuts)
        self.assertIn(58/30,cuts)
        self.assertLessEqual(max(np.diff(cuts)),2.25+.034)
        self.assertEqual(cuts[-1],10)

    def test_first_frame_belongs_to_one_child_only(self):
        point=dict(start=0,end=4,time=2,sampleTime=0,objects=['油'],actions=[])
        rows=[dict(start=0,end=2,time=1),dict(start=2,end=4,time=3)]
        old=[[0,4,2]]
        self.assertEqual(scene_tags.aligned_samples(rows,[point],old),{0:point})
        middle=dict(point,sampleTime=2)
        self.assertEqual(scene_tags.aligned_samples(rows,[middle],old),{1:middle})
        for changed in (dict(point,sampleTime=4),dict(point,end=4.1),dict(point,time=1.9)):
            self.assertFalse(scene_tags.aligned_samples(rows,[changed],old))
        self.assertFalse(scene_tags.aligned_samples(rows,[point],[]))

    def test_sample_does_not_spread_over_unrelated_timeline(self):
        child=dict(start=0,end=4,time=2)
        samples=[dict(start=0,end=.5,time=.2,objects=['杯子'],actions=[])]
        self.assertFalse(scene_tags.aligned_samples([child],samples,[[0,.5,.2]]))

    def test_mixed_sources_keep_local_tools_and_exclude_competing_ingredients(self):
        r=dict(start=0,end=2,time=1,objects=['鸡蛋','锅','勺子'],actions=['炒蛋','翻炒'],
               support={'鸡蛋':3,'锅':2,'勺子':1,'炒蛋':3,'翻炒':3},multi=True,detailed=True)
        sample=dict(time=.8,objects=['黄油'],actions=['倒入'])
        result=scene_tags.combine_sample(r,sample)
        self.assertEqual(result['objects'],['黄油','锅'])
        self.assertEqual(result['actions'],['倒入'])
        self.assertEqual(result['observed'],['黄油','倒入'])
        self.assertEqual(result['time'],1)
        self.assertEqual(result['sampleTime'],.8)
        self.assertEqual(result['support'],{'锅':2})
        self.assertIn('鸡蛋',r['objects'])
        self.assertEqual(scene_tags.combine_sample(r,dict(sample,actions=[]))['actions'],['翻炒'])

    def test_extra_probe_needs_both_models_and_multiple_frames(self):
        cn=np.full(len(scene_lexicon.PROBES),3.)
        en=np.zeros((3,len(cn)))
        index=list(scene_lexicon.PROBES).index('柠檬')
        def detect():
            features=np.zeros((1,512))
            n=len(multiframe.VOCAB)
            calibration=(np.zeros((n,768)),np.zeros(n),np.ones(n))
            with (
                patch('scene_lexicon.scores',return_value=(cn[None],en[None])),
                patch('multiframe.REFERENCE', new=Path(__file__)),
                patch('multiframe.reference',return_value=calibration),
                patch('scene_tags.scores',return_value={k:np.zeros(1) for k in scene_tags.GROUPS}),
            ):
                return multiframe.classify(features,np.zeros((1,3,768)),True)[0]
        en[0,index]=5
        self.assertNotIn('柠檬',detect()['objects'])
        en[2,index]=3
        self.assertEqual(detect()['support']['柠檬'],2)
        cn[index]=0
        self.assertNotIn('柠檬',detect()['objects'])
