"""剪序 P0. No writes into source media or the running desktop catalog."""
import hashlib, json, os, sys, sqlite3, time, uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __package__:
    # Installed program files and the persistent workspace have different roots.
    from engine import ROOT as DEV
else:
    DEV = HERE.parent
ROOT = DEV.parents[2]
LIB = (DEV / 'library').resolve()
MEDIA = (DEV / '视频素材库').resolve()
HOME = ROOT / 'P0-MVP验收'
SNAP = HOME / '基准'
CACHE = HOME / '窗口'
DB = HOME / '镜头.sqlite'
if not __package__:
    sys.path[:0] = [str(DEV / x) for x in ('', '.runtime', '.vision', '.scene', '.inference')]
import numpy as np

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def read(path):
    return json.loads(path.read_text('utf-8-sig'))

def dump(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(',', ':'))

def save(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.'+uuid.uuid4().hex+'.part')
    tmp.write_text(dump(x), 'utf8')
    os.replace(tmp, path)

def media_path(r):
    path = (ROOT / r['path']).resolve(strict=True)
    if not (path.is_relative_to(MEDIA) or path.is_relative_to(LIB)):
        raise ValueError('不允许访问库外路径')
    return path

def manifest():
    path = SNAP/'清单.json'
    if sha(path) != read(SNAP/'校验.json')['manifest']:
        raise ValueError('基准清单发生变化')
    return read(path)

def db(path=DB):
    con=sqlite3.connect(path,timeout=30)
    con.row_factory=sqlite3.Row
    con.execute('pragma foreign_keys=ON')
    return con

