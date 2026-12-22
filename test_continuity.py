from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

import categories
import continuity
import engine
import selling
from engine import np


class ContinuityTests(unittest.TestCase):
    def test_fast_motion_does_not_hide_the_real_cut(self):
        data=np.zeros((12,8,8,3),np.uint8)
        data[5:]=130
        data[6:]=145
        data[7:]=180
        self.assertEqual(engine.align_scene_cuts([0,7,12],data),[0,5,12])
        self.assertEqual(engine.align_scene_cuts([0,7,12],data//6),[0,7,12])

    def shots(self):
        words=['成品','下锅','拨散','葱花','热汤','捞面','加蛋','开饭']
        return [Obj(index=1,begin=i*2,end=i*2+2,length=2,caption=w,usage='未验证',anchor=i*2+1)
                for i,w in enumerate(words)]

    def test_broken_sequence_rejected(self):
        for fault in ('gap','file','missing','unrelated'):
            frames=self.shots()
            scores=np.ones((7,8))*45
            if fault=='gap':
                frames[4].begin+=1
            elif fault=='file':
                frames[4].index=2
            elif fault=='missing':
                frames[4].caption=''
            else:
                scores[3,3]=15
            with patch('matching.similarities',return_value=scores):
                self.assertFalse(continuity.check_recipe(frames))
                self.assertEqual(frames[0].usage,'未验证')

    def test_recipe_order_and_duration(self):
        frames=self.shots()
        with patch('matching.similarities',return_value=np.ones((7,8))*45):
            self.assertTrue(continuity.check_recipe(frames))
        frames.insert(0,Obj(index=0,usage='干面条原貌',anchor=None))
        old=Obj(shots=[selling.Cut(id=8,role='重复',line='再把面夹起。',seconds=2)])
        study=Obj(proof=[3,4,7])
        def cuts(goal):
            return continuity.recipe_sequence(goal,study,old,frames,1,20)
        for goal in ['不要鸡蛋','只展示干面','炒面']:
            self.assertFalse(cuts(goal))
        ordered=cuts('20秒 9:16')
        self.assertEqual([c.id for c in ordered],[2,1,3,4,5,6,7,8,9])
        self.assertEqual(sum('蛋' in c.line for c in ordered),1)
        self.assertIn('蛋',ordered[-2].line)
        self.assertNotIn('夹起',ordered[-2].line)
        shots=[Obj(purpose=c.role) for c in ordered]
        self.assertTrue(continuity.pace_recipe(shots,frames,[c.id for c in ordered]))
        self.assertTrue(all(s.pace>0 for s in shots))

    def test_adjacent_short_recipe_never_goes_back_to_dry_noodles(self):
        frames=[Obj(index=0,usage='干面条原貌')]
        for i,usage in enumerate(['热汤面','挑起','锅里','锅里','热汤面','锅里','热汤面']):
            frames.append(Obj(index=1,begin=i,end=i+1,usage=usage,caption='鸡蛋' if i==4 else ''))
        study=Obj(proof=[5],benefit='热汤面',problem='',product='面条')
        steps=categories.soup_sequence('8秒',study,Obj(),frames,1,8)
        self.assertEqual([c.id for c in steps],[2,1,4,5,6,3])
