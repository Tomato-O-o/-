"""Use a synthetic moving chart, a fictitious shop and an isolated DB only."""

import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from . import base as b
from . import inventory, server, topics


class Pilot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.chart = Path(scratch.name) / "chart.mp4"
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=288x512:rate=24:duration=5",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(cls.chart),
            ],
            check=True,
            timeout=30,
        )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        lib = root / "素材/lib"
        home = root / "data"
        movies = root / "素材/out"
        for folder in [lib, home / "S0", movies]:
            folder.mkdir(parents=True)
        env = patch.multiple(
            b,
            ROOT=root,
            LIB=lib,
            HOME=home,
            DB=home / "db",
            MOVIES=movies,
            P0=home / "shots",
            MANIFEST=home / "manifest.json",
            CATALOG=home / "shop",
        )
        env.start()
        self.addCleanup(env.stop)
        b.save(home / "S0/对账.json", {"shop": "试验店"})
        self.key = b.digest(self.chart)
        self.movie = movies / ("成片-20260101-010101-" + "a" * 32 + ".mp4")
        self.source = lib / self.key / "media.mp4"
        self.source.parent.mkdir()
        for p in self.source, self.movie:
            shutil.copyfile(self.chart, p)
        asset = {
            "id": self.key,
            "tags": "",
            "archived": False,
            "revision": 1,
            "usage": "导入授权",
            "path": str(self.source.relative_to(root)),
            "seconds": 5,
        }
        b.save(self.source.with_name("info.json"), asset)
        b.save(b.MANIFEST, {self.key: asset})
        b.save(home / "校验.json", {"manifest": b.digest(b.MANIFEST)})
        b.save(lib / "import-authorization.json", {"importedVideos": True})
        b.save(
            self.movie.with_suffix(".sources.json"),
            [
                {
                    "assetId": self.key,
                    "start": 0,
                    "end": 5,
                    "inPoint": 0,
                    "outPoint": 5,
                    "from": "测试",
                    "type": "视频",
                    "identity": "试验",
                }
            ],
        )
        b.save(
            self.movie.with_suffix(".workflow.json"),
            {
                "planning": {"goal": "测试信号"},
                "inspection": {"warnings": [], "problems": []},
                "export": [{"text": ""}],
            },
        )
        self.item = {"id": "100", "name": "隔离样本"}
        with b.connect(b.P0, True) as db:
            db.execute("create table event(id,k,start,stop,rev,conflict)")
            db.execute("insert into event values('test',?,0,5000,1,0)", (self.key,))
        with b.connect(b.CATALOG, True) as db:
            db.execute("create table shop_search(shop,items,updated)")
            db.execute(
                "insert into shop_search values(?,?,1)", ("试验店", b.pack([self.item]))
            )
        inventory.scan()
        self.client = TestClient(server.app, base_url=server.ORIGIN)
        self.addCleanup(self.client.close)
        self.client.get("/")
        self.params = {
            "shop": "试验店",
            "item": "100",
            "ratio": "9:16",
            "low": 5,
            "high": 60,
        }
        self.headers = {"Origin": server.ORIGIN, "X-JX": "1"}
        self.assertEqual(self.matches()["total"], 0)
        self.grant()

    def grant(self):
        with b.connect(b.DB, True) as db:
            self.version = db.execute("select version from current_file").fetchone()[0]
            until = int(time.time()) + 3600
            db.execute(
                "insert into rights values(?,?,'取片',1,0,?,'仅测试图',1)",
                ("试验店", self.key, until),
            )
            proof = {
                k: True
                for k in [
                    "continuity",
                    "claims",
                    "brand",
                    "subtitles",
                    "audioSync",
                    "range",
                    "spec",
                    "usage",
                ]
            }
            proof.update(
                identity="用途相容",
                source="隔离色卡",
                rule=b.RULE,
                rights={self.key: 1},
                events=b.fingerprint({"test": 1}),
            )
            db.execute(
                "insert into evidence values(?,'试验店','100',?,1,?,'通用成片',?)",
                (self.version, b.fingerprint(self.item), until, b.pack(proof)),
            )
        self.req = dict(
            **self.params,
            request="same-request-100",
            action="领取",
            version=self.version,
            facts=b.fingerprint(self.item),
            revision=1,
        )

    def matches(self):
        resp = self.client.get("/p1/matches", params=self.params)
        self.assertEqual(resp.status_code, 200, resp.text[:150])
        return resp.json()

    def take(self, **changes):
        return self.client.post(
            "/p1/take", headers=self.headers, json={**self.req, **changes}
        )

    def test_t01(self):
        self.assertEqual(inventory.scan()["new"], 0)
        shutil.copyfile(
            self.movie,
            self.movie.with_name(self.movie.name.replace("a" * 32, "b" * 32)),
        )
        shutil.copyfile(self.movie, b.MOVIES / "测试.mp4")
        self.movie.with_name(self.movie.name.replace("a" * 32, "c" * 32)).write_bytes(
            b"broken"
        )
        result = inventory.scan()
        self.assertEqual(
            [result[k] for k in ["duplicates", "tests", "failed", "unique"]],
            [1, 1, 1, 1],
        )
        self.assertEqual(inventory.scan()["changed"], 0)
        self.assertEqual(self.matches()["total"], 1)
        with b.connect(b.DB) as db:
            self.assertEqual(db.execute("select count(*) from film").fetchone()[0], 4)

    def test_t07(self):
        with (
            patch("subprocess.run", side_effect=AssertionError("不应渲染")),
            patch("matching.runtime", side_effect=AssertionError("不应调用模型")),
        ):
            for _ in range(3):
                self.assertEqual(self.matches()["total"], 1)
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: self.take(), range(6)))
            for r in results:
                self.assertEqual(
                    r.status_code, 200, r.text[:30] if r.status_code != 200 else ""
                )
                self.assertEqual(r.content, self.chart.read_bytes())
            self.assertEqual(self.take(action="导出").status_code, 409)
            self.assertEqual(
                self.take(action="预览", request="preview-00001").content,
                self.chart.read_bytes(),
            )
            self.assertEqual(
                self.take(action="导出", request="export-000001").content,
                self.chart.read_bytes(),
            )
        with b.connect(b.DB) as db:
            self.assertEqual(
                db.execute("select count(*) from usage where action='领取'").fetchone()[
                    0
                ],
                1,
            )
            self.assertEqual(db.execute("select count(*) from job").fetchone()[0], 0)

    def test_t10_access(self):
        self.assertEqual(self.take(shop="他店").status_code, 403)
        self.assertEqual(self.take(path="C:/any").status_code, 422)
        self.assertEqual(self.take(authorized=True).status_code, 422)
        self.assertEqual(self.client.post("/p1/take", json=self.req).status_code, 403)
        for path in ["films", "topics", "jobs", "matches"]:
            resp = self.client.get(
                "/p1/" + path, params={"shop": "他店", "item": "100"}
            )
            self.assertEqual(resp.status_code, 403)
        self.assertEqual(
            self.client.get(
                "/p1/catalog", headers={"Origin": "https://other.example"}
            ).status_code,
            403,
        )
        self.assertEqual(self.take().status_code, 200)
        with b.connect(b.DB, True) as db:
            db.execute(
                "insert into rights values('试验店',?,'取片',2,0,9999999999,'停用',0)",
                (self.key,),
            )
        self.assertEqual(self.take().status_code, 403)
        self.assertEqual(self.matches()["total"], 0)

    def test_t10_changes(self):
        self.assertEqual(self.matches()["total"], 1)
        self.movie.rename(b.MOVIES / "moved.mp4")
        self.assertEqual(self.take().status_code, 409)
        self.assertEqual(self.matches()["total"], 0)
        (b.MOVIES / "moved.mp4").rename(self.movie)
        self.movie.write_bytes(b"changed")
        self.assertEqual(self.take().status_code, 403)
        shutil.copyfile(self.chart, self.movie)
        self.source.write_bytes(b"changed")
        self.assertEqual(self.take().status_code, 403)
        shutil.copyfile(self.chart, self.source)
        with b.connect(b.CATALOG, True) as db:
            db.execute(
                "update shop_search set items=?",
                (b.pack([dict(self.item, spec="另一个规格")]),),
            )
        self.assertEqual(self.take().status_code, 409)
        self.assertEqual(self.matches()["total"], 0)

    def test_platform(self):
        self.assertEqual(self.matches()["total"], 1)
        b.save(self.movie.with_suffix(".platform.json"), {"state": "结果未知"})
        self.assertEqual(self.matches()["total"], 0)
        self.assertEqual(self.take().status_code, 403)

    def test_event_correction(self):
        self.assertEqual(self.matches()["total"], 1)
        with b.connect(b.P0, True) as db:
            db.execute("update event set rev=2")
        self.assertEqual(self.take().status_code, 403)
        self.assertEqual(self.matches()["total"], 0)

    def test_playback(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            host = "127.0.0.1:" + str(sock.getsockname()[1])
            origin = "http://" + host
            local = uvicorn.Server(
                uvicorn.Config(server.app, log_level="error", ws="none")
            )
            with patch.multiple(server, HOST=host, ORIGIN=origin):
                worker = threading.Thread(
                    target=local.run, kwargs={"sockets": [sock]}, daemon=True
                )
                worker.start()
                try:
                    for _ in range(100):
                        if local.started:
                            break
                        time.sleep(0.025)
                    self.assertTrue(local.started)
                    with sync_playwright() as p:
                        browser = p.chromium.launch(headless=True)
                        page = browser.new_page()
                        page.set_default_timeout(7000)
                        page.goto(origin)
                        page.locator("#results .box").wait_for()
                        page.locator("#term").fill("100")
                        page.locator("#search").click()
                        page.get_by_role("button", name="预览").click()
                        player = page.locator("#media")
                        for _ in range(60):
                            if player.evaluate("v => v.currentTime") > 0.1:
                                break
                            time.sleep(0.05)
                        self.assertGreater(
                            player.evaluate("v => v.currentTime"),
                            0.1,
                            page.locator("#error").inner_text(),
                        )
                        page.get_by_role("button", name="领取").click()
                        page.get_by_text("已领取").wait_for()
                        with page.expect_download() as event:
                            page.get_by_role("button", name="导出").click()
                        self.assertEqual(b.digest(event.value.path()), self.key)
                        page.locator("#term").fill("101")
                        self.assertFalse(page.locator("#media").is_visible())
                        self.assertEqual(page.locator("article").count(), 0)
                        browser.close()
                finally:
                    local.should_exit = True
                    worker.join(timeout=5)
                    self.assertFalse(worker.is_alive())

    def test_t12(self):
        for changes in [
            {"low": 0},
            {"high": 61},
            {"low": 20, "high": 10},
            {"ratio": "16:9"},
            {"low": False},
        ]:
            self.assertEqual(self.take(**changes).status_code, 422)
        self.assertEqual(self.take(high=5).status_code, 200)
        self.assertEqual(self.take(low=60, request="another-key-01").status_code, 403)

    def test_context(self):
        rows = [
            {"event": "a-" + str(i), "range": [i, i + 500], "group": "", "reasons": []}
            for i in [0, 500, 1500]
        ]
        rows.append(dict(rows[0], event="b-0"))
        rows.append(dict(rows[0], event="c-0", reasons=["证据冲突"]))
        self.assertEqual([len(w["events"]) for w in topics.combine(rows)], [2, 1, 1])


if __name__ == "__main__":
    unittest.main()
