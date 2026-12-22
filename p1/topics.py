"""Build provisional themes from repeated multi-frame signals, never from a product binding."""

import json
from collections import Counter, defaultdict

from . import base as b
from .review import COHORT, LABELS, VERSION


def groups(rows):
    candidates = defaultdict(list)
    for row in rows:
        if "多帧主体证据不足" in row["reasons"] or "证据冲突" in row["reasons"]:
            continue
        votes = Counter(s["label"] for s in row["samples"] if s["margin"] >= 2)
        label = votes.most_common(1)[0][0]
        if LABELS.index(label) in COHORT[row["category"]]:
            candidates[label].append(row)
    return candidates


def combine(rows):
    """Context windows are leads only. Do not bridge a gap or merge different sources."""
    windows, seen = [], set()
    for row in sorted(rows, key=lambda x: (x["event"].split("-")[0], x["range"][0])):
        key = row["event"].split("-")[0]
        group = row["group"]
        if set(row["reasons"]) - {"动作完整性未确认"} or (group and group in seen):
            continue
        start, stop = row["range"]
        if group:
            seen.add(group)
        if windows and key == windows[-1]["key"] and windows[-1]["end"] == start:
            windows[-1]["end"] = stop
            windows[-1]["events"].append(row["event"])
        else:
            windows.append(
                {"key": key, "start": start, "end": stop, "events": [row["event"]]}
            )
    return windows


def build():
    checks = b.read(b.HOME / "复验明细.json")
    with b.connect(b.P0) as db:
        revisions = dict(db.execute("select id,rev from event"))
    if any(revisions.get(x["event"]) != x["rev"] for x in checks):
        raise ValueError("P0 证据已变化，请先重新复验")
    result = []
    with b.connect(b.DB, True) as db:
        for name, rows in groups(checks).items():
            windows = combine(rows)
            longest = max((w["end"] - w["start"] for w in windows), default=0)
            reason = f"多帧线索 {len(rows)} 段。排除文字、冲突和风险后有 {len(windows)} 个候选区间，最长 {longest / 1000:g} 秒。"
            if longest < 5000:
                reason += "请补充主体清楚、动作到结果连续可见的实拍。"
            reason += "动作完整性和店铺使用范围尚未核实。"
            data = {
                "title": name + " · 等待补料",
                "reason": reason,
                "windows": windows,
                "refs": [[x["event"], x["rev"]] for x in rows],
                "rule": VERSION,
            }
            result.append(data)
        old = {
            k: (rev, s)
            for k, rev, s in db.execute("select * from topic order by revision")
        }
        for row in result:
            key = b.fingerprint(row["title"])
            rev, prev = old.get(key, (0, None))
            if prev != b.pack(row):
                db.execute(
                    "insert into topic values(?,?,?)", (key, rev + 1, b.pack(row))
                )
        for key, (rev, prev) in old.items():
            if not json.loads(prev).get("inactive") and key not in {
                b.fingerprint(r["title"]) for r in result
            }:
                db.execute(
                    "insert into topic values(?,?,?)",
                    (key, rev + 1, b.pack({"inactive": True})),
                )
    print([(t["title"], len(t["refs"]), len(t["windows"])) for t in result])


if __name__ == "__main__":
    build()
