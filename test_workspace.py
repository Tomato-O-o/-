"""Desktop entry points and local-only data boundaries."""
from pathlib import Path
from unittest import TestCase

from fastapi.testclient import TestClient

import app


class Workspace(TestCase):
    def test_launchers_select_the_same_service(self):
        root = Path(__file__).resolve().parent
        main = (root / '启动剪序.cmd').read_bytes()
        self.assertEqual(main, (root / '启动剪序-工作流版.cmd').read_bytes())
        self.assertIn(app.URL.encode('ascii'), main)

    def test_external_navigation_is_only_for_the_workspace(self):
        headers = {'sec-fetch-site': 'cross-site', 'sec-fetch-mode': 'navigate',
                   'sec-fetch-dest': 'document'}
        with TestClient(app.app, base_url=app.URL) as client:
            landing = client.get('/', headers=headers)
            self.assertEqual(landing.status_code, 200)
            self.assertIn('workspace.js', landing.text)
            self.assertEqual(landing.headers['x-frame-options'], 'DENY')
            for url in ['/history', '/setup', '/library', '/examples/field', '/web/index.html']:
                self.assertEqual(client.get(url, headers=headers).status_code, 403)
            for bad in [{'sec-fetch-dest': 'iframe'}, {'sec-fetch-mode': 'cors'},
                        {'origin': 'https://example.org'}, {'host': 'elsewhere'}]:
                self.assertEqual(client.get('/', headers={**headers, **bad}).status_code, 403)
            self.assertEqual(client.post('/plan', json={}, headers={
                **headers, 'x-local-edit': '1'}).status_code, 403)
