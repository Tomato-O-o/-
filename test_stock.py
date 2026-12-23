import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app
import stock_plan as plan
import stock_queue as q
from p1 import base as b
from p1 import server


def sources(n=1, ready=True):
    return {
        f"主题{i}": [
            {
                "ready": ready,
                "key": str(i),
                "stamp": "proof",
                "score": i,
                "count": 4,
                "actions": ["切开看看", "装盘"],
            }
        ]
        for i in range(n)
    }


class QueueTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(q, HOME=root, DB=root / "queue.sqlite"))
        self.enterContext(patch.object(b, "HOME", root))
        self.enterContext(patch.object(b, "CATALOG", root / "catalog.sqlite"))
        (root / "S0").mkdir()
        b.save(root / "S0/对账.json", {"shop": "店"})
        with b.connect(b.CATALOG, True) as db:
            db.execute("create table shop_search(shop text)")
        q.init("店")

    def test_short_stock_name_only_after_full_visual_check(self):
        allowed = {"k": ("果干", "苹果干片", "果干")}
        self.assertTrue(q.matches_trial(allowed, "k", "苹果"))
        self.assertFalse(q.matches_trial({}, "k", "苹果"))
        self.assertFalse(q.matches_trial(allowed, "k", "苹果汁"))
        self.assertFalse(q.matches_trial(allowed, "other", "苹果干片"))

    def test_offer_and_play_recheck_current_rights_and_shop(self):
        import json

        product = {"name": "点心"}
        receipt = {"source": {"key": "k"}, "qc": {"seconds": 5}, "at": "now", "plan": []}
        with b.connect(q.DB, True) as db:
            db.execute("insert into task(id,shop,term,stage,active,receipt) values(?,?,?,?,1,?)",
                       ("job", "店", "点心", q.DONE, json.dumps(receipt)))
        held = set()

        def check(item, rows, pending, *, shop):
            self.assertEqual((item, rows, shop), ("item", [{"id": "k"}], "店"))
            return product, {} if pending else {"k": (1, 1)}, {"k": ("点心", "点心", "")}, {}

        with (
            patch.object(q.service, "catalog", return_value={"item": product}),
            patch.object(plan.library, "entry", return_value={"id": "k"}),
            patch.object(q.material_match, "edit_links", return_value=({}, held)),
            patch.object(q.related_preview, "preview_sources", side_effect=check),
            patch.object(q, "playable", return_value="movie"),
        ):
            self.assertEqual(len(q.status("店", "item")["rows"]), 1)
            self.assertEqual(q.play("店", "job", "item"), "movie")
            held.add("k")
            self.assertEqual(q.status("店", "item")["rows"], [])
            with self.assertRaises(HTTPException) as stale:
                q.play("店", "job", "item")
            self.assertEqual(stale.exception.status_code, 409)
            with self.assertRaises(HTTPException) as other:
                q.play("乙", "job", "item")
            self.assertEqual(other.exception.status_code, 403)

    def test_verify_rebuilds_caption_from_current_events(self):
        import editorial
        events = [dict(id=str(i), actions=[a], safe=[[0, 6000]])
                  for i, a in enumerate(['展示', '切开', '装盘'])]
        lines = editorial.event_script('点心', events, [2]*3)
        self.assertIn('切开', lines[1])
        parts = [dict(e=e, stamp='v') for e in events]
        receipt = dict(source={'key': 'k'}, plan=[
            dict(event=e['id'], stamp='v', frame=i*60, frames=60,
                 shot=['k', i*2, 2, 0, 1, lines[i]]) for i, e in enumerate(events)])
        with patch.object(plan, 'authorized', return_value=('clip', parts)):
            self.assertEqual(q.verify('店', '点心', receipt), ('clip', 180))
            receipt['plan'][1]['shot'][-1] = '未经核实的卖点'
            with self.assertRaises(ValueError):
                q.verify('店', '点心', receipt)

    def test_concurrency_and_resume(self):
        q.refresh("店", sources(6))
        self.assertIsNone(q.claim("店"))
        r = q.control("店", 0, "r", True)
        self.assertEqual(r, q.control("店", 0, "r", True))
        for args in [(0, "r", False), (0, "another", True)]:
            with self.assertRaises(HTTPException):
                q.control("店", *args)
        with ThreadPoolExecutor(6) as pool:
            jobs = list(pool.map(q.claim, ["店"] * 6))
        self.assertEqual(sum(bool(j) for j in jobs), 1)
        first = next(j for j in jobs if j)
        q.recover("店")
        new = q.claim("店")
        self.assertEqual(new["id"], first["id"])
        with self.assertRaises(RuntimeError):
            q.change(first, q.DONE, "迟到")
        q.change(new, "失败", "技术失败")
        for _ in range(4):
            q.change(q.claim("店"), "失败", "失败计入预算")
        self.assertIsNone(q.claim("店"))
        self.assertEqual(q.status("店")["used"], 5)
        q.refresh("店", sources(6))
        self.assertEqual(len(q.status("店")["rows"]), 6)
        self.assertIsNone(q.claim("店"))

    def test_supplement_and_isolation(self):
        q.control("店", 0, "a", True)
        q.refresh("店", sources(ready=False))
        self.assertIsNone(q.claim("店"))
        q.refresh("店", sources())
        q.refresh("店", sources())
        job = q.claim("店")
        self.assertIsNotNone(job)
        self.assertEqual(len(q.status("店")["rows"]), 1)
        with self.assertRaises(HTTPException):
            q.play("别店", job["id"])
        (q.HOME / (job["id"] + ".mp4")).write_bytes(b"bad")
        q.recover("店")
        self.assertIsNone(q.claim("店"))
        self.assertEqual(q.status("店")["rows"][0]["stage"], "结果未知")
        with self.assertRaises(HTTPException):
            q.play("店", job["id"])

    def test_encoder_cancel_and_deadline_reap_child(self):
        import subprocess
        import sys
        import engine
        cmd = [sys.executable, "-c", "import time;time.sleep(10)"]
        spawned = []
        create = subprocess.Popen
        def launch(*args, **kwargs):
            child = create(*args, **kwargs)
            spawned.append(child)
            return child
        with patch.object(subprocess, "Popen", side_effect=launch):
            calls = iter([False, False, True])
            with self.assertRaises(InterruptedError):
                engine.run_encoder(cmd, lambda: next(calls))
            with self.assertRaises(subprocess.TimeoutExpired):
                engine.run_encoder(cmd, lambda: False, timeout=.05)
        self.assertEqual(len(spawned), 2)
        self.assertTrue(all(p.poll() is not None for p in spawned))

    def test_timeout_has_recovery_step_and_is_not_replayed(self):
        import subprocess
        q.refresh("店", sources(2))
        q.control("店", 0, "start", True)
        job = q.claim("店")
        with patch.object(q.planner, "authorized", return_value=(None, [])), \
                patch.object(q.planner, "plan", return_value=[{"shot": []}]), \
                patch.object(q, "verify", return_value=(Path("clip"), 30)), \
                patch.object(q.local_proof, "render", side_effect=subprocess.TimeoutExpired("private", 1)):
            q.run(job)
        row = next(r for r in q.status("店")["rows"] if r["id"] == job["id"])
        self.assertEqual(row["stage"], "失败")
        self.assertIn("超时", row["reason"])
        self.assertIn("缩短", row["reason"])
        self.assertNotIn("Timeout", row["reason"])
        self.assertNotEqual(q.claim("店")["id"], job["id"])
        self.assertFalse(list(q.HOME.glob("tmp*")))

    def test_linked_path_preserves_chinese_and_rejects_escape(self):
        import engine
        import library
        import video_index
        root = q.HOME / "视频"
        relative = Path(*(["多层目录 含空格"] * 30)) / "文件 名.mp4"
        path = root / relative
        disk = engine.media_path(path)
        disk.parent.mkdir(parents=True)
        self.addCleanup(self.remove_deep_file, disk, engine.media_path(root, extended=True))
        disk.write_bytes(b"test")
        info = dict(relative=relative.as_posix(), bytes=4, modified=disk.stat().st_mtime_ns)
        with patch.object(library, "POOL", root), patch.object(video_index, "POOL", root), \
                patch.object(video_index, "CACHE", q.HOME / "cache"), \
                patch.object(video_index, "sample_video", return_value=({}, [])):
            self.assertEqual(video_index.sample(path)[2]["relative"], relative.as_posix())
            self.assertEqual(library._linked_path(info).read_bytes(), b"test")
            for invalid in ("../outside.mp4", str(path)):
                with self.assertRaises(ValueError):
                    library._linked_path(dict(info, relative=invalid))
            disk.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                library._linked_path(info)

    @staticmethod
    def remove_deep_file(path, root):
        if not path.is_relative_to(root):
            raise ValueError("测试目录不匹配")
        path.unlink(missing_ok=True)
        for parent in path.parents:
            if parent == root:
                break
            parent.rmdir()

    def test_pause_and_resume(self):
        q.refresh("店", sources())
        q.control("店", 0, "a", True)
        old = q.claim("店")
        q.control("店", 1, "b", False)
        q.run(old, lambda: True)
        self.assertIsNone(q.claim("店"))
        q.control("店", 2, "c", True)
        new = q.claim("店")
        self.assertEqual(old["id"], new["id"])
        self.assertEqual(q.status("店")["used"], 1)

    def test_no_product_or_tags(self):
        seg = {
            "multi": True,
            "support": {"面条": 3, "夹起": 2},
            "objects": ["面条", "筷子"],
            "actions": ["夹起"],
            "start": 0,
            "end": 3,
        }
        with (
            patch.object(plan.shot_index, "get", return_value=(None, np.eye(512)[:1])),
            patch.object(
                plan.clip_evidence,
                "cached",
                return_value={"audio": "silent", "ocr": "ready"},
            ),
            patch.object(plan.scene_tags, "segments", return_value=[seg]),
        ):
            row = {"id": "a" * 64, "seconds": 4}
            self.assertEqual(len(plan.uploaded(row, "面条")), 1)
            seg["support"]["夹起"] = 1
            self.assertFalse(plan.uploaded(row, "面条"))
            self.assertFalse(plan.uploaded(row, "酱料"))

    def test_stale_and_moved(self):
        q.refresh("店", sources())
        q.control("店", 0, "a", True)
        job = q.claim("店")
        f = q.HOME / (job["id"] + ".mp4")
        f.write_bytes(b"test")
        receipt = {
            "source": sources()["主题0"][0],
            "rule": plan.RULE,
            "qc": {"issues": [], "seconds": 6},
            "at": b.now(),
            "plan": [],
            "sha": b.digest(f),
        }
        q.change(job, q.DONE, "测试", receipt)
        with (
            patch.object(q, "verify", return_value=(None, 180)),
            patch.object(q.local_proof, "render") as render,
        ):
            self.assertEqual(q.play("店", job["id"]), f)
            self.assertEqual(q.status("店")["rows"][0]["stage"], q.DONE)
            render.assert_not_called()
            f.write_bytes(b"changed")
            with self.assertRaises(HTTPException):
                q.play("店", job["id"])
        with patch.object(plan, "authorized", side_effect=ValueError("撤权")):
            self.assertEqual(q.status("店")["rows"][0]["stage"], "已失效")
            with self.assertRaises(HTTPException):
                q.play("店", job["id"])

    def test_control_api(self):
        worker = SimpleNamespace(wake=threading.Event(), initialized=True, note="正常")
        self.enterContext(patch.object(server.app.state, "stock", worker, create=True))
        client = TestClient(app.app, base_url=app.URL)
        self.addCleanup(client.close)
        url = "/films/p1/production"
        headers = {"X-JX": "1", "Origin": app.URL, "X-Local-Edit": "1"}
        data = {"shop": "店", "revision": 0, "request": "a" * 32, "enabled": True}
        self.assertEqual(client.post(url, json=data, headers=headers).status_code, 403)
        client.get("/films/")
        self.assertEqual(client.post(url, json=data).status_code, 403)
        self.assertEqual(
            client.post(
                url, json={**data, "shop": "假店"}, headers=headers
            ).status_code,
            403,
        )
        for wrong in [{"item": "bad"}, {"enabled": 1}, {"revision": -1}, {"path": "x"}]:
            self.assertEqual(
                client.post(url, json={**data, **wrong}, headers=headers).status_code,
                422,
            )
        a = client.post(url, json=data, headers=headers)
        self.assertEqual(a.status_code, 200)
        self.assertEqual(client.post(url, json=data, headers=headers).json(), a.json())
        self.assertEqual(client.get(url, params={"shop": "店"}).json()["revision"], 1)
        self.assertTrue(worker.wake.is_set())
