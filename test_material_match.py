import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import fixture_media
import autoindex
import guanghe_review as review
import guanghe_stage as stage
import library
import material_match as match


class MaterialTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(library, 'BASE', self.root))
        self.enterContext(patch.object(stage, 'DB', self.root/'shop.sqlite'))
        self.enterContext(patch.object(app, 'OUT', self.root))
        self.client = TestClient(app.app, base_url=app.URL, headers={'X-Local-Edit':'1'})
        self.addCleanup(self.client.close)
        self.code = '1046008697380'
        self.item = dict(id=self.code, name='新疆纸皮核桃')
        self.key = 'c'*64
        self.row = dict(id=self.key, video=True, name='核桃.mp4', tags='', revision=1, archived=False,
                        extension='.mp4', bytes=4, category='核桃', indexState='ready')
        self.search()

    def search(self, shop='甲', version=0, items=None, term='核桃'):
        review.save_search(review.Search(shop=shop, version=version, term=term,
                                         items=items if items is not None else [self.item]))

    def fixture(self):
        folder = library.directory(self.key)
        folder.mkdir()
        (folder/'media.mp4').write_bytes(b'1234')
        self.enterContext(patch.object(library, 'catalog', return_value=[self.row]))
        self.enterContext(patch.object(library, 'entry', return_value=self.row))

    def queue(self, shop='甲'):
        response = self.client.post('/materials/sync', json=dict(shop=shop))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['rows'][0]

    def decide(self, row, **extra):
        payload = dict(shop='甲', token=row['token'], action='人工绑定', itemId=self.code,
                       reviewer='复核员', note='原味 500g', checked=True)
        return self.client.post('/materials/'+row['id']+'/decision', json={**payload, **extra})

    def test_assistant_handoff_once_and_binding_recheck(self):
        from uuid import uuid4
        import shutil
        self.fixture()
        from test_sku_match import distinct_views
        self._sample_root = self.root
        distinct_views(self, self.row)
        self.row.update(canonical_product='纸皮核桃',canonical_source='双视觉模型',product_form='带壳')
        self.row['tags']='已授权'
        self.enterContext(patch.object(app,'jobs',{}))
        self.enterContext(patch.object(app,'analysis_lock',app.threading.Lock()))
        brief=dict(names=[self.row['name']],prompt='纸皮核桃',placement='feed',voice=False,
                   local_cut=True,strict_sources=True,fill_from_library=False)
        data=dict(slots=json.dumps([self.key]),brief=json.dumps(brief),itemId=self.code)
        def send(key, **changes):
            return self.client.post('/assist/jobs/'+key,data={**data,**changes})
        for changes in [{},dict(slots='[]'),dict(slots=json.dumps([self.key]*2)),dict(itemId='')]:
            self.assertEqual(send(uuid4().hex,**changes).status_code,422)
            self.assertFalse(app.analysis_lock.locked())
        self.assertEqual(self.decide(self.queue()).status_code,200)
        self.assertEqual(send(uuid4().hex,itemId='2000000000000').status_code,422)
        with patch.dict(self.row, canonical_source='OCR'):
            self.assertEqual(send(uuid4().hex).status_code,422)
        with patch.dict(self.row, samples=0):
            self.assertEqual(send(uuid4().hex).status_code,422)
        invalid=self.client.post('/assist/jobs',data=data,headers={'X-Workflow-Id':'invalid'})
        self.assertEqual(invalid.status_code,422)
        with patch.object(app.pool,'submit') as enqueue:
            first=self.client.post('/assist/jobs',data=data)
            self.assertEqual(first.status_code,202)
            key=first.json()['job_id']
            self.assertRegex(key,r'^[0-9a-f]{32}$')
            self.assertEqual(first.json()['state'],'running')
            replay=self.client.post('/assist/jobs',data=data,headers={'X-Workflow-Id':key})
            self.assertEqual(replay.json(),first.json())
            self.assertEqual(send(key).json(),first.json())
            self.assertEqual(send(key,shop='乙').status_code,409)
            self.assertEqual(send(key,selection='manual').status_code,409)
            self.assertEqual(send(key,brief=json.dumps(dict(brief, prompt='另一版'))).status_code,409)
            self.assertEqual(self.client.post('/jobs/'+key,data=data).status_code,409)
            with patch.dict(self.row,tags='禁止使用'):
                self.assertEqual(send(key).status_code,409)
                self.assertEqual(self.client.get('/jobs/'+key).status_code,409)
                self.assertEqual(self.client.post('/assist/jobs',data=data,
                                                 headers={'X-Workflow-Id':key}).status_code,409)
            receipt=self.client.get('/jobs/'+key+'?assist=true').json()['assist']
            self.assertEqual(receipt['shop'],'甲')
            self.assertFalse(receipt['manual'])
            self.assertFalse(receipt['preview'])
            self.assertEqual(send(uuid4().hex).status_code,409)
            enqueue.assert_called_once()
            worker,*args=enqueue.call_args.args
        self.addCleanup(shutil.rmtree,args[3],True)
        self.assertIs(worker,app.plan_and_render)
        with patch.object(app,'draft_from_media',side_effect=ValueError('选镜失败')):
            worker(*args)
        self.assertFalse(app.analysis_lock.locked())
        self.assertEqual(self.client.get('/jobs/'+key).json(),dict(state='failed',message='选镜失败'))
        self.assertFalse(args[3].exists())

    def test_assist_recovery_rejects_unverified_or_revoked_receipt(self):
        key = '1'*32
        movie = app.OUT / f'成片-20261223-120000-{key}.mp4'
        movie.write_bytes(b'local')
        url = '/jobs/' + key + '?assist=true'
        self.assertEqual(self.client.get(url).status_code, 409)
        receipt = {'ids': [self.key], 'item': self.code, 'shop': '甲', 'preview': True,
                   'subject': '核桃', 'form': '', 'manual': True, 'stamps': ['prior']}
        self.assertTrue(app.flowtrace.save(movie.with_suffix('.workflow.json'), {'assist': receipt}))
        with patch.object(library, 'entry', return_value=dict(self.row, tags='禁止使用')):
            for path in (url, '/jobs/'+key, '/output/'+movie.name, '/guanghe/'+key+'/video'):
                self.assertEqual(self.client.get(path).status_code, 409, path)

    def test_edit_only_match_rechecked_and_never_bound(self):
        import numpy as np
        import sku_images
        import quality
        from test_sku_match import distinct_views, independent_pair
        from hashlib import sha256

        self.key = self.row['id'] = sha256(b'1234').hexdigest()
        self.fixture()
        self._sample_root = self.root
        distinct_views(self, self.row)
        self.row.update(canonical_product='纸皮核桃', canonical_source='OCR',
                        _visualProduct='纸皮核桃', product_form='带壳', tags='已授权')
        vec = np.eye(1, 768)[0]
        self.enterContext(patch.object(sku_images, 'load', return_value=vec))
        self.enterContext(patch.object(sku_images, 'views', return_value={}))
        self.enterContext(patch.object(sku_images, 'frames', return_value=independent_pair(vec)))
        self.assertEqual(match.delivery_groups([self.row], self.code), {self.key: self.code})
        self.assertFalse(match.delivery_groups([self.row], self.code, '乙'))
        with patch.dict(self.row, previewOnly=True):
            self.assertFalse(match.delivery_groups([self.row], self.code))
        with library.delivery_scope() as state:
            state[self.key] = dict(item=self.code, shop='甲', name=self.item['name'])
            source = {'slot': 0, 'from': '素材库'}
            quality.identify([source], [library.directory(self.key)/'media.mp4'])
            self.assertEqual(source['sku'], self.code)
            self.assertEqual(source['editEvidence'], state[self.key])
            with ThreadPoolExecutor(1) as pool:
                self.assertFalse(pool.submit(library.editing_group, self.row).result())
        self.assertFalse(library.editing_group(self.row))
        self.search(version=1, items=[self.item, dict(self.item, id='1046008697381')])
        self.assertFalse(match.delivery_groups([self.row], self.code))
        self.assertEqual(self.row['tags'], '已授权')
        with review.database() as db:
            self.assertEqual(db.execute('select count(*) from material_audit').fetchone()[0], 0)
            self.assertEqual(db.execute('select count(*) from material_match').fetchone()[0], 0)

    def test_snapshot_identity_and_licence(self):
        self.fixture()
        for name in ['核桃.mp4', '核桃_1046008697380.mp4', '核桃_SKUID-1046008697380.mp4']:
            self.row['name'] = name
            self.assertEqual(self.queue()['state'], '待复核')
        self.row['tags'] = '同款:核桃-'+self.code
        self.assertEqual(match.on_intake(self.row), '自动绑定')
        result = self.queue()
        self.assertEqual(result['bound'], self.code)
        self.assertFalse(result['usage'])
        self.assertEqual(self.row['tags'], '同款:核桃-'+self.code)
        self.assertEqual(result, self.queue())
        self.assertIn('已绑定 1', match.after_scan())
        self.row['name'] = '核桃_商品ID-1046008697381.mp4'
        self.assertEqual(self.queue()['state'], '编号冲突')
        self.assertEqual(self.decide(self.queue()).status_code, 409)
        self.row.update(name='核桃.mp4', tags='同款:核桃-1010101010101')
        self.assertEqual(self.queue()['state'], '编号未命中')
        self.assertEqual(self.decide(self.queue()).status_code, 409)
        self.row.update(tags='同款:核桃-'+self.code+' 同款:核桃-1010101010101')
        self.assertEqual(self.queue()['state'], '编号冲突')

    def test_related_products_stale_and_negative_lookup(self):
        self.fixture()
        self.row['name'] = '核桃_商品ID-'+self.code+'.mp4'
        self.assertEqual(self.queue()['state'], '自动绑定')
        self.search(version=1, items=[dict(self.item, name='核桃油')])
        self.assertFalse(self.queue()['bound'])
        self.search(version=2)
        self.row.update(category='花生')
        self.assertFalse(self.queue()['bound'])
        self.row.update(category='核桃', categorySource='文件名线索')
        self.assertFalse(self.queue()['bound'])
        self.row.update(categorySource='抽帧复核')
        with patch.object(review, 'now', return_value='2031-04-03T00:00:00+08:00'):
            self.assertFalse(self.queue()['bound'])
            self.assertEqual(self.decide(self.queue()).status_code, 409)
        self.search(version=3, term=self.code, items=[])
        self.assertEqual(self.queue()['state'], '编号未命中')
        (library.directory(self.key)/'media.mp4').unlink()
        self.assertEqual(self.queue()['state'], '原件异常')
        self.assertFalse(self.queue()['bound'])

    def test_scope_access_and_withdrawal(self):
        self.fixture()
        self.row['tags'] = '同款:核桃-'+self.code
        row = self.queue()
        self.assertEqual(self.decide(row, action='解除', itemId='').status_code, 200)
        self.assertEqual(self.queue()['state'], '已解除')
        self.assertEqual(match.on_intake(self.row), '已解除')
        self.search(shop='乙')
        self.assertFalse(self.queue('乙')['bound'])
        self.assertEqual(match.on_intake(self.row), '待选择店铺')
        self.assertEqual(self.decide(self.queue(), shop='乙').status_code, 409)
        self.assertEqual(self.client.post('/materials/sync', json={'shop':'丙'}).status_code, 409)
        self.assertEqual(self.client.post('/materials/sync', json={'shop':'甲'},
                                          headers={'origin':'https://elsewhere.example'}).status_code, 403)
        self.assertEqual(self.client.post('/materials/sync', json={'shop':'甲'},
                                          headers={'X-Local-Edit':'0'}).status_code, 403)
        self.assertEqual(self.client.post('/materials/publish', json={}).status_code, 404)
        self.assertTrue(self.client.get('/materials/status').json()['canImport'])

    def test_decision_conflict_stale_and_movie(self):
        self.fixture()
        row = self.queue()
        for change, code in [({'checked':False}, 409), ({'reviewer':' '}, 422), ({'note':''}, 422),
                             ({'itemId':'0'}, 422), ({'itemId':'1099999999999'}, 409), ({'publish':True}, 422)]:
            self.assertEqual(self.decide(row, **change).status_code, code)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.decide(row).status_code, range(2)))
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(self.queue()['state'], '人工绑定')
        info = dict(groups=[], goal='', materialIds=[self.key], fingerprint='f'*64, blockers=['未登记同款'])
        with review.database() as db:
            movie = review.row_for(db, '甲', 'b'*32, info, review.catalog(db, '甲')['items'])
        self.assertEqual(movie['choices'][0]['id'], self.code)
        self.assertIn('未登记同款', movie['issues'])
        self.assertEqual(stage.history(), {})
        self.row.update(revision=2)
        self.assertEqual(self.queue()['state'], '需重审')
        self.assertFalse(self.queue()['bound'])
        self.assertEqual(self.decide(self.queue(), action='暂缓', itemId='').status_code, 200)
        self.assertEqual(self.queue()['state'], '暂缓')
        self.search(version=1, items=[dict(self.item, name='薄皮核桃')])
        self.assertEqual(self.queue()['state'], '暂缓')

    def test_extension_only_mp4(self):
        views = autoindex.np.eye(3,768,dtype=autoindex.np.float32)
        self.enterContext(patch('sku_images.multiframe.encode',return_value=[views]))
        movie = fixture_media.video()
        with patch.object(app, 'enqueue_media', return_value=True) as queued:
            response = self.client.post('/library', files=[
                ('media', ('.mp4', movie, 'video/mp4')),
                ('media', ('.MP4', movie, 'video/mp4')),
                ('media', ('坏视频.mp4', b'not a video', 'video/mp4')),
                ('media', ('.mp4.exe', movie, 'video/mp4')),
                ('media', ('.mp4', b'', 'video/mp4')),
            ])
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['added']), 2, data['errors'])
        self.assertEqual(queued.call_count, 2)
        self.assertEqual(data['duplicates'], ['.MP4'])
        self.assertEqual(len(data['errors']), 3)
        first, second = data['added']
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(first['name'], '.mp4')
        src = library.source(first['id'])
        self.assertEqual(src.suffix, '.mp4')
        self.assertEqual(src.read_bytes(), movie)

    def test_real_import_index_and_duplicate(self):
        views = autoindex.np.eye(3,768,dtype=autoindex.np.float32)
        self.enterContext(patch('sku_images.multiframe.encode',return_value=[views]))
        movie = fixture_media.video()
        # Isolate the classifier: the demo verifies file and worker plumbing only.
        meta = dict(category='核桃', categorySource='抽帧复核', visual='核桃', group='坚果')
        with patch.object(autoindex, 'analyze', return_value=(meta, autoindex.np.eye(4,512))), \
                patch('clip_evidence.collect'), patch('shot_index.build'), \
                TestClient(app.app, base_url=app.URL, headers={'X-Local-Edit':'1'}) as client:
            result = client.post('/library', files=[('media', ('核桃_商品ID-'+self.code+'.mp4', movie)),
                                                    ('media', ('另一名称.mp4', movie)), ('media', ('坏文件.mp4', b''))])
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()['duplicates'], ['另一名称.mp4'])
            self.assertEqual(len(result.json()['errors']), 1)
            self.assertEqual(result.json()['added'][0]['materialMatch'], '按选品实时匹配')
        # Import and indexing must never bind, even with an ID in the filename.
        with review.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM material_match').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM material_audit').fetchone()[0], 0)
        # Explicit sync in the legacy review tool still honours a registered ID.
        self.assertEqual(self.queue()['bound'], self.code)
        with review.database() as db:
            saved, = db.execute('SELECT data FROM material_match').fetchall()
            record = json.loads(saved[0])
        self.assertEqual(record['state'], '自动绑定')
        self.assertEqual(record['bound'], self.code)
        self.assertFalse(record['usage'])
        self.assertEqual(library.source(record['id']).read_bytes(), movie)
        self.assertEqual(self.queue()['bound'], self.code)
        self.assertFalse(library.product_group(library.entry(record['id'])))

    def test_ai_review_priority_and_withdrawal(self):
        self.fixture()
        self.row['tags'] = '已授权'
        row = self.queue()
        decision = match.Decision(shop='甲', token=row['token'], action='人工绑定', itemId=self.code,
                                  reviewer='Codex（AI 复核）', note='包装一致', checked=True)
        evidence = dict(candidate=self.code, verdict='同款')
        with review.database(True) as db:
            bound = match.record_decision(db, self.key, decision, match.scope(db, '甲'), evidence=evidence)
        self.assertEqual(bound['last']['actorType'], 'AI')
        self.assertEqual(library.editing_group(self.row), self.code)
        self.assertEqual(library.product_group(self.row), '')
        self.assertEqual(self.row['tags'], '已授权')
        other = dict(self.row, id='a'*64, name='另一条核桃.mp4')
        with patch.object(library, 'rank', return_value=[(48, other), (1, self.row)]):
            for strict in (False, True):
                selected = library.select(library.Search(goal='核桃', strict_sources=strict, preview_fallback=True))
                self.assertEqual([i['id'] for i in selected], [self.key])
                self.assertEqual(selected[0]['confirmedItemId'], self.code)
            for goal in ('核桃，商品 ID 1000000000001', '商品ID 0', '商品ID 1000000000001 商品ID '+self.code):
                with self.assertRaises(ValueError):
                    library.select(library.Search(goal=goal))
            self.assertEqual(self.decide(bound, action='解除', itemId='').status_code, 200)
            self.assertFalse(library.editing_group(self.row))
            self.assertEqual(library.select(library.Search(goal='核桃'))[0]['id'], other['id'])
            with self.assertRaises(ValueError):
                library.select(library.Search(goal='商品ID '+self.code))

    def test_no_implicit_rights_or_cross_shop_and_stale(self):
        self.fixture()
        self.assertEqual(self.decide(self.queue()).status_code, 200)
        self.assertFalse(library.editing_group(self.row))
        self.row['tags'] = '已授权'
        self.assertFalse(library.editing_group(self.row))
        self.assertEqual(self.decide(self.queue()).status_code, 200)
        self.assertEqual(library.editing_group(self.row), self.code)
        self.search(version=1, items=[dict(self.item, name='核桃软糕')])
        self.assertFalse(library.editing_group(self.row))
        self.search(version=2)
        self.search(shop='乙')
        self.assertFalse(library.editing_group(self.row))
        self.assertFalse(library.editing_group(dict(self.row, tags='同款:'+self.code), '商品ID '+self.code))

    def test_progress_only_reads_finished_items_in_the_current_shop(self):
        self.fixture()
        self.row.update(indexState='queued', importQuality={'count': 2}, times=[0, 3])
        self.assertNotIn('times', self.queue()['process'])
        with review.database() as db:
            version = review.catalog(db, '甲')['version']
            before = db.execute('SELECT data FROM material_match WHERE shop=?', ('甲',)).fetchone()[0]
        payload = dict(shop='甲', waiting=[self.key], version=version)
        url = '/materials/recognition'
        for invalid in ([], ['wrong'], [self.key, self.key], ['a'*64]*751):
            self.assertEqual(self.client.post(url, json=dict(payload, waiting=invalid)).status_code, 422)
        for change in (dict(version=version+1), dict(shop='乙'), dict(waiting=['d'*64])):
            self.assertEqual(self.client.post(url, json=dict(payload, **change)).status_code, 409)
        with patch.dict(autoindex.ACTIVE, {self.root/self.key: 'processing'}):
            result = self.client.post(url, json=payload).json()
            self.assertEqual(result['running'], [self.key])
            self.assertFalse(result['rows'])
        self.row.update(indexState='ready', tags='已授权')
        with patch.object(autoindex, 'status', return_value={'indexState': 'ready'}):
            first = self.client.post(url, json=payload).json()
            self.assertEqual(first['rows'][0]['process']['times'], [0, 3])
            self.assertEqual(first, self.client.post(url, json=payload).json())
        with review.database() as db:
            self.assertIsNone(match.last_decision(db, '甲', self.key))
            saved = db.execute('SELECT data FROM material_match WHERE shop=?', ('甲',)).fetchone()[0]
            self.assertEqual(saved, before)

    def test_review_hint_only_for_ready_licensed_videos_missing_a_product_name(self):
        self.fixture()
        self.row.update(category='待确认', name='片段.mp4', tags='已授权')
        speech = [None, dict(start=0, text='背景音乐', event='music'), dict(start=0, text='   ')]
        evidence = dict(speech=speech, screens=[None, dict(lines=None), dict(time=-1, lines=[dict(text='旧')])])
        with patch('clip_evidence.cached', return_value=evidence):
            self.assertIs(self.queue()['process']['hasText'], False)
            speech.append(dict(start=0, text='仅用于核对', event=None))
            current = self.queue()
            self.assertIs(current['process']['hasText'], True)
            self.assertNotIn('仅用于核对', json.dumps(current, ensure_ascii=False))
            for change in (dict(indexState='queued'), dict(tags='禁止使用'), dict(category='核桃')):
                with patch.dict(self.row, **change):
                    self.assertNotIn('hasText', self.queue()['process'])

    def test_review_clips_validate_shop_revision_rights_and_preserve_zero_time(self):
        self.fixture()
        self.row.update(tags='已授权')
        url = '/materials/' + self.key + '/segments'
        payload = dict(shop='甲', token=self.queue()['token'])
        clip = dict(start=0, end=2, objects=[], actions=['动作'], private='internal')
        info = dict(speech=[dict(start=0, text='。。'), dict(start=0, text='有声内容')],
                    screens=[dict(time=1, lines=[dict(text='画面字'), dict(text='画面字')])])
        with patch('scene_tags.segments', return_value=[clip]), patch('clip_evidence.cached', return_value=info):
            result = self.client.post(url, json=payload).json()
            self.assertNotIn('private', result['segments'][0])
            self.assertEqual([x['text'] for x in result['cues']], ['有声内容', '画面字'])
            self.assertEqual(result['cues'][0]['time'], 0)
        self.assertEqual(self.client.post('/materials/wrong/segments', json=payload).status_code, 422)
        self.assertEqual(self.client.post(url, json=dict(payload, token='0'*64)).status_code, 409)
        self.search(shop='乙')
        self.assertEqual(self.client.post(url, json=dict(payload, shop='乙')).status_code, 409)
        with patch.dict(self.row, indexState='queued'):
            self.assertEqual(self.client.post(url, json=payload).status_code, 409)
        self.row['tags'] = '禁止使用'
        self.assertEqual(self.client.post(url, json=payload).status_code, 403)

    def test_held_candidate_can_be_corrected(self):
        self.fixture()
        self.row['tags'] = '已授权'
        row = self.queue()
        change = match.Decision(shop='甲', token=row['token'], action='暂缓', reviewer='AI',
                                note='需核包装', checked=False)
        with review.database(True) as db:
            held = match.record_decision(db, self.key, change, match.scope(db, '甲'),
                                         evidence=dict(candidate=self.code, verdict='待补证'))
        self.assertEqual(match.edit_links([self.row]), ({}, {self.key}))
        self.assertEqual(self.decide(held).status_code, 200)
        self.assertEqual(library.editing_group(self.row), self.code)
