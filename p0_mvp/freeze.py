"""One immutable local snapshot. Re-running does not replace a baseline."""
from base import *
import shutil, zipfile, urllib.request, random
from collections import Counter

def freeze():
    if SNAP.exists():
        print('已有基准',len(manifest()))
        return
    stage=HOME/('baseline-'+uuid.uuid4().hex)
    stage.mkdir(parents=True)
    old=stage/'旧索引.zip'
    stamp=time.time()
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with client.open('http://127.0.0.1:18730/library',timeout=120) as stream:
        api=json.load(stream)
    records={r['id']:r for r in api if r['video'] and not r['archived']}
    with np.load(LIB/'index/catalog.npz',allow_pickle=False) as f:
        index={r['id']:r for r in json.loads(str(f['metadata']))}
    with zipfile.ZipFile(old,'x',zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        for p in LIB.rglob('*'):
            if p.is_file() and p.suffix in ('.npy','.json','.npz','.csv'):
                z.write(p,p.relative_to(LIB).as_posix())
        for p in LIB.glob('*.sqlite'):
            q=stage/p.name
            src=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
            dst=sqlite3.connect(q)
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
            z.write(q,p.name)
            q.unlink()
    with zipfile.ZipFile(old) as z:
        if z.testzip(): raise ValueError('备份校验失败')
    files=list(MEDIA.rglob('*.mp4'))+list(LIB.glob('*/media.mp4'))
    digests={p:sha(p) for p in files}
    if set(digests.values())!=set(records) or len(records)!=1055:
        raise ValueError('基准发生变化，先复核')
    diff=[]
    for k,r in sorted(records.items()):
        p=MEDIA/index[k]['relative'] if r.get('linked') else LIB/k/('media'+r['extension'])
        if digests.get(p)!=k: raise ValueError('原片错配 '+k)
        r.update(path=str(p.relative_to(ROOT)),mtime=p.stat().st_mtime_ns)
        fp=LIB/'shot-index-v1'/(k+'.npz')
        r['oldIndex']=fp.exists()
        if fp.exists():
            with np.load(fp,allow_pickle=False) as f:
                bounds={(round(float(a)*1000),round(float(b)*1000)) for a,b,_ in f['bounds']}
            for s in r['segments']:
                if (round(s['start']*1000),round(s['end']*1000)) not in bounds:
                    diff.append(dict(id=k,name=r['name'],old=s))
    save(stage/'清单.json',records)
    save(stage/'旧区间差异.json',diff)
    save(stage/'来源.json',{str(p.relative_to(ROOT)):v for p,v in digests.items()})
    # Development-only identifiers are kept out of all production inference.
    known=('4b087c95','71e1b48c','4412c8ff','d6d0fa02','147739a1','d707fab5',
           '3dc73954','018960f8','0a931685','f9bde53b')
    pilot=[k for k in records if k.startswith(known)]
    rng=random.Random(1222)
    for pred in [lambda r:r['seconds']>=60,lambda r:r['category']=='待确认',
                 lambda r:r.get('height')==720,lambda r:r.get('height')==1280,
                 lambda r:r.get('linked') and r.get('height')==960]:
        pilot.extend(rng.sample(sorted(k for k,r in records.items() if pred(r) and k not in pilot),4))
    assert len(set(pilot))==30
    save(stage/'试跑.json',pilot)
    meta=dict(count=len(records),files=len(files),missing=[k for k,r in records.items() if not r['oldIndex']],
              diff=len(diff),manifest=sha(stage/'清单.json'),backup=sha(old),seconds=round(time.time()-stamp,2))
    save(stage/'校验.json',meta)
    stage.rename(SNAP)
    print(meta)
if __name__=='__main__':
    freeze()
