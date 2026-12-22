from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import app
import editorial
import intake_quality as iq
import library
import selling_evidence
import smart_pick
from engine import np
from test_editorial import source


class IntakeTests(unittest.TestCase):
    def test_crop_and_adjacent_samples(self):
        info=source('小米粥',['小米粥']*3)
        for s in info['screens']:
            s['lines']=[]
        q=dict(count=4,similar=0,soft=0)
        item=dict(id='a'*64,category='小米粥',width=720,height=960)
        with patch('intake_quality.frames',return_value=q):
            self.assertEqual(smart_pick.library_card(item,info)['intake']['stage'],'更适合3:4')
            item.update(width=1080,height=1920)
            self.assertEqual(smart_pick.library_card(item,info)['intake']['stage'],'竖屏候选')
            self.assertEqual(smart_pick.library_card(item,None)['intake']['stage'],'待复核')
            isolated=smart_pick.library_card(item,info,[(1,2)])
            self.assertEqual(isolated['adjacent'],1)
            self.assertEqual(isolated['intake']['stage'],'待复核')
            q['soft']=2
            self.assertEqual(smart_pick.library_card(item,info)['intake']['stage'],'待复核')

    def test_real_import_and_duplicate_keep_source(self):
        import hashlib
        from engine import ff
        with TemporaryDirectory() as tmp,patch.object(library,'BASE',Path(tmp)):
            path=Path(tmp)/'short.mp4'
            ff('-f','lavfi','-i','color=black:s=320x480:r=12','-t','1','-c:v','libx264',path)
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            first,is_new=library.import_file(path,path.name)
            self.assertTrue(is_new)
            self.assertEqual(first['importQuality']['soft'],4)
            self.assertEqual(first['importQuality']['similar'],3)
            self.assertNotIn('suitability',library.public(first))
            other,new=library.import_file(path,'same.mp4')
            self.assertFalse(new)
            self.assertEqual(other['id'],digest)
            self.assertEqual(path.read_bytes(),library.source(digest).read_bytes())

    def test_denied_no_text_cached(self):
        for tags,archived in [('禁用',False),('已授权',True)]:
            with patch('clip_evidence.cached') as cached:
                row=library.public(dict(id='e'*64,video=True,archived=archived,tags=tags))
                self.assertNotIn('suitability',row)
                cached.assert_not_called()

    def test_porridge_requires_category_voice_and_subtitle(self):
        tag=dict(state='retained',name='免炖小米粥',heard=True,frames=1)
        row=dict(video=True,category='免煮冲泡小米粥',categorySource='Astra 多帧核验',subtitleProduct=tag)
        self.assertIn('免炖小米粥',library.product_tags(row))
        for other in [dict(row,productOverride='小米粥'),dict(row,category='玉米粥'),
                      dict(row,subtitleProduct=dict(tag,heard=False)),dict(row,subtitleProduct=dict(tag,frames=0))]:
            self.assertNotIn('免炖小米粥',library.product_tags(other))
        self.assertIn('玉米',editorial.source_profile(source('直接下锅煮',['现磨玉米糁']),'小米粥')['reason'])

    def test_nut_flavour_does_not_override_peel(self):
        self.assertEqual(iq.form('核桃','人工脱壳原味核桃仁'),'')
        self.assertEqual(iq.form('核桃','没有去皮核桃仁'),'带皮')
        self.assertEqual(iq.form('核桃','原味去皮核桃仁和带皮核桃'),'形态冲突')
        data=[source(text) for text in ('原味核桃仁脱壳','原味核桃仁','原味去皮核桃仁')]
        scores=[(20,dict(id=str(i),name=str(i),category='核桃',tags='已授权')) for i in range(3)]
        with patch('clip_evidence.cached',side_effect=lambda k:data[int(k)]):
            for goal,expected in [('核桃',['0','1']),('去皮核桃仁',['2'])]:
                ranked,_=smart_pick.prioritize(scores,library.Search(goal=goal),'核桃',{})
                self.assertEqual([item['id'] for _,item in ranked],expected)
            with self.assertRaisesRegex(ValueError,'去皮状态'):
                smart_pick.prioritize(scores,library.Search(goal='带皮核桃仁'),'核桃',{})

    def test_clues_do_not_license_sales_claims(self):
        s=source('小米粥30秒冲好',['免炖小米粥','热水冲泡'])
        p=editorial.source_profile(s,'小米粥')
        fact=p['detailEvidence']
        self.assertEqual(fact['times'],[0,1])
        self.assertEqual(fact['via'],['原声','字幕'])
        self.assertIn('30秒',fact['sensitive'])
        self.assertTrue(selling_evidence.mismatch('30秒就能喝',p,{}))
        self.assertFalse(selling_evidence.mismatch('看看碗里的米粒',p,{}))
        self.assertEqual(iq.proof('椰蓉',source('椰蓉小方'))['role'],'配料应用')

    def test_incomplete_or_missing_thumbnails(self):
        with TemporaryDirectory() as tmp,patch.object(library,'BASE',Path(tmp)):
            self.assertEqual(iq.frames(dict(id='1'*64,samples=4))['count'],0)
            self.assertEqual(iq.frames(dict(id='../library',samples=4)),{})
            self.assertEqual(iq.measure([])['count'],0)
            self.assertEqual(iq.measure([np.zeros((224,224,3),np.uint8)])['similar'],0)


if __name__=='__main__':
    unittest.main()
