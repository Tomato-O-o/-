"""Lightweight signal pass. All timings refer to the source, never to a cut file."""
from base import *
import cv2, shutil, zipfile
from concurrent.futures import ThreadPoolExecutor
import clip_evidence

cv2.setNumThreads(1)
SCAN_VERSION='signal-1'
def target(key):
    return CACHE/(key+'.npz')

def load(key):
    with np.load(target(key),allow_pickle=False) as f:
        meta=json.loads(str(f['meta']))
        if meta['version']!=SCAN_VERSION or meta['id']!=key: raise ValueError('缓存版本或原片不符')
        buf=f['jpg']
        if hashlib.sha256(buf).hexdigest()!=meta['checksum']: raise ValueError('帧缓存损坏')
        return meta,buf

def image(buf, point):
    frame=cv2.imdecode(buf[point[4]:point[5]],cv2.IMREAD_COLOR)
    if frame is None: raise ValueError('关键帧损坏')
    return cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)

def scan(r):
    key=r['id']
    p=media_path(r)
    if target(key).exists():
        try:
            cached=load(key)[0]
            if cached['mtime']==p.stat().st_mtime_ns: return cached
        except (ValueError,KeyError,OSError,EOFError, zipfile.BadZipFile):
            pass
    if shutil.disk_usage(HOME).free < 3*1024**3:
        raise OSError('磁盘空间不足，暂停')
    start=time.perf_counter()
    if sha(p)!=key: raise ValueError('原片改变')
    stamp=p.stat().st_mtime_ns
    cap=cv2.VideoCapture(str(p),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,2])
    points=[];blob=bytearray()
    try:
        fps=cap.get(cv2.CAP_PROP_FPS)
        if not 0<fps<500: raise ValueError('帧率不可用')
        w,h=int(cap.get(3)),int(cap.get(4))
        last=None;due=0;prev=-1;n=0
        while cap.grab():
            ts=round(cap.get(cv2.CAP_PROP_POS_MSEC))
            if n and ts<=prev: ts=max(prev+1,round(n*1000/fps))
            prev=ts;n+=1
            if ts<due: continue
            due+=125
            ok,frame=cap.retrieve()
            if not ok: raise ValueError('帧解码失败')
            thumb=cv2.resize(frame,(224,224),interpolation=cv2.INTER_LINEAR)
            tiny=cv2.resize(thumb,(56,56))[6:-6]
            delta=round(sum(cv2.mean(cv2.absdiff(last,tiny))[:3])/3,2) if last is not None else 0
            last=tiny
            lum=cv2.cvtColor(thumb,cv2.COLOR_BGR2GRAY)
            light=float(lum.mean())
            focus=float(cv2.Laplacian(lum,cv2.CV_32F).var())
            offset=len(blob)
            if light>=9 and focus>3:
                success,jpg=cv2.imencode('.jpg',thumb,[cv2.IMWRITE_JPEG_QUALITY,78])
                if not success: raise ValueError('抽帧失败')
                blob.extend(jpg.tobytes())
            points.append([ts,delta,round(light,1),round(focus,1),offset,len(blob)])
    finally:
        cap.release()
    total=round(prev+1000/fps)
    if not points or total<1 or abs(total-r['seconds']*1000)>max(500,total*.02):
        raise ValueError('未完整解码')
    if p.stat().st_mtime_ns!=stamp: raise ValueError('读取中原片改变')
    meta=dict(id=key,mtime=stamp,version=SCAN_VERSION,width=w,height=h,points=points,
              ms=total,checksum=hashlib.sha256(blob).hexdigest(),sec=round(time.perf_counter()-start,3))
    tmp=target(key).with_suffix('.tmp.npz')
    np.savez(tmp,meta=dump(meta),jpg=np.frombuffer(blob,np.uint8))
    tmp.replace(target(key))
    return meta

def audio(r):
    key=r['id']
    path=HOME/'文字'/(key+'.json')
    if path.exists():
        try:
            cached=read(path)
            if cached.get('id')==key and clip_evidence.ready(cached): return cached
        except (ValueError,OSError): pass
    info=clip_evidence.cached(key)
    if not clip_evidence.ready(info):
        info=clip_evidence.collect(media_path(r),key,r['seconds'],persist=False)
    if not clip_evidence.ready(info): raise ValueError('口播或文字分析失败')
    save(path,info)
    return info

def batch(keys):
    CACHE.mkdir(exist_ok=True)
    records=manifest()
    def worker(k):
        try:
            meta=scan(records[k]);return k,meta['sec']
        except Exception as e:
            print(k,'FAIL',type(e).__name__,str(e)[:140],flush=True)
            return k,None
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,(k,seconds) in enumerate(pool.map(worker,keys),1):
            if seconds is not None:audio(records[k])
            if i%10==0: print(i,k[:10],seconds,flush=True)
if __name__=='__main__':
    if '--all' in sys.argv and not (HOME/'S0.json').exists(): raise SystemExit('先完成 S0')
    batch(list(manifest()) if '--all' in sys.argv else read(SNAP/'试跑.json'))
