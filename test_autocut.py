import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app
import autocut
import engine
import flowtrace
import library
from planner import Edit,Shot


class AutoCutTest(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory(dir=app.ROOT)))
        self.enterContext(patch.object(app,'OUT',self.folder))
        self.enterContext(patch.object(app,'jobs',{}))
        self.enterContext(patch.object(flowtrace,'runs',{}))
        self.enterContext(patch.object(app.pool,'submit',side_effect=lambda fn,*args:fn(*args)))
        self.id=uuid4().hex
        self.client=TestClient(app.app,base_url=app.URL,headers={'X-Local-Edit':'1','X-Workflow-Id':self.id})
        self.files=[('media',(f'{k}.mp4',bytes([k])*24)) for k in range(2)]

    def test_overlap_counts_union_once(self):
        one=dict(assetId='a',type='视频',start=0,end=10,inPoint=5,outPoint=15)
        past=[dict(one,inPoint=1,outPoint=8),dict(one,inPoint=7,outPoint=10)]
        self.assertEqual(autocut.overlap([one],past),50)
        self.assertEqual(autocut.overlap([one],[dict(one,assetId='b')]),0)
        self.assertEqual(autocut.exposure([one,dict(one,assetId='b')])['share'],50)
        self.assertEqual(autocut.overlap([dict(one,fingerprint='ff')],[dict(one,assetId='b',fingerprint='fe')]),100)

    def test_rights_and_group(self):
        self.assertTrue(library.licensed(dict(tags='同款:123 已授权')))
        for tag in ('未授权','尚未已授权','已授权 禁用','已授权 授权到期','同款:已授权'):
            self.assertFalse(library.licensed(dict(tags=tag)))
        items=[dict(id=str(i),tags=t,bytes=1,video=True) for i,t in enumerate(
            ['同款:甲 未授权','同款:甲 已授权','同款:乙 已授权','同款:甲 已授权','同款:甲 已授权 不补镜'])]
        with patch('library.rank',return_value=[(10,x) for x in items]):
            self.assertEqual(library.select(library.Search(goal='甲',strict_sources=True)),[items[1],items[3]])
        with patch('library.rank',return_value=[(10,items[0])]):
            with self.assertRaisesRegex(ValueError,'授权'):
                library.select(library.Search(goal='商品',strict_sources=True))

    def test_profile_and_bounds(self):
        shot=Shot(source=0,text='')
        result=engine.protected_fit(shot,(1080,1920),'cover',(720,960,30))
        self.assertEqual((result['requestedZoom'],result['zoom'],result['protected']),(2,2,False))
        self.assertFalse(engine.protected_fit(shot,(1080,1920),'cover',(1080,1920,30))['protected'])
        for number in (0,6,True,-1):
            with self.assertRaises(ValidationError):
                Edit(shots=[shot],batch_size=number)

    def test_result_revision_and_isolation(self):
        url='/history/'+self.id+'/review'
        data={'revision':0,'state':'驳回','reason':'重复内容'}
        self.assertEqual(self.client.post(url,json=data).status_code,404)
        movie=self.folder/f'成片-20261217-123456-{self.id}.mp4'
        movie.write_bytes(b'x')
        self.assertEqual(self.client.post(url,json=data,headers={'origin':'https://example.org'}).status_code,403)
        self.assertEqual(self.client.post(url,json=dict(data,reason=' ')).status_code,422)
        self.assertEqual(self.client.post(url,json=data).json()['revision'],1)
        self.assertEqual(self.client.post(url,json=data).status_code,409)
        self.assertEqual(self.client.get('/history').json()[0]['platform']['reason'],'重复内容')
        self.assertEqual(self.client.post(url,json=dict(data,revision=1,state='通过')).json()['reason'],'')

    def test_video_listing_tracks_product_separately_from_audit(self):
        url='/history/'+self.id+'/review'
        movie=self.folder/f'成片-20261217-123456-{self.id}.mp4'
        movie.write_bytes(b'x')
        record=dict(shop='测试店',itemId='1234567890123',name='样品',status='已上架',videoId='gh_22')
        data=dict(state='通过',revision=0,listing=record)
        for invalid in [dict(data,state='审核中'),dict(data,listing=dict(record,videoId='')),
                        dict(data,listing=dict(record,shop=' ')),dict(data,listing=dict(record,itemId='NaN'))]:
            self.assertEqual(self.client.post(url,json=invalid).status_code,422)
        self.assertEqual(self.client.post(url,json=data).json()['listing'],record)
        self.assertEqual(self.client.post(url,json=data).status_code,409)
        self.assertEqual(self.client.post(url,json=dict(state='通过',revision=1)).json()['listing'],record)
        self.assertEqual(self.client.get('/history').json()[0]['platform']['listing'],record)
        other='c'*32 if self.id!='c'*32 else 'd'*32
        (self.folder/f'成片-20261217-123457-{other}.mp4').write_bytes(b'x')
        self.assertEqual(self.client.post('/history/'+other+'/review',json=data).status_code,409)

    def test_first_platform_decision_survives_revisions(self):
        movie=self.folder/f'成片-20261217-123456-{self.id}.mp4'
        movie.write_bytes(b'x')
        url='/history/'+self.id+'/review'
        for revision,state in enumerate(['审核中','驳回','审核中','通过']):
            response=self.client.post(url,json=dict(state=state,revision=revision,reason='重复'))
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['firstDecision'],'驳回' if revision else None)
        decision=self.client.get('/history').json()[0]['platform']
        self.assertEqual((decision['state'],decision['firstDecision']),('通过','驳回'))
        path=movie.with_suffix('.platform.json')
        path.write_text(json.dumps(dict(state='通过',revision=3)),encoding='utf8')
        self.assertEqual(app.review_info(movie)['firstDecision'],'未知')
        path.write_text(json.dumps(dict(state='通过',revision=1)),encoding='utf8')
        self.assertEqual(app.review_info(movie)['firstDecision'],'通过')
        path.write_text(json.dumps(dict(state='通过',revision=True)),encoding='utf8')
        self.assertEqual(app.review_info(movie)['state'],'记录异常')

    def submit(self,confirmed):
        import hashlib
        keys=[hashlib.sha256(x[1][1]).hexdigest() for x in self.files]
        pool=[dict(id=n,source=n%2,anchor=n*4+2,assetId=keys[n%2],texture=10,match=0,movement=.5,
                   length=4,crop=None,fingerprint=hashlib.sha256(str(n).encode()).hexdigest()[:16],
                   description='实拍动作',tags='') for n in range(8)]
        edit=Edit(placement='feed',seconds=5,review=True,auto_check=True,confirmed_inputs=confirmed,
                  batch_size=3,voice=False,shots=autocut.local_shots(pool[:2],'测试',[],0))
        trace=dict(state='ready',plan=flowtrace.storyboard(edit),inventory=pool,quick=True,
                   inputs=[{},{}],goal='测试')
        flowtrace.runs[self.id]=(0,trace)
        url='/jobs/'+self.id
        def render(e,files,folder,output,progress,*,prepared):
            self.assertEqual(len(prepared[1]),len(e.shots))
            output.write_bytes(b'test')
            return dict(seconds=5,fps=30,cuts=[0,2.5,5],windows=[dict(inPoint=s.anchor-1.25,
                        outPoint=s.anchor+1.25,speed=1) for s in e.shots])
        with patch('app.render',side_effect=render),patch('autocut.inspect_pixels'), patch('engine.video_info',return_value=(720,960,30)):
            result=self.client.post(url,data={'edit':edit.model_dump_json()},files=self.files).json()
        self.assertEqual(result['state'],'ready',result)
        self.assertEqual(self.client.post(url,data={'edit':'{}'}).json(),result)
        app.jobs.clear()
        again=self.client.get(url).json()
        self.assertEqual(result['timing']['batch'],again['timing']['batch'])
        return result['timing']['batch']

    def test_batch_and_restart(self):
        batch=self.submit(True)
        self.assertEqual(batch['accepted'],3,batch)
        self.assertEqual(len(self.client.get('/history').json()),3)
        self.assertEqual(len(set(batch['files'])),3)

    def test_unconfirmed_material_never_auto_passes(self):
        batch=self.submit(False)
        self.assertEqual(batch['accepted'],0)
        self.assertEqual(len(batch['files']),1)
        self.assertIn('授权',batch['shortfall'])

    def test_partial_batch_on_exhaustion(self):
        with patch('autocut.alternatives',side_effect=lambda base,*a:base):
            batch=self.submit(True)
        self.assertEqual(batch['accepted'],1)
        self.assertIn('缺少',batch['shortfall'])

    def test_metadata_error_stops_delivery(self):
        with patch('flowtrace.save',return_value=False):
            with self.assertRaisesRegex(AssertionError,'质检报告'):
                self.submit(True)
        self.assertEqual(self.client.get('/history').json(),[])


    def test_rejected_cut_is_flagged_before_regular_limit(self):
        original=dict(name='原片',assetId='a',start=0,end=5,inPoint=0,outPoint=5,type='视频',licensed=True)
        current=[original,dict(original,assetId='b',start=5,end=10)]
        old=[dict(original,outPoint=4,previouslyRejected=True)]
        report=autocut.assessment(current,[],[('rejected',old,'')])
        self.assertEqual(report['overlap'],40)
        self.assertTrue(any('驳回' in x for x in report['problems']))

    def test_uneditable_group_conflict(self):
        files=[self.folder/f'{i}.mp4' for i in range(2)]
        for i,path in enumerate(files):
            path.write_bytes(bytes([i]))
        edit=Edit(confirmed_inputs=True,shots=[Shot(text='',source=i) for i in range(2)])
        with patch('library.entry',side_effect=[{'tags':'同款:A 已授权'},{'tags':'同款:B 已授权'}]):
            rows=autocut.material_rows(edit,[{'from':'素材库','type':'视频'}]*2,files,{'inputs':[{},{}]})
        self.assertTrue(all(r.get('conflict') and not r['licensed'] for r in rows))

    def test_full_screen_default_and_manual_uncropped(self):
        from planner import Request,instructions,Framing
        shot=Shot(source=0,text='',framing=Framing(top=0,bottom=.72))
        self.assertEqual(Edit(shots=[shot]).fit,'cover')
        self.assertEqual(instructions(Request(names=['a.mp4'],prompt='柿饼'))[0]['fit'],'cover')
        self.assertEqual(instructions(Request(names=['a.mp4'],prompt='保留全图'))[0]['fit'],'contain')
        for mode,zoom in [('cover',2.78),('contain',1.5)]:
            profile=engine.protected_fit(shot,(1080,1920),mode,(720,960,30))
            self.assertEqual(profile['zoom'],zoom)
            self.assertEqual(profile['fit'],mode)
        self.assertLess(engine.framing_cost(1080,1920,(1080,1920)),engine.framing_cost(720,960,(1080,1920)))

    def test_preflight_protects_each_selected_rectangle_before_encoding(self):
        from planner import Framing
        edit=Edit(placement='feed',ratio='3:4',shots=[
            Shot(source=0,text=''),
            Shot(source=0,text='',framing=Framing(top=.1,bottom=.65)),
            Shot(source=1,text=''),Shot(source=2,text='')])
        pictures=engine.preflight(edit,{0:(720,960,30),1:(1280,1280,24),2:(854,480,30)})
        self.assertEqual([p['protected'] for p in pictures],[False,True,True,True])
        self.assertEqual(pictures[1]['sourceCrop'],[720,528])
        self.assertEqual(pictures[1]['foreground'],[1080,792])
        self.assertEqual(pictures[2]['requestedVisibleFraction'],.75)
        self.assertEqual(pictures[3]['requestedZoom'],3)
        for picture in pictures:
            self.assertLessEqual(picture['zoom'],1.5)
            self.assertEqual(picture['visibleFraction'],1)
            self.assertTrue(all(v%2==0 for v in picture['foreground']))
        self.assertEqual(edit.fit,'cover')
        self.assertEqual(edit.shots[1].framing.top,.1)
        # A bad final shot must stop even the first encode.
        with patch.object(engine,'video_info',side_effect=[(720,960,30),(1280,1280,30),(1,1,30)]), \
                patch.object(engine,'segment') as encode, self.assertRaisesRegex(ValueError,'取景区域'):
            engine.render(edit,[self.folder/f'{i}.mp4' for i in range(3)],self.folder,
                          self.folder/'test.mp4',lambda *args:None)
        encode.assert_not_called()

    def test_invalid_last_frame_stops_before_first_renderer_call(self):
        edit=Edit(placement='feed',shots=[Shot(source=k,text='') for k in range(2)])
        files=[self.folder/f'{k}.mp4' for k in range(2)]
        with patch('engine.video_info',side_effect=[(720,960,30),(1,1,30)]), \
                patch('autocut.candidates',return_value=[(edit,[])]), \
                patch('autocut.assessment',return_value={'problems':[]}), \
                patch('engine.render') as renderer, self.assertRaisesRegex(ValueError,'取景区域'):
            autocut.produce(edit,[],files,self.folder,{},self.folder,lambda *a:None,renderer)
        renderer.assert_not_called()
        self.assertFalse((self.folder/'take-1').exists())

    def test_preflight_honours_explicit_contain_and_never_enlarges_past_limit(self):
        for size in engine.SIZES.values():
            for w,h in [(698,930),(1080,1920),(480,854),(3840,2160),(1280,1280)]:
                for mode in ('cover','contain'):
                    picture=engine.safe_picture((w,h,30),size,(.05,.07,.95,.94),mode)
                    if mode=='contain':
                        self.assertFalse(picture['protected'])
                    for pixels,native,limit in zip(picture['foreground'],picture['sourceCrop'],size):
                        self.assertLessEqual(pixels,native*1.5)
                        self.assertLessEqual(pixels,limit)
                    self.assertEqual(picture['visibleFraction'],1)

    def test_preview_only_stops_after_inspection_but_keeps_actionable_retries(self):
        for defect,expected in [({},1),({'texture':0},2),({'replace':True},2),({'borderCheck':'左右'},2)]:
            with self.subTest(defect=defect):
                edit=Edit(placement='feed',review=True,auto_check=True,voice=False,music=False,
                          shots=[Shot(source=0,text=''),Shot(source=1,text='')])
                trace=dict(previewOnly=True,inventory=[dict(assetId='a'),dict(assetId='b')])
                def versions(*args):
                    for i in range(3):
                        rows=[dict(assetId=k,licensed=True,type='视频',previewOnly=True,
                                   start=n*2,end=n*2+2,name=k) for n,k in enumerate('ab')]
                        if i==0:
                            rows[0].update(defect)
                        yield edit,rows
                def fake(proposal,files,stage,movie,update,*,prepared):
                    self.assertTrue(all(p["protected"] for p in prepared[1]))
                    movie.write_bytes(b'mock')
                    return dict(seconds=4,fps=30,cuts=[0,2,4],windows=[{},{}])
                def inspect(movie,rows,shots,trace,edit,report):
                    if rows[0].get('replace'):
                        report['problems'].append('需要换镜')
                with tempfile.TemporaryDirectory() as tmp, patch('autocut.candidates',versions), \
                        patch('autocut.inspect_pixels') as pixels, patch('editorial.review',side_effect=inspect) as review, \
                        patch('reel_guard.audit') as audit, patch('engine.video_info',return_value=(480,480,30)):
                    takes,batch=autocut.produce(edit,[],[Path('a.mp4'),Path('b.mp4')],Path(tmp),trace,Path(tmp),lambda *a:None,fake)
                self.assertEqual((batch['rendered'],batch['accepted'],len(takes)),(expected,0,1))
                self.assertEqual((pixels.call_count,review.call_count,audit.call_count),(expected,)*3)
                self.assertIn('试剪',takes[0][2]['inspection']['problems'][0])
        for field,value in [('overlap',55),('internal',20),('copy',85),('share',76),('rejectedOverlap',35)]:
            self.assertTrue(autocut.preview_needs_recut([], {field:value}))

    def test_protected_canvas_does_not_crush_dark_background_to_black(self):
        import numpy as np
        pattern='color=c=0x262626:s=320x240:r=24:d=1'
        graph=engine.soft_background((360,480),(360,270),'edge')
        raw=engine.ff('-f','lavfi','-i',pattern,'-filter_complex',graph,
                      '-frames:v','1','-pix_fmt','gray','-f','rawvideo','pipe:1')
        pixels=np.frombuffer(raw,np.uint8).reshape(480,360)
        self.assertLess(abs(float(pixels[-1].mean())-float(pixels[240].mean())),4)

    def test_combined_preview_retains_both_edges_and_excludes_old_text_area(self):
        import local_proof
        import numpy as np
        source=self.folder/'low.mp4'
        # The side stripes touch both outer edges. Yellow is outside the allowed frame.
        pattern=('color=c=green:s=320x240:r=30:d=5,drawbox=w=32:h=ih:c=red:t=fill,'
                 'drawbox=x=288:w=32:h=ih:c=blue:t=fill,drawbox=y=184:w=iw:h=56:c=yellow:t=fill')
        engine.ff('-f','lavfi','-i',pattern,'-c:v','libx264',source)
        movie=local_proof.render({'asset':source},[('asset',0,2,0,.75,''),
                                                   ('asset',2,3,0,.75,'')],self.folder,5)
        raw=engine.ff('-i',movie,'-vf','fps=1,format=rgb24','-f','rawvideo','pipe:1')
        frames=np.frombuffer(raw,np.uint8).reshape(-1,960,720,3)
        self.assertEqual(len(frames),5)
        # 320 x 180 fits as 480 x 270, aligned at x=120. Never stretch it to 720.
        self.assertGreater(frames[:,470:490,123:145,0].mean(),210)
        self.assertGreater(frames[:,470:490,575:597,2].mean(),210)
        self.assertFalse(np.any((frames[:,:,:,0]>200) & (frames[:,:,:,1]>200)))

    def test_focus_tracks_asymmetric_detail_and_checks_borders(self):
        import numpy as np
        frames=np.zeros((3,96,96,3),np.uint8)
        self.assertEqual(engine.focus_offset(frames,True,.54),.5)
        frames[:,32:72,68:88,0]=240
        self.assertGreater(engine.focus_offset(frames,True,.54),.7)
        self.assertLess(engine.focus_offset(frames[:,:,::-1],True,.54),.3)
        pattern=np.random.default_rng(123).integers(60,220,size=(3,224,224),dtype=np.uint8)
        self.assertEqual(autocut.suspect_borders(pattern),'')
        pattern[:,:45]=pattern[:,-45:]=25
        self.assertEqual(autocut.suspect_borders(pattern),'上下')
        self.assertEqual(autocut.suspect_borders(pattern.transpose(0,2,1)),'左右')

    def test_full_screen_edges_are_real_source_pixels(self):
        from planner import Framing
        import numpy as np
        src=self.folder/'bars.mp4'
        # Stripes mark the real top and bottom of the allowed 72 percent. Yellow represents old subtitles.
        pattern='color=c=green:s=360x480:r=24:d=2,drawbox=y=0:w=iw:h=40:c=red:t=fill,drawbox=y=306:w=iw:h=40:c=blue:t=fill,drawbox=y=350:w=iw:h=130:c=yellow:t=fill'
        engine.ff('-f','lavfi','-i',pattern,'-c:v','libx264',src)
        for mode in ['cover','contain']:
            shot=Shot(source=0,text='',framing=Framing(top=0,bottom=.72))
            edit=Edit(placement='feed',shots=[shot],fit=mode)
            out=self.folder/(mode+'.mp4')
            with patch.dict(engine.SIZES,{'9:16':(270,480)}):
                engine.segment((src,2,[(0,2,0,0)]),edit,shot,24,0,out,video=(360,480,24))
            raw=engine.ff('-i',out,'-frames:v','1','-vf','scale=54:96,format=rgb24','-f','rawvideo','pipe:1')
            pixels=np.frombuffer(raw,np.uint8).reshape(96,54,3)
            if mode=='cover':
                self.assertGreater(pixels[:4,:,0].mean(),220)
                self.assertGreater(pixels[-4:,:,2].mean(),220)
                self.assertLess(pixels[-4:,:,0].mean(),25)
            else:
                self.assertLess(pixels[:4].max(),35)
                self.assertLess(pixels[-4:].max(),35)

    def test_real_30fps_export_with_transition_and_history(self):
        src=self.folder/'30fps.mp4'
        engine.ff('-f','lavfi','-i','testsrc2=s=720x960:r=30:d=6','-c:v','libx264','-preset','ultrafast',src)
        edit=Edit(seconds=5,placement='feed',voice=False,music=False,fit='cover',
            shots=[Shot(source=0,text='',duration=3),Shot(source=0,text='',duration=2,transition='dissolve')])
        out=self.folder/f'成片-20261217-123456-{self.id}.mp4'
        timing=engine.render(edit,[src],self.folder,out,lambda *args:None)
        self.assertEqual(engine.video_info(out),(1080,1920,30))
        self.assertEqual(timing['cuts'],[0,3,5])
        picture=timing['windows'][0]['picture']
        self.assertEqual((picture['requestedZoom'],picture['requestedFit']),(2,'cover'))
        self.assertEqual(picture['requestedVisibleFraction'],.75)
        self.assertTrue(picture['protected'])
        self.assertEqual((picture['zoom'],picture['fit']),(1.5,'contain'))
        self.assertEqual(picture['visibleFraction'],1)
        self.assertEqual(picture['foreground'],[1080,1440])
        old=autocut.history(self.folder)
        self.assertEqual(len(old),1)
        self.assertGreater(len(old[0][1]),10)
        with patch('engine.ff',side_effect=AssertionError('should use visual cache')):
            self.assertEqual(old,autocut.history(self.folder))


    def test_retry_replaces_a_duplicate_without_delivering_it(self):
        seen=[]
        def checks(sources,shots,past,review='',fps=None):
            if fps:
                seen.append(sources[0]['anchor'])
            return dict(videos=2,problems=['重复取材'] if len(seen)==1 and fps else [],warnings=[])
        with patch('autocut.assessment',side_effect=checks):
            batch=self.submit(True)
        self.assertEqual(batch['rendered'],4)
        self.assertEqual(batch['accepted'],3)
        self.assertIn('重复取材',batch['attempts'][0])
        self.assertNotEqual(seen[0],seen[1])
        self.assertEqual(len(self.client.get('/history').json()),3)

    def test_historical_review_is_compared_but_not_overwritten(self):
        path=self.folder/f'成片-20261217-123456-{self.id}.mp4'
        path.write_bytes(b'mock')
        path.with_suffix('.sources.json').write_text(json.dumps([dict(fingerprint='000000000000001f')]))
        self.client.post('/history/'+self.id+'/review',json=dict(state='驳回',reason='重复',revision=0))
        past=autocut.history(self.folder)
        self.assertTrue(past[0][1][0]['previouslyRejected'])
        self.assertNotIn('previouslyRejected',path.with_suffix('.sources.json').read_text())

    def test_recipe_requires_evidence_and_preserves_cue_order(self):
        self.assertEqual(autocut.cooking_sequence([], '炒鸡蛋'),[])
        self.assertEqual(autocut.detail_story([], '炒蛋'),[])
        self.assertEqual(autocut.cooking_sequence([{}], '不加蛋'),[])

