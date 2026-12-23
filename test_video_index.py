import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import library
from engine import ROOT,np


class IndexTests(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory(dir=ROOT)))
        self.pool=root/'media'
        self.pool.mkdir()
        self.enterContext(patch.object(library,'BASE',root/'catalog'))
        self.enterContext(patch.object(library,'POOL',self.pool))
        self.enterContext(patch('categories.refine_products'))
        self.index=library.BASE/'index'
        self.index.mkdir(parents=True)
        self.video=self.pool/'fruit.mp4'
        self.video.write_bytes(b'media')
        self.key=hashlib.sha256(b'media').hexdigest()
        data=dict(id=self.key,name=self.video.name,relative=self.video.name,linked=True,
                  archived=False,tags='',offset=0,revision=1,bytes=5,extension='.mp4',
                  video=True,modified=self.video.stat().st_mtime_ns,visual='核桃')
        (self.index/self.key).mkdir()
        (self.index/self.key/'0.jpg').write_bytes(b'thumb')
        np.savez(self.index/'catalog.npz',metadata=json.dumps([data]),features=np.ones((1,4,512)))
        self.client=self.enterContext(TestClient(app.app,base_url=app.URL))

    def test_lookup_preview_and_archive(self):
        url='/library/'+self.key
        headers={'X-Local-Edit':'1'}
        self.assertEqual(self.client.get(url+'/thumb').content,b'thumb')
        self.assertEqual(self.client.get(url+'/media').content,b'media')
        self.assertNotIn('relative',self.client.get('/library').json()[0])
        with patch('video_index.match',return_value=np.array([37.0])):
            result=self.client.post('/library/select',json={'goal':'核桃'},headers=headers)
            self.assertEqual(result.json()[0]['id'],self.key)
        change=dict(tags='坚果',archived=True,revision=1)
        self.assertEqual(self.client.post(url,headers=headers,json=change).status_code,200)
        self.assertEqual(self.client.get(url+'/media').status_code,404)
        self.assertEqual(self.client.get(url+'/thumb').status_code,404)
        self.assertEqual(self.client.post(url,headers=headers,json=change).status_code,409)
        self.assertEqual(self.video.read_bytes(),b'media')
        library.update(self.key,library.Update(tags='',archived=False,revision=2))
        self.assertEqual(library.source(self.key),self.video)

    def test_indexed_selection_does_not_run_inference_on_pending_uploads(self):
        ready=library.entry(self.key)
        pending=dict(ready,id='f'*64,linked=False,indexState='queued',samples=1)
        with patch.object(library,'catalog',return_value=[pending,ready]), \
                patch('video_index.match',return_value=np.array([37.0])), \
                patch('matching.similarities',side_effect=AssertionError('未索引原片不应同步分析')):
            result=self.client.post('/library/select',json={'goal':'核桃','indexed_only':True},
                                    headers={'X-Local-Edit':'1'})
        self.assertEqual(result.status_code,200,result.text[:120])
        self.assertEqual([row['id'] for row in result.json()],[self.key])
        self.assertFalse(library.Search(goal='核桃').indexed_only)

    def test_missing_replaced_and_outside(self):
        row=library.entry(self.key)
        other=self.pool.parent/'unsafe.mp4'
        other.write_bytes(b'media')
        with self.assertRaises(ValueError):
            library._linked_path(dict(row,relative='../unsafe.mp4',modified=other.stat().st_mtime_ns))
        self.video.write_bytes(b'replaced')
        with self.assertRaises(ValueError):
            library.source(self.key)
        self.video.unlink()
        with self.assertRaises(ValueError):
            library.source(self.key)
