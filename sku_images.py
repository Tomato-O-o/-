"""Local SigLIP2 features for picker matching. Never read session data or send video frames."""
import atexit
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import threading
from types import MappingProxyType
from typing import NamedTuple
from io import BytesIO
import hashlib
import http.client
import logging
import os
import re
import tempfile
import time
from urllib.parse import urlsplit
from pathlib import Path

from PIL import Image
import library
import multiframe
from engine import np
import product_evidence

CDN = r'^https://(?:img|gw|gw[0-9]|img[0-9])\.alicdn\.com/[a-zA-Z0-9_/.,@!~-]+\.(?:jpg|jpeg|png|webp)(?:_[a-zA-Z0-9_.!-]+)?$'
LIMIT = 5 * 1024 * 1024
LOG = logging.getLogger(__name__)


def download(url):
    if len(url) > 768 or not re.fullmatch(CDN, url):
        raise ValueError('主图地址不符合要求')
    target = urlsplit(url)
    conn = http.client.HTTPSConnection(target.hostname, timeout=4)
    try:
        conn.request('GET', target.path)
        response = conn.getresponse()
        if response.status != 200 or response.headers.get_content_type() not in (
                'image/jpeg', 'image/png', 'image/webp'):
            raise ValueError('没有可用主图')
        end = time.monotonic() + 6
        data = bytearray()
        while len(data) <= LIMIT and time.monotonic() < end:
            chunk = response.read1(65536)
            if not chunk:
                return bytes(data)
            data.extend(chunk)
        raise ValueError('主图过大或超时')
    finally:
        conn.close()


def pixels(src):
    with Image.open(src, formats=('JPEG','PNG','WEBP')) as im:
        if min(im.size) < 48 or im.width * im.height > 16000000:
            raise ValueError('主图尺寸异常')
        return np.asarray(im.convert('RGB').resize((224,224), Image.Resampling.BICUBIC))


def cache(kind, *identity):
    key = hashlib.sha256(str(identity).encode()).hexdigest()
    return library.BASE / 'sku-siglip2-v1' / kind / (key + '.npy')


def store(path, vector):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        np.save(tmp, vector, allow_pickle=False)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def load(path, shape):
    if path.is_file():
        try:
            v = np.load(path, allow_pickle=False)
            if v.shape == shape and np.isfinite(v).all() and (np.linalg.norm(v,axis=-1) > 0).all():
                return multiframe.normal(v.astype('float32'))
        except (ValueError, OSError, EOFError):
            LOG.warning('本地主图或代表帧缓存无效')
    return None


def photo_path(shop, product):
    return cache('products', shop, product['id'], product['name'], product['imageUrl'])


def prepare(shop, product, content=None):
    path = photo_path(shop, product)
    if load(path, (768,)) is not None:
        return True
    try:
        frame = pixels(BytesIO(content if content is not None else download(product['imageUrl'])))
        store(path, multiframe.encode([frame]*3)[0,0])
        return True
    except Exception as exc:
        # Model providers also raise native ONNX errors. The text-only picker stays available.
        LOG.warning('主图特征不可用 %s %s', product['id'], type(exc).__name__)
        return False


def views():
    try:
        path = library.BASE / product_evidence.VERSION
        stamp = library.file_revision(path)
        if stamp:
            return product_evidence.load(path, stamp)[0]
    except (OSError, ValueError, KeyError, EOFError):
        LOG.warning('代表帧索引不可用')
    return {}


def frames(item, indexed, *, build=False):
    key = item['id']
    if key in indexed:
        return multiframe.normal(indexed[key].astype('float32'))
    if not item.get('video') or not isinstance(item.get('samples'), int) or item['samples'] < 4:
        return None
    path = cache('frames', key, item.get('modified'), item['bytes'])
    value = load(path, (3,768))
    if value is not None or not build:
        return value
    try:
        folder = library.BASE/'index'/key if item.get('linked') else library.directory(key)
        value = multiframe.encode([pixels(folder/f'{i}.jpg') for i in VIEW_IDS])[0]
        store(path, value)
        return value
    except Exception as exc:
        LOG.warning('无法提取视频代表帧 %s %s', key[:8], type(exc).__name__)
        return None


# The feature builder and the on-disk index both encode the same three samples.
VIEW_IDS = (0, 2, 3)


@lru_cache(maxsize=4096)
def _usable_views(paths):
    """Keep independent, non-flat views. The cache key includes file revisions."""
    accepted = []
    for index, (path, _) in enumerate(paths):
        try:
            with Image.open(path) as source:
                # Downsampling suppresses thin lettering and compression noise.
                frame = np.asarray(source.convert('RGB').resize((48, 48), Image.Resampling.BOX),
                                   dtype=np.float32)
        except (OSError, ValueError):
            continue
        gray = frame.mean(axis=2)
        # A black frame, flat title card or plain colour chart is not a subject.
        if gray.std() < 6 or np.percentile(gray, 95) < 18:
            continue
        colours = (frame.astype(np.int32) // 24) @ np.array([121, 11, 1])
        histogram = np.bincount(colours.ravel())
        if np.sort(histogram)[-3:].sum() > gray.size * .90:
            continue
        if any(np.abs(frame - prior).mean() < 1.3 for _, prior in accepted):
            continue
        accepted.append((index, frame))
    return tuple(i for i, _ in accepted)


def _view_folder(raw):
    key = raw.get('id', '')
    samples = raw.get('samples')
    if not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key):
        return None
    if not isinstance(samples, int) or samples < 4:
        return None
    return library.BASE / 'index' / key if raw.get('linked') else library.directory(key)


def usable_views(item):
    raw = item.get('_beforeBinding', item)
    folder = _view_folder(raw)
    if folder is None:
        return ()
    if _snapshot is not None:
        with _lock:
            snapshot = _current()
            if snapshot and snapshot_enabled() and snapshot.shop == _gallery.get():
                positions = snapshot.positions.get(_source_key(raw))
                if positions is not None:
                    return positions
    paths = []
    for i in VIEW_IDS:
        path = folder / f'{i}.jpg'
        try:
            version = library.file_revision(path)
        except OSError:
            return ()
        if version is None:
            return ()
        paths.append((path, version))
    return _usable_views(tuple(paths))


def independent_scores(vectors, photo, positions):
    """Rank distinct pictures, not distinct numeric scores."""
    if vectors is None or photo is None or vectors.ndim != 2 or photo.shape != vectors.shape[1:]:
        return None
    if not .98 <= float(np.linalg.norm(photo)) <= 1.02:
        return None
    ranked = []
    for index in positions:
        if index >= len(vectors):
            continue
        vector = vectors[index]
        norm = float(np.linalg.norm(vector))
        if not np.isfinite(norm) or not .98 <= norm <= 1.02:
            continue
        score = float(vector @ photo)
        if np.isfinite(score):
            ranked.append((score, vector / norm))
    ranked.sort(key=lambda pair: -pair[0])
    if not ranked:
        return None
    best, first = ranked[0]
    for score, vector in ranked[1:]:
        if float(vector @ first) < .9995:
            return round(best, 5), round(score, 5)
    return None


# The only retained per-source data are frame indices and normalized image features.
# No rows, product images, match decisions or scores outlive the lookup.
SNAPSHOT_LIMIT = 32 * 1024 * 1024
# Allow 3 x 768 float32 values plus Python/NumPy headers and pair indices per row.
_ROW_BUDGET = 16 * 1024
_VOCABULARY_BUDGET = 2 * 1024 * 1024
_enabled = ContextVar('retrieval_snapshot', default=True)
_gallery = ContextVar('retrieval_shop', default=None)
_lock = threading.RLock()
_snapshot = None


class _Views(NamedTuple):
    vectors: np.ndarray
    positions: tuple
    independent: tuple


class _Snapshot(NamedTuple):
    shop: str
    version: tuple
    watch: library.DirectoryWatch
    entries: tuple
    positions: MappingProxyType


@contextmanager
def gallery(shop):
    with _lock:
        snapshot = _current()
        if snapshot and snapshot.shop != shop:
            _discard()
    token = _gallery.set(shop)
    try:
        yield
    finally:
        _gallery.reset(token)


@contextmanager
def without_snapshot():
    token = _enabled.set(False)
    try:
        yield
    finally:
        _enabled.reset(token)


def snapshot_enabled():
    return _enabled.get()


def _discard():
    global _snapshot
    if _snapshot is not None:
        previous, _snapshot = _snapshot, None
        try:
            previous.watch.close()
        except OSError:
            LOG.exception('目录通知关闭失败')


def _invalidate():
    _discard()
    _usable_views.cache_clear()
    library.invalidate_index()


def _current():
    """Called under the snapshot lock, including by non-gallery frame checks."""
    if _snapshot is not None:
        try:
            if _snapshot.version[0] == library.BASE and _snapshot.watch.unchanged():
                return _snapshot
        except Exception:
            LOG.exception('目录通知不可用，回退文件检查')
        _invalidate()
    return None


def clear_snapshot():
    with _lock:
        _discard()


atexit.register(clear_snapshot)


def snapshot_info():
    with _lock:
        current = _current()
        count = len(current.entries) if current else 0
        return {'rows': count, 'reserved': count * _ROW_BUDGET + _VOCABULARY_BUDGET}


def _source_key(raw):
    return (raw['id'], raw.get('revision'), raw.get('modified'), raw.get('bytes'),
            raw.get('linked'), raw.get('samples'), raw.get('video'), raw.get('indexState'))


def _version(rows, indexed):
    model = multiframe.fetch_siglip
    stamps = tuple(library.file_revision(path) for path in (
        library.BASE / 'index/catalog.npz', library.BASE / product_evidence.VERSION,
        model.TARGET / 'vision_model_fp16.onnx',
    ))
    signature = hashlib.sha256()
    for row in rows:
        raw = row.get('_beforeBinding', row)
        key = raw['id']
        signature.update(repr(_source_key(raw)).encode())
        if key in indexed:
            vector = indexed[key]
            if vector.shape != (3, 768) or vector.dtype != np.float32:
                return None
            signature.update(vector)
    return (library.BASE, product_evidence.VERSION, model.REV, stamps, signature.digest())


def _prepare(raw, indexed, positions):
    if len(positions) < 2:
        return None
    vectors = frames(raw, indexed)
    if vectors is None:
        return None
    if vectors.shape != (3, 768) or vectors.dtype != np.float32:
        raise ValueError('代表帧维度不匹配')
    if not vectors.flags.owndata:
        vectors = vectors.copy()
    vectors.setflags(write=False)
    valid = {}
    for i in positions:
        norm = float(np.linalg.norm(vectors[i]))
        if .98 <= norm <= 1.02:
            valid[i] = vectors[i] / norm
    pairs = tuple((i, j) for i in valid for j in valid if i < j and float(valid[i] @ valid[j]) < .9995)
    return _Views(vectors, tuple(valid), pairs)


def _score(entry, photo):
    if entry is None:
        return None
    # Use the very same float32 dot product, stable tie order and final rounding
    # as independent_scores. GEMM can change the last decimal near a threshold.
    values = [(float(entry.vectors[i] @ photo), i) for i in entry.positions]
    values.sort(key=lambda pair: -pair[0])
    best, first = values[0]
    for score, other in values[1:]:
        if (min(first, other), max(first, other)) in entry.independent:
            return round(best, 5), round(score, 5)
    return None


def _distinct_frames(batch):
    """Vectorized equivalent of _usable_views on small batches of RGB thumbnails."""
    # The channel sums are exact for uint8 inputs cast to float32.
    gray = (batch[..., 0] + batch[..., 1] + batch[..., 2]) / 3
    valid = gray.std(axis=(1, 2)) >= 6
    # The linear 95th percentile only needs interpolation when the two
    # adjacent samples lie on opposite sides of the brightness threshold.
    count = np.count_nonzero(gray >= 18, axis=(1, 2))
    boundary = (gray[0].size - 1) // 20 + 1
    valid &= count >= boundary
    for i in np.flatnonzero(count == boundary):
        valid[i] &= np.percentile(gray[i], 95) >= 18

    # Eleven bins per channel. Offset each frame into its own histogram.
    bins = 11 ** 3
    colours = (batch.astype(np.int32) // 24) @ np.array([121, 11, 1], dtype=np.int32)
    colours += np.arange(len(batch), dtype=np.int32)[:, None, None] * bins
    counts = np.bincount(colours.ravel(), minlength=bins * len(batch)).reshape(-1, bins)
    valid &= np.partition(counts, -3)[:, -3:].sum(axis=1) <= gray[0].size * .90
    result = []
    for start in range(0, len(batch), len(VIEW_IDS)):
        keep = []
        for i in range(len(VIEW_IDS)):
            if valid[start + i] and all(
                    np.abs(batch[start + i] - batch[start + j]).mean() >= 1.3 for j in keep):
                keep.append(i)
        result.append(tuple(keep))
    return result


def _read_chunk(items):
    batch = np.empty((len(items) * len(VIEW_IDS), 48, 48, 3), dtype=np.float32)
    for j, raw in enumerate(items):
        folder = _view_folder(raw)
        if folder is None:
            raise ValueError('代表帧路径不可用')
        for i, frame in enumerate(VIEW_IDS):
            with Image.open(folder / f'{frame}.jpg') as source:
                rgb = source if source.mode == 'RGB' else source.convert('RGB')
                batch[j * len(VIEW_IDS) + i] = np.asarray(rgb.resize((48, 48), Image.Resampling.BOX))
    return _distinct_frames(batch)


def _read_positions(items):
    # Prefer the existing file-revision checks when the thumbnails were already
    # examined. Cold workers read under the same subtree watch as the builder.
    if len(items) < 64 or _usable_views.cache_info().currsize >= len(items):
        return [usable_views(item) for item in items]
    chunks = (items[start:start + 12] for start in range(0, len(items), 12))
    with ThreadPoolExecutor(max_workers=4) as pool:
        return [value for chunk in pool.map(_read_chunk, chunks) for value in chunk]


def _build(shop, version, rows, indexed):
    watch = library.DirectoryWatch(library.BASE)
    try:
        positions = {}
        entries = []
        items = [row.get('_beforeBinding', row) for row in rows]
        for raw, valid in zip(items, _read_positions(items), strict=True):
            if not valid:
                # Do not turn a transient missing or unreadable file into a
                # persistent negative. No permission or index status is assumed.
                watch.close()
                return None
            positions[_source_key(raw)] = valid
            entry = _prepare(raw, indexed, valid)
            if entry is None and len(valid) >= 2:
                watch.close()
                return None
            entries.append(entry)
        if _version(rows, indexed) != version:
            raise RuntimeError('构建期间代表帧版本已变化')
        return _Snapshot(shop, version, watch, tuple(entries), MappingProxyType(positions))
    except BaseException:
        watch.close()
        raise


def catalog_scores(shop, rows, indexed, photo):
    """Return exact scores for the whole gallery, or None to use the scalar path."""
    global _snapshot
    if not snapshot_enabled():
        return None
    with _lock:
        try:
            if _current() and _snapshot.shop != shop:
                _discard()
            if len(rows) * _ROW_BUDGET + _VOCABULARY_BUDGET > SNAPSHOT_LIMIT:
                _discard()
                return None
            if (photo is None or os.name != 'nt'
                    or photo.shape != (768,) or not .98 <= float(np.linalg.norm(photo)) <= 1.02):
                return None
            version = _version(rows, indexed)
            if _snapshot and version != _snapshot.version:
                _discard()
            if version is None:
                return None
            if _snapshot is None:
                _snapshot = _build(shop, version, rows, indexed)
                if _snapshot is None:
                    return None
            scores = [_score(entry, photo) for entry in _snapshot.entries]
            if _snapshot.watch.unchanged():
                return scores
            _invalidate()
        except Exception:
            _invalidate()
            LOG.exception('只读检索快照失效，回退逐条核对')
        return None
