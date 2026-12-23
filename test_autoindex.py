import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import fixture_media
import autoindex
import library
from engine import ROOT, np


class WorkerShutdownTests(unittest.TestCase):
    def test_shutdown_finishes_active_and_leaves_only_unbuilt_sources_for_restart(self):
        worker = autoindex.Worker()
        worker.resume_pending = True
        first = Path('first-test-source')
        next_item = Path('second-test-source')
        start, release = threading.Event(), threading.Event()
        done = []
        def build(folder):
            if folder == first:
                start.set()
                self.assertTrue(release.wait(5))
            done.append(folder)
            with autoindex.LOCK:
                autoindex.ACTIVE.pop(folder, None)
        with patch.object(autoindex, 'build', side_effect=build), patch.object(
                autoindex, 'cached', side_effect=lambda folder: (None, True if folder in done else None)):
            self.assertTrue(worker.enqueue(first))
            self.assertTrue(start.wait(5))
            self.assertTrue(worker.enqueue(next_item))
            finish = threading.Timer(0.15, release.set)
            finish.start()
            worker.close()
            finish.join()
            self.assertEqual(done, [first])
            self.assertNotIn(next_item, autoindex.ACTIVE)
            resumed = autoindex.Worker()
            self.assertFalse(resumed.enqueue(first))
            self.assertTrue(resumed.enqueue(next_item))
            resumed.executor.shutdown(wait=True)
            self.assertEqual(done, [first, next_item])


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        if not getattr(getattr(type(self),self._testMethodName),'requires_models',False):
            self.enterContext(patch('clip_evidence.collect'))
            self.enterContext(patch('shot_index.build'))
        self.base=self.root/'library'
        self.base.mkdir()
        self.enterContext(patch.object(library,'BASE',self.base))
        self.enterContext(patch.object(app,'OUT',self.root))
        self.video=fixture_media.video()
        self.photo=fixture_media.photo()
        self.headers={'X-Local-Edit':'1'}

    def test_pause_import_restart_and_control_scope(self):
        with patch('material_match.on_intake') as match, self.client() as client:
            self.assertEqual(client.post('/library/index/pause').status_code,403)
            self.assertEqual(client.post('/library/index/bad',headers=self.headers).status_code,422)
            self.assertTrue(client.post('/library/index/pause',headers=self.headers).json()['paused'])
            result=self.upload(client,('a.mp4',self.video),('b.mp4',self.video))
            key=result['added'][0]['id']
            self.assertEqual(result['duplicates'],['b.mp4'])
            self.assertEqual(client.get('/library/index/status').json()['pending'],1)
            self.assertEqual(library.source(key).read_bytes(),self.video)
            match.assert_not_called()
        self.assertNotIn(self.base/key,autoindex.ACTIVE)
        with patch('autoindex.analyze',return_value=({},np.eye(4,512))) as model, self.client() as client:
            self.assertTrue(client.get('/library/index/status').json()['paused'])
            model.assert_not_called()
            self.assertFalse(client.post('/library/index/resume',headers=self.headers).json()['paused'])
        model.assert_called_once()
        self.assertEqual(library.entry(key)['indexState'],'ready')

    def test_pressure_does_not_consume_queue_or_change_media(self):
        worker=autoindex.Worker(background=True, busy=lambda: True)
        worker.next_start=0
        self.assertIn('前台', worker.hold(self.base))
        worker.busy=lambda: False
        with patch('index_runner.pressure',return_value='等待内存'), patch('index_runner.run') as run:
            self.assertEqual(worker.hold(self.base),'等待内存')
            self.assertTrue(worker.enqueue(self.base))
            worker.close()
            run.assert_not_called()
        self.assertNotIn(self.base,autoindex.ACTIVE)
        with self.client() as client, patch('app.shutil.disk_usage') as usage:
            usage.return_value.free=0
            result=self.upload(client,('a.mp4',self.video))
            self.assertIn('空间不足',result['errors'][0])
            self.assertFalse(result['added'])

    def test_interrupted_after_basic_index_requeues_once(self):
        folder=self.base/'work'
        folder.mkdir()
        np.savez(folder/autoindex.VERSION,metadata='{}',features=np.eye(4,512))
        marker=folder/'.index-incomplete'
        marker.touch()
        worker=autoindex.Worker(background=True)
        worker.next_start=0
        with patch('index_runner.pressure',return_value=''), patch('index_runner.run',return_value=True) as run:
            self.assertTrue(worker.enqueue(folder))
            worker.executor.shutdown(wait=True)
        run.assert_called_once()
        self.assertFalse(marker.exists())
        self.assertEqual(autoindex.status(folder)['indexState'],'ready')
        self.assertFalse(worker.enqueue(folder))

    def test_background_timeout_pauses_and_records_failure(self):
        import subprocess
        worker=autoindex.Worker(background=True)
        worker.next_start=0
        with patch('index_runner.pressure',return_value=''), patch('index_runner.run',
                side_effect=subprocess.TimeoutExpired('worker',600)):
            worker.enqueue(self.base)
            worker.executor.shutdown(wait=True)
        self.assertTrue(worker.control()['paused'])
        self.assertEqual(autoindex.status(self.base)['indexState'],'failed')
        self.assertNotIn(self.base,autoindex.ACTIVE)

    def test_import_authorization_is_scoped_to_active_videos_in_this_library(self):
        row = dict(id='f'*64, video=True, archived=False, tags='')
        self.assertFalse(library.licensed(row))
        (self.base/'import-authorization.json').write_text('{"importedVideos":true}', encoding='utf8')
        self.assertEqual(library.usage(row), '导入授权')
        for change in (dict(archived=True), dict(tags='禁用'), dict(tags='撤销授权'),
                       dict(video=False), dict(id='')):
            self.assertFalse(library.licensed({**row, **change}))

    def client(self):
        return TestClient(app.app,base_url=app.URL)

    def upload(self,client,*files):
        result=client.post('/library',headers=self.headers,files=[('media',file) for file in files])
        self.assertEqual(result.status_code,200)
        return result.json()

    def test_backfill_duplicate_renamed_and_concurrent_manual_edit(self):
        started=threading.Event()
        finish=threading.Event()
        def analyze(folder,info):
            started.set()
            if not finish.wait(6):
                raise TimeoutError
            return dict(category='杯具',visual='杯具',group='日用百货'),np.eye(4,512,dtype=np.float32)
        with patch('autoindex.analyze',side_effect=analyze) as model,self.client() as client:
            try:
                result=self.upload(client,('shot.mp4',self.video),('again.mp4',self.video),
                                   ('bad.xyz',b'bad'),('empty.mp4',b''),('bad.mp4',b'bad'))
                self.assertEqual(result['duplicates'],['again.mp4'])
                self.assertEqual(len(result['errors']),3)
                self.assertTrue(started.wait(2))
                row,=client.get('/library/uploads').json()
                key=row['id']
                self.assertEqual(row['indexState'],'processing')
                url='/library/'+key
                self.assertEqual(client.post(url+'/retry',headers=self.headers).status_code,200)
                change=dict(tags='自己添加',revision=1,archived=False)
                self.assertEqual(client.post(url,json=change,headers=self.headers).status_code,200)
                self.assertEqual(client.post(url,json=change,headers=self.headers).status_code,409)
            finally:
                finish.set()
        model.assert_called_once()
        with patch('autoindex.analyze') as again,self.client() as client:
            row,=client.get('/library').json()
            self.assertEqual((row['indexState'],row['category'],row['tags'],row['revision']),('ready','杯具','自己添加',2))
            again.assert_not_called()
            self.assertEqual(client.get(url+'/media').content,self.video)
            self.assertEqual(client.post(url+'/retry').status_code,403)
            self.assertEqual(client.post(url+'/retry',headers={'Origin':'https://example.org',**self.headers}).status_code,403)
            self.assertEqual(client.post('/library/'+'f'*64+'/retry',headers=self.headers).status_code,404)

    def test_retry_after_model_failure_without_upload_and_no_rights_inference(self):
        def infer(terms, frames, *, features=False):
            self.assertTrue(features)
            return np.eye(len(terms),512,dtype=np.float32),None,None

        with patch('matching.similarities',side_effect=infer):
            self.retry_check(synthetic=True)

    @unittest.skipUnless((ROOT/'demo'/'01-外观.mp4').is_file() and (ROOT/'models/model.onnx').is_file(),
                         '本机集成 · 真实演示片与视觉模型')
    def test_live_retry_and_recognition(self):
        self.video=(ROOT/'demo'/'01-外观.mp4').read_bytes()
        self.retry_check(synthetic=False)

    test_live_retry_and_recognition.requires_models=True

    def retry_check(self, synthetic):
        with patch('autoindex.analyze',side_effect=ValueError('private error')):
            with self.client() as client:
                result=self.upload(client,('同款:abc 已授权.mp4',self.video))
                key=result['added'][0]['id']
        self.assertEqual(library.entry(key)['indexState'],'failed')
        self.assertEqual(library.source(key).read_bytes(),self.video)
        if synthetic:
            meta=dict(category='杯具',visual='杯具',group='日用百货',seconds=3,times=[.3,1,1.9,2.6])
            self.enterContext(patch('autoindex.analyze',return_value=(meta,np.eye(4,512,dtype=np.float32))))
        with self.client() as client:
            pass
        row=library.entry(key)
        self.assertEqual(row['indexState'],'ready')
        self.assertEqual(row['category'],'杯具')
        self.assertFalse(library.licensed(row))
        self.assertFalse(library.product_group(row))
        self.assertFalse(library.common_ranges(row))
        self.assertTrue(row['seconds']>0 and len(row['times'])==4)
        index,vectors=library.video_pool()
        self.assertEqual(index[key]['offset'],0)
        self.assertEqual(vectors.shape,(1,4,512))
        with patch('matching.similarities',wraps=__import__('matching').similarities) as inference:
            rows=library.select(library.Search(goal='推荐随行杯',strict_sources=True,preview_fallback=True))
            self.assertEqual(rows[0]['id'],key)
            self.assertTrue(rows[0]['previewOnly'])
            self.assertEqual(inference.call_count,1)
        with self.assertRaises(ValueError):
            library.select(library.Search(goal='推荐随行杯',strict_sources=True))
        library.update(key,library.Update(tags='禁用',revision=1,archived=True))
        self.assertEqual(library.video_pool(),({},None))
        with self.client() as client:
            result=self.upload(client,('renamed.mp4',self.video))
            self.assertFalse(result['added'])
            self.assertEqual(len(result['errors']),1)
            self.assertEqual(client.get('/library/'+key+'/related').status_code,404)

    def test_selected_used_and_similar_are_separate(self):
        def infer(folder,info):
            return dict(category='杯具',visual='杯具',group='日用百货'),np.eye(4,512,dtype=np.float32)
        with patch('autoindex.analyze',side_effect=infer),self.client() as client:
            other=fixture_media.video(1)
            a,b=self.upload(client,('same.mp4',self.video),('same.mp4',other))['added']
        self.assertNotEqual(a['id'],b['id'])
        movie=self.root/('成片-20261217-120000-'+'1'*32+'.mp4')
        data={'originals':[dict(slot=i,assetId=r['id']) for i,r in enumerate([a,b])]}
        movie.with_suffix('.workflow.json').write_text(json.dumps(data),'utf8')
        shots=[dict(assetId=a['id'],start=i,end=i+1) for i in range(2)]
        movie.with_suffix('.sources.json').write_text(json.dumps(shots),'utf8')
        self.assertFalse(app.media_references())
        movie.write_bytes(b'video')
        with self.client() as client:
            refs=client.get('/library/references').json()
            self.assertEqual(refs[a['id']][0]['shots'],2)
            self.assertEqual(refs[a['id']][0]['seconds'],2)
            self.assertEqual(refs[b['id']][0]['shots'],0)
            url='/library/'+a['id']+'/related'
            self.assertEqual([r['id'] for r in client.get(url).json()],[b['id']])
            library.update(b['id'],library.Update(tags='不补镜',revision=1,archived=False))
            self.assertFalse(client.get(url).json())
            self.assertEqual(len(client.get('/library').json()),2)


    def test_video_only_and_historical_image(self):
        meta=dict(category='杯具',visual='杯具',group='日用百货',seconds=3,times=[.3,1,1.9,2.6])
        self.enterContext(patch('autoindex.analyze',return_value=(meta,np.eye(4,512,dtype=np.float32))))
        key='e'*64
        folder=self.base/key
        folder.mkdir()
        (folder/'media.jpg').write_bytes(self.photo)
        old=dict(id=key,video=False,name='原图.jpg',tags='',archived=False,extension='.jpg',revision=1)
        (folder/'info.json').write_text(json.dumps(old),'utf8')
        with self.client() as client:
            result=self.upload(client,('原图.jpg',self.photo),('爆米花.mp4',self.video))
            self.assertEqual(len(result['added']),1)
            self.assertIn('仅支持',result['errors'][0])
            self.assertEqual(client.get('/library/'+key+'/media').content,self.photo)
        with self.client() as client:
            for url in ('/library','/library/uploads'):
                row,=client.get(url).json()
                self.assertTrue(row['video'])
                self.assertIn('爆米花',row['productTags'])
                self.assertFalse(row['tags'])
            self.assertFalse((folder/autoindex.VERSION).exists())

    def test_transient_error_only_retries_once(self):
        result=(dict(category='杯具',group='日用百货'),np.eye(4,512,dtype=np.float32))
        with patch('autoindex.analyze',side_effect=[OSError('busy'),result]) as model:
            with self.client() as client:
                key=self.upload(client,('clip.mp4',self.video))['added'][0]['id']
        self.assertEqual(model.call_count,2)
        self.assertEqual(library.entry(key)['indexState'],'ready')

