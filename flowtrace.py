"""Local workflow records. Only structured editing decisions; no pixels or model transcripts."""
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime
import json
import logging
import re
from threading import Lock
from time import monotonic
from uuid import uuid4


current=ContextVar('workflow',default=None)
lock=Lock()
runs={}
searches={}


def selection(key,scores,selected,group,product='',excluded=None):
    from library import product_tags
    picked=[item['id'] for item in selected]
    shortlist=[dict(name=item['name'],id=item['id'],score=round(score,2),
                    productTags=product_tags(item),selected=item['id'] in picked)
               for i,(score,item) in enumerate(scores) if i<12 or item['id'] in picked]
    with lock:
        if len(searches)>=64:
            searches.pop(next(iter(searches)))
        searches[key]=(monotonic(),picked,clean(dict(count=len(scores),picked=len(picked),items=shortlist,group=group,product=product,
                  excluded=(excluded or [])[:24],
                  admissions=[dict(id=i['id'],level=i['admission']['level']) for i in selected if i.get('admission')],
                  supplements=[dict(id=i['id'],name=i['name'],reason=i['supplement']) for i in selected if i.get('supplement')],
                  selection=[dict(name=i['name'],**i['selection']) for i in selected if i.get('selection')])))


def clean(value):
    if isinstance(value,str):
        value=re.sub(r'(?i)(?:sk-[\w-]{8,}|(?:bearer|api[_-]?key|token|密钥|密码|password)[ =:：]+\S+)','[已隐藏]',value)
        return value[:2500]
    if isinstance(value,dict):
        return {key:clean(v) for key,v in value.items()}
    if isinstance(value,list):
        return [clean(v) for v in value]
    return value


def valid(key):
    return bool(key and re.fullmatch('[0-9a-f]{32}',key))


@contextmanager
def planning(key,brief,form,model):
    if not key:
        yield
        return
    if not valid(key):
        raise ValueError('无效的过程编号')
    now=monotonic()
    slots=json.loads(form.get('slots','[]'))
    items=[dict(name=re.split(r'[\\/]',name)[-1],origin='素材库' if slots and slots[i] else
                ('示例' if form.get('demo') else '上传')) for i,name in enumerate(brief.names)]
    data=clean(dict(id=key,started=datetime.now().isoformat(timespec='seconds'),goal=brief.prompt,
                    inputs=items,model=model,events=[],mode=brief.scene_mode if brief.additions else 'off',
                    additions=brief.additions,share_copy=brief.share_copy,state='running'))
    with lock:
        if key in runs:
            raise ValueError('这次规划已提交，请查看原任务')
        search=searches.pop(key,None)
        if search and now-search[0]<7200 and slots==search[1]:
            data['search']=search[2]
            data['events'].append(dict(title='按目标选材',seconds=0,
                detail=f'筛选后 {search[2]["count"]} 份候选，取用 {len(slots)} 份'))
        for old,(start,previous) in list(runs.items()):
            if previous['state']!='running' and (now-start>7200 or len(runs)>=64):
                del runs[old]
        runs[key]=(now,data)
    token=current.set(key)
    try:
        record('读取素材',f'已接收 {len(items)} 份素材')
        yield
    except BaseException:
        record('规划中断','未完成分镜，请查看当前任务提示',state='failed')
        raise
    finally:
        current.reset(token)


def record(title,detail='',**fields):
    key=current.get()
    if key is None:
        return
    with lock:
        start,data=runs[key]
        event=clean(dict(title=title,detail=detail,seconds=round(monotonic()-start,1)))
        runs[key]=(start,{**data,**clean(fields),'events':data['events']+[event]})


def snapshot(key):
    if not valid(key):
        return None
    with lock:
        return runs.get(key,(None,None))[1]


def storyboard(edit):
    return clean([dict(source=s.source,role=s.purpose,description=s.query,text=s.text,anchor=s.anchor,
                       prompt=s.scene_prompt,generated=s.generated,duration=s.duration,transition=s.transition,
                       crop=s.framing.model_dump() if s.framing else None) for s in edit.shots])


def finish(result):
    import artwork
    edit=result['edit']
    previews=[]
    data=snapshot(current.get())
    for i,shot in enumerate(edit.shots):
        if not shot.scene_prompt.strip() or shot.generated or data['mode']=='off':
            continue
        spec=artwork.SceneRequest(prompt=shot.scene_prompt,ratio=edit.ratio,
                                  mode=data['mode'],allow_reference=data['mode']=='product')
        endpoint,payload=artwork.describe(spec)
        previews.append(dict(**payload,index=i,endpoint=endpoint,reference=spec.allow_reference,mode=spec.mode))
    record('分镜已排好',f'共 {len(edit.shots)} 镜 · 预计 {edit.seconds} 秒 · {edit.ratio}',
           state='ready',strategy=result.get('strategy'),polished=result.get('polished'),previews=previews,
           plan=storyboard(edit),added=[item['name'] for item in result.get('companions',[])],
           notes=result.get('notes',[]))


def save(path,data):
    temp=path.with_suffix('.'+uuid4().hex+'.tmp')
    try:
        temp.write_text(json.dumps(clean(data),ensure_ascii=False),encoding='utf8')
        temp.replace(path)
        return True
    except (OSError, TypeError, ValueError):
        logging.warning('Cannot save workflow record')
        return False
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            logging.warning('Cannot remove temporary workflow record')


def read(path):
    if not path.is_file():
        return None
    try:
        value=json.loads(path.read_text('utf8'))
        return value if isinstance(value,dict) else None
    except (OSError,ValueError):
        return None
