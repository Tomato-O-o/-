import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

import app
import mix_preview as preview
import scene_mix as mix
import sku_match


def event(objects, actions, **changes):
    return dict(
        {
            "objects": objects,
            "actions": actions,
            "source": "多模态抽帧",
            "independent": "可独立候选",
            "risk": [],
            "fit": ["3:4"],
            "speech": "",
            "ocr": "",
            "id": "one",
            "k": "a" * 64,
        },
        **changes,
    )


def shot(role, start, units, action):
    return {
        "role": role,
        "start": start,
        "units": units,
        "crop": [0, 1],
        "stamp": "one",
        "reason": "测试",
        "e": event(["食材"], [action]),
        "group": "",
        "vec": np.eye(2)[0],
    }


class MixTest(unittest.TestCase):
    def test_visual_detail_uses_distinct_physical_shots_and_local_objects(self):
        key = "b" * 64
        raw = {"id": key}
        first = {"k": key, "start": 0, "end": 900, "at": 300, "safe": [[0, 900]], "physical": [0],
                     "source": "多模态抽帧", "rawObjects": ["芒果脆片"], "rawActions": ["展示"],
                     "independent": "可独立候选", "risk": [], "legacy": [0, 900]}
        second = dict(first, start=900, end=2000, at=1200, safe=[[900, 2000]],
                      physical=[1], legacy=[900, 2000])

        def proof(other):
            with patch.object(mix, "observed_events", return_value=[first, other]):
                return mix.visual_detail(raw, ("芒果脆片",))

        self.assertEqual(proof(second), "芒果脆片")
        for changes in ({"k": "c" * 64}, {"physical": [0]}, {"at": 0}, {"legacy": [0, 900]},
                        {"rawObjects": ["芒果", "脆片"]}, {"rawObjects": ["芒果脆片", "配菜"]},
                        {"rawActions": ["切片制作"]}, {"source": "本地推测"},
                        {"rawObjects": [], "speech": "芒果脆片", "ocr": "芒果脆片"},
                        {"risk": ["模糊或黑帧"]}, {"independent": "仅供搭配"}):
            with self.subTest(changes=changes):
                self.assertFalse(proof(dict(second, **changes)))

    def test_relations(self):
        tea = event(["茶汤", "白杯"], ["倒茶"])
        cut = event(["青椒", "菜刀", "砧板"], ["切丝"])
        for term in ("葡萄干", "饼干", "榛子"):
            target = (term, term, "未明确")
            self.assertEqual(mix.relation(target, set(), tea)[0], "配饮")
            self.assertIsNone(mix.relation(target, set(), cut))
        for term in ("香肠", "面条", "豆腐", "拌饭调味汁"):
            target = (term, term, "未明确")
            self.assertEqual(mix.relation(target, set(), cut)[0], "备菜")
            self.assertIsNone(mix.relation(target, set(), tea))
        self.assertIsNone(mix.relation(("不辣拌面", "面条", "未明确"), {"辣椒"}, cut))
        self.assertIsNone(
            mix.relation(
                ("牛奶", "牛奶", "未明确"), set(), event(["牛奶", "玻璃杯"], ["倒入"])
            )
        )
        self.assertEqual(
            mix.relation(
                ("早餐豆浆", "豆浆", "未明确"), set(), event(["面包"], ["切片"])
            )[0],
            "茶点",
        )

    def test_audience_titles_use_normal_mix_and_shot_checks(self):
        target = ("饼干宝宝", "饼干", "未明确")
        tea = event(["茶汤", "白杯"], ["倒茶"])
        self.assertEqual(mix.relation(target, set(), tea)[0], "配饮")
        self.assertIsNone(mix.relation(target, set(), dict(tea, risk=["模糊或黑帧"])))
        for selected in ([], ["clip"]):
            with (self.subTest(selected=selected), patch.object(mix, "index", return_value={}),
                  patch.object(preview, "inventory", return_value=({}, {}, set())),
                  patch.object(preview.related_preview, "preview_sources",
                               return_value=({"name": target[0]}, {}, {}, {"clip": "history"})) as check):
                shots, reason = preview.choose("123", selected, target)
                self.assertFalse(shots)
                self.assertIn("历史", reason)
                check.assert_called_once_with("123", [], set(), manual=bool(selected))

    def test_novel_pair_requires_actual_context(self):
        target = ("小型折叠收纳架", "收纳架", "未明确")
        seen = mix.tokens(["收纳架", "运动外套", "手指", "杯子"])
        e = event(["运动外套", "双手"], ["折叠"])
        self.assertFalse(mix.relation(target, set(), e))
        self.assertEqual(mix.relation(target, seen, e)[0], "使用")
        self.assertFalse(mix.relation(target, seen, event(["手指", "杯子"], ["折叠"])))
        self.assertIsNone(mix.relation(target, seen, dict(e, actions=["展示"])))
        self.assertFalse(mix.tokens(["碎屑", "玻璃碗", "条状物", "果肉纤维"]))

    def test_untrusted_and_promotional_material(self):
        self.assertIsNone(
            mix.relation(
                ("酸枣面冲泡饮品", "酸枣面", "未明确"), set(), event(["面包"], ["掰开"])
            )
        )
        e = event(["辣椒", "菜刀"], ["切段"])
        for change in (
            {"source": "本地推测"},
            {"independent": "依赖前后文"},
            {"risk": ["字幕"]},
            {"ocr": "点击链接"},
            {"speech": "治疗"},
            {"fit": ["9:16"]},
            {"objects": ["包装", "辣椒", "菜刀"]},
            {"objects": ["辣椒酱", "菜刀"]},
        ):
            self.assertIsNone(
                mix.relation(
                    ("蒜蓉辣椒酱", "蒜蓉辣椒酱", "调味料"), {"辣椒"}, dict(e, **change)
                )
            )

    def test_identity(self):
        for term, wrong in (
            ("山楂片", "刺梨干"),
            ("吐司", "餐包"),
            ("七色糙米", "大麦仁"),
            ("甜面酱", "面条"),
        ):
            row = {"canonical_product": wrong, "canonical_source": "Astra 高置信度"}
            self.assertFalse(mix.matches(row, sku_match.profile(term), True))
            self.assertFalse(mix.subject(event([wrong], ["展示"], speech=term), term))
        self.assertFalse(mix.subject(event(["面包粉"], ["揉面"]), "面包"))

    def test_rights(self):
        row = {"id": "a", "video": True, "indexState": "ready", "tags": ""}
        with (
            patch.object(mix.library, "licensed", return_value=True),
            patch.object(
                mix.material_match,
                "facts",
                return_value={"conflict": False, "group": "", "ids": []},
            ),
        ):
            self.assertTrue(mix.permitted(row, {}, set()))
            self.assertFalse(mix.permitted(row, {"a": "another"}, set(), "item"))
            self.assertFalse(mix.permitted(row, {"a": "item"}, set()))
            self.assertFalse(mix.permitted(row, {}, {"a"}))
            for change in (
                {"tags": "不补镜"},
                {"tags": "禁止使用"},
                {"archived": True},
                {"previewOnly": True},
                {"shotEdits": [1]},
                {"indexState": "waiting"},
            ):
                self.assertFalse(mix.permitted(dict(row, **change), {}, set()))
        with patch.object(mix.library, "licensed", return_value=False):
            self.assertFalse(mix.permitted(row, {}, set()))

    def test_order_durations_and_deduplication(self):
        main = [
            shot("主片", 100, 25, "翻炒"),
            shot("主片", 4100, 21, "切片"),
            shot("主片", 6500, 21, "捞出"),
        ]
        extra = [shot("备菜", 12000, 24, "切丝")]
        shots = mix.timeline(main, extra, "肉片")
        self.assertEqual([s["shot"][1] for s in shots], [4.1, 12.0, 6.5, 0.1])
        self.assertEqual([s["role"] for s in shots], ["主片", "备菜", "主片", "主片"])
        self.assertEqual(round(sum(s["shot"][2] for s in shots), 2), 9)
        self.assertIn("示意", shots[1]["shot"][-1])
        self.assertFalse(mix.timeline(main[:1], extra, "肉片"))
        self.assertFalse(mix.timeline(main, [], "肉片"))
        self.assertTrue(mix.duplicate(main[0], main[1]))
        self.assertTrue(mix.duplicate(main[0], dict(main[0], vec=np.eye(2)[1])))
        for units in range(10, 31):
            for support in range(10, 25):
                plan = mix.timeline(
                    [dict(s, units=units) for s in main],
                    [dict(extra[0], units=support)],
                    "肉片",
                )
                if plan:
                    total = sum(round(s["shot"][2] * 10) for s in plan)
                    self.assertEqual(total % 10, 0)
                    self.assertLessEqual(plan[1]["shot"][2] * 10, total * 0.35)
                    self.assertGreaterEqual(total, 50)
                    self.assertTrue(all(s["shot"][2] >= 1 for s in plan))

    def test_ocr(self):
        with (
            patch.object(mix.library, "source", return_value="path"),
            patch.object(mix.clip_evidence, "cached", return_value=None),
            patch.object(mix.clip_evidence, "read_frame") as read,
        ):
            for n, line in enumerate(
                [
                    {"text": "上架", "top": 0.4, "bottom": 0.5},
                    {"text": "优惠", "top": 0.01, "bottom": 0.1},
                ]
            ):
                read.return_value = [line]
                self.assertIsNone(mix.crop("demo", n, 12))
            read.return_value = [{"text": "好吃", "top": 0.86, "bottom": 0.9}]
            self.assertLess(mix.crop("demo", 10, 12)[1], 0.86)

    def test_api(self):
        item = "123456789"
        data = {"item": item, "sources": []}
        headers = {"X-Local-Edit": "1"}
        url = "/assist/combinations"
        with (
            patch.object(app.autoindex.Worker, "resume"),
            TestClient(app.app, base_url=app.URL) as client,
            patch.object(
                preview, "produce", return_value={"available": False}
            ) as produce,
        ):
            self.assertEqual(client.post(url, json=data).status_code, 403)
            for changes in [
                {"item": "0"},
                {"sources": ["a" * 64] * 7},
                {"sources": ["abc"]},
                {"shots": []},
                {"path": "fake"},
            ]:
                self.assertEqual(
                    client.post(
                        url, json=dict(data, **changes), headers=headers
                    ).status_code,
                    422,
                )
            with app.analysis_lock:
                self.assertEqual(
                    client.post(url, json=data, headers=headers).status_code, 409
                )
            self.assertFalse(
                client.post(url, json=data, headers=headers).json()["available"]
            )
            produce.assert_called_once_with(item, [])
            self.assertEqual(
                client.get(url + "/" + item + "?version=bad").status_code, 409
            )
        with self.assertRaises(ValueError):
            preview.produce(item, ["a" * 64] * 2)
