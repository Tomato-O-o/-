import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import autocut
import flowtrace
import library
import remix
from planner import Request,Shot,ClipRange
from pydantic import ValidationError


class MixTest(unittest.TestCase):
    def setUp(self):
        context=tempfile.TemporaryDirectory()
        self.addCleanup(context.cleanup)
        self.path=Path(context.name)
        self.files=[self.path/f'{i}.mp4' for i in range(3)]
        for i,p in enumerate(self.files):
            p.write_bytes(f'file-{i}'.encode())
        self.assets=[dict(name=p.name,type='视频',**{'from':'上传'}) for p in self.files]
        self.rows=[dict(id=10*i+j,source=i,assetId=autocut.digest(p),anchor=j*4+2,
                        length=4,crop=None,movement=.25,texture=10,match=1,tags='',
                        fingerprint=hashlib.sha256(f'{i}-{j}'.encode()).hexdigest()[:16],
                        description='细节') for i,p in enumerate(self.files) for j in range(7)]
        self.req=Request(names=[x.name for x in self.files],local_cut=True,strict_sources=True,
                         placement='feed',prompt='地皮菜，9秒',mix_count=3)
        self.trace=dict(inventory=self.rows,requestedMix=3,inputs=[{}, {}, {}])

    def plan(self):
        with patch('flowtrace.record',side_effect=lambda *a,**k:self.trace.update(k)):
            result=remix.plan(self.req,self.rows,self.files,[],'指定素材',1024)
        self.edit=result['edit']
        self.edit.batch_size=3

    def render(self):
        def fake(edit,files,stage,movie,update):
            movie.write_bytes(b'test')
            cuts=[i*1.8 for i in range(len(edit.shots)+1)]
            windows=[dict(inPoint=s.anchor-.9,outPoint=s.anchor+.9,speed=1) for s in edit.shots]
            return dict(seconds=9,fps=30,windows=windows,cuts=cuts)
        with patch('autocut.inspect_pixels'):
            return autocut.produce(self.edit,self.assets,self.files,self.path,self.trace,
                                   self.path,lambda *args:None,fake)

    def test_three_distinct_previews_do_not_claim_authorization(self):
        self.plan()
        output,batch=self.render()
        self.assertEqual((len(output),batch['accepted'],batch['previews']),(3,0,3))
        self.assertEqual({x[1]['sources'][0]['name'] for x in output},{p.name for p in self.files})
        for movie,timing,record in output:
            self.assertEqual({s['source'] for s in record['export']},{0,1,2})
            self.assertEqual(record['inspection']['peerOverlap'],0)
            self.assertTrue(any('授权' in s for s in record['inspection']['problems']))
            self.assertEqual(record['planning']['plan'],record['export'])

    def test_interleave_preserves_each_camera_order_after_opening(self):
        rows=autocut.rank_pool(self.rows,[],9,0)
        self.assertEqual(len({r['assetId'] for r in rows}),3)
        self.assertTrue(all(a['assetId']!=b['assetId'] for a,b in zip(rows,rows[1:])))
        for source in range(3):
            times=[r['anchor'] for r in rows[1:] if r['source']==source]
            self.assertEqual(times,sorted(times))

    def test_repeat_omitted(self):
        self.plan()
        self.trace['mixes']=[self.trace['mixes'][0]]*3
        self.edit.confirmed_inputs=True
        output,batch=self.render()
        self.assertEqual((len(output),batch['accepted']),(1,1))
        self.assertIn('shortfall',batch)

    def test_modified_input_cannot_be_rendered(self):
        self.plan()
        self.files[1].write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'变化'):
            self.render()

    def test_range_validation(self):
        item=dict(video=True,seconds=10,tags='通用:冲泡@1-4.3 已授权')
        self.assertEqual(library.common_ranges(item,True),[('冲泡',1.,4.3)])
        for tag in ('通用:打蛋@3-2','通用:打蛋@0-12','通用:打蛋@-1-2','通用:打蛋@0-.2','通用:打蛋'):
            with self.subTest(tag=tag),self.assertRaises(ValueError):
                library.common_ranges(dict(item,tags=tag),True)
        with self.assertRaises(ValidationError):
            Shot(source=0,text='',anchor=4,clip_range=ClipRange(start=1,end=2))

    def test_specific_cues_never_inherit_manual_confirmation(self):
        self.plan()
        self.edit.confirmed_inputs=True
        self.trace['commonSources']=[dict(source=1)]
        for s in self.edit.shots:
            if s.source==1:
                s.clip_range=ClipRange(start=s.anchor-1,end=s.anchor+1)
                s.query='冲泡'
        rows=autocut.material_rows(self.edit,self.assets,self.files,self.trace)
        related=[s for s in rows if s.get('commonAction')]
        self.assertTrue(related)
        self.assertFalse(any(s['licensed'] for s in related))
        self.assertTrue(all(s['identity']=='通用片段 · 冲泡' for s in related))

    def test_extra_respects_goal_filter_and_opt_out(self):
        item=dict(id='d'*64,video=True,archived=False,bytes=10,tags='通用:冲泡@1-4.3')
        self.req.common_shots=True
        def choose():
            choices=remix.supplements(self.req,self.rows,self.files,1024)
            return choices[0] if choices else None
        with patch('library.catalog',return_value=[item]),patch('library.source',return_value=self.files[0]):
            self.assertIsNone(choose())
            self.req.prompt='红茶冲泡'
            self.assertEqual(choose()['cues'][0][0],'冲泡')
            self.req.prompt='红茶冲泡，仅用上传素材'
            self.assertIsNone(choose())
            self.req.prompt='红茶冲泡'
            item['tags']+=' 禁用'
            self.assertIsNone(choose())

    def test_product_names_precede_visual_guesses(self):
        rows=[dict(id=str(i),name=f'{i}.mp4',video=True,category='地皮菜' if i==0 else '海带',
                   bytes=10,tags='同款:甲 地皮菜' if i else '') for i in range(3)]
        got=library.preview_candidates([(25-i,item) for i,item in enumerate(rows)],'地皮菜炒鸡蛋')
        self.assertEqual([x['id'] for _,x in got],['1','2'])

    def test_no_mixing_single_video_with_itself(self):
        self.rows=self.rows[:4]
        with self.assertRaisesRegex(ValueError,'缺少'):
            self.plan()


    def test_three_manual_inputs_with_two_common_videos(self):
        self.req.prompt='茶叶冲泡和倒水，6秒'
        items={autocut.digest(p):dict(id=autocut.digest(p),name=p.name,video=True,
                archived=False,tags=tag,seconds=18) for p,tag in zip(self.files,
                ['同款:茶叶1 已授权','通用:冲泡@1-3','通用:倒水@9-11'])}
        with patch('library.entry',side_effect=lambda key,**kw:items[key]):
            self.plan()
            self.assertEqual([c['source'] for c in self.trace['commonSources']],[1,2])
            for i,variant in enumerate(self.trace['mixes']):
                shared=[s for s in variant['shots'] if s['source']!=0]
                self.assertEqual([s['source'] for s in shared],[1+i%2])
                self.assertTrue(shared[0]['clip_range'])
            remix.validate_sources(self.trace,self.files)
            items[autocut.digest(self.files[1])]['tags']='通用:冲泡@3-5'
            with self.assertRaisesRegex(ValueError,'范围有变化'):
                remix.validate_sources(self.trace,self.files)

    def test_actual_recipe_uses_only_selected_egg_sections(self):
        item=dict(id=library.EGGS)
        choices=[dict(slot=2,item=item,cues=library.common_ranges(item))]
        versions=remix.recipe_versions({remix.WOK:1,remix.DRY:0},choices,'地皮菜炒鸡蛋')
        self.assertEqual(3,len(versions))
        intervals=[]
        for name,shots in versions:
            self.assertEqual({s.source for s in shots},{0,1,2})
            ids=[s.source for s in shots]
            self.assertFalse(any(a==b==c for a,b,c in zip(ids,ids[1:],ids[2:])))
            common=next(s for s in shots if s.source==2)
            self.assertGreaterEqual(common.clip_range.start,8.29)
            self.assertLessEqual(common.clip_range.end,12.99)
            intervals.append((common.clip_range.start,common.clip_range.end))
        self.assertEqual(len(set(intervals)),3)

    def test_mix_count_boundaries(self):
        for n in (0,6,False,'2'):
            with self.assertRaises(ValidationError):
                Request(prompt='测试',names=['1'],mix_count=n)

    def test_multiple_reusable_files_are_rotated(self):
        self.req.common_shots=True
        self.req.prompt='冲泡茶叶'
        items=[dict(id=str(i)*64,bytes=12,video=True,archived=False,
                    tags='通用:冲泡@0-3') for i in range(5)]
        with patch('library.catalog',return_value=items),patch('library.source',return_value=self.files[0]):
            rows=remix.supplements(self.req,self.rows,self.files,1024)
            self.assertEqual([3,4,5],[row['slot'] for row in rows])
            self.assertFalse(remix.supplements(self.req,self.rows,self.files,20))

