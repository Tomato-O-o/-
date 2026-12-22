"""Independent current timeline and two channel vector store."""
from base import *
import cv2, shot_index, scene_tags, scan, semantics as sem
from vectors import unit, pack, unpack, text_vec
import shutil, traceback, zipfile
from contextlib import closing
from functools import lru_cache

VERSION='mvp1'
def init(c, records):
    c.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS asset(k TEXT PRIMARY KEY,state TEXT,why TEXT,meta TEXT);
    CREATE TABLE IF NOT EXISTS event(id TEXT PRIMARY KEY,k TEXT REFERENCES asset(k),start INTEGER,
      stop INTEGER,rev INTEGER,record TEXT,vis BLOB,txt BLOB,sig BLOB,grp TEXT,conflict INTEGER,
      CHECK(start>=0 and stop>start));
    CREATE INDEX IF NOT EXISTS bykey ON event(k);
    CREATE TABLE IF NOT EXISTS history(id TEXT,rev INTEGER,at INTEGER,previous TEXT,current TEXT,
      PRIMARY KEY(id,rev));
    CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY,val TEXT);
    """)
    with c:
        c.executemany("INSERT OR IGNORE INTO asset VALUES(?,'等待','','{}')",[(k,) for k in records])
def fingerprint(blob,pts):
    imgs=[scan.image(blob,pts[round(x*(len(pts)-1))]) for x in (.2,.5,.8)]
    return np.stack([cv2.resize(img,(10,10),interpolation=cv2.INTER_AREA) for img in imgs]).tobytes()

def old_features(k):
    path=LIB/'shot-index-v1'/(k+'.npz')
    if not path.exists():return []
    try:
        with np.load(path,allow_pickle=False) as f:
            return [(round(float(x[2])*1000),unit(v)) for x,v in zip(f['bounds'],f['vectors'],strict=True)]
    except (OSError,ValueError,KeyError,zipfile.BadZipFile,EOFError):
        return []

def build(r):
    k=r['id'];m,blob=scan.load(k)
    if media_path(r).stat().st_mtime_ns!=m['mtime']:raise ValueError('原片已变更')
    info=read(HOME/'文字'/(k+'.json'))
    if info['id']!=k:raise ValueError('文字索引错配')
    channels=sem.channels(info)
    old=old_features(k);events=[];vis=[];sigs=[];new=[];frames=[];skips=[]
    for a,b,q,step,cuts in sem.windows(m,r,info):
        points=[x for x in m['points'] if a<=x[0]<b]
        valid=[x for x in points if x[4]<x[5] and x[3]>=16]
        if not valid:
            skips.append([a,b,'无有效采样']);continue
        best=min(valid,key=lambda x:abs(x[0]-(a+b)/2))
        available=[(abs(t-best[0]),t,v) for t,v in old if a<=t<b and any(abs(x[0]-t)<=75 for x in valid)]
        if available:
            _,at,vec=min(available,key=lambda x:x[0])
        else:
            at=best[0];vec=None;new.append(len(vis));frames.append(scan.image(blob,best))
        vis.append(vec)
        sigs.append(fingerprint(blob,valid))
        ocr,speech,_,overlay=sem.evidence(info,a,b)
        source=('复核' if q.get('checked') or q.get('manual') else '口播与画面变化' if step else
                '多模态抽帧' if q.get('astra') else '本地推测')
        # Long or broken runs are never joined across an invalid sample.
        runs=[];run=None
        for j,x in enumerate(points):
            if x[4]==x[5] or x[3]<24 or x[2]<16 or x[2]>248 or (j and x[1]>52):
                run=None;continue
            if run is None:
                run=[x[0],x[0]];runs.append(run)
            run[1]=min(b,points[j+1][0] if j+1<len(points) else b)
        safe=[w for w in runs if w[1]-w[0]>=500]
        risk=[]
        if overlay:risk.append('中部文字')
        if len(valid)/len(points)<.85:risk.append('模糊或黑帧')
        if not safe:risk.append('缺连续清晰区间')
        if np.mean([x[1] for x in points[1:]] or [0])>25:risk.append('剧烈变化')
        if step:risk.append('需核对动作边界')
        event=dict(id=f'{k}-{a}-{b}',k=k,start=a,end=b,duration=b-a,at=at,
             safe=safe,fit=sem.fit(m['width'],m['height']),risk=risk,source=source,
             ocr=ocr,speech=speech,rawObjects=q.get('objects',[]),rawActions=q.get('actions',[]),
             physical=[i for i,(l,u) in enumerate(zip(cuts,cuts[1:])) if l<b and u>a],
             legacy=[round(q['start']*1000),round(q['end']*1000)] if q else [],
             motion=round(float(np.mean([p[1] for p in valid])),2),step=step,
             complete=False,method='旧代表帧重新关联' if available else '新抽帧')
        events.append(event)
    if frames:
        for j,v in zip(new,shot_index.encode(frames),strict=True):vis[j]=unit(v)
    probes=scene_tags.describe(np.stack(vis)) if vis else []
    for e,(objects,acts) in zip(events,probes):
        controls=e['source']=='复核'
        items=e['rawObjects'] if e['rawObjects'] or controls else objects
        actions=e['rawActions'] if e['rawActions'] or controls else acts
        if e['step']:
            actions=[e['step']]
            if e['step']=='加盐':items=['盐',*items]
        e['detected']=dict(objects=objects,actions=acts)
        sem.annotate(e,items,actions)
    txt=text_vec([sem.describe(e) if e['objects'] or e['actions'] or e['ocr'] or e['speech']
                  else '无明确语义' for e in events])
    rows=[(e['id'],k,e['start'],e['end'],1,dump(e),pack(v),pack(t),s,'',0)
          for e,v,t,s in zip(events,vis,txt,sigs,strict=True)]
    return rows,dict(version=VERSION,ms=m['ms'],cuts=sem.physical(m['points'],m['ms']),skips=skips,
                     scan=m['sec'],count=len(rows),fresh=len(new),channels=channels,mtime=m['mtime'],
                     cache=scan.target(k).stat().st_size,bytes=sum(len(z[5].encode())+len(z[6])+len(z[7])+len(z[8]) for z in rows))
def process(c,r):
    k=r['id'];tic=time.perf_counter()
    with c:
        state=c.execute('select state from asset where k=?',(k,)).fetchone()[0]
        if state in ('成功','不适用'):return
        c.execute("update asset set state='处理中',why='' where k=?",(k,))
    try:
        rows,meta=build(r);meta.update(time=round(time.perf_counter()-tic,4),cost=0)
        with c:
            c.executemany('insert into event values(?,?,?,?,?,?,?,?,?,?,?)',rows)
            c.execute("update asset set state=?,why='',meta=? where k=?",('成功' if rows else '不适用',dump(meta),k))
    except Exception as exc:
        with c:c.execute("update asset set state='失败',why=? where k=?",(str(exc)[:150],k))
        traceback.print_exc()
        print('失败',k,flush=True)

def main(all_assets=False):
    if not (HOME/'S0.json').exists():raise ValueError('请先完成 S0')
    rec=manifest()
    keys=list(rec) if all_assets else read(SNAP/'试跑.json')
    if '--part' in sys.argv:
        part=int(sys.argv[sys.argv.index('--part')+1])
        keys=[k for k in keys[part::2] if k not in read(SNAP/'试跑.json')]
    with closing(db()) as c:
        init(c,rec)
        for i,k in enumerate(keys):
            if shutil.disk_usage(HOME).free<3*1024**3:raise OSError('磁盘空间不足')
            for _ in range(120):
                if (HOME/'文字'/(k+'.json')).exists():break
                if not '--part' in sys.argv:break
                time.sleep(.25)
            if not (HOME/'文字'/(k+'.json')).exists():continue
            process(c,rec[k])
            if (i+1)%10==0:print(i+1,k[:8],flush=True)
        print([tuple(r) for r in c.execute('select state,count(*) from asset group by state')])
if __name__=='__main__':
    main('--all' in sys.argv)
