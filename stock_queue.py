"""One local desktop worker. No upload queue, product request or remote inference."""

import json
import logging
import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from fastapi import HTTPException

import engine
import local_proof
import material_match
import related_preview
import stock_plan as planner
from p1 import base as b
from p1 import media, service

HOME = b.HOME / "预生产"
DB = HOME / "队列.sqlite"
LIMIT = 5
WAIT = "等待补料"
READY = "待排队"
DONE = "试片就绪"
ACTIVE = ("已领取", "执行中", "质检中")
SCHEMA = """
create table if not exists setting(shop text primary key, enabled integer not null default 0, revision integer not null default 0, updated text, note text);
create table if not exists command(shop text, request text, payload text, reply text,primary key(shop,request));
create table if not exists task(id text primary key,shop text,term text,source text,priority integer,stage text,reason text,active integer,claim text,day text,receipt text,updated text);
create index if not exists by_stage on task(shop,active,stage,priority);
create table if not exists history(id text,at text,stage text,note text);
"""


def scope(shop):
    service.scope(shop)
    with b.connect(b.CATALOG) as db:
        if material_match.shops(db) not in ([], [shop]):
            raise HTTPException(403, "请核对当前店铺")


def init(shop):
    scope(shop)
    HOME.mkdir(parents=True, exist_ok=True)
    with b.connect(DB, True) as db:
        db.executescript(SCHEMA)
        db.execute(
            "insert or ignore into setting(shop,note) values(?,?)", (shop, "等待盘点")
        )


def control(shop, revision, request, enabled):
    scope(shop)
    payload = b.pack([revision, enabled])
    with b.connect(DB, True) as db:
        old = db.execute(
            "select payload,reply from command where shop=? and request=?",
            (shop, request),
        ).fetchone()
        if old:
            if old["payload"] != payload:
                raise HTTPException(409, "请求内容已变化，请刷新")
            return json.loads(old["reply"])
        if not db.execute(
            "update setting set enabled=?,revision=revision+1 where shop=? and revision=?",
            (int(enabled), shop, revision),
        ).rowcount:
            raise HTTPException(409, "其他窗口已修改预生产设置，请刷新")
        reply = {"revision": revision + 1, "enabled": enabled}
        db.execute(
            "insert into command values(?,?,?,?)",
            (shop, request, payload, b.pack(reply)),
        )
        return reply


def record(db, key, stage, note):
    db.execute("insert into history values(?,?,?,?)", (key, b.now(), stage, note))


def refresh(shop, found):
    scope(shop)
    with b.connect(DB, True) as db:
        current = {
            r["term"]: r
            for r in db.execute("select * from task where shop=? and active=1", (shop,))
        }
        if any(r["stage"] in ACTIVE for r in current.values()):
            raise RuntimeError("生产中不能切换方案")
        for term, old in current.items():
            if term not in found:
                db.execute("update task set active=0 where id=?", (old["id"],))
                record(db, old["id"], "已失效", "素材或可用范围变化")
        for term, options in found.items():
            options = sorted(
                options, key=lambda s: (-int(s["ready"]), -s["score"], s["key"])
            )
            old = current.get(term)
            # One work per theme. Keep the validated source even if new options score higher.
            if (
                old
                and old["stage"] == DONE
                and json.loads(old["receipt"])["source"] in options
            ):
                continue
            valid = [s for s in options if s["ready"]]
            choices = (valid or options)[:3]
            key = b.fingerprint([shop, planner.RULE, term, choices])
            if old and old["id"] == key:
                continue
            if old:
                db.execute("update task set active=0 where id=?", (old["id"],))
                record(db, old["id"], "已失效", "主题已有新证据")
            stage = READY if valid else WAIT
            reason = (
                "、".join(choices[0]["actions"])
                if valid
                else "请补同一主体的不同动作或清晰结果，至少 3 个可用镜头、合计 5 秒。"
            )
            score = choices[0]["score"] + (200 if old and old["stage"] == WAIT else 0)
            if db.execute("update task set active=1 where id=?", (key,)).rowcount:
                continue
            db.execute(
                """insert into task(id,shop,term,source,priority,stage,reason,active,updated)
                       values(?,?,?,?,?,?,?,1,?)""",
                (key, shop, term, b.pack(choices), score, stage, reason, b.now()),
            )
            record(db, key, stage, reason)
        db.execute(
            "update setting set updated=?,note=? where shop=?",
            (b.now(), "盘点完成", shop),
        )


def quota(db, shop, day=None):
    return db.execute(
        "select count(*) from task where shop=? and day=?",
        (shop, day or b.now()[:10]),
    ).fetchone()[0]


def claim(shop):
    with b.connect(DB, True) as db:
        if not db.execute(
            "select enabled from setting where shop=?", (shop,)
        ).fetchone()[0]:
            return None
        if db.execute("select 1 from task where stage in (?,?,?)", ACTIVE).fetchone():
            return None
        day = b.now()[:10]
        row = db.execute(
            """select * from task where active=1 and shop=? and stage=?
            and (day=? or ?<?) order by priority desc,id limit 1""",
            (shop, READY, day, quota(db, shop, day), LIMIT),
        ).fetchone()
        if not row:
            return None
        lease = uuid.uuid4().hex
        db.execute(
            "update task set day=?,claim=?,stage=?,updated=? where id=?",
            (day, lease, ACTIVE[0], b.now(), row["id"]),
        )
        record(db, row["id"], ACTIVE[0], "本机单任务")
        return dict(row, claim=lease)


def change(job, stage, reason, receipt=None):
    with b.connect(DB, True) as db:
        if not db.execute(
            """update task set stage=?,reason=?,updated=?,receipt=?,claim=?
                where id=? and claim=? and active=1 and stage in (?,?,?)""",
            (
                stage,
                reason,
                b.now(),
                b.pack(receipt) if receipt else None,
                job["claim"] if stage in ACTIVE else None,
                job["id"],
                job["claim"],
                *ACTIVE,
            ),
        ).rowcount:
            raise RuntimeError("任务已失效")
        record(db, job["id"], stage, reason)


def verify(shop, term, receipt):
    scope(shop)
    path, parts = planner.authorized(term, receipt["source"])
    shots = {s["e"]["id"]: s for s in parts}
    cursor = 0
    import editorial
    events = [shots[part["event"]]["e"] for part in receipt["plan"]]
    captions = editorial.event_script(term, events, [part["shot"][2] for part in receipt["plan"]])
    for part, expected in zip(receipt["plan"], captions, strict=True):
        prev = shots[part["event"]]
        key, start, seconds, top, bottom, text = part["shot"]
        lo = round(start * 1000)
        hi = lo + round(seconds * 1000)
        if (
            key != receipt["source"]["key"]
            or prev["stamp"] != part["stamp"]
            or not any(a <= lo < hi <= z for a, z in prev["e"]["safe"])
            or part["frame"] != cursor
            or part["frames"] != round(seconds * 30)
            or text != expected
            or not (0 <= top < bottom <= 1 and bottom - top >= 0.55)
        ):
            raise ValueError("原片或分镜版本变化")
        cursor += part["frames"]
    if cursor % 30 or not 150 <= cursor <= 1800 or len(receipt["plan"]) < 3:
        raise ValueError("分镜时长无效")
    return path, cursor


def movie_path(job, receipt):
    path = b.local(HOME / (job["id"] + ".mp4"), HOME)
    if b.digest(path) != receipt["sha"]:
        raise ValueError("文件摘要不一致")
    return path


def finish(job, receipt):
    path = movie_path(job, receipt)
    _, frames = verify(job["shop"], job["term"], receipt)
    qc = media.probe(path)
    if (
        qc["issues"]
        or not qc["audio"]
        or (qc["width"], qc["height"]) != (720, 960)
        or qc["fps"] != 30
        or abs(qc["frames"] - frames) > 1
    ):
        raise ValueError("画幅、解码、帧数或声音检查未通过")
    receipt["qc"] = qc
    receipt["at"] = b.now()
    change(job, DONE, "技术初检通过，尚未核验商品。", receipt)


def run(job, cancel=lambda: False):
    start = time.monotonic()
    receipt = None
    try:
        change(job, ACTIVE[1], "复核来源与字幕区域")
        for source in json.loads(job["source"]):
            if cancel():
                raise InterruptedError
            try:
                _, parts = planner.authorized(job["term"], source)
                plan = planner.plan(job["term"], parts, cancel)
            except InterruptedError:
                raise
            except (ValueError, FileNotFoundError):
                continue
            if plan:
                break
        else:
            change(job, WAIT, "没有足够的清晰区间，请补同一主体的动作和结果实拍。")
            return
        receipt = {"source": source, "plan": plan, "rule": planner.RULE, "cost": 0}
        path, frames = verify(job["shop"], job["term"], receipt)
        if cancel():
            raise InterruptedError
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            output = local_proof.render(
                {source["key"]: path},
                [s["shot"] for s in plan],
                Path(tmp),
                frames // 30,
                cancel=cancel,
            )
            engine.check_cancel(cancel)
            receipt.update(
                sha=b.digest(output), elapsed=round(time.monotonic() - start, 2)
            )
            change(job, ACTIVE[2], "核对取段和全片解码", receipt)
            engine.check_cancel(cancel)
            os.replace(output, HOME / (job["id"] + ".mp4"))
        finish(job, receipt)
    except InterruptedError:
        change(job, READY, "等待后台恢复")
    except (engine.RenderTimeout, subprocess.TimeoutExpired, TimeoutError):
        change(job, "失败", "本机处理超时，任务已隔离。请检查原片长度和分辨率，缩短原片后重新入库。", receipt)
    except Exception:
        logging.getLogger(__name__).exception("预生产任务失败 %s", job["id"][:8])
        change(
            job, "失败", "来源、渲染或质检异常，已隔离。请核对原片能否播放及剩余磁盘空间。", receipt
        )


def recover(shop):
    # Called once by the mutex-owning desktop service, never by an HTTP client.
    with b.connect(DB) as db:
        jobs = db.execute(
            "select * from task where shop=? and stage in (?,?,?)", (shop, *ACTIVE)
        ).fetchall()
    for job in jobs:
        if not (HOME / (job["id"] + ".mp4")).exists():
            change(job, READY, "已核对中断现场，无交付文件")
        elif job["stage"] == ACTIVE[2] and job["receipt"]:
            try:
                finish(job, json.loads(job["receipt"]))
            except (OSError, ValueError, KeyError, HTTPException):
                change(job, "结果未知", "恢复时未通过核验，已隔离")
        else:
            change(job, "结果未知", "已有文件但缺少可信回执，已隔离")


def playable(job):
    receipt = json.loads(job["receipt"])
    if receipt["rule"] != planner.RULE or receipt["qc"]["issues"]:
        raise ValueError("质检已过期")
    verify(job["shop"], job["term"], receipt)
    return movie_path(job, receipt)


def trial_keys(shop, item, product, jobs):
    rows = {}
    for job in jobs:
        if job["stage"] != DONE:
            continue
        try:
            key = json.loads(job["receipt"])["source"]["key"]
            if key not in rows:
                rows[key] = planner.library.entry(key)
        except (ValueError, OSError, KeyError, TypeError):
            continue
    if not rows:
        return {}
    sources = list(rows.values())
    _, held = material_match.edit_links(sources)
    current, usable, targets, _ = related_preview.preview_sources(item, sources, held, shop=shop)
    if current != product:
        raise HTTPException(409, "商品信息已变化")
    return {key: targets[key] for key in usable}


def matches_trial(allowed, key, term):
    # A short name is only useful after the independent full visual check above.
    # playable() separately verifies the recorded term, captions and source.
    target = allowed.get(key)
    return bool(target and isinstance(term, str) and (
        planner.sku_match.same_subject(term, target[1])
        or planner.sku_match.short_subject(term, target)
    ))


def play(shop, key, item=None):
    scope(shop)
    with b.connect(DB) as db:
        job = db.execute(
            "select * from task where shop=? and id=? and stage=? and active=1",
            (shop, key, DONE),
        ).fetchone()
    if not job:
        raise HTTPException(404, "该试片已失效")
    try:
        if item:
            product = service.catalog(shop).get(item)
            source = json.loads(job["receipt"])["source"]["key"]
            if not product or not matches_trial(
                trial_keys(shop, item, product, [job]), source, job["term"]
            ):
                raise ValueError("不符合自动试剪条件")
        return playable(job)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise HTTPException(409, "来源或授权发生变化，已停止播放") from exc


def status(shop, item=None):
    scope(shop)
    if item:
        product = service.catalog(shop).get(item)
        if not product or product.get("conflictingTitles"):
            raise HTTPException(409, "商品信息已变化")
    with b.connect(DB) as db:
        data = dict(
            db.execute("select * from setting where shop=?", (shop,)).fetchone()
        )
        data.update(limit=LIMIT, used=quota(db, shop), rows=[])
        jobs = db.execute(
            """select * from task where active=1 and shop=?
             order by stage=? desc,priority desc,term""",
            (shop, DONE),
        ).fetchall()
    allowed = trial_keys(shop, item, product, jobs) if item else {}
    for row in jobs:
        info = {k: row[k] for k in ("term", "id", "stage", "reason")}
        if "TimeoutExpired" in (info["reason"] or ""):
            info["reason"] = "上次处理超时，请缩短原片或降低分辨率后重新入库。"
        if item and row["stage"] != DONE:
            continue
        if row["stage"] == DONE:
            try:
                receipt = json.loads(row["receipt"])
                if item and not matches_trial(allowed, receipt["source"]["key"], row["term"]):
                    continue
                playable(row)
                info.update(
                    seconds=receipt["qc"]["seconds"],
                    at=receipt["at"],
                    source=receipt["source"]["key"][:8],
                    shots=[
                        {
                            "action": s["purpose"],
                            "start": s["shot"][1],
                            "seconds": s["shot"][2],
                            "caption": s["shot"][5],
                        }
                        for s in receipt["plan"]
                    ],
                )
            except (ValueError, OSError, KeyError, TypeError):
                if item:
                    continue
                info.update(stage="已失效", reason="原片、授权、文件或镜头证据已变化。")
        data["rows"].append(info)
    if item:
        data["name"] = product["name"]
    return data
