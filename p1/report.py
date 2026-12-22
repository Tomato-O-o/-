"""Local reconciliation and group-isolated candidate pool for later blind sampling."""

import csv
import json
from collections import defaultdict

from . import base as b
from . import service


def split():
    path = b.HOME / "离线抽样池.json"
    if path.exists():
        return b.read(path)
    home = b.HOME / "S0"
    records = b.read(home / "原片.json")
    seen = {k for k, v in records.items() if v["category"] in ("爆米花", "面条")}
    for side in home.glob("*.sources.json"):
        for shot in b.read(side):
            key = shot.get("assetId") or shot.get("libraryId")
            if key in records:
                seen.add(key)
    duplicate = defaultdict(set)
    with b.connect(home / "镜头.sqlite") as db:
        for key, grp in db.execute("select k,grp from event where grp != ''"):
            duplicate[grp].add(key)
    # Transitive closure: a source can connect multiple separate groups.
    count = -1
    while len(seen) != count:
        count = len(seen)
        for group in duplicate.values():
            if seen.intersection(group):
                seen.update(group)
    pool = set(records) - seen
    if any(group & pool and group & seen for group in duplicate.values()):
        raise ValueError("重复组跨集")
    result = {
        "at": b.now(),
        "dev": sorted(seen),
        "remaining": sorted(pool),
        "groups": len(duplicate),
        "note": "仅按本次复验与可追溯历史排除开发集。未确认既往其他实验曝光，未抽题、未标真值。",
    }
    with path.open("x", encoding="utf8") as f:
        f.write(b.pack(result))
    return result


def safe(value):
    return (
        "'" + value
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
        else value
    )


def report():
    shop = b.read(b.HOME / "S0/对账.json")["shop"]
    with b.connect(b.DB) as db:
        if (
            db.execute("pragma quick_check").fetchone()[0] != "ok"
            or db.execute("pragma foreign_key_check").fetchone()
        ):
            raise ValueError("库存自检失败")
        data = service.archive(db, shop)
        scans = [
            json.loads(r[0]) for r in db.execute("select report from scan order by id")
        ]
    b.save(b.HOME / "历次盘点.json", scans)
    with (b.HOME / "逐条核对.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "文件",
                "类别",
                "版本",
                "内容摘要",
                "原需求",
                "画幅",
                "实测秒",
                "旧质检",
                "有平台记录",
                "逐镜来源数",
                "实取区间数",
                "需核对",
            ]
        )
        for row in data["items"]:
            actual = sum(
                s["start"] is not None and s["stop"] is not None for s in row["shots"]
            )
            writer.writerow(
                [
                    safe(row["name"]),
                    row["category"],
                    row["version"],
                    row["sha"],
                    safe(row["title"]),
                    row["ratio"],
                    row["seconds"],
                    row["old"],
                    "是" if row["platform"] else "否",
                    len(row["shots"]),
                    actual,
                    "、".join(row["reasons"]),
                ]
            )
    pools = split()
    print(
        "开发排除",
        len(pools["dev"]),
        "剩余待抽",
        len(pools["remaining"]),
        "重复组",
        pools["groups"],
    )


if __name__ == "__main__":
    report()
