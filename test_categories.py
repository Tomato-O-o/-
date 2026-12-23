import json
import tempfile
from pathlib import Path
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

import app
import categories
import selling
from engine import np


class Categories(unittest.TestCase):
    def setUp(self):
        vectors=(['面条','黑豆'],np.eye(2),None,np.array([[1.,0.]]),np.array([[0.,1.]]))
        self.enterContext(patch('categories.vectors',return_value=vectors))
        self.frames=[Obj(anchor=None),Obj(anchor=None)]

    def test_popcorn_requires_multiple_frames_and_a_margin_over_other_food(self):
        base=np.array([30.5,36.8,29.1,35.9,32.2,30.3,32.1,33.9,33.2])
        features=np.tile(base,(4,4,1))
        features[0,:,1]=49
        features[1,0,1]=52
        features[2,:,1]=49
        features[2,:,3]=52
        features[3,:,1]=49
        rows=[dict(category='小米',samples=4) for _ in features]
        rows[3].update(reviewed=True)
        with patch('categories.product_vectors',return_value=np.eye(9)):
            categories.refine_products(rows,features/100)
        self.assertEqual([row['category'] for row in rows],['爆米花','小米','小米','小米'])
        self.assertEqual(rows[0]['group'],'零食糕点')
        self.assertNotIn('tags',rows[0])

    def test_cake_requires_repeated_views_and_rejects_similar_pastries(self):
        features=np.zeros((5,4,512))
        features[:,:,:2]=[.40,.44]
        features[1,1:,1]=.30  # only one confident view
        features[2,:,4]=.46   # a tart scores higher
        rows=[dict(category='糕点',samples=4) for _ in features]
        rows[3].update(reviewed=True)
        rows[4].update(categorySource='画面文字')
        with patch('categories.cake_vectors',return_value=np.eye(14,512)), \
                patch('categories.dessert_vectors',return_value=np.zeros((14,512))), \
                patch('categories.product_vectors',return_value=np.zeros((9,512))):
            categories.refine_products(rows,features)
        self.assertEqual([r['category'] for r in rows],['蛋糕','糕点','糕点','糕点','糕点'])
        self.assertEqual(rows[0]['group'],'零食糕点')

    def test_category_needs_consistent_evidence(self):
        features=np.array([[.44,.21],[.42,.31]])
        with patch('matching.similarities',return_value=(None,features,None)):
            self.assertEqual(categories.detect('16秒',{},self.frames)[0],'面条')
            self.assertIsNone(categories.detect('黑豆',{},self.frames)[0])
            self.assertIsNone(categories.detect('面条黑豆',{},self.frames)[0])
            self.assertIsNone(categories.detect('面条',{0:['黑豆'],1:['黑豆']},self.frames)[0])
            features[:]=.2
            self.assertIsNone(categories.detect('16秒',{},self.frames)[0])

    def test_related_avoids_archived_reserved_and_off_topic(self):
        rows={k:dict(category='面条',offset=k,id=k) for k in range(6)}
        rows[4]['category']='黑豆'
        data=np.array([[[1.,0.]]*4]*6)
        data[5]=[0.,1.]
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('library.BASE', base))
        def info(k, archived=False):
            if k==0:
                raise ValueError('已移出')
            return dict(id=k,tags={1:'同款:别的货号',2:'不补镜'}.get(k,''))
        with patch('library.indexed',return_value=(rows,data)),patch('library.entry',side_effect=info),patch('library.source'):
            self.assertEqual(categories.related('面条',np.array([[1.,0.]]),4),[info(3)])
            self.assertFalse(categories.related(None,None,4))

    def test_keep_user_and_proof(self):
        items={1:[1],2:[2],3:[2]}
        for i in (1,2):
            cut=selling.Cut(id=i,role='展示',line='',seconds=1.5)
            self.assertEqual(cut.seconds,2)
            cuts=categories.ensure_mix([cut],items,Obj(proof=[i]),1,5)
            self.assertEqual({c.id for c in cuts},{1,2})

    def test_source_list_in_render_order(self):
        class Form(dict):
            def getlist(self,k):
                return [Obj(filename='a/b/商品.jpg')]
        form=Form(slots=json.dumps([None,'key']))
        edit=Obj(shots=[Obj(source=i,anchor=t,generated=False) for i,t in [(1,0),(0,None),(1,2)]])
        with patch('library.entry',return_value={'name':'下锅.mp4'}):
            sources=app.source_list(form,[Path('0.jpg'),Path('lib/v.mp4')],edit)
        self.assertEqual([s['from'] for s in sources],['素材库','上传','素材库'])
        self.assertEqual(sources[1]['name'],'商品.jpg')
        self.assertEqual(sources[0]['anchor'],0)
        self.assertNotIn('lib/',str(sources))

    def test_soup_sequence_requires_evidence_and_respects_intent(self):
        frames=[Obj(index=0,anchor=None)]
        for i,usage in enumerate(['挑起','热汤面','锅里','锅里','热汤面','挑起','热汤面','炒面']):
            frames.append(Obj(index=1,usage=usage,begin=i,end=i+1))
        scores=np.zeros((4,len(frames)))
        scores[0,0]=47
        scores[3,5]=46
        study=Obj(benefit='煮热汤面',problem='早餐',product='面条',proof=[2,4])
        script=Obj(shots=[Obj(line='答案是热汤面')])
        def plan(goal):
            return categories.soup_sequence(goal,study,script,frames,1,12)
        with patch('matching.similarities',return_value=scores):
            cuts=plan('12秒 9:16')
            self.assertEqual([c.id for c in cuts],[2,1,4,5,8,6,3,7])
            self.assertFalse(plan('只做炒面'))
            scores[3,5]=30
            self.assertFalse(plan('面条'))

    def test_filter_photo_collage_and_empty_board(self):
        import matching
        frames=[matching.Candidate(i,0,None,0,np.zeros((224,224,3),np.uint8)) for i in range(3)]
        scores=np.zeros((8,9))
        scores[0]=[46,45,40,41,40,38,44,44,37]
        scores[7,3]=43
        scores[6,2]=42
        scores[6,8]=48
        windows={}
        with patch('matching.similarities',return_value=scores):
            chosen=categories.noodle_photos(frames,windows,3)
        self.assertEqual([f.index for f in chosen],[0])
        self.assertIn('干面条',chosen[0].usage)
        self.assertLess(windows[0].bottom,.8)
        self.assertEqual(windows[0].top,0)
