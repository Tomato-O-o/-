import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import library_analysis as board
import library
import clip_evidence as evidence


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        for target, key, value in [(library, 'BASE', self.home), (board, '_CHILD', None)]:
            mock = patch.object(target, key, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.key = 'a' * 64
        self.item = dict(id=self.key, video=True, name='本机.mp4', revision=2,
                         indexState='ready', seconds=10, tags='已授权', archived=False)
        self.info = dict(id=self.key, version=evidence.VERSION, speech=[], screens=[],
                         audio='silent', ocr='ready')

    def test_local_guard_and_input(self):
        client = TestClient(app.app, base_url=app.URL)
        self.addCleanup(client.close)
        url = '/library/analysis/control'
        with patch.object(board, 'control') as control:
            self.assertEqual(client.post(url, json=dict(action='pause')).status_code, 403)
            client.headers.update({'X-Local-Edit':'1'})
            self.assertEqual(client.post(url, json=dict(action='pause'), headers={'Origin':'https://example.org'}).status_code, 403)
            self.assertEqual(client.post(url, json=dict(action='unexpected')).status_code, 422)
            self.assertEqual(client.post(url, json=dict(action='pause', path='other')).status_code, 422)
            self.assertEqual(client.get('/library/analysis/status?after=-1').status_code, 422)
            control.assert_not_called()

    def test_double_start_pause_resume_and_interruption(self):
        with patch.object(board.subprocess, 'Popen') as process:
            process.return_value.poll.return_value = None
            self.assertTrue(board.control('start')['active'])
            self.assertTrue(board.control('start')['active'])
            self.assertTrue(board.control('pause')['paused'])
            self.assertTrue(board.control('pause')['paused'])
            self.assertFalse(board.control('resume')['paused'])
            process.assert_called_once()
            (board.directory()/'全库进度.json').write_text(json.dumps({'state':'正在分析'}), 'utf8')
            process.return_value.poll.return_value = 1
            self.assertEqual(board.status()['phase'], '已中断')
            with self.assertRaises(ValueError):
                board.control('pause')

    def test_changes_exclude_archived_and_denied(self):
        path = evidence.location(self.key)
        path.parent.mkdir()
        path.write_text(json.dumps(self.info), 'utf8')
        with patch.object(library, 'entry', return_value=self.item):
            update = board.updates(0)['changes']
            self.assertEqual(len(update), 1)
            self.assertEqual(update[0]['revision'], 2)
            self.assertTrue(update[0]['editorial']['complete'])
            self.assertNotIn('tags', update[0])
            self.assertFalse(board.updates(path.stat().st_mtime_ns//1000000 + 2000)['changes'])
            self.item['archived'] = True
            self.assertFalse(board.updates(0)['changes'])
            self.item.update(archived=False, tags='')
            self.assertFalse(board.updates(0)['changes'])

    @unittest.skipUnless(board.os.name == 'nt', 'Windows task lock')
    def test_scan_rechecks_permission_and_keeps_completed_results(self):
        cached = dict(self.item, id='b'*64)
        bad = dict(self.item, id='c'*64)
        revoked = dict(self.item, id='d'*64)
        pending = dict(self.item, id='e'*64, indexState='waiting')
        catalog = [cached, bad, revoked, pending, self.item]
        def entry(key, archived):
            return next(dict(row, tags='' if key == revoked['id'] else row['tags'])
                        for row in catalog if row['id'] == key)
        def collect(path, key, seconds):
            self.assertTrue(board.running(board.directory()))
            if key == bad['id']:
                raise ValueError('bad file')
            return self.info
        with (patch.object(library, 'catalog', return_value=catalog),
              patch.object(library, 'entry', side_effect=entry),
              patch.object(library, 'source', return_value=self.home),
              patch.object(evidence, 'cached', side_effect=lambda k: self.info if k==cached['id'] else None),
              patch.object(evidence, 'collect', side_effect=collect) as work,
              patch('ctypes.windll.kernel32.SetPriorityClass'), self.assertLogs(level='ERROR')):
            board.scan()
        self.assertEqual([call.args[1] for call in work.call_args_list],[bad['id'], self.key])
        self.assertEqual(board.status()['failed'], 1)
        self.assertFalse(board.status()['active'])
