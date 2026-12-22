import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import guanghe_stage as stage
import guanghe_review as review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        for obj, key, value in [(app, 'OUT', root), (stage, 'FINAL', root/'unused'),
                                (stage, 'DB', root/'review.sqlite')]:
            self.enterContext(patch.object(obj, key, value))
        self.key = '1'*32
        self.path = root / ('成片-20261219-152600-' + self.key + '.mp4')
        self.path.write_bytes(b'test')
        self.client = TestClient(app.app, base_url=app.URL, headers={'x-local-edit': '1'})
        self.addCleanup(self.client.close)
        self.base = '/guanghe/batch/'
        self.search = dict(shop='甲', term='椰蓉', items=[dict(id='1034807402144', name='烘焙椰蓉')], version=0)
        self.info = dict(goal='椰蓉，10秒', groups=['椰蓉-1034807402144'], fingerprint='b'*64, blockers=[])
        self.draft = dict(shop='甲', reference='1034807402144', name='烘焙椰蓉', spec='原味', title='椰蓉小方',
                          description='蘸上椰蓉', channel='逛逛', declaration='内容含营销信息', cover='前段',
                          revision=0, fingerprint='b'*64, rights=True, checked=True)

    def queue(self, shop='甲'):
        res = self.client.get(self.base+'queue', params={'shop': shop})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()['rows'][0]

    def post(self, token, **changes):
        payload = dict(shop='甲', token=token, decision='通过', reviewer='复核人', note='', watched=True)
        return self.client.post(self.base+self.key+'/decision', json={**payload, **changes})

    def prepare(self):
        self.enterContext(patch.object(stage, 'snapshot', return_value=self.info))
        self.assertEqual(self.client.post(self.base+'search', json=self.search).status_code, 200)
        result = self.client.post('/guanghe/'+self.key+'/draft?review_shop=甲', json=self.draft)
        self.assertEqual(result.status_code, 200, result.text)
        return self.queue()

    def test_only_candidates_and_scope(self):
        self.assertEqual(self.queue()['choices'], [])
        self.assertEqual(self.client.post(self.base+'search', json=self.search).status_code, 200)
        self.assertEqual(self.client.post(self.base+'search', json=self.search).status_code, 409)
        self.assertEqual(self.client.post(self.base+'search', json=dict(self.search, version=1, items=[])).status_code, 200)
        self.assertEqual(stage.history(), {})
        for data in [dict(term='白糖'), dict(items=self.search['items']*2), dict(term=''),
                     dict(items=[dict(id='0', name='椰蓉')]), dict(publish=True), dict(shop=' ')]:
            self.assertEqual(self.client.post(self.base+'search', json={**self.search, **data}).status_code, 422)
        self.assertEqual(self.client.get(self.base+'queue?shop=甲', headers={'origin':'https://other.example'}).status_code, 403)
        self.assertEqual(self.client.post(self.base+self.key+'/publish', json={}).status_code, 404)

    def test_no_bypass_and_return(self):
        row = self.queue()
        self.assertEqual(self.post(row['token']).status_code, 409)
        self.assertEqual(self.post(row['token'], decision='退回').status_code, 422)
        self.assertEqual(self.post(row['token'], decision='撤回', note='err').status_code, 409)
        self.assertEqual(self.post(row['token'], decision='退回', note='需要来源').status_code, 200)
        self.assertEqual(self.queue()['state'], '退回')
        self.assertEqual(self.post(row['token'], decision='退回', note='重复').status_code, 409)
        self.assertEqual(self.post(self.queue()['token'], decision='撤回', note='重新排查').status_code, 200)
        self.assertEqual(self.queue()['state'], '待复核')
        self.assertEqual(stage.history(), {})
        self.assertFalse(self.path.with_suffix('.platform.json').exists())

    def test_approved_revision_invalidated(self):
        row = self.prepare()
        self.assertTrue(row['choices'][0]['exact'])
        self.assertFalse(row['issues'])
        self.assertEqual(self.post(row['token'], watched=False).status_code, 409)
        self.assertEqual(self.post(row['token'], reviewer=' ').status_code, 422)
        self.assertEqual(self.post(row['token'], shop='乙').status_code, 409)
        self.assertEqual(self.queue('乙')['choices'], [])
        self.assertTrue(self.queue('乙')['other'])
        self.assertEqual(self.client.post('/guanghe/'+self.key+'/draft?review_shop=乙',
                                         json=dict(self.draft, shop='乙', revision=1)).status_code, 409)
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(lambda _: self.post(row['token']).status_code, range(2)))
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(self.queue()['state'], '通过')
        self.info['fingerprint'] = 'a'*64
        self.assertEqual(self.queue()['state'], '需重审')
        self.info['fingerprint'] = 'b'*64
        self.assertEqual(self.client.post('/guanghe/'+self.key+'/draft',
                                         json=dict(self.draft, revision=1, title='新标题')).status_code, 200)
        self.assertEqual(self.queue()['state'], '需重审')

    def test_id_conflict_and_risk(self):
        self.prepare()
        self.info['groups'] = ['椰蓉-1064958496339']
        row = self.queue()
        self.assertTrue(row['choices'][0]['risk'])
        self.assertEqual(self.post(row['token']).status_code, 409)
        self.assertEqual(review.term_for('地皮菜炒鸡蛋，12秒'), '地皮菜')
        self.assertEqual(review.term_for('给我视频'), '')
        self.assertTrue(review.candidates(dict(goal='皮蛋', groups=[]), None, '甲',
                                          {'1': dict(id='1', name='皮蛋粉')})[0]['risk'])

    def test_bad_metadata_one_row_only(self):
        self.path.with_suffix('.workflow.json').write_text(json.dumps([]))
        self.assertEqual(self.queue()['state'], '记录异常')

    def test_ingredient_and_related_products_are_distinguished(self):
        items = {str(i): dict(id=str(i), name=name) for i, name in enumerate(
            ['冰皮蛋糕', '皮蛋粉', '皮蛋烧椒酱', '核桃酥', '纸皮核桃', '核桃油'], 1)}
        def candidates(term):
            return review.candidates(dict(goal=term, groups=[]), None, '甲', items)
        self.assertTrue(all(item['risk'] for item in candidates('皮蛋')))
        self.assertEqual([item['name'] for item in candidates('核桃') if not item['risk']], ['纸皮核桃'])
        self.assertEqual(candidates('核桃')[0]['name'], '纸皮核桃')

    def test_stale_catalog_and_missing_rights_block_approval(self):
        row = self.prepare()
        with patch.object(review, 'now', return_value='2030-04-01T08:00:00+08:00'):
            self.assertEqual(self.post(row['token']).status_code, 409)
            self.assertEqual(self.post(self.queue()['token']).status_code, 409)
        self.assertEqual(self.client.post('/guanghe/'+self.key+'/draft',
                                         json=dict(self.draft, rights=False, revision=1)).status_code, 200)
        self.assertEqual(self.post(self.queue()['token']).status_code, 409)
