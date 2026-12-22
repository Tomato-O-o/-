"""Read-only inventory sweep, separate from blind selection or natural demand."""

import time
from collections import Counter

from . import base as b
from . import service as s


def counts():
    with b.connect(b.DB) as db:
        return {
            table: db.execute("select count(*) from " + table).fetchone()[0]
            for table in (
                "film",
                "media",
                "shot",
                "current_file",
                "job",
                "rights",
                "evidence",
                "usage",
            )
        }


def run():
    shop = b.read(b.HOME / "S0/对账.json")["shop"]
    items = s.catalog(shop)
    before = counts()
    started = time.monotonic()
    covered = set()
    found = set()
    reports = {}
    for ratio in b.RATIOS:
        totals = Counter()
        with b.connect(b.DB) as db:
            for item in items:
                result = s.matches(db, shop, item, ratio, 5, 60)
                if result["total"]:
                    covered.add(item)
                    found.update(x["sha"] for x in result["items"])
                totals.update(result["excluded"])
        reports[ratio] = totals
    if b.fingerprint(items) != b.fingerprint(s.catalog(shop)) or before != counts():
        raise RuntimeError("检索期间基准变化，放弃汇总")
    report = {
        "at": b.now(),
        "rule": b.RULE,
        "shop": shop,
        "products": len(items),
        "queries": len(items) * len(reports),
        "catalog": b.fingerprint(items),
        "matchingProducts": len(covered),
        "directFiles": len(found),
        "exclusionsByRecord": reports,
        "countsBeforeAndAfter": before,
        "seconds": round(time.monotonic() - started, 2),
    }
    b.save(b.HOME / "库存全查.json", report)
    print(b.pack(report))


if __name__ == "__main__":
    run()
