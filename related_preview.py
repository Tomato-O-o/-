"""Read-only selection of reusable footage and duplicate listing previews within one shop.

This module cannot bind a source, grant usage, generate a draft or approve a SKU.
"""

import json
import re

import library
import local_proof
import material_match
import product_query
import scene_mix
import sku_images
import sku_match
from p1 import base as b
from p1 import service


def photo(shop, product):
    if product.get("conflictingTitles") or not product.get("imageUrl"):
        return None
    return sku_images.load(sku_images.photo_path(shop, product), (768,))


def identical(shop, products, item):
    target = products.get(item)
    if not target or not target.get("name") or target.get("conflictingTitles"):
        return {}
    same = [
        other
        for other, p in products.items()
        if other != item
        and re.fullmatch("[1-9][0-9]{7,18}", other)
        and p.get("name") == target["name"]
        and not p.get("conflictingTitles")
    ]
    if not same:
        return {}
    image = photo(shop, target)
    if image is None:
        return {}
    out = {}
    for other in sorted(same):
        ref = photo(shop, products[other])
        if ref is not None and sku_images.np.array_equal(image, ref):
            out[other] = (
                image,
                b.fingerprint([shop, target, products[other], image.tolist()]),
            )
    return out


def related(item):
    if not re.fullmatch("[1-9][0-9]{7,18}", item):
        return {}
    with b.connect(b.CATALOG) as db:
        shops = material_match.shops(db)
        if len(shops) != 1:
            return {}
        shop = service.scope(shops[0])
        return identical(shop, b.products(db, shop), item)


def blocked(db, shop, key, item):
    for row in db.execute(
        "select data from material_audit where shop=? and asset=?", (shop, key)
    ):
        entry = json.loads(row[0])
        evidence = entry.get("evidence") or {}
        if evidence.get("candidate") == item and evidence.get("verdict") == "候选不符":
            return True
        if entry.get("itemId") == item and entry.get("action") in (
            "解除",
            "解除绑定",
            "已解除",
            "暂缓",
            "拒绝",
        ):
            return True
    return False


def compatible(row, held, target, image, views):
    raw = row.get("_beforeBinding", row)
    if scene_mix.UNSAFE_TITLE.search(target[0]) or not scene_mix.free_segment(row, held):
        return None
    scores = None
    if image is not None:
        scores = sku_images.independent_scores(
            sku_images.frames(raw, views), image, sku_images.usable_views(raw)
        )
        if not scores or scores[0] < .50 or scores[1] < .45:
            return None
    if not scene_mix.matches(raw, target, False, scores=scores):
        return None
    return scores or (None, None)


def reusable(row, links, held, item, target, twins):
    key = row["id"]
    owner = links.get(key)
    if owner not in twins or not scene_mix.free_segment(row, held):
        return False
    raw = row.get("_beforeBinding", row)
    if not service.current_source(key):
        return False
    with b.connect(b.CATALOG) as db:
        shops = material_match.shops(db)
        if len(shops) != 1 or blocked(db, service.scope(shops[0]), key, item):
            return False
    scores = compatible(raw, held, target, twins[owner][0], sku_images.views())
    # Independent raw-source evidence is required in addition to equal catalogue images.
    return bool(scores and scores[0] >= 0.72 and scores[1] >= 0.70)


def lookup(item):
    exact = local_proof.lookup(item)
    if exact:
        return exact
    twins = related(item)
    for owner in twins:
        path = local_proof.HOME / (owner + ".json")
        if not path.is_file():
            continue
        data = b.read(b.local(path, local_proof.HOME))
        if data.get("story") or sorted({s[0] for s in data["shots"]}) != data["keys"]:
            continue
        try:
            prior = local_proof.lookup(owner)
        except (FileNotFoundError, ValueError):
            continue
        if not prior:
            continue
        movie, meta = prior
        target = sku_match.profile(meta["name"])
        rows = [library.entry(k) for k in data["keys"]]
        links, held = material_match.edit_links(rows)
        if not all(
            links.get(row["id"]) == owner
            and reusable(row, links, held, item, target, twins)
            for row in rows
        ):
            continue
        version = b.fingerprint(
            ["related-1", twins[owner][1], data["facts"], meta["sha"]]
        )
        return movie, dict(
            meta,
            sha=version,
            relatedItem=owner,
            sourceCount=len(rows),
            note=f"找到 {len(rows)} 条相符原片。复用同店商品 {owner} 的试片，标题和主图特征一致。编号不同，规格待核实，仅预览，未上传。",
        )
    return None


def scored_target(row, query, image, views):
    """Score independent pictures even if the catalog name differs from the title."""
    raw = row.get("_beforeBinding", row)
    scores = None
    if image is not None:
        positions = sku_images.usable_views(raw)
        if len(positions) >= 2:
            scores = sku_images.independent_scores(sku_images.frames(raw, views), image, positions)
    return sku_match.interpretation(query, raw, scores), scores


def related_name(query, raw, target, scores):
    word = sku_match.known(raw)
    term = target[1]
    if not term or term in sku_match.UNKNOWN:
        return False
    if (sku_match.same_subject(word, term) or sku_match.coarse_match(word, term)
            or sku_match.exact_reference(scores)):
        return True
    # Semantic and photographic leads are diagnostic, never proof of a SKU by themselves.
    visual = sku_match.match_name(raw.get("_visualProduct") or "")
    return (sku_match.same_subject(visual, term) or
            query.leads(word, term) or sku_match.short_subject(word, target) or
            bool(scores and scores[0] >= .84 and scores[1] >= .72))


def scan(item, rows, held, *, decisions=None):
    with b.connect(b.CATALOG) as db:
        shops = material_match.shops(db)
        if len(shops) != 1:
            raise ValueError("请核实当前店铺")
        shop = service.scope(shops[0])
        product = b.products(db, shop).get(item)
        if not product or product.get("conflictingTitles"):
            raise ValueError("商品资料已变化")
        query = product_query.parse(product["name"])
        image = photo(shop, product)
        views = sku_images.views() if image is not None else {}
        accepted, related, targets, failures = {}, [], {}, {}
        if not scene_mix.UNSAFE_TITLE.search(query.title):
            for row in rows:
                key = row["id"]
                raw = row.get("_beforeBinding", row)
                target, scores = scored_target(row, query, image, views)
                if not related_name(query, raw, target, scores):
                    continue
                related.append(row)
                targets[key] = target
                if key in held or blocked(db, shop, key, item):
                    failures[key] = "history"
                elif not scene_mix.free_segment(row, held):
                    if row.get("indexState") != "ready":
                        failures[key] = "index"
                    elif not library.licensed(raw):
                        failures[key] = "usage"
                    else:
                        failures[key] = "restricted"
                elif image is not None and (not scores or scores[0] < .50 or scores[1] < .45):
                    failures[key] = "photo"
                else:
                    decision = scene_mix.subject_decision(raw, target, scores=scores)
                    if decisions is not None:
                        decisions[key] = decision
                    if decision.role == "primary":
                        accepted[key] = scores or (None, None)
                    else:
                        failures[key] = decision.role
    return product, accepted, related, targets, failures


def assess(item, rows, held):
    return scan(item, rows, held)[:2]


def shared_target(title, keys, targets):
    resolved = {targets[key] for key in keys if key in targets}
    if len(resolved) > 1:
        raise ValueError("所选原片指向不同的商品或形态，请分开核对")
    return next(iter(resolved), sku_match.profile(title))


def needs_review(row, target, scores, *, visual_label=""):
    """Only a verified subject can benefit from ignoring a non-visual prefix."""
    title, term, _ = target
    query = product_query.parse(title)
    raw = row.get("_beforeBinding", row)
    if sku_match.role_problem(raw, target):
        return True
    if not (visual_label or sku_match.visual_identity(raw) or scores and scores[0] is not None):
        return True
    if scores and scores[0] is not None and sku_match.exact_reference(scores):
        return False
    if not query.head:
        return False
    if (scores and scores[0] is not None and sku_match.known(raw) == term
            and query.presentation_prefix(term)):
        return False
    # Text can corroborate an already verified object, never supply its missing form.
    observed = " ".join((sku_match.known(raw), visual_label))
    if raw.get("canonical_source") == sku_match.labels.ASTRA:
        observed += " " + " ".join(x for x in raw.get("canonical_evidence") or [] if isinstance(x, str))
    if term not in query.head:
        return query.head not in observed
    prefix = query.modifier(term)
    return bool(prefix and prefix + term not in observed)


def trial_priority(row, target):
    """Apply the editor's own source checks before choosing a fallback by visual similarity."""
    import clip_evidence
    import editorial

    info = clip_evidence.cached(row["id"])
    if not clip_evidence.ready(info):
        return 0, False
    _, name, form = target
    profile = editorial.source_profile(
        info, name, canonical_product=name, product_form=form, item=row
    )
    if (
        profile["reason"]
        or profile["caution"]
        and not (profile["heard"] or profile["seen"])
    ):
        return -1, False
    literal = name in clip_evidence.transcript(
        info
    ) or name in clip_evidence.screen_text(info)
    priority = 3 * int(literal) + int(profile["heard"]) + int(profile["seen"])
    return priority, profile["heard"] and profile["seen"]


def gap_reason(target, failures):
    if scene_mix.UNSAFE_TITLE.search(target[0]):
        return "RESTRICTED", "商品涉及特殊适用人群或用途，自动试剪已暂停，请先核对商品资料"
    if not target[1] or target[1] in sku_match.UNKNOWN:
        return "UNKNOWN", "无法确定主商品，请核对完整品名、用途和配件后重选"
    if not failures:
        return "NO_MATCH", "未检索到与「" + target[1] + "」相符的原片，请核对品名和素材识别进度"
    kinds = set(failures.values())
    if kinds == {"history"}:
        return "HISTORY", "相关原片均有暂缓、旧登记待重审或历史不符记录，请在素材商品复核中查看"
    reasons = {
        "identity": "具体商品、形态或多帧证据不足",
        "formal_only": "缺少有效正式组或独立试剪证据",
        "conflict": "原片主品、形态或限定与选品冲突",
        "context": "仅有制作或搭配关系，不能作主片",
        "detail": "缺少指定外观或加工状态的独立实拍",
        "photo": "主图与独立实拍画面未通过核对",
        "usage": "没有可核实的使用授权",
        "index": "识别尚未就绪",
        "restricted": "原片限制复用或登记有冲突",
        "history": "历史复核拦截",
    }
    detail = "、".join(text for kind, text in reasons.items() if kind in kinds)
    return "EVIDENCE", detail + "，请在素材库核对相关原片"


def source_gap(rows, held, target, accepted):
    if accepted:
        return ""
    return gap_reason(target, {r["id"]: "history" if r["id"] in held else "identity"
                               for r in rows})[1]


def picker(shop, product):
    # Every live catalog row can contribute visual evidence, independent of filename.
    service.scope(shop)
    rows = library.catalog()
    _, held = material_match.edit_links(rows)
    decisions = {}
    saved, accepted, related, targets, failures = scan(product.id, rows, held, decisions=decisions)
    if saved["name"] != product.name or (
        product.imageUrl and saved.get("imageUrl") != product.imageUrl
    ):
        raise ValueError("商品信息已变化")
    base = sku_match.profile(product.name)
    # Prior delivery eligibility cannot override a veto or inherit a short-name trial.
    formal = [r for r in related if (r["id"] in accepted or failures.get(r["id"]) == "formal_only")
              and targets[r["id"]] == base
              and not sku_match.short_subject(sku_match.known(r.get("_beforeBinding", r)), base)]
    eligible = material_match.delivery_groups(formal, product.id, shop, product.name) if formal else {}
    code, message = ("", "") if eligible or accepted else gap_reason(base, failures)
    result = []
    for r in related:
        k = r["id"]
        target = targets[k]
        if k not in accepted and not (k in eligible and failures.get(k) == "formal_only"):
            continue
        score, second = accepted.get(k, (None, None))
        # Require both speech and on-screen text for automatic multi-source edits.
        priority, corroborated = trial_priority(r, target)
        proof = decisions[k].visual_label
        review = k not in accepted or needs_review(r, target, accepted[k], visual_label=proof)
        alias = sku_match.known(r.get("_beforeBinding", r)) != target[1] and not proof
        trial = not review and not alias and priority >= 0 and (score is not None or corroborated or bool(proof))
        match = {
            "tier": sku_match.HIGH if trial or k in eligible else sku_match.WAIT,
            "itemId": product.id,
            "canonical_product": target[1],
            "product_form": target[2],
            "visualScore": score,
            "secondFrame": second,
            "strong": trial,
        }
        result.append(
            {
                "id": k,
                "video": True,
                "name": r["name"],
                "usage": library.usage(r),
                "category": target[1],
                "process": {"indexState": "ready"},
                "ids": [],
                "labels": [target[1]],
                "selectedMatch": match,
                "deliveryGroup": eligible.get(k, ""),
                "stamp": material_match.facts(r.get("_beforeBinding", r))["stamp"],
                "sourceFit": {
                    "rank": priority + (score or 0),
                    "trial": trial,
                    "visualLabel": proof,
                    "role": "主片" if trial else "待核",
                    "corroborated": corroborated,
                    "reason": target[1]
                    + " · "
                    + (
                        "主品限定信息待核对"
                        if review or alias
                        else "口播或字幕待核对"
                        if priority < 0
                        else "多帧相符"
                        if score or proof
                        else "品名已核对，缺主图"
                        if corroborated
                        else "缺少交叉佐证，待核对"
                    ),
                },
            }
        )
    result.sort(key=lambda r: r["sourceFit"]["rank"], reverse=True)
    counts, detail_counts = {}, {}
    for key, kind in failures.items():
        if key in eligible and kind == "formal_only":
            continue
        detail_counts[kind] = detail_counts.get(kind, 0) + 1
        bucket = "identity" if kind in {"conflict", "context", "detail", "formal_only"} else kind
        counts[bucket] = counts.get(bucket, 0) + 1
    return {
        "shop": shop,
        "products": {product.id: saved},
        "rows": result,
        "reusable": True,
        "sourceTerm": result[0]["selectedMatch"]["canonical_product"] if result else base[1],
        "sourceGap": message,
        "sourceGapCode": code,
        "sourceGapCounts": counts,
        "sourceEvidence": detail_counts,
        "sourceSummary": "按本次商品核对，不改变原片归属",
    }
