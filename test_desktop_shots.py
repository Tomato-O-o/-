"""Exercise both desktop security layers and edit a private SQLite copy only."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import app
from p0_mvp import server
from p0_mvp.base import db as server_db


class DesktopShots(unittest.TestCase):
    def test_search_access(self):
        client = TestClient(app.app, base_url=app.URL)
        self.addCleanup(client.close)
        headers = {'Origin': app.URL, 'X-Local-Edit': '1', 'X-JX': '1'}
        route = '/shots/search'
        query = dict(subject='玻璃碗', action='打入鸡蛋', low=2000, high=4000)
        self.assertEqual(client.post(route, headers=headers, json=query).status_code, 403)
        html = client.get('/').text
        self.assertIn('data-base="/shots/"', html)
        self.assertIn('id="shotShelf" href="#shots"', html)
        self.assertNotRegex(html, r'<a [^>]*id="shotShelf"[^>]*target=')
        self.assertIn('id="materialHub" href="/#review"', client.get('/guanghe').text)
        self.assertEqual(client.get('/shots/').status_code, 200)
        self.assertEqual(client.get('/shots/desk.js').status_code, 200)
        for invalid in ({'Origin':'http://localhost'}, {'X-JX':'0'}, {'X-Local-Edit':'0'}):
            self.assertEqual(client.post(route, headers=headers | invalid, json=query).status_code, 403)

    @unittest.skipUnless(server.DB.is_file(), '本机集成 · P0 授权素材和只读镜头库副本')
    def test_desktop_search(self):
        client = TestClient(app.app, base_url=app.URL)
        self.addCleanup(client.close)
        headers = {'Origin': app.URL, 'X-Local-Edit': '1', 'X-JX': '1'}
        route = '/shots/search'
        query = dict(subject='玻璃碗', action='打入鸡蛋', low=2000, high=4000)
        self.assertEqual(client.get('/shots/').status_code, 200)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'test.sqlite'
            with closing(sqlite3.connect(server.DB.as_uri()+'?mode=ro',uri=True)) as live, closing(sqlite3.connect(path)) as copy:
                live.backup(copy)
            def open_copy():
                return server_db(path)
            with patch.object(server, 'db', open_copy):
                result = client.post(route, headers=headers, json=query)
                self.assertEqual(result.status_code, 200, result.text[:200])
                item = result.json()['items'][0]
                media = client.get('/shots/play/'+item['k'], headers={'Range':'bytes=0-15'})
                self.assertEqual((media.status_code, len(media.content)), (206, 16))
                edit = dict(id=item['id'], revision=item['rev'], objects='玻璃碗', actions='打入鸡蛋')
                response = client.post('/shots/edit', headers=headers, json=edit)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(client.post('/shots/edit', headers=headers, json=edit).status_code, 409)
                updated = client.post(route, headers=headers, json=query).json()['items']
                self.assertTrue(any(x['id']==item['id'] and x['rev']==item['rev']+1 for x in updated))
