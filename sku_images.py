"""Local SigLIP2 features for picker matching. Never read session data or send video frames."""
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
    stamp = product_evidence.stamp(library.BASE)
    if stamp:
        try:
            return product_evidence.load(library.BASE/product_evidence.VERSION, stamp)[0]
        except (OSError, ValueError, KeyError):
            LOG.warning('代表帧索引不可用')
    return {}


def frames(item, indexed, *, build=False):
    key = item['id']
    if key in indexed:
        return multiframe.normal(indexed[key].astype('float32'))
    if not item.get('video') or item.get('samples',0) < 4:
        return None
    path = cache('frames', key, item.get('modified'), item['bytes'])
    value = load(path, (3,768))
    if value is not None or not build:
        return value
    try:
        folder = library.BASE/'index'/key if item.get('linked') else library.directory(key)
        value = multiframe.encode([pixels(folder/f'{i}.jpg') for i in (0,2,3)])[0]
        store(path, value)
        return value
    except Exception as exc:
        LOG.warning('无法提取视频代表帧 %s %s', key[:8], type(exc).__name__)
        return None
