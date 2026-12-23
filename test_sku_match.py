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


def distinct_views(case, item):
    """Write independent sample images into an isolated test library."""
    from PIL import Image

    if not getattr(case, '_sample_root', None):
        case._sample_root = Path(case.enterContext(tempfile.TemporaryDirectory()))
        case.enterContext(patch.object(library, 'BASE', case._sample_root))
        case.enterContext(patch.object(stage, 'DB', case._sample_root/'shop.sqlite'))
    item.setdefault('id', 'b' * 64)
    item.update(samples=4, video=True, bytes=4)
    folder = library.directory(item['id'])
    folder.mkdir(exist_ok=True)
    for i in range(4):
        y, x = np.indices((144,144))
        pixels = np.stack((x+i*27, y+i*13, (x+y)//2), axis=-1)
        Image.fromarray(pixels.astype('uint8')).save(folder / f'{i}.jpg')


def independent_pair(vec):
    return np.stack([vec, .8*vec + .6*np.roll(vec, 1)])


class SubjectEvidence(unittest.TestCase):
    def setUp(self):
        self.item = dict(category='灯具', canonical_source='画面识别', name='sample.mp4',
                         tags='已授权', revision=1, indexState='ready', archived=False)
        distinct_views(self, self.item)
        self.product = dict(id='1', name='蓝色包装台灯', updated='2026-12-22')
        self.matcher = sku.Matcher('隔离', {'1':self.product}, '2026-12-22')
        self.vec = np.eye(1,768,dtype='float32')[0]
        self.matcher.photos['1'] = self.vec
        self.matcher.indexed = {self.item['id']: independent_pair(self.vec)}
        self.row = dict(state='待复核', usage='已授权')

    def selected(self):
        return self.matcher.classify(self.item, self.row, '1')[1]

    def compatible(self):
        import related_preview
        return related_preview.compatible(self.item, set(), self.matcher.targets['1'],
                                          self.matcher.photos.get('1'), self.matcher.indexed)

    def test_coarse_label_requires_exact_reference_and_another_view(self):
        self.assertEqual(self.matcher.targets['1'][1], '台灯')
        self.assertEqual(self.compatible(), (1, .8))
        self.assertEqual(self.selected()['tier'], sku.HIGH)
        self.assertFalse(self.selected()['strong'])
        self.matcher.photos['1'] = .96*self.vec + .28*np.roll(self.vec, 2)
        self.assertIsNone(self.compatible())
        self.assertEqual(self.selected()['tier'], sku.WAIT)
        self.matcher.photos.clear()
        self.assertIsNone(self.compatible())
        self.assertEqual(self.selected()['tier'], sku.WAIT)

    def test_photo_does_not_override_conflict_or_veto(self):
        self.item['canonical_evidence'] = ['红色包装']
        self.assertIsNone(self.compatible())
        self.assertEqual(self.selected()['tier'], sku.BLOCK)
        self.item['canonical_evidence'] = []
        self.row.update(last=dict(evidence=dict(candidate='1', verdict='候选不符'), note='款式不同'))
        self.assertEqual(self.selected()['tier'], sku.BLOCK)
        self.row.clear()
        self.row.update(state='暂缓', usage='已授权')
        self.assertEqual(self.selected()['tier'], sku.WAIT)
        self.item['archived'] = True
        self.assertIsNone(self.compatible())

    def test_two_equal_numbers_are_not_two_pictures(self):
        other = np.roll(self.vec, 1)
        def compare(*frames):
            return images.independent_scores(np.stack(frames), self.vec, (0,1,2))
        repeated = .50362*self.vec + np.sqrt(1-.50362**2)*other
        self.assertIsNone(compare(repeated, repeated, repeated))
        self.assertIsNone(compare(self.vec, .99999*self.vec+.004*other))
        self.assertIsNone(compare(self.vec, self.vec*np.nan, other*0))
        self.assertEqual(compare(.8*self.vec+.6*other, .8*self.vec-.6*other), (.8,.8))

    def test_ocr_without_a_visual_identity_cannot_start_a_cut(self):
        import scene_mix
        import stock_plan
        self.item.update(category='台灯', canonical_source='OCR', canonical_evidence=['台灯']*3)
        self.matcher.photos.clear()
        self.assertIsNone(self.compatible())
        self.assertFalse(scene_mix.matches(self.item, self.matcher.targets['1'], True))
        self.assertFalse(stock_plan.eligible(self.item, {}, set()))
        self.assertEqual(self.selected()['tier'], sku.WAIT)
        self.item.update(_beforeBinding=dict(self.item), canonical_source='人工绑定')
        self.row.update(state='人工绑定', bound='1')
        self.assertEqual(self.selected()['tier'], sku.WAIT)

    def test_black_title_duplicate_and_missing_samples_fail_even_with_vectors(self):
        from PIL import Image, ImageDraw
        import editorial
        import stock_plan
        folder = library.directory(self.item['id'])
        rgb = (folder/'0.jpg').read_bytes()
        self.item.update(category='台灯', canonical_source='OCR', canonical_evidence=['台灯'])
        for kind in ('black','text','same','missing'):
            with self.subTest(kind=kind):
                for i in images.VIEW_IDS:
                    path = folder / f'{i}.jpg'
                    if kind == 'missing':
                        path.unlink()
                    elif kind == 'same':
                        path.write_bytes(rgb)
                    else:
                        image = Image.new('RGB',(320,240))
                        if kind == 'text':
                            ImageDraw.Draw(image).text((15+i*12, 50), 'Desk Lamp', fill='white')
                        image.save(path)
                self.assertLess(len(images.usable_views(self.item)), 2)
                self.assertEqual(self.selected()['tier'], sku.WAIT)
                self.assertIsNone(self.compatible())
                self.assertFalse(stock_plan.eligible(self.item, {}, set()))
                self.assertTrue(sku.upload_problem([self.item], '台灯'))
                self.assertTrue(editorial.source_profile(
                    dict(speech=[], screens=[]), '台灯', canonical_product='台灯', item=self.item)['reason'])

    def test_variant_support_unknown_and_contradiction(self):
        query = sku.product_query.parse("紫色豆粒")
        for evidence, state in [("紫豆粒", "supported"), ("豆粒", "unknown"),
                                ("黑色豆粒", "conflict"), ("黑豆粒紫豆粒", "conflict")]:
            self.assertEqual(query.variant_state("豆粒", evidence), state)
        query = sku.product_query.parse("香草味饼干")
        self.assertEqual(query.variant_state("饼干", "原味饼干"), "conflict")
        self.assertEqual(query.variant_state("饼干", "饼干"), "unknown")

    def test_proven_short_name_still_respects_shell_and_form(self):
        target = sku.profile("核桃仁")
        self.assertTrue(sku.short_subject("核桃", target))
        self.assertTrue(sku.variant_problem({"product_form": "带壳"}, target,
                                            visual_label="核桃仁"))
        self.assertFalse(sku.short_subject("核桃", sku.profile("核桃糕")))
        self.assertFalse(sku.short_subject("黄豆", sku.profile("黑豆")))

    def test_synonym_is_only_used_for_matching(self):
        for source, canonical in [('松花蛋','皮蛋'), ('龙眼','桂圆')]:
            row = dict(canonical_product=source)
            self.assertEqual(sku.known(row), canonical)
            self.assertTrue(sku.same_subject(source, canonical))
            self.assertEqual(row['canonical_product'], source)

    def test_use_abbreviation_must_preserve_flavour_and_form(self):
        self.assertTrue(sku.same_subject('芝麻酱', '芝麻拌饭酱'))
        for other in ('芝麻拌面酱', '蒜香拌饭酱', '芝麻拌饭粉'):
            self.assertFalse(sku.same_subject(other, '芝麻拌饭酱'))
        self.assertEqual(sku.profile('4色豆')[1], '四色豆')
        self.assertTrue(sku.variant_problem(dict(category='四色豆', canonical_source='OCR',
                                               canonical_evidence=['四色豆包装，单一品种']),
                                            sku.profile('4色豆')))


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
        distinct_views(self, item)
        high = independent_pair(vec)
        def tier():
            return matcher.classify(item,data,'1')[1]['tier']
        with patch.object(images,'frames',return_value=high):
            self.assertEqual(tier(),sku.WAIT)
            item['_visualProduct']='纸皮核桃'
            self.assertEqual(tier(),sku.HIGH)
            matcher.photos['1'] = vec
            with patch.object(images, 'frames', return_value=np.stack([vec]*3)):
                self.assertEqual(tier(),sku.WAIT)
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
        self._sample_root = base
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
            distinct_views(self, self.media[key])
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

    def test_less_specific_label_cannot_bypass_picker_by_batch(self):
        self.assertTrue(all(row['selectedMatch']['tier']==sku.BLOCK for row in self.rows))
        self.assertEqual(self.send(),409)
        self.assertFalse(any(r['bound'] for r in self.sync()))

    def test_rollback_and_concurrent_replay(self):
        for item in self.media.values():
            item.update(canonical_product='纸皮核桃',product_form='带壳')
        self.payload['rows'] = [{'id': r['id'], 'token': r['token']} for r in self.sync()[:6]]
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
        with patch.object(images,'frames',return_value=independent_pair(vec)):
            row=self.sync()[0]
            self.assertEqual(row['state'],sku.AUTO)
            self.assertEqual(mm.edit_links([self.media['a'*64]])[0],{'a'*64:self.item['id']})
        self.assertFalse(mm.edit_links([self.media['a'*64]])[0])
