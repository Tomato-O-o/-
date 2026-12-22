import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import library
import movement
import selling
import wan_local
from engine import np,cv2,ROOT
from planner import Shot, Edit, align_voice,phrase_end,Request
from matching import Candidate

class MotionTests(unittest.TestCase):
    def test_global_motion_does_not_count_as_subject_motion(self):
        a=np.random.default_rng(488).integers(0,256,(150,224),np.uint8)
        b=cv2.warpAffine(a,np.float32([[1,0,3],[0,1,1]]),(224,150))
        self.assertLess(movement.measure(a,b)[0],.15)
        b[:,112:]=np.roll(a[:,112:],-5,axis=0)
        self.assertGreater(movement.measure(a,b)[0],.22)
        self.assertEqual(movement.measure(a*0,a*0)[0],0)

    def test_voice_spans_short_cuts(self):
        shots=[Shot(source=0,text=t,pace=p) for t,p in [('倒入蛋液',15),('',13),('',18),('出锅',48)]]
        edit=Edit(placement='feed',review=True,seconds=5,shots=shots)
        cuts=align_voice(edit,[2.05,0.,0.,2.1])
        self.assertEqual(phrase_end(edit,0),3)
        self.assertEqual(cuts[-1],120)
        self.assertTrue(cuts[1]<24<cuts[3])
        self.assertTrue(all(b-a>=10 for a,b in zip(cuts,cuts[1:])))
        edit.review=False
        self.assertEqual(phrase_end(edit,0),1)

    def test_library_requires_exact_active_shared_group(self):
        import hashlib
        root=Path(self.enterContext(TemporaryDirectory(dir=ROOT)))
        self.enterContext(patch.object(library,'BASE',root))
        def make(filename,group,hidden=False):
            key=hashlib.sha256(filename.encode()).hexdigest()
            folder=root/key
            folder.mkdir()
            ext=Path(filename).suffix
            path=folder/('media'+ext)
            path.write_bytes(filename.encode())
            data=dict(id=key,name=filename,tags=group,video=ext=='.mp4',extension=ext,
                      bytes=path.stat().st_size,archived=hidden)
            (folder/'info.json').write_text(json.dumps(data))
            return path
        a=make('a.jpg','同款:甲')
        b=make('b.jpg','同款:乙')
        c=make('c.jpg','通用')
        make('a.mp4','同款:甲')
        make('b.mp4','同款:乙')
        make('old.mp4','同款:甲',True)
        self.assertEqual([m['name'] for m in library.companions([a],100)],['a.mp4'])
        self.assertFalse(library.companions([a,b],100))
        self.assertFalse(library.companions([a,c],100))
        self.assertFalse(library.companions([a],1))

    def test_horizontal_request_uses_supported_actions(self):
        study=selling.Analysis(product='【品名】',buyer='家庭',problem='炒蛋配什么',benefit='炒蛋新搭配',
                               proof=[5],missing='')
        tags=['鸡蛋/倒入','','','辣椒/倒入','提及本品/倒入','提及本品/热炒','鸡蛋/倒入','翻炒','出锅','提及本品','拌饭']
        items={i:[1,2,'炒鸡蛋' if i<=3 else '可见炒蛋',tag] for i,tag in enumerate(tags,1)}
        script=selling.Script(prompt='试试这道菜',shots=[selling.Cut(id=1,role='开头',line='先炒蛋',seconds=2)])
        frames=[Candidate(0,i,float(i),2,None,action=movement.Action(.7,float(i),.5,.5)) for i in items]
        req=Request(prompt='15秒 16:9',visual=True,names=['a.mp4'],placement='feed')
        spec=selling.instructions(req)[0]
        result=selling.assemble(req,spec,frames,items,{},'香菇',study,script)
        edit=result['edit']
        self.assertEqual(edit.ratio,'16:9')
        self.assertEqual(edit.seconds,15)
        self.assertTrue(edit.action_edit)
        self.assertGreaterEqual(len(edit.shots),10)
        self.assertIn('香菇',''.join(s.text for s in edit.shots))
        self.assertFalse(selling.pairing(study,items,'香菇','只拍清洗',script))

    def test_wan_graph_is_local_and_off_by_default(self):
        with patch.dict(os.environ,{'JIANXU_WAN_LOCAL':''}):
            self.assertFalse(wan_local.enabled())
        graph=wan_local.workflow('example.png',Shot(source=0,text='',query='食材'),'16:9',72)
        self.assertEqual(graph['7']['inputs']['start_image'],['1',0])
        self.assertEqual(graph['7']['inputs']['length'],73)
        self.assertEqual(graph['11']['class_type'],'SaveAnimatedWEBP')
        self.assertNotIn('http',str(graph))
