"""Rebuild the current view atomically. Keep earlier versions and use receipts."""

import math
import time
from collections import Counter
from pathlib import Path

import quality

from . import base as b
from .media import inspect


def init():
    with b.connect(b.DB, True) as db:
        db.executescript(Path(__file__).with_name("schema.sql").read_text("utf8"))


def sides(path):
    result = {}
    for name, expected in [("sources", list), ("workflow", dict), ("platform", dict)]:
        side = path.with_suffix("." + name + ".json")
        if side.exists():
            data = b.read(b.local(side, b.MOVIES))
            if not isinstance(data, expected):
                raise ValueError("记录结构错误")
            result[name] = data
    return result


def ms(seconds):
    if type(seconds) in (float, int) and math.isfinite(seconds):
        return round(seconds * 1000)
    return None


def trace(rows, workflow, qc, assets, verified):
    issues, shots = [], []
    end = 0
    exported = workflow.get("export", [])
    if not rows:
        issues.append("缺逐镜来源")
    if not workflow:
        issues.append("缺制作流程")
    if len(rows) > 20 or len(exported) != len(rows):
        issues.append("镜数超限或分镜数量不符")
    for i, row in enumerate(rows):
        key = row.get("assetId") or row.get("libraryId")
        start, stop = ms(row.get("inPoint")), ms(row.get("outPoint"))
        left, right = ms(row.get("start")), ms(row.get("end"))
        shot = {
            "asset": key,
            "start": start,
            "stop": stop,
            "left": left,
            "right": right,
            "name": row.get("name", ""),
            "sku": row.get("sku"),
            "speed": row.get("speed"),
            "text": exported[i].get("text", "") if i < len(exported) else "",
        }
        if key not in assets:
            issues.append("原片身份无法核对")
        else:
            if key not in verified:
                try:
                    verified[key] = b.digest(b.source(assets[key])) == key
                except (OSError, ValueError):
                    verified[key] = False
            if not verified[key]:
                issues.append("原片缺失或摘要变化")
            if stop is not None and stop > ms(assets[key]["seconds"]):
                issues.append("原片取段越界")
        if row.get("assetId") and row.get("libraryId") not in (None, key):
            issues.append("原片标识冲突")
        if start is None or stop is None or not 0 <= start < stop:
            issues.append("缺有效实取区间")
        if (
            left is None
            or right is None
            or left < 0
            or right <= left
            or abs(left - end) > 1
        ):
            issues.append("时间轴异常")
        end = right or 0
        if row.get("previewOnly") or row.get("conflict"):
            issues.append("试用或冲突区间")
        shots.append(shot)
    if rows and qc["decoded"] and abs(end - ms(qc["seconds"])) > 1000 / qc["fps"]:
        issues.append("时间轴与实测时长不符")
    return shots, issues


def record(path, assets, verified):
    official = bool(b.OFFICIAL.fullmatch(path.name))
    key = b.digest(b.local(path, b.MOVIES))
    qc = inspect(path, key)
    detail, shots, issues = {}, [], list(qc["issues"])
    try:
        data = sides(path)
        workflow = data.get("workflow", {})
        rows = data.get("sources", [])
        group = "+".join(sorted(set(data) - {"platform"})) or "none"
        shots, reasons = trace(rows, workflow, qc, assets, verified)
        issues.extend(reasons)
        old = workflow.get("quality", {}).get("status", "未记录")
        recheck = quality.assess(workflow, rows) if rows and workflow else {}
        if recheck.get("status") != "本机初检通过":
            issues.append("旧规则复检未通过或缺证据")
        detail = {
            "title": workflow.get("planning", {}).get("goal", "")[:100],
            "old": old,
            "quality": recheck,
            "sideHash": b.fingerprint(data),
            "platform": data.get("platform"),
            "group": group,
            "voiced": workflow.get("voiced"),
            "original": workflow.get("originals", []),
        }
    except (
        AttributeError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OSError,
        OverflowError,
    ):
        group = "invalid"
        issues.append("附属记录损坏或不可读")
    category = "历史" if official else "测试"
    if not qc["decoded"] or group == "invalid":
        category = "失败" if official else "测试"
    detail.update(issues=list(dict.fromkeys(issues)), rule=b.RULE, group=group)
    version = b.fingerprint([path.name, key, detail, shots, qc])
    return {
        "name": path.name,
        "version": version,
        "sha": key,
        "category": category,
        "detail": detail,
        "qc": qc,
        "shots": shots,
    }


def store(db, row):
    v, key = row["version"], row["sha"]
    db.execute(
        "insert into media values(?,?) on conflict(sha) do update set technical=excluded.technical",
        (key, b.pack(row["qc"])),
    )
    db.execute(
        "insert or ignore into film values(?,?,?,?,?,?)",
        (v, row["name"], key, row["category"], b.pack(row["detail"]), b.now()),
    )
    db.executemany(
        "insert or ignore into shot values(?,?,?,?,?,?)",
        [
            (v, i, s["asset"], s["start"], s["stop"], b.pack(s))
            for i, s in enumerate(row["shots"], 1)
        ],
    )
    db.execute("insert into current_file values(?,?)", (row["name"], v))


def scan():
    started = time.perf_counter()
    assets, verified = b.manifest(), {}
    init()
    with b.connect(b.DB) as db:
        prior = dict(db.execute("select name,version from current_file"))
        last = db.execute("select max(id) from scan").fetchone()[0]
    rows = []
    for path in b.movies():
        try:
            rows.append(record(path, assets, verified))
        except (OSError, ValueError):
            if not b.OFFICIAL.fullmatch(path.name):
                continue
            error = {"issues": ["文件无法访问"], "group": "invalid", "rule": b.RULE}
            rows.append(
                {
                    "name": path.name,
                    "version": b.fingerprint([path.name, error]),
                    "sha": "missing-" + path.name,
                    "category": "失败",
                    "detail": error,
                    "qc": {"decoded": False},
                    "shots": [],
                }
            )
    history = [r for r in rows if r["category"] != "测试"]
    good = [r for r in history if r["category"] == "历史"]
    current = {r["name"]: r["version"] for r in rows}
    report = {
        "at": b.now(),
        "files": len(rows),
        "history": len(history),
        "tests": len(rows) - len(history),
        "groups": Counter(r["detail"]["group"] for r in history),
        "success": len(good),
        "failed": len(history) - len(good),
        "unique": len({r["sha"] for r in good}),
        "new": len(current.keys() - prior.keys()),
        "missing": len(prior.keys() - current.keys()),
        "changed": sum(prior[k] != current[k] for k in current.keys() & prior.keys()),
        "old": Counter(
            r["detail"].get("old") for r in good if "workflow" in r["detail"]["group"]
        ),
        "platform": sum(bool(r["detail"].get("platform")) for r in good),
        "issues": Counter(i for r in history for i in r["detail"]["issues"]),
        "technicalClean": sum(not r["qc"]["issues"] for r in good),
        "pendingProof": sum(not r["detail"]["issues"] for r in good),
        "seconds": round(time.perf_counter() - started, 3),
    }
    report["duplicates"] = len(good) - report["unique"]
    with b.connect(b.DB, True) as db:
        if db.execute("select max(id) from scan").fetchone()[0] != last:
            raise RuntimeError("另一次扫描已提交，请重新核对")
        db.execute("delete from current_file")
        for row in rows:
            store(db, row)
        db.execute(
            "insert into scan(at,report) values(?,?)", (report["at"], b.pack(report))
        )
    b.save(b.HOME / "迁移对账.json", report)
    return report


if __name__ == "__main__":
    print(b.pack(scan()))
