import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import app
import originals
from planner import Edit, Shot


class OriginalRecordTests(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory(dir=app.ROOT)))
        self.enterContext(patch.object(app,'OUT',self.folder))
        self.enterContext(patch.object(app,'jobs',{}))
        self.enterContext(patch.object(app.pool,'submit',side_effect=lambda fn,*args:fn(*args)))
        self.client=TestClient(app.app,base_url=app.URL,headers={'X-Local-Edit':'1'})
        self.data=[b'first',b'unused',b'last']
        self.files=[('media',('shot.mp4',data)) for data in self.data]
        self.key=uuid4().hex
        self.url='/history/'+self.key+'/originals/'

    def export(self,keep):
        def render(edit,inputs,tmp,target,progress):
            target.write_bytes(b'movie')
            return {'cuts':[0,3,5]}
        edit=Edit(shots=[Shot(source=2,text='开头'),Shot(source=0,text='结尾')],keep_originals=keep)
        with patch('app.render',side_effect=render):
            return self.client.post('/jobs/'+self.key,data={'edit':edit.model_dump_json()},files=self.files).json()

    def test_same_name_unused_and_persistent(self):
        self.assertEqual(self.export(True)['state'],'ready')
        app.jobs.clear()
        row=self.client.get('/history').json()[0]
        self.assertTrue(row['originalsRecorded'])
        self.assertEqual([r['shotIndexes'] for r in row['originals']],[[1],[],[0]])
        for i,content in enumerate(self.data):
            self.assertEqual(self.client.get(self.url+str(i)).content,content)
        for slot in ('-1','3','999'):
            self.assertEqual(self.client.get(self.url+slot).status_code,404)
        self.assertEqual(self.client.get('/history/'+uuid4().hex+'/originals/1').status_code,404)
        self.assertEqual(self.export(True)['state'],'ready')
        self.assertEqual(len(app.history()),1)
        self.key=uuid4().hex
        self.assertEqual(self.export(False)['state'],'ready')
        self.assertEqual(self.client.get('/history/'+self.key+'/originals/1').status_code,404)
        self.assertEqual(self.client.get(self.url+'1').content,b'unused')

    def test_failed_save_cleans_only_new_copies(self):
        self.assertEqual(self.export(True)['state'],'ready')
        self.key=uuid4().hex
        self.files[-1]=('media',('other.mp4',b'new'))
        with patch('app.flowtrace.save',return_value=False):
            self.assertEqual(self.export(True)['state'],'failed')
        self.assertEqual(len(app.history()),1)
        self.assertEqual(len(list((self.folder/'.originals').iterdir())),3)
        self.assertEqual(self.client.get(self.url+'1').content,b'unused')

    def test_library_identity_and_legacy(self):
        key=hashlib.sha256(b'content').hexdigest()
        asset={'from':'素材库','name':'a.mp4','libraryId':key,'type':'视频'}
        path=self.folder/'file.mp4'
        path.write_bytes(b'content')
        with originals.preserve(self.folder,[path],[asset],{'commonSources':[{'source':0}]},True) as rows:
            self.assertEqual(rows[0]['selection'],'通用片段')
            self.assertFalse((self.folder/'.originals').exists())
        path.write_bytes(b'changed')
        with self.assertRaises(ValueError), originals.preserve(self.folder,[path],[asset],{},True):
            pass
        data={'planning':{'inputs':[{'name':'a.mp4'},{'name':'a.mp4'}]},'export':[{'source':1}]}
        rows=originals.describe(data,[dict(asset,assetId=key)])
        self.assertFalse(rows[0].get('assetId'))
        self.assertEqual(rows[1]['shotIndexes'],[0])


    def test_supplement_and_manual_common_are_distinct(self):
        names=['primary.mp4','egg.mp4','tea.mp4']
        rows=[dict(slot=i,assetId=str(i)*64,name=name,**{'from':'素材库'}) for i,name in enumerate(names)]
        trace={'inputs':[{'name':n} for n in names[:2]],'added':names[2:]}
        record={'planning':trace,'originals':rows,'export':[{'source':0},{'source':2}]}
        history=originals.describe(record,[rows[0],rows[2]])
        self.assertEqual([s['supplement'] for s in history],[False,False,True])
        self.assertEqual([s['shotIndexes'] for s in history],[[0],[],[1]])
        self.assertFalse(originals.describe(dict(record,planning={}),[])[2]['supplement'])

    def test_no_cross_site_access(self):
        self.assertEqual(self.export(True)['state'],'ready')
        response=self.client.get(self.url+'0',headers={'Sec-Fetch-Site':'cross-site'})
        self.assertEqual(response.status_code,403)
        self.assertEqual(self.client.get(self.url+'0',headers={'Range':'bytes=0-1'}).content,b'fi')
