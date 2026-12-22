import unittest

from source_identity import match, product_term


class IdentityTests(unittest.TestCase):
    def test_product_forms(self):
        cases = [('新疆空心山楂球山楂干官方旗舰店独立小包装无核果脯孕妇年货礼盒', '山楂球'),
                 ('锦大手工花生牛轧糖500g独立包装', '牛轧糖'), ('黑芝麻糊', '黑芝麻糊'),
                 ('正宗花生酱', '花生酱'), ('荔枝干', '荔枝干'), ('草莓冻干', '草莓冻干')]
        for title, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(product_term(title), expected)

    def check(self, target, category, line, title='', labels=None, origin='双模型推测'):
        item = dict(name='1.mp4',category=category,categorySource=origin)
        info = dict(speech=[dict(text=line)],screens=[dict(lines=[dict(text=line)])])
        return match(item,labels or [category],title or target,target,info)

    def test_no_visual_or_ingredient_fallback(self):
        for category in ('香肠','板栗','荔枝','腊肠','山楂片','山楂糖醋调味料','山楂','红枣'):
            self.assertIsNone(self.check('山楂球',category,'这里是'+category))
        self.assertIsNone(self.check('牛轧糖','奶粉','这个奶粉适合做牛轧糖'))
        self.assertIsNone(self.check('奶粉','馒头','全家爱吃的奶枣，外面是一层厚厚的奶粉'))
        self.assertIsNone(self.check('爆米花','黄油','做爆米花用的黄油',labels=['黄油','爆米花'],origin='用户纠正'))
        self.assertIsNone(self.check('山楂球','山楂球','这款实心山楂球','空心山楂球'))
        self.assertIsNone(self.check('荔枝','荔枝','妃子笑荔枝干'))

    def test_credible_evidence_and_uncertainty(self):
        self.assertTrue(self.check('山楂球','山楂球','这是空心山楂球')['trial'])
        self.assertFalse(self.check('山楂球','待确认','这款山楂球真好吃')['trial'])
        self.assertFalse(self.check('荔枝干','荔枝','这一款是妃子笑荔枝干')['trial'])
        self.assertTrue(self.check('牛轧糖','牛轧糖','这是锦大花生牛轧糖')['trial'])
        self.assertIsNone(self.check('牛轧糖','牛轧糖',''))

    def test_form_and_ingredient_exclusions(self):
        self.assertEqual(product_term('新疆纸皮核桃薄皮核桃干果'), '纸皮核桃')
        for category, text in [('核桃','精选纸皮核桃做成蜂蜜核桃仁'), ('鲜核桃','湿鲜核桃'),
                               ('月饼','五仁月饼配料含核桃'), ('芝麻糊','核桃和黑芝麻')]:
            self.assertIsNone(self.check('纸皮核桃',category,text))
        self.assertTrue(self.check('纸皮核桃','核桃','这款薄皮核桃')['trial'])
        self.assertEqual(product_term('鲜香蒜蓉酱家用蒜泥辣椒酱剁椒'), '蒜蓉辣椒酱')
        self.assertFalse(self.check('蒜蓉辣椒酱','辣椒酱','')['trial'])
        self.assertIsNone(self.check('蒜蓉辣椒酱','青辣椒酱','青辣椒酱'))
        self.assertIsNone(self.check('红枣','红枣','手工桂圆爆莲子',origin='抽帧复核'))

    def test_subtitle_promotion_keeps_scene_and_honors_manual_labels(self):
        import source_identity,library
        for old,new,speech,screen in [
            ('红枣','桂圆抱莲子','特别好吃的桂圆爆莲子','厚实的桂圆肉包着莲子'),
            ('面条','老坛酸菜调料','试试这款老坛酸菜调料，再放面条','老坛酸菜调料，加面条')]:
            info=dict(speech=[dict(text=speech)], screens=[dict(lines=[dict(text=screen)])])
            base=dict(video=True,category=old,categorySource='抽帧复核',products=[old])
            row=base.copy()
            source_identity.reconcile(row,info)
            self.assertEqual(row['category'],new)
            self.assertNotIn(old,library.product_tags(row))
            if old=='面条':
                self.assertIn('面条',row['sceneProducts'])
                self.assertIn('酸菜',library.product_tags(row))
            for fixed in [dict(productOverride=True),dict(tags='同款:123'),dict(categorySource='用户纠正')]:
                row=dict(base,**fixed)
                source_identity.reconcile(row,info)
                self.assertEqual(row['category'],old)
            source_identity.reconcile(base,dict(info,screens=[]))
            self.assertEqual(base['category'],old)
