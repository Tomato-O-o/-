import unittest
from pathlib import Path
from unittest.mock import patch

import admission
import library
import reel_guard


class AdmissionTest(unittest.TestCase):
    def setUp(self):
        self.item=dict(id='a',video=True,category='柿饼',tags='已授权 同款:A',indexState='ready',
                       name='a.mp4',width=1080,height=1920,linked=True)
        self.info=dict(audio='ready',ocr='ready',speech=[dict(text='柿饼就是柿子饼')],
                       screens=[dict(time=t,lines=[]) for t in [0,1,2,3]])
        self.target=(1080,1920)
        self.quality=dict(count=4,soft=0,similar=0)

    def grade(self,**kw):
        return admission.grade(self.item,self.info,self.target,quality=self.quality,problem='',**kw)

    def test_changes_in_rights_and_link(self):
        for overrides in [dict(archived=True),dict(tags='未授权'),dict(indexState='pending')]:
            self.assertTrue(admission.available(dict(self.item,**overrides)))
        with patch.object(library,'_linked_path',side_effect=ValueError('changed')):
            self.assertTrue(admission.available(self.item))

    def test_ranges_and_reservations(self):
        self.assertEqual(self.grade()['ranges'],[[0,3]])
        for key in ['trials','used']:
            self.assertEqual(self.grade(**{key:[(1.2,1.8)]})['ranges'],[[0,1],[2,3]])
        self.assertEqual(self.grade(trials=[(0,4)])['level'],'仅供试剪')
        self.info['screens'][2]['time']=8
        self.assertEqual(self.grade()['ranges'],[[0,3]])
        self.info['screens'][3]['time']=9
        self.assertEqual(self.grade()['ranges'],[[0,1],[8,9]])

    def test_grading(self):
        self.assertEqual(self.grade()['level'],'可优先选用')
        self.item['tags']='已授权'
        self.assertEqual(self.grade()['level'],'仅供试剪')
        self.item['category']='待确认'
        self.assertEqual(self.grade()['level'],'需要复核')
        self.info['ocr']='pending'
        self.assertFalse(self.grade()['ranges'])
        self.assertEqual(admission.grade({},None,self.target)['level'],'暂不可用')

    def test_budget(self):
        for secs,expected in [([],0),([30],0),([20,3],0),([20,5],1),([20,10],2),([0,0],0)]:
            self.assertEqual(admission.need(secs),expected)
        with self.assertRaises(ValueError):
            admission.need([],0)

    def test_boundaries(self):
        candidate=dict(self.item,id='b',category='果脯',visual='掰开',name='b.mp4')
        for changes in [dict(productOverride=True),dict(categorySource='用户纠正'),
                        dict(category='月饼'),dict(visual='')]:
            self.assertFalse(admission.clue(dict(candidate,**changes),'柿饼',self.info,'柿饼'))
        for text in ['不是柿饼是柿子饼','柿饼夹核桃柿子饼','柿饼']:
            self.assertFalse(admission.clue(candidate,'柿饼',dict(self.info,speech=[dict(text=text)]),'柿饼'))

    def test_scoped_selection(self):
        candidate=dict(self.item,id='b',category='果脯',visual='掰开',name='b.mp4')
        def search(goal='柿饼',used=None,**changes):
            spec=library.Search(goal=goal,strict_sources=True,preview_fallback=True)
            ranked=[(1,dict(candidate,**changes))]*2
            selected,_=admission.supplement(ranked,[(2,self.item)],spec,'柿饼',used or {},Path('.'))
            return [i['id'] for _,i in selected]
        with (patch.object(admission,'available',return_value=''),
              patch.object(reel_guard,'references',return_value={}),
              patch.object(admission.clip_evidence,'cached',return_value=self.info),
              patch.object(admission.intake_quality,'frames',return_value=self.quality)):
            self.assertEqual(search(),['a','b'])
            for tags in ['已授权 同款:B','未授权 同款:A','已授权 不补镜 同款:A']:
                self.assertEqual(search(tags=tags),['a'])
            for goal in ['柿饼夹核桃','仅用柿饼','柿饼，礼盒']:
                self.assertEqual(search(goal),['a'])
            self.assertEqual(search(used={'b':[(1,2)]}),['a'])
            self.assertEqual(search(archived=True),['a'])

    def test_late_hd_candidate_precedes_preview_limit(self):
        spec=library.Search(goal='柿饼',strict_sources=True,preview_fallback=True)
        ranked=[(10,dict(self.item,tags='已授权',id=str(i),reviewed=True,
                         width=1080 if i==4 else 480)) for i in range(5)]
        pool=library.preview_candidates(ranked,'柿饼','柿饼',limit=None)
        with (patch.object(admission,'available',return_value=''),
              patch.object(reel_guard,'references',return_value={}),
              patch.object(admission.clip_evidence,'cached',return_value=self.info),
              patch.object(admission.intake_quality,'frames',return_value=self.quality)):
            rows,_=admission.supplement(ranked,pool,spec,'柿饼',{},Path('.'))
        self.assertEqual([r['id'] for _,r in rows],['4','0','1','2'])

    def test_only_contributing_sources_block(self):
        trace=dict(search=dict(admissions=[dict(id='b',level='需要复核')],supplements=[dict(id='b')]))
        for key in ['a','b']:
            report=dict(problems=[])
            reel_guard.audit(report,[],[dict(assetId=key)],trace,Path('.'))
            self.assertEqual(bool(report['problems']),key=='b')
            self.assertEqual(report['supplementCheck']['shots'],[1] if key=='b' else [])
