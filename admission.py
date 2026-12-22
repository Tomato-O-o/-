"""Evidence-based triage. An inferred candidate never gets a SKU, licence or permanent label."""
from collections import Counter
import re

import clip_evidence
import intake_quality
import smart_pick

LEVELS=('可优先选用','仅供试剪','需要复核','暂不可用')


def available(item):
    import library
    if not (item.get('video') and library.licensed(item) and not item.get('archived')):
        return '未登记授权或已限制使用'
    if item.get('indexState')!='ready':
        return '画面索引未完成'
    try:
        if item.get('linked'):
            library._linked_path(item)
        elif not (library.directory(item['id'])/('media'+item['extension'])).is_file():
            return '原片不可读'
    except (ValueError,OSError,KeyError):
        return '原片不可读或已变动'
    return ''


def windows(info,target,item,used):
    """Adjacent clean sample runs only. Gaps, old clips and stale dimensions break a run."""
    points=sorted((info or {}).get('screens',[]),key=lambda f:f['time'])
    runs=[]
    prev=None
    for f in points:
        at=f['time']
        card=smart_pick.assess(item,dict(info,screens=[f]),target,used)
        if not card['usable']:
            prev=None
            continue
        if (prev is not None and 0<at-prev<=3 and not any(a<at and b>prev for a,b in used)):
            if runs and prev==runs[-1][1]:
                runs[-1][1]=at
            else:
                runs.append([prev,at])
        prev=at
    return [[round(a,3),round(b,3)] for a,b in runs if b-a>=.8]


def grade(item,info,target,used=(),trials=(),*,problem=None,quality=None):
    import library
    issue=available(item) if problem is None else problem
    if issue:
        return dict(level=LEVELS[3],reason=issue,ranges=[],seconds=0)
    if not clip_evidence.ready(info) or not info.get('screens'):
        return dict(level=LEVELS[2],reason='缺少完整的原声或画面文字分析',ranges=[],seconds=0)
    if not item.get('width') or not item.get('height'):
        return dict(level=LEVELS[2],reason='原片尺寸待核对',ranges=[],seconds=0)
    q=intake_quality.frames(item) if quality is None else quality
    if q.get('count',0)<2 or q['soft']>=2 or q['similar']>=q['count']-1:
        return dict(level=LEVELS[2],reason='需核对清晰度或静止画面',ranges=[],seconds=0)
    runs=windows(info,target,item,[*used,*trials])
    seconds=round(sum(b-a for a,b in runs),2)
    label=item.get('category','')
    name=label if label and label not in ('待确认','其他') else ''
    if not name:
        return dict(level=LEVELS[2],reason='商品主体待复核',ranges=runs,seconds=seconds)
    if not runs:
        group=LEVELS[1]
        reason='清晰采样已用过' if trials and windows(info,target,item,used) else '缺连续可用的全屏清晰采样'
    elif not library.product_group(item):
        group,reason=LEVELS[1],'未登记同款'
    elif not any(t in clip_evidence.transcript(info)+' '+clip_evidence.screen_text(info)
                 for t in library.product_tags(item) if len(t)>=2):
        group,reason=LEVELS[2],'品名与原片证据待核对'
    else:
        group,reason=LEVELS[0],'已登记同款且有未用清晰采样，仍需逐镜验收'
    return dict(level=group,reason=reason,ranges=runs,seconds=seconds)


def need(capacity,duration=15):
    """Every potential cut needs two distinct sources. Report only a conservative sample budget."""
    if duration<=0:
        raise ValueError('目标时长必须大于零')
    chunks=sorted((v for v in capacity if v>=1),reverse=True)
    if len(chunks)<2:
        return 0
    return int(min(sum(chunks)//duration,(sum(chunks)-chunks[0])//(.25*duration)))


def clue(item,name,info,goal):
    """Conservative bridges for neighbouring labels. Never override a correction or a specific variant."""
    import editorial
    if (not clip_evidence.ready(info) or item.get('productOverride') or
            item.get('categorySource') in ('用户纠正','人工修正')):
        return ''
    label=item.get('category','')
    speech=clip_evidence.transcript(info)
    words=clip_evidence.screen_text(info)
    text=speech+' '+words
    p=editorial.source_profile(info,goal)
    if p.get('caution') or smart_pick.conflict(p,text,goal):
        return ''
    if name=='椰蓉' and label in ('待确认','甜品','椰蓉小方','奶糕'):
        coating=r'(?:裹|沾|粘|蘸).{0,4}椰蓉'
        if ('椰蓉小方' in speech and re.search(coating,speech) and re.search(coating,words)
                and not re.search('不(?:用|加|要)椰蓉|替代椰蓉',text)):
            return '原声与字幕均有裹料步骤，仅作甜品应用示例'
    if name=='柿饼' and label in ('果脯','果干','柿子饼','干果'):
        hits=re.findall('柿子?饼',speech)
        if (len(hits)>=2 and '柿饼' in speech and '掰开' in item.get('visual','')
                and not re.search('其他果干|不是柿|柿饼味|柿饼夹|夹核桃',text)):
            return '原声明确品名，果脯标签与掰开动作相符'
    if name=='小米粥' and label in ('小米粥','免煮冲泡小米粥','冲泡小米粥'):
        if p.get('brewSupported') and '小米粥' in speech and re.search(r'(?:开水|热水).{0,4}冲',speech) and (
                '冲泡' in speech and not re.search('红枣|黑米|南瓜|八宝|玉米|需要熬煮',text)):
            return '原声有小米粥与开水冲泡说明，不推断冲泡用时'
    return ''


def supplement(ranked,selected,spec,category,used,folder):
    import editorial,intent,library,reel_guard,scene_tags
    if not selected or not spec.strict_sources or not spec.preview_fallback or spec.fit!='cover':
        return selected,[]
    name=editorial.focus(spec.goal)
    target=smart_pick.dimensions(spec.goal,spec.ratio)
    refs=reel_guard.references(folder,{i['id'] for _,i in ranked})
    filled=[]
    for score,item in selected:
        if not item.get('video'):
            filled.append((score,item))
            continue
        if available(item):
            continue
        info=clip_evidence.cached(item['id'])
        grade_info=grade(item,info,target,used.get(item['id'],()),refs.get(item['id'],()),problem='')
        filled.append((score,dict(item,admission=grade_info)))
    if not filled:
        raise ValueError('没有在库、已授权且可读取的原片，请先核对素材使用范围。')
    locked=intent.strict(spec.goal) or re.search('不补镜|仅用|只用|指定|多款|对比|合集|仅限|只限|不补充',spec.goal)
    if not locked and all(i.get('video') for _,i in filled):
        filled.sort(key=lambda pair:(LEVELS.index(pair[1]['admission']['level']),
                                     not pair[1]['admission']['ranges']))
    if filled[0][1].get('previewCategory'):
        filled=filled[:4]
    if locked:
        return filled,[]
    allowed={'椰蓉':('椰蓉',),'柿饼':('柿饼',),'小米粥':('小米粥','免炖小米粥','免炖煮小米粥','免煮冲泡小米粥')}
    names=allowed.get(name,())
    subject=re.split(r'[,，。\s]',spec.goal.strip())[0]
    if (category not in names or subject not in names or
            re.search('口味|原味|红枣|南瓜|夹心|夹核桃|加糖|无糖|黑米|玉米|八宝|低糖|散装|独立装|礼盒|指定',spec.goal)
            or not all(i.get('video') for _,i in filled)):
        return filled,[]
    group=library.product_group(filled[0][1])
    if any(library.product_group(i)!=group for _,i in filled):
        return filled,[]
    if len(filled)>=spec.limit or sum(i['admission']['level']==LEVELS[0] for _,i in filled)>=2:
        return filled,[]
    existing={i['id'] for _,i in filled}
    candidates=[]
    rejected=Counter()
    for score,r in ranked:
        key=r['id']
        if (key in existing or len(re.findall('同款[:：]',r.get('tags','')))>1 or not r.get('video') or r.get('archived') or not library.licensed(r)
                or library.product_group(r)!=group or re.search('不补镜|禁止使用|不可用|未授权|禁用|授权到期',r.get('tags',''))):
            continue
        if spec.group and spec.group.casefold() not in ' '.join([r.get('tags',''),r['name'],r.get('visual',''),*library.product_tags(r)]).casefold():
            continue
        info=clip_evidence.cached(key)
        if not info or name not in clip_evidence.transcript(info)+' '+clip_evidence.screen_text(info):
            continue
        if available(r) or scene_tags.conflict(r,spec.goal):
            rejected['不可用或不符合限制']+=1
            continue
        reason=clue(r,name,info,spec.goal)
        if not reason:
            rejected['线索不足或品类款式不同']+=1
            continue
        if used.get(key):
            rejected['已有送审记录']+=1
            continue
        quality=intake_quality.frames(r)
        if quality.get('count',0)<3 or quality['soft']>=2 or quality['similar']>=quality['count']-1:
            rejected['画质需复核']+=1
            continue
        card=smart_pick.assess(r,info,target,refs.get(key,()))
        if card['clear']<2:
            rejected['缺少未使用的干净画面']+=1
            continue
        entry=grade(r,info,target,(),refs.get(key,()),problem='',quality=quality)
        entry.update(level=LEVELS[1],reason=reason)
        card.update(supplement=reason,trialOnly=True)
        item=dict(r,selection=card,usage=library.usage(r),admission=entry,supplement=reason)
        existing.add(key)
        candidates.append((score,item))
    candidates.sort(key=lambda x:(-x[1]['selection']['adjacent'],-x[0]))
    messages=[f'补选排除 · {r} {n} 份' for r,n in rejected.items()]
    return filled+candidates[:min(2,spec.limit-len(filled))],messages

def mark(pool,files,target):
    """Only promote checks tied to the active server-side search and exact slot IDs."""
    import flowtrace,reel_guard
    run=flowtrace.current.get()
    if not run or not target:
        return
    with flowtrace.lock:
        data=flowtrace.runs[run][1]
        extras=(data.get('search') or {}).get('supplements',[])
    if not extras:
        return
    ids={e['id'] for e in extras}
    for r in pool:
        if r.get('assetId') not in ids:
            continue
        r['supplement']=True
        info=clip_evidence.cached(r['assetId'])
        if info and r.get('proof',{}).get('focus')=='椰蓉':
            for f in info.get('screens',[]):
                if r['start']<=f['time']<r['end'] and any(re.search('(?:裹|沾|粘|蘸).{0,4}椰蓉',x['text']) for x in f['lines']):
                    r['coatingAt']=f['time']
    for r in pool:
        if (not r.get('supplement') or r.get('proof',{}).get('focus')!='小米粥'
                or not r.get('visualProof',{}).get('supported') or not reel_guard.stable(r)):
            continue
        previous=next((p for p in pool if p['source']==r['source'] and abs(p['end']-r['start'])<.04
                       and reel_guard.stable(p) and p['length']>=1 and p['takeQuality']['low']>=4
                       and not p.get('verified') and not p.get('allowed') and p.get('toppingCue',0)<=0),None)
        if previous:
            frames=reel_guard.frames_for([previous,r],files,target)
            points=reel_guard.shared_view(frames[2].pixels,frames[3].pixels) if frames else 0
            if (previous['visualProof'].get('margin',-10)>0 and
                    (previous['visualProof'].get('dryMargin') or 0)>=4 and
                    not previous.get('overlay') and '碗' in previous.get('objects',[]) and
                    '碗' in r.get('objects',[])):
                # Silent context only. A bowl on both sides of a cut does not establish identity.
                r['bowlContext']=previous['anchor']
            if points:
                r['previousContext']=previous['anchor']
                r['visualProof']['matchedPoints']=points


def pick(pool,goal):
    """Compose a short evidence sequence before falling back to normal ranking."""
    import reel_guard as rg,visual_proof as vp
    if (not pool or not all(r.get('guarded') for r in pool) or not any(r.get('supplement') for r in pool)
            or re.search(r'\d\s*(秒|分)|指定|加水|注水|教程|完整步骤|多款|对比',goal)):
        return
    topic=pool[0]['visualProof']['topic']
    candidates=[r for r in pool if rg.stable(r) and not r.get('submittedFraction') and not r.get('freshChecks')
                and r.get('length',0)>=1 and not r.get('verified') and r.get('toppingCue',0)<=0]
    base=[r for r in candidates if not r.get('supplement') and vp.supports(r,topic) and r['takeQuality']['low']>=4]
    if not base:
        return
    for source in sorted({r['source'] for r in candidates if r.get('supplement')}):
        fresh=sorted([r for r in candidates if r['source']==source and r['trialFraction']<=.15],key=lambda r:r['anchor'])
        details=[r for r in fresh if vp.supports(r,topic)]
        if topic=='裹料展示':
            for coat in fresh:
                if not coat.get('coatingAt') or '碗' not in coat.get('objects',[]):
                    continue
                cut=next((r for r in fresh if abs(r['end']-coat['start'])<.05 and
                          set(r['actions']).intersection(('切开','切片'))),None)
                end=next((r for r in details if abs(r['start']-coat['end'])<.05 and r['length']>=1.4),None)
                if cut and end:
                    front=max(base,key=lambda r:r['takeQuality']['low'])
                    return [front,cut,coat,end]
        if topic=='切面状态':
            old=[r for r in base if vp.persimmon_detail(r) and r['length']>=2]
            fruit=[r for r in details if vp.persimmon_detail(r) and r['length']>=2]
            if len(fruit)>=2 and old and len(details)>=3 and details[0]['anchor']<fruit[0]['anchor']:
                return [max(old,key=lambda r:r['takeQuality']['low']),details[0],fruit[0],fruit[-1]]
        if topic=='冲泡变化':
            first=[r for r in base if r['length']>=2 and r['takeQuality']['low']>=4 and not r.get('pouring')]
            for close in details:
                context=next((c for c in fresh if c['anchor']==close.get('previousContext',close.get('bowlContext'))),None)
                result=next((c for c in details if c['anchor']>close['anchor'] and c['length']>=2 and c['takeQuality']['low']>=4),None)
                if context and result and first:
                    return [min(first,key=lambda r:r['coverZoom']),context,close,result]


def arrange(rows,topic):
    if len(rows)!=4 or not all(r.get('guarded') for r in rows):
        return
    old=[r for r in rows if not r.get('supplement')]
    fresh=sorted((r for r in rows if r.get('supplement')),key=lambda r:r['anchor'])
    if len(old)!=1 or len({r['source'] for r in fresh})!=1:
        return
    if (topic=='裹料展示' and fresh[1].get('coatingAt') or topic=='切面状态' or
            topic=='冲泡变化' and fresh[1].get('previousContext',fresh[1].get('bowlContext'))==fresh[0]['anchor']):
        return old+fresh
