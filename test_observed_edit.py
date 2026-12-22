import unittest
from types import SimpleNamespace
from unittest.mock import patch
import daily_batch as daily
import editorial
import motion_batch
import observed_edit as oe
import subject_audit
from planner import Request


def media(key, seconds=4):
    grade = dict(seconds=seconds, level='可优先选用' if seconds else '仅供试剪', reason='预检')
    return dict(id=key, name=str(key), category='示例货物', code='101', held=False,
                **{'3:4': grade, '原尺寸试算': grade})


def take(i, kind):
    return dict(id=i, source=i%2, assetId=str(i%2), anchor=3*i+1, start=i*3, end=i*3+2,
                length=2, coverZoom=1, crop=dict(top=0.,bottom=1.,left=0.,right=1.),
                fingerprint=['0000000000000000','ffffffffffffffff','ffffffff00000000',
                             '00000000ffffffff','aaaaaaaaaaaaaaaa'][i],
                proof=dict(focus='示例货物', complete=True, seen=True),
                observation=dict(scores={kind:20,'空镜':13}, kind=kind))


class ObservedBatch(unittest.TestCase):
    def test_unconfirmed_preview_budget_never_limits_confirmed_groups(self):
        rows=[('A', '', [], []), ('B', '101', [], []), ('C', '', [], [])]
        with patch('motion_batch.plans', return_value=rows):
            self.assertEqual(list(motion_batch.selected_groups({}, [], 1)),rows[:2])
            self.assertEqual(list(motion_batch.selected_groups({}, [], 0)),[rows[1]])
            with self.assertRaises(ValueError):
                list(motion_batch.selected_groups({}, [], -1))

    def test_production_gates_identical_across_entry_points(self):
        for second,expected in [(media(2),1),(media(2,0),0),(media(1),0),
                                (dict(media(2),held=True),0),(dict(media(2),code='102'),0),
                                (dict(media(2),category='另一货物'),0)]:
            records=[media(1),second]
            jobs=list(daily.production_groups(records))
            previews=list(motion_batch.plans(dict(records=records)))
            self.assertEqual((len(jobs),len(previews)),(expected,expected))
            if jobs:
                self.assertEqual(jobs[0][2],[r['id'] for r in previews[0][2]])

    def test_context_is_not_product(self):
        row=take(0,'表面')
        votes=['表面']*3
        def reason(margins):
            return oe.evidence(row,'示例货物',votes,row['observation']['scores'],margins)
        self.assertFalse(reason([2,2,1]))
        self.assertIn('配料',reason([2,-1,3]))
        row['proof']['caution']='混有其他款'
        self.assertTrue(reason([3,3,3]))
        prediction=('配菜',True,3,{'配菜'})
        term,decision=subject_audit.category_review(dict(category='示例货物'),prediction,
                                                     ['示例货物'],['示例货物'])
        self.assertEqual(term,'配菜')
        self.assertIn('逐镜核对',decision)

    def test_action_corroboration(self):
        self.assertFalse(oe.grounded_kind({},'切开',['切开','夹取']))
        self.assertFalse(oe.grounded_kind(dict(objects=['瓶子','碗']),'蘸取',['蘸取']))
        self.assertEqual(oe.grounded_kind(dict(objects=['勺子']),'取用',['取用']),'取用')
        self.assertFalse(oe.grounded_kind(dict(objects=['包装']),'开袋',['开袋']))

    def test_caption_edge_and_replacement(self):
        row=take(0,'外形')
        oe.pool_for([row],[])
        with patch('clip_evidence.read_frame',return_value=[dict(top=.823,bottom=.866,text='旧字幕')]):
            self.assertTrue(oe.old_caption(row,['file']))
        with patch('clip_evidence.read_frame',return_value=[]):
            self.assertTrue(oe.old_caption(row,['file']))
        proof=dict(source=0, complete=True, reason='', caution='', heard=True, seen=True)
        report=dict(warnings=[],problems=[])
        with patch('clip_evidence.read_frame',return_value=[
                dict(top=.7,bottom=.76,text='新字幕'), dict(top=.823,bottom=.866,text='旧字幕')]):
            editorial.review(None,[dict(start=0,end=1)],[dict(source=0,anchor=1,text='新字幕')],
                dict(inventory=[row],sourceChecks=[proof]),SimpleNamespace(voice=False,subtitles=True),report)
        self.assertTrue(report['editorial'][0]['replace'])
        self.assertIn('干扰',report['problems'][0])

    def test_plan_never_pads_by_repeating_a_buyer_question(self):
        rows=[take(i,k) for i,k in enumerate(['外形','手持','表面','掰开'])]
        request=Request(prompt='示例货物，15秒，3:4',names=['a','b'],placement='feed',
                        strict_sources=True,local_cut=True,voice=False)
        with patch('observed_edit.old_caption',return_value=False),patch('flowtrace.record') as record:
            result=oe.plan(request,'示例货物',rows,[],[],3)
        mixes=record.call_args.kwargs['mixes']
        self.assertEqual(result['edit'].batch_size,3)
        self.assertEqual(len(mixes),1)
        self.assertEqual(len(mixes[0]['shots']),4)
        self.assertIn('掰开',mixes[0]['title'])
        self.assertLess(result['edit'].seconds,15)

    def test_retry_bound_and_no_recycling_bad_shot(self):
        rows=[take(i,k) for i,k in enumerate(['外形','手持','表面','掰开','切面'])]
        oe.pool_for(rows,[])
        mix=dict(shots=[dict(source=s['source'],anchor=s['anchor']) for s in rows],
                 focus='切面',seconds=10)
        trace=dict(mixes=[mix],observedBatch=True,inventory=rows,motionSubject='示例货物')
        report=dict(editorial=[dict(shot=5,replace=True)],problems=['旧字幕'])
        with patch('observed_edit.old_caption',return_value=False):
            new=oe.repair(trace,mix,report,[])
            self.assertNotIn(rows[-1]['anchor'],[s['anchor'] for s in new['shots']])
            self.assertIsNone(oe.repair(trace,new,report,[]))

    def test_no_unbounded_reselection(self):
        rows=[take(i,k) for i,k in enumerate(['外形','手持','表面','掰开'])]
        request=Request(prompt='示例货物',names=['a','b'])
        with patch('observed_edit.old_caption',return_value=True):
            with self.assertRaisesRegex(ValueError,'旧字'):
                oe.plan(request,'示例货物',rows,[],[],1)

    def test_source_boundaries(self):
        row=take(0,'表面')
        row['allowed']=dict(start=.99,end=2)
        self.assertEqual(oe.pool_for([row],[]),[])
        self.assertIn('边界',row['motionReject'])

    def test_short_insert_is_silent_not_a_classifier_label(self):
        rows=oe.pool_for([take(0,'外形'),take(1,'表面'),take(2,'切面')],[])
        rows[1]['visualDetail']['seconds']=.95
        shots=oe.storyboard('示例货物',rows,'切面')
        self.assertFalse(shots[1].text)
        self.assertIn('切面',shots[2].text)
