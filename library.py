"""Per-PC media catalog. Original files are never changed or removed."""
from contextvars import ContextVar
from contextlib import contextmanager
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Literal
from functools import lru_cache

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import from_json

from engine import ROOT, VIDEOS, media_path
import autoindex
import astra_review
import intent
import product_evidence
import product_vocab
import product_labels

BASE = ROOT/'library'
POOL = ROOT/'视频素材库'
LOCK = threading.Lock()
BASE.mkdir(exist_ok=True)


class Search(BaseModel):
    model_config = ConfigDict(strict=True,extra='forbid',str_strip_whitespace=True)
    goal: str = Field(min_length=1,max_length=1200)
    limit: int = Field(default=6,ge=1,le=24)
    group: str = Field(default='',max_length=80)
    strict_sources: bool = False
    indexed_only: bool = False
    preview_fallback: bool = False
    ratio: Literal['9:16','1:1','16:9','3:4'] = '9:16'
    fit: Literal['cover','contain'] = 'cover'


class ShotTags(BaseModel):
    model_config = ConfigDict(strict=True,extra='forbid',str_strip_whitespace=True)
    index: int = Field(ge=0,le=1500)
    start: float | None = Field(default=None,ge=0,le=600)
    end: float | None = Field(default=None,gt=0,le=600)
    objects: str = Field(max_length=64)
    actions: str = Field(max_length=64)
    restore: bool = False


class Recognition(BaseModel):
    model_config = ConfigDict(strict=True,extra='forbid')
    revision: int = Field(ge=1)


class Update(BaseModel):
    model_config = ConfigDict(strict=True,extra='forbid',str_strip_whitespace=True)
    tags: str = Field(max_length=120)
    revision: int = Field(ge=1)
    archived: bool
    shot: ShotTags | None = None
    product: str | None = Field(default=None,max_length=120,pattern=r'^[\w·、，, -]*$')


def directory(key):
    if not re.fullmatch('[a-f0-9]{64}',key):
        raise ValueError('素材编号无效')
    return BASE/key

# Reviewed category only, never a SKU assertion. Applies to identical files after a rescan.
KUMQUAT_DARK='23b61f934b3feb98db6ad5583631699e6361f264cda9fc3affdade148daf2491'
KUMQUAT_LIGHT='c0f69ec0d24f3aa5619b1dd6c9cff80f678bb93bb6490d96ca9a315812df1ef1'
REVIEWED={
    KUMQUAT_DARK:'甘草金桔',
    KUMQUAT_LIGHT:'甘草金桔',
    'a081ba6dd51df6bbfb4db1cf50f97a9ef1e3e01f5583977ce3ae07cf0981b31e':'面条',
    '2c46a6385a974b7919194adf972c35f656c8c3f13efdb646d41da6ce5baf3cc0':'腊肠',
    'd1eb88750d694ab53c32254844942b8a56a84393e31fc2dd08634ebbca486982':'腊肠',
    '124a0126444c9a7bca20be9c22fbd665c946a6f4a6d614d73dcde4bcd48137b3':'腊肉',
}

def apply_product(row,category,origin):
    import categories
    products=list(dict.fromkeys(re.findall(r'[\w·-]+',category)))
    if not products or len(products)>8 or any(len(p)>24 for p in products):
        raise ValueError('商品名用空格分开，每个最多 24 个字，最多 8 个。')
    category=products[0]
    row['products']=products
    row.pop('productHint',None)
    row.update(group=categories.PARENT.get(category,product_vocab.GROUPS.get(category,'自定义商品' if category!='待确认' else category)),
               category=category,reviewed=True,categorySource=origin,
               visual=' · '.join([category,*row.get('actions',[])[:3]]))


def reviewed_categories(rows):
    path=BASE/'category-review-1217.json'
    if path.exists():
        reviews=json.loads(path.read_text(encoding='utf8'))
        for row in rows:
            review=reviews.get(row['id'])
            if review:
                if review.get('product'):
                    apply_product(row,review['product'],review['origin'])
                    if review['origin'] in ('包装复核','同镜头复核','字幕复核') and review.get('evidence'):
                        row['reviewTimes']=review['evidence']
                        row['reviewBasis']=review.get('basis','原片包装')
                if review.get('group'):
                    row['group']=review['group']
                if review.get('overlay'):
                    row['overlay']=review['overlay']
                if 'segments' in review:
                    row['checkedSegments']=review['segments']
                    if review.get('replaceSegments'):
                        row['replaceSegments']=True
                        row['points']=[dict(time=s['time'],action=s['actions'][0]) for s in review['segments'] if s['actions']]
                        row['actions']=list(dict.fromkeys(a for s in review['segments'] for a in s['actions']))
                        row['visual']=' · '.join(row['products']+row['actions'][:3])
    for row in rows:
        category=REVIEWED.get(row['id'])
        if category:
            group={'面条':'米面主食','甘草金桔':'坚果与果干'}.get(category,'果蔬生鲜')
            row.update(group=group,category=category,
                       visual=' · '.join([category,*row.get('actions',[])[:3]]),reviewed=True)

@lru_cache(maxsize=1)
def _load(index,stamp):
    from engine import np
    with np.load(index,allow_pickle=False) as data:
        rows=json.loads(str(data['metadata']))
        reviewed_categories(rows)
        features=data['features']
        if rows:
            import categories
            import logging
            try:
                categories.refine_products(rows,features)
            except (OSError,ImportError,ValueError) as exc:
                logging.warning('商品标签补充失败，沿用原索引 (%s)',type(exc).__name__)
            try:
                product_evidence.catalog(BASE,rows,features)
            except (OSError,ValueError,KeyError,ImportError) as exc:
                logging.warning('双模型复核索引不可用，沿用原索引 (%s)',type(exc).__name__)
            # These are independent inspections of thumbnails, never model replies.
            audit=BASE/'product-review-v1.json'
            if audit.is_file():
                checks=json.loads(audit.read_text(encoding='utf8'))
                for row in rows:
                    check=checks.get(row['id'])
                    if check and not row.get('reviewed') and row.get('categorySource') in ('双模型推测','证据不足'):
                        if check['product']!='待确认' or check['prediction']==row.get('category'):
                            apply_product(row,check['product'],check['origin'])
        return {row['id']:row for row in rows},features

def file_revision(path):
    """A replacement can retain both its length and its previous modification time."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


class DirectoryWatch:
    """One-shot subtree change notification. No callback, debounce or polling delay."""

    def __init__(self, folder):
        self.folder = folder
        self.handle = None
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes

            api = ctypes.WinDLL('kernel32', use_last_error=True)
            watch = api.FindFirstChangeNotificationW
            watch.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
            watch.restype = wintypes.HANDLE
            self.wait = api.WaitForSingleObject
            self.wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            self.wait.restype = wintypes.DWORD
            self.release = api.FindCloseChangeNotification
            self.release.argtypes = [wintypes.HANDLE]
            self.release.restype = wintypes.BOOL
            # File/directory names, attributes, size, last write and creation time.
            handle = watch(str(folder), True, 0x5F)
            if handle in (None, wintypes.HANDLE(-1).value):
                raise ctypes.WinError(ctypes.get_last_error())
            self.handle = handle

    def unchanged(self):
        # Only WAIT_TIMEOUT means the handle is valid and no change was signalled.
        return self.handle is not None and self.wait(self.handle, 0) == 258

    def close(self):
        if self.handle is not None:
            self.release(self.handle)
            self.handle = None


def invalidate_index():
    # An in-place rewrite may restore the old mtime, size and Windows file id.
    # Do not rebuild a changed gallery from an older decoded NPZ.
    _load.cache_clear()
    product_evidence.load.cache_clear()


def indexed():
    path=BASE/'index'/'catalog.npz'
    if not path.exists():
        return {},None
    reviews=BASE/'category-review-1217.json'
    audit=BASE/'product-review-v1.json'
    return _load(path, tuple(file_revision(p) for p in
                             (path, reviews, BASE/product_evidence.VERSION, audit)))

def _linked_path(info):
    root=media_path(POOL).resolve()
    try:
        relative=Path(info['relative'])
        if relative.anchor or '..' in relative.parts:
            raise ValueError('素材路径无效，请重新扫描目录')
        if media_path(root/relative) != root/relative:
            root=media_path(root,extended=True)
        path=(root/relative).resolve(strict=True)
        stat=path.stat()
        if (not path.is_relative_to(root) or path.suffix.lower() not in VIDEOS
                or stat.st_size!=info['bytes'] or stat.st_mtime_ns!=info['modified']):
            raise ValueError('素材已变动，请重新扫描目录')
        return path
    except (OSError,RuntimeError) as exc:
        raise ValueError('素材已移动或不可读') from exc

# Each cue is reviewed independently. No SKU or licence is inferred from it.
EGGS='d707fab53a01afc6126fa083b4013ae2d74321d74e3c6fb9ee931289dff84934'
SHARED={
    EGGS:[('打蛋',8.29,9.37),('打蛋',9.59,10.69),('炒蛋',11.94,12.99)],
    '147739a16f0e6e7a8c1441acd0ac71ffda94b06b183950091156f044d9249f29':
        [('打蛋',4.25,5.54),('打蛋',5.85,6.92),('打蛋',9.08,10.47)],
    '59c7b3a58e7565e5906b42c1db21ec46b355825f065052dbf4015df2f5cea105':
        [('煎蛋',.15,2.85),('煎蛋',3.42,5.42)],
}
CUE=re.compile(r'通用[:：]([\w]{1,14})@(\d{1,3}(?:\.\d{1,3})?)[-–](\d{1,3}(?:\.\d{1,3})?)')


def common_ranges(item,validate=False):
    tags=item.get('tags','')
    ranges=[]
    for token in re.split(r'[\s,，、;；]+',tags):
        if not token.startswith(('通用:','通用：')):
            continue
        match=CUE.fullmatch(token)
        if not match or not item.get('video'):
            if validate:
                raise ValueError('请给视频填写通用片段，例如 通用:打蛋@2-4.5')
            continue
        action,a,b=match.groups()
        a,b=float(a),float(b)
        if round(b-a,3)<.8 or b>min(600,item.get('seconds') or 600):
            if validate:
                raise ValueError('通用片段至少 0.8 秒，结束时间不能超过原片')
            continue
        ranges.append((action,a,b))
    return ranges or SHARED.get(item.get('id'),[])


def product_tags(item):
    """Search terms only. Never copy inferred labels into identity or rights fields."""
    if not item.get('video'):
        return []
    if item.get('canonical_product') and item.get('products'):
        return list(dict.fromkeys(p for p in [item['canonical_product'],*item['products']] if p!='待确认'))
    subtitle=item.get('subtitleProduct',{})
    if (item.get('category')=='免煮冲泡小米粥' and subtitle.get('state')=='retained'
            and subtitle.get('heard') and subtitle.get('frames',0)>=1
            and subtitle.get('name') in ('免炖小米粥','免炖煮小米粥')
            and not item.get('productOverride') and item.get('categorySource')=='Astra 多帧核验'):
        return list(dict.fromkeys([item['category'],subtitle['name'],'小米粥',*(item.get('products') or [])]))
    if subtitle.get('state') in ('supported','applied'):
        # Keep the actually observed spellings, without expanding to unrelated flavours or ingredients.
        variants=[p['name'] for p in subtitle.get('points',[]) if subtitle['category']=='小米粥'
                  and p['name'] in ('免炖煮小米粥','免炖小米粥')]
        return list(dict.fromkeys([subtitle['name'],subtitle['category'],*variants,*(item.get('products') or [])]))
    if item.get('products'):
        return [p for p in item['products'] if p!='待确认']
    label=item.get('category')
    words=[]
    if label and label not in ('待确认','其他','包装','原料','商品标识','户外','人物','主菜','炖煮'):
        words.append(label)
    if item.get('productOverride') or item.get('categorySource') in ('用户纠正','抽帧复核','抽帧存疑'):
        return words
    # Retain descriptive names for products beyond the visual classifier's vocabulary.
    stem=Path(item.get('name','')).stem
    for name in re.split(r'[\s_,，、()（）-]+',stem):
        if (re.fullmatch(r'[\u4e00-\u9fff]{2,18}',name)
                and not re.search('视频|素材|实拍|拍摄|剪辑|授权|同款|通用|片段|副本|镜头|展示|特写|开箱|试吃|生产|下载|测试|样例|成片|未命名|原片|随机文件|文件名|录制|未分类|版本|演示',name)):
            words.append(name)
    return list(dict.fromkeys(words))[:4]


def public(info,*,used=()):
    data={k:v for k,v in info.items() if k not in ('relative','modified','offset','shotEdits','checkedSegments','_astraShots','_beforeBinding')}
    if info.get('video'):
        import scene_tags
        data['productTags']=product_tags(info)
        data['usage']=usage(info)
        data['segments']=scene_tags.segments(info)
        data['multiFrame']=any(s.get('multi') for s in data['segments'])
        data['detailedTimeline']=any(s.get('detailed') for s in data['segments'])
        data['fixedTimeline']=bool(info.get('checkedSegments') or info.get('shotEdits'))
        if not info.get('archived') and data['usage']:
            import clip_evidence
            clues=clip_evidence.cached(info['id'])
            if clues:
                data['editorial']=clip_evidence.summary(clues)
            import smart_pick
            data['suitability']=smart_pick.library_card(info,clues,used)
    ranges=common_ranges(info)
    if ranges and not re.search('不通用|不补镜|禁用|未授权|授权到期|禁止使用|不可用',info.get('tags','')):
        data['commonRanges']=[dict(action=name,start=a,end=b) for name,a,b in ranges]
    return data

def describe_video(info,records):
    import scene_tags
    row=astra_review.decorate(scene_tags.enrich(dict(info)),records)
    clues=None
    if (row.get('video') and row.get('indexState')=='ready' and not row.get('archived')
            and not intent.DENIED.search(row.get('tags','')) and (not row.get('linked') or licensed(row))):
        import clip_evidence
        clues=clip_evidence.cached(row['id'])
    return product_labels.fuse(row,clues)


def entry(key,archived=False,*,bindings=None, catalog_index=None):
    metadata = directory(key)/'info.json'
    index=(indexed()[0] if catalog_index is None else catalog_index).get(key)
    if metadata.is_file():
        info=json.loads(metadata.read_text('utf8'))
        if index and info.get('linked'):
            info=dict(index,**{name:info[name] for name in ('revision','tags','archived','shotEdits','productOverride') if name in info})
        elif index:
            info.update({k:index[k] for k in ('group','category','actions','points','visual','seconds','reviewed','categorySource') if k in index})
        elif not info.get('linked'):
            info.update(autoindex.status(metadata.parent))
    elif index:
        info=dict(index)
    else:
        raise ValueError('素材不存在')
    if index:
        info['indexState']='ready'
    if info.get('tags'):
        autoindex.enrich(info)
    if info.get('productOverride'):
        apply_product(info,info['productOverride'],'人工修正')
    if info['archived'] and not archived:
        raise ValueError('素材已移出，请重新选取')
    import material_match
    item=describe_video(info,astra_review.snapshot(BASE,astra_review.stamp(BASE)))
    if bindings is None:
        bindings=material_match.manual_bindings(key)
    return material_match.label_for_binding(item,bindings.get(key))


def source(key):
    data=entry(key)
    if data.get('linked'):
        return _linked_path(data)
    return directory(key)/('media'+data['extension'])

def thumbnail(key):
    info=entry(key)
    if info.get('linked'):
        _linked_path(info)
        return BASE/'index'/key/(str(info.get('cover',0))+'.jpg')
    return directory(key)/(str(info.get('cover',0))+'.jpg')

def product_group(item):
    keys=re.findall(r'(?:^|[\s,，;；])同款[:：]([^\s,，;；]+)',item.get('tags',''))
    if keys:
        return keys[0] if len(keys)==1 else ''
    return item.get('confirmedItemId','')


_edit_scope = ContextVar('edit_scope', default=None)


@contextmanager
def delivery_scope():
    state = {}
    token = _edit_scope.set(state)
    try:
        yield state
    finally:
        _edit_scope.reset(token)


def delivery_evidence(key):
    return (_edit_scope.get() or {}).get(key)


def editing_group(item, goal=''):
    """Resolve a fresh local confirmation for rendering, source checks and handoff."""
    import material_match
    linked, held = material_match.edit_links([item])
    key = item.get('id')
    if key in held:
        return ''
    evidence = delivery_evidence(key)
    if evidence and not product_group(item) and not linked.get(key):
        return evidence['item']
    if intent.item_target(goal):
        return linked.get(key, '')
    return product_group(item) or linked.get(key, '')


def _roster(path):
    # Read fresh for every check, including rewrites that preserved the timestamp.
    ids = from_json(path.read_bytes(), cache_strings=False)['ids']
    if not isinstance(ids, list):
        raise TypeError('授权清单格式异常')
    return ids


def _import_policy(path):
    return json.loads(path.read_text(encoding='utf8')).get('importedVideos') is True


def imports_authorized():
    path = BASE / 'import-authorization.json'
    try:
        return _import_policy(path)
    except (OSError, ValueError, AttributeError):
        return False


def usage(item):
    tags=item.get('tags','')
    if item.get('archived') or intent.DENIED.search(tags):
        return ''
    if '已授权' in re.split(r'[\s,，、;；]+',tags):
        return '单独登记'
    path=BASE/'operations-20261217.json'
    try:
        if item.get('id') in _roster(path):
            return '运营授权'
    except (OSError,ValueError,TypeError,KeyError):
        pass
    if (item.get('video') is True and re.fullmatch('[a-f0-9]{64}', item.get('id') or '')
            and imports_authorized()):
        return '导入授权'
    return ''


def licensed(item):
    return bool(usage(item))


def companions(paths,limit,*,strict=False):
    """Require an exact active library match for every still and one explicit product group."""
    if not paths or len(paths)>=24 or (not strict and any(p.suffix.lower() in VIDEOS for p in paths)):
        return []
    with LOCK:
        active={item['id']:item for item in catalog() if not item['archived']}
        supplied=set()
        required=set()
        total=0
        for path in paths:
            with path.open('rb') as stream:
                key=hashlib.file_digest(stream,'sha256').hexdigest()
            supplied.add(key)
            # A directly supplied legacy still may identify a group but is never selected.
            try:
                required.add(product_group(active.get(key) or entry(key)))
            except ValueError:
                return []
            total+=path.stat().st_size
        if len(required)!=1 or '' in required:
            return []
        result=[]
        for item in active.values():
            if (item['video'] and item['id'] not in supplied and (not strict or licensed(item))
                    and '不补镜' not in item['tags'] and product_group(item) in required and total+item['bytes']<=limit
                    and source(item['id']).is_file()):
                result.append(item)
                total+=item['bytes']
            if len(result)>=min(4,24-len(paths)):
                break
        return result


def catalog(*, include_stills=False):
    records=astra_review.snapshot(BASE,astra_review.stamp(BASE))
    import material_match
    bindings=material_match.manual_bindings()
    index = indexed()[0]
    items={key:material_match.label_for_binding(describe_video(dict(item,indexState='ready'),records),
                                               bindings.get(key))
           for key,item in index.items()}
    items.update({p.parent.name:entry(p.parent.name,True,bindings=bindings,catalog_index=index)
                  for p in BASE.glob('*/info.json')
                  if re.fullmatch('[a-f0-9]{64}',p.parent.name)})
    return sorted((item for item in items.values() if include_stills or item.get('video')),
                  key=lambda item:item['name'].casefold())


def update(key,change):
    with LOCK:
        data = entry(key,True)
        if change.revision!=data['revision']:
            raise ValueError('素材已在其他页面更新，请重新打开素材库')
        if change.product:
            apply_product(dict(data),change.product,'人工修正')
        if change.shot:
            import scene_tags
            edit=change.shot
            rows=scene_tags.segments(data)
            if (data['archived'] or change.archived or edit.index>=len(rows) or
                    (edit.start,edit.end)!=(rows[edit.index].get('start'),rows[edit.index].get('end'))):
                raise ValueError('片段已变化，请刷新后重新定位。')
            def labels(text):
                words=list(dict.fromkeys(re.findall(r'[^，,、；;\s]+',text)))
                if len(words)>8 or any(not re.fullmatch(r'[\w-]{1,14}',w) for w in words):
                    raise ValueError('每栏最多 8 个标签，每个限 14 字，使用空格分隔。')
                return words
            revised=dict(data.get('shotEdits',{}))
            if edit.restore:
                revised.pop(str(edit.index),None)
            else:
                revised[str(edit.index)]=dict(objects=labels(edit.objects),actions=labels(edit.actions))
            data['shotEdits']=revised
        data.update(tags=change.tags,archived=change.archived,revision=data['revision']+1)
        if not change.archived:
            if data['video'] and not data.get('seconds') and re.search('通用[:：]',change.tags):
                from engine import inspect
                path=_linked_path(data) if data.get('linked') else directory(key)/('media'+data['extension'])
                data['seconds']=inspect(path)[1]
            common_ranges(data,validate=True)
        directory(key).mkdir(exist_ok=True)
        tmp = directory(key)/'info.tmp'
        path=directory(key)/'info.json'
        stored=json.loads(path.read_text('utf8')) if path.exists() else dict(indexed()[0][key])
        stored.update(tags=data['tags'],archived=data['archived'],revision=data['revision'])
        if change.product is not None:
            stored['productOverride']=change.product
        if change.shot:
            stored['shotEdits']=data['shotEdits']
        tmp.write_text(json.dumps(stored,ensure_ascii=False),encoding='utf8')
        tmp.replace(path)
        return entry(key,True)


def add(path,name):
    return import_file(path,name)[0]


def media_suffix(filename):
    """Path.suffix treats a video named exactly '.mp4' as an extensionless dotfile."""
    path = Path(filename)
    name = path.name.lower()
    return name if name in VIDEOS else path.suffix.lower()


def import_file(path,name):
    from video_index import sample_video
    extension = media_suffix(path)
    if extension not in VIDEOS:
        raise ValueError('素材库仅支持视频')
    with path.open('rb') as stream:
        key = hashlib.file_digest(stream,'sha256').hexdigest()
    dest = directory(key)
    if dest.is_dir() or key in indexed()[0]:
        item = entry(key,True)
        if item['archived']:
            raise ValueError('相同文件已移出，可在“已移出”中恢复')
        return item,False
    with tempfile.TemporaryDirectory(dir=BASE,prefix='.import-') as temp:
        stage = Path(temp)/'stage'
        stage.mkdir()
        meta,pixels=sample_video(path)
        import intake_quality
        meta['importQuality']=intake_quality.measure(pixels)
        for i,frame in enumerate(pixels):
            Image.fromarray(frame).save(stage/f'{i}.jpg',quality=90)
        shutil.copyfile(path,stage/('media'+extension))
        data = {'id':key,'name':Path(name).name[:240],'extension':extension,
                'video':True,'bytes':path.stat().st_size,'tags':'',
                'revision':1,'archived':False,'samples':len(pixels),'addedAt':int(time.time()*1000),**meta}
        (stage/'info.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
        with LOCK:
            if dest.exists():
                return entry(key),False
            stage.rename(dest)
        return entry(key),True


def product_text(goal):
    title=re.search(r'(?:商品名称|商品标题|商品名|产品名称|产品名|品名|商品|产品)\s*[:：=]\s*([^，,；;\n。|]+)',goal)
    return title.group(1).strip() if title else goal


def target_category(goal):
    import subtitle_product
    goal=product_text(goal)
    exact=subtitle_product.focus(goal)
    if exact:
        return subtitle_product.category(exact)
    goal='，'.join(part for negative,part in intent.clauses(goal) if not negative and part) if '金桔' not in goal and '金橘' not in goal else goal
    from video_index import ALIASES
    if re.search('金[桔橘]',goal):
        if re.search('新鲜|鲜果|鲜金|水果|树上|采摘|果园|盆栽|柠檬|果汁|饮料|果酱|不要甘草|不是甘草|不含甘草|蜂蜜|茶饮|糖浆',goal):
            return ''
        return '甘草金桔'
    targets=[name for name,pattern in ALIASES.items() if re.search(pattern,goal)]
    if len(targets)==1:
        return targets[0]
    if len(targets)>1:
        # A preparation or ingredient can be mentioned alongside the primary product.
        return next((name for name in reversed(targets) if goal.endswith(name)),'')
    if not targets:
        from categories import PARENT
        focus=re.split(r'[，,；;\n。]',goal)[0]
        simple=re.sub(r'^(?:我要|帮我|推荐|介绍|一条|给大家|给|拍|剪|做)+','',focus).strip()
        simple=re.sub(r'(?:的)?(?:短视频|视频|混剪|宣传片)$','',simple).strip()
        if simple in PARENT and simple not in ('包装','原料','商品标识','户外','人物','主菜','炖煮'):
            return simple
    return ''


def kumquat_matches(item,goal):
    # Similar orange fruit (e.g. loquat) often ranks first on visual similarity alone.
    label=(item.get('name','')+' '+item.get('tags','')).replace('金橘','金桔')
    cured=item.get('category')=='甘草金桔' or '甘草金桔' in label
    if not target_category(goal):
        if cured or '金桔' not in label:
            return False
        if re.search('新鲜|鲜果|鲜金|水果|树上|采摘|果园',goal):
            return bool(re.search('新鲜|鲜果|鲜金|水果|树上|采摘|果园',label))
        return any(token in label and token in goal for token in
                   ('果汁','饮料','柠檬','果酱','蜂蜜','茶饮','糖浆','盆栽'))
    return cured or ('甘草' not in goal and '金桔' in label)


def preview_candidates(scores,goal,category='',*,limit=4):
    # Require evidence beyond a nearest visual neighbour. Never write back inferred rights.
    category=category or target_category(goal)
    focus=re.sub(r'\d+\s*秒|\d+\s*[:：]\s*\d+|我要|帮我|给大家|给|推荐|介绍|一条|竖屏|横屏|视频|生成|商品|剪辑','',product_text(goal)).strip()
    candidates=[]
    for score,item in scores:
        tags=item.get('tags','')
        if (not item.get('video') or item.get('archived') or
                re.search('不补镜|禁用|未授权|禁止使用|授权到期|不可用',tags) or tags.count('同款:')+tags.count('同款：')>1):
            continue
        name=item.get('name','')+' '+tags
        explicit=bool(category and category in name)
        matches=category and (category in product_tags(item) or explicit)
        if not matches and not (len(focus)>=2 and focus.replace('金橘','金桔').casefold()
                                in name.replace('金橘','金桔').casefold()):
            continue
        if item.get('reviewed') and category and category not in product_tags(item):
            continue
        label=category if matches else focus
        candidates.append((score,dict(item,previewOnly=True,previewCategory=label)))
    if not candidates:
        if not scores or category:
            raise ValueError(f'「{(category or focus or goal)[:48]}」没有符合使用条件的候选视频，请检查素材范围和使用限制。')
        raise ValueError(f'当前可试剪范围内没有匹配「{(focus or goal)[:48]}」的商品标签或文件名。可在素材库核对画面并修正标签后重试。')
    def evidence(item):
        if category and category in (item.get('name','')+' '+item.get('tags','')):
            return 2
        if item.get('categorySource') in ('用户纠正','人工修正'):
            return 2
        return int(bool(item.get('reviewed') or item.get('categorySource') in ('多帧画面识别','双模型推测','Astra 多帧核验','字幕识别')))
    candidates.sort(key=lambda pair:-evidence(pair[1]))
    best,first=candidates[0]
    return [(score,item) for score,item in candidates
            if product_group(item)==product_group(first) and item['previewCategory']==first['previewCategory']
            and (evidence(item)>0 if evidence(first) else score>=best-4.2)][:limit]


def video_pool():
    from engine import np
    rows,features=indexed()
    extra=[]
    merged=dict(rows)
    for path in BASE.glob('*/'+autoindex.VERSION):
        key=path.parent.name
        if key in rows or not re.fullmatch('[a-f0-9]{64}',key):
            continue
        meta,vectors=autoindex.cached(path.parent)
        if not meta.get('seconds'):
            continue
        info=entry(key,True)
        if info['archived'] or not info['video']:
            continue
        if vectors is not None:
            merged[key]=dict(info,offset=len(merged))
            extra.append(vectors)
    if not extra:
        return rows,features
    uploads=np.stack(extra)
    return merged,np.concatenate((features,uploads)) if features is not None else uploads


def vectors_for(key,index,features):
    if key in index:
        return features[index[key]['offset']]
    return autoindex.cached(directory(key))[1]


def related_media(key):
    from engine import np
    item=entry(key)
    index,features=indexed()
    current=vectors_for(key,index,features)
    if not item.get('video') or current is None or item.get('category') in (None,'待确认','其他'):
        return []
    group=product_group(item)
    matches=[]
    for candidate in catalog():
        other=candidate['id']
        if (key==other or candidate['archived'] or candidate.get('category')!=item['category']
                or re.search('不补镜|禁用|未授权|禁止使用|不可用|授权到期',candidate.get('tags',''))
                or (group and product_group(candidate) not in ('',group))):
            continue
        vectors=vectors_for(other,index,features)
        if vectors is None:
            continue
        scores=current@vectors.T
        score=float(.5*scores.max()+.25*scores.max(axis=1).mean()+.25*scores.max(axis=0).mean())
        if np.isfinite(score) and score>=.65:
            matches.append((score,candidate))
    result=[]
    for _,row in sorted(matches,key=lambda pair:-pair[0]):
        try:
            if source(row['id']).is_file():
                result.append(public(row))
        except (ValueError,OSError):
            continue
        if len(result)==6:
            break
    return result


def rank(spec):
    from matching import Candidate, np, similarities
    items = [item for item in catalog() if item.get('video') and not item['archived'] and
             spec.group.casefold() in ' '.join([item['tags'],item['name'],item.get('visual',''),*product_tags(item)]).casefold()]
    if not items:
        raise ValueError('没有符合范围的素材，请先入库或调整商品筛选词')
    scores = []
    from video_index import match
    indexed_items,features=indexed()
    encoded=[]
    pending=[]
    for item in items:
        key=item['id']
        vectors=vectors_for(key,indexed_items,features)
        if vectors is not None:
            encoded.append((item,vectors))
        elif not spec.indexed_only and not item.get('linked') and item.get('indexState')!='failed':
            pending.append(item)
    if encoded:
        ranks=match(product_text(spec.goal),np.stack([v for _,v in encoded]))
        scores.extend((float(score),item) for score,(item,_) in zip(ranks,encoded))
    items=pending
    for start in range(0,len(items),12):
        batch = items[start:start+12]
        frames = []
        for idx,item in enumerate(batch):
            for number in range(item['samples']):
                with Image.open(directory(item['id'])/f'{number}.jpg') as im:
                    frames.append(Candidate(idx,number,None,0,np.array(im)))
        visual = similarities([spec.goal],frames)[0]
        for idx,item in enumerate(batch):
            best = max(float(visual[i]) for i,f in enumerate(frames) if f.index==idx)
            scores.append((best,item))
    from video_index import ALIASES
    if not scores:
        raise ValueError('当前范围没有可用的画面索引，请查看素材库的处理进度。')
    explicit={key for key,pattern in ALIASES.items() if re.search(pattern,spec.goal)}
    explicit.add(target_category(spec.goal))
    explicit.discard('')
    target=None
    if spec.strict_sources and spec.fit=='cover' and not re.search('完整画面|保留全图|不裁切',spec.goal):
        from engine import SIZES
        ratios=re.findall(r'竖屏|横屏|方形|9[:：]16|16[:：]9|1[:：]1|3[:：]4',spec.goal)
        ratio=ratios[-1].replace('：',':') if ratios else spec.ratio
        target=SIZES[{'竖屏':'9:16','横屏':'16:9','方形':'1:1'}.get(ratio,ratio)]
    def weighted(pair):
        score,item=pair
        tags=re.split(r'[\s,，、;；]+',item['tags'])
        hits=sum(1 for tag in set(tags) if tag and tag.casefold() in spec.goal.casefold())
        bonus=3 if item.get('categorySource') and item.get('category') in explicit else 0
        if item.get('reviewed') and item.get('category') in explicit:
            if item['category']!='面条' or (re.search('汤面|细面',spec.goal)
                    and not re.search('绿|蔬菜面|宽面|不要鸡蛋|素面|不加蛋|拌面|炒面',spec.goal)):
                bonus=6
        subtitle=item.get('subtitleProduct',{})
        if subtitle.get('state') in ('supported','applied') and subtitle['category'] in explicit:
            bonus=max(bonus,5)
        if target and item.get('video') and item.get('width') and item.get('height'):
            from engine import framing_cost
            bonus-=framing_cost(item['width'],item['height'],target)
        return score+min(2,hits)*5+int(item['video'])*1.3+bonus
    return sorted([(weighted(pair),pair[1]) for pair in scores],key=lambda p:p[0],reverse=True)

def named_product(scores,goal):
    # Match specific names such as 芒果干 in a longer listing title, even outside ALIASES.
    from categories import PARENT
    title=product_text(goal)
    if re.search('金[桔橘]|不要|排除|不是|不含|不用|不选',title):
        return ''
    terms={term for _,item in scores for term in product_tags(item)
           if term not in PARENT and term in title}
    terms={term for term in terms if not any(term!=other and term in other for other in terms)}
    return next(iter(terms)) if len(terms)==1 else ''


def select(spec,workflow_id=None,*,used=None,folder=None):
    scores=rank(spec)
    scoped=scores
    category=target_category(spec.goal)
    # Resolve a specific indexed product in the title before its ingredient alias.
    title=product_text(spec.goal)
    first=next((part.strip() for negative,part in intent.clauses(title) if not negative and part.strip()),'')
    specific=named_product(scores,first) if first else ''
    if specific and (not category or category in specific or first==specific):
        category=specific
    elif not category:
        category=named_product(scores,spec.goal)
    if category and category!='甘草金桔':
        matched=[(score,item) for score,item in scores if item.get('video') and (
            category in product_tags(item) or (not item.get('reviewed') and
            (category in item['name'] or category in item.get('tags',''))))]
        if matched or spec.strict_sources:
            scores=matched
        else:
            scores=[(score,item) for score,item in scores if not (item.get('reviewed') and item.get('category'))]
        if not scores:
            raise ValueError(f'已识别商品「{category}」，当前范围没有匹配商品标签或名称的视频。')
    if intent.restrictions(spec.goal):
        import scene_tags
        scores=[pair for pair in scores if not scene_tags.conflict(pair[1],spec.goal)]
        if not scores:
            raise ValueError('排除指定内容后没有合适的镜头，请补充素材或核对片段标签。')
    import material_match
    linked, held = material_match.edit_links([item for _, item in scoped])
    target = intent.sku(spec.goal)
    item_target = intent.item_target(spec.goal)
    if linked or held or item_target:
        eligible = []
        for score, item in scores:
            key = item['id']
            if key in held:
                continue
            code = linked.get(key)
            if item_target and code != item_target:
                continue
            if code and (category or target):
                item = dict(item, confirmedItemId=code)
            eligible.append((score, item))
        scores = eligible
        if not scores:
            if item_target:
                raise ValueError('此商品 ID 没有符合条件的已确认本店素材，请先核对绑定及授权。')
            raise ValueError('符合条件的素材均已暂缓、解除或需重审，请在素材商品复核中核对。')
    ranked=scores
    excluded=[]
    if spec.strict_sources or intent.strict(spec.goal):
        strict=intent.strict(spec.goal)
        if re.search('金[桔橘]',product_text(spec.goal)):
            scores=[pair for pair in scores if kumquat_matches(pair[1],product_text(spec.goal))]
            ranked=scores
            if not scores:
                raise ValueError('未找到对应的金桔品类，鲜果和果干不混用。请手选素材或导入对应实拍。')
        usable=[(score,item) for score,item in scores if (item_target or not target or intent.same(product_group(item),target)) and licensed(item) and not item.get('archived') and
                product_group(item) and not re.search('不补镜|禁止使用|不可用|未授权|禁用|授权到期',item.get('tags',''))]
        confirmed = [pair for pair in usable if pair[1].get('confirmedItemId')]
        if confirmed:
            usable = confirmed
        if usable and (confirmed or target or usable[0][0]>=scores[0][0]-4.2):
            group=product_group(usable[0][1])
            selected_code = usable[0][1].get('confirmedItemId')
            scores=[pair for pair in usable if product_group(pair[1])==group
                    and pair[1].get('confirmedItemId') == selected_code]
            if spec.strict_sources:
                import smart_pick
                scores,excluded=smart_pick.prioritize(scores,spec,category,used or {})
            scores.sort(key=lambda pair:not pair[1]['video'])
        elif spec.preview_fallback and not strict:
            eligible=[(score,item) for score,item in scores if not intent.DENIED.search(item.get('tags',''))
                      and (not intent.LICENSE.search(spec.goal) or licensed(item))]
            if spec.strict_sources:
                import smart_pick
                eligible,excluded=smart_pick.prioritize(eligible,spec,category,used or {})
            # Evaluate eligible clips before the normal four-source preview limit.
            extended=folder is not None and spec.strict_sources and spec.fit=='cover'
            scores=preview_candidates(eligible,spec.goal,category,limit=None if extended else 4)
            # Registered usage rights do not confer SKU identity.
            for _,item in scores:
                if licensed(item):
                    item.pop('previewOnly',None)
                    item['usage']=usage(item)
        else:
            raise ValueError('没有匹配的已授权同款组。请核对货号或在素材库填写「同款:货号」。')
    elif category:
        confirmed = [pair for pair in scores if pair[1].get('confirmedItemId')]
        if confirmed:
            group = product_group(confirmed[0][1])
            scores = [pair for pair in confirmed if product_group(pair[1]) == group
                      and pair[1]['confirmedItemId'] == confirmed[0][1]['confirmedItemId']]
    if folder is not None and spec.strict_sources and spec.preview_fallback:
        import admission
        pool = scores if any(item.get('confirmedItemId') for _, item in scores) else [
            pair for pair in scoped if pair[1]['id'] not in held and pair[1]['id'] not in linked]
        scores,rejections=admission.supplement(pool,scores,spec,category,used or {},folder)
        excluded.extend(rejections)
        original={item['id'] for _,item in ranked}
        ranked=[*ranked,*(pair for pair in scores if pair[1]['id'] not in original)]
    picked = []
    total = 0
    single=bool(re.search('汤面|腊肠|腊肉',spec.goal) and not re.search('多款|对比|多种|混剪',spec.goal))
    for score,item in scores:
        if not spec.strict_sources and picked and score<scores[0][0]-4.2:
            break
        if item.get('linked'):
            try:
                _linked_path(item)
            except ValueError:
                continue
        if total+item['bytes']<=1024**3:
            total += item['bytes']
            picked.append(item)
        if len(picked)>=spec.limit or (not spec.strict_sources and single and picked and picked[0].get('reviewed')):
            break
    if not picked:
        raise ValueError('未找到可读取的匹配视频，请核对素材目录')
    if workflow_id:
        import flowtrace
        flowtrace.selection(workflow_id,ranked,picked,spec.group,category,excluded)
    return picked
