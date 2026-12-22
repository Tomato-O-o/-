import json
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import app
import library
import astra_review as review
import scene_tags


class AstraTests(unittest.TestCase):
    def test_browsing_groups_keep_specific_names_distinct(self):
        for name,group in [('黑胡椒酱','粮油调味'),('蒸肉米粉','粮油调味'),('米粉','米面主食'),
                           ('果味固体饮料','冲饮茶饮'),('芒果干','坚果与果干'),('新鲜芒果','果蔬生鲜'),
                           ('莓果软糖','零食糕点'),('混合礼盒','其他素材')]:
            self.assertEqual(review.group_for_product(name),group,name)

    def setUp(self):
        self.folder=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(library,'BASE',self.folder))
        self.key='a'*64
        self.row=dict(id=self.key,name='new.mp4',video=True,revision=1,indexState='ready',category='待确认',
                      archived=False,usage='运营授权',tags='',linked=False)
        self.points=[dict(start=float(i),end=float(i+1),time=i+.5) for i in range(3)]
        self.payload=dict(product='黄油',confidence='高',reason='特写',evidence=[1,2],
                          shots=[[1,['黄油','刀'],['切片']],[2,['黄油'],['搅拌']]])
        self.client=TestClient(app.app,base_url=app.URL)
        self.headers={'X-Local-Edit':'1'}

    def reply(self,**changes):
        return dict(model=review.MODEL,choices=[dict(message=dict(content=json.dumps(dict(self.payload,**changes))))])

    def test_aligned_shots_never_replace_manual_or_reviewed_labels(self):
        result=review.parse(self.reply(),self.points)
        row=dict(self.row,replaceSegments=True,checkedSegments=[dict(s,objects=['甄别'],actions=[]) for s in self.points],
                 shotEdits={'0':dict(objects=['鸡蛋'],actions=['打蛋'])},_astraShots=result['shots'])
        with patch('shot_index.get',return_value=([],[])):
            values=scene_tags.segments(row)
            self.assertEqual(values[0]['objects'],['鸡蛋'])
            self.assertEqual(values[1]['objects'],['甄别'])
            row.update(replaceSegments=False,checkedSegments=[])
            with patch('scene_tags._segments',return_value=self.points),patch('shot_index.path_for',return_value=Path(__file__)):
                self.assertEqual(scene_tags.segments(row)[1]['objects'],['黄油'])
                row['_astraShots'][1]['end']=1.98
                self.assertNotIn('astra',scene_tags.segments(row)[1])

    def test_invalid_or_weak_evidence(self):
        for changes in [dict(product='同款:123'),dict(product='已授权'),dict(confidence='中'),dict(evidence=[1,1])]:
            self.assertFalse(review.parse(self.reply(**changes),self.points)['strong'])
        for changes in [dict(evidence=[True]),dict(evidence=[4]),dict(shots=[[0,[],[]]]),dict(shots=[])]:
            with self.assertRaises(ValueError):
                review.parse(self.reply(**changes),self.points)
        with self.assertRaises(ValueError):
            review.parse(dict(self.reply(),model='other'),self.points)

    def test_opening_uses_real_zero_and_blank_frame_falls_back(self):
        from unittest.mock import Mock
        cap=Mock()
        blank=review.np.zeros((40,40,3),dtype=review.np.uint8)
        first=blank.copy()
        first[10:20]=255
        cap.read.side_effect=[(True,first),(True,blank),(True,first)]
        _,at=review.sample_frame(cap,self.points[0],True)
        self.assertEqual(at,0)
        points=[dict(self.points[0],sampleTime=at),self.points[1]]
        result=review.parse(self.reply(),points)
        self.assertEqual(result['evidence'],[0,1.5])
        self.assertEqual(result['shots'][0]['time'],.5)
        self.assertEqual(result['shots'][0]['sampleTime'],0)
        self.assertEqual(review.sample_frame(cap,self.points[0],True)[1],.5)

    def test_recipe_and_claims_remain_searchable_by_scene_only(self):
        review.enqueue(self.folder,[self.row],review.BATCH)
        job=review.claim(self.folder)
        review.reserve(self.folder,job)
        data=review.parse(self.reply(product='蒸鱼',reason='字幕提到蒸鱼，画面展示腌制和成品'),self.points)
        review.finish(self.folder,self.key,'recognized',result=data,tokens=25)
        status=review.status(self.folder)
        self.assertEqual(status['counts'],{'uncertain':1})
        self.assertEqual((status['tokens'],status['sent']),(25,1))
        item=review.decorate(dict(self.row),review.snapshot(self.folder,review.stamp(self.folder)))
        self.assertEqual(item['category'],'待确认')
        self.assertEqual(item['astra']['state'],'uncertain')
        self.assertTrue(item['astra']['note'])
        self.assertEqual(item['_astraShots'],data['shots'])
        self.assertFalse(review.product_warning(dict(data,reason='包装上标注蒸鱼，展示成品')))
        self.assertTrue(review.product_warning(dict(data,product='有机燕麦',reason='包装标有有机燕麦')))

    def test_cap_immutable_membership_and_pause(self):
        with self.assertRaises(ValueError):
            review.enqueue(self.folder,[self.row]*491,review.BATCH)
        self.assertEqual(review.enqueue(self.folder,[self.row]*3,review.BATCH),1)
        self.assertEqual(review.enqueue(self.folder,[dict(self.row,id='b'*64)],review.BATCH),0)
        job=review.claim(self.folder)
        review.pause(self.folder,True)
        self.assertFalse(review.reserve(self.folder,job))
        self.assertIsNone(review.claim(self.folder))
        review.pause(self.folder,False)
        job=review.claim(self.folder)
        with ThreadPoolExecutor(max_workers=4) as executor:
            sent=list(executor.map(lambda _:review.reserve(self.folder,job),range(8)))
        self.assertEqual(sum(sent),1)
        self.assertEqual(review.status(self.folder)['sent'],1)

    def test_snapshot_joins_without_persisting_sku_or_changing_manual_fields(self):
        review.enqueue(self.folder,[self.row],'manual')
        job=review.claim(self.folder)
        with patch('astra_review.check',return_value=self.row),patch('astra_review.sheet',return_value=('img',self.points)), \
             patch('astra_review.ask',return_value=self.reply()) as api:
            review.process(self.folder,job)
            self.assertIsNone(review.claim(self.folder))
            api.assert_called_once()
        records=review.snapshot(self.folder,review.stamp(self.folder))
        row=review.decorate(dict(self.row),records)
        self.assertEqual(library.product_tags(row),['黄油'])
        self.assertEqual(library.product_group(row),'')
        self.assertFalse(library.licensed(row))
        self.assertNotIn('_astraShots',library.public(row))
        fixed=dict(self.row,productOverride='核桃',category='核桃')
        self.assertEqual(review.decorate(fixed,records)['category'],'核桃')
        self.assertNotIn('_astraShots',fixed)

    def test_timeout_is_final_and_change_in_flight_is_not_applied(self):
        for n in range(2):
            item=dict(self.row,id=str(n)*64)
            review.enqueue(self.folder,[item],'manual')
            job=review.claim(self.folder)
            checks=[item,item,ValueError()]
            with patch('astra_review.check',side_effect=checks),patch('astra_review.sheet',return_value=('img',self.points)), \
                    patch('astra_review.ask',side_effect=[self.reply() if n else TimeoutError()]) as api:
                review.process(self.folder,job)
                api.assert_called_once()
            self.assertIsNone(review.claim(self.folder))
            self.assertEqual(review.enqueue(self.folder,[item],'manual'),0)
        self.assertEqual(review.status(self.folder)['counts'],{'unknown':1,'changed':1})

    def test_http408_finishes_one_job_but_does_not_block_unrequested_items(self):
        other=dict(self.row,id='b'*64)
        review.enqueue(self.folder,[self.row,other],review.BATCH)
        with patch('astra_review.check',return_value=self.row),patch('astra_review.sheet',return_value=('img',self.points)), \
                patch('astra_review.ask',side_effect=[ValueError('HTTP 408'),ValueError('模型限流或额度不足')]) as api:
            review.process(self.folder,review.claim(self.folder))
            self.assertFalse(review.status(self.folder)['paused'])
            job=review.claim(self.folder)
            self.assertEqual(job['key'],other['id'])
            review.process(self.folder,job)
            self.assertTrue(review.status(self.folder)['paused'])
            self.assertEqual(api.call_count,2)
            review.pause(self.folder,False)
            self.assertIsNone(review.claim(self.folder))

    def test_on_demand_only_and_restricted(self):
        url='/library/'+self.key+'/astra'
        with patch('library.entry',return_value=dict(self.row,astraAvailable=True)),patch('director.credential',return_value=True), \
                patch('astra_review.wake') as wake:
            self.assertEqual(self.client.post(url,json={'revision':1}).status_code,403)
            self.assertEqual(self.client.post(url,json={'revision':0},headers=self.headers).status_code,422)
            self.assertEqual(self.client.post(url,json={'revision':2},headers=self.headers).status_code,409)
            wake.assert_not_called()
            for _ in range(2):
                self.assertEqual(self.client.post(url,json={'revision':1},headers=self.headers).status_code,200)
            self.assertEqual(review.status(self.folder)['total'],1)
        for data in [dict(archived=True),dict(tags='未授权'),dict(productOverride='核桃'),dict(indexState='processing')]:
            with self.assertRaises(ValueError):
                review.enqueue(self.folder,[dict(self.row,**data)],'manual')

    def test_exact_title_is_not_swallowed_by_ingredient(self):
        for term,generic in [('白芝麻粉','芝麻'),('微波爆米花','爆米花'),('青皮鲜核桃','核桃')]:
            def item(name):
                return dict(self.row,category=name,products=[name],tags='已授权',bytes=30)
            with patch('library.rank',return_value=[(60,item(generic)),(46,item(term))]):
                spec=library.Search(goal='商品名：'+term+'，15秒',strict_sources=True,preview_fallback=True)
                self.assertEqual([x['category'] for x in library.select(spec)],[term])
                self.assertEqual(library.select(spec.model_copy(update={'goal':generic}))[0]['category'],generic)
