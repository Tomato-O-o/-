"""Local shot selection and review. All thresholds are editorial heuristics."""
import hashlib
import json
import logging
import math
import re
from collections import Counter
from difflib import SequenceMatcher

import engine
import flowtrace
import quality
import take_quality
from engine import cv2, np
from planner import Edit, Shot, Framing, instructions, boundaries, FPS


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def signature(gray):
    small=cv2.resize(gray,(9,8),interpolation=cv2.INTER_AREA)
    return np.packbits(small[:,1:]>small[:,:-1]).tobytes().hex()


def similar(a,b):
    return bool(a and b and (int(a,16)^int(b,16)).bit_count()<=5)


def inventory(files,frames,windows,labels,evidence,goal,*,target=None,canonical_product='',product_form=''):
    import selling,guanghe,matching,library
    items=selling.catalog(frames,labels,evidence,guanghe.product_name(evidence),library.target_category(goal))
    import intent,scene_tags,shot_index,video_index
    vec=shot_index.encode([f.pixels for f in frames])
    rank=(video_index.text_vectors([library.product_text(goal)[:60]])@vec.T*100)[0]
    cues=scene_tags.describe(vec)
    keys={i:digest(files[i]) for i in {f.index for f in frames}}
    pool=[]
    sizes={}
    groups=set()
    entries={}
    materials={}
    for slot,key in keys.items():
        try:
            item=library.entry(key,True)
        except ValueError:
            item={}
        if item.get('archived') or intent.DENIED.search(item.get('tags','')):
            raise ValueError('素材已移出或限制使用。')
        if (intent.strict(goal) or intent.LICENSE.search(goal)) and not library.licensed(item):
            raise ValueError('未匹配到已授权同款，请核对货号。')
        materials[slot]=item
        groups.add(library.editing_group(item, goal))
        entries[slot]=(scene_tags.segments(item),scene_tags.conflict(item,goal),scene_tags.windows(item,goal))
    intent.verify_group(goal,groups)
    import editorial
    profiles,screens=editorial.analyze(files,frames,materials,keys,goal,
                                        canonical_product=canonical_product,product_form=product_form)
    for j,f in enumerate(frames):
        rows,excluded,spans=entries[f.index]
        allowed=None
        if spans is not None:
            allowed=next((s for s in spans if f.anchor is not None and s['start']<=f.anchor<s['end']),None)
            if not allowed or min(allowed['end'],f.end)-max(allowed['start'],f.begin)<.8:
                continue
        objects,actions=cues[j]
        if f.anchor is not None:
            for row in rows:
                if (row.get('manual') or row.get('checked')) and row['start']<=f.anchor<row['end']:
                    objects,actions=row['objects'],row['actions']
                    break
        if excluded or intent.violates(goal,objects+actions,' '.join(objects+actions)+' '+(getattr(f,'caption','') or '')):
            continue
        notes={}
        if f.index in profiles:
            if profiles[f.index]['reason']:
                continue
            evidence_frames=editorial.candidate_screens(f,files[f.index],screens[f.index])
            notes=editorial.annotate(f,objects,actions,rows,profiles[f.index],evidence_frames)
            if notes['promo']:
                continue
        gray=cv2.cvtColor(f.pixels,cv2.COLOR_RGB2GRAY)
        core=gray[28:-28,16:-16]
        score=float(np.mean(abs(cv2.Laplacian(core,cv2.CV_32F))))
        crop=windows.get(f.index)
        if f.anchor is not None:
            crop=Framing(top=f.safe_top,bottom=f.safe_bottom)
            if target:
                if f.index not in sizes:
                    sizes[f.index]=engine.video_info(files[f.index])[:2]
                width,height=sizes[f.index]
                available=height*(crop.bottom-crop.top)
                notes['cropCost']=round(engine.framing_cost(width,available,target)+2*(1-available/height),3)
                notes['coverZoom']=round(max(target[0]/width,target[1]/available),2)
        pool.append(dict(id=j+1,source=f.index,assetId=keys[f.index],anchor=f.anchor,
            objects=objects,actions=actions,allowed=allowed,
            start=round(f.begin,3),end=round(f.end,3),length=round(min(allowed['end'],f.end)-max(allowed['start'],f.begin) if allowed else f.length,3),
            crop=crop.model_dump() if crop else None,description=items[j+1][2],tags=items[j+1][3],
            movement=round(float(f.action.strength),3) if f.action else 0,
            texture=round(score,2),match=round(float(rank[j]-max(rank)),2),fingerprint=signature(core),**notes))
    if profiles and pool:
        pool=editorial.coherent(pool)
        editorial.prioritize(pool,frames)
        import visual_proof
        visual_proof.confirm_porridge(pool,files)
        take_quality.annotate(pool,files,sizes,target,suspect_borders)
    if profiles and not pool:
        raise ValueError('没有符合要求的有效镜头。请核对排除项、原片文字和实拍范围，补充无广告的清晰片段。')
    if not pool and intent.restrictions(goal):
        raise ValueError('没有避开排除项的可靠镜头，请换一组实拍。')
    flowtrace.record('候选画质与动作',f'{len(pool)} 个候选 · {len(keys)} 份素材，按清晰度、动作和目标匹配度选镜',
                     inventory=pool,materialKeys=keys)
    return pool


def preference(row):
    import editorial
    return (editorial.weight(row)-row.get('cropCost',0)+min(row['texture'],18)*.35 + row['movement']*6 + max(-12,row['match'])*.45
            +min(row['length'],2)*1.3 - (3 if '上下有字' in row['description'] else 0)
            -18*row.get('submittedFraction',0)+take_quality.bonus(row))


def rank_pool(pool,avoid,limit,variant):
    import visual_proof
    selected=[]
    used=Counter()
    categories=set()
    while len(selected)<limit:
        options=[]
        for row in pool:
            if row['anchor'] is None or row['length']<.75 or row['texture']<1.2:
                continue
            if any(similar(row['fingerprint'],s['fingerprint']) for s in selected):
                continue
            key=row['assetId']
            score=preference(row)-used[key]*3-(4 if row['description'] in categories else 0)
            score-=sum(15 for a in avoid if a.get('assetId')==key and
                       a.get('inPoint',-1)<=row['anchor']<=a.get('outPoint',-1))
            if not selected:
                if variant%3==0:
                    score+=row['movement']*5
                elif variant%3==1:
                    score+=4 if re.search('特写|细节|手指|包装',row['description']) else 0
                else:
                    score+=4 if re.search('成品|使用|展示|出锅',row['description']) else 0
            options.append((score,row))
        if not options:
            break
        # Compare resolution only inside the winning subject and visual topic.
        # Leave room for a second source instead of solving zoom by repeating one video.
        pick=max(options,key=lambda pair:pair[0])[1]
        topic=pick.get('visualProof',{}).get('topic')
        if topic and pick.get('coverZoom',0)>1.55:
            clear=[(score,row) for score,row in options
                   if row.get('coverZoom',99)<=1.55 and visual_proof.supports(row,topic)
                   and row['proof'].get('focus')==pick['proof'].get('focus')
                   and used[row['assetId']]<max(1,limit*2//3)
                   and not row['proof'].get('caution')
                   and not any(a.get('assetId')==row['assetId'] and
                               a.get('inPoint',-1)<=row['anchor']<=a.get('outPoint',-1) for a in avoid)]
            if clear:
                pick=max(clear,key=lambda pair:pair[0])[1]
        selected.append(pick)
        used[pick['assetId']]+=1
        categories.add(pick['description'])
    if selected:
        # Keep each camera's actions chronological after the opening shot.
        tail=sorted(selected[1:],key=lambda row:(row['source'],row['anchor']))
        if len({row['assetId'] for row in selected})>=3:
            del selected[1:]
            while tail:
                remaining=Counter(row['assetId'] for row in tail)
                index=min(range(len(tail)),key=lambda i:(
                    tail[i]['assetId']==selected[-1]['assetId'],-remaining[tail[i]['assetId']]))
                selected.append(tail.pop(index))
        else:
            selected[1:]=tail
    else:
        selected=sorted(pool,key=preference,reverse=True)[:min(4,limit)]
    return selected


def detail_pool(pool,goal):
    from guanghe_check import clean_candidates
    from smart_pick import focus_pool
    import product_story
    import reel_guard
    base=[r for r in pool if not r.get('freshChecks')] or pool
    chosen=product_story.detail_pool(focus_pool(clean_candidates(base,goal),goal),goal)
    return reel_guard.guided(pool,chosen,goal)


def local_shots(rows,goal,lines,variant):
    import story
    import editorial
    grounded=not lines and any(r.get('proof') for r in rows)
    if grounded:
        rows=editorial.arrange(rows,variant)
        script=editorial.script(rows,goal,variant)
    else:
        rows=rows if lines else story.arrange(rows)
        script=lines or story.captions(rows,goal,variant)
    shots=[]
    for i,row in enumerate(rows):
        caption=script[i] if i<len(script) else ''
        duration=min(2.3,max(.8,row['length']*.92)) if row['anchor'] is not None else 1.5
        role='开场' if i==0 else '结果' if i==len(rows)-1 else '实拍过程'
        if grounded and row.get('proof'):
            if caption:
                duration=min(max(duration,len(caption)*.22+.25),row['length']*1.20,3.6)
            if row.get('takeQuality'):
                duration=min(duration,row['length']*.98)
                if i==len(rows)-1 and caption:
                    duration=min(row['length'],max(duration,len(caption)*.25+.42))
            if row.get('takeQuality'):
                import product_story
                duration=product_story.preview_length(row,goal,duration)
            if i and caption:
                role='展示细节' if row['proof']['feature'] else '实际用法'
            elif not i:
                role='开场 · '+(row['proof']['feature'] or '实拍')
        shots.append(Shot(source=row['source'],anchor=row['anchor'],text=caption,clip_range=row.get('allowed'),
                          query=row['description'][:100],purpose=role,
                          duration=max(1,round(duration)),pace=round(FPS*duration),
                          framing=Framing(**row['crop']) if row['crop'] else None))
    return shots


def cooking_sequence(pool,goal):
    """Link ingredient detail to a continuous cooking take, only with matching action cues."""
    import intent
    if not intent.requested('炒蛋',goal) or intent.restrictions(goal):
        return []
    for reel in sorted({r['source'] for r in pool}):
        rows=[r for r in pool if r['source']==reel and r['anchor'] is not None and r['texture']>2]
        def after(previous,tag):
            return next((r for r in rows if (not previous or r['anchor']>previous['anchor'])
                         and all(t in r['tags'].split('/') for t in tag)),None)
        first=after(None,['鸡蛋','倒入'])
        add=after(first,['倒入'])
        if add and '辣椒' in add['tags']:
            add=after(add,['倒入'])
        back=after(add,['鸡蛋','倒入'])
        finish=after(back,['出锅'])
        if not all([first,add,back,finish]):
            continue
        intro=next((r for r in rows if r['anchor']>finish['anchor'] and '炒锅' in r['description']),None)
        details=[r for r in pool if r['source']!=reel and r['anchor'] is not None and
                 r['texture']>=4 and re.search('清洗食材|手指捏着|干货原料',r['description']+r['tags'])]
        if not intro or len(details)<2:
            continue
        close=next((r for r in details if '手指' in r['description']),details[0])
        prep=max((r for r in details if r!=close and r['length']>=1.3),key=preference,default=None)
        if not prep:
            continue
        name='地皮菜' if '地皮菜' in goal else ''
        steps=[(intro,'成品设问','炒蛋还能加点啥？'),(close,'食材细节',name+'。' if name else ''),
               (prep,'准备食材',''),(first,'鸡蛋下锅','鸡蛋先下锅。'),
               (add,'配菜下锅','再炒'+name+'。' if name else '再炒配菜。'),
               (back,'鸡蛋回锅','鸡蛋回锅，'),(finish,'出锅','翻匀，开饭！')]
        detail=next((r for r in details if r!=close and r!=prep and r['source']==prep['source']
                     and r['anchor']>prep['anchor'] and r['movement']>.25 and r['length']>=1.2
                     and not similar(r['fingerprint'],prep['fingerprint'])),None)
        if detail:
            steps.insert(3,(detail,'食材近看',''))
        result=[]
        for row,role,line in steps:
            shot=local_shots([row],goal,[],0)[0]
            shot.text=line
            shot.purpose=role
            if row==prep or row==detail:
                shot.pace=min(shot.pace,34)
            result.append(shot)
        return result
    return []


def fruit_comparison(brief,pool,goal,spec):
    # Reviewed scene cues are bound to the original file contents, never to a file name.
    from library import KUMQUAT_DARK as dark,KUMQUAT_LIGHT as light,target_category
    if not brief.preview_only or target_category(goal)!='甘草金桔':
        return None
    slots={r['assetId']:r['source'] for r in pool if r.get('anchor') is not None}
    if set(slots)!={dark,light} or re.search('不对比|不要对比|只用一|不裁切|保留全图',goal):
        return None
    explicit=re.search(r'\d\s*秒',goal)
    if explicit and not 8<=spec['seconds']<=12:
        return None
    cues=[
        (dark,2.94,2.1,'掰开深色果干','甘草金桔，怎么挑？'),
        (light,11.98,1.4,'浅色果干落盘','先看外皮。'),
        (dark,6.16,1.1,'深色果皮','喜欢颜色深一点的，'),
        (dark,7.56,1.1,'近看表面',''),
        (light,9.0,1.25,'浅色果皮','还是浅一点的？'),
        (light,14.5,2.45,'浅色果肉','掰开看看里面。'),
        (dark,14.16,1.6,'深色果肉','你会选哪种？'),
    ]
    if not explicit:
        spec['seconds']=11
    if not re.search(r'竖屏|横屏|方形|\d\s*[:：]\s*\d',goal):
        spec['ratio']='3:4'
    shots=[Shot(source=slots[key],anchor=anchor,text=text,query='甘草金桔 · '+role,purpose=role,
                duration=round(seconds),pace=round(FPS*seconds),framing=Framing(top=.16,bottom=.82))
           for key,anchor,seconds,role,text in cues]
    note='按甘草金桔试剪，交替展示两条原片的果皮和果肉。货号和授权待核实，不代表本品。'
    flowtrace.record('本机编排分镜',note,model='本机试剪',quick=True,fixedCopy=True,reviewedSequence=True)
    strategy=dict(product='甘草金桔',buyer='挑选果干的人',problem='两种果干外观有什么不同？',
                  benefit='比较果皮颜色与掰开后的果肉',evidence='两条原片的果皮和果肉特写',
                  missing='同款与授权待核实。若需要鲜果，请重新指定鲜金桔。')
    return dict(edit=Edit(**spec,review=True,shots=shots),strategy=strategy,
                notes=[note],polished=note,match=True)


def fit_generated_script(edit, pool, goal, variant):
    """Budget only automatically written copy, using the timed cut rather than source length."""
    import editorial
    if not edit.subtitles and not edit.voice:
        for shot in edit.shots:
            shot.text = ''
        return
    by_anchor = {(r['source'], r['anchor']): r for r in pool}
    cuts = boundaries(edit)
    rows = [dict(by_anchor[s.source, s.anchor], captionSeconds=(b-a)/FPS - 1/30)
            for s,a,b in zip(edit.shots,cuts,cuts[1:])]
    for shot,line in zip(edit.shots,editorial.script(rows,goal,variant)):
        shot.text = line
    if not any(s.text for s in edit.shots):
        edit.voice = False


def local_plan(brief,pool):
    spec,lines,goal=instructions(brief)
    if not pool:
        raise ValueError('没有可用的商品画面，请补充商品实拍。')
    comparison=fruit_comparison(brief,pool,goal,spec) if not lines else None
    if comparison:
        return comparison
    usable=pool if lines else detail_pool(pool,goal)
    if len(usable)<len(pool):
        flowtrace.record('优先干净近景',f'从 {len(pool)} 个候选保留 {len(usable)} 个，减少贴字、失焦及与卖点无关的过场')
    rows=rank_pool(usable,[],min(12,max(3,round(spec['seconds']/1.8))),0)
    if len(lines)>len(rows) or any(len(x)>36 for x in lines):
        raise ValueError('可用镜头不足或单句超过36字，请减少指定台词或补充实拍。')
    cooking=cooking_sequence(pool,goal) if not lines and spec['seconds']>=9 else []
    shots=cooking or local_shots(rows,goal,lines,0)
    if not re.search(r'\d\s*秒',goal):
        spec['seconds']=max(5,min(spec['seconds'],round(sum(s.pace for s in shots)/FPS)))
    spec['voice']=spec['voice'] and any(s.text for s in shots)
    note='优先用相关、清晰且有动作的画面开场，同一段过程保持原有顺序。'
    if cooking:
        note='成品设问，插入食材原貌和准备过程，再用同一口锅的实拍串起下锅、回锅和出锅。'
        flowtrace.record('核对卖点证据','已找到鸡蛋下锅、配菜、回锅和出锅的连续动作')
    flowtrace.record('本机编排分镜',note,model='本机选镜',quick=True,fixedCopy=bool(lines),recipe=bool(cooking))
    strategy=dict(product=goal[:48],buyer='按目标匹配',problem='商品实际使用起来怎么样？',
                  benefit=' · '.join(s.text for s in shots if s.text)[:100],evidence=f'从 {len(pool)} 段中选择 {len(shots)} 镜',missing='')
    edit=Edit(**spec,review=True,shots=shots)
    if not lines and not cooking and any(r.get('proof') for r in pool):
        import editorial
        fit_generated_script(edit,pool,goal,0)
        shots=edit.shots
        strategy=editorial.strategy(pool,shots,goal)
        note=strategy['benefit']+' · '+strategy['evidence']
        flowtrace.record('核对卖点与原片',note,editorialPlan=True)
    return dict(edit=edit,strategy=strategy,
                notes=[note],polished=note,match=True)


def covered(start,end,spans):
    cursor=start
    size=0
    for a,b in sorted(spans):
        size+=max(0,min(end,b)-max(a,cursor))
        cursor=max(cursor,b)
    return size/max(.001,end-start)


def overlap(current,previous):
    common=total=0
    for row in current:
        seconds=row['end']-row['start']
        total+=seconds
        same=[s for s in previous if row.get('assetId') and s.get('assetId')==row['assetId']]
        if row.get('fingerprint') and any(similar(row['fingerprint'],s.get('fingerprint')) for s in previous):
            common+=seconds
        elif row['type']=='图片' and same:
            common+=seconds
        elif 'inPoint' in row:
            common+=seconds*covered(row['inPoint'],row['outPoint'],
                            [(s['inPoint'],s['outPoint']) for s in same if 'outPoint' in s and 'inPoint' in s])
    return round(common/max(.001,total)*100,1)


def transcript(shots):
    return re.sub(r'[\W_]+','',''.join(s.get('text','') for s in shots))


def legacy_samples(movie):
    # Read-only legacy exports: retain only small visual hashes in a separate cache.
    directory=movie.parent/'.review-cache'
    stat=movie.stat()
    stamp=[stat.st_size,stat.st_mtime_ns]
    index=directory/(movie.stem+'.json')
    cached=flowtrace.read(index) or {}
    if cached.get('stamp')==stamp and isinstance(cached.get('frames'),list):
        return cached['frames']
    raw=engine.ff(*engine.source(movie),'-t','60','-an','-vf','fps=3,scale=224:224,format=gray',
                  '-f','rawvideo','pipe:1')
    frames=np.frombuffer(raw,np.uint8).reshape(-1,224,224)
    data=[dict(fingerprint=signature(frame[48:170,24:-24])) for frame in frames]
    directory.mkdir(exist_ok=True)
    flowtrace.save(index,dict(stamp=stamp,frames=data))
    return data


def history(folder):
    import guanghe_check
    past=folder_history(folder)
    for other in guanghe_check.related_folders(folder):
        past.extend(folder_history(other,submitted_only=True))
    return past


def folder_history(folder,*,submitted_only=False):
    past=[]
    candidates=(p.with_suffix('').with_suffix('.mp4') for p in folder.glob('成片-*.platform.json')) if submitted_only else folder.glob('成片-*.mp4')
    for movie in sorted(candidates,reverse=True):
        if not re.fullmatch(r'成片-\d{8}-\d{6}-[a-f0-9]{32}\.mp4',movie.name):
            continue
        path=movie.with_suffix('.sources.json')
        try:
            decision=flowtrace.read(movie.with_suffix('.platform.json')) or {}
            if not isinstance(decision,dict):
                decision={}
            if submitted_only and (not movie.is_file() or
                    (decision.get('state') not in ('通过','驳回','审核中') and decision.get('firstDecision') not in ('通过','驳回'))):
                continue
            data=json.loads(path.read_text('utf8')) if path.is_file() else []
            if not isinstance(data,list) or not all(isinstance(x,dict) for x in data):
                data=[]
            for row in data:
                fp=row.get('fingerprint')
                if fp and (not isinstance(fp,str) or not re.fullmatch(r'[0-9A-Fa-f]{1,16}',fp)):
                    row.pop('fingerprint',None)
                if not all(type(row.get(key)) in (int,float) and 0<=row[key]<math.inf
                           for key in ('inPoint','outPoint')) or row['inPoint']>=row['outPoint']:
                    row.pop('inPoint',None)
                    row.pop('outPoint',None)
            if not submitted_only and not any('fingerprint' in x for x in data):
                data=data+legacy_samples(movie)
            if not any('assetId' in x or 'fingerprint' in x for x in data):
                continue
            record=flowtrace.read(movie.with_suffix('.workflow.json')) or {}
            script=record.get('export') if isinstance(record,dict) else None
            if not isinstance(script,list) or not all(isinstance(x,dict) and isinstance(x.get('text',''),str) for x in script):
                script=[]
            if decision.get('state')=='驳回' or decision.get('firstDecision')=='驳回':
                data[0]=dict(data[0],previouslyRejected=True)
            past.append((movie.name,data,transcript(script)))
        except (OSError,ValueError):
            logging.warning('无法读取部分历史抽样，已从可比记录数中排除')
            continue
    return past


def exposure(sources):
    by_file=Counter()
    total=0
    for row in sources:
        seconds=row.get('end',0)-row.get('start',0)
        total+=seconds
        if row['type']=='视频' and row.get('assetId'):
            by_file[row['assetId']]+=seconds
    if not by_file or total<=0:
        return {}
    key,duration=by_file.most_common(1)[0]
    name=next(row.get('name','未命名原片') for row in sources if row.get('assetId')==key)
    return dict(lead=name,share=round(duration*100/total,1),videos=len(by_file))


def assessment(sources,shots,past,review='',fps=None):
    data=exposure(sources)
    problems=[]
    warnings=[]
    match=0
    nearest=''
    copy=transcript(shots)
    same_copy=0
    rejected_match=0
    for filename,other,script in past:
        fraction=overlap(sources,other)
        if other and other[0].get('previouslyRejected'):
            rejected_match=max(rejected_match,fraction)
        if fraction>match:
            nearest=filename
            match=fraction
        if len(copy)>=14 and len(script)>=14:
            same_copy=max(same_copy,round(100*SequenceMatcher(None,copy,script,autojunk=False).ratio()))
    data.update(overlap=match,nearest=nearest,history=len(past),copy=same_copy,fps=fps,
                protected=sum(bool(s.get('picture',{}).get('protected')) for s in sources),
                fullFrame=sum(s.get('picture',{}).get('fit')=='cover' for s in sources))
    within=0
    for i,row in enumerate(sources):
        if overlap([row],sources[:i])>=70:
            within+=row['end']-row['start']
    data['internal']=round(100*within/max(.001,sum(s['end']-s['start'] for s in sources)),1)
    if len(shots)>=5 and sum(bool(s.get('text')) for s in shots)==1:
        warnings.append('只有一句解说，建议为过程或结果补充文字。')
    if data['internal']>=20:
        problems.append('同片多次复用了相同画面，请补充不同动作。')
    if not data.get('videos'):
        problems.append('没有可用实拍视频，请补充同款使用过程。')
    elif data['share']>75:
        problems.append(f'单一原片占 {data["share"]}%，请补充不同角度的同款实拍。')
    if any(s.get('identity')=='同类示意' for s in sources):
        problems.append('存在未确认同款的库内素材，请核对货号。')
    elif any(s.get('previewOnly') for s in sources):
        problems.append('本次为试剪，核实同款与授权后请重新选材。')
    if any(s.get('conflict') for s in sources):
        problems.append('库内货号或授权标签冲突，请核对后重选。')
    if any(not s.get('licensed') for s in sources):
        problems.append('使用授权未确认，请核对本次输入或素材库标签。')
    if rejected_match>=35:
        problems.append(f'与已登记驳回的成片重叠 {rejected_match}%，请核对驳回原因并更换取材。')
    if match>=55:
        problems.append(f'与已有成片约 {match}% 的时段重复，请补充新动作或不同实拍。')
    if same_copy>=85:
        problems.append('已有高度相似的口播或字幕，请更换讲解角度。')
    if '实拍动作不足' in review or '静止' in review or '建议核对' in review:
        problems.append(review)
    for i,row in enumerate(sources,1):
        picture=row.get('picture',{})
        if picture and min(picture['width'],picture['height'])<540:
            problems.append(f'第{i}镜原片短边不足 540 像素，请换清晰素材。')
        if row.get('borderCheck'):
            problems.append(f"第{i}镜{row['borderCheck']}疑似有固定补边，请检查原片或更换镜头。")
        if picture.get('visibleFraction',1)<.55:
            warnings.append(f'第{i}镜全屏裁去较多画面，请核对主体是否完整。')
        if picture.get('zoom',1)>1.55:
            problems.append(f'第{i}镜放大过多，建议换高清原片。')
        if row.get('texture',10)<1.2:
            problems.append(f'第{i}镜中心细节过少，可能模糊或被遮挡。')
        if row.get('outPoint') and (row['outPoint']-row['inPoint'])/max(.01,row.get('speed',1))+.32<row['end']-row['start']:
            problems.append(f'第{i}镜动作长度不足，片尾可能停帧。')
    if not any(s.get('text','').strip() for s in shots):
        warnings.append('没有讲解文案，请核对画面是否提供足够的商品信息。')
    if not past:
        warnings.append('没有可比对的历史取材记录。')
    data.update(problems=problems,warnings=warnings,rejectedOverlap=rejected_match)
    return data



def detail_story(pool,goal):
    """Switch from process to ingredient identification when both forms are available."""
    dry=next((r for r in pool if '干货原料' in r['tags'] and r['anchor'] is not None),None)
    if not dry:
        return []
    detail=[r for r in pool if r['source']==dry['source'] and r['anchor'] is not None
            and '局部细节' in r['description'] and abs(r['anchor']-dry['anchor'])<4 and r['texture']>=4]
    if len(detail)<2:
        return []
    for source in sorted({r['source'] for r in pool}-{dry['source']}):
        reel=[r for r in pool if r['source']==source and r['anchor'] is not None]
        eggs=[r for r in reel if '炒鸡蛋' in r['description']]
        peppers=next((r for r in reel if '辣椒' in r['tags'] and '炒锅' in r['description']),None)
        pan=next((r for r in reel if '热炒' in r['tags'] and '鸡蛋' not in r['tags']),None)
        finish=next((r for r in reel if '出锅' in r['tags']),None)
        end=next((r for r in reel if '拌饭' in r['tags'] and '炒蛋' in r['description']),None)
        if not eggs or not peppers or not pan or not finish or not end:
            continue
        if not eggs[-1]['anchor']<peppers['anchor']<pan['anchor']<finish['anchor']<end['anchor']:
            continue
        mix=next((r for r in reversed(reel) if pan['anchor']<r['anchor']<finish['anchor'] and
                  r['length']>1.6 and '鸡蛋' not in r['tags']),None)
        if not mix:
            continue
        name='地皮菜' if '地皮菜' in goal else '它'
        steps=[(dry,'干货原貌','认得这把干菜吗？'),(detail[-1],'干货细节',''),
               (detail[0],'食材近看','这是地皮菜。' if name!='它' else ''),
               (eggs[-1],'搭配鸡蛋','配上炒蛋，'),(peppers,'辣椒下锅','再加点辣椒。'),
               (pan,'食材热炒',name+'下锅，'),(mix,'混合效果','和鸡蛋一起炒。'),
               (end,'出锅装盘','拌不拌饭？')]
        shots=[]
        for row,role,line in steps:
            shot=local_shots([row],goal,[],0)[0]
            shot.text=line
            shot.purpose=role
            shot.pace=min(shot.pace,42 if row!=detail[0] else 52)
            shots.append(shot)
        return shots
    return []


def alternatives(base,trace,pool,avoid,number):
    edit=base.model_copy(deep=True)
    if trace.get('recipe') and number==1:
        story=detail_story(pool,trace['goal'])
        if story:
            edit.shots=story
            return edit
    if trace.get('quick') and not trace.get('fixedCopy') and not trace.get('recipe'):
        rows=rank_pool(detail_pool(pool,trace.get('goal','')),avoid,len(base.shots),number)
        edit.shots=local_shots(rows,trace.get('goal',''),[],number)
        if trace.get('editorialPlan') and any(r.get('proof') for r in rows):
            fit_generated_script(edit,rows,trace.get('goal',''),number)
        return edit
    # Keep the original script. Only replace a take if the shot label and
    # all action cues match, without changing the order of cooking steps.
    used=set()
    selected=Counter()
    for shot in edit.shots:
        if shot.anchor is None or shot.model_clip or (trace.get('recipe') and shot.purpose not in ('食材细节','准备食材')):
            continue
        source=min((r for r in pool if r['source']==shot.source and r['anchor'] is not None),
                   key=lambda r:abs(shot.anchor-r['anchor']),default=None)
        if not source:
            continue
        def cues(row):
            return set(row['tags'].split('/'))-{'','动作较小','动作明显'}
        def merit(row):
            cost=12*sum(1 for s in avoid if row['assetId']==s.get('assetId') and
                        s.get('inPoint',-1)<=row['anchor']<=s.get('outPoint',-1))
            return preference(row)-cost-4*selected[row['source']]
        choices=[r for r in pool if r['anchor'] is not None and r['id'] not in used
                 and r['description']==source['description'] and r['length']>=shot.duration*.9
                 and cues(r)==cues(source) and (cues(source) or r['source']==shot.source)
                 and r['texture']>=1.2]
        if choices:
            take=max(choices,key=merit)
            used.add(take['id'])
            if take!=source:
                shot.source=take['source']
                shot.anchor=take['anchor']
                from planner import ClipRange
                shot.clip_range=ClipRange(**take['allowed']) if take.get('allowed') else None
                shot.framing=Framing(**take['crop']) if take['crop'] else None
                shot.aim=[]
        selected[shot.source]+=1
    return edit


def material_rows(edit,assets,files,trace):
    sources=[dict(assets[shot.source],slot=shot.source,anchor=shot.anchor) for shot in edit.shots]
    common={c['source'] for c in trace.get('commonSources',[])}
    if common:
        for row,shot in zip(sources,edit.shots):
            if shot.source in common:
                if not shot.clip_range:
                    raise ValueError('缺少通用片段的时间范围')
                row.update(commonAction=shot.query,allowedRange=shot.clip_range.model_dump())
    quality.identify(sources,files)
    for row,shot in zip(sources,edit.shots):
        if trace.get('previewOnly'):
            row['previewOnly']=True
        if (edit.confirmed_inputs and not row.get('commonAction') and not trace.get('previewOnly')
                and shot.source<len(trace.get('inputs',[])) and
                not trace.get('search') and not row.get('conflict')):
            row['licensed']=True
            row['confirmation']='本次手动确认'
            if row['identity']=='同类示意':
                row['identity']='本次确认同款'
        shot.illustration=row.get('identity')=='同类示意' or bool(row.get('commonAction'))
    return sources


def bind_times(sources,cuts,windows):
    for row,start,end,window in zip(sources,cuts,cuts[1:],windows):
        row.update(window,start=round(start,3),end=round(end,3))


def estimate(edit,sources):
    cuts=[n/FPS for n in boundaries(edit)]
    windows=[]
    for i,s in enumerate(edit.shots):
        window={}
        if s.anchor is not None:
            length=cuts[i+1]-cuts[i]
            start=max(0,s.anchor-length/2)
            window.update(inPoint=start,outPoint=start+length)
        windows.append(window)
    bind_times(sources,cuts,windows)


def suspect_borders(samples):
    """Check symmetric padding first, then a surviving baked-in band after cropping."""
    frames=np.asarray(samples,np.float32)
    for axis in (1,2):
        profiles=frames if axis==1 else frames.transpose(0,2,1)
        jump=np.abs(np.diff(profiles,axis=1)).mean(axis=2)
        texture=np.abs(np.diff(profiles,axis=2)).mean(axis=2)
        extent=profiles.shape[1]
        centre=texture[:,extent*2//5:extent*3//5].mean(axis=1)
        for edge in range(extent//16,extent*2//5):
            seams=np.minimum(jump[:,edge-1],jump[:,-edge])
            outer=np.maximum(texture[:,:edge-2].mean(axis=1),texture[:,-edge+2:].mean(axis=1))
            # Compression can soften one seam while the central subject remains very detailed.
            distinct=(seams>np.maximum(10,centre*1.6)) | ((seams>20) & (seams>outer*12))
            if np.all(distinct & (outer<centre*.33) & (centre>2)):
                return '上下' if axis==1 else '左右'
    # A naturally defocused background rarely ends at one abrupt line across the frame.
    for name,view in (('顶部',frames),('底部',frames[:,::-1]),
                      ('左侧',frames.transpose(0,2,1)),('右侧',frames.transpose(0,2,1)[:,::-1])):
        extent=view.shape[1]
        delta=np.abs(np.diff(view,axis=1))
        jump=delta.mean(axis=2)
        texture=np.abs(np.diff(view,axis=2)).mean(axis=2)
        for idx in np.flatnonzero(jump.min(axis=0)>18):
            edge=idx+1
            if not extent//14<=edge<=extent//3:
                continue
            outer=texture[:,:edge-2].mean(axis=1)
            inner=texture[:,edge+1:edge+1+extent//12].mean(axis=1)
            broad=(delta[:,idx]>10).mean(axis=1)>.65
            sharp=jump[:,idx]>4*jump[:,:edge-2].max(axis=1)
            if np.all(broad & sharp & (outer<inner*.25) & (inner>5)):
                return name
    return ''


def inspect_pixels(movie,sources):
    raw=engine.ff('-i',movie,'-an','-vf','fps=4,scale=224:224,format=gray','-f','rawvideo','pipe:1')
    frames=np.frombuffer(raw,np.uint8).reshape(-1,224,224)
    if not len(frames):
        raise ValueError('没有可供画质抽检的视频帧')
    for row in sources:
        a,b=row['start'],row['end']
        full=frames[[min(len(frames)-1,int((a+(b-a)*f)*4)) for f in (.25,.5,.75)]]
        picture=row.get('picture',{})
        if picture.get('fit')=='cover' or picture.get('protected'):
            row['borderCheck']=suspect_borders(full)
        samples=full[:,48:170,24:-24]
        row['fingerprint']=signature(samples[1])
        row['texture']=round(float(np.median([np.mean(abs(cv2.Laplacian(pic,cv2.CV_32F))) for pic in samples])),2)


def candidates(edit,trace,assets,files,past):
    pool=trace.get('inventory') or []
    if any('assetId' not in r or r['source']>=len(files) for r in pool):
        raise ValueError('候选素材不完整，请重新生成分镜。')
    keys={r['source']:r['assetId'] for r in pool}
    if any(digest(files[i])!=key for i,key in keys.items()):
        raise ValueError('素材与规划时的文件不同，请重新选材并生成分镜。')
    for check in trace.get('sourceChecks',[]):
        slot=check['source']
        if slot in keys and check.get('revision') is not None:
            import library
            if library.entry(keys[slot])['revision']!=check['revision']:
                raise ValueError('原片标签或范围已改变，请重新规划。')
    avoid=[row for _,rows,_ in past for row in rows if 'inPoint' in row and row.get('assetId') in keys.values()]
    seen=set()
    for number in range(edit.batch_size+2):
        proposal=edit.model_copy(deep=True) if number==0 else alternatives(edit,trace,pool,avoid,number)
        mark=tuple((s.source,s.anchor,s.text) for s in proposal.shots)
        if mark in seen:
            continue
        seen.add(mark)
        sources=material_rows(proposal,assets,files,trace)
        estimate(proposal,sources)
        avoid.extend(sources)
        yield proposal,sources
        if trace.get('editorialPlan'):
            rejected={(s['assetId'],s['anchor']) for s in sources if s.get('replace')}
            if rejected:
                pool=[r for r in pool if (r['assetId'],r['anchor']) not in rejected]
                if len(pool)<2 or sum(r['length'] for r in pool)*1.30<edit.seconds:
                    break
        if trace.get('reviewedSequence') or not pool or not any(r['anchor'] is not None for r in pool):
            break


def preview_needs_recut(sources, report):
    """Retry a preview for a specific correctable defect, never for its authorization status."""
    if (report.get('overlap', 0) >= 55 or report.get('internal', 0) >= 20
            or report.get('copy', 0) >= 85 or report.get('share', 0) > 75
            or report.get('rejectedOverlap', 0) >= 35):
        return True
    if (report.get('continuity') or {}).get('conflict'):
        return True
    for row in sources:
        if row.get('replace') or row.get('borderCheck') or row.get('texture',10) < 1.2:
            return True
        if (row.get('outPoint') and
                (row['outPoint']-row['inPoint'])/max(.01,row.get('speed',1))+.32 < row['end']-row['start']):
            return True
    return False


def produce(edit,assets,files,tmp,trace,folder,progress,renderer):
    """Plan up to two replacements locally. Rejected videos stay in the job folder."""
    if trace.get('mixes'):
        import remix
        return remix.produce(edit,assets,files,tmp,trace,folder,progress,renderer)
    past=history(folder)
    attempts=[]
    accepted=[]
    preview=None
    reasons=[]
    rendered=0
    last_error=''
    for n,(proposal,sources) in enumerate(candidates(edit,trace,assets,files,past),1):
        shots=flowtrace.storyboard(proposal)
        description='初选' if n==1 else f'重新选镜 {n-1}'
        progress(3,f'{description} · 比对 {len(past)} 条历史和同批记录')
        conflicts=quality.copy_issues(shots,sources)
        if conflicts:
            last_error=conflicts[0]
            attempts.append(description+' · '+last_error)
            continue
        estimated=assessment(sources,shots,past)
        if estimated['problems'] and (accepted or (preview and
                len(estimated['problems'])>=len(preview[2]['inspection']['problems']))):
            reasons=estimated['problems']
            attempts.append(description+' · 预检淘汰 · '+reasons[0])
            continue
        # Resolve every source rectangle before counting or starting this candidate.
        prepared=engine.plan_render(proposal,files)
        stage=tmp/f'take-{n}'
        stage.mkdir()
        movie=stage/'review.mp4'
        rendered+=1
        progress(4,f'{description} · 渲染第 {rendered} 条候选')
        try:
            timing=renderer(proposal,files,stage,movie,progress,prepared=prepared)
        except ValueError as exc:
            if accepted:
                last_error=str(exc)
                attempts.append(description+' · 中止 · '+last_error)
                break
            if not re.search('未检测到有效画面|与导出画面疑似冲突',str(exc)):
                raise
            last_error=str(exc)
            attempts.append(description+' · '+last_error)
            continue
        bind_times(sources,timing['cuts'],timing['windows'])
        progress(98,'抽检画质、历史取材、同批重复与授权')
        inspect_pixels(movie,sources)
        report=assessment(sources,shots,past,timing.get('review',''),timing['fps'])
        import editorial
        editorial.review(movie,sources,shots,trace,proposal,report)
        import reel_guard
        reel_guard.audit(report,shots,sources,trace,folder)
        for row in report.get('editorial',[]):
            if row['replace']:
                sources[row['shot']-1]['replace']=True
        reasons=report['problems']
        report['chosen']=description
        saved=trace
        if trace.get('editorialPlan'):
            saved=dict(trace,plan=shots,strategy={**trace.get('strategy',{}),**editorial.strategy(
                trace['inventory'],proposal.shots,trace['goal'],sources=sources)})
        if report.get('continuity') and trace.get('editorialPlan'):
            stats=report['continuity']
            summary=(f"{stats['identity']} · 新取材 {stats['freshSeconds']} 秒 · 内部试剪累计复用 {stats['reused']}% · "
                     f"清晰候选 {len(stats['clear'])} 镜 · 同源相邻 {len(stats['adjacent'])} 处 · 画面衔接匹配 {len(stats['matched'])} 处。")
            saved['strategy']['missing']=summary+saved['strategy'].get('missing','')
        record=dict(planning=saved,export=shots,inspection=report,review=timing.get('review',''),
                    actualSeconds=timing['seconds'],interpolated=timing.get('interpolated',[]),
                    voiced=timing.get('voiced',False),ratio=proposal.ratio,animated=False)
        timing['sources']=sources
        timing['selectedShots']=[shot.model_dump() for shot in proposal.shots]
        item=(movie,timing,record)
        if not reasons:
            attempts.append(description+' · 本机初检通过')
            accepted.append(item)
            past.insert(0,(f'同批第{len(accepted)}条',sources,transcript(shots)))
            if len(accepted)>=edit.batch_size:
                break
        else:
            attempts.append(description+' · 预览 · '+' '.join(reasons))
            if not preview or len(reasons)<len(preview[2]['inspection']['problems']):
                preview=item
            if (trace.get('previewOnly') and edit.batch_size == 1
                    and not preview_needs_recut(sources, report)):
                attempts.append('已完成仅供预览的实片质检，无需再次渲染')
                break
            if (not report.get('videos') or len({r['assetId'] for r in trace.get('inventory',[]) if r.get('assetId')})<=1 or
                    all('授权' in text or '未确认同款' in text for text in reasons)):

                break
    if not accepted and not preview:
        raise ValueError('未导出，'+(last_error or '没有可用镜头，请补充实拍。'))
    batch=dict(requested=edit.batch_size,accepted=len(accepted),attempts=attempts,rendered=rendered)
    if len(accepted)<edit.batch_size:
        if not accepted and preview:
            reasons=preview[2]['inspection']['problems']
        batch['shortfall']=last_error or '；'.join(reason.rstrip('。') for reason in reasons[:2]) or '缺少可区分的新镜头，未重复导出。'
    return accepted or [preview],batch

