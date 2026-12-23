import json
import sqlite3
import unittest
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException

import related_preview as rp
import sku_match
from test_sku_match import distinct_views, independent_pair

ITEM = "110000000001"
OTHER = "110000000002"


class ReuseTest(unittest.TestCase):
    def setUp(self):
        self.raw = {
            "id": "a" * 64,
            "name": "零食.mp4",
            "revision": 1,
            "video": True,
            "indexState": "ready",
            "tags": "已授权",
            "canonical_product": "苹果干",
            "canonical_source": sku_match.labels.ASTRA,
            "product_form": "果干",
        }
        distinct_views(self, self.raw)
        self.title = sku_match.profile("新疆苹果干切片")
        self.img = np.eye(1, 768)[0]
        self.views = {
            self.raw["id"]: independent_pair(self.img)
        }

    def test_trial_prioritizes_editor_evidence_and_keeps_specific_gap(self):
        from test_editorial import source

        with patch("clip_evidence.cached", return_value=source("苹果干", ["苹果干"])):
            self.assertEqual(rp.trial_priority(self.raw, self.title), (5, True))
        with patch(
            "clip_evidence.cached", return_value=source("不是苹果干", ["苹果干"])
        ):
            self.assertEqual(rp.trial_priority(self.raw, self.title), (-1, False))
        with patch("clip_evidence.cached", return_value=None):
            self.assertEqual(rp.trial_priority(self.raw, self.title), (0, False))
        self.assertIn(
            "暂缓", rp.source_gap([self.raw], {self.raw["id"]}, self.title, {})
        )
        self.assertIn(
            "具体商品",
            rp.source_gap(
                [dict(self.raw, canonical_source="文件名线索")], set(), self.title, {}
            ),
        )

    def test_duplicate_requires_consistent_names_and_identical_photo(self):
        products = {
            k: {"name": "苹果干", "id": k, "imageUrl": k} for k in (ITEM, OTHER)
        }
        with patch.object(rp, "photo", return_value=self.img):
            self.assertEqual(set(rp.identical("shop", products, ITEM)), {OTHER})
            products[OTHER]["conflictingTitles"] = True
            self.assertFalse(rp.identical("shop", products, ITEM))
            products[OTHER].pop("conflictingTitles")
        with patch.object(rp, "photo", side_effect=[self.img, np.roll(self.img, 1)]):
            self.assertFalse(rp.identical("shop", products, ITEM))
        with patch.object(rp, "photo", return_value=None):
            self.assertFalse(rp.identical("shop", products, ITEM))
        products[OTHER]["name"] = "苹果脆片"
        self.assertFalse(rp.identical("shop", products, ITEM))

    def test_original_evidence_not_previous_listing(self):
        duplicate = {self.raw["id"]: np.stack([self.img, self.img, np.roll(self.img, 1)])}
        self.assertIsNone(rp.compatible(self.raw, set(), self.title, self.img, duplicate))
        row = dict(self.raw, canonical_product="苹果脆片", _beforeBinding=self.raw)
        self.assertEqual(
            rp.compatible(row, set(), self.title, self.img, self.views), (1.0, 0.8)
        )
        self.assertIsNone(
            rp.compatible(
                row, set(), sku_match.profile("苹果脆片"), self.img, self.views
            )
        )
        self.assertIsNone(
            rp.compatible(row, set(), self.title, np.roll(self.img, 1), self.views)
        )
        self.assertIsNone(rp.compatible(row, set(), self.title, self.img, {}))
        self.assertIsNone(
            rp.compatible(row, {row["id"]}, self.title, self.img, self.views)
        )
        for changes in [
            {"archived": True},
            {"canonical_source": "旧商品标题"},
            {"tags": "禁止使用"},
            {"tags": "已授权 禁止复用"},
            {"tags": "已授权 商品ID-" + OTHER},
            {"product_form": "鲜果"},
            {"canonical_evidence": ["整颗"]},
        ]:
            with self.subTest(changes=changes):
                self.assertIsNone(
                    rp.compatible(
                        dict(self.raw, **changes),
                        set(),
                        self.title,
                        self.img,
                        self.views,
                    )
                )

    def test_picker_read_only_with_prior_usage_and_veto(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table material_audit(shop,asset,data)")
        product = rp.material_match.review.Item(id=ITEM, name="新疆苹果干切片")
        with (
            patch.object(rp.library, "catalog", return_value=[self.raw]),
            patch.object(
                rp.material_match,
                "edit_links",
                return_value=({self.raw["id"]: OTHER}, set()),
            ),
            patch.object(rp.b, "connect", return_value=db),
            patch.object(rp.material_match, "shops", return_value=["shop"]),
            patch.object(rp.service, "scope", return_value="shop"),
            patch.object(rp.b, "products", return_value={ITEM: product.model_dump()}),
            patch.object(rp, "photo", return_value=self.img),
            patch.object(rp.sku_images, "views", return_value=self.views),
        ):
            result = rp.picker("shop", product)
            self.assertEqual(len(result["rows"]), 1)
            self.assertNotIn("bound", result["rows"][0])
            self.assertEqual(result["rows"][0]["selectedMatch"]["itemId"], ITEM)
            self.assertEqual(db.total_changes, 0)
            db.execute(
                "insert into material_audit values(?,?,?)",
                (
                    "shop",
                    self.raw["id"],
                    json.dumps(
                        {"evidence": {"candidate": ITEM, "verdict": "候选不符"}}
                    ),
                ),
            )
            self.assertFalse(rp.picker("shop", product)["rows"])
            self.assertEqual(db.total_changes, 1)

    def test_formal_only_does_not_inherit_trial_and_requires_current_checks(self):
        product = rp.material_match.review.Item(id=ITEM, name="苹果干")
        target = sku_match.profile(product.name)
        self.raw.update(canonical_source="双视觉模型")
        decision = rp.scene_mix.subject_decision(self.raw, target)
        self.assertEqual(decision.role, "formal_only")
        self.assertFalse(rp.scene_mix.matches(self.raw, target, False))
        self.raw.update(product_form="鲜果")
        self.assertEqual(rp.scene_mix.subject_decision(self.raw, target).role, "conflict")

    def test_modes_reject_veto_and_require_visual_evidence(self):
        target = sku_match.profile("苹果干")
        with patch.object(rp, "trial_priority", return_value=(5, True)):
            decision = rp.scene_mix.subject_decision(self.raw, target)
            with patch.object(rp, "needs_review", return_value=True):
                fit = rp.source_fit(self.raw, target, (None, None), decision)
                self.assertTrue(fit["manual"])
                self.assertFalse(fit["trial"])
            for role in ("formal_only", "history", "detail", "conflict", "context", "identity", "photo"):
                with self.subTest(role=role):
                    denied = rp.scene_mix.SubjectDecision(role, role)
                    fit = rp.source_fit(self.raw, target, (1., 1.), denied)
                    self.assertFalse(fit["trial"] or fit["manual"])
                    self.assertEqual(fit["formalOnly"], role == "formal_only")
        with patch.object(rp, "trial_priority", return_value=(-1, False)):
            fit = rp.source_fit(self.raw, target, (1., 1.), decision)
            self.assertFalse(fit["manual"] or fit["trial"])

    def test_replay_cannot_turn_review_into_primary_or_support(self):
        import mix_preview as mix

        key = self.raw["id"]
        plan = [
            {"shot": [key, i * 2, duration], "role": role, "event": str(i)}
            for i, (duration, role) in enumerate([(2, "主片"), (1, "备菜"), (2, "主片")])
        ]
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table material_audit(shop,asset,data)")
        with (
            patch.object(rp.b, "connect", return_value=db),
            patch.object(rp.material_match, "shops", return_value=["shop"]),
            patch.object(rp.service, "scope", return_value="shop"),
            patch.object(rp.b, "products", return_value={ITEM: {"name": "苹果干"}}),
            patch.object(mix, "inventory", return_value=({key: self.raw}, {}, set())),
            patch.object(rp, "trial_priority", return_value=(5, True)),
            patch.object(rp, "needs_review", return_value=True),
            patch.object(rp.library, "source") as source,
        ):
            self.assertIn(key, rp.preview_sources(ITEM, [self.raw], set(), manual=True)[1])
            self.assertFalse(rp.support_allowed(ITEM, [self.raw], set()))
            with self.assertRaisesRegex(ValueError, "商品证据"):
                mix.live(ITEM, [], plan)
            with self.assertRaisesRegex(ValueError, "店铺"):
                rp.preview_sources(ITEM, [self.raw], set(), shop="other")
            for changes in ({"canonical_source": "双视觉模型"}, {"tags": "禁止使用"}, {"product_form": "鲜果"}):
                with (self.subTest(changes=changes), patch.dict(self.raw, changes),
                      self.assertRaisesRegex(ValueError, "商品证据")):
                    mix.live(ITEM, [key], plan)
            source.assert_not_called()

    def test_scope_and_intake(self):
        with (
            patch.object(rp.b, "read", return_value={"shop": "shop"}),
            self.assertRaises(HTTPException) as err,
        ):
            rp.picker("other", None)
        self.assertEqual(err.exception.status_code, 403)
        with patch.object(rp.material_match, "sync_items") as sync:
            self.assertEqual(
                rp.material_match.on_intake(dict(self.raw, samples=0), reuse=True),
                "按选品实时匹配",
            )
            sync.assert_not_called()
