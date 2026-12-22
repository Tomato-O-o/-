import unittest
from copy import deepcopy

import app
import motion_batch
import product_motion as m
import subject_audit


def scene(i,kind,slot):
    return dict(assetId=str(slot),source=slot,start=i*3,end=i*3+2.5,length=2.5,anchor=i*3+1.25,
                fingerprint=['0000000000000000','ffffffffffffffff','ffffffff00000000','00000000ffffffff'][i],
                crop=dict(left=0,right=1,top=0,bottom=.8),coverZoom=1.2,
                proof=dict(focus='酸枣面',seen=True,heard=True,complete=True),
                observed=dict(votes=[kind]*3,focus=200,delta=[11,17],ranks={kind:20,'无关':15}))


class MotionTests(unittest.TestCase):
    def test_identity_and_quality(self):
        row=scene(0,'块状',1)
        self.assertFalse(m.decide(row,'酸枣面'))
        self.assertTrue(m.decide(row,'苹果干'))
        for change in [dict(promo=True),dict(overlay=1),dict(coverZoom=1.56),dict(length=.1),
                       dict(proof={}),dict(observed={})]:
            self.assertTrue(m.decide({**row,**change},'酸枣面'))
        for update in [dict(focus=31),dict(delta=[0,1]),dict(votes=['块状','人物','块状']),
                       dict(votes=['人物','人物','块状']),dict(ranks={'块状':20,'无关':19.8})]:
            self.assertTrue(m.decide(dict(row,observed={**row['observed'],**update}),'酸枣面'))
        for tag in ['包装','人物','空镜','广告','果片']:
            self.assertTrue(m.decide(scene(0,tag,1),'酸枣面'))

    def test_order_and_reuse(self):
        data=[scene(0,'块状',0),scene(1,'取粉',0),scene(2,'加水',1),scene(3,'汤色',1)]
        choices=m.candidates(deepcopy(data),'酸枣面',{})
        chosen,seconds=m.sequence(choices,15)
        self.assertTrue(5<=seconds<=15)
        self.assertEqual({x['source'] for x in chosen},{0,1})
        self.assertEqual([x['visualDetail']['stage'] for x in chosen],[0,2,3,4])
        self.assertEqual(m.sequence([x for x in choices if x['source']==0],15),([],0))
        used={k:[(0,20)] for k in ('0','1')}
        self.assertEqual(m.sequence(m.candidates(data,'酸枣面',used),15),([],0))

    def test_untrusted_product_never_binds(self):
        rows=[dict(category='苹果干',held=False,state='待复核',code='',options=['aa','bb'],
                   原尺寸试算=dict(seconds=15)) for _ in range(2)]
        scan=dict(records=rows,products={'aa':dict(name='鲜苹果干'),'bb':dict(name='洗发水')})
        self.assertEqual(list(motion_batch.plans(scan)),[('苹果干','',rows,['aa'])])
        rows[0]['held']=True
        self.assertFalse(list(motion_batch.plans(scan)))
        rows[0]['held']=False
        rows[0]['options']=['bb']
        self.assertFalse(list(motion_batch.plans(scan)))

    def test_subtitle_edge(self):
        box=dict(top=0,bottom=1)
        self.assertEqual(m.lower_caption(box,[dict(text='原片字幕',top=.7,bottom=.75)])['bottom'],.684)
        self.assertEqual(m.lower_caption(box,[dict(text='正常商标',top=.4,bottom=.46)]),box)
        self.assertEqual(m.lower_caption(dict(top=0,bottom=.66),[dict(text='旧字幕',top=.7,bottom=.75)])['bottom'],.66)

    def test_category_evidence(self):
        prediction=('西兰花',True,3,{'西兰花'})
        self.assertIn('分歧',subject_audit.category_review({'category':'芝麻盐'},prediction,[],[])[1])
        self.assertIn('待核对',subject_audit.category_review({'category':'西兰花'},prediction,[],[])[1])
        self.assertIn('候选标题',subject_audit.category_review({'category':'西兰花'},prediction,['西兰花'],['西兰花'])[1])

    def test_copy_requires_real_details(self):
        self.assertIsNone(m.copy_for('苹果干',[]))
        self.assertIsNone(m.copy_for('苹果干',[dict(description='未知'),dict(description='果片边缘')]))
        copy=m.copy_for('苹果干',[dict(description='果片边缘'),dict(description='果片纹理')])
        self.assertIn('果片纹理',copy['description'])
        self.assertNotIn('产地',copy['description'])


if __name__ == '__main__':
    unittest.main()
