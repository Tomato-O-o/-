"""Local image job storage. Only explicitly selected reference pixels may leave the PC."""
import base64
import binascii
import io
import json
import re
import threading
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
import requests

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

import director

FOLDER = Path(__file__).resolve().parent/'output'/'ai'
FOLDER.mkdir(exist_ok=True,parents=True)
LOCK = threading.Lock()
ACTIVE = set()
MODEL = 'gpt-image-2.5-flare'


class SceneRequest(BaseModel):
    model_config = ConfigDict(strict=True,extra='forbid',str_strip_whitespace=True)
    prompt: str = Field(min_length=1,max_length=1200)
    ratio: Literal['9:16','16:9','3:4','1:1']
    mode: Literal['atmosphere','product']
    allow_reference: bool = False


def path(key):
    if not re.fullmatch(r'[0-9a-f]{32}',key):
        raise ValueError('无效的画面编号')
    return FOLDER/f'{key}.png'


def sanitize(raw,limit):
    try:
        with Image.open(io.BytesIO(raw),formats=('PNG','JPEG','WEBP')) as image:
            if image.width*image.height>24_000_000 or min(image.size)<64:
                raise ValueError('请使用清晰的商品图，最长不超过 2400 万像素')
            clean = ImageOps.exif_transpose(image)
            clean.thumbnail((limit,limit),Image.Resampling.LANCZOS)
            out = Image.new('RGB',clean.size,'white')
            layer = clean.convert('RGBA')
            out.paste(layer,mask=layer.getchannel('A'))
            buf = io.BytesIO()
            out.save(buf,format='PNG')
            return buf.getvalue()
    except (OSError,Image.DecompressionBombError) as exc:
        raise ValueError('图片无法解码，请检查文件格式') from exc


def describe(spec):
    product = spec.mode=='product'
    size = {'1:1':'1024x1024','16:9':'1536x1024'}.get(spec.ratio,'1024x1536')
    rule = ('严格保留参考图中的商品造型、颜色、比例、标识及包装，不要增加部件，不要增加功能。'
            '只更换商品所在环境，商品完整可见。' if product else
            '只拍环境氛围空镜，不要绘制商品、包装或任何品牌，留出视觉空间，用来连接两段商品实拍。')
    prompt = (f'电商短视频中的单个写实摄影镜头，画面最终将居中裁切成{spec.ratio}，主体放在中央，'
              '底部留出字幕安全区。自然光影，克制的商业构图。无拼贴、无字幕、无水印、无价格。'
              f'场景描述为「{spec.prompt}」。必须遵守以下要求。'+rule)
    payload = {'model':MODEL,'prompt':prompt,'size':size,'n':1}
    endpoint = 'images/edits' if product else 'images/generations'
    return endpoint,payload

def create(spec,reference=None):
    product=spec.mode=='product'
    if product!=bool(reference) or product!=spec.allow_reference:
        raise ValueError('生成同款场景需要确认一张参考图')
    endpoint,payload=describe(spec)
    result = director.api(endpoint,payload,reference=reference)
    return decode(result)


def download(url):
    parts = urlsplit(url)
    if (parts.scheme!='https' or parts.netloc!=urlsplit(director.BASE).netloc
            or not parts.path.startswith('/')):
        raise ValueError('图片下载地址不是当前服务，已停止下载')
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.get(url,timeout=(8,60),allow_redirects=False,stream=True) as response:
                if response.status_code!=200:
                    raise ValueError(f'图片下载失败 HTTP {response.status_code}，请勿重复生成')
                data = bytearray()
                for block in response.iter_content(65536):
                    data.extend(block)
                    if len(data)>24_000_000:
                        raise ValueError('图片超过 24 MB')
                return bytes(data)
    except requests.RequestException:
        raise ValueError('画面已生成，下载连接中断，未重复生成') from None


def decode(result):
    try:
        item = result['data'][0]
        if not item.get('b64_json') and isinstance(item.get('url'),str):
            return sanitize(download(item['url']),3072)
        raw = base64.b64decode(item['b64_json'],validate=True)
    except (KeyError,TypeError,IndexError,binascii.Error,AttributeError):
        raise ValueError('接口没有返回有效图片，未自动重试，请先核对接口用量') from None
    return sanitize(raw,3072)


def status(key):
    target = path(key)
    if target.is_file():
        return {'state':'ready','key':key}
    if key in ACTIVE:
        return {'state':'running','key':key}
    marker = target.with_suffix('.json')
    if marker.exists():
        try:
            data = json.loads(marker.read_text('utf8'))
            if data.get('state')=='failed':
                return data
        except (OSError,ValueError):
            pass
        return {'state':'unknown','message':'上次请求结果未知，未重发，请核对接口用量'}
    return None


def reserve(key):
    with LOCK:
        previous = status(key)
        if previous:
            return previous
        if ACTIVE:
            raise ValueError('已有一张画面在生成，请稍候')
        with path(key).with_suffix('.json').open('x',encoding='utf8') as marker:
            marker.write('{"state":"running"}')
        ACTIVE.add(key)
    return None


def run(key,spec,reference):
    target = path(key)
    try:
        import flowtrace
        endpoint,payload=describe(spec)
        flowtrace.save(target.with_suffix('.workflow.json'),dict(
            **payload,endpoint=endpoint,mode=spec.mode,ratio=spec.ratio,reference=reference is not None))
        raw = create(spec,reference)
        temp = target.with_suffix('.part')
        temp.write_bytes(raw)
        temp.replace(target)
    except Exception as exc:
        message = str(exc) if type(exc) is ValueError else '画面生成中断，请检查接口用量和本机存储'
        target.with_suffix('.json').write_text(json.dumps(
            {'state':'failed','message':message},ensure_ascii=False),encoding='utf8')
    finally:
        with LOCK:
            ACTIVE.discard(key)
