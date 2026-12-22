"""Regression coverage for independent frame voting and safe replacement of a live index."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
from engine import np
import library
import multiframe as multi
import remix
import scene_tags
import shot_index


class TemporalTests(TestCase):
    def test_single_flash_and_unsupported_action(self):
        clip={'锅':3.,'鸡蛋':3.,'切肉':3.}
        frames={'锅':[2.,1.9,.1],'鸡蛋':[.1,.1,4.],'切肉':[2.8]*3}
        result=multi.fuse(clip,frames)
        self.assertEqual(result['objects'],['锅'])
        self.assertEqual(result['actions'],[])
        self.assertEqual(result['support'],{'锅':2})

    def test_competing_candidates_can_abstain(self):
        clip={'黄油':3.,'鸡蛋':3.,'锅':2.5}
        frames={word:[val]*3 for word,val in clip.items()}
        result=multi.fuse(clip,frames)
        self.assertNotIn('鸡蛋',result['objects'])
        self.assertNotIn('黄油',result['objects'])

    def test_no_automatic_cross_use_of_predictions(self):
        row=dict(start=0,end=2,multi=True,actions=['倒入'],objects=['锅'])
        with patch('scene_tags.segments',return_value=[row]):
            self.assertEqual(list(remix.scene_ranges({})),[])
            row['manual']=True
            self.assertEqual(list(remix.scene_ranges({})),[('倒入',0,2)])

    def test_mismatched_frames(self):
        with self.assertRaises(ValueError):
            multi.classify(np.zeros((2,512)),np.zeros((1,3,768)))
        with self.assertRaises(ValueError):
            multi.encode([])


class RefreshTests(TestCase):
    def setUp(self):
        base=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(library,'BASE',base))
        self.file=base/'sample.mp4'
        self.file.write_bytes(b'independent fake file')
        self.key=hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.item=dict(video=True,revision=4,id=self.key,archived=False,indexState='ready',tags='已授权')
        self.enterContext(patch('library.entry',return_value=self.item))
        self.enterContext(patch('library.source',return_value=self.file))
        self.target=shot_index.path_for(self.key)
        self.target.parent.mkdir()
        self.bounds=np.array([[0.,1.,.5]])
        self.vector=np.ones((1,512),dtype='float32')
        np.savez(self.target,bounds=self.bounds,vectors=self.vector)
        self.previous=self.target.read_bytes()
        self.enterContext(patch('shot_index.sample',return_value=(self.bounds,[None])))
        self.enterContext(patch('shot_index.encode',return_value=self.vector))
        self.enterContext(patch('multiframe.encode',return_value=np.ones((1,3,768))))
        self.label=dict(actions=['夹起'],objects=['筷子'],multi=True,support={'筷子':3,'夹起':3})
        self.check=self.enterContext(patch('multiframe.classify',return_value=[self.label]))

    def build(self):
        return shot_index.build(self.key,deep=True,refresh=True,revision=4)

    def test_model_failure_and_retry(self):
        self.check.side_effect=RuntimeError('inference failed')
        with self.assertRaises(RuntimeError):
            self.build()
        self.assertEqual(self.target.read_bytes(),self.previous)
        self.check.side_effect=None
        self.assertEqual(self.build(),1)
        with patch('multiframe.encode',side_effect=AssertionError('repeat inference')):
            self.assertEqual(self.build(),1)
        self.assertEqual(scene_tags.segments(self.item)[0]['support'],self.label['support'])
        self.item['shotEdits']={'0':dict(objects=['勺子'],actions=[])}
        row=scene_tags.segments(self.item)[0]
        self.assertNotIn('support',row)
        self.assertEqual(row['objects'],['勺子'])

    def test_simultaneous_revision_and_duplicate(self):
        def change(*_):
            with self.assertRaisesRegex(ValueError,'正在识别'):
                self.build()
            self.item['revision']+=1
            return [self.label]
        self.check.side_effect=change
        with self.assertRaisesRegex(ValueError,'已更新'):
            self.build()
        self.assertEqual(self.target.read_bytes(),self.previous)

    def test_protected_timelines(self):
        for field in ('shotEdits','checkedSegments'):
            self.item[field]=[True]
            with self.assertRaisesRegex(ValueError,'保留'):
                self.build()
            self.item.pop(field)
        self.assertEqual(self.target.read_bytes(),self.previous)

    def test_local_route_and_input(self):
        client=TestClient(app.app,base_url=app.URL)
        route='/library/'+self.key+'/multiframe'
        self.assertEqual(client.post(route,json={'revision':4}).status_code,403)
        def post(rev):
            return client.post(route,json={'revision':rev},headers={'X-Local-Edit':'1'}).status_code
        self.assertEqual(post(-1),422)
        self.assertEqual(post(True),422)
        self.assertEqual(post(3),409)
        self.item['tags']='禁用'
        self.assertEqual(post(4),409)
        self.assertEqual(self.target.read_bytes(),self.previous)
