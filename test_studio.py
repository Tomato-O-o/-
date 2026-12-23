import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from typing import get_args

from fastapi.testclient import TestClient
from PIL import Image

import app
import fixture_media
import artwork
import library
import planner
from engine import DEMO, ROOT, ff, render


class Studio(unittest.TestCase):
    def test_feed_uses_table_as_evidence_not_footage(self):
        import guanghe
        keep = {0:['品名','春笋','配料','营养成分表'],1:['口感脆嫩','筷子'],
                2:['人工挑选','春笋'],3:['热炒','鸡蛋'],4:['凉拌','小菜'],5:['煲汤','汤菜']}
        boxes=[(.1,.1,.9,.32),(.2,.92,.6,.96)]
        usable,windows=guanghe.inventory(keep,{i:(.5,boxes) for i in keep})
        self.assertNotIn(0,usable)
        self.assertTrue(all(.32<w.top<w.bottom<.83 for w in windows.values()))
        self.assertEqual(guanghe.product_name(keep),'春笋')
        brief=planner.Request(prompt='推荐的视频',seconds=18,visual=True,names=['a.jpg']*6,placement='feed')
        rows=guanghe.recipe(brief,keep,usable)
        self.assertEqual([r[0] for r in rows],[1,2,3,4,5])
        self.assertFalse(guanghe.recipe(brief.model_copy(update={'prompt':'只拍凉拌'}),keep,usable))
        cuts=[dict(visual='成品',purpose='食材',narration='购买前先确认商品',
                   seconds=2,motion='hold',transition='cut') for _ in rows]
        data={'choices':[{'message':{'content':json.dumps({'prompt':'安排五镜','scenes':cuts})}}]}
        with patch('director.api',return_value=data) as send:
            result=app.director.compose(brief,poster_copy=keep,outline=[r[3] for r in rows])
            self.assertNotIn('春笋',str(send.call_args))
            self.assertNotIn('营养成分表',send.call_args.args[1]['messages'][1]['content'])
        guanghe.bind_recipe(result,rows,windows)
        shots=result['edit'].shots
        self.assertIn('春笋',shots[1].text)
        self.assertTrue(all(s.framing and not s.poster and s.motion!='hold' for s in shots))
        self.assertTrue(all(s.source!=0 and '确认商品' not in s.text for s in shots))
        self.assertEqual(result['edit'].seconds,11)

    def test_feed_crop_is_rendered_and_validated(self):
        import numpy as np
        for top,bottom in [(.8,.6),(-.1,.9),(.1,1.4),(.4,.42),(float('nan'),.9)]:
            with self.assertRaises(ValueError):
                planner.Framing(top=top,bottom=bottom)
        path=self.tmp/'poster.png'
        poster=Image.new('RGB',(320,640),'red')
        poster.paste('green',(0,160,320,480))
        poster.save(path)
        shot=planner.Shot(source=0,text='',framing=planner.Framing(top=.26,bottom=.74),motion='pull')
        edit=planner.Edit(seconds=5,voice=False,music=False,fit='cover',placement='feed',shots=[shot])
        out=self.tmp/'crop.mp4'
        with patch.dict('engine.SIZES',{'9:16':(144,256)}):
            render(edit,[path],self.tmp,out,lambda *args:None)
        video=ff('-i',out,'-vf','fps=2,scale=32:64','-pix_fmt','rgb24','-f','rawvideo','pipe:1')
        rgb=np.frombuffer(video,dtype='uint8').reshape(-1,3)
        self.assertLess(rgb[:,0].max(),15)
        self.assertGreater(rgb[:,1].min(),100)

    def test_guanghe_captions_and_export(self):
        import numpy as np
        source = self.tmp/'product.png'
        Image.new('RGB',(360,640),'#423521').save(source)
        edit = planner.Edit(seconds=6,placement='feed',fit='cover',shots=[
            planner.Shot(source=0,text='早餐喝什么？',motion='push'),
            planner.Shot(source=0,text='一杯黑豆浆',motion='pull',transition='dissolve'),
            planner.Shot(source=0,text='绿芯黑豆')])
        out = self.tmp/'feed.mp4'
        with patch.dict('engine.SIZES',{'9:16':(360,640)}):
            report = render(edit,[source],self.tmp,out,lambda *args:None)
        self.assertTrue(report['voiced'])
        self.assertEqual(len(report['cuts']),4)
        self.assertIn('Audio: aac', ff('-i',out,'-f','null','-',probe=True))
        for i,ink in enumerate([(255,227,49),(255,252,244),(255,227,49)]):
            with Image.open(self.tmp/f'clip{i}.png') as image:
                pixels = np.array(image)
            ys,xs = np.where(np.all(pixels[:,:,:3]==ink,axis=2))
            self.assertTrue(len(xs))
            self.assertGreater(xs.min(),0)
            self.assertLess(xs.max(),359)
            if i==0:
                self.assertGreater(ys.min(),320)
            else:
                self.assertLess(ys.max(),320)

    def test_guanghe_default(self):
        request = planner.Request(names=['包装图.png','豆芯.png','整罐.png'], placement='feed',
                                  prompt='推荐绿芯黑豆', seconds=18, visual=True)
        cuts = [dict(visual=q,purpose='早餐',narration=q,seconds=3,motion='push',
                     transition=t,overlap=14,effect='mono')
                for q,t in [('早餐豆浆','pixelize'),('绿芯','dissolve'),('整罐','dissolve')]]
        data = {'choices':[{'message':{'content':json.dumps({'prompt':'绿芯黑豆','scenes':cuts})}}]}
        with patch('director.api',return_value=data) as send:
            edit = app.director.compose(request,poster_copy={0:['私密商品信息']})['edit']
            send.assert_called_once()
            system,task = send.call_args.args[1]['messages']
            for board in ['热度榜','引流榜','成交榜']:
                self.assertIn(board,system['content'])
            self.assertNotIn('私密商品信息',task['content'])
            self.assertNotIn('包装图.png',task['content'])
            self.assertEqual(json.loads(task['content'])['目标'],request.prompt)
            self.assertEqual(edit.seconds,9)
            self.assertEqual([s.transition for s in edit.shots],['cut','dissolve','cut'])
            self.assertEqual(edit.shots[1].overlap,6)
            self.assertTrue(all(s.effect=='clean' for s in edit.shots))
            self.assertTrue(all(not s.scene_prompt for s in edit.shots))
            request.prompt='18秒，推荐绿芯黑豆'
            self.assertEqual(app.director.compose(request)['edit'].seconds,18)

    def test_poster_formats_and_cast(self):
        import campaign
        paths = [self.tmp/'one.jpg',self.tmp/'two.jpg',self.tmp/'model.mp4']
        words = ['黑皮绿芯','颗粒饱满']
        with patch('campaign.recognize',side_effect=[(1,words),(.75,words)]):
            keep = campaign.info(paths,'3:4')
        self.assertEqual(set(keep),{1,2})
        brief = planner.Request(names=[p.name for p in paths],placement='feed',talent=2,
                                prompt='推荐早餐',seconds=15)
        campaign.cast(brief,paths,keep)
        with self.assertRaises(ValueError):
            campaign.cast(brief.model_copy(update={'talent':0}),paths,keep)
        cuts = [dict(visual=q,purpose='早餐场景',narration='做早餐',seconds=t,
                     motion='hold',transition='cut') for q,t in [('模特准备早餐',4),('黑豆',11)]]
        data = {'choices':[{'message':{'content':json.dumps({'prompt':'早餐','scenes':cuts})}}]}
        with patch('director.api',return_value=data) as send:
            draft = app.director.compose(brief,poster_copy=keep)
            self.assertNotIn('颗粒饱满',str(send.call_args))
            self.assertNotIn('model.mp4',str(send.call_args))
        from matching import Candidate
        frame = Candidate(1,0,None,0,None)
        result = campaign.assign(draft,brief,keep,[frame],[('无人','整体')],paths,self.tmp)
        model,product = result['edit'].shots
        self.assertTrue(model.model_clip)
        self.assertEqual(model.source,2)
        self.assertTrue(product.poster)
        self.assertEqual(product.source,1)
        self.assertEqual(result['edit'].placement,'feed')

    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(dir=ROOT)))
        self.enterContext(patch.object(library,'BASE',self.tmp))
        self.enterContext(patch.object(artwork,'FOLDER',self.tmp))
        self.client = self.enterContext(TestClient(app.app,base_url=app.URL))
        self.headers = {'X-Local-Edit':'1'}
        self.photo = fixture_media.photo()

    def test_shelf(self):
        video = fixture_media.video()
        import numpy as np
        self.enterContext(patch('clip_evidence.collect'))
        self.enterContext(patch('shot_index.build'))
        meta = dict(category='杯具',visual='杯具',group='日用百货',seconds=3,times=[.3,1,1.9,2.6])
        self.enterContext(patch('autoindex.analyze',return_value=(meta,np.eye(4,512,dtype=np.float32))))
        self.enterContext(patch('matching.similarities',side_effect=lambda terms, frames, **kw:
                          (np.eye(len(terms),512),None,None) if kw.get('features') else np.ones((len(terms),len(frames)))))
        client = self.client
        media = [('media',('cups.mp4',video)),('media',('duplicate.mp4',video)),
                 ('media',('broken.mp4',b'bad'))]
        self.assertEqual(client.post('/library',files=media).status_code,403)
        result = client.post('/library',headers=self.headers,files=media).json()
        self.assertEqual(len(result['added']),2)
        self.assertEqual(len(result['errors']),1)
        item, = client.get('/library').json()
        key = item['id']
        change = {'tags':'MORI 三色','revision':1,'archived':False}
        url = '/library/'+key
        self.assertEqual(client.post(url,headers=self.headers,json=change).status_code,200)
        self.assertEqual(client.post(url,headers=self.headers,json=change).status_code,409)
        selected = client.post('/library/select',headers=self.headers,
                               json={'group':'MORI','goal':'三只水杯'}).json()
        self.assertEqual(selected[0]['id'],key)
        self.assertEqual(client.get(url+'/media').content,video)
        edit = planner.Request(prompt='按导入顺序',names=['cups.mp4'])
        form = {'brief':edit.model_dump_json(),'slots':json.dumps([key])}
        self.assertEqual(client.post('/match',headers=self.headers,data=form).status_code,200)
        change.update(revision=2,archived=True)
        self.assertEqual(client.post(url,headers=self.headers,json=change).status_code,200)
        self.assertEqual(client.get(url+'/media').status_code,404)
        self.assertEqual(client.post('/match',headers=self.headers,data=form).status_code,422)
        change.update(revision=3,archived=False)
        self.assertEqual(client.post(url,headers=self.headers,json=change).status_code,200)
        self.assertEqual(client.get(url+'/media').content,video)
        with self.assertRaises(ValueError):
            library.source('../escape')

    def test_image_permissions_and_reuse(self):
        key = 'd'*32
        spec = artwork.SceneRequest(mode='product',prompt='早晨',ratio='9:16')
        data = {'spec':spec.model_dump_json()}
        files = {'reference':('ref.png',self.photo)}
        url = '/art/'+key
        with patch('artwork.director.api') as send:
            self.assertEqual(self.client.post(url,headers=self.headers,data=data,
                                             files=files).status_code,422)
            send.assert_not_called()
            spec.allow_reference = True
            data['spec'] = spec.model_dump_json()
            send.return_value = {'data':[{'b64_json':base64.b64encode(self.photo).decode()}]}
            with patch.object(app.pool,'submit',side_effect=lambda fn,*args:fn(*args)):
                self.client.post(url,headers=self.headers,data=data,files=files)
                again = self.client.post(url,headers=self.headers,data=data,files=files)
            self.assertEqual(again.json()['state'],'ready')
            self.assertEqual(send.call_count,1)
            self.assertEqual(self.client.get(url+'/image').status_code,200)
            self.assertEqual(self.client.get('/art').json(),[key])
        with self.assertRaises(ValueError):
            artwork.download('https://example.org/file.png')
        with self.assertRaises(ValueError):
            artwork.download('http://127.0.0.1/')

    def test_text_scene_and_failure(self):
        spec = artwork.SceneRequest(mode='atmosphere',prompt='阳光',ratio='9:16')
        key = 'e'*32
        with patch('artwork.director.api',side_effect=ValueError('连接中断或超时')) as api:
            self.assertIsNone(artwork.reserve(key))
            self.assertEqual(artwork.reserve(key)['state'],'running')
            artwork.run(key,spec,None)
            self.assertEqual(api.call_args.args[0],'images/generations')
            self.assertIsNone(api.call_args.kwargs['reference'])
            self.assertEqual(artwork.reserve(key)['state'],'failed')
            self.assertEqual(api.call_count,1)
        with self.assertRaises(ValueError):
            artwork.create(spec,self.photo)
        with self.assertRaises(ValueError):
            planner.Request(prompt='test',names=DEMO,additions=4)

    def test_all_transitions_and_effects(self):
        key = 'a'*32
        red = self.tmp/'red.png'
        Image.new('RGB',(192,192),'red').save(red)
        Image.new('RGB',(192,192),'blue').save(artwork.path(key))
        effects = get_args(planner.Effect)
        shots = [planner.Shot(source=0,text='',transition=mode,overlap=3+i,
                              effect=effects[i%len(effects)],generated=key if i%2 else None)
                 for i,mode in enumerate(get_args(planner.Transition))]
        edit = planner.Edit(shots=shots,seconds=len(shots),music=False,voice=False,ratio='1:1')
        dest = self.tmp/'all.mp4'
        with patch.dict('engine.SIZES',{'1:1':(192,192)}):
            render(edit,[red],self.tmp,dest,lambda *args:None)
        raw = ff('-i',dest,'-vf','scale=16:16','-f','rawvideo','-pix_fmt','rgb24','pipe:1')
        stride = 16*16*3
        self.assertEqual(len(raw),len(shots)*24*stride)
        for i,shot in enumerate(shots):
            if shot.effect!='mono':
                center = (24*i+20)*stride+3*136
                r,_,b = raw[center:center+3]
                self.assertTrue(b>r if shot.generated else r>b,shot.transition)

if __name__=='__main__':
    unittest.main()
