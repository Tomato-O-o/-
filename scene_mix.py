"""Plan local illustrative cuts from the live shot index. No SKU or source allowlist."""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

import clip_evidence
import intent
import library
import material_match
import product_vocab
import sku_match
from p0_mvp.vectors import unpack
from p1 import base as b

RISK = re.compile(
    "包装|标签|商标|品牌|瓶身|袋装|广告|促销|二维码|链接|下单|点击|厂家|旗舰店|优惠|购买|购物车|治疗|降糖|降压|减肥|减脂|排毒|通便|血糖|功效|疗效|养生|孕妇|儿童|人物|人脸|孩子|宝宝|试吃|开袋|撕袋|直播"
)
PROPS = re.compile(
    "手|指|[盘碗杯刀锅勺筷铲盆架罐瓶袋盒壶板碟桌叉筛巾匙剪模]|容器|台面|餐具|厨具|特写|食材|背景|配料|原料|食物|成品|清水|热水|液体|粉末|颗粒|调料|酱料|蔬菜|水果|肉馅|果肉|切面"
)
COMPETING = re.compile(
    "酱|调味|蘸料|调料|辣椒油|辣椒粉|香精|预制|速食|礼盒|店铺|配方|牌子|罐头|瓶装|开箱|成分表"
)
PEPPER = re.compile("^(?:青红?|红|黄|彩|小米|干红?)?辣?椒$|^小米辣$")
VEG = re.compile(
    "葱|蒜|姜|椒|黄瓜|青菜|生菜|西蓝花|西兰花|白菜|蔬菜|番茄|西红柿|萝卜|洋葱|豆角|芹菜|香菜|菜心|菠菜|土豆|冬瓜|茄子|韭菜|豆芽|藕片|南瓜"
)
CUT = re.compile("切|剁|刨丝|拍碎")
COOK = re.compile("炒|拌匀|凉拌|焯水|撒入|撒上|装盘|盛出|盛饭|捞面|煎蛋|夹面|夹起面")
DRINK = re.compile("茶汤|茶水|茶叶|干茶|咖啡|豆浆|牛奶|果汁")
BAKE = re.compile("饼干|面包|吐司|糕点|蛋糕|馒头|餐包")
STAPLE = re.compile("白饭|米饭|面条|面食|粥|面片|面丝")
UNSAFE_TITLE = re.compile("婴|幼儿|宝宝|孕妇专用|儿童专用|药用|宠物")
TRUST = {"多模态抽帧", "人工修正", "复核"}


def admissible(e):
    return (
        e["source"] in TRUST
        and e["independent"] == "可独立候选"
        and e["risk"] == []
        and "3:4" in e["fit"]
        and e["objects"]
        and e["actions"]
        and not RISK.search(
            " ".join([*e["objects"], *e["actions"], e["ocr"], e["speech"]])
        )
    )


def index(key=None):
    result = defaultdict(list)
    with b.connect(b.P0) as db:
        clause = " and e.k=?" if key else ""
        for row in db.execute(
            """select e.* from event e join asset a on a.k=e.k
        where a.state='成功' and e.conflict=0 and e.stop-e.start>=1100"""
            + clause
            + " order by e.k,e.start",
            (key,) if key else (),
        ):
            e = json.loads(row["record"])
            if (
                not admissible(e)
                or not e["safe"]
                or not re.fullmatch("[0-9a-f]{64}", row["k"])
            ):
                continue
            if (e["id"], e["k"], e["start"], e["end"]) != (
                row["id"],
                row["k"],
                row["start"],
                row["stop"],
            ):
                continue
            lo, hi = max(e["safe"], key=lambda pair: pair[1] - pair[0])
            if not (0 <= e["start"] <= lo < hi <= e["end"]) or hi - lo < 1100:
                continue
            units = min(30, (hi - lo - 100) // 100)
            begin = lo + (hi - lo - units * 100) // 2
            rank = (
                min(24, units)
                + 3 * bool(e["complete"])
                + 4 * (not e["ocr"])
                + min(4, e["motion"] / 10)
            )
            result[e["k"]].append(
                {
                    "e": e,
                    "group": row["grp"],
                    "vec": unpack(row["vis"]),
                    "rank": rank,
                    "start": begin,
                    "units": units,
                    "stamp": b.fingerprint([row["rev"], row["grp"], row["record"]]),
                }
            )
    return result


def permitted(row, links, held, item=None):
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
        return False
    facts = material_match.facts(row)
    if facts["conflict"]:
        return False
    if key in links or facts["ids"] or facts["group"]:
        return bool(
            item
            and links.get(key) == item
            and (not facts["ids"] or facts["ids"] == [item])
        )
    return True


def free_segment(row, held):
    """A past shop match does not make generic footage exclusive."""
    raw = row.get("_beforeBinding", row)
    return permitted(raw, {}, held) and not re.search(
        "不通用|仅同款|仅限|专用|禁止复用", raw.get("tags", "")
    )


@dataclass(frozen=True)
class SubjectDecision:
    role: str
    reason: str
    visual_label: str = ''


def observed_events(key):
    """Read trusted object/action pairs without using the listing or OCR as a label."""
    if not re.fullmatch('[0-9a-f]{64}', key) or not b.P0.is_file():
        return
    with b.connect(b.P0) as db:
        tables = db.execute("select count(*) from sqlite_master where type='table' and name in ('asset','event')")
        if tables.fetchone()[0] != 2:
            return
        for row in db.execute(
            """select e.id,e.start,e.stop,e.record from event e join asset a on a.k=e.k
               where a.state='成功' and e.k=? and e.conflict=0 order by e.start""", (key,)
        ):
            e = json.loads(row["record"])
            if (e.get("id"), e.get("k"), e.get("start"), e.get("end")) == (
                row["id"], key, row["start"], row["stop"]
            ):
                yield e


def visual_detail(raw, candidates):
    """Require the complete object in two separate, clear physical shots."""
    evidence = defaultdict(list)
    for e in observed_events(raw["id"]):
        if (e.get("k") != raw["id"] or e.get("source") not in TRUST
                or e.get("independent") != "可独立候选"
                or e.get("objects", e.get("rawObjects")) != e.get("rawObjects")
                or not e.get("physical") or not e.get("rawActions") or e.get("risk")
                or not any(e["start"] <= lo <= e["at"] < hi <= e["end"]
                           for lo, hi in e.get("safe", []))):
            continue
        actions = " ".join(e["rawActions"])
        if (not re.search("展示|特写|拿起|摆放|取出|掰开|陈列", actions)
                or re.search("剥壳|去壳|切片|下锅|泡发|搅拌|制作|加工", actions)):
            continue
        objects = set(e.get("rawObjects", []))
        for label in candidates:
            # Do not combine a primary object with the shape or colour of a garnish.
            if label not in objects or any(not PROPS.fullmatch(x) for x in objects - {label}):
                continue
            for prior in evidence[label]:
                if (prior["end"] <= e["start"]
                        and set(prior["physical"]).isdisjoint(e["physical"])
                        and (not e.get("legacy") or e["legacy"] != prior.get("legacy"))):
                    return label
            evidence[label].append(e)
    return ''


def subject_decision(row, target, confirmed=False, *, scores=None):
    raw = row.get("_beforeBinding", row)
    name = sku_match.known(raw)
    if not name or len(sku_match.images.usable_views(raw)) < 2:
        return SubjectDecision("identity", "缺少独立主体画面")
    if problem := sku_match.role_problem(raw, target):
        return SubjectDecision("context", problem)
    if sku_match.form_conflict(raw, target[2]):
        return SubjectDecision("conflict", "原片与目标形态冲突")
    visual = sku_match.match_name(raw.get("_visualProduct") or "")
    if (raw.get("canonical_source") in sku_match.labels.TEXT and visual
            and not sku_match.same_subject(visual, name)
            and not sku_match.coarse_match(visual, name)
            and not (name.endswith(visual) or visual.endswith(name))
            and not sku_match.same_subject(visual, target[1])):
        return SubjectDecision("conflict", "画面主体与文字识别不同")
    short = sku_match.short_subject(name, target)
    candidates = sku_match.visual_requirements(target) or ((target[1],) if short else ())
    label = ''
    if candidates:
        if name in candidates and sku_match.visual_identity(raw) and not short:
            label = name
        else:
            label = visual_detail(raw, candidates)
    kind, problem = sku_match.variant_issue(raw, target, visual_label=label)
    if problem:
        return SubjectDecision(kind, problem)
    if not label and scores is None and not sku_match.visual_identity(raw):
        return SubjectDecision("identity", "没有独立视觉依据")
    if candidates and not label:
        return SubjectDecision("detail", "缺少与主体同镜的指定形态或加工状态")
    if sku_match.coarse_match(name, target[1]):
        if sku_match.exact_reference(scores):
            return SubjectDecision("primary", "主图和独立视角一致")
        return SubjectDecision("identity", "大类不能证明具体商品")
    tier, reason, _ = sku_match.compare(raw, name, target, visual_label=label)
    if tier != sku_match.HIGH or not (sku_match.same_subject(name, target[1]) or short and label):
        return SubjectDecision("identity" if tier == sku_match.WAIT else "conflict", reason)
    if not confirmed and raw.get("canonical_source") not in sku_match.STRONG:
        # Existing formally verified sources can use an independent visual label,
        # but cannot start a new unattended trial through this branch.
        if sku_match.visual_identity(raw) and name == target[1]:
            return SubjectDecision("formal_only", "仅核对既有正式组，不授予试剪")
        return SubjectDecision("identity", "原片主体来源待核")
    return SubjectDecision("primary", reason, label)


def matches(row, target, confirmed, *, scores=None):
    return subject_decision(row, target, confirmed, scores=scores).role == "primary"


def subject(e, term):
    return any(
        re.fullmatch(
            r"(?:整|半个|一碗|多根|切开(?:的)?|切片的)?"
            + re.escape(term)
            + r"(?:切片|切面|断面|特写|成品|片|块|丝|段|颗粒)?",
            obj,
        )
        for obj in e["objects"]
    )


def tokens(objects):
    return {
        "辣椒" if PEPPER.fullmatch(x) else x
        for x in objects
        if 2 <= len(x) <= 8
        and not PROPS.search(x)
        and not re.search(
            "碎屑|碎末|碎片|纤维|外皮|断面|酥皮|切片|纹理|粉状|块状|条状|固体|内馅|蒸汽|水滴|颜色|白色|棕色|画面|字样|原材料|零食|干果|辅料|餐桌",
            x,
        )
    }


def uses(target):
    title, term, form = target
    group = product_vocab.GROUPS.get(term)
    modes = set()
    if UNSAFE_TITLE.search(title):
        return modes
    if (
        group in ("坚果与果干", "零食糕点")
        or form in ("果干", "带壳", "去壳")
        or re.search("果干|蜜饯|糕点|坚果|饼干|吐司|甜点|面包", term)
    ):
        modes.add("茶点")
    if (
        group == "冲饮茶饮"
        or DRINK.search(term)
        or re.search("冲泡饮品|冲调饮料", title)
    ):
        modes.add("饮品")
    if (
        group in ("米面主食", "家常菜", "豆类与干货")
        or form == "调味料"
        or re.search(
            "肉|肠|豆腐|鱼|鸡|虾|腊|鸭|蔬菜|调料|调味|下饭|拌面|拌饭|炒菜|佐餐|烹饪",
            term + title[:30],
        )
        or VEG.search(term)
    ):
        modes.add("佐餐")
    if "饮品" in modes or re.search(
        "糖|果酱|蜂蜜|甜品|甜汤|甜点|巧克力|蛋糕|饼干|泡茶|冲饮|泡酒", term
    ):
        modes.discard("佐餐")
    return modes


def relation(target, shared, e):
    """Prefer objects actually co-visible with the subject, then explicit uses and meal roles."""
    title, term, _ = target
    if not admissible(e) or UNSAFE_TITLE.search(title):
        return None
    action = "、".join(e["actions"])
    objects = "、".join(e["objects"])
    text = " ".join([objects, action, e["ocr"], e["speech"]])
    if (
        COMPETING.search(text)
        or term in objects
        or intent.violates(title, e["objects"] + e["actions"], text)
        or re.search("不辣|无辣|免辣|清淡", title)
        and re.search("椒|辣", text)
        or re.search("纯素|素食", title)
        and re.search("肉|蛋|鱼|虾|鸡|鸭|奶", text)
    ):
        return None
    tags = tokens(e["objects"])
    if any(
        term in t or (t in term and not term.endswith(("酱", "粉", "汁", "油", "料")))
        for t in tags
    ):
        return None
    modes = uses(target)
    # A primary ingredient may be illustrated, but only in a different role.
    same = sorted(tags & shared)
    named = sorted(t for t in tags if t in title)
    unrelated = re.search(
        "肉|香肠|红肠|火腿|牛排|排骨|猪蹄|鸡|鸭|鱼|虾|豆干|香干|豆腐干|饼干|糕点|面包|泡菜|辣白菜|白色颗粒|粉皮|虫草|内脏",
        objects,
    )
    role = ""
    if DRINK.search(objects) and re.search(
        "倒茶|倒入|冲泡|注水|泡茶|斟|倾倒|倒牛奶|倒咖啡", action
    ):
        if (
            "茶点" in modes
            and not BAKE.search(objects)
            and not re.search("可可|酒|糖浆", objects)
        ):
            role = "配饮"
    elif (
        BAKE.search(objects)
        and re.search("掰开|切片|装盘|摆放", action)
        and "饮品" in modes
        and (DRINK.search(term) or product_vocab.GROUPS.get(term) == "冲饮茶饮")
        and not re.search("馅|夹心|果酱|内芯|酥皮", text)
    ):
        role = "茶点"
    elif not unrelated and ("佐餐" in modes or same or named):
        if not ("佐餐" in modes or named) and (tags - shared):
            return None
        if (
            CUT.search(action)
            and not re.search("准备|切面", action)
            and (VEG.search(objects) or same)
            and re.search("刀|板|剪", objects)
        ):
            role = "备菜"
        elif COOK.search(action) and (
            VEG.search(objects) or STAPLE.search(objects) or same
        ):
            role = "佐餐"
        elif same and re.search(
            "清洗|洗净|沥干|去皮|削皮|剥开|浸泡|切丁|切片|切丝", action
        ):
            role = "备料"
        elif same and re.search(
            "收纳|叠放|折叠|整理|擦拭|擦干|装入|铺开|晾晒|挂起", action
        ):
            role = "使用"
    if (
        "饮品" in modes
        and re.search("热水|开水", objects)
        and re.search("倒水|注水", action)
        and re.search("杯|壶|碗", objects)
        and not tags - {"开水"}
        and not re.search("粉末|食材|调料|颗粒", objects)
    ):
        return ("冲泡", "冲泡场景，向容器注水", 10)
    if not role:
        return None
    # A shared prop (cup, bowl, hand) can never establish a relation.
    cue = next(iter(same or named), None)
    if not cue:
        cue = next(
            (
                t
                for t in sorted(tags)
                if VEG.search(t)
                or STAPLE.search(t)
                or DRINK.search(t)
                or BAKE.search(t)
            ),
            None,
        )
    if not cue:
        return None
    reason = (
        "主片也出现" + cue
        if same
        else "品名提到" + cue
        if named
        else term + "的" + role + "场景"
    )
    return (
        role,
        reason + "，" + e["actions"][0] + "（" + cue + "）",
        18 if same else 12 if named else 0,
    )


@lru_cache(maxsize=256)
def crop(key, start, units):
    path = library.source(key)
    lo = start / 1000
    hi = lo + units / 10
    lines = [
        line
        for screen in (clip_evidence.cached(key) or {}).get("screens", [])
        if lo <= screen["time"] <= hi
        for line in screen["lines"]
    ]
    top, bottom = 0.0, 1.0
    for at in (lo + 0.09, (lo + hi) / 2, hi - 0.09):
        lines.extend(clip_evidence.read_frame(path, round(at, 3)))
        for line in lines:
            if RISK.search(line["text"]):
                return None
            if line["bottom"] < 0.29:
                top = max(top, line["bottom"] + 0.035)
            elif line["top"] > 0.71:
                bottom = min(bottom, line["top"] - 0.035)
            else:
                return None
        if bottom - top < 0.58:
            return None
        lines = []
    return round(top, 3), round(bottom, 3)


def duplicate(a, b):
    return (
        bool(a["group"] and a["group"] == b["group"])
        or a["vec"] @ b["vec"] > 0.985
        or a["e"]["k"] == b["e"]["k"]
        and max(a["start"], b["start"])
        < min(a["start"] + a["units"] * 100, b["start"] + b["units"] * 100)
    )


def stage(s):
    action = " ".join(s["e"]["actions"])
    if re.search("切|剁|洗净|去皮", action):
        return 0
    if re.search("焯水|捞出|沥干", action):
        return 1
    if re.search("煸炒|爆香|煎|下锅", action):
        return 2
    if re.search("翻炒|拌匀|炒制|炖煮", action):
        return 3
    return 4


def timeline(main, extra, term):
    """Quantize to whole seconds by trimming, never stretching or looping sources."""
    total = sum(s["units"] for s in main + extra) // 10 * 10
    if total < 50 or len(main) < 2 or not extra:
        return []
    order = sorted(main, key=lambda s: (s["e"]["k"], s["start"]))
    if any(1 <= stage(s) <= 3 for s in main):
        order.sort(key=stage)
    split = 1 if extra[0]["role"] in ("备菜", "备料") else len(order) - 1
    order = [dict(s) for s in order[:split] + extra + order[split:]]
    excess = sum(s["units"] for s in order) - total
    # First enforce the ceiling, then shorten the longest remaining shots.
    over = max(0, sum(s["units"] for s in extra) - total * 35 // 100)
    for i in range(excess):
        pool = [
            s for s in order if s["units"] > 10 and (i >= over or s["role"] != "主片")
        ]
        if not pool:
            return []
        max(pool, key=lambda s: s["units"])["units"] -= 1
    support = sum(s["units"] for s in order if s["role"] != "主片")
    if support * 100 > total * 35:
        return []
    import editorial
    captions = editorial.event_script(term, [s["e"] for s in order],
                                      [s["units"] / 10 for s in order], [s["role"] for s in order])
    shots = []
    for caption, s in zip(captions, order, strict=True):
        e = s["e"]
        shots.append(
            {
                "event": e["id"],
                "stamp": s["stamp"],
                "role": s["role"],
                "reason": s["reason"],
                "shot": [
                    e["k"],
                    s["start"] / 1000,
                    s["units"] / 10,
                    *s["crop"],
                    caption,
                ],
            }
        )
    return shots
