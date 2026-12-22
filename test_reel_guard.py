from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import reel_guard as guard
from engine import np


def row(src,at,**extra):
    r=dict(source=src,assetId=str(src)*64,anchor=at,start=at-1,end=at+1,length=2,
           proof=dict(focus='芝麻',feature='颗粒外观'),visualProof=dict(topic='颗粒外观',supported=True),
           takeQuality=dict(low=7,change=20,median=9,hold=0),guarded=True,coverZoom=2,hdCandidate=False,trialFraction=0)
    return dict(r,**extra)


class ReelChecks(unittest.TestCase):
    def test_union_and_clip(self):
        spans=[(5,7),(1,3),(2,4),(7,8),(5,7)]
        self.assertEqual(guard.merge(spans),[(1,4),(5,8)])
        self.assertEqual(list(guard.unused(2,7,spans)),[(4,5)])
        self.assertEqual(guard.covered(2,7,spans),.8)
        self.assertEqual(guard.covered(2,3.5,spans),1)
        self.assertEqual(guard.covered(9,10,spans),0)
        self.assertEqual(guard.covered(6,6,spans),0)

    def test_trial_snapshot_and_real_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            key='a'*64
            source=root/'trial.json'
            source.write_text(json.dumps([dict(ranges=[[key,1,3],['b'*64,0,4]])]),'utf8')
            movie=root/('成片-20261219-113002-'+'f'*32+'.mp4')
            movie.with_suffix('.sources.json').write_text(json.dumps([dict(assetId=key,inPoint=2,outPoint=5)]),'utf8')
            with patch.object(guard,'ARCHIVE',source):
                self.assertEqual(guard.references(root,{key}),{key:[(1,3)]})
                movie.touch()
                self.assertEqual(guard.references(root,{key}),{key:[(1,5)]})
                source.write_text('not json','utf8')
                with self.assertRaises(ValueError):
                    guard.references(root,{key})

    def test_bad_ranges(self):
        for interval in [['abc',0,1],['a'*64,1,1],['a'*64,False,4],['a'*64,0,float('inf')]]:
            self.assertFalse(guard.validated(interval))

    def test_view_and_order_are_not_identity(self):
        first=row(0,3)
        after=row(0,5,previousContext=3,visualProof=dict(matchedPoints=30))
        rows=[first,after,row(1,8),row(0,1)]
        result=guard.measure(rows,[dict(inPoint=r['start'],outPoint=r['end']) for r in rows])
        self.assertEqual(result['reverse'],[4])
        self.assertEqual(result['matched'],[2])
        self.assertEqual(result['changes'],[3,4])
        self.assertIn('待核对',result['identity'])
        self.assertFalse(guard.measure(rows[:2],[dict(inPoint=2,outPoint=3),dict(inPoint=4,outPoint=6)])['matched'])

    def test_conflicting_style(self):
        rows=[row(0,1),row(1,2)]
        sources=[dict(sku='A'),dict(sku='A')]
        self.assertEqual(guard.identity_check(rows,sources),('同款登记一致',[]))
        rows[0]['proof']['detailEvidence']=dict(form='带皮')
        rows[1]['proof']['detailEvidence']=dict(form='去皮')
        self.assertIn('去皮状态',guard.identity_check(rows,sources)[1])
        sources[1]['sku']='B'
        self.assertIn('同款登记',guard.identity_check(rows,sources)[1])

    def test_spatial_checks(self):
        rng=np.random.default_rng(12)
        a=rng.integers(0,256,size=(224,224,3),dtype=np.uint8)
        self.assertTrue(guard.shared_view(a,np.roll(a,2,axis=0)))
        self.assertFalse(guard.shared_view(a,np.roll(a,42,axis=0)))
        self.assertFalse(guard.shared_view(a,np.zeros_like(a)))

    def test_keep_manual_and_specific_requirements(self):
        for r in (row(1,1,verified=True),row(1,1,allowed=dict(start=1,end=2))):
            self.assertIsNone(guard.prepare([r],[],(1080,1920),'芝麻',Path('.'),{}))
        self.assertIsNone(guard.prepare([row(1,1)],[],(1080,1920),'芝麻，指定步骤',Path('.'),{}))

    def test_choose_adjacent_new_macros_in_one_source(self):
        one=row(1,5,trialFraction=1)
        pool=[one]+[row(2,t,freshChecks=[4,4,4]) for t in (12,14,27)]
        self.assertEqual([r['anchor'] for r in guard.guided(pool,[one],'芝麻')],[5,12,14])
        self.assertEqual(guard.guided(pool,[one],'芝麻15秒'),[one])
        pool[2]['submittedFraction']=1
        pool[3]['takeQuality']['border']='底部'
        self.assertEqual(guard.guided(pool,[one],'芝麻'),[one])

    def test_large_zoom_and_reuse_block(self):
        rows=[row(1,2),row(1,4)]
        sources=[dict(start=i*2,end=i*2+2,inPoint=r['start'],outPoint=r['end'],picture=dict(zoom=1.55+i*.01))
                 for i,r in enumerate(rows)]
        report=dict(problems=[],warnings=[])
        with patch.object(guard,'references',return_value={rows[0]['assetId']:[(0,4)]}):
            guard.audit(report,rows,sources,dict(inventory=rows),Path('.'))
        self.assertEqual(report['continuity']['clear'],[1])
        self.assertEqual(report['continuity']['freshSeconds'],1)
        self.assertTrue(any('试剪' in p for p in report['problems']))
