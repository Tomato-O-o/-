"""P1 cooking inserts. Only the bound sauce can establish the main identity."""

import json
import re

import intent
import library
import material_match
import sku_match
from p1 import base as b

SHEET = b.HOME / "搭配镜头.json"
PEPPERS = {"辣椒", "小米辣", "青椒", "红椒", "青红椒", "青辣椒", "红辣椒", "青红辣椒"}
CUTS = {"切片", "切开", "斜切", "切段", "切圈", "切碎", "剁碎"}
FRY = {"翻炒", "煸炒", "炒制", "拌炒", "拌匀"}
EXCLUDE = re.compile(
    "包装|品牌|瓶身|酱瓶|广告|优惠|链接|下单|厂家|代餐|治疗|降糖|购买|旗舰店"
)
NOTE = (
    "切椒和炒菜为搭配示意，未当作本品实拍。请核对酱料包装和配方。仅供本机预览，未上传。"
)


def role(event):
    """An ingredient may illustrate a meal, never establish the product or its recipe."""
    if (
        event.get("source") != "多模态抽帧"
        or event.get("independent") != "可独立候选"
        or event.get("risk") != []
        or "3:4" not in event.get("fit", [])
    ):
        return ""
    objects = set(event.get("objects", []))
    actions = set(event.get("actions", []))
    text = " ".join([*objects, event.get("ocr", ""), event.get("speech", "")])
    if (
        not objects & PEPPERS
        or EXCLUDE.search(text)
        or re.search("酱|辣椒油|辣椒粉", text)
    ):
        return ""
    if actions & CUTS and objects & {"菜刀", "砧板", "刀"}:
        return "切椒"
    if actions & FRY and objects - PEPPERS - {
        "锅",
        "炒锅",
        "锅铲",
        "碗",
        "餐盘",
        "筷子",
    }:
        return "配菜"
    return ""


def validate_events(row, db, primary):
    key = row["asset"]
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("镜头编号无效")
    entry = db.execute(
        "select e.record,e.conflict,a.state from event e join asset a on a.k=e.k where e.k=? and e.id=?",
        (key, row["event"]),
    ).fetchone()
    if not entry or entry["state"] != "成功" or entry["conflict"]:
        raise ValueError("镜头索引或冲突状态已变化")
    event = json.loads(entry["record"])
    if (
        event["k"] != key
        or b.fingerprint(event) != row["version"]
        or not any(a <= row["start"] < row["end"] <= z for a, z in event["safe"])
    ):
        raise ValueError("取景区间已变化")
    if key == primary:
        if row["role"] != "主片" or set(event["risk"]) - {"剧烈变化"}:
            raise ValueError("主片取景风险待复核")
    elif not role(event) or role(event) != row["role"]:
        raise ValueError("搭配镜头不符合辣椒场景")


def validate_sources(rows, primary, links, held, title):
    if sku_match.profile(title)[1] not in ("蒜蓉辣椒酱", "辣椒酱", "剁椒酱"):
        raise ValueError("选品与辣椒酱主题不符")
    for row in rows:
        key = row["id"]
        if (
            key in held
            or not row.get("video")
            or row.get("archived")
            or row.get("previewOnly")
            or row.get("shotEdits")
            or row.get("indexState") != "ready"
            or not library.licensed(row)
            or intent.DENIED.search(row.get("tags", ""))
            or "不补镜" in row.get("tags", "")
        ):
            raise ValueError("来源受限或标注变化")
        if key == primary:
            if sku_match.known(row.get("_beforeBinding", row)) not in (
                "蒜蓉辣椒酱",
                "辣椒酱",
                "剁椒酱",
            ):
                raise ValueError("缺少主商品酱料实拍")
            continue
        facts = material_match.facts(row)
        if key in links or facts["group"] or facts["conflict"] or facts["ids"]:
            raise ValueError("辅助片已有商品登记，不能跨商品混用")


def sauce_ranges(db, primary):
    """Use separate clean, visually identified sauce shots for new primary assets."""
    ranges = []
    for (record,) in db.execute(
        "select record from event where k=? and conflict=0 order by start", (primary,)
    ):
        event = json.loads(record)
        objects = set(event["objects"])
        if (
            event["source"] != "多模态抽帧"
            or event["risk"]
            or event["ocr"]
            or "3:4" not in event["fit"]
            or EXCLUDE.search(" ".join(objects))
            or not (
                objects & {"辣椒酱", "蒜蓉辣椒酱", "剁椒酱"}
                or ("酱料" in objects and objects & PEPPERS)
            )
            or event["independent"] != "可独立候选"
        ):
            continue
        for start, stop in event["safe"]:
            if stop - start < 2100:
                continue
            ranges.append(
                {
                    "role": "主片",
                    "asset": primary,
                    "event": event["id"],
                    "version": b.fingerprint(event),
                    "order": start,
                    "opening": not ranges,
                    "start": start + 50,
                    "end": start + 2050,
                    "top": 0,
                    "bottom": 1,
                    "caption": ["近看辣椒酱", "看看酱里的椒粒", "", ""][len(ranges)],
                }
            )
            break
        if len(ranges) == 4:
            break
    return ranges if len(ranges) >= 3 else []


def plan(primary, chosen=None):
    """Select only locally reviewed time ranges. Never use a whole cooking reel."""
    if not SHEET.is_file() or not b.P0.is_file():
        return None
    records = b.read(SHEET)
    main = [r for r in records if r["asset"] == primary and r["role"] == "主片"]
    reviewed = bool(main)
    support = [
        r for r in records if r["role"] in ("切椒", "配菜") and r["asset"] != primary
    ]
    if chosen is not None:
        support = [r for r in support if r["event"] in chosen]
    with b.connect(b.P0) as db:
        if not reviewed:
            main = sauce_ranges(db, primary)
            if not main:
                return None
        for row in main:
            validate_events(row, db, primary)
        inserts = []
        for row in sorted(support, key=lambda r: (r["role"] != "切椒", r["order"])):
            if len(inserts) >= (3 if reviewed else 2) or any(
                i["asset"] == row["asset"] for i in inserts
            ):
                continue
            if not reviewed and row["end"] - row["start"] < 2000:
                continue
            validate_events(row, db, primary)
            inserts.append(row)
    if not reviewed:
        # Fit short main footage without stretching it. Use two distinct reviewed contexts.
        if len(inserts) < 2:
            return None
        inserts = [dict(row, end=row["start"] + 2000) for row in inserts]
    if not inserts:
        return None
    main.sort(key=lambda r: r["order"])
    start = [r for r in main if r["opening"]]
    end = [r for r in main if not r["opening"]]
    if (
        not start
        or not end
        or sum(r["end"] - r["start"] for r in main)
        <= sum(r["end"] - r["start"] for r in inserts)
    ):
        raise ValueError("缺少足够的主商品实拍")
    order = start + inserts + end
    shots = [
        [
            r["asset"],
            r["start"] / 1000,
            (r["end"] - r["start"]) / 1000,
            r["top"],
            r["bottom"],
            r["caption"],
        ]
        for r in order
    ]
    return {
        "primary": primary,
        "inserts": [r["event"] for r in inserts],
        "roles": [r["role"] for r in order],
        "shots": shots,
        "version": b.fingerprint(order),
    }


def produce(item, primary):
    import local_proof

    story = plan(primary)
    if not story:
        return None
    local_proof.live(item, sorted({row[0] for row in story["shots"]}), story)
    proof = local_proof.lookup(item)
    if proof:
        if b.read(local_proof.HOME / (item + ".json")).get("story") != story:
            raise ValueError("该商品已有其他试剪版本")
        return proof[1]
    local_proof.prepare(item, story["shots"], NOTE, story=story)
    return local_proof.lookup(item)[1]
