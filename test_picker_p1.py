import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import editorial
import guanghe_stage
import local_proof
import sku_match as sku
from engine import np
from p1 import base as b


class PickerRegression(unittest.TestCase):
    def test_products(self):
        for title, term in [
            ("藜麦无边吐司全麦面包无蔗糖早餐", "吐司"),
            ("牛油果菜菜小馒头牛奶黄油面包儿童早餐", "牛油果小馒头"),
            ("全麦面包糖友控无糖精零食", "全麦面包"),
            ("正宗韩式火鸡面酱料不辣儿童官方旗舰店0脂微辣拌饭", "火鸡面酱"),
            ("新疆阿克苏苹果干切片晒苹果干", "苹果干"),
            ("正宗老北京甜面酱商用葱伴侣", "甜面酱"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(sku.profile(title)[1], term)

    def test_no_inherited_proof(self):
        for title, word, detail in [
            ("藜麦无边吐司", "面包", "黑全麦谷物餐包"),
            ("全麦面包糖友控", "面包", "高筋面粉"),
            ("牛油果菜菜小馒头", "馒头", "大米馒头"),
            ("韩式火鸡面酱料", "火鸡面", "一碗面条"),
        ]:
            product = {"id": "1", "name": title, "updated": "2026-12-22"}
            matcher = sku.Matcher("隔离", {"1": product}, "2026-12-22")
            matcher.photos["1"] = np.eye(1, 768, dtype="float32")[0]
            raw = {
                "category": word,
                "canonical_evidence": [detail],
                "canonical_source": "OCR",
            }
            item = {
                "_beforeBinding": raw,
                "canonical_product": title,
                "canonical_source": "人工绑定",
            }
            row = {"bound": "1", "state": "人工绑定", "usage": True}
            with patch.object(
                sku.images, "frames", return_value=np.stack([matcher.photos["1"]] * 3)
            ):
                self.assertEqual(matcher.classify(item, row, "1")[1]["tier"], sku.BLOCK)

    def test_sauce_and_toast_still_need_review(self):
        for title, name, detail in [
            ("北京甜面酱官方旗舰店葱伴侣", "甜面酱", "字幕多次出现甜面酱"),
            ("全麦吐司", "面包", "画面为方形切片吐司"),
        ]:
            matcher = sku.Matcher(
                "隔离",
                {"1": {"id": "1", "name": title, "updated": "2026-12-22"}},
                "2026-12-22",
            )
            v = np.eye(1, 768, dtype="float32")[0]
            matcher.photos["1"] = v
            item = {
                "category": name,
                "canonical_source": "OCR",
                "canonical_evidence": [detail],
                "indexState": "ready",
            }
            row = {"state": "待复核", "usage": True}
            from test_sku_match import distinct_views, independent_pair
            distinct_views(self, item)
            for frames, tier in [
                (independent_pair(v), sku.HIGH),
                ([v, v], sku.WAIT),
                ([v], sku.WAIT),
                ([v, v * 0.1], sku.WAIT),
            ]:
                with patch.object(sku.images, "frames", return_value=np.stack(frames)):
                    self.assertEqual(matcher.classify(item, row, "1")[1]["tier"], tier)
            self.assertTrue(sku.upload_problem([item], title))
            self.assertFalse(
                sku.upload_problem(
                    [dict(item, canonical_evidence=[detail + "包装"])], title
                )
            )

    def test_proof_is_read_only_and_versioned(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            TestClient(app.app, base_url=app.URL) as client,
        ):
            home = Path(temp)
            item = "10000000001"
            movie = home / "example"
            movie.write_bytes(b"local")
            sha = b.digest(movie)
            movie.rename(home / (sha + ".mp4"))
            b.save(
                home / (item + ".json"),
                {
                    "keys": ["a" * 64],
                    "shots": [["a" * 64, 0, 15]],
                    "facts": "v1",
                    "item": item,
                    "seconds": 15,
                    "sha": sha,
                    "note": "预览",
                },
            )
            url = "/assist/proof/" + item
            with (
                patch.object(local_proof, "HOME", home),
                patch("related_preview.related",return_value=[]),
                patch.object(local_proof, "live") as live,
                patch("related_preview.library.entry", return_value={"id": "a" * 64}),
                patch("related_preview.preview_allowed", return_value=True) as allowed,
            ):
                live.return_value = ("v1", {}, "苹果干")
                self.assertTrue(client.get(url).json()["previewOnly"])
                self.assertEqual(client.get(url + "?version=" + sha).content, b"local")
                self.assertEqual(client.get(url + "?version=stale").status_code, 409)
                self.assertEqual(
                    client.get(
                        url, headers={"Origin": "https://other.example"}
                    ).status_code,
                    403,
                )
                allowed.assert_called_with(item, [{"id": "a" * 64}], {"a" * 64})
                allowed.return_value = False
                self.assertIsNone(client.get(url).json())
                self.assertEqual(client.get(url + "?version=" + sha).status_code, 409)
                allowed.return_value = True
                live.return_value = ("v2", {}, "苹果干")
                self.assertEqual(client.get(url + "?version=" + sha).status_code, 409)

    def test_caption_and_upload(self):
        rows = [{"proof": {"focus": "苹果干", "feature": "切面状态"}} for _ in range(7)]
        with patch.object(editorial, "angle", return_value="切面状态"):
            text = editorial.script(rows, "苹果干", 0)
        self.assertGreaterEqual(sum(bool(line) for line in text), 3)
        self.assertFalse(any("切开" in line or "掰开" in line for line in text))
        self.assertIsNone(
            guanghe_stage.fill_offer(
                {"status": "仅供预览", "formEligible": True, "blockers": []}, None
            )
        )
        self.assertTrue(sku.upload_problem([{"category": "苹果干"}], "苹果干切片"))
