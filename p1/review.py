"""S2 development cohort only. Multi-frame comparisons are leads, never SKU proof."""

import hashlib
import json
from collections import Counter, defaultdict

import cv2
import numpy as np

import matching

from . import base as b
from .media import eval_ratio

LABELS = [
    "锅里正在爆开的玉米粒",
    "装在碗里的爆米花",
    "煮面条的过程",
    "筷子夹起面条",
    "碗里的面条",
    "锅里炒鸡蛋",
    "锅里烧开水",
    "带文字的商品包装袋",
    "人物讲话",
    "其他食物",
    "厨房空镜",
]
COHORT = {"爆米花": (0, 1), "面条": (2, 3, 4)}
VERSION = "recheck-1"


def pixels(key, events, row):
    # Locate a motion peak from P0. Decode original frames for crop measurements.
    path = b.source(row)
    if b.digest(path) != key:
        raise ValueError("原片改变")
    with np.load(b.P0.parent / "窗口" / (key + ".npz"), allow_pickle=False) as f:
        meta = json.loads(str(f["meta"]))
        if (
            meta["id"] != key
            or hashlib.sha256(f["jpg"]).hexdigest() != meta["checksum"]
        ):
            raise ValueError("缓存不匹配")
    ranges = {}
    for e in events:
        a, z = max(e["safe"], key=lambda t: t[1] - t[0], default=(e["start"], e["end"]))
        changes = [(p[1], p[0]) for p in meta["points"] if a <= p[0] < z]
        ranges[e["id"]] = (a, z, max(changes, default=(0, a))[1])
    cap = cv2.VideoCapture(str(path))
    frames, crops = {}, {}
    try:
        fps = cap.get(5)
        if not 0 < fps < 500:
            raise ValueError("原片帧率无效")
        targets = set()
        for a, z, peak in ranges.values():
            targets.update([a, (a + z) // 2, peak, max(a, z - round(1000 / fps))])
        todo = sorted(targets, reverse=True)
        while todo and cap.grab():
            ts = round(cap.get(0))
            if ts < todo[-1]:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                raise ValueError("解码失败")
            h, w = frame.shape[:2]
            scores = {}
            for ratio in b.RATIOS:
                r = eval_ratio(ratio)
                cw, ch = min(w, round(h * r)), min(h, round(w / r))
                x, y = (w - cw) // 2, (h - ch) // 2
                crop = frame[y : y + ch, x : x + cw]
                small = cv2.resize(
                    crop, (144, round(144 / r)), interpolation=cv2.INTER_AREA
                )
                focus = cv2.Laplacian(
                    cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), cv2.CV_32F
                ).var()
                scores[ratio] = [cw, ch, round(float(focus), 1)]
            frames[ts] = matching.Candidate(
                0,
                0,
                None,
                0,
                cv2.cvtColor(cv2.resize(frame, (224, 224)), cv2.COLOR_BGR2RGB),
            )
            crops[ts] = scores
            while todo and todo[-1] <= ts:
                todo.pop()
    finally:
        cap.release()
    if not frames:
        raise ValueError("没有可解码的帧")
    scores = matching.similarities(LABELS, list(frames.values()))
    results = {}
    for i, t in enumerate(frames):
        order = scores[:, i].argsort()
        results[t] = {
            "at": t,
            "label": LABELS[order[-1]],
            "margin": round(float(scores[order[-1], i] - scores[order[-2], i]), 2),
            "crops": crops[t],
        }
    for e in events:
        a, z, _ = ranges[e["id"]]
        samples = [v for t, v in results.items() if a <= t < z]
        valid = {LABELS[i] for i in COHORT[row["category"]]}
        votes = sum(x["label"] in valid and x["margin"] >= 2 for x in samples)
        reasons = list(e["risk"])
        if not e["safe"]:
            reasons.append("无安全区间")
        if e["conflict"] or set(e["actions"]) & {"炒蛋", "穿搭", "打蛋待辨"}:
            reasons.append("证据冲突")
        if len(samples) < 3 or votes < len(samples) * 0.67:
            reasons.append("多帧主体证据不足")
        if e["ocr"] or e["speech"] or any(s["label"] == LABELS[7] for s in samples):
            reasons.append("需核对文字、包装或原声")
        if not e["complete"]:
            reasons.append("动作完整性未确认")
        yield {
            "event": e["id"],
            "rev": e["rev"],
            "category": row["category"],
            "name": row["name"],
            "group": e["group"],
            "range": [a, z],
            "old": e["actions"],
            "oldFit": e["fit"],
            "samples": samples,
            "votes": votes,
            "reasons": reasons,
        }


def run():
    cv2.setNumThreads(1)
    assets = b.manifest()
    folder = b.HOME / "多帧复验"
    folder.mkdir(exist_ok=True)
    grouped = defaultdict(list)
    with b.connect(b.P0) as db:
        for k, record, rev, grp, conflict in db.execute(
            "select k,record,rev,grp,conflict from event order by k,start"
        ):
            if assets[k]["category"] in COHORT:
                grouped[k].append(
                    dict(json.loads(record), rev=rev, group=grp, conflict=conflict)
                )
    checks = []
    for key, events in grouped.items():
        cache = folder / (b.fingerprint([key, events, VERSION]) + ".json")
        if not cache.exists():
            b.save(cache, list(pixels(key, events, assets[key])))
        checks.extend(b.read(cache))
        print(len(checks), flush=True)
    summary = {}
    for cat in COHORT:
        rows = [item for item in checks if item["category"] == cat]
        summary[cat] = {
            "events": len(rows),
            "frames": sum(len(x["samples"]) for x in rows),
            "threeFrames": sum(len(x["samples"]) >= 3 for x in rows),
            "reasons": Counter(r for x in rows for r in x["reasons"]),
        }
    b.save(b.HOME / "复验明细.json", checks)
    b.save(b.HOME / "复验汇总.json", summary)
    print(b.pack(summary))


if __name__ == "__main__":
    run()
