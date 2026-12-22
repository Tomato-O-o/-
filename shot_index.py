"""Local, per-video shot vectors. Catalog data and authorized media are never rewritten."""
import zipfile
from pathlib import Path
from functools import lru_cache
import hashlib
import logging
import os

import tempfile
import threading

from engine import cv2, np
import library

VERSION = 'shot-index-v1'
DETAIL_VERSION = 2
_lock = threading.Lock()
_working = set()
_deep_lock = threading.Lock()


def path_for(key):
    return library.BASE / VERSION / (library.directory(key).name + '.npz')


def boundaries(deltas, rate, count, *, fine=False):
    """Prefer abrupt changes over continuous camera motion, including brief inserts."""
    cuts = [0, count]
    gap = max(1, int(np.ceil(rate * .4)) if fine else round(rate * .5))
    for i in np.argsort(-deltas):
        if deltas[i] < (16 if fine else 21):
            break
        local = deltas[max(1,i-gap):i+gap+1]
        if deltas[i] < min(52, 2.2 * np.median(local) + 7):
            continue
        if all(abs(i-c) >= gap for c in cuts):
            cuts.append(int(i))
    cuts.sort()
    # A continuous take can still contain several steps of a demonstration.
    result = [0]
    for a,b in zip(cuts,cuts[1:]):
        parts = int(np.ceil((b-a)/((2.25 if fine else 4)*rate)))
        result.extend(round(a+(b-a)*j/parts) for j in range(1,parts+1))
    return [i/rate for i in result]


def sample(path, *, triplets=None):
    """Locate transitions at frame resolution and embed only the representative frames."""
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
    samples = []
    last = None
    try:
        rate = cap.get(cv2.CAP_PROP_FPS)
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not rate or not 0.12 <= count/rate <= 600:
            raise ValueError('无法确定原片时长')
        step = max(1,round(rate*(.1 if triplets is not None else .2)))
        deltas = np.zeros(count,dtype=np.float32)
        decoded = 0
        for i in range(count):
            if not cap.grab():
                break
            ok, frame = cap.retrieve()
            if not ok:
                raise ValueError('视频解码未完成，请重试')
            decoded = i+1
            pad = frame.shape[0]//9
            tiny = cv2.resize(frame[pad:frame.shape[0]-pad],(48,48),interpolation=cv2.INTER_LINEAR)
            if last is not None:
                deltas[i] = sum(cv2.mean(cv2.absdiff(tiny,last))[:3])/3
            last = tiny
            if not i % step:
                pixel = cv2.resize(frame,(224,224),interpolation=cv2.INTER_LINEAR)
                samples.append((i/rate, float(pixel.mean()), pixel))
    finally:
        cap.release()
    if not samples:
        raise ValueError('未读到视频帧')
    if (count-decoded)/rate>.4:
        raise ValueError('视频尾部未能解码，请重试')
    cuts = boundaries(deltas[:decoded],rate,decoded,fine=triplets is not None)
    bounds,frames=[],[]
    for a,b in zip(cuts,cuts[1:]):
        options=[r for r in samples if a<=r[0]<b]
        if not options:
            continue
        t,_,frame=min(options,key=lambda r:abs(r[0]-(a+b)/2)+(1 if r[1]<10 else 0))
        if frame.mean()<8:
            continue
        bounds.append([a,b,t])
        frames.append(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
        if triplets is not None:
            if len(options) < 3:
                # Never count duplicate frames as independent votes.
                bounds.pop()
                frames.pop()
                continue
            last_index = -1
            for pos,fraction in enumerate((.2,.5,.8)):
                target=a+(b-a)*fraction
                last_index=min(range(last_index+1,len(options)-2+pos),
                               key=lambda j:abs(options[j][0]-target)+(1 if options[j][1]<10 else 0))
                candidate=options[last_index]
                triplets.append(cv2.cvtColor(candidate[2],cv2.COLOR_BGR2RGB))
    return np.array(bounds,dtype=np.float32),frames


def encode(pixels):
    import matching
    if not pixels:
        raise ValueError('没有可用片段')
    result=[]
    for i in range(0,len(pixels),4):
        frames=[matching.Candidate(0,0,None,0,p) for p in pixels[i:i+4]]
        result.append(matching.similarities(['画面'],frames,features=True)[1])
    return np.concatenate(result)


@lru_cache(maxsize=1400)
def _read(path,stamp):
    with np.load(path,allow_pickle=False) as data:
        edges,vectors = data['bounds'],data['vectors'].astype('float32')
    if (not len(edges) or edges.shape!=(len(vectors),3) or vectors.shape[1:]!=(512,)
            or not np.isfinite(edges).all() or not np.isfinite(vectors).all()):
        raise ValueError('片段索引损坏')
    return edges,vectors


def get(key):
    path = path_for(key)
    if not path.is_file():
        return None
    try:
        return _read(path,path.stat().st_mtime_ns)
    except (OSError,ValueError,KeyError,EOFError,zipfile.BadZipFile):
        logging.warning('无法读取片段索引 %s',key[:8])
        return None


@lru_cache(maxsize=96)
def temporal(path,stamp):
    with np.load(path,allow_pickle=False) as data:
        if 'temporal' not in data:
            return None
        features=data['temporal']
        if features.shape!=(len(data['bounds']),3,768) or not np.isfinite(features).all():
            raise ValueError('多帧特征损坏')
        return features


@lru_cache(maxsize=1400)
def detailed(path,stamp):
    with np.load(path,allow_pickle=False) as data:
        return 'detail_version' in data and int(data['detail_version']) == DETAIL_VERSION


@lru_cache(maxsize=96)
def prior_index(path,stamp):
    """Keep the original product votes and the exact timeline used for paid samples."""
    with np.load(path,allow_pickle=False) as data:
        if 'prior_bounds' in data:
            return data['prior_bounds'],data['prior_vectors'].astype('float32')
    return None


def build(key,*,refresh=False,deep=False,revision=None):
    with _lock:
        if key in _working:
            raise ValueError('这条视频正在识别，请稍后刷新。')
        _working.add(key)
    try:
        existing=get(key)
        if existing is not None and not refresh:
            return len(existing[0])
        item=library.entry(key)
        check_refresh(item,revision)
        if deep and existing is not None:
            target=path_for(key)
            stamp=target.stat().st_mtime_ns
            if detailed(target,stamp) and temporal(target,stamp) is not None:
                return len(existing[0])
        if not deep:
            return _build(key,False,revision)
        # The upload worker and an interactive request can otherwise load two models.
        with _deep_lock:
            check_refresh(library.entry(key),revision)
            return _build(key,True,revision)
    finally:
        with _lock:
            _working.discard(key)


def check_refresh(item,revision):
    if revision is not None and item.get('revision')!=revision:
        raise ValueError('素材已更新，请刷新后操作。')
    if item.get('shotEdits') or item.get('checkedSegments'):
        raise ValueError('已有复核或人工修正，保留原片段。')


def _build(key,deep,revision):
    path=library.source(key)
    stamp=path.stat()
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=key:
            raise ValueError('原件已变化，需重新入库')
    triplets=[] if deep else None
    edges,pixels=sample(path,triplets=triplets)
    vectors=encode(pixels)
    extra={}
    if deep:
        import multiframe
        extra['temporal']=multiframe.encode(triplets).astype('float16')
        multiframe.classify(vectors,extra['temporal'],True)
        extra['detail_version']=DETAIL_VERSION
        previous=get(key)
        if previous is not None:
            previous_path=path_for(key)
            prior=prior_index(previous_path,previous_path.stat().st_mtime_ns) or previous
            extra.update(prior_bounds=prior[0],prior_vectors=prior[1].astype('float16'))
    check=path.stat()
    if (stamp.st_size,stamp.st_mtime_ns)!=(check.st_size,check.st_mtime_ns):
        raise ValueError('片段分析期间原件改变')
    target=path_for(key)
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        p=Path(scratch)/'part.npz'
        np.savez(p,bounds=edges,vectors=vectors.astype('float16'),**extra)
        with library.LOCK:
            check_refresh(library.entry(key),revision)
            os.replace(p,target)
    return len(edges)


def rebuild():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--part',type=int,default=0)
    parser.add_argument('--parts',type=int,default=1)
    args=parser.parse_args()
    rows=[x for x in library.catalog() if not x['archived']]
    rows.sort(key=lambda x:x['id'])
    selected=rows[args.part::args.parts]
    total=0
    errors=0
    for i,row in enumerate(selected,1):
        try:
            total+=build(row['id'])
        except Exception as exc:
            print('FAIL',row['name'],str(exc)[:160],flush=True)
            errors+=1
        if i%20==0:print(i,len(selected),total,flush=True)
    print('DONE',len(selected),total,errors,flush=True)


if __name__=='__main__':
    rebuild()


