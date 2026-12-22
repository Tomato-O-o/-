import json
import unittest
from unittest.mock import patch

from engine import np
from matching import Candidate
from planner import Request, instructions
import selling


class SellingTest(unittest.TestCase):
    def setUp(self):
        self.request=Request(prompt='推荐的视频',placement='feed',visual=True,seconds=18,
                             names=['私密商品.jpg','演示.mp4'])
        self.spec=instructions(self.request)[0]
        self.frames=[Candidate(0,0,None,0,None),Candidate(1,0,1.75,3.5,None,'内部字幕',0,.79),
                     Candidate(1,1,5.5,4,None,'按一下就能开盖')]
        self.items={1:[1,'图','杯子水壶','提手'],2:[2,3.5,'伸手拿着水壶','提手'],
                    3:[2,4,'杯子水壶','开盖']}
        self.study=selling.Analysis(product='【品名】',buyer='通勤族',problem='手里还有东西怎么喝水',
                                    benefit='单手开盖',proof=[3],missing='')
        self.script=selling.Script(prompt='上班路上一手开盖',shots=[
            selling.Cut(id=2,role='提问',line='腾不出手？',seconds=2),
            selling.Cut(id=3,role='证明',line='一按就开。',seconds=3)])

    def test_popcorn_shots_use_product_vocabulary_or_neutral_framing(self):
        scores=np.zeros((len(selling.PRODUCT_VIEWS['爆米花']),2))
        scores[4,0]=40
        scores[5,0]=39
        scores[2,1]=42
        with patch('matching.similarities',return_value=scores) as classify:
            items=selling.catalog(self.frames[1:],[('手部','局部细节')]*2,{1:[]},'','爆米花')
        self.assertNotIn('金黄色的炒鸡蛋',classify.call_args.args[0])
        self.assertEqual(items[1][2],'局部细节')
        self.assertEqual(items[2][2],'爆开的爆米花特写')

    def test_evidence_flows_into_director_without_private_data(self):
        labels=[('手部','整体外观')]*3
        scores=np.zeros((len(selling.CLASSES),3))
        scores[16,:]=4
        def answer(model):
            return {'choices':[{'message':{'content':model.model_dump_json()}}]}
        with patch('matching.similarities',return_value=scores),patch('director.api',
                side_effect=[answer(self.study),answer(self.script)]) as remote:
            plan=selling.plan(self.request,{0:['内部海报'],1:[]},{},self.frames,labels)
        self.assertEqual(remote.call_count,2)
        for private in ('内部字幕','内部海报','私密商品','演示.mp4','按一下就能开盖'):
            self.assertNotIn(private,str(remote.call_args_list))
        payload=json.loads(remote.call_args_list[1].args[1]['messages'][1]['content'])
        self.assertEqual(payload['商品分析']['benefit'],'单手开盖')
        self.assertTrue(plan['edit'].review)
        self.assertEqual(plan['edit'].shots[0].framing.bottom,.79)
        self.assertEqual([s.anchor for s in plan['edit'].shots],[1.75,5.5])
        self.assertEqual(plan['edit'].seconds,5)

    def test_private_opt_in_only_shares_posters(self):
        words={0:['仅供测试']}
        self.assertNotIn('仅供测试',str(selling.brief_task(self.request,words,self.items,'')))
        self.request.share_copy=True
        self.assertIn('仅供测试',str(selling.brief_task(self.request,words,self.items,'')))

    def test_invalid_analysis_aborts_before_scripting(self):
        for change in [{'proof':[0]},{'proof':[32]},{'benefit':'野生免洗'}]:
            with patch('selling.ask',return_value=self.study.model_copy(update=change)) as ask:
                with self.assertRaises(ValueError):
                    selling.develop({},self.items,self.spec)
                self.assertEqual(ask.call_count,1)

    def test_missing_proof_and_duplicate_auto_repair(self):
        self.script.shots=[self.script.shots[0]]*3
        result=selling.assemble(self.request,self.spec,self.frames,self.items,{},'水杯',
                                self.study,self.script)
        self.assertEqual([s.anchor for s in result['edit'].shots],[1.75,5.5])
        self.assertEqual(result['edit'].shots[1].text,'')
        self.assertEqual(result['strategy']['product'],'水杯')

    def test_promises_not_carried_into_captions(self):
        self.script.shots[0].line='保证全网最低价'
        self.script.shots[1].line='包装已认证'
        result=selling.assemble(self.request,self.spec,self.frames,self.items,{},'水杯',
                                self.study,self.script)
        self.assertNotIn('全网',str(result['edit']))
        self.assertNotIn('认证',str(result['edit']))

    def test_manual_and_directed_modes(self):
        self.assertTrue(selling.enabled(self.request))
        for overrides in [{'placement':'free'},{'visual':False},{'talent':1},{'additions':1},
                          {'prompt':'按导入顺序'},{'prompt':'用3个镜头'},{'prompt':'“你好”'}]:
            self.assertFalse(selling.enabled(self.request.model_copy(update=overrides)))

    def test_food_sequence_needs_all_actions_and_matching_analysis(self):
        self.study.benefit='鸡蛋换个搭配'
        items={i:[9,2,'炒锅，可见炒蛋',tag] for i,tag in enumerate(
            ['鸡蛋/倒入','倒入/提及本品','鸡蛋/倒入','翻炒','出锅','拌饭'],1)}
        items[7]=[5,2,'一个人端着一大盘食材展示','']
        def order():
            return [c.id for c in selling.pairing(self.study,items,'香菇','推荐的视频',self.script)]
        self.assertEqual(order(),[5,7,1,2,3,4,6])
        items[3][3]='辣椒'
        self.assertFalse(order())

    def test_unknown_remote_result_is_not_retried(self):
        with patch('director.api',return_value={'choices':[]}) as api:
            with self.assertRaises(ValueError):
                selling.develop({},self.items,self.spec)
            self.assertEqual(api.call_count,1)

    def test_review_rejects_empty_frames_and_flags_freeze(self):
        import engine
        from planner import Shot
        shots=[Shot(source=0,text='',anchor=2,query='水杯')]
        frames=np.zeros((8,224,224,3),np.uint8)
        with patch('engine.ff',return_value=frames.tobytes()):
            with self.assertRaises(ValueError):
                engine.review_movie(None,shots,[0,48])
        frames[:]=80
        with patch('engine.ff',return_value=frames.tobytes()),patch(
                'matching.similarities',return_value=np.ones((1,1))):
            self.assertIn('静止',engine.review_movie(None,shots,[0,48]))
