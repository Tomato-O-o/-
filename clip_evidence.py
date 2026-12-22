"""Private local sidecar for source speech and visible text. Never mutates catalog tags."""
import hashlib
import json
import logging
import re
import subprocess
import sys
import threading
from pathlib import Path
from uuid import uuid4

import engine
from engine import ROOT

VERSION = 'clip-evidence-v1'
MODEL = ROOT/'models/sensevoice/model.int8.onnx'
_LOCKS = [threading.Lock() for _ in range(16)]
_OCR = threading.Lock()


def transcribe(path,windows=None):
    if not MODEL.is_file():
        return 'unavailable', []
    probe = engine.ff(*engine.source(path), '-t', '0', '-f', 'null', '-', probe=True)
    if not re.search(r'Stream #\S+.*Audio:', probe):
        return 'silent', []
    pcm = engine.ff(*engine.source(path), '-t', '600', '-map', '0:a:0', '-ac', '1',
                    '-ar', '16000', '-f', 's16le', 'pipe:1')
    if not pcm:
        raise ValueError('无法解码原声')
    args = [sys.executable,'-X','utf8','-B',ROOT/'speech_worker.py']
    if windows:
        parts = [pcm[max(0,int(start*16000))*2:int(end*16000)*2] for start,end in windows]
        if not all(parts):
            raise ValueError('语音区间为空')
        args.append(json.dumps([len(p) for p in parts]))
        pcm = b''.join(parts)
    result = subprocess.run(args,input=pcm,
                            cwd=ROOT,capture_output=True,timeout=105,check=True,
                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    rows = json.loads(result.stdout)
    for row in rows:
        row['text'] = re.sub(r'<\|[^|]*\|>', '', row['text']).strip()
    return 'ready', rows


def recognize(pixels,reader=None):
    if reader is None:
        import campaign
        with _OCR:
            result, _ = campaign.reader()(pixels)
    else:
        result, _ = reader(pixels)
    h,w = pixels.shape[:2]
    return [dict(text=word.strip()[:72],top=round(min(p[1] for p in box)/h,3),
                 bottom=round(max(p[1] for p in box)/h,3))
            for box,word,conf in (result or []) if conf >= .80 and len(word.strip()) >= 2][:18]


def read_frame(path,at,reader=None):
    raw = engine.ff('-ss',str(at),*engine.source(path),'-map','0:v:0','-frames:v','1',
                    '-vf','scale=840:840:force_original_aspect_ratio=decrease',
                    '-f','image2pipe','-c:v','png','pipe:1')
    image = engine.cv2.imdecode(engine.np.frombuffer(raw,dtype=engine.np.uint8),1) if raw else None
    if image is None:
        raise ValueError('抽帧未完成')
    return recognize(image,reader)


def location(key):
    import library
    if not re.fullmatch('[a-f0-9]{64}',key):
        raise ValueError('素材编号无效')
    return library.BASE/VERSION/(key+'.json')


def cached(key):
    try:
        info = json.loads(location(key).read_text('utf8'))
        if (info['id']==key and info['version']==VERSION and isinstance(info['speech'],list)
                and isinstance(info['screens'],list)):
            return info
    except (OSError,ValueError,KeyError,TypeError):
        pass
    return None


def ready(info):
    return bool(info and info.get('audio') in ('ready','silent') and info.get('ocr')=='ready')


def sample_times(seconds):
    count=max(3,min(14,round(seconds/2)))
    moments=[round((i+.5)*seconds/count,3) for i in range(count)]
    # Short opening title cards can disappear before the first regular sample.
    return [.32]+moments if seconds>8 else moments


def collect(path,key,seconds,*,persist=True,frame_batch=None):
    """SHA-256 identifies the original, not its filename, manual labels or commercial use."""
    dest = location(key)
    with _LOCKS[int(key[0],16)]:
        info = cached(key) if persist else None
        if ready(info):
            return info
        info = info or dict(id=key,version=VERSION,speech=[],screens=[])
        moments=sample_times(seconds)
        scheduled=frame_batch(path,moments) if frame_batch and info.get('ocr')!='ready' else None
        if info.get('audio') not in ('ready','silent'):
            try:
                info['audio'], info['speech'] = transcribe(path)
            except (ValueError,OSError,subprocess.SubprocessError) as exc:
                logging.warning('原声识别失败 %s (%s)',key[:8],type(exc).__name__)
                info['audio']='failed'
        if info.get('ocr')!='ready':
            screens=[]
            for index,at in enumerate(moments):
                try:
                    lines=scheduled[index].result() if scheduled else read_frame(path,at)
                    screens.append(dict(time=at,lines=lines))
                except (ValueError,OSError,RuntimeError,ImportError,engine.cv2.error) as exc:
                    logging.warning('画面文字抽检失败 %s (%s)',key[:8],type(exc).__name__)
                    break
            if scheduled and len(screens)<len(moments):
                from concurrent.futures import wait
                for future in scheduled:
                    future.cancel()
                wait(scheduled)
            info.update(screens=screens,ocr='ready' if len(screens)==len(moments) else 'failed')
        if persist:
            with path.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=key:
                    raise ValueError('分析期间原片已变更，请重新入库。')
            dest.parent.mkdir(exist_ok=True,parents=True)
            tmp=dest.with_suffix('.'+uuid4().hex+'.tmp')
            try:
                tmp.write_text(json.dumps(info,ensure_ascii=False),'utf8')
                tmp.replace(dest)
            finally:
                tmp.unlink(missing_ok=True)
        return info


def transcript(info):
    return ' '.join(x['text'] for x in info['speech'] if 'music' not in x.get('event','').lower())


def summary(info):
    import flowtrace
    speech=transcript(info)
    texts=list(dict.fromkeys(row['text'] for frame in info['screens'] for row in frame['lines']))
    return flowtrace.clean(dict(complete=ready(info),audio=info['audio'],ocr=info['ocr'],
                               speech=speech[:600] if re.search(r'[\w]',speech) else '',
                               words=' · '.join(texts)[:520],count=len(info['screens'])))


def screen_text(info):
    return ' '.join(row['text'] for frame in info['screens'] for row in frame['lines'])
