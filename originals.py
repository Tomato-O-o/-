"""Per-export input manifest. Upload copies are local, never part of automatic search."""
import hashlib
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path

from engine import PICTURES, VIDEOS


def valid(key):
    return isinstance(key,str) and bool(re.fullmatch('[a-f0-9]{64}',key))


def copy_path(folder,row):
    key=row.get('assetId')
    ext=row.get('extension')
    if not valid(key) or ext not in PICTURES|VIDEOS or row.get('from')!='上传' or not row.get('preserved'):
        raise ValueError('未保留原件')
    root=folder/'.originals'
    path=root/(key+ext)
    if root.resolve().parent!=folder.resolve() or root.resolve()!=folder.resolve()/'.originals' or path.is_symlink():
        raise ValueError('原件目录无效')
    return path


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle,'sha256').hexdigest()


@contextmanager
def preserve(folder,files,assets,trace,keep):
    """Commit new copies with the result, roll them back if saving the batch fails."""
    created=[]
    rows=[]
    common={c['source']:c for c in trace.get('commonSources',[])}
    inputs=trace.get('inputs') or []
    try:
        for slot,(path,asset) in enumerate(zip(files,assets,strict=True)):
            key=digest(path)
            origin=asset['from']
            if origin=='素材库' and asset.get('libraryId')!=key:
                raise ValueError('库内原件已更改，请重新选材。')
            label='手动选择'
            if slot in common:
                label='通用片段'
            elif inputs and slot>=len(inputs):
                label='自动补入'
            elif trace.get('search'):
                label='按目标选取'
            elif origin=='上传':
                label='直接上传'
            elif origin=='素材库':
                label='库内选取'
            elif origin=='示例':
                label='示例'
            row={'slot':slot,'assetId':key,'name':asset['name'],'from':origin,'type':asset['type'],
                 'selection':label,'extension':path.suffix.lower(),'bytes':path.stat().st_size}
            if origin=='上传' and keep:
                row['preserved']=True
                target=copy_path(folder,row)
                target.parent.mkdir(exist_ok=True)
                if not target.exists():
                    try:
                        os.link(path,target)
                    except OSError:
                        with target.open('xb') as output:
                            created.append(target)
                            with path.open('rb') as stream:
                                shutil.copyfileobj(stream,output)
                    else:
                        created.append(target)
                elif digest(target)!=key:
                    raise ValueError('本机留存原件校验失败，请检查原件目录。')
            rows.append(row)
        yield rows
    except Exception:
        for target in created:
            target.unlink(missing_ok=True)
        raise


def legacy(record,sources):
    """Only associate old media with recorded slots or exact IDs, never guess by name."""
    trace=record.get('planning') or {}
    inputs=trace.get('inputs') or []
    names=inputs+[{'name':name,'origin':'素材库'} for name in trace.get('added') or []]
    keys={row.get('source'):row.get('assetId') for row in trace.get('inventory') or []}
    rows={}
    for slot,entry in enumerate(names):
        name=entry.get('name','')
        rows[slot]={'slot':slot,'name':name,'from':entry.get('origin','未知'),
                    'type':'视频' if Path(name).suffix.lower() in VIDEOS else '图片',
                    'assetId':keys.get(slot),'selection':'补入素材' if slot>=len(inputs) else '历史输入'}
    export=record.get('export') or []
    for i,shot in enumerate(sources):
        if shot.get('from')=='生成':
            continue
        slot=export[i].get('source') if i<len(export) else None
        key=shot.get('assetId')
        if type(slot)!=int or slot<0 or slot>23:
            slot=next((k for k,row in rows.items() if valid(key) and row.get('assetId')==key),max(rows,default=-1)+1)
        row=rows.setdefault(slot,dict(slot=slot,selection='历史取用'))
        row.update({k:shot.get(k) for k in ('name','from','type')})
        if valid(key):
            row['assetId']=key
        if shot.get('commonAction'):
            row['selection']='通用片段'
        row.setdefault('shotIndexes',[]).append(i)
    return list(rows.values())


def describe(record,sources):
    manifest=record.get('originals')
    rows=([dict(entry,shotIndexes=[]) for entry in manifest] if isinstance(manifest,list)
          else legacy(record,sources))
    trace=record.get('planning') or {}
    inputs=trace.get('inputs') or []
    added=trace.get('added') or []
    for row in rows:
        index=row['slot']-len(inputs)
        row['supplement']=bool(inputs and 0<=index<len(added) and row.get('from')=='素材库'
                               and row.get('name')==added[index])
    if not isinstance(manifest,list):
        return rows
    shots=record.get('export') or []
    for i,src in enumerate(sources):
        if src.get('from')=='生成' or i>=len(shots):
            continue
        slot=shots[i].get('source')
        if type(slot)==int and 0<=slot<len(rows) and src.get('assetId')==rows[slot]['assetId']:
            rows[slot]['shotIndexes'].append(i)
    return rows

