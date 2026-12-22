"""Join only explicit library cuts, in the order picked on this PC."""
import hashlib
import threading
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict, Field

import engine
import library
import scene_tags

busy = threading.Lock()
_decoders = threading.BoundedSemaphore(2)


@lru_cache(maxsize=384)
def _thumbnail(path, stamp, time):
    with _decoders:
        return engine.ff('-ss',str(time),*engine.source(str(path)), '-map','0:v:0',
                         '-frames:v','1','-vf','scale=320:320:force_original_aspect_ratio=decrease',
                         '-f','image2pipe','-c:v','mjpeg','-q:v','4','-')


def thumbnail(key, index, revision):
    item = library.entry(key)
    rows = scene_tags.segments(item)
    if revision != item['revision'] or not 0 <= index < len(rows):
        raise ValueError('片段已变化')
    path = library.source(key)
    return _thumbnail(path,path.stat().st_mtime_ns,rows[index]['time'])


class Pick(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    key: str = Field(pattern=r'^[a-f0-9]{64}$')
    revision: int = Field(ge=1)
    index: int = Field(ge=0, le=1500)
    start: float = Field(ge=0, lt=600)
    end: float = Field(gt=0, le=600)


class Selection(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    picks: list[Pick] = Field(min_length=1, max_length=24)


def resolve(selection):
    sources = {}
    rows = []
    used = set()
    for pick in selection.picks:
        token = (pick.key, pick.index)
        if token in used:
            raise ValueError('同一片段只能选一次。')
        used.add(token)
        if pick.key not in sources:
            item = library.entry(pick.key)
            if not library.licensed(item) or not item.get('video'):
                raise ValueError('所选素材的使用状态已变化，请重新选片。')
            sources[pick.key] = item, library.source(pick.key), scene_tags.segments(item)
        item, path, segments = sources[pick.key]
        if pick.revision != item['revision'] or pick.index >= len(segments):
            raise ValueError('素材已更新，请刷新后重新选片。')
        row = segments[pick.index]
        if ((pick.start, pick.end) != (row['start'], row['end'])
                or pick.start >= pick.end or pick.end > item['seconds'] + .01):
            raise ValueError('片段范围已变化，请刷新后重新选片。')
        rows.append((path, pick.start, pick.end))
    if sum(b-a for _,a,b in rows) > 120.001:
        raise ValueError('一次最多导出 120 秒。')
    return rows


def render(selection):
    rows = resolve(selection)
    stamps = {}
    for pick,(path,_,_) in zip(selection.picks, rows):
        if path in stamps:
            continue
        stat = path.stat()
        stamps[path] = (stat.st_size, stat.st_mtime_ns)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != pick.key:
                raise ValueError('原件已变化，请重新入库。')
    with TemporaryDirectory(prefix='.cut-', dir=engine.ROOT) as tmp:
        folder = Path(tmp)
        parts = []
        for i,(path,a,b) in enumerate(rows):
            part = folder/f'{i}.mp4'
            # Fit the full picture. Preserve any captions or logos in the source.
            filters = ('setpts=PTS-STARTPTS,fps=30,scale=720:960:force_original_aspect_ratio=decrease:'
                       'force_divisible_by=2,pad=720:960:(ow-iw)/2:(oh-ih)/2,setsar=1')
            # Millisecond-rounded indices can fall just after the first frame's PTS.
            engine.ff('-ss', f'{max(0,a-.0005):.6f}', *engine.source(str(path)),
                      '-frames:v',str(max(1,round((b-a)*30))),
                      '-map','0:v:0','-an','-sn','-dn','-map_metadata','-1',
                      '-vf',filters,'-pix_fmt','yuv420p','-c:v','libx264','-threads','3',
                      '-preset','veryfast','-crf','18','-movflags','+faststart',str(part))
            parts.append(part)
        output = parts[0]
        if len(parts) > 1:
            listing = folder/'parts.txt'
            listing.write_text(''.join(f"file '{part.name}'\n" for part in parts),encoding='ascii')
            output = folder/'joined.mp4'
            engine.ff('-protocol_whitelist','file','-f','concat','-safe','1','-i',str(listing),
                      '-c','copy','-movflags','+faststart',str(output))
        if rows != resolve(selection):
            raise ValueError('素材状态有变化，请重新选片。')
        for path,stamp in stamps.items():
            stat = path.stat()
            if stamp != (stat.st_size, stat.st_mtime_ns):
                raise ValueError('原件已变化，请重新选片。')
        return output.read_bytes()
