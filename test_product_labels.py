import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import astra_review
import library
import material_match as match
import guanghe_review as review
import guanghe_stage as stage
import product_labels as labels


def clip(*screens, speech=''):
    return dict(ocr='ready', audio='ready', speech=[dict(text=speech)] if speech else [],
                screens=[dict(time=i+0.5,lines=[dict(text=t,top=.7,bottom=.8)]) for i,t in enumerate(screens)])


class LabelTest(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(library,'BASE',root))
        self.enterContext(patch.object(stage,'DB',root/'shop.sqlite'))
        self.row=dict(id='c'*64, name='unknown.mp4', revision=1, video=True, category='红枣',
                      categorySource='双模型推测', archived=False, tags='已授权', actions=['掰开展示'],
                      indexState='ready', extension='.mp4', bytes=4)
        self.high=dict(state='recognized',note='',revision=1,result=dict(product='芒果干',
                       confidence='高',strong=True,reason='包装标有芒果干', evidence=[1,2],shots=[]))
        self.info=clip('品名：纸皮核桃','纸皮核桃',speech='这款纸皮核桃')
        self.cached=self.enterContext(patch('clip_evidence.cached',return_value=self.info))

    def describe(self,record=None,**fields):
        return library.describe_video(dict(self.row,**fields),{self.row['id']:record} if record else {})

    def check(self,row,name,source,form):
        self.assertEqual((row['canonical_product'],row['canonical_source'],row['product_form']),(name,source,form))
        self.assertEqual(row['category'],name)
        self.assertEqual(library.product_tags(row)[0],name)
        self.assertEqual(row['actions'],['掰开展示'])
        self.assertEqual(row['tags'],'已授权')

    def test_high_confidence_is_not_blocked_or_overwritten(self):
        for origin in ['双模型推测','抽帧复核','抽帧存疑','包装复核','多片段推测']:
            with self.subTest(origin=origin):
                result=self.describe(self.high,categorySource=origin,reviewed=True,products=['红枣','瓜子'])
                self.check(result,'芒果干',labels.ASTRA,'果干')
                self.assertEqual(library.product_tags(result),['芒果干'])
                self.check(labels.fuse(result,self.info),'芒果干',labels.ASTRA,'果干')
                self.check(self.describe(categorySource=origin,reviewed=True,products=['红枣','瓜子']),
                           '纸皮核桃','OCR+口播','带壳')
        self.check(self.describe(self.high,productOverride='核桃仁'),'核桃仁','人工修正','去壳')
        self.assertEqual(self.row['category'],'红枣')

    def test_ocr_overrides_old_base_even_when_initially_marked_reviewed(self):
        for info in (clip('品名：芒果干'),clip('芒果干','芒果干'),clip(speech='今天介绍的是芒果干')):
            self.cached.return_value=info
            for origin in ('双模型推测','抽帧复核','多片段推测','证据不足'):
                with self.subTest(origin=origin,info=info):
                    result=self.describe(categorySource=origin,reviewed=True,products=['红枣'])
                    self.assertEqual(result['canonical_product'],'芒果干')
                    self.assertEqual(result['product_form'],'果干')
        self.cached.return_value=clip('这款芒果干',speech='这款芒果干')
        result=self.describe(self.high,categorySource='用户纠正')
        self.check(result,'红枣','用户纠正','未明确')

    def test_rejected_or_uncertain_astra_does_not_win(self):
        weak=dict(self.high,result=dict(self.high['result'],confidence='中',strong=False))
        for record in [weak,dict(self.high,state='uncertain'),dict(self.high,revision=2)]:
            self.check(self.describe(record),'纸皮核桃','OCR+口播','带壳')
        self.cached.return_value=clip('配料表：芒果干','少许芒果干',speech='这不是芒果干，加入少许芒果干')
        self.check(self.describe(),'红枣','双视觉模型','未明确')

    def test_action_is_not_a_product_prefix(self):
        for verb,product in [('下','面条'),('选','黄豆')]:
            text=verb+product
            self.cached.return_value=clip(text,text,text,product,speech=text)
            result=self.describe(category=product)
            self.assertEqual(result['canonical_product'],product)

    def test_explicit_names_and_forms(self):
        cases=[(clip('品名：草莓干'),'草莓干','OCR','果干'),
               (clip(speech='这款新鲜荔枝非常甜'),'新鲜荔枝','口播','鲜果'),
               (clip(speech='好吃的关键就是这包茶叶蛋调料'),'茶叶蛋调料','口播','调味料'),
               (clip('桂圆肉','莲子',speech='桂圆爆莲子夹心小零食'),'桂圆抱莲子','OCR+口播','夹心'),
               (clip('老坛酸菜调料','下入面条',speech='试试这款老坛酸菜调料，下入面条'),
                    '老坛酸菜调料','OCR+口播','调味料'),
               (clip('去皮蜂蜜核桃','完整的核桃仁',speech='脱衣蜂蜜核桃，精选纸皮核桃，物理去皮，保留核桃仁'),
                    '蜂蜜核桃仁','OCR+口播','去皮'),
               (clip('物理去皮','核桃仁','核桃仁',speech='物理去皮，新鲜核桃仁肉眼可见'),
                    '核桃仁','OCR+口播','去皮')]
        for info,name,source,form in cases:
            with self.subTest(name=name):
                self.cached.return_value=info
                result=self.describe(categorySource='抽帧复核',reviewed=True)
                self.check(result,name,source,form)
                self.assertNotIn('红枣',library.product_tags(result))
                if form=='调味料' and '酸菜' in name:
                    self.assertIn('面条',result['sceneProducts'])
                    self.assertNotIn('面条',library.product_tags(result))
                if form=='去皮':
                    self.assertNotIn('核桃',library.product_tags(result))

    def test_real_manual_decision_survives_new_evidence_but_not_release_or_source_change(self):
        key=self.row['id']
        folder=library.directory(key)
        folder.mkdir()
        (folder/'media.mp4').write_bytes(b'1234')
        (folder/'info.json').write_text(json.dumps(self.row),encoding='utf8')
        self.enterContext(patch.object(library,'indexed',return_value=({key:self.row},None)))
        records=self.enterContext(patch.object(astra_review,'snapshot',return_value={}))
        product=dict(id='1234567890123',name='新疆纸皮核桃')
        review.save_search(review.Search(shop='甲',version=0,term='核桃',items=[product]))
        def choose(row,action='人工绑定'):
            return match.decide(key,match.Decision(shop='甲',token=row['token'],action=action,
                    checked=True,itemId=product['id'] if action=='人工绑定' else '',reviewer='测试',note='核实包装'))
        def sync():
            return match.sync(match.PickerSync(shop='甲'))['rows'][0]
        saved=choose(sync())
        self.assertEqual(saved['canonical_source'],'人工绑定')
        records.return_value={key:self.high}
        self.cached.return_value=clip('品名：核桃仁')
        item=library.entry(key)
        self.check(item,'纸皮核桃','人工绑定','带壳')
        self.assertNotIn('_beforeBinding',library.public(item))
        self.assertEqual(library.catalog()[0]['canonical_source'],'人工绑定')
        self.assertEqual(sync()['bound'],product['id'])
        self.assertEqual(library.editing_group(item),product['id'])
        self.assertFalse(match.label_for_binding(dict(self.row,revision=2),saved['last']).get('_beforeBinding'))
        self.assertFalse(match.label_for_binding(self.row,dict(saved['last'],actorType='AI')).get('_beforeBinding'))
        released=choose(sync(),'解除')
        self.assertEqual(released['canonical_source'],labels.ASTRA)
        self.check(library.entry(key),'芒果干',labels.ASTRA,'果干')
        self.assertEqual(sync()['bound'],'')
