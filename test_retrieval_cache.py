"""The reusable part of retrieval contains visual evidence, never admission decisions."""
import json
import os
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

import library
import related_preview as preview
import sku_images as images
import sku_match
from test_sku_match import distinct_views


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "id": "c" * 64, "name": "source.mp4", "revision": 1, "tags": "已授权",
            "canonical_source": sku_match.labels.ASTRA, "canonical_product": "黑豆",
            "indexState": "ready", "product_form": "未明确",
        }
        distinct_views(self, self.row)
        images.clear_snapshot()
        self.addCleanup(images.clear_snapshot)
        self.key = self.row["id"]
        self.photo = np.eye(1, 768, dtype=np.float32)[0]
        self.index = {self.key: self.vectors(1, .75, .25)}
        self.item = SimpleNamespace(id="12345678900", name="黑豆", imageUrl="local")
        self.saved = {"id": self.item.id, "name": self.item.name, "imageUrl": self.item.imageUrl}
        self.held = set()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("create table material_audit(shop,asset,data)")
        for module, name, result in (
            (preview.b, "connect", self.db),
            (preview.b, "products", {self.item.id: self.saved}),
            (preview.material_match, "shops", ["shop"]),
            (preview.material_match, "edit_links", ({}, self.held)),
            (preview.material_match, "delivery_groups", {}),
            (preview.service, "scope", "shop"),
            (preview.scene_mix, "observed_events", []),
            (preview, "trial_priority", (5, True)),
            (library, "catalog", [self.row]),
            (images, "views", self.index),
        ):
            self.enterContext(patch.object(module, name, return_value=result))
        self.path = images.photo_path("shop", self.saved)
        images.store(self.path, self.photo)

    def vectors(self, *scores):
        return np.stack([score * self.photo + np.sqrt(1 - score**2) * np.roll(self.photo, j)
                         for j, score in enumerate(scores, 1)]).astype("float32")

    def pick(self):
        return preview.picker("shop", self.item)

    def compare(self):
        with images.without_snapshot():
            expected = self.pick()
        self.assertEqual(self.pick(), expected)
        self.assertEqual(self.pick(), expected)
        return expected

    def scores(self, shop="shop"):
        return images.catalog_scores(shop, [self.row], self.index, self.photo)

    def test_ties_independent_angles_and_thresholds(self):
        for values in [
            (1, .72, .72), (.84, .84, .3), (.499994, .45, .1),
            (.500005, .449995, .1), (.99999, .719994, .4), (.75, .74, .73),
        ]:
            with self.subTest(values=values):
                self.index[self.key][:] = self.vectors(*values)
                self.compare()
        self.index[self.key][:] = self.photo
        self.assertFalse(self.compare()["rows"])
        self.index[self.key][2] = self.vectors(.79)[0]
        result = self.compare()["rows"][0]["selectedMatch"]
        self.assertEqual((result["visualScore"], result["secondFrame"]), (1., .79))

    def test_visual_comparison_precedes_name_disagreement(self):
        self.row.update(canonical_product="绿茶")
        with patch.object(images, "_score", wraps=images._score) as fast, patch.object(
            images, "independent_scores", wraps=images.independent_scores
        ) as scalar:
            self.assertFalse(self.pick()["rows"])
            self.assertEqual(fast.call_count + scalar.call_count, 1)

    def test_no_permission_history_or_final_qualification_reused(self):
        self.assertTrue(self.compare()["rows"][0]["sourceFit"]["trial"])
        self.held.add(self.key)
        self.assertEqual(self.pick()["sourceGapCode"], "HISTORY")
        self.held.clear()
        with patch.object(preview, "trial_priority", return_value=(-1, False)):
            fit = self.pick()["rows"][0]["sourceFit"]
            self.assertFalse(fit["manual"] or fit["trial"])
        with patch.dict(self.row, tags="禁止使用"):
            self.assertEqual(self.compare()["sourceEvidence"], {"usage": 1})
        self.db.execute("insert into material_audit values(?,?,?)", (
            "shop", self.key, json.dumps({"itemId": self.item.id, "action": "拒绝"})
        ))
        self.assertEqual(self.pick()["sourceGapCode"], "HISTORY")

    def test_live_authorization_even_when_size_and_timestamp_are_restored(self):
        self.row["tags"] = ""
        roster = library.BASE / "operations-20261217.json"
        roster.write_text(json.dumps({"ids": [self.key]}), "utf8")
        self.assertTrue(self.pick()["rows"])
        mtime = roster.stat().st_mtime_ns
        roster.write_text(json.dumps({"ids": ["a"*64]}), "utf8")
        os.utime(roster, ns=(mtime, mtime))
        self.assertFalse(self.pick()["rows"])
        policy = library.BASE / "import-authorization.json"
        policy.write_text('{"importedVideos":true}', "utf8")
        self.assertTrue(self.pick()["rows"])
        policy.write_text('{"importedVideos":false}', "utf8")
        self.assertFalse(self.pick()["rows"])

    def test_photo_replacement_metadata_and_manual_edit(self):
        self.assertTrue(self.compare()["rows"])
        images.store(self.path, -self.photo)
        self.assertFalse(self.compare()["rows"])
        images.store(self.path, self.photo)
        self.row.update(revision=2, samples=0)
        self.assertFalse(self.compare()["rows"])
        self.row.update(revision=3, samples=4)
        with patch.dict(self.row, _beforeBinding=dict(self.row, canonical_product="绿茶")):
            self.assertFalse(self.compare()["rows"])
        self.assertTrue(self.compare()["rows"])

    def test_only_current_frames_and_complete_files_are_usable(self):
        self.index.clear()
        path = images.cache("frames", self.key, self.row.get("modified"), self.row["bytes"])
        images.store(path, self.vectors(1., .85, .65))
        self.assertTrue(self.compare()["rows"])
        path.write_bytes(b"partial")
        with self.assertLogs(images.LOG, level="WARNING"):
            self.assertFalse(self.compare()["rows"])
        images.store(path, self.vectors(1., .85, .65))
        self.assertTrue(self.pick()["rows"])
        folder = library.directory(self.key)
        for i in images.VIEW_IDS[:2]:
            Image.new("RGB", (144, 144)).save(folder / f"{i}.jpg")
        self.assertFalse(self.compare()["rows"])
        (folder / "3.jpg").unlink()
        self.assertFalse(self.compare()["rows"])

    @unittest.skipUnless(os.name == "nt", "Windows directory notifications")
    def test_rebuild_on_index_import_shop_and_model_switch(self):
        with patch.object(images, "_build", wraps=images._build) as build:
            self.assertEqual(self.scores(), [(1., .75)])
            self.scores()
            self.assertEqual(build.call_count, 1)
            self.assertFalse(images._snapshot.entries[0].vectors.flags.writeable)
            self.row["revision"] += 1
            self.scores()
            self.index[self.key][:] = self.vectors(.8, .7, .6)
            self.assertEqual(self.scores(), [(.8, .7)])
            (library.BASE / "imported").mkdir()
            self.scores()
            (library.BASE / images.product_evidence.VERSION).write_bytes(b"reindexed")
            self.scores()
            self.scores("other")
            with patch.object(images.multiframe.fetch_siglip, "REV", "new"):
                self.scores("other")
            self.assertEqual(build.call_count, 7)
            self.assertLessEqual(images.snapshot_info()["reserved"], images.SNAPSHOT_LIMIT)

    @unittest.skipUnless(os.name == "nt", "Windows directory notifications")
    def test_failure_or_change_during_read_never_publishes_old_scores(self):
        expected = self.pick()
        with patch.object(images, "_score", side_effect=OSError("unavailable")), self.assertLogs(images.LOG):
            self.assertEqual(self.pick(), expected)
        self.assertEqual(images.snapshot_info()["rows"], 0)
        original = images._prepare

        def interrupted(*args):
            result = original(*args)
            self.index[self.key][:] = -self.photo
            return result

        with patch.object(images, "_prepare", side_effect=interrupted), self.assertLogs(images.LOG):
            self.assertFalse(self.pick()["rows"])
        self.assertEqual(images.snapshot_info()["rows"], 0)

    def test_sorted_gallery_after_reorder_and_a_stale_group(self):
        second = dict(self.row, id="d"*64)
        distinct_views(self, second)
        self.index[second["id"]] = self.vectors(.92, .76, .3)
        rows = [second, self.row]
        with patch.object(library, "catalog", return_value=rows):
            self.assertEqual([r["id"] for r in self.compare()["rows"]], [self.key, second["id"]])
            rows.reverse()
            self.compare()
            second.update(canonical_source="双视觉模型")
            with patch.object(preview.material_match, "delivery_groups", return_value={second["id"]: self.item.id}):
                result = self.compare()["rows"]
                self.assertEqual(len(result), 2)
                self.assertTrue(result[-1]["sourceFit"]["formalOnly"])
                self.assertFalse(result[-1]["sourceFit"]["trial"])
            self.assertEqual(len(self.compare()["rows"]), 1)

    @unittest.skipUnless(os.name == "nt", "Windows directory notifications")
    def test_same_size_reindex_with_restored_mtime_reloads_vectors(self):
        evidence = images.product_evidence
        path = library.BASE / evidence.VERSION
        path.parent.mkdir(parents=True, exist_ok=True)
        labels = evidence.LABELS

        def replace(vector):
            en = np.ones((len(labels), 768), np.float32)
            cn = np.ones((len(labels), 512), np.float32)
            with path.open("wb") as stream:
                np.savez(stream, labels=labels, ids=[self.key], vectors=[vector],
                         en=en, cn=cn, emean=0, estd=1, cmean=0, cstd=1)

        self.addCleanup(library.invalidate_index)
        replace(self.index[self.key])
        revision = library.file_revision(path)
        self.assertTrue(self.pick()["rows"])
        self.assertTrue(np.array_equal(evidence.load(path, revision)[0][self.key], self.index[self.key]))
        replace(-self.index[self.key])
        os.utime(path, ns=(revision[3], revision[3]))
        self.assertEqual(library.file_revision(path), revision)
        with images.gallery("shop"):
            fresh = evidence.load(path, revision)[0]
        self.assertTrue(np.array_equal(fresh[self.key], -self.index[self.key]))
        self.assertIsNone(images._snapshot)

    def test_bad_vocabulary_falls_back_to_original_scoring(self):
        with images.without_snapshot():
            expected = self.pick()
        with patch.object(preview, "_normalizer", side_effect=OSError("unavailable")), self.assertLogs(preview.LOG):
            self.assertEqual(self.pick(), expected)

    def test_batched_pixels_match_scalar_at_boundaries_and_duplicates(self):
        rng = np.random.default_rng(2601)
        source = rng.integers(0, 240, (48, 48, 3), dtype=np.uint8)
        folder = library.directory(self.key)
        for bright in (115, 116, 117, 229, 230, 231, 232, 2304):
            frame = np.zeros_like(source)
            frame.reshape(-1, 3)[:bright] = source.reshape(-1, 3)[:bright] // 2 + 18
            paths = []
            for i, pixels in zip(images.VIEW_IDS, (frame, source, source + 1), strict=True):
                path = folder / f"{i}.jpg"
                Image.fromarray(pixels).save(path, format="PNG")
                paths.append((path, library.file_revision(path)))
            batch = np.stack((frame, source, source + 1)).astype(np.float32)
            expected = images._usable_views(tuple(paths))
            self.assertEqual(images._distinct_frames(batch), [expected])
            self.assertEqual(images._read_chunk([self.row]), [expected])
            self.assertNotIn(2, expected)

    @unittest.skipUnless(os.name == "nt", "Windows directory notifications")
    def test_cold_workers_keep_order_and_discard_partial_reads(self):
        second = dict(self.row, id="b"*64)
        distinct_views(self, second)
        self.index[second["id"]] = self.vectors(.88, .82, .7)
        rows = [self.row, second] * 33
        images._usable_views.cache_clear()
        with patch.object(images, "_read_chunk", wraps=images._read_chunk) as chunks:
            result = images.catalog_scores("shop", rows, self.index, self.photo)
            self.assertEqual(result, [(1., .75), (.88, .82)] * 33)
            self.assertGreater(chunks.call_count, 1)
        (library.directory(second["id"]) / "2.jpg").write_bytes(b"partial")
        with self.assertLogs(images.LOG):
            self.assertIsNone(images.catalog_scores("shop", rows, self.index, self.photo))
        self.assertEqual(images.snapshot_info()["rows"], 0)

    def test_missing_notification_or_bad_dimensions_fall_back(self):
        with images.without_snapshot():
            expected = self.pick()
        if os.name == "nt":
            with (patch.object(library, "DirectoryWatch", side_effect=OSError("missing")),
                  self.assertLogs(images.LOG)):
                self.assertEqual(self.pick(), expected)
        self.index[self.key] = self.vectors(1, .75)
        self.assertEqual(self.compare(), expected)
        self.assertEqual(images.snapshot_info()["rows"], 0)

    def test_parallel_reads_budget_and_disabled_path(self):
        with images.without_snapshot():
            self.assertIsNone(self.scores())
            expected = self.pick()
        with patch.object(images, "SNAPSHOT_LIMIT", 1):
            self.assertEqual(self.pick(), expected)
            self.assertEqual(images.snapshot_info()["rows"], 0)
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(self.scores, ["shop"] * 12))
        if os.name == "nt":
            self.assertEqual(results, [[(1., .75)]] * 12)
        else:
            self.assertEqual(results, [None] * 12)
        self.assertTrue(images.snapshot_enabled())
