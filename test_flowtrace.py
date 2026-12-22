"""Workflow API tests. All remote model and render calls are isolated."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
import json

from fastapi.testclient import TestClient
import app
import artwork
import flowtrace
from planner import Edit, Shot


class Workflow(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory(dir=app.ROOT)))
        self.enterContext(patch.object(app, 'OUT', folder))
        self.enterContext(patch.object(artwork, 'FOLDER', folder))
        self.enterContext(patch.object(app, 'jobs', {}))
        self.enterContext(patch.object(flowtrace, 'runs', {}))
        self.enterContext(patch.object(flowtrace, 'searches', {}))
        self.enterContext(patch.object(app.pool, 'submit', side_effect=lambda fn, *args: fn(*args)))
        self.key = uuid4().hex
        self.client = TestClient(app.app, base_url=app.URL, headers={
            'X-Local-Edit': '1', 'X-Workflow-Id': self.key})
        self.files = {'media': ('干面.png', b'dummy')}
        self.url = '/workflow/' + self.key
        self.brief = app.Brief(prompt='早餐', names=['干面.png'], placement='feed', visual=True)
        self.edit = Edit(placement='feed', shots=[Shot(source=0, text='煮一碗面')])

    def compose(self):
        return self.client.post('/compose', data={'brief': self.brief.model_dump_json()}, files=self.files)

    def test_trace_draft_export_and_repeated_job(self):
        def draft(*args):
            flowtrace.record('分析商品', '一次检索')
            self.assertEqual(flowtrace.snapshot(self.key)['state'], 'running')
            return {'edit': self.edit, 'notes': [], 'polished': '从一碗面开始'}
        with patch('app.draft_from_media', side_effect=draft) as mock:
            trace = self.compose().json()['workflow']
            self.assertEqual(self.compose().status_code, 422)
            mock.assert_called_once()
        self.assertEqual(self.client.get(self.url).json(), trace)
        self.assertEqual(trace['events'][1]['title'], '分析商品')
        self.assertEqual(trace['previews'], [])
        self.assertEqual(trace['state'], 'ready')
        self.assertEqual(trace['mode'], 'off')
        self.edit.shots[0].text = '热汤面'
        def render(edit, inputs, tmp, target, progress):
            target.write_bytes(b'mock')
            return {'cuts': [0, 4], 'review': '已核对', 'interpolated': [1]}
        export = uuid4().hex
        url = '/jobs/' + export
        with patch('app.render', side_effect=render) as mock:
            result = self.client.post(url, data={'edit': self.edit.model_dump_json()}, files=self.files).json()
            self.assertTrue(result['timing']['workflowSaved'])
            self.assertEqual(self.client.post(url, data={'edit': '{}'}).json(), result)
            mock.assert_called_once()
        record = self.client.get('/history/' + export + '/workflow').json()
        self.assertEqual(record['planning'], trace)
        self.assertEqual(record['planning']['plan'][0]['text'], '煮一碗面')
        self.assertEqual(record['export'][0]['text'], '热汤面')
        self.assertEqual(record['interpolated'], [1])
        self.assertEqual(self.client.get('/history').json()[0]['sources'][0]['name'], '干面.png')

    def test_auto_pick_records_real_ranking(self):
        selected = {'name': '干面.png', 'id': 'a' * 64, 'bytes': 10}
        other = {'name': '包装.png', 'id': 'b' * 64, 'bytes': 10}
        with patch('library.rank', return_value=[(9.1, selected), (3.1, other)]):
            response = self.client.post('/library/select', json={'goal': '早餐'})
            self.assertEqual(response.json(), [selected])
        with patch('library.source', return_value=Path(__file__)), patch('app.draft_from_media',
                return_value={'edit': self.edit}):
            result = self.client.post('/compose', data={'brief': self.brief.model_dump_json(),
                'slots': json.dumps([selected['id']])})
        trace = result.json()['workflow']
        self.assertEqual(trace['search']['count'], 2)
        self.assertEqual([item['selected'] for item in trace['search']['items']], [True, False])
        self.assertEqual(trace['inputs'][0]['origin'], '素材库')

    def test_failure_privacy_and_old_movie(self):
        self.brief.prompt = 'sk-' + 'x' * 16
        with patch('app.draft_from_media', side_effect=ValueError('中断')):
            self.assertEqual(self.compose().status_code, 422)
        result = self.client.get(self.url)
        self.assertNotIn(self.brief.prompt, result.text)
        self.assertEqual(result.json()['state'], 'failed')
        self.assertEqual(self.client.get('/workflow/not-valid').status_code, 404)
        self.assertEqual(self.client.get(self.url, headers={'origin': 'https://example.org'}).status_code, 403)
        (app.OUT / f'成片-旧-{self.key}.mp4').write_bytes(b'old')
        self.assertEqual(self.client.get('/history/' + self.key + '/workflow').json(), {})

    def test_request_preview_and_success(self):
        self.brief.additions = 1
        self.edit.shots[0].scene_prompt = '清晨厨房'
        with patch('app.draft_from_media', return_value={'edit': self.edit}), patch('artwork.create') as make:
            preview = self.compose().json()['workflow']['previews'][0]
            make.assert_not_called()
            template = self.client.get('/setup').json()['artTemplates']['atmosphere'][self.edit.ratio]
            self.assertEqual(template['prompt'].replace('{{scene}}', '清晨厨房'), preview['prompt'])
            spec = artwork.SceneRequest(prompt='清晨厨房', mode='atmosphere', ratio=self.edit.ratio)
            url = '/art/' + self.key
            make.return_value = b'mock'
            for _ in range(2):
                self.client.post(url, data={'spec': spec.model_dump_json()})
            make.assert_called_once()
            self.assertEqual(self.client.get(url).json()['state'], 'ready')
            info = self.client.get(url + '/workflow').json()
            self.assertFalse(info['reference'])
            self.assertEqual(info['prompt'], preview['prompt'])

    def test_reference_requires_consent_and_records_failure(self):
        spec = artwork.SceneRequest(prompt='窗边', mode='product', ratio='1:1')
        url = '/art/' + self.key
        with patch('artwork.create', side_effect=ValueError('测试失败')) as make:
            self.assertEqual(self.client.post(url, data={'spec': spec.model_dump_json()}).status_code, 422)
            self.assertEqual(self.client.get(url + '/workflow').status_code, 404)
            spec.allow_reference = True
            with patch('artwork.sanitize', return_value=b'fake-image'):
                self.client.post(url, data={'spec': spec.model_dump_json()},
                                 files={'reference': ('scene.png', b'fake-image')})
            make.assert_called_once()
        self.assertEqual(self.client.get(url).json()['state'], 'failed')
        info = self.client.get(url + '/workflow')
        self.assertNotIn('fake-image', info.text)
        self.assertTrue(info.json()['reference'])
        self.assertEqual(info.json()['endpoint'], 'images/edits')
