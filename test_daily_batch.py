import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import daily_batch as daily


def row(key, hd=10, sd=12, code='A', held=False):
    def grade(seconds):
        return dict(seconds=seconds, level='可优先选用' if seconds else '仅供试剪')
    return {'id':key,'code':code,'held':held,'3:4':grade(hd),'原尺寸试算':grade(sd)}


class Gates(unittest.TestCase):
    def test_product_groups(self):
        for other in [row(2, code='B'), row(2, held=True), row(2, code=None), row(2, 0, 0)]:
            self.assertEqual(list(daily.targets([row(1), other])), [])

    def test_choose_one_resolution(self):
        self.assertEqual(list(daily.targets([row(1, 8), row(2, 7)])),
                         [('A', (1080,1440), [1,2], 1)])
        self.assertEqual(list(daily.targets([row(1, 0, 26), row(2, 0, 3.78)])),
                         [('A', (720,960), [1,2], 1)])
        self.assertEqual(list(daily.targets([row(1, 0, 26), row(2, 0, 3.74)])), [])
        self.assertEqual(list(daily.targets([row(1, 100), row(2, 100)]))[0][-1],5)

    def test_reread_gate(self):
        info=dict(groups=['A'],materialIds=[1,2],status='本机初检通过',blockers=[])
        self.assertTrue(daily.qualifies(info,'A',[1,2]))
        for changes in [dict(groups=['A','B']),dict(materialIds=[1]),dict(materialIds=[1,3]),
                        dict(blockers=['同款已更改']),dict(status='仅供预览')]:
            self.assertFalse(daily.qualifies({**info, **changes},'A',[1,2]))

    def test_isolation(self):
        base = daily.batch
        before = (base.app.OUT, base.app.director.credential, base.engine.SIZES['3:4'])
        with TemporaryDirectory() as tmp, patch.object(base.autocut,'history',return_value=[]) as stub:
            with self.assertRaises(ValueError):
                with daily.isolated(Path(tmp), Path(tmp)):
                    base.engine.SIZES['3:4'] = (720,960)
                    raise ValueError('interrupted')
            self.assertIs(base.autocut.history, stub)
        self.assertEqual(before, (base.app.OUT, base.app.director.credential, base.engine.SIZES['3:4']))


if __name__ == '__main__':
    unittest.main()
