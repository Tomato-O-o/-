"""Read-only selection of reusable footage and duplicate listing previews within one shop.

This module cannot bind a source, grant usage, generate a draft or approve a SKU.
"""

import json
import re

import library
import local_proof
import material_match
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
    if (
        scene_mix.UNSAFE_TITLE.search(target[0])
        or not scene_mix.free_segment(row, held)
        or not scene_mix.matches(raw, target, False)
    ):
        return None
    evidence = " ".join(
        str(v) for v in raw.get("canonical_evidence") or [] if isinstance(v, str)
    )
    for pattern in (
        "原味|奶油味|巧克力味|草莓味|焦糖味|五香味|椒盐味",
        "冻干|晒干|油炸",
        "带壳|去壳",
        "切片|整颗",
        "微辣|不辣|特辣",
    ):
        want = set(re.findall(pattern, target[0]))
        have = set(re.findall(pattern, evidence))
        if want and have and want.isdisjoint(have):
            return None
    if image is None:
        return (None, None)
    frames = sku_images.frames(raw, views)
    if frames is None or len(frames) < 2:
        return None
    values = sku_images.np.sort(frames @ image)
    if not (values[-1] >= 0.50 and values[-2] >= 0.45):
        return None
    return round(float(values[-1]), 5), round(float(values[-2]), 5)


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


def assess(item, rows, held):
    with b.connect(b.CATALOG) as db:
        shops = material_match.shops(db)
        if len(shops) != 1:
            raise ValueError("请核实当前店铺")
        shop = service.scope(shops[0])
        product = b.products(db, shop).get(item)
        if not product or product.get("conflictingTitles"):
            raise ValueError("商品资料已变化")
        target = sku_match.profile(product["name"])
        image = photo(shop, product)
        views = sku_images.views() if image is not None else {}
        accepted = {}
        for row in rows:
            key = row["id"]
            scores = compatible(row, held, target, image, views)
            if scores and not blocked(db, shop, key, item):
                accepted[key] = scores
    return product, accepted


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


def source_gap(rows, held, target, accepted):
    if accepted:
        return ""
    if scene_mix.UNSAFE_TITLE.search(target[0]):
        return "商品涉及特殊适用人群或用途，自动试剪已暂停，请先核对商品资料"
    if rows:
        eligible = [r for r in rows if scene_mix.free_segment(r, held)]
        if not eligible:
            return "相关原片处于暂缓、限制使用或未授权状态，请在素材库核对"
        if not any(scene_mix.matches(r, target, False) for r in eligible):
            return "相关原片缺少能确认具体商品和形态的证据，请补充包装或主体特写"
        return "相关原片未通过主图、规格或历史复核检查，请核对素材"
    need = sku_match.NEEDED.get(target[1])
    return "请补充" + need if need else ""


def picker(shop, product):
    # This picker has no write path to material_match, material_audit or source tags.
    service.scope(shop)
    target = sku_match.profile(product.name)
    rows = [
        r
        for r in library.catalog()
        if sku_match.known(r.get("_beforeBinding", r)) == target[1]
    ]
    _, held = material_match.edit_links(rows)
    saved, accepted = assess(product.id, rows, held)
    if saved["name"] != product.name or (
        product.imageUrl and saved.get("imageUrl") != product.imageUrl
    ):
        raise ValueError("商品信息已变化")
    result = []
    for r in rows:
        k = r["id"]
        if k not in accepted:
            continue
        score, second = accepted[k]
        # Require both speech and on-screen text for automatic multi-source edits.
        priority, corroborated = trial_priority(r, target)
        match = {
            "tier": sku_match.HIGH,
            "itemId": product.id,
            "canonical_product": target[1],
            "product_form": target[2],
            "visualScore": score,
            "secondFrame": second,
            "strong": priority >= 0 and (score is not None or corroborated),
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
                "stamp": material_match.facts(r.get("_beforeBinding", r))["stamp"],
                "sourceFit": {
                    "rank": priority + (score or 0),
                    "trial": priority >= 0,
                    "corroborated": corroborated,
                    "reason": target[1]
                    + " · "
                    + (
                        "口播或字幕待核对"
                        if priority < 0
                        else "多帧相符"
                        if score
                        else "品名已核对，缺主图"
                        if corroborated
                        else "按品类试剪"
                    ),
                },
            }
        )
    result.sort(key=lambda r: r["sourceFit"]["rank"], reverse=True)
    return {
        "shop": shop,
        "products": {product.id: saved},
        "rows": result,
        "reusable": True,
        "sourceTerm": target[1],
        "sourceGap": source_gap(rows, held, target, accepted),
        "sourceSummary": "按本次商品核对，不改变原片归属",
    }
