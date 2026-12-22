import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

import app
import guanghe_stage as stage


class StageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        for target, key, value in [(app, 'OUT', self.folder), (stage, 'DB', self.folder/'draft.sqlite'),
                                   (stage, 'FINAL', self.folder/'frozen')]:
            handle = patch.object(target, key, value)
            handle.start()
            self.addCleanup(handle.stop)
        self.key = '1'*32
        self.path = self.folder/('成片-20261219-153600-' + self.key + '.mp4')
        self.path.write_bytes(b'local-only-test')
        self.client = TestClient(app.app, base_url=app.URL)
        self.addCleanup(self.client.close)
        self.headers = {'x-local-edit': '1'}
        self.route = '/guanghe/' + self.key
        self.payload = dict(reference='https://detail.tmall.com/item.htm?skuId=333&id=123456&spm=remove',
                            revision=0, shop='演练店', name='黑豆', spec='500g', title='黑豆', description='',
                            checked=False, rights=False, channel='待确认', declaration='待确认', cover='前段',
                            fingerprint=self.client.get(self.route).json()['fingerprint'])

    def save(self, **changes):
        return self.client.post(self.route+'/draft', json={**self.payload, **changes}, headers=self.headers)

    def test_only_known_workspace_directory_redirects(self):
        import engine, guanghe_check
        root=self.folder/'程序'/'程序版本管理'/'开发源码'
        path=root/'output'
        actual=self.folder/'素材'/'自动成片'
        actual.mkdir(parents=True)
        with patch.object(engine,'ROOT',root):
            with patch.object(Path,'resolve',return_value=actual):
                self.assertEqual(guanghe_check.trusted_folder(path),actual)
                self.assertIsNone(guanghe_check.trusted_folder(root/'elsewhere'))
            with patch.object(Path,'resolve',return_value=self.folder):
                self.assertIsNone(guanghe_check.trusted_folder(path))

    def test_product_id_and_privacy(self):
        saved = self.save()
        self.assertEqual(saved.status_code, 200)
        record = saved.json()['draft']
        self.assertEqual(record['url'], 'https://detail.tmall.com/item.htm?id=123456')
        self.assertFalse(record['checked'])
        self.assertNotIn('spm', str(record))
        self.assertEqual(self.client.get(self.route).json()['draft'], record)
        self.assertEqual(self.client.get('/guanghe/list').json()[0]['draft'], record)
        self.assertFalse(self.path.with_suffix('.platform.json').exists())
        self.assertEqual(stage.product_ref('9007199254740993')['itemId'], '9007199254740993')
        self.assertEqual(stage.product_ref('https://item.taobao.com/item.htm?id=123&skuId=456')['itemId'], '123')

    def test_ambiguous_or_wrong_urls(self):
        for ref in ['0', '1.0', '-1', '1'*20, 'https://item.taobao.com/item.htm?id=1&id=2',
                    'https://item.taobao.com/item.htm?skuId=111', 'https://item.taobao.com.evil.test/item.htm?id=1',
                    'https://item.taobao.com@other.test/item.htm?id=1', 'file:///c:/x', 'javascript:alert(1)']:
            with self.subTest(ref=ref):
                self.assertEqual(self.save(reference=ref).status_code, 422)
        self.assertFalse(stage.DB.exists())

    def test_limits_and_state(self):
        for changes in [dict(title='字'*31), dict(description='字'*1001), dict(name=' '), dict(shop=''),
                        dict(checked='false'), dict(declaration='未知'), dict(channel='全部'), dict(publish=True)]:
            self.assertEqual(self.save(**changes).status_code, 422)
        result = self.save(title='字'*30, description='字'*1000, checked=True, rights=True)
        self.assertTrue(result.json()['issues'])
        self.assertFalse(result.json()['draft']['verifiedGroup'])

    def test_no_publish_and_same_origin(self):
        headers = {'sec-fetch-site': 'cross-site', 'sec-fetch-mode': 'navigate', 'sec-fetch-dest': 'document'}
        self.assertEqual(self.client.get('/guanghe', headers=headers).status_code, 200)
        for url in [self.route, self.route+'/video', '/guanghe/list']:
            self.assertEqual(self.client.get(url, headers=headers).status_code, 403)
        self.assertEqual(self.client.post(self.route+'/draft', json=self.payload).status_code, 403)
        self.assertEqual(self.client.post(self.route+'/publish', headers=self.headers, json={}).status_code, 404)
        self.assertEqual(self.client.get('/guanghe/'+'a'*32).status_code, 404)
        self.assertEqual(self.client.get(self.route+'/cover?position=bad').status_code, 422)

    def test_unknown_result_and_stale_edits(self):
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.save().status_code, 409)
        self.assertEqual(self.save(revision=1, title='二稿').status_code, 200)
        self.path.write_bytes(b'changed')
        self.assertEqual(self.save(revision=2).status_code, 409)
        data = self.client.get(self.route).json()
        self.assertTrue(any('变化' in issue for issue in data['issues']))
        self.assertEqual(data['draft']['title'], '二稿')
        with sqlite3.connect(stage.DB) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM versions').fetchone()[0], 2)
        db.close()

    def test_concurrent_creation_and_group_conflict(self):
        data = dict(self.payload, verifiedGroup='黑豆-A', itemId='100')
        def attempt(_):
            try:
                return stage.store(self.key, data)['revision']
            except HTTPException as error:
                return error.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(attempt, range(2))), [1, 409])
        with self.assertRaises(HTTPException) as blocked:
            stage.store('b'*32, dict(data, itemId='222'))
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertEqual(stage.store('c'*32, dict(data, itemId='222', shop='另一家'))['revision'], 1)

    def test_invalid_lost_sources_and_platform_results(self):
        self.path.with_suffix('.sources.json').write_text('[null]', 'utf8')
        self.assertEqual(self.client.get(self.route).status_code, 409)
        self.path.with_suffix('.sources.json').write_text('[]', 'utf8')
        self.path.with_suffix('.platform.json').write_text(json.dumps({'state':'审核中'}), 'utf8')
        self.assertTrue(any('送审记录' in issue for issue in self.client.get(self.route).json()['issues']))

    def test_ready_is_only_local(self):
        info = dict(fingerprint='a'*64, blockers=[])
        draft = dict(self.payload, fingerprint=info['fingerprint'], channel='逛逛',
                     declaration='内容含营销信息', checked=True, rights=True)
        self.assertEqual(stage.precheck(info, draft), [])
        self.assertTrue(stage.precheck(info, dict(draft, description='全网最低价')))
        self.assertTrue(stage.precheck(info, dict(draft, rights=False)))
