"""Food identity, ingredient context segregation and stale review checks."""

import json
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import editorial
import pepper_story as story
import product_labels
import sku_match as sku


def evidence(speech, captions):
    return {
        "speech": [{"text": speech}],
        "screens": [
            {"time": i, "lines": [{"text": text}]} for i, text in enumerate(captions)
        ],
        "audio": "ready",
        "ocr": "ready",
    }


def event(**fields):
    return {
        "objects": ["青辣椒", "菜刀", "砧板"],
        "actions": ["斜切"],
        "source": "多模态抽帧",
        "risk": [],
        "independent": "可独立候选",
        "fit": ["3:4"],
        "safe": [[100, 2500]],
        "ocr": "",
        "speech": "",
        "id": "shot",
        "k": "a" * 64,
        **fields,
    }


class ContextTests(unittest.TestCase):
    def test_hawthorn(self):
        info = evidence(
            "这个就是贵州特产刺梨干，原料选得好，原料很新鲜", ["现在正是吃刺梨干的时候"]
        )
        decision = product_labels.food_identity(info)
        self.assertEqual(decision[:2], ("刺梨干", "OCR+口播"))
        profile = editorial.source_profile(info, "山楂片")
        self.assertIn("刺梨干", profile["reason"])
        target = sku.profile("山楂片干正宗无添加官方旗舰店特级原味山楂条")
        self.assertEqual(target[1], "山楂片")
        self.assertTrue(
            sku.variant_problem(
                {"category": "山楂片", "_observedFood": decision}, target
            )
        )
        self.assertFalse(
            sku.variant_problem(
                {
                    "category": "山楂片",
                    "canonical_source": "OCR",
                    "canonical_evidence": ["包装山楂片，红色圆片"],
                },
                target,
            )
        )
        self.assertIsNone(
            product_labels.food_identity(evidence("不是山楂片", ["山楂片"]))
        )
        self.assertIsNone(
            product_labels.food_identity(evidence("", ["加入山楂片", "配料山楂片"]))
        )

    def test_rice_identity_survives_manual_review(self):
        target = sku.profile("营养师推荐！七色糙米杂粮官方旗舰店五常五谷杂粮饭")
        self.assertEqual(target[1], "七色糙米")
        self.assertEqual(sku.profile("7色米杂粮饭")[1], "七色糙米")
        barley = product_labels.food_identity(evidence("", ["大麦", "大麦米"]))
        self.assertEqual(barley[0], "大麦仁")
        for name in ["杂粮", "大麦仁", "三色糙米", "七色糙米"]:
            raw = {"category": name, "canonical_source": "双视觉模型"}
            bound = {
                "category": "七色糙米",
                "canonical_source": "人工绑定",
                "_beforeBinding": raw,
            }
            self.assertTrue(sku.variant_problem(bound, target))
        ok = {
            "category": "七色糙米",
            "canonical_source": "Astra 高置信度",
            "canonical_evidence": ["七色糙米包装和多色混合米粒"],
        }
        self.assertEqual(sku.compare(ok, "七色糙米", target)[0], sku.HIGH)
        self.assertTrue(sku.variant_problem(ok, sku.profile("三色糙米")))

    def test_chili_is_not_a_sauce(self):
        self.assertEqual(story.role(event()), "切椒")
        self.assertEqual(
            story.role(event(objects=["青红椒", "豆皮结", "锅铲"], actions=["翻炒"])),
            "配菜",
        )
        for bad in (
            event(risk=["中部文字"]),
            event(objects=["花椒", "菜刀"]),
            event(ocr="购买豆瓣酱"),
            event(objects=["辣椒", "菜刀", "酱瓶"]),
            event(independent="待复核"),
            event(actions=[]),
        ):
            self.assertEqual(story.role(bad), "")
        self.assertTrue(sku.upload_problem([{"category": "辣椒酱"}], "蒜蓉辣椒酱"))

    def test_context_not_reusable_as_main_or_other_sku(self):
        clip = {"id": "aux", "category": "青辣椒", "video": True, "indexState": "ready"}
        title = "蒜蓉辣椒酱"
        with (
            patch.object(story.library, "licensed", return_value=True),
            patch.object(
                story.material_match,
                "facts",
                return_value={"ids": [], "group": "", "conflict": False},
            ),
        ):
            story.validate_sources([clip], "primary", {}, set(), title)
            for main, links, held in [
                ("aux", {}, set()),
                ("primary", {"aux": "2"}, set()),
                ("primary", {}, {"aux"}),
            ]:
                with self.assertRaises(ValueError):
                    story.validate_sources([clip], main, links, held, title)
            with self.assertRaises(ValueError):
                story.validate_sources(
                    [dict(clip, previewOnly=True)], "primary", {}, set(), title
                )

    def test_safe_range_and_source_change(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.executescript(
            "create table event(k,id,record,conflict,start);create table asset(k,state);"
        )
        e = event()
        db.execute("insert into asset values (?,?)", (e["k"], "成功"))
        db.execute(
            "insert into event values (?,?,?,?,?)",
            (e["k"], e["id"], json.dumps(e), 0, 100),
        )
        row = {
            "asset": e["k"],
            "event": e["id"],
            "role": "切椒",
            "start": 100,
            "end": 2300,
            "version": story.b.fingerprint(e),
        }
        story.validate_events(row, db, "main")
        for change in (
            {"version": "stale"},
            {"start": 0},
            {"end": 2501},
            {"role": "主片"},
        ):
            with self.assertRaises(ValueError):
                story.validate_events({**row, **change}, db, "main")
        self.assertFalse(story.sauce_ranges(db, e["k"]))
        db.execute("update event set conflict=1")
        with self.assertRaises(ValueError):
            story.validate_events(row, db, "main")

    def test_preview_api(self):
        client = TestClient(app.app, base_url=app.URL)
        self.addCleanup(client.close)
        path = "/assist/cooking-preview"
        payload = {"item": "1100000000001", "primary": "a" * 64}
        headers = {"X-Local-Edit": "1"}
        with (
            patch.object(story, "produce", return_value=None) as produce,
            patch.object(app.library, "entry", return_value={"id": payload["primary"]}),
            patch("related_preview.preview_allowed", return_value=False) as allowed,
        ):
            self.assertEqual(client.post(path, json=payload).status_code, 403)
            self.assertEqual(
                client.post(
                    path, json=dict(payload, shots=[]), headers=headers
                ).status_code,
                422,
            )
            with app.analysis_lock:
                self.assertEqual(
                    client.post(path, json=payload, headers=headers).status_code, 409
                )
            allowed.assert_not_called()
            self.assertEqual(client.post(path, json=payload, headers=headers).status_code, 409)
            allowed.assert_called_once_with(payload["item"], [{"id": payload["primary"]}], {payload["primary"]})
            produce.assert_not_called()
            allowed.return_value = True
            self.assertIsNone(client.post(path, json=payload, headers=headers).json())
            produce.assert_called_once_with(payload["item"], payload["primary"])
