import unittest
from unittest.mock import patch
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient

import app
import fixture_media
from engine import DEMO, DEMO_PROMPT, ff, render, ROOT, inspect, select_start
from planner import Edit, Request, Shot, parse, boundaries, align_voice, FPS, VOICE_MARGIN, MAX_TEMPO


def brief(prompt, names=DEMO):
    return parse(Request(prompt=prompt,names=names))['edit']


class Checks(unittest.TestCase):
    def test_voice_borrows_time_before_extending(self):
        edit = Edit(seconds=8, timing='beat', shots=[
            Shot(source=0, text='开头', duration=1),
            Shot(source=0, text='', duration=4),
            Shot(source=0, text='收尾', duration=3)])
        self.assertEqual(align_voice(edit, [0,0,0]), boundaries(edit))
        cuts = align_voice(edit, [3.1,0,2.0])
        self.assertEqual(cuts[1], 84)
        self.assertEqual(cuts[-1], 8*FPS)
        self.assertTrue(all(cut % 12 == 0 for cut in cuts))
        self.assertEqual(edit.shots[0].duration, 1)

    def test_voice_limits_and_template(self):
        edit = Edit(seconds=22, timing='showcase', shots=[Shot(source=0,text='') for _ in range(6)])
        self.assertEqual(align_voice(edit, [0]*6), boundaries(edit))
        self.assertEqual(align_voice(edit, [0]*6, 23), boundaries(edit))
        self.assertEqual(align_voice(edit, [0]*6, 74)[-1], 62*FPS)
        lengths = [8,4,3,5,0,8]
        times = align_voice(edit, lengths)
        self.assertGreater(times[-1], 22*FPS)
        for a,b,d in zip(times, times[1:], lengths):
            self.assertGreaterEqual(b-a, FPS)
            self.assertGreaterEqual((b-a)/FPS - VOICE_MARGIN, d/MAX_TEMPO)
        self.assertEqual(edit.seconds, 22)

    def test_more_lines_than_seconds(self):
        plan = brief('5秒，“一”“二”“三”“四”“五”“六”')
        self.assertEqual(len(plan.shots),6)
        self.assertEqual(boundaries(plan)[-1],6*FPS)
        plan.seconds = 5
        self.assertEqual(align_voice(plan,[0]*6),list(range(0,7*FPS,FPS)))

    def test_continuous_voice_and_empty_captions(self):
        import numpy as np
        import wave
        from PIL import Image
        with TemporaryDirectory(dir=ROOT) as work, patch.dict('engine.SIZES',{'1:1':(256,256)}):
            tmp = Path(work)
            image = tmp/'image.png'
            Image.new('RGB',(256,256),'white').save(image)
            edit = Edit(seconds=5,ratio='1:1',music=False,shots=[Shot(source=0,text='')])
            with patch('engine.ROOT',tmp), patch('engine.speak') as speak:
                empty = render(edit,[image],tmp,tmp/'silent.mp4',lambda *args:None)
                self.assertFalse(empty['voiced'])
                self.assertEqual(empty['seconds'],5)
                (tmp/'audio').mkdir()
                edit.narration = 'voice-' + 'a'*32 + '.wav'
                with wave.open(str(tmp/'audio'/edit.narration),'wb') as audio:
                    audio.setparams((1,2,16000,0,'NONE',''))
                    # Only the final half-second has sound, so a truncated track fails.
                    signal = np.zeros(8*16000,dtype='<i2')
                    signal[-8000:] = 8000*np.sin(2*np.pi*440*np.arange(8000)/16000)
                    audio.writeframes(signal.tobytes())
                out = tmp/'narrated.mp4'
                timing = render(edit,[image],tmp,out,lambda *args:None)
                speak.assert_not_called()
                self.assertEqual(timing['seconds'],7)
                self.assertTrue(timing['voiced'])
                tail = ff('-ss','6.5','-i',out,'-map','0:a','-f','s16le','pipe:1')
                self.assertGreater(np.max(np.abs(np.frombuffer(tail,dtype='<i2'))),1000)

    def test_export_long_voice(self):
        import numpy as np
        from PIL import Image
        with TemporaryDirectory(dir=ROOT) as work, patch.dict('engine.SIZES',{'1:1':(512,512)}):
            tmp = Path(work)
            image = tmp/'image.png'
            Image.new('RGB',(512,512),'green').save(image)
            edit = Edit(seconds=5,ratio='1:1',music=False,shots=[
                Shot(source=0,text='今天早上我用黑豆打了一杯热豆浆，配两片吐司就是早餐。',duration=1),
                Shot(source=0,text='一起吃早餐吧。',duration=4,transition='dissolve')])
            original = edit.model_dump_json()
            out = tmp/'long.mp4'
            timing = render(edit,[image],tmp,out,lambda *args:None)
            self.assertEqual(edit.model_dump_json(),original)
            self.assertGreater(timing['seconds'],5)
            self.assertTrue(timing['voiced'])
            samples = np.frombuffer(ff('-i',out,'-map','0:a','-ac','1','-ar','16000',
                                       '-f','s16le','pipe:1'),dtype='<i2')
            cut = round(timing['cuts'][1]*16000)
            self.assertGreater(np.max(np.abs(samples[4*16000:cut])),100)
            self.assertGreater(np.max(np.abs(samples[cut+1600:])),100)
            self.assertGreaterEqual(len(samples),timing['seconds']*16000-1024)

    def test_compose(self):
        goal = '推荐随行杯，10秒横屏，不要旁白'
        brief_data = Request(prompt=goal,names=['不可外发文件名.mp4'])
        scenes = [dict(visual='杯身特写',purpose='展示轮廓',narration='看杯身',
                       seconds=3,motion='push',transition='cut'),
                  dict(visual='全景',purpose='展示整体',narration='出门带上它',
                       seconds=7,motion='pull',transition='dissolve')]
        answer = json.dumps(dict(prompt='突出杯身，再交代整体',scenes=scenes))
        with patch('director.api',return_value={'choices':[{'message':{'content':answer}}]}) as send:
            result = app.director.compose(brief_data)
            self.assertEqual(send.call_count,1)
            self.assertNotIn('不可外发',str(send.call_args))
        edit = result['edit']
        self.assertEqual(result['polished'],'突出杯身，再交代整体')
        self.assertFalse(edit.voice)
        self.assertEqual(edit.ratio,'16:9')
        self.assertEqual(boundaries(edit),[0,72,240])
        edit.seconds = 6
        self.assertEqual(boundaries(edit),[0,48,144])
        edit.timing = 'beat'
        self.assertEqual(boundaries(edit),[0,48,144])
        with patch('director.api',return_value={}) as send:
            with self.assertRaisesRegex(ValueError,'不完整'):
                app.director.compose(brief_data)
            self.assertEqual(send.call_count,1)
        with patch('director.api') as send:
            for bad in ('   ','0秒','61秒','21个镜头'):
                with self.assertRaises(ValueError):
                    app.director.compose(Request(prompt=bad,names=DEMO))
            send.assert_not_called()

    def test_compose_failure(self):
        brief_data = Request(prompt='给通勤族推荐杯子',names=DEMO)
        with TestClient(app.app,base_url=app.URL) as client:
            data = {'brief':brief_data.model_dump_json(),'demo':'yes'}
            self.assertEqual(client.post('/compose',data=data).status_code,403)
            with patch('director.api',side_effect=ValueError('连接中断或超时')) as send:
                response = client.post('/compose',data=data,headers={'X-Local-Edit':'1'})
                self.assertEqual(response.status_code,422)
                self.assertEqual(send.call_count,1)
                self.assertIn('超时',response.json()['detail'])

    def test_motion_and_blend(self):
        from PIL import Image,ImageDraw
        with TemporaryDirectory(dir=ROOT) as work, patch.dict('engine.SIZES',{'1:1':(256,256)}):
            tmp = Path(work)
            red,blue = tmp/'red.png',tmp/'blue.png'
            picture = Image.new('RGB',(256,256),'red')
            ImageDraw.Draw(picture).rectangle((32,32,224,224),outline='white',width=5)
            picture.save(red)
            Image.new('RGB',(256,256),'blue').save(blue)
            edit = Edit(voice=False,music=False,seconds=5,ratio='1:1',shots=[
                Shot(source=0,text='',motion='push',duration=2),
                Shot(source=1,text='',transition='dissolve',duration=3)])
            out = tmp/'result.mp4'
            render(edit,[red,blue],tmp,out,lambda *args:None)
            raw = ff('-i',out,'-f','rawvideo','-pix_fmt','rgb24','pipe:1')
            stride = 256*256*3
            self.assertEqual(len(raw),120*stride)
            self.assertNotEqual(raw[:stride],raw[45*stride:46*stride])
            center = 51*stride+3*(256*128+128)
            self.assertGreater(raw[center],60)
            self.assertGreater(raw[center+2],60)

    def test_visual_order_and_opt_out(self):
        plan = parse(Request(prompt='9秒，先三色合照，再杯盖特写，最后杯身。',names=['01.mp4'],
                             visual=True))
        self.assertEqual([s.query for s in plan['edit'].shots],['三色合照','杯盖特写','杯身'])
        normal = parse(Request(prompt='按导入顺序，画面：三色、杯盖。',names=DEMO,visual=True))
        self.assertFalse(any(s.query for s in normal['edit'].shots))
        self.assertEqual([s.source for s in normal['edit'].shots],list(range(5)))

    @unittest.skipUnless((ROOT/'demo'/'随行杯样片.mp4').is_file() and (ROOT/'models/model.onnx').is_file(),
                         '本机集成 · 真实模型与已标注的镜头时间点')
    def test_local_model_and_clip_boundaries(self):
        from matching import match_frames
        plan = parse(Request(prompt='9秒，静音，画面：三只不同颜色的水杯、杯盖上的提环特写、一只橙色水杯。',
                             names=['001.mp4'],visual=True))
        with TemporaryDirectory(dir=ROOT) as folder:
            tmp = Path(folder)
            files = [ROOT/'demo'/'随行杯样片.mp4']
            edit = match_frames(plan,files,tmp)['edit']
            self.assertEqual(edit.shots[0].anchor,10.5)
            self.assertEqual(edit.shots[1].anchor,4.5)
            self.assertIn(edit.shots[2].anchor,[1.5,13.5])
            out = tmp/'edited.mp4'
            render(edit,files,tmp,out,lambda *args:None)
            def image(path,point):
                import numpy as np
                data=ff('-ss',str(point),'-i',path,'-vf','scale=96:144,format=rgb24',
                        '-frames:v','1','-f','rawvideo','pipe:1')
                self.assertEqual(len(data),96*144*3)
                return np.frombuffer(data,dtype=np.uint8).astype(float)
            references = [image(files[0],i*3+1.5) for i in range(5)]
            for i,shot in enumerate(edit.shots):
                actual = image(out,i*3+1.5)
                errors = [abs(actual-frame).mean() for frame in references]
                self.assertEqual(errors.index(min(errors)),int(shot.anchor//3))
                self.assertLess(min(errors),6)

    def test_order(self):
        plan = brief('6秒方形，2个镜头，先提手后外观，静音。“提起来”“随身带”')
        self.assertEqual([s.source for s in plan.shots],[1,0])
        self.assertEqual(plan.ratio,'1:1')
        self.assertFalse(plan.voice or plan.music)
        self.assertEqual([s.source for s in brief(DEMO_PROMPT).shots],list(range(5)))

    def test_detect(self):
        with TemporaryDirectory() as folder:
            _,duration,scenes = inspect(fixture_media.scene_changes(Path(folder)/'cuts.mp4'))
        self.assertEqual([a for a,*_ in scenes],[0,3,6,9,12])
        starts = [select_start(duration,scenes,2,i) for i in range(5)]
        self.assertEqual(len(set(starts)),5)
        self.assertTrue(all(any(a<=start and start+2<=b for a,b,*_ in scenes) for start in starts))

    def test_templates(self):
        plan = parse(Request(prompt='展示商品',names=['细节.mp4','外观.mp4'],timing='showcase'))
        self.assertEqual(boundaries(plan['edit']),[0,60,120,264,408,468,528])
        self.assertIn('占位',plan['notes'][0])
        self.assertEqual(boundaries(brief('10秒，3个镜头，配乐卡点')),[0,84,156,240])
        with self.assertRaises(ValueError):
            parse(Request(prompt='10秒',names=DEMO,timing='showcase'))

    def test_limits(self):
        for text in [' ','61秒','0秒','4秒','8.5秒','“'+'长'*37+'”']:
            with self.assertRaises(ValueError):
                brief(text)
        self.assertFalse(brief('剪一条横屏视频').voice)
        self.assertEqual(brief('剪15秒，卖点：柔软、纯色').shots[-1].text,'纯色')

    def test_access(self):
        with TestClient(app.app,base_url=app.URL) as client:
            self.assertEqual(client.post('/plan',json={}).status_code,403)
            self.assertEqual(client.get('/setup',headers={'host':'elsewhere'}).status_code,403)
            self.assertEqual(client.get('/history',headers={'origin':'https://example.org'}).status_code,403)
            self.assertEqual(client.get('/demo/app.py').status_code,404)
            self.assertEqual(client.get('/output/invalid').status_code,404)

    def test_short_clip(self):
        with TemporaryDirectory(dir=ROOT) as work:
            tmp = Path(work)
            video = tmp/'short.mp4'
            (tmp/'sample.mp4').write_bytes(fixture_media.video())
            ff('-i',tmp/'sample.mp4','-t','0.5','-c:v','libx264',video)
            out = tmp/'done.mp4'
            render(brief('剪5秒横屏，静音，裁切填充',['短片.mp4']),[video],
                   tmp,out,lambda *args: None)
            info = ff('-i',out,'-f','null','-',probe=True)
            self.assertIn('1920x1080', info)
            self.assertIn('00:00:05.00', info)
            self.assertNotIn('Audio:', info)

    def test_bad_input(self):
        with TemporaryDirectory(dir=ROOT) as work:
            tmp = Path(work)
            image = tmp/'bad.jpg'
            image.write_bytes(b'not a picture')
            out = tmp/'bad.mp4'
            with self.assertRaises(ValueError):
                render(Edit(voice=False,shots=[Shot(source=0,text='')]),[image],tmp,out,print)
            self.assertFalse(out.exists())

if __name__=='__main__':
    unittest.main()
