"""S0: freeze actual files and local database snapshots without touching the originals."""

import json
import shutil
import sqlite3
import time
import uuid
from collections import Counter
from contextlib import closing

from . import base as b


def backup(src, dest):
    with b.connect(src) as db, closing(sqlite3.connect(dest)) as target:
        db.backup(target)
        if target.execute("pragma quick_check").fetchone()[0] != "ok":
            raise ValueError("快照自检失败")


def freeze():
    final = b.HOME / "S0"
    if final.exists():
        for name, key in b.read(final / "校验.json").items():
            if b.digest(final / name) != key:
                raise ValueError("冻结文件已改变 " + name)
        return b.read(final / "对账.json")
    stage = b.HOME / ("冻结中-" + uuid.uuid4().hex)
    stage.mkdir(parents=True)
    if shutil.disk_usage(stage).free < 3 * 2**30:
        raise RuntimeError("磁盘空间不足")
    report = {
        "at": b.now(),
        "rule": b.RULE,
        "paidCNY": 0,
        "external": False,
        "autoProduction": False,
        "rights": "需核实原片、店铺、用途、有效期。旧标签只作线索",
        "reuse": "同店同商品已送审、已发布或结果未知均拦截",
        "blind": {
            "production": [20, 10],
            "selection": [20, 8, 6, 6],
            "goals": [17, 0, 9, 18, 36],
            "review": "同组隔离，两人盲评，分歧仲裁，未标真值不计成绩",
            "p95ms": 3000,
        },
    }
    backup(b.P0, stage / "镜头.sqlite")
    backup(b.CATALOG, stage / "店铺.sqlite")
    m = b.manifest()
    shutil.copyfile(b.MANIFEST, stage / "原片.json")
    for filename in ["operations-20261217.json", "import-authorization.json"]:
        if (b.LIB / filename).exists():
            shutil.copyfile(b.LIB / filename, stage / filename)
    with b.connect(stage / "镜头.sqlite") as db:
        ids = {x[0] for x in db.execute("select k from asset")}
        report["events"] = db.execute("select count(*) from event").fetchone()[0]
        report["p0Mismatch"] = sorted(ids ^ m.keys())
        report["corrections"] = db.execute("select count(*) from history").fetchone()[0]
    with b.connect(stage / "店铺.sqlite") as db:
        stores = [x[0] for x in db.execute("select distinct shop from material_match")]
        if len(stores) != 1:
            raise ValueError("本机试点须明确唯一店铺")
        report["shop"] = stores[0]
        report["products"] = len(b.products(db, stores[0]))
        matches = {
            k: json.loads(data)
            for k, data in db.execute(
                "select asset,data from material_match where shop=?", (stores[0],)
            )
        }
        videos = {k for k, v in matches.items() if v["video"]}
        report.update(
            videos=len(m),
            catalogMismatch=sorted(videos ^ m.keys()),
            images=len(matches) - len(videos),
            legacyRights=Counter(v.get("usage") for v in m.values()),
        )
    report["sourceMismatch"] = []
    for key, row in m.items():
        try:
            if b.digest(b.source(row)) == key:
                continue
        except (OSError, ValueError):
            pass
        report["sourceMismatch"].append(key)
    started = time.perf_counter()
    files, render, groups = {}, [], Counter()
    for path in b.movies():
        key = b.digest(b.local(path, b.MOVIES))
        files[path.name] = key
        if not b.OFFICIAL.fullmatch(path.name):
            continue
        sides = set()
        for ext in ("workflow", "sources", "platform"):
            side = path.with_suffix("." + ext + ".json")
            if side.exists():
                shutil.copyfile(b.local(side, b.MOVIES), stage / side.name)
                sides.add(ext)
        if "workflow" in sides:
            old = b.read(stage / path.with_suffix(".workflow.json").name)
            if old.get("renderSeconds"):
                render.append(old["renderSeconds"])
        groups["+".join(sorted(sides - {"platform"})) or "none"] += 1
    report.update(
        history=sum(groups.values()),
        files=len(files),
        groups=groups,
        unique=len({v for k, v in files.items() if b.OFFICIAL.fullmatch(k)}),
        inventorySeconds=round(time.perf_counter() - started, 3),
        legacyRenderSeconds=render,
    )
    b.save(stage / "文件.json", files)
    b.save(stage / "对账.json", report)
    b.save(
        stage / "校验.json",
        {p.name: b.digest(p) for p in stage.iterdir() if p.is_file()},
    )
    stage.rename(final)
    return report


if __name__ == "__main__":
    print(b.pack(freeze())[:1500])
