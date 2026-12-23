"""Read-only shop access. Local combination proofs are never publication jobs."""

import json
import re
import tempfile
from pathlib import Path

import library
import local_proof
import material_match
import related_preview
import scene_mix as mix
import sku_match
from p1 import base as b
from p1 import service

HOME = b.HOME / "自动搭配"
RULE = "mix-7"


def current(item):
    if not re.fullmatch("[1-9][0-9]{7,18}", item):
        raise ValueError("商品编号无效")
    with b.connect(b.CATALOG) as db:
        names = material_match.shops(db)
        if len(names) != 1:
            raise ValueError("请先核对店铺")
        shop = service.scope(names[0])
        product = b.products(db, shop).get(item)
        if not product or product.get("conflictingTitles"):
            raise ValueError("商品信息有变")
        return shop, product["name"], product.get("imageUrl")


def inventory(keys):
    bindings = material_match.manual_bindings()
    rows = {}
    for key in sorted(keys):
        try:
            rows[key] = library.entry(key, bindings=bindings)
        except (ValueError, FileNotFoundError):
            continue
    links, held = material_match.edit_links(list(rows.values()))
    return rows, links, held


def clean(s, chosen):
    if any(mix.duplicate(s, old) for old in chosen):
        return None
    key = s["e"]["k"]
    if not any(old["e"]["k"] == key for old in chosen) and not service.current_source(
        key
    ):
        return None
    region = mix.crop(key, s["start"], s["units"])
    return dict(s, crop=region) if region else None


def choose(item, selected, target):
    if mix.UNSAFE_TITLE.search(target[0]):
        return [], related_preview.gap_reason(target, {})[1] + "。"
    idx = mix.index()
    rows, _, held = inventory(selected or idx)
    saved, usable, targets, failures = related_preview.preview_sources(
        item, list(rows.values()), held, manual=bool(selected)
    )
    if saved["name"] != target[0] and sku_match.profile(saved["name"]) != target:
        raise ValueError("商品资料已变化")
    if not usable:
        return [], related_preview.gap_reason(target, failures)[1] + "。"
    candidates = {
        key: [s for s in idx.get(key, []) if mix.subject(s["e"], targets[key][1])]
        for key in usable
    }
    primary = [k for k, v in candidates.items() if len(v) >= (1 if selected else 2)]
    if selected and set(primary) != set(selected):
        return [], "指定原片中有未能确认主体的镜头。"
    term = target[1]
    primary.sort(
        key=lambda k: (
            usable[k][1] or 0,
            len({str(s["e"]["actions"]) for s in candidates[k]}),
            sum(s["rank"] for s in candidates[k]),
        ),
        reverse=True,
    )
    # Unconfirmed sources never establish the identity of another source.
    groups = [selected] if selected else [[k] for k in primary[:4]]
    best = "缺少能独立辨认" + term + "的主片，不能用搭配镜头代替。"
    for keys in groups:
        target = related_preview.shared_target(saved["name"], keys, targets)
        term = target[1]
        main = []
        buckets = {
            k: sorted(candidates[k], key=lambda s: s["rank"], reverse=True)
            for k in keys
        }
        while any(buckets.values()) and len(main) < max(5, len(keys)):
            for k in keys:
                pool = buckets[k]
                if not pool:
                    continue
                seen = [s["e"]["actions"] for s in main]
                s = max(
                    pool, key=lambda s: s["rank"] - 17 * (s["e"]["actions"] in seen)
                )
                pool.pop(next(i for i, r in enumerate(pool) if r is s))
                if sum(old["e"]["actions"] == s["e"]["actions"] for old in main) >= 2:
                    continue
                if shot := clean(s, main):
                    main.append(dict(shot, role="主片", reason="画面识别到" + term))
        if len(main) < 2 or {s["e"]["k"] for s in main} != set(keys):
            continue
        units = sum(s["units"] for s in main)
        if units < 33:
            best = "主商品可用时长不足，无法保证主片占比。"
            continue
        best = "没有找到与主片内容相符且可用的搭配镜头。"
        shared = set().union(*(mix.tokens(s["e"]["objects"]) for s in main)) - {term}
        options = []
        for key, items in idx.items():
            for s in items:
                rel = mix.relation(target, shared, s["e"])
                if rel:
                    role, reason, weight = rel
                    if key in keys and (weight < 18 or role not in ("备菜", "备料")):
                        continue
                    affinity = max(s["vec"] @ m["vec"] for m in main)
                    score = (
                        s["rank"]
                        + weight
                        + 8 * affinity
                        + 5 * ("倒茶" in s["e"]["actions"])
                        + 22 * (key in keys)
                    )
                    options.append(dict(s, role=role, reason=reason, score=score))
        options.sort(key=lambda s: s["score"], reverse=True)
        others, _, blocked = inventory({s["e"]["k"] for s in options})
        allowed = related_preview.support_allowed(
            item, [r for k, r in others.items() if k not in keys], blocked
        )
        extra = []
        for s in options:
            key = s["e"]["k"]
            if (
                key not in others
                or (key not in keys and key not in allowed)
                or not mix.free_segment(others[key], blocked)
                or len(sku_match.images.usable_views(others[key])) < 2
                or any(
                    old["role"] == s["role"] or old["e"]["k"] == key for old in extra
                )
            ):
                continue
            if extra and (
                extra[0]["e"]["k"] in keys
                or key in keys
                or not (
                    s["role"] in ("备菜", "佐餐")
                    and shared
                    & mix.tokens(s["e"]["objects"])
                    & mix.tokens(extra[0]["e"]["objects"])
                )
            ):
                continue
            budget = units // 2 - sum(old["units"] for old in extra)
            if budget < 10:
                break
            part = dict(s, units=min(s["units"], budget, 24))
            if shot := clean(part, main + extra):
                extra.append(shot)
                if len(extra) == 2:
                    break
        extra.sort(key=lambda s: s["role"] != "备菜")
        if plan := mix.timeline(main, extra, term):
            return plan, ""
    return [], best


def live(item, selected, plan):
    product = current(item)
    main = {s["shot"][0] for s in plan if s["role"] == "主片"}
    extra = {s["shot"][0] for s in plan if s["role"] != "主片"}
    if (
        not main
        or not extra
        or (selected and main != set(selected))
        or (not selected and len(main) != 1)
    ):
        raise ValueError("组合来源不符")
    if plan[0]["role"] != "主片" or plan[-1]["role"] != "主片":
        raise ValueError("缺少主片")
    total = sum(round(s["shot"][2] * 10) for s in plan)
    support = sum(round(s["shot"][2] * 10) for s in plan if s["role"] != "主片")
    if (
        not 50 <= total <= 600
        or total % 10
        or support * 100 > total * 35
        or len({s["event"] for s in plan}) != len(plan)
    ):
        raise ValueError("组合比例或时长无效")
    rows, _, held = inventory(main | extra)
    files = {}
    evidence = []
    if not (main | extra) <= rows.keys():
        raise ValueError("素材信息已变化")
    saved, usable, targets, _ = related_preview.preview_sources(
        item, [rows[k] for k in main], held, manual=bool(selected), shop=product[0]
    )
    if not main <= usable.keys() or extra - main != related_preview.support_allowed(
        item, [rows[k] for k in extra - main], held, product[0]
    ):
        raise ValueError("主片或搭配镜头的商品证据已变化")
    if saved["name"] != product[1] or saved.get("imageUrl") != product[2]:
        raise ValueError("商品资料已变化")
    target = related_preview.shared_target(product[1], main, targets)
    for k in sorted(main | extra):
        row = rows[k]
        if (
            not mix.free_segment(row, held)
            or len(sku_match.images.usable_views(row)) < 2
            or (k in main and k not in usable)
            or not service.current_source(k)
        ):
            raise ValueError("素材信息已变化")
        files[k] = library.source(k)
        if b.digest(files[k]) != k:
            raise ValueError("素材已变化")
        evidence.append(
            [k, material_match.facts(row.get("_beforeBinding", row)), usable.get(k)]
        )
    trace = []
    shared = set()
    inserts = []
    with b.connect(b.P0) as db:
        for s in plan:
            key, start, duration = s["shot"][:3]
            row = db.execute(
                """select e.* from event e join asset a on a.k=e.k
                where e.k=? and e.id=? and a.state='成功' and e.conflict=0""",
                (key, s["event"]),
            ).fetchone()
            if not row or s["stamp"] != b.fingerprint(
                [row["rev"], row["grp"], row["record"]]
            ):
                raise ValueError("镜头标注已变化")
            e = json.loads(row["record"])
            if not mix.admissible(e) or e["k"] != key or e["id"] != s["event"]:
                raise ValueError("镜头不可用")
            if s["role"] == "主片":
                if not mix.subject(e, target[1]):
                    raise ValueError("主片内容已变化")
                shared.update(mix.tokens(e["objects"]))
            else:
                inserts.append((s, e))
            lo, hi = round(start * 1000), round((start + duration) * 1000)
            if not any(a <= lo < hi <= z for a, z in e["safe"]):
                raise ValueError("不在可用范围")
            trace.append({"asset": key, "start": lo, "stop": hi})
    for s, e in inserts:
        relation = mix.relation(target, shared - {target[1]}, e)
        if not relation or relation[:2] != (s["role"], s["reason"]):
            raise ValueError("搭配依据已变化")
    stamp = service.event_stamp(trace)
    if not stamp:
        raise ValueError("有冲突镜头")
    return (
        b.fingerprint([RULE, item, selected, product, evidence, stamp, plan]),
        files,
        product[1],
        False,
    )


def lookup(item, version):
    if not re.fullmatch("[1-9][0-9]{7,18}", item) or not re.fullmatch(
        "[0-9a-f]{64}", version
    ):
        raise ValueError("试剪编号无效")
    folder = HOME / item
    data = b.read(b.local(folder / (version + ".json"), HOME))
    plan = data["plan"]
    facts, _, name, _ = live(item, data["selected"], plan)
    movie = b.local(folder / (version + ".mp4"), HOME)
    if (
        facts != data["facts"]
        or b.fingerprint([facts, b.digest(movie)]) != version
        or data["item"] != item
    ):
        raise ValueError("试剪已过期")
    reasons = [s["reason"] for s in plan if s["role"] != "主片"]
    seconds = round(sum(s["shot"][2] for s in plan))
    count = len({s["shot"][0] for s in plan})
    note = (
        "按本次选品试剪，规格待核实。"
        + str(count)
        + " 条原片 · 搭配示意 · "
        + "、".join(reasons)
        + "。仅供本机预览，未上传。"
    )
    return movie, {
        "available": True,
        "previewOnly": True,
        "name": name,
        "sha": version,
        "seconds": seconds,
        "ratio": "3:4",
        "supportCount": len(reasons),
        "note": note,
        "timeline": [
            {
                "role": s["role"],
                "reason": s["reason"],
                "source": s["shot"][0][:8],
                "start": s["shot"][1],
                "seconds": s["shot"][2],
            }
            for s in plan
        ],
    }


def produce(item, selected):
    if len(set(selected)) != len(selected) or len(selected) > 6:
        raise ValueError("原片重复或过多")
    before = current(item)
    if not b.P0.is_file() or not b.MANIFEST.is_file():
        return {"available": False, "reason": "尚无镜头索引。"}
    plan, reason = choose(item, selected, sku_match.profile(before[1]))
    if not plan:
        return {"available": False, "reason": reason}
    facts, sources, _, _ = live(item, selected, plan)
    if current(item) != before:
        raise ValueError("商品发生变化")
    folder = HOME / item
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder / (facts + ".ref")
    if cache.is_file():
        return lookup(item, b.read(b.local(cache, HOME)))[1]
    shots = [s["shot"] for s in plan]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        movie = local_proof.render(
            sources, shots, Path(tmp), round(sum(s[2] for s in shots))
        )
        sha = b.fingerprint([facts, b.digest(movie)])
        if live(item, selected, plan)[0] != facts:
            raise ValueError("试剪过程中来源发生变化")
        movie.replace(folder / (sha + ".mp4"))
        b.save(
            folder / (sha + ".json"),
            {"item": item, "selected": selected, "plan": plan, "facts": facts},
        )
        b.save(cache, sha)
    return lookup(item, sha)[1]
