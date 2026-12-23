"""Incremental local index. Uploads and manual fields survive analysis failures."""
import json
import logging
import os
import re
import tempfile
import subprocess
import index_runner
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile

from PIL import Image
from engine import np

VERSION='analysis-v2.npz'
FAILURE='analysis-error.json'
LOCK=threading.Lock()
ACTIVE={}


@lru_cache(maxsize=2048)
def _read(path,stamp):
    with np.load(path,allow_pickle=False) as data:
        features=data['features']
        meta=json.loads(str(data['metadata']))
    if features.shape!=(4,512) or not np.isfinite(features).all() or not isinstance(meta,dict):
        raise ValueError('索引不完整')
    return meta,features


def cached(folder):
    path=folder/VERSION
    try:
        return _read(path,path.stat().st_mtime_ns)
    except (OSError,ValueError,KeyError,EOFError,BadZipFile):
        return {},None


def status(folder):
    meta,features=cached(folder)
    with LOCK:
        state=ACTIVE.get(folder)
    if state:
        return dict(meta,indexState=state)
    if (folder/'.index-incomplete').exists():
        return {'indexState':'queued'}
    if (folder/FAILURE).exists():
        return dict(indexState='failed',indexError='原件已保存，自动识别失败，请检查本机模型和磁盘后重试。')
    if features is not None:
        return dict(meta,indexState='ready')
    return {'indexState':'queued'}


def category_hint(text):
    from categories import PARENT
    from video_index import ALIASES
    if re.search('甘草金[桔橘]|金[桔橘]干',text):
        return '甘草金桔'
    hints=[key for key,pattern in ALIASES.items() if re.search(pattern,text)]
    if len(hints)==1:
        return hints[0]
    matches=[word for word in PARENT if word in text]
    return matches[0] if len(matches)==1 else ''


def apply_label(item,label,source):
    from categories import PARENT
    item.pop('productHint',None)
    group=PARENT.get(label,'其他素材')
    item.update(category=label,group=group,categorySource=source,
                visual=' · '.join([label,*item.get('actions',[])[:3]]))


def enrich(item):
    # User labels can inform a category, never the reverse. Keep identity fields separate.
    if item.get('reviewed'):
        return
    tags=re.sub(r'同款[:：]\S+|通用[:：]\S+','',item.get('tags',''))
    hint=category_hint(tags)
    if hint:
        apply_label(item,hint,'已有标签')


def repeated_label(captions):
    from collections import Counter
    votes=Counter()
    for line in set(captions):
        if not line or re.search('不要|不是|不含|代替|替代|相比|比起|不用',line):
            continue
        category=category_hint(line)
        if category:
            votes[category]+=1
    supported=[label for label,n in votes.items() if n>=2]
    return supported[0] if len(supported)==1 else ''


def analyze(folder,info):
    import categories
    import library
    import matching
    import video_index
    path=folder/('media'+info['extension'])
    if not path.is_file() or path.stat().st_size!=info['bytes']:
        raise ValueError('找不到原始素材')
    meta={}
    words=[]
    if info['video'] and not info.get('times'):
        meta,pixels=video_index.sample_video(path)
    else:
        pixels=[]
        for i in range(info['samples']):
            with Image.open(folder/f'{i}.jpg') as thumb:
                pixels.append(np.asarray(thumb.convert('RGB')))
        meta.update({k:info[k] for k in ('width','height','seconds','fps','times') if k in info})
    if not info['video']:
        import campaign
        with Image.open(path) as photo:
            meta.update(width=photo.width,height=photo.height)
        _,words=campaign.recognize(path)
    frames=[matching.Candidate(0,i,None,0,p) for i,p in enumerate(pixels)]
    _,vectors,_=matching.similarities(['商品'],frames,features=True)
    features=vectors[np.arange(4)%len(vectors)].astype(np.float32)
    if features.shape!=(4,512) or not np.isfinite(features).all():
        raise ValueError('无有效画面特征')
    reference=library.indexed()[1]
    reference=reference[:512] if reference is not None else []
    meta.update(samples=len(pixels),times=meta.get('times',[]))
    categories.classify([meta],features[None],reference=reference)
    label=category_hint(' '.join(words))
    # Videos share one timed OCR pass with the editor. Derive the public label
    # in library.describe_video, after human overrides and multi-frame review.
    name=category_hint(Path(info['name']).stem)
    if label:
        apply_label(meta,label,'画面文字')
    elif name and meta['category']!=name:
        apply_label(meta,name,'文件名线索')
    else:
        meta.setdefault('categorySource','画面识别')
        if info['video']:
            import product_evidence
            try:
                product_evidence.uploaded(library.BASE,meta,pixels,features)
            except (OSError,ValueError,RuntimeError,KeyError,ImportError) as exc:
                logging.warning('上传商品复核失败 (%s)',type(exc).__name__)
                meta['categorySource']='仅单模型推测'
    if not info['video']:
        meta['cover']=0
    elif info.get('times') is None:
        # Older local uploads may have thumbnails at other timestamps.
        meta['cover']=0
    return meta,features


def build(folder):
    with LOCK:
        ACTIVE[folder]='processing'
    try:
        info=json.loads((folder/'info.json').read_text('utf8'))
        if not info.get('video') or info.get('archived') or info.get('linked'):
            return
        try:
            meta,features=analyze(folder,info)
        except (OSError,RuntimeError):
            # Retry a temporary local file or inference problem once, before publishing.
            time.sleep(.5)
            meta,features=analyze(folder,info)
        with tempfile.TemporaryDirectory(dir=folder,prefix='.index-') as temp:
            staged=Path(temp)/VERSION
            np.savez(staged,metadata=json.dumps(meta,ensure_ascii=False),features=features)
            os.replace(staged,folder/VERSION)
        (folder/FAILURE).unlink(missing_ok=True)
        try:
            import clip_evidence
            clip_evidence.collect(folder/('media'+info['extension']),folder.name,
                                  meta.get('seconds') or info.get('seconds') or 1)
        except (OSError,ValueError,RuntimeError) as exc:
            logging.warning('原片信息待补分析 %s (%s)',folder.name[:8],type(exc).__name__)
        try:
            import shot_index
            try:
                shot_index.build(folder.name,deep=True)
            except Exception as exc:
                logging.warning('多帧识别未完成 %s (%s)，尝试基础分析',folder.name[:8],type(exc).__name__)
                shot_index.build(folder.name)
        except Exception as exc:
            logging.warning('片段索引待重建 %s (%s)',folder.name[:8],type(exc).__name__)
    except Exception as exc:
        logging.warning('Indexing failed for %s (%s)',folder.name[:8],type(exc).__name__)
        try:
            (folder/FAILURE).write_text(json.dumps({'error':type(exc).__name__}),encoding='utf8')
        except OSError:
            logging.warning('Cannot save indexing error for %s',folder.name[:8])
    finally:
        with LOCK:
            ACTIVE.pop(folder,None)


class Worker:
    def __init__(self, on_indexed=None, *, background=False, busy=lambda: False):
        import library
        self.background = background
        self.busy = busy
        self.stop = threading.Event()
        self.pause_file = library.BASE / '.pause-import-index'
        self.reason = ''
        self.next_start = time.monotonic() + 12 if background else 0
        self.imports = 0
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='library-index')
        self.on_indexed = on_indexed
        self.resume_pending = False

    def control(self, action=None):
        with LOCK:
            if action == 'pause':
                self.pause_file.touch(exist_ok=True)
            elif action == 'resume':
                self.pause_file.unlink(missing_ok=True)
                self.reason = ''
            paused = self.pause_file.exists()
            running = 'processing' in ACTIVE.values()
            reason = self.reason if ACTIVE else ''
            if paused:
                reason = '当前素材完成后暂停' if running else '后台识别已暂停'
                if self.reason.startswith('上次识别中断'):
                    reason = self.reason
            return dict(paused=paused, pending=len(ACTIVE), running=running, reason=reason)

    def hold(self, folder):
        if self.pause_file.exists():
            return '后台识别已暂停'
        if self.background:
            if self.imports or time.monotonic() < self.next_start:
                return '等待入库或启动完成'
            if self.busy():
                return '优先处理前台剪辑'
            return index_runner.pressure(folder.parent)
        return ''

    def process(self, folder):
        marker = folder / '.index-incomplete'
        try:
            while not self.stop.is_set():
                self.reason = self.hold(folder)
                if not self.reason:
                    with LOCK:
                        if not self.pause_file.exists() and not self.stop.is_set():
                            ACTIVE[folder] = 'processing'
                            break
                self.stop.wait(1)
            if self.stop.is_set():
                return
            if self.background:
                marker.touch()
                if not index_runner.run(folder, self.stop):
                    return
                marker.unlink(missing_ok=True)
                self.next_start = max(self.next_start, time.monotonic() + 3)
            else:
                build(folder)
            if self.on_indexed:
                self.on_indexed({'id': folder.name})
        except (OSError, subprocess.SubprocessError) as exc:
            logging.warning('后台识别中断 %s (%s)', folder.name[:8], type(exc).__name__)
            try:
                (folder/FAILURE).write_text(json.dumps({'error':type(exc).__name__}),encoding='utf8')
                marker.unlink(missing_ok=True)
            except OSError:
                logging.warning('无法记录索引中断 %s', folder.name[:8])
            if self.background:
                self.control('pause')
                self.reason = '上次识别中断，请检查资源后继续'
        finally:
            with LOCK:
                ACTIVE.pop(folder, None)

    def enqueue(self,folder):
        with LOCK:
            if folder in ACTIVE or (cached(folder)[1] is not None and not (folder/'.index-incomplete').exists() and not (folder/FAILURE).exists()):
                return False
            ACTIVE[folder]='queued'
        def clear_cancelled(future):
            if future.cancelled():
                with LOCK:
                    if ACTIVE.get(folder) == 'queued':
                        ACTIVE.pop(folder, None)
        try:
            self.executor.submit(self.process,folder).add_done_callback(clear_cancelled)
        except Exception:
            with LOCK:
                ACTIVE.pop(folder,None)
            raise
        return True

    def resume(self):
        import library
        known=library.indexed()[0]
        for path in library.BASE.glob('*/info.json'):
            if not re.fullmatch('[a-f0-9]{64}',path.parent.name) or path.parent.name in known:
                continue
            try:
                data=json.loads(path.read_text('utf8'))
                if data.get('video') and not data.get('archived') and not data.get('linked'):
                    self.enqueue(path.parent)
            except (OSError,ValueError):
                logging.warning('Cannot inspect library file %s',path.parent.name[:8])

    def close(self):
        # Pending work is derived from committed library entries by resume().
        # A stopped background process leaves a marker even if the first stage finished.
        if self.background or self.resume_pending or self.pause_file.exists():
            self.stop.set()
        self.executor.shutdown(wait=True, cancel_futures=self.stop.is_set())

