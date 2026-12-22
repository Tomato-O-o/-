"""Local-only, scoped search. No path or shop supplied by a client is trusted."""
if __package__:
    from .base import *
    from . import semantics as sem
    from .vectors import text_vec, pack, unpack, unit
else:
    from base import *
    import semantics as sem
    from vectors import text_vec, pack, unpack, unit
from contextlib import closing
from functools import lru_cache
import re, threading
import library
from pydantic import BaseModel, Field, ConfigDict, model_validator
from typing import Literal

class Query(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    q:str=Field(default='',max_length=120)
    subject:str=Field(default='',max_length=40)
    action:str=Field(default='',max_length=40)
    state:str=Field(default='',max_length=40)
    source:str=Field(default='',max_length=100)
    ratio:Literal['','3:4','9:16','1:1']=''
    low:int=Field(default=0,ge=0,le=600000)
    high:int=Field(default=600000,ge=1,le=600000)
    rights:Literal['','登记','同款']=''
    only:bool=False
    duplicate:bool=False
    offset:int=Field(default=0,ge=0,le=1000000)
    @model_validator(mode='after')
    def valid(self):
        if self.low>self.high: raise ValueError('时长范围错误')
        return self

class Edit(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid',str_strip_whitespace=True)
    id:str=Field(pattern=r'^[a-f0-9]{64}-[0-9]{1,7}-[0-9]{1,7}$')
    revision:int=Field(ge=1)
    objects:str=Field(min_length=1,max_length=90)
    actions:str=Field(min_length=1,max_length=90)
    complete:bool=False

@lru_cache(maxsize=1)
def roster():
    return manifest()
def eligible(r):
    try:
        info=LIB/r['id']/'info.json'
        if info.exists():
            now=read(info)
            if now.get('archived') or now.get('id')!=r['id']:return False
            r={**r,'tags':now.get('tags','')}
        if not library.usage(r):return False
        st=media_path(r).stat()
        return st.st_mtime_ns==r['mtime'] and st.st_size==r['bytes']
    except (OSError,ValueError,KeyError):
        return False

def permitted(r):
    return bool(r.get('usage') and not r.get('archived') and eligible(r))

def rights(k):
    r=roster().get(k)
    if not r or not permitted(r): raise PermissionError('当前不可访问')
    return r

def binding(r):
    # The catalog label alone is never enough for an SKU assertion.
    if r.get('categorySource')!='人工绑定':return False
    import material_match
    confirmed=material_match.manual_bindings(r['id']).get(r['id'])
    return bool(confirmed and confirmed.get('checked') and not confirmed.get('actorType')=='AI'
                and confirmed.get('assetVersion') and confirmed['assetVersion']==material_match.binding_version(r)
                and confirmed.get('itemId') and not confirmed.get('conflict'))

def action_is(e,name):
    if name=='打蛋':
        return bool(set(e['actions']) & {'鸡蛋入碗','打蛋待辨','搅拌'}) and any('蛋' in x for x in e['objects'])
    return sem.norm(name) in e['actions']

def matches(e,q):
    if q.only and not e['usable']:return False
    if q.ratio and q.ratio not in e['fit']:return False
    if q.state and q.state not in (e['before'],e['after']):return False
    if q.action and not action_is(e,q.action):return False
    if q.subject and not all(any(t==x or (t in ('碗','锅','杯') and x.endswith(t)) for x in e['objects'])
                             for t in sem.words(q.subject)):return False
    ranges=e['safe'] if q.only else [[e['start'],e['end']]]
    return any(q.low<=b-a<=q.high for a,b in ranges)

@lru_cache(maxsize=100)
def query_vec(text):
    return unit(text_vec([text])[0])

def search(c,q):
    records=roster()
    query=q.q.strip()
    if query in ('打鸡蛋','打入鸡蛋','鸡蛋入碗','磕蛋入碗','鸡蛋打入玻璃碗','鸡蛋打入透明玻璃碗'):
        if not q.action:q=q.model_copy(update={'action':'鸡蛋入碗'})
        if '玻璃碗' in query and not q.subject:q=q.model_copy(update={'subject':'玻璃碗'})
    vector=query_vec(query) if query else None
    result=[];active={}
    sql="""select e.* from event e join asset a on e.k=a.k where a.state='成功'"""
    if q.duplicate:sql+=" and grp<>''"
    if not q.only:sql+=' and stop-start between ? and ?'
    for row in c.execute(sql,() if q.only else (q.low,q.high)):
        k=row['k'];r=records[k]
        if q.source and q.source not in r['name'] and not k.startswith(q.source):continue
        if q.rights=='同款' and r.get('categorySource')!='人工绑定':continue
        if q.duplicate and not row['grp']:continue
        e=json.loads(row['record'])
        if not matches(e,q) or (q.only and row['conflict']):continue
        if k not in active:
            active[k]=permitted(r) and (q.rights!='同款' or binding(r))
        if not active[k]:continue
        # Compare evidence quality independently from similarity. Short, unverified
        # poses should not outrank confirmed actions simply because labels repeat.
        quality={'人工修正':.55,'复核':.48,'多模态抽帧':.34,'口播与画面变化':.22}.get(e['source'],0.)
        if e['duration']<750:quality-=.18
        if e['duration']<400:quality-=.13
        if not e['safe']:quality-=.08
        if e['risk']:quality-=.04
        if row['conflict']:quality-=.12
        if e.get('complete'):quality+=.20
        hit=quality if not q.source else 0.
        visual=semantic=None
        if vector is not None:
            visual=float(vector@unpack(row['vis']))
            semantic=float(vector@unpack(row['txt'])) if e['objects'] or e['actions'] or e['ocr'] or e['speech'] else 0.
            terms=sem.words(query)
            text=sem.describe(e)
            literal=all(t in text or action_is(e,t) for t in terms)
            if not literal and visual<.35 and semantic<.69:continue
            hit+=.65*visual+.35*semantic+(.15 if literal else 0.)
            if query in e['ocr']:hit+=.14
            if query in e['speech']:hit+=.06
        result.append((hit,int(e['usable']),e,row['rev'],row['grp'],row['conflict'],visual,semantic))
    result.sort(key=lambda x:(-x[0],-x[1],x[2]['k'],x[2]['start']))
    seen=set();data=[];count=0
    for rank,_,e,rev,grp,conflict,v,t in result:
        if grp and not q.duplicate and not q.source and grp in seen:continue
        seen.add(grp)
        count+=1
        if count<=q.offset or len(data)>=24:continue
        r=records[e['k']]
        ranges=[w for w in e['safe'] if q.low<=w[1]-w[0]<=q.high]
        play=ranges[0] if q.only else [e['start'],e['end']]
        data.append(dict(e,rev=rev,name=r['name'],category=r.get('category','待确认'),play=play,
            usage=r['usage'],same=binding(r),grp=grp,conflict=bool(conflict),visual=v,semantic=t))
    return dict(count=count,items=data)

def correct(c,spec):
    r=rights(spec.id.split('-')[0])
    items=sem.words(spec.objects);acts=sem.words(spec.actions)
    if any(not words or len(words)>10 or any(not re.fullmatch(r'[\w·-]{1,28}',s) for s in words)
           for words in (items,acts)):raise ValueError('请填写 1 至 10 个标签，使用空格分隔')
    row=c.execute('select * from event where id=?',(spec.id,)).fetchone()
    if not row or row['k']!=r['id']:raise ValueError('片段不存在')
    if spec.revision!=row['rev']:raise RuntimeError('片段已更新，请刷新后核对')
    e=json.loads(row['record'])
    e.update(source='人工修正',complete=spec.complete)
    sem.annotate(e,items,acts)
    new=dump(e);txt=pack(text_vec([sem.describe(e)])[0])
    with c:
        rights(row['k'])
        changed=c.execute("""update event set rev=rev+1,record=?,txt=? where id=? and rev=?
            and exists(select 1 from asset a where a.k=event.k and state='成功')""",
            (new,txt,spec.id,spec.revision))
        if changed.rowcount!=1:raise RuntimeError('片段已变化')
        c.execute('insert into history values(?,?,?,?,?)',(spec.id,spec.revision+1,time.time_ns(),row['record'],new))
    return dict(id=spec.id,revision=spec.revision+1)

