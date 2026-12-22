"""P2 picker contract, with isolated shop and source records."""
from concurrent.futures import ThreadPoolExecutor
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app
import library
import guanghe_review as review
import guanghe_stage as stage
import material_match as mm
import sku_match as sku
import sku_images as images
from engine import np


class Policy(unittest.TestCase):
    def test_picker_variant_and_form(self):
        import editorial
        import product_labels
        for title,expected in [('年货必囤！陈皮瓜子官方旗舰店新五香瓜子','陈皮瓜子'),
                               ('正宗上海葱油拌面酱家用拌面专用酱料','葱油拌面酱')]:
            target=sku.profile(title)
            self.assertEqual(target[1],expected)
            self.assertEqual(editorial.focus(expected+'，15秒，3:4'),expected)
            self.assertEqual(product_labels.bind({},title)['canonical_product'],expected)
        self.assertEqual(sku.profile('陈皮瓜子')[2],'带壳')
        self.assertEqual(sku.profile('葱油拌面酱')[2],'调味料')
        self.assertTrue(sku.form_conflict(dict(product_form='带壳',_beforeBinding=dict(product_form='去壳')),'带壳'))
        for sentence in ['这可不是普通的瓜子','不是一般的瓜子','这可不是普通的陈皮瓜子']:
            info=dict(speech=[dict(text=sentence)],screens=[],audio='ready',ocr='ready')
            self.assertFalse(editorial.source_profile(info,'瓜子' if '陈皮' not in sentence else '陈皮瓜子')['reason'])

    def test_variants_and_conflicts(self):
        for target,name,form,expected in [
                ('纸皮核桃','蜂蜜核桃仁','去皮',sku.BLOCK),
                ('薄皮核桃','核桃仁','去壳',sku.BLOCK),
                ('脱衣蜂蜜核桃仁','蜂蜜核桃仁','去皮',sku.HIGH),
                ('脱衣蜂蜜核桃仁','纸皮核桃','带壳',sku.BLOCK),
                ('脱衣蜂蜜核桃仁','椒盐核桃仁','去皮',sku.BLOCK),
                ('新疆纸皮核桃','青皮鲜核桃','鲜果',sku.BLOCK),
                ('蒜蓉辣椒酱','青辣椒酱','调味料',sku.BLOCK),
                ('蒜蓉辣椒酱','辣椒酱','调味料',sku.HIGH),
                ('桑叶苦瓜芹菜面条','苦瓜','未明确',sku.BLOCK),
                ('老坛酸菜调料包','面条','主食面条',sku.BLOCK),
                ('苹果干','苹果','鲜果',sku.BLOCK),
                ('纸皮核桃','','未明确',sku.WAIT)]:
            with self.subTest(target=target, name=name):
                self.assertEqual(sku.compare(dict(product_form=form),name,sku.profile(target))[0],expected)

    def test_url(self):
        for value in ('https://img.alicdn.com@localhost/p.jpg','http://img.alicdn.com/p.jpg',
                      'https://img.alicdn.com/p.jpg?key=1','https://127.0.0.1/p.jpg'):
            with self.assertRaises(ValidationError):
                review.Item(id='123456789',name='苹果',imageUrl=value)

    def test_visual_requires_agreement(self):
        item = dict(canonical_product='纸皮核桃',product_form='带壳',canonical_source='OCR')
        product = dict(id='1',name='新疆纸皮核桃',updated='2026-12-21')
        data = dict(state='待复核',usage='已授权')
        item.update(id='a'*64,indexState='ready')
        matcher = sku.Matcher('测试',{'1':product},'2026-12-21')
        vec = np.eye(1,768,dtype='float32')[0]
        high = np.stack([vec]*3)
        def tier():
            return matcher.classify(item,data,'1')[1]['tier']
        with patch.object(images,'frames',return_value=high):
            self.assertEqual(tier(),sku.HIGH)
            matcher.photos['1'] = vec
            self.assertEqual(tier(),sku.AUTO)
            item['canonical_source']='双视觉模型'
            self.assertEqual(tier(),sku.HIGH)
            item.update(canonical_source='OCR',product_form='去皮')
            self.assertEqual(tier(),sku.BLOCK)
            item['product_form']='带壳'
            data.update(state='暂缓',last=dict(action='暂缓'))
            self.assertEqual(tier(),sku.WAIT)
            data.update(state='待复核',last=None)
            matcher = sku.Matcher('测试',{'1':product,'2':dict(product,id='2')},'2026-12-21')
            matcher.photos['1']=vec
            self.assertEqual(tier(),sku.HIGH)
            matcher.photos['2']=vec
            self.assertEqual(tier(),sku.HIGH)
            matcher.photos['2']=np.roll(vec,1)
            self.assertEqual(tier(),sku.AUTO)
            matcher.single=False
            self.assertEqual(tier(),sku.HIGH)


class Batch(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(library,'BASE',base))
        self.enterContext(patch.object(stage,'DB',base/'shop.sqlite'))
        self.client = TestClient(app.app,base_url=app.URL,headers={'X-Local-Edit':'1'})
        self.addCleanup(self.client.close)
        self.item = dict(id='12345678900',name='新疆纸皮核桃')
        review.save_search(review.Search(shop='测试店',items=[self.item],term='核桃',version=0))
        self.media = {}
        for letter in 'abcdef0':
            key = letter*64
            folder = library.directory(key)
            folder.mkdir()
            (folder/'media.mp4').write_bytes(b'1234')
            self.media[key] = dict(id=key,video=True,name=letter+'.mp4',tags='已授权',revision=1,
                archived=False,extension='.mp4',bytes=4,category='核桃',indexState='ready',
                canonical_product='核桃',product_form='未明确',canonical_source='双视觉模型')
        self.enterContext(patch.object(library,'catalog',return_value=list(self.media.values())))
        self.enterContext(patch.object(library,'entry',side_effect=lambda key:self.media[key]))
        self.rows = self.sync()
        self.payload = dict(shop='测试店',itemId=self.item['id'],checked=True,
                            rows=[dict(id=r['id'],token=r['token']) for r in self.rows[:6]])

    def sync(self):
        res = self.client.post('/materials/sync',json=dict(shop='测试店',product=self.item))
        self.assertEqual(res.status_code,200,res.text[:160])
        return res.json()['rows']

    def send(self,**kwargs):
        return self.client.post('/materials/bind-batch',json={**self.payload,**kwargs}).status_code

    def test_limits_and_isolation(self):
        rows = self.payload['rows']
        for invalid in [[],rows+[rows[0]],[rows[0],rows[0]]]:
            self.assertEqual(self.send(rows=invalid),422)
        self.assertEqual(self.send(checked=False),422)
        self.assertEqual(self.send(shop='别家'),409)
        self.assertEqual(self.send(itemId='22222222222'),409)
        self.assertFalse(any(r['bound'] for r in self.sync()))

    def test_rollback_and_concurrent_replay(self):
        rows = self.payload['rows']
        self.assertEqual(self.send(rows=[rows[0],dict(rows[1],token='0'*64)]),409)
        self.assertFalse(any(r['bound'] for r in self.sync()))
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: self.send(), range(2))),[200,200])
        replay=self.client.post('/materials/bind-batch',json=self.payload)
        self.assertEqual(replay.status_code,200)
        self.assertEqual(replay.json()['skipped'],6)
        self.assertEqual(sum(r['state']=='人工绑定' for r in self.sync()),6)
        with review.database() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM material_audit').fetchone()[0],6)

    def test_conflict_even_with_current_token(self):
        self.media['a'*64].update(product_form='去皮',canonical_product='核桃仁')
        r=self.sync()[0]
        self.assertEqual(r['selectedMatch']['tier'],sku.BLOCK)
        self.assertEqual(self.send(rows=[dict(id=r['id'],token=r['token'])]),409)

    def test_visual_persistence_and_changed_frame(self):
        self.media['a'*64].update(product_form='带壳',canonical_product='纸皮核桃',canonical_source='OCR')
        self.item['imageUrl']='https://img.alicdn.com/imgextra/example.jpg'
        vec=np.eye(1,768,dtype='float32')[0]
        images.store(images.photo_path('测试店',self.item),vec)
        with patch.object(images,'frames',return_value=np.stack([vec]*3)):
            row=self.sync()[0]
            self.assertEqual(row['state'],sku.AUTO)
            self.assertEqual(mm.edit_links([self.media['a'*64]])[0],{'a'*64:self.item['id']})
        self.assertFalse(mm.edit_links([self.media['a'*64]])[0])
