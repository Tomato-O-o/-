import unittest
from unittest.mock import patch

from engine import np
import autocut
import take_quality
import visual_proof


class TakeQualityTests(unittest.TestCase):
    def setUp(self):
        self.noise = np.random.default_rng(42).integers(0, 200, (3,224,224), dtype=np.uint8)

    def test_crop_excludes_lettering_and_peripheral_clutter(self):
        samples = self.noise.copy()
        samples[:, 36:188, 60:164] = 80
        core = take_quality.preview(samples, (720,960), (1080,1920), dict(top=.2,bottom=.8))
        self.assertEqual(int(core.max()), 80)
        self.assertEqual(int(core.min()), 80)
        self.assertEqual(core.shape, (3,224,224))

    def test_ranks_sustained_detail_over_one_clear_frame(self):
        def value(samples, border=''):
            q = take_quality.measure(samples, lambda _: border)
            return take_quality.bonus(dict(takeQuality=q, length=2, coverZoom=1.5))
        sharp = self.noise.copy()
        fade = sharp.copy()
        fade[0] = 0
        self.assertGreater(value(sharp), value(fade))
        self.assertGreater(value(sharp), value(sharp[[1,1,1]]))
        self.assertGreater(value(sharp), value(sharp,'顶部'))
        self.assertEqual(take_quality.bonus({}),0)

    def test_continuous_pause_inside_moving_take(self):
        seq=np.tile(self.noise,(4,1,1))
        self.assertEqual(take_quality.still_run(seq),0)
        seq[3:10]=seq[3]
        self.assertEqual(take_quality.still_run(seq),1)

    def test_persimmon_needs_matched_sustained_colour(self):
        images=np.zeros((3,224,224,3),dtype=np.uint8)
        images[:]=[15,85,205]
        topic='切面状态'
        def row(i):
            return dict(source=0, anchor=i, length=2, proof=dict(feature=topic,focus='柿饼'),
                        visualProof=dict(topic=topic,margin=5,supported=True),
                        takeQuality=dict(orange=take_quality.orange_share(images),low=8,median=9,
                                         still=False,unstable=False,border=''))
        rows=[row(i) for i in range(4)]
        images[0]=0
        rows[0]['takeQuality']['orange']=take_quality.orange_share(images)
        self.assertFalse(visual_proof.persimmon_detail(rows[0]))
        clips=visual_proof.sequence(rows,topic,0)
        self.assertIs(clips[1],rows[0])
        self.assertIn('橙红',visual_proof.captions(clips,topic,'柿饼')[-1])
        clips[-1]['overlay']=True
        self.assertNotIn('橙红',''.join(visual_proof.captions(clips,topic,'柿饼')))
        self.assertFalse(visual_proof.persimmon_detail(dict(rows[1],proof=dict(feature=topic,focus='面包'))))

    def test_grain_focus_removes_pause_only_with_alternatives(self):
        import smart_pick
        base=dict(visualProof=dict(topic='颗粒外观',supported=True,margin=4),
                  movement=.5,length=2.5,texture=16)
        rows=[dict(base,source=i%2,takeQuality=dict(hold=t)) for i,t in enumerate([0,0,.83,1.17])]
        self.assertEqual(smart_pick.focus_pool(rows,'芝麻'),rows[:3])
        self.assertEqual(smart_pick.focus_pool(rows,'芝麻15秒'),rows)
        rows[2]['takeQuality']['hold']=1.5
        self.assertEqual(smart_pick.focus_pool(rows,'芝麻'),rows)

    def test_kernel_observations_prefer_clear_hand_views_and_keep_all_rows(self):
        topic='果仁形态'
        rows=[dict(source=i%3,anchor=i,length=2,coverZoom=1.5 if i%2 else 1.8,
                   description='手指捏着一小块食材' if i%2 else '成堆',
                   proof=dict(feature=topic,focus='核桃'),
                   visualProof=dict(topic=topic,margin=4,supported=True),
                   takeQuality=dict(low=10,median=12,unstable=False,still=False,border=''))
              for i in range(10)]
        for n in (8,9,10):
            clips=visual_proof.sequence(rows[:n],topic,0)
            self.assertEqual(sorted(r['anchor'] for r in clips),list(range(n)))
            lines=visual_proof.captions(clips,topic,'核桃')
            for r,text in zip(clips,lines):
                if text:
                    self.assertIn('手指',r['description'])

    @patch('clip_evidence.read_frame')
    def test_short_title_does_not_escape_or_expand_manual_range(self, read):
        title=[dict(text='旧标题',top=.3,bottom=.5)]
        row=dict(start=0,end=3,anchor=1,allowed=dict(start=0,end=1.9))
        read.side_effect=[title,[],[]]
        take_quality.trim_title(row,'file')
        self.assertEqual(row['allowed'],dict(start=.55,end=1.9))
        self.assertFalse(row['trimOnly'])
        read.side_effect=[title,title,title]
        row=dict(start=0,end=2,anchor=1)
        take_quality.trim_title(row,'file')
        self.assertTrue(row['titleRisk'])
        self.assertGreater(row['overlay'],0)

    @patch('clip_evidence.read_frame')
    def test_opening_checked_before_twenty_percent(self, read):
        import editorial
        from types import SimpleNamespace
        read.side_effect=[[dict(text='旧标题',top=.62,bottom=.75)],[],[],[],[]]
        shot=dict(text='商品实拍',source=0,anchor=1)
        trace=dict(sourceChecks=[dict(source=0,reason='',caution='',complete=True,seen=True,heard=True)],
                   inventory=[shot],editorialPlan=True)
        report=dict(problems=[],warnings=[])
        editorial.review(None,[dict(start=0,end=2)],[shot],trace,SimpleNamespace(voice=False,subtitles=True),report)
        self.assertEqual(len(report['editorial'][0]['textChecks']),5)
        self.assertIn('0.08秒',report['problems'][0])

    @patch('take_quality.engine.ff')
    def test_late_anchor_and_restricted_range_and_incomplete_read(self, ff):
        frames = np.tile(self.noise, (9,1,1))
        ff.return_value = frames.tobytes()
        row = dict(source=0,anchor=91,start=89,end=94,allowed=dict(start=90.7,end=91.4),
                   visualProof=dict(topic='颗粒外观'))
        take_quality.annotate([row],['a'],{0:(720,960)},(1080,1920),autocut.suspect_borders)
        self.assertEqual(ff.call_args.args[:2], ('-ss','88'))
        times = row.pop('takeQuality')['times']
        self.assertTrue(all(90.7 <= t < 91.4 for t in times))
        ff.return_value = b''
        take_quality.annotate([row],['a'],{0:(720,960)},(1080,1920),autocut.suspect_borders)
        self.assertNotIn('takeQuality',row)

    def test_last_line_needs_time_and_product_support(self):
        topic='颗粒外观'
        rows=[dict(proof=dict(feature=topic,focus='芝麻'),visualProof=dict(topic=topic,supported=True),
                   takeQuality=dict(median=5),length=2) for _ in range(4)]
        def lines():
            return visual_proof.captions(rows,topic,'芝麻')
        self.assertIn('碎粒',lines()[0])
        self.assertTrue(lines()[3])
        rows[3]['length']=1
        self.assertFalse(lines()[3])
        rows[3].update(length=2,overlay=True)
        self.assertFalse(lines()[3])
        rows[2]['promo']=True
        rows[1]['promo']=True
        self.assertEqual(list(filter(None,lines())),['芝麻实拍'])


if __name__ == '__main__':
    unittest.main()
