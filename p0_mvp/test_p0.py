"""Regression identifiers only. Run in a separate in-memory DB against the frozen pilot."""
from base import *
import unittest, io, contextlib, tempfile
from unittest.mock import patch
from contextlib import closing
from fastapi.testclient import TestClient
from pydantic import ValidationError
import server, indexer, search, groups, semantics as sem
from search import Query, Edit

class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records=manifest()
        cls.keys=read(SNAP/'试跑.json')
        cls.c=db(':memory:')
        indexer.init(cls.c,{k:cls.records[k] for k in cls.keys})
        with closing(db()) as live,cls.c:
            for k in cls.keys:
                r=live.execute('select * from asset where k=?',(k,)).fetchone()
                cls.c.execute('update asset set state=?,meta=? where k=?',(r['state'],r['meta'],k))
                cls.c.executemany('insert into event values(?,?,?,?,?,?,?,?,?,?,?)',
                                   live.execute('select * from event where k=?',(k,)))
        cls.pairs=groups.group(cls.c,cls.records)
    @classmethod
    def tearDownClass(cls):cls.c.close()
    def find(self,**kw):
        return search.search(self.c,Query(**kw))['items']

    def test_T01(self):
        meta=read(SNAP/'校验.json')
        self.assertEqual(len(meta['missing']),2)
        for k in meta['missing']:
            self.assertFalse(self.records[k]['oldIndex'])
            events=self.find(source=k)
            self.assertTrue(events)
            self.assertTrue(all(e['method']=='新抽帧' for e in events))
        with closing(db(':memory:')) as tmp:
            indexer.init(tmp,{k:self.records[k]})
            self.assertEqual(tmp.execute('select state from asset').fetchone()[0],'等待')
            with contextlib.redirect_stdout(io.StringIO()),patch.object(indexer,'build',side_effect=ValueError('模拟失败')),patch.object(indexer.traceback,'print_exc'):
                indexer.process(tmp,self.records[k])
            self.assertEqual(tmp.execute('select state from asset').fetchone()[0],'失败')
            self.assertFalse(tmp.execute('select count(*) from event').fetchone()[0])

    def test_T02(self):
        diff=read(SNAP/'旧区间差异.json')
        self.assertEqual(len(diff),21)
        for d in diff:
            q=d['old'];a,b=round(q['start']*1000),round(q['end']*1000)
            row=self.c.execute('select * from event where k=? and start=? and stop=?',(d['id'],a,b)).fetchone()
            self.assertIsNotNone(row)
            e=json.loads(row['record'])
            self.assertTrue(a<=e['at']<b)
            for name,raw in [('objects','rawObjects'),('actions','rawActions')]:self.assertEqual(q[name],e[raw])
            for name in ('vis','txt'):self.assertEqual(len(indexer.unpack(row[name])),512)

    def test_T03(self):
        self.assertFalse(any(e['start']<4167 and e['end']>2083 for e in self.find(source='147739',action='磕蛋入碗')))
        self.assertNotEqual(sem.norm('打蛋'),sem.norm('打入鸡蛋'))

    def test_T04(self):
        hits=[e for e in self.find(source='d707fa') if 8100<=e['start']<10700]
        hits.sort(key=lambda e:e['start'])
        self.assertEqual([e['actions'][0] for e in hits],['鸡蛋入碗','加盐','搅拌'])
        self.assertEqual([x['end'] for x in hits[:-1]],[x['start'] for x in hits[1:]])

    def test_T05(self):
        for term in ('打鸡蛋','打入鸡蛋','鸡蛋入碗'):
            hits=self.find(q=term,subject='玻璃碗')
            self.assertTrue({'3dc73954','018960f8'}<={e['k'][:8] for e in hits})
        hits=self.find(action='鸡蛋入碗',subject='玻璃碗',low=2000,high=4000)
        self.assertIn('3dc73954',{e['k'][:8] for e in hits})
        self.assertNotIn('018960f8',{e['k'][:8] for e in hits})

    def test_T06(self):
        hits=[e for e in self.find(duplicate=True) if e['start']==16900 and e['k'][:8] in ('f9bde53b','0a931685')]
        self.assertEqual(len(hits),2)
        self.assertEqual(hits[0]['grp'],hits[1]['grp'])
        self.assertTrue(all(e['conflict'] for e in hits))

    def test_T07(self):
        self.assertIn('3:4',sem.fit(720,960))
        self.assertNotIn('9:16',sem.fit(720,960))
        self.assertTrue(self.find(ratio='3:4',source='147739a1'))
        self.assertFalse(self.find(ratio='9:16',source='147739a1'))

    def test_T08(self):
        for ms in (1999,2000,4000,4001):
            self.assertEqual(search.matches(dict(start=0,end=ms,duration=ms),Query(low=2000,high=4000)),ms in (2000,4000))
        for kw in (dict(low=-1),dict(low=8,high=2),dict(high=0),dict(high=600001)):
            with self.assertRaises(ValidationError):Query(**kw)
        for row in self.c.execute('select start,stop,meta,record from event join asset using(k)'):
            self.assertTrue(0<=row[0]<row[1]<=json.loads(row[2])['ms'])
            self.assertTrue(all(row[0]<=u<v<=row[1] for u,v in json.loads(row[3])['safe']))

    def test_T09(self):
        with self.assertRaises(ValidationError): Query(shop='other')
        client=TestClient(server.app,base_url=server.ORIGIN)
        self.assertEqual(client.post('/search',json={}).status_code,403)
        client.get('/')
        self.assertEqual(client.get('/play/'+self.keys[0],headers={'Origin':'https://invalid.example'}).status_code,403)
        with patch.object(search,'permitted',return_value=False):
            self.assertFalse(self.find())
            self.assertEqual(client.get('/play/'+self.keys[0]).status_code,403)
        r=self.records[self.keys[0]]
        old=self.c.execute('select count(*) from event').fetchone()[0]
        with patch.object(indexer,'build',side_effect=AssertionError):
            indexer.process(self.c,r)
        self.assertEqual(old,self.c.execute('select count(*) from event').fetchone()[0])
        e=self.find(source=self.keys[0])[0]
        spec=Edit(id=e['id'],revision=e['rev'],objects='测试主体',actions='倾倒')
        original=self.c.execute('select txt from event where id=?',(e['id'],)).fetchone()[0]
        search.correct(self.c,spec)
        with self.assertRaises(RuntimeError):search.correct(self.c,spec)
        self.assertNotEqual(original,self.c.execute('select txt from event where id=?',(e['id'],)).fetchone()[0])
        self.assertEqual(self.find(subject='测试主体',action='倒入')[0]['id'],e['id'])
        with patch.object(search,'text_vec',side_effect=OSError()):
            with self.assertRaises(OSError):search.correct(self.c,spec.model_copy(update={'revision':2}))
        self.assertEqual(self.c.execute('select count(*) from history').fetchone()[0],1)

    def test_T10(self):
        info=dict(audio='silent',ocr='ready',speech=[],screens=[])
        self.assertEqual(sem.channels(info),['不适用','不适用'])
        self.assertEqual(sem.channels(dict(info,audio='ready',speech=[dict(text='口播')])),['有效','不适用'])
        with self.assertRaises(ValueError):sem.channels(dict(info,ocr='failed'))
        with self.assertRaises(ValueError):indexer.unpack(bytes(1024))
        with self.assertRaises(ValueError):indexer.unpack(bytes(500))
        real=[read(HOME/'文字'/(k+'.json')) for k in self.keys]
        self.assertTrue(any(sem.channels(q)[0]=='有效' for q in real))
        self.assertTrue(any(sem.channels(q)[1]=='有效' for q in real))
        self.assertTrue(any(sem.channels(q)==['有效','不适用'] for q in real))
        import engine, clip_evidence
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'silent.mp4'
            src=media_path(self.records[self.keys[0]])
            engine.ff('-i',str(src),'-t','1.2','-an','-c:v','copy',str(path))
            self.assertEqual(clip_evidence.transcribe(path),('silent',[]))
        k=self.keys[0]
        # A corrupt text vector must fail the same reader as search.
        row=self.c.execute('select id,txt from event where k=? limit 1',(k,)).fetchone()
        self.c.execute('update event set txt=? where id=?',(b'broken',row[0]))
        with self.assertRaises(ValueError):self.find(q='厨房',source=k)
        self.c.execute('update event set txt=? where id=?',(row[1],row[0]))
        self.find(q='厨房',source=k)

if __name__=='__main__':unittest.main(verbosity=2)
