"""Mount and access policy for the integrated film library."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
from p1 import server


class DesktopFilms(unittest.TestCase):
    def test_mount(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(server.b, HOME=home, DB=home/'films.sqlite'))
        (home/'S0').mkdir()
        server.b.save(home/'S0/对账.json', {'shop':'样例'})
        with server.b.connect(server.b.DB, True):
            pass
        self.enterContext(patch.object(server.s, 'catalog', return_value={}))
        client = TestClient(app.app, base_url=app.URL)
        self.addCleanup(client.close)
        with self.subTest("mounted library"):
            for path, route in [("/", "#films"), ("/guanghe", "/#films")]:
                html = client.get(path).text
                self.assertIn(f'id="filmShelf" href="{route}"', html)
                self.assertNotRegex(html, r'<a [^>]*id="filmShelf"[^>]*target=')
            self.assertIn('data-base="/films/"', client.get("/").text)
            self.assertEqual(client.get("/films/p1/catalog").status_code, 403)
            self.assertEqual(client.get("/films/").status_code, 200)
            for route in ["app.css", "app.js", "p1/catalog"]:
                self.assertEqual(client.get("/films/" + route).status_code, 200)
            self.assertEqual(client.get("/films/p1/films?shop=其他").status_code, 403)
            self.assertEqual(
                client.get(
                    "/films/p1/catalog", headers={"Origin": "https://other.example"}
                ).status_code,
                403,
            )
            headers = {"Origin": app.URL, "X-JX": "1", "X-Local-Edit": "1"}
            body = {
                "shop": "样例",
                "item": "1",
                "version": "a" * 64,
                "revision": 1,
                "facts": "b" * 64,
                "request": "sample-request",
                "ratio": "9:16",
                "low": 5,
                "high": 60,
                "action": "预览",
            }
            with patch.object(
                server.s, "take", return_value=(b"chart", "c" * 64)
            ) as take:
                for key in headers:
                    self.assertEqual(
                        client.post(
                            "/films/p1/take",
                            headers={k: v for k, v in headers.items() if k != key},
                            json=body,
                        ).status_code,
                        403,
                    )
                take.assert_not_called()
                self.assertEqual(
                    client.post("/films/p1/take", headers=headers, json=body).content,
                    b"chart",
                )
                take.assert_called_once()
            with patch.object(app, "FILM_PREVIEW", True):
                self.assertEqual(
                    client.post("/compose", headers=headers, json={}).status_code, 403
                )
