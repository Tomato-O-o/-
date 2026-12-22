"""Local single-store policy. Never trust client-provided rights, paths or matching facts."""

import hashlib
import json
import re
import time
from collections import Counter
from functools import lru_cache

from fastapi import HTTPException

import intent

from . import base as b
from .inventory import sides


def scope(shop):
    allowed = b.read(b.HOME / "S0/对账.json")["shop"]
    if shop != allowed:
        raise HTTPException(403, "无权访问这个店铺")
    return allowed


def catalog(shop):
    scope(shop)
    with b.connect(b.CATALOG) as db:
        items = b.products(db, shop)
    return items


def active(db):
    return db.execute("""select f.*,m.technical from current_file c join film f on c.version=f.version
                         join media m on f.sha=m.sha order by f.name desc""").fetchall()


def trace(db, version):
    return [
        json.loads(row[0])
        for row in db.execute(
            "select detail from shot where version=? order by pos", (version,)
        )
    ]


def describe(row):
    meta = json.loads(row["snapshot"])
    qc = json.loads(row["technical"])
    platform = meta.get("platform") or {}
    reasons = list(meta["issues"])
    if row["category"] == "测试":
        reasons = ["历史页之外的文件，单独留存"]
    return {
        "version": row["version"],
        "name": row["name"],
        "sha": row["sha"],
        "category": row["category"],
        "title": meta.get("title") or row["name"][:18],
        "old": meta.get("old", "未记录"),
        "seconds": qc.get("seconds"),
        "ratio": qc.get("ratio"),
        "group": meta["group"],
        "reasons": reasons,
        "platform": bool(platform),
        "technical": qc.get("issues", []),
    }


def archive(db, shop):
    scope(shop)
    report = db.execute("select report from scan order by id desc limit 1").fetchone()
    if not report:
        raise HTTPException(503, "尚未完成盘点")
    items = []
    for row in active(db):
        item = describe(row)
        item["shots"] = trace(db, row["version"])
        if item["category"] == "历史" and not item["reasons"]:
            item["reasons"] = ["需验证授权范围、内容和选品相容性"]
        items.append(item)
    return {"report": json.loads(report[0]), "items": items}


def product(shop, item):
    data = catalog(shop).get(item)
    if not data:
        raise HTTPException(422, "当前店铺没有该商品，请刷新目录")
    if data.get("conflictingTitles"):
        raise HTTPException(409, "商品缓存存在多个标题，请重新核对资料")
    return b.fingerprint(data)


@lru_cache(maxsize=1)
def assets(manifest_path, mtime):
    return b.manifest()


def current_source(key):
    row = assets(b.MANIFEST, b.MANIFEST.stat().st_mtime_ns).get(key)
    if not row or b.digest(b.source(row)) != key:
        return False
    info = b.LIB / key / "info.json"
    if not info.exists() and not row.get("linked"):
        return False
    live = b.read(info) if info.exists() else row
    if live.get("archived") or intent.DENIED.search(live.get("tags", "")):
        return False
    if live.get("id", key) != key or live.get("revision") != row.get("revision"):
        return False
    if row.get("usage") == "运营授权":
        return key in b.read(b.LIB / "operations-20261217.json")["ids"]
    if row.get("usage") == "导入授权":
        return b.read(b.LIB / "import-authorization.json")["importedVideos"] is True
    return "已授权" in re.split(r"[\s,，、;；]+", live.get("tags", ""))


def event_stamp(shots):
    revisions = {}
    with b.connect(b.P0) as p0:
        for shot in shots:
            rows = p0.execute(
                """select id,rev,conflict from event where k=?
                                and start<? and stop>?""",
                (shot["asset"], shot["stop"], shot["start"]),
            ).fetchall()
            if not rows or any(row["conflict"] for row in rows):
                return None
            revisions.update({row["id"]: row["rev"] for row in rows})
    return b.fingerprint(revisions)


def rights(db, shop, shots, proof, at):
    keys = {s["asset"] for s in shots}
    if not keys or not all(keys):
        return False
    for key in keys:
        grant = db.execute(
            """select * from rights where shop=? and asset=? and purpose='取片'
                            order by revision desc limit 1""",
            (shop, key),
        ).fetchone()
        if (
            not grant
            or not grant["active"]
            or not grant["starts"] <= at < grant["expires"]
            or not grant["source"]
        ):
            return False
        if proof.get("rights", {}).get(key) != grant["revision"] or not current_source(
            key
        ):
            return False
    stamp = event_stamp(shots)
    return bool(stamp and proof.get("events") == stamp)


def used(db, row, shop, item):
    # The desktop may have uploaded a draft before the platform outcome was known.
    for file in (b.DEV / ".runtime").glob("guanghe-upload-*.json"):
        receipt = b.read(b.local(file, b.DEV / ".runtime"))
        if str(receipt.get("itemId")) == item and any(
            loc["name"].endswith("-" + str(receipt.get("movie")) + ".mp4")
            for loc in db.execute("select name from film where sha=?", (row["sha"],))
        ):
            return True
    if db.execute(
        """select 1 from usage where shop=? and item=? and sha=?
                     and action in ('已送审','已发布','结果未知')""",
        (shop, item, row["sha"]),
    ).fetchone():
        return True
    # A new copy or a move must not erase a platform receipt on another path.
    for loc in db.execute("select name,snapshot from film where sha=?", (row["sha"],)):
        saved = json.loads(loc["snapshot"]).get("platform")
        path = (b.MOVIES / loc["name"]).with_suffix(".platform.json")
        current = b.read(b.local(path, b.MOVIES)) if path.exists() else None
        for status in [saved, current]:
            if status is None:
                continue
            listing = status.get("listing") or {}
            if (
                not listing.get("itemId")
                or not listing.get("shop")
                or (listing["shop"] == shop and str(listing["itemId"]) == item)
            ):
                return True
    return False


def evidence(db, row, shop, item, facts):
    rec = db.execute(
        """select * from evidence where version=? and shop=? and item=?
                        order by revision desc limit 1""",
        (row["version"], shop, item),
    ).fetchone()
    if not rec:
        return None, "缺店铺授权或商品及内容核验凭据"
    proof = json.loads(rec["proof"])
    at = int(time.time())
    if rec["facts"] != facts or rec["expires"] <= at or proof.get("rule") != b.RULE:
        return None, "商品资料变化或核验过期"
    identity = proof.get("identity")
    if identity == "明确冲突":
        return None, "明确冲突"
    if rec["kind"] == "可调整底片":
        return None, "底片需适配"
    if identity != "身份一致" and not (
        identity == "用途相容" and rec["kind"] == "通用成片"
    ):
        return None, "证据不足"
    checks = (
        "continuity",
        "claims",
        "brand",
        "subtitles",
        "audioSync",
        "range",
        "spec",
        "usage",
    )
    if not proof.get("source") or not all(proof.get(k) is True for k in checks):
        return None, "内容核验未齐"
    shots = trace(db, row["version"])
    if any(
        s.get("sku")
        and (
            str(s["sku"]) != item or identity != "身份一致" or rec["kind"] != "商品专属"
        )
        for s in shots
    ):
        return None, "专属商品冲突"
    if not rights(db, shop, shots, proof, at):
        return None, "授权失效或原片已变化"
    return (rec, identity), None


def verify(db, row, shop, item, facts, ratio, low, high, read_bytes=False):
    entry = describe(row)
    if entry["category"] != "历史" or entry["reasons"]:
        return None, "来源或质量检查未通过"
    if entry["ratio"] != ratio or not low <= entry["seconds"] <= high:
        return None, "画幅或时长不符"
    if used(db, row, shop, item):
        return None, "已有平台记录或结果未知"
    pair, err = evidence(db, row, shop, item, facts)
    if err:
        return None, err
    rec, identity = pair
    path = b.local(b.MOVIES / row["name"], b.MOVIES)
    if b.fingerprint(sides(path)) != json.loads(row["snapshot"])["sideHash"]:
        return None, "记录已改变，请重新盘点"
    payload = path.read_bytes() if read_bytes else None
    key = hashlib.sha256(payload).hexdigest() if read_bytes else b.digest(path)
    if key != row["sha"]:
        return None, "文件已变化"
    count = db.execute(
        """select count(*) from usage where shop=? and sha=? and action='领取'""",
        (shop, key),
    ).fetchone()[0]
    entry.update(
        kind=rec["kind"],
        reason=identity,
        revision=rec["revision"],
        facts=facts,
        uses=count,
        expires=rec["expires"],
    )
    return (entry, payload), None


def matches(db, shop, item, ratio, low, high):
    if low > high:
        raise HTTPException(422, "最短时长不能超过最长时长")
    facts = product(shop, item)
    results, why = {}, Counter()
    for row in active(db):
        if row["category"] == "测试":
            continue
        try:
            pair, err = verify(db, row, shop, item, facts, ratio, low, high)
        except FileNotFoundError:
            pair, err = None, "文件已移动或授权记录缺失"
        if err:
            why[err] += 1
        else:
            entry = pair[0]
            results[entry["sha"]] = entry
    ordered = sorted(
        results.values(),
        key=lambda v: (v["reason"] != "身份一致", v["uses"], v["name"]),
    )
    return {
        "items": ordered,
        "excluded": why,
        "total": len(ordered),
        "item": item,
        "facts": facts,
    }


def take(req):
    scope(req.shop)
    with b.connect(b.DB, True) as db:
        prior = db.execute(
            "select receipt from usage where shop=? and request=?",
            (req.shop, req.request),
        ).fetchone()
        stamp = b.fingerprint(req.model_dump())
        if prior and json.loads(prior[0])["stamp"] != stamp:
            raise HTTPException(409, "请求号已用于其他操作")
        facts = product(req.shop, req.item)
        row = next((r for r in active(db) if r["version"] == req.version), None)
        if not row or req.facts != facts:
            raise HTTPException(409, "影片或商品版本变化，请刷新")
        try:
            result, err = verify(
                db, row, req.shop, req.item, facts, req.ratio, req.low, req.high, True
            )
        except FileNotFoundError:
            raise HTTPException(409, "文件已移动或缺少授权") from None
        if err:
            raise HTTPException(403, err)
        entry, payload = result
        if (
            entry["revision"] != req.revision
            or product(req.shop, req.item) != facts
            or entry["expires"] <= time.time()
            or used(db, row, req.shop, req.item)
            or evidence(db, row, req.shop, req.item, facts)[1]
        ):
            raise HTTPException(409, "核验版本变化，请刷新")
        if not prior:
            receipt = b.pack(
                {
                    "stamp": stamp,
                    "facts": facts,
                    "revision": req.revision,
                    "reason": entry["reason"],
                }
            )
            db.execute(
                "insert into usage values(?,?,?,?,?,?,?,?)",
                (
                    req.shop,
                    req.item,
                    row["sha"],
                    req.version,
                    req.action,
                    req.request,
                    receipt,
                    b.now(),
                ),
            )
        return payload, row["sha"]
