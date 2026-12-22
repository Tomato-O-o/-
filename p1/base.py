import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime

from . import DEV

ROOT = DEV.parents[2]
HOME = ROOT / "P1-本机试点"
MOVIES = ROOT / "素材/自动成片"
LIB = ROOT / "素材/素材库与店铺数据"
CATALOG = LIB / "guanghe-drafts.sqlite"
P0 = ROOT / "P0-MVP验收/镜头.sqlite"
MANIFEST = P0.parent / "基准/清单.json"
DB = HOME / "库存.sqlite"
OFFICIAL = re.compile(r"成片-\d{8}-\d{6}-[a-f0-9]{32}\.mp4")
RULE = "p1-local-0.1"
RATIOS = ("9:16", "3:4", "1:1")


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def save(path, data):
    temp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    temp.write_text(pack(data), "utf8")
    temp.replace(path)


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fingerprint(data):
    return hashlib.sha256(pack(data).encode()).hexdigest()


@contextmanager
def connect(path, write=False):
    target = path.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(target, uri=True, timeout=15)) as db:
        db.row_factory = sqlite3.Row
        db.execute("pragma foreign_keys=on")
        with db:
            db.execute("begin immediate" if write else "begin")
            yield db


def local(path, folder):
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(folder.resolve()) or not resolved.is_file():
        raise ValueError("文件不在受信目录")
    return resolved


def movies():
    if not MOVIES.is_dir():
        raise FileNotFoundError("历史目录不可用")
    return sorted(
        p for p in MOVIES.iterdir() if p.suffix.lower() == ".mp4" and p.is_file()
    )


def manifest():
    if digest(MANIFEST) != read(MANIFEST.with_name("校验.json"))["manifest"]:
        raise ValueError("P0 清单已变更")
    return read(MANIFEST)


def source(row):
    return local(ROOT / row["path"], ROOT / "素材")


def products(db, shop):
    # A later cache entry wins. Do not collapse contradictory titles into a positive match.
    result, titles = {}, {}
    for row in db.execute(
        "select items from shop_search where shop=? order by updated,rowid", (shop,)
    ):
        for item in json.loads(row[0]):
            key = str(item["id"])
            if key and item["name"]:
                result[key] = dict(item, id=key)
                titles.setdefault(key, set()).add(item["name"])
    for key, names in titles.items():
        if len(names) > 1:
            result[key]["conflictingTitles"] = sorted(names)
    return result
