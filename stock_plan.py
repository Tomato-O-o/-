"""Product-independent storyboards from the shot index or a newly indexed upload."""

import re
from collections import defaultdict

import clip_evidence
import library
import material_match
import scene_mix as mix
import scene_tags
import shot_index
import sku_match
from p0_mvp.vectors import unit
from p1 import base as b
from p1 import service

RULE = "local-stock-2"
SKIP = re.compile(
    "吃|试食|送嘴|口播|介绍|讲解|缩略图|商标|品牌|图标|人像|罐装|瓶装|店名|店铺|卡通|模特|Logo|二维码|封面|价格|功效|赠品|抢购|视频号|水印|师傅|小黄车",
    re.IGNORECASE,
)
# Captions describe visible actions, never ingredients, texture, taste or SKU claims.
STEPS = (
    ("清洗|洗净", "洗净", 1),
    ("去皮|削皮|剥壳", "去皮", 1),
    ("浸泡|泡发", "浸泡", 1),
    ("铺晒|晾晒", "摊开晾晒", 1),
    ("掰开", "掰开看看", 2),
    ("切片|切段|切开|切块|切蛋", "切开看看", 2),
    ("拉伸|拉扯", "拉开细看", 2),
    ("切面|断面|展示内侧", "近看切面", 3),
    ("煸炒|翻炒|拌炒", "锅中翻炒", 4),
    ("炖煮|焖煮|煮沸", "锅中炖煮", 4),
    ("搅拌", "搅拌", 4),
    ("舀起|盛入碗|盛汤|捞出", "舀起一勺", 5),
    ("摆盘|装盘|盛盘|盛菜", "装盘", 6),
    ("浇料汁|淋汁", "淋上料汁", 7),
    ("夹起|夹取", "夹起看看", 8),
    ("展示成品|成品展示", "成品近看", 9),
    ("展示|特写|堆叠|拿取|手持|拿起|手捏|托举|抓起|舀|散落|落下|悬挂", "外观", 0),
)


def step(e):
    words = " ".join(e["actions"])
    if SKIP.search(" ".join([words, *e["objects"], e["ocr"]])):
        return None
    for pattern, label, order in STEPS:
        if re.search(pattern, words):
            if "剥壳" in words:
                label = "剥壳"
            if "棉线切" in words:
                label = "用棉线切开"
            if re.search("拉伸果肉|拉扯果肉", words):
                label = "拉开果肉"
            if "捞出" in words:
                label = "捞出"
            if "盛" in words and order == 5:
                label = "盛入碗中"
            if "展示内侧" in words:
                label = "内侧特写"
            if "煮沸" in words:
                label = "锅中煮沸"
            return order, label
    return None


def uploaded(row, term):
    """Read the local three-frame index without adding inferred labels to P0."""
    k = row["id"]
    raw = shot_index.get(k)
    if raw is None or not clip_evidence.ready(clip_evidence.cached(k)):
        return []
    segments = scene_tags.segments(row)
    if len(segments) != len(raw[1]):
        return []
    result = []
    for seg, vec in zip(segments, raw[1], strict=True):
        votes = seg.get("support", {})
        if not seg.get("multi") or votes.get(term, 0) < 2 or term not in seg["objects"]:
            continue
        acts = [a for a in seg["actions"] if votes.get(a, 0) >= 2]
        start, end = round(seg["start"] * 1000), round(seg["end"] * 1000)
        if start < 0 or end - start < 1400 or end > round(row["seconds"] * 1000):
            continue
        e = {
            "id": f"{k}-{start}-{end}",
            "k": k,
            "objects": seg["objects"],
            "actions": acts,
            "start": start,
            "end": end,
            "safe": [[start + 100, end - 100]],
            "ocr": "",
            "speech": "",
            "source": "本机三帧",
            "votes": votes,
        }
        if not acts or mix.RISK.search(" ".join([*e["objects"], *acts])):
            continue
        units = min(30, (end - start - 200) // 100)
        result.append(
            {
                "e": e,
                "stamp": b.fingerprint(e),
                "group": "",
                "vec": unit(vec),
                "units": units,
                "start": start + (end - start - units * 100) // 2,
                "rank": units,
            }
        )
    return result


def eligible(row, links, held):
    if not mix.free_segment(row, held):
        return ""
    row = row.get("_beforeBinding", row)
    if not sku_match.visual_identity(row) or len(sku_match.images.usable_views(row)) < 2:
        return ""
    if row.get("canonical_source") not in sku_match.STRONG | {"双视觉模型"}:
        return ""
    term = sku_match.known(row)
    if (
        not re.fullmatch("[一-鿿]{2,10}", term)
        or SKIP.search(term)
        or mix.RISK.search(term)
    ):
        return ""
    if sku_match.variant_problem(row, sku_match.profile(term)):
        return ""
    return term


def pool(shots, term):
    return [
        dict(s, step=step(s["e"]))
        for s in shots
        if mix.subject(s["e"], term) and step(s["e"]) and s["units"] >= 12
    ]


def signature(row, term, parts):
    row = row.get("_beforeBinding", row)
    return b.fingerprint(
        [
            RULE,
            term,
            material_match.facts(row),
            library.usage(row),
            row.get("canonical_source"),
            [[x["stamp"], x["start"], x["units"]] for x in parts],
        ]
    )


def candidates(cancel=lambda: False):
    idx = mix.index()
    frozen = service.assets(b.MANIFEST, b.MANIFEST.stat().st_mtime_ns)
    newkeys = {
        f.parent.name
        for f in b.LIB.glob("*/info.json")
        if re.fullmatch("[0-9a-f]{64}", f.parent.name) and f.parent.name not in frozen
    }
    rows = []
    bindings = material_match.manual_bindings()
    for key in sorted(set(idx) | newkeys):
        if cancel():
            raise InterruptedError
        try:
            row = library.entry(key, bindings=bindings)
        except (FileNotFoundError, ValueError):
            continue
        if row.get("video"):
            rows.append(row)
    links, held = material_match.edit_links(rows)
    found = defaultdict(list)
    for row in rows:
        if cancel():
            raise InterruptedError
        term = eligible(row, links, held)
        if not term:
            continue
        k = row["id"]
        parts = pool(uploaded(row, term) if k in newkeys else idx[k], term)
        if not parts and k not in newkeys:
            continue
        actions = {s["step"][1] for s in parts}
        units = sum(s["units"] for s in parts)
        viable = len(actions) >= 2 and units >= 50 and len(parts) >= 3
        score = (
            100 * int(k in newkeys)
            + 8 * len(actions)
            + min(12, len(parts))
            + 4 * sum(not s["e"]["ocr"] for s in parts)
        )
        found[term].append(
            {
                "key": k,
                "stamp": signature(row, term, parts),
                "ready": viable,
                "count": len(parts),
                "actions": sorted(actions),
                "score": score,
            }
        )
    return found


def authorized(term, source):
    k = source["key"]
    row = library.entry(k)
    if eligible(row, *material_match.edit_links([row])) != term:
        raise ValueError("原片已停用、授权变化或主体待核")
    if k in service.assets(b.MANIFEST, b.MANIFEST.stat().st_mtime_ns):
        if not service.current_source(k):
            raise ValueError("原片或授权版本已变化")
        shots = mix.index(k)[k]
    else:
        shots = uploaded(row, term)
    parts = pool(shots, term)
    if signature(row, term, parts) != source["stamp"]:
        raise ValueError("镜头索引或素材修订已变化")
    path = b.local(library.source(k), b.ROOT / "素材")
    if b.digest(path) != k:
        raise ValueError("原片内容已变化")
    return path, parts


def plan(term, parts, cancel=lambda: False):
    chosen = []
    for s in sorted(parts, key=lambda s: (not s["e"]["ocr"], s["rank"]), reverse=True):
        if cancel():
            raise InterruptedError
        label = s["step"][1]
        if any(mix.duplicate(s, old) for old in chosen) or sum(
            old["step"][1] == label for old in chosen
        ) >= (2 if label == "外观" else 1):
            continue
        if region := mix.crop(s["e"]["k"], s["start"], s["units"]):
            chosen.append(dict(s, crop=region))
        if len(chosen) == 6:
            break
    chosen.sort(key=lambda s: (s["step"][0], s["start"]))
    # Use a short finished-dish opening when the source starts with a serving shot.
    if any(s["step"][0] == 4 for s in chosen):
        for pos, s in enumerate(chosen):
            if s["step"][0] == 5 and s["start"] == min(x["start"] for x in chosen):
                chosen.insert(0, chosen.pop(pos))
                break
    units = sum(s["units"] for s in chosen)
    if units < 50 or len(chosen) < 3 or len({s["step"][1] for s in chosen}) < 2:
        return []
    for _ in range(units % 10):
        longest = max(chosen, key=lambda s: s["units"])
        if longest["units"] <= 10:
            return []
        longest["units"] -= 1
    import editorial
    captions = editorial.event_script(term, [s["e"] for s in chosen], [s["units"] / 10 for s in chosen])
    result = []
    cursor = 0
    for caption, s in zip(captions, chosen, strict=True):
        e = s["e"]
        label = s["step"][1]
        result.append(
            {
                "event": e["id"],
                "stamp": s["stamp"],
                "evidence": e["source"],
                "safe": e["safe"],
                "actions": e["actions"],
                "purpose": label,
                "frame": cursor,
                "frames": s["units"] * 3,
                "shot": [
                    e["k"],
                    s["start"] / 1000,
                    s["units"] / 10,
                    *s["crop"],
                    caption,
                ],
            }
        )
        cursor += s["units"] * 3
    return result
