import unittest
import hashlib
import tempfile
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

import library
import remix
import scene_export
import shot_index
from engine import np, cv2, ff, FF


class SceneReuse(unittest.TestCase):
    @unittest.skipUnless(FF, 'FFmpeg unavailable')
    def test_real_short_cuts_keep_frames_and_order(self):
        with tempfile.TemporaryDirectory() as root:
            video = Path(root)/'source.mp4'
            ff('-f','lavfi','-i','color=red:s=160x120:r=30:d=1',
               '-f','lavfi','-i','color=blue:s=160x120:r=30:d=1',
               '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0','-c:v','libx264',str(video))
            key = hashlib.sha256(video.read_bytes()).hexdigest()
            rows = [dict(start=.267,end=1.0,time=.6),dict(start=1.,end=1.767,time=1.4)]
            chosen = scene_export.Selection(picks=[dict(key=key,index=i,revision=1,
                start=rows[i]['start'],end=rows[i]['end']) for i in (1,0)])
            item = dict(video=True,revision=1,seconds=2,tags='已授权')
            with patch('library.entry',return_value=item),patch('library.source',return_value=video), \
                    patch('scene_tags.segments',return_value=rows):
                self.assertTrue(scene_export.thumbnail(key,1,1).startswith(b'\xff\xd8'))
                with self.assertRaises(ValueError):
                    scene_export.thumbnail(key,-1,1)
                result = Path(root)/'result.mp4'
                result.write_bytes(scene_export.render(chosen))
            cap = cv2.VideoCapture(str(result))
            try:
                channels = []
                while cap.grab():
                    frame = cap.retrieve()[1]
                    channels.append(int(frame[480,360].argmax()))
                self.assertEqual(channels,[0]*23+[2]*22)
            finally:
                cap.release()

    def test_short_inserts_and_long_takes(self):
        motion = np.full(4500, 3., dtype=np.float32)
        motion[30:3030:30] = 55
        cuts = shot_index.boundaries(motion, 30, len(motion))
        self.assertEqual(cuts[:101], list(range(101)))
        self.assertEqual(cuts[-1], 150)
        self.assertLessEqual(max(np.diff(cuts)), 4)
        motion = np.full(90, 17.)
        motion[30:33] = [36, 60, 45]
        motion[50] = 70
        self.assertEqual(shot_index.boundaries(motion, 30, len(motion)), [0,31/30,50/30,3])

    def test_compound_actions_need_independent_evidence(self):
        import scene_tags
        scores = {k:np.zeros(3) for k in scene_tags.GROUPS}
        scores['肉'][:] = 3
        scores['切肉'][:] = 3.4
        scores['菜刀'][1:] = 3
        scores['肉块展示'][1] = 4
        scores['花椒'][:] = 3
        scores['香料'][:] = 3
        scores['其他干货'][0] = 4
        with patch('scene_tags.scores',return_value=scores), patch('scene_tags.repeated_cake_views',return_value=[False]*3):
            rows = scene_tags.describe(np.zeros((3,512)))
        self.assertNotIn('切肉',rows[0][1])
        self.assertNotIn('切肉',rows[1][1])
        self.assertIn('切肉',rows[2][1])
        self.assertNotIn('花椒',rows[0][0])
        self.assertIn('调料展示',rows[1][1])

    def test_no_automatic_cross_use_of_promotional_text(self):
        row = dict(start=1,end=3,objects=['肉','菜刀'],actions=['切肉'])
        with patch('scene_tags.segments',return_value=[row]):
            self.assertEqual(list(remix.scene_ranges({})),[])
            row['checked'] = True
            self.assertEqual(list(remix.scene_ranges({'overlay':'广告文字'})),[])
            self.assertEqual(list(remix.scene_ranges({})),[('切肉',1,3)])
            self.assertFalse(remix.safe_cue({},'需要切肉，不要出现菜刀',('切肉',1,3)))
            self.assertFalse(remix.matches('切肉','不要切肉'))

    def test_strict_export_validation(self):
        key = 'e'*64
        first = dict(key=key,index=0,start=0,end=.7,revision=1)
        second = dict(key=key,index=1,start=.7,end=2,revision=1)
        item = dict(video=True,revision=1,seconds=2,tags='已授权')
        def resolve(*picks):
            return scene_export.resolve(scene_export.Selection(picks=list(picks)))
        with patch('library.entry',return_value=item),patch('library.source',return_value=Path('a.mp4')), \
                patch('scene_tags.segments',return_value=[first,second]):
            self.assertEqual([a for _,a,_ in resolve(second,first)],[.7,0])
            for bad in [dict(first,end=1),dict(first,revision=2),dict(first,index=2)]:
                with self.assertRaises(ValueError):
                    resolve(bad)
            with self.assertRaises(ValueError):
                resolve(first,first)
            item.update(tags='授权过期')
            with self.assertRaises(ValueError):
                resolve(first)
            for invalid in [[],[first]*25,[dict(first,index=-1)],[dict(first,key='../media')]]:
                with self.assertRaises(ValidationError):
                    resolve(*invalid)

    def test_index_beyond_64_and_stale_edit(self):
        item = dict(video=True,revision=1,seconds=150,tags='已授权',archived=False)
        payload = library.Update(tags='',revision=1,archived=False,
            shot=library.ShotTags(index=105,objects='八角',actions='展示',start=110,end=111))
        with patch('library.entry',return_value=item),patch('scene_tags.segments',
                return_value=[dict(start=110.5,end=111.5)]*106),self.assertRaisesRegex(ValueError,'片段已变化'):
            library.update('f'*64,payload)
