"""Plan distinct local edits. A shared cutaway is never evidence of product identity."""
import re
from collections import defaultdict

import intent
import scene_tags
import flowtrace
import library
from planner import ClipRange, Edit, Framing, Shot, FPS, instructions

DRY='a1441bb4c69db2afe27d381a432ac5e03761e331db1a6147f52793633a816a9d'
WOK='4f8b369b640c5a8d1fdebf8a6e61a573523fb8c29259a351e62238f0f322e41c'
DENY=re.compile('未授权|禁用|禁止使用|授权到期|不可用|不补镜|不通用')
NO_EXTRA=re.compile('只用|仅用|只剪|仅剪|不补|不用素材库|不要补|不使用素材库|只使用|仅限|不要素材库|不从库里|仅同款|只要同款|不要同类|不要通用|不用通用|不加通用')
ACTIONS={'打蛋':'打蛋|蛋液|炒鸡蛋|炒蛋|鸡蛋炒|蒸蛋|鸡蛋饼','炒蛋':'炒鸡蛋|炒蛋|鸡蛋炒',
         '煎蛋':'煎蛋|荷包蛋','切葱':'切葱|葱花','热锅':'热锅|炒菜|翻炒|炒蛋|炒鸡蛋',
         '盛饭':'米饭|拌饭|盛饭|下饭','倒水':'倒水|冲泡','洗菜':'清洗蔬菜|洗菜'}


def matches(action,goal):
    return intent.requested(action,goal)


def scene_ranges(item):
    if item.get('overlay'):
        return
    for row in scene_tags.segments(item):
        if row.get('multi') and not (row.get('checked') or row.get('manual')):
            continue
        if row['end']-row['start']>=1.2:
            for action in row['actions']:
                if action in ('切肉','煮肉','吃肉','吃面','切菜','盛汤','调料展示') and not (
                        row.get('checked') or row.get('manual')):
                    continue
                yield action,row['start'],row['end']


def safe_cue(item,goal,cue):
    name,start,end=cue
    if not matches(name,goal):
        return False
    if not intent.restrictions(goal):
        return True
    for row in scene_tags.segments(item):
        if row['end']>start and row['start']<end:
            labels=row['objects']+row['actions']
            if intent.violates(goal,labels,' '.join(labels)):
                return False
    return True


def supplements(brief,pool,files,limit):
    if not (brief.common_shots and brief.fill_from_library) or len(files)>=24 or NO_EXTRA.search(brief.prompt) or intent.strict(brief.prompt):
        return []
    keys={r['assetId'] for r in pool}
    space=limit-sum(path.stat().st_size for path in files)
    choices=[]
    for item in library.catalog():
        tags=item.get('tags','')
        if (item['id'] in keys or item['archived'] or not item['video'] or item['bytes']>space
                or DENY.search(tags) or intent.DENIED.search(tags) or intent.LICENSE.search(brief.prompt) and not library.licensed(item)):
            continue
        cues=[c for c in library.common_ranges(item) if safe_cue(item,brief.prompt,c)]
        marked=bool(cues)
        if not cues and library.licensed(item) and not library.common_ranges(item):
            cues=[c for c in scene_ranges(item) if safe_cue(item,brief.prompt,c)]
        if not cues:
            continue
        score=(library.licensed(item),marked,'通用:' in tags or '通用：' in tags,len(set(c[0] for c in cues)),len(cues))
        choices.append((score,item,cues))
    picked=[]
    for _,item,cues in sorted(choices,key=lambda x:x[0],reverse=True):
        if len(picked)+len(files)>=24 or len(picked)>=brief.mix_count:
            break
        if item['bytes']>space:
            continue
        try:
            if library.source(item['id']).is_file():
                picked.append(dict(item=item,cues=cues,detected=not bool(library.common_ranges(item)),slot=len(files)+len(picked)))
                space-=item['bytes']
                if sum(len(p['cues']) for p in picked)>=brief.mix_count:
                    break
        except ValueError:
            continue
    return picked


def insert_shared(shared,index):
    action,start,end=shared['cues'][index%len(shared['cues'])]
    seconds=min(1.65,(end-start)*.92)
    crop=Framing(top=.17,bottom=.99) if shared['item']['id']==library.EGGS else None
    return Shot(source=shared['slot'],anchor=(start+end)/2,clip_range=ClipRange(start=start,end=end),
                purpose='通用 · '+action,query=action,text='',illustration=True,framing=crop,
                duration=max(1,round(seconds)),pace=round(seconds*FPS))


def recipe_versions(slots,choices,goal):
    # Reviewed cut points. Preserve the actual order inside each cooking sequence.
    if (set(slots)!={DRY,WOK} or not re.search('地皮菜|地木耳',goal)
            or not re.search('炒鸡蛋|炒蛋|鸡蛋炒',goal) or re.search('不加蛋|不要鸡蛋|不要辣|不辣|不吃辣',goal)):
        return []
    recipes=[
        ('猜食材',[
            (WOK,27.85,1.8,'成菜特写','炒蛋里加了什么？'),
            (DRY,35.95,1.95,'干菜近看','一把干地皮菜。'),
            (None,0,1.05,'磕蛋','备好鸡蛋，'),
            (DRY,12.92,1.38,'泡发细节','地皮菜泡开。'),
            (WOK,7.6,1.35,'葱花下锅','炒香葱花，'),
            (DRY,24.86,1.5,'焯水沥干','菜沥干水，'),
            (WOK,17.85,1.95,'鸡蛋回锅','再和鸡蛋炒匀。')]),
        ('先炒蛋再炒菜',[
            (WOK,1.08,1.95,'蛋液入锅','地皮菜炒蛋的顺序，'),
            (None,2,1.0,'炒蛋','鸡蛋炒好先盛出。'),
            (WOK,5.58,1.0,'盛出炒蛋',''),
            (DRY,9.49,.9,'干菜倒入','干菜泡开是这样。'),
            (DRY,12.92,1.38,'泡发细节',''),
            (WOK,10.35,1.4,'炒香辣椒','辣椒炒香，'),
            (DRY,4.18,.95,'食材近看','再下地皮菜。'),
            (WOK,13.58,1.32,'倒入地皮菜',''),
            (WOK,19.32,1.35,'炒匀','加鸡蛋翻炒。')]),
        ('一勺拌饭',[
            (WOK,29.97,1.85,'盛盘','地皮菜炒蛋怎么吃？'),
            (DRY,33.22,1.15,'拌饭细节','拌饭试试。'),
            (DRY,11.15,1.65,'加水浸泡','干菜先泡开。'),
            (None,1,1.05,'打散鸡蛋','鸡蛋打散，'),
            (WOK,2.65,.92,'炒成块','炒成块。'),
            (DRY,30.36,1.08,'成菜近看','地皮菜和鸡蛋，'),
            (WOK,23.11,1.7,'合炒','一起炒匀，'),
            (DRY,31.85,1.1,'浇在米饭上','浇在饭上。')])]
    result=[]
    for n,(title,steps) in enumerate(recipes):
        shared=choices[n%len(choices)] if choices else None
        shots=[]
        for key,point,sec,role,line in steps:
            if key is None:
                if not shared:
                    continue
                shot=insert_shared(shared,point)
                shot.text=line if shared['item']['id']==library.EGGS else ''
            else:
                bounds={'干菜倒入':(9.09,9.88),'泡发细节':(12.23,13.61),'焯水沥干':(24.1,25.62),'干菜近看':(34.85,37.18)}
                clip=ClipRange(start=bounds[role][0],end=bounds[role][1]) if role in bounds else None
                if role=='盛出炒蛋' and (not shared or shared['item']['id']!=library.EGGS):
                    line='先盛出炒蛋。'
                if role=='炒成块' and (not shared or shared['item']['id']!=library.EGGS):
                    line='鸡蛋炒成块。'
                shot=Shot(source=slots[key],anchor=point,query='地皮菜炒蛋 · '+role,purpose=role,
                          text=line,clip_range=clip,framing=Framing(top=.005,bottom=.79 if key==DRY else .817),
                          duration=max(1,round(sec)),pace=round(sec*FPS))
            shots.append(shot)
        result.append((title,shots))
    return result


def balanced(pool,goal,lines,count,seconds,choices):
    """Use a different opening file, then draw fresh sections from each available reel."""
    import autocut
    groups=defaultdict(list)
    for r in pool:
        if r['anchor'] is not None and r['length']>=.8 and r['texture']>=1.2:
            groups[r['assetId']].append(r)
    for rows in groups.values():
        rows.sort(key=autocut.preference,reverse=True)
    if not groups or (len(groups)<2 and not choices):
        return []
    budget=max(3,sum(len(rows) for rows in groups.values())//count)
    size=min(16,max(len(lines),min(budget,round(seconds/1.75)),min(len(groups),5),3))
    seen=[]
    result=[]
    keys=list(groups)
    for n in range(count):
        take=[]
        order=keys[n%len(keys):]+keys[:n%len(keys)]
        if n%2:
            order[1:]=reversed(order[1:])
        for j in range(size):
            rotation=order[j%len(order):]+order[:j%len(order)]
            if take:
                rotation.sort(key=lambda key:key==take[-1]['assetId'])
            for key in rotation:
                options=[r for r in groups[key] if not any(
                    r['id']==old['id'] or autocut.similar(r['fingerprint'],old['fingerprint']) for old in take)]
                if options:
                    break
            if not options:
                break
            def score(r):
                reuse=sum(r['id']==s['id'] or autocut.similar(r['fingerprint'],s['fingerprint']) for s in seen)
                return autocut.preference(r)-30*reuse+min(r['length'],3)
            take.append(max(options,key=score))
        if len(take)<max(2,len(lines)) or len({r['assetId'] for r in take})<min(len(groups),3):
            break
        seen.extend(take)
        shots=autocut.local_shots(take,goal,lines,n)
        if choices:
            shared=choices[n%len(choices)]
            shots.insert(1+n%max(1,len(shots)-1),insert_shared(shared,n//len(choices)))
        import editorial
        topic=editorial.angle(take)
        title=topic+' · '+(shots[0].text or '实拍') if topic and not lines else '交替选镜 · '+str(n+1)
        result.append((title,shots))
    return result


def plan(brief,pool,files,extra,lookup,limit,suggested=None):
    spec,lines,goal=instructions(brief)
    slots={r['assetId']:r['source'] for r in pool if r.get('anchor') is not None}
    if not slots:
        raise ValueError('多版本混剪需要实拍视频，请添加不同角度的原片。')
    if any(len(line)>36 for line in lines):
        raise ValueError('指定字幕每句最多 36 字。')
    choices=[]
    for key,slot in list(slots.items()):
        try:
            item=library.entry(key)
        except ValueError:
            continue
        if not intent.strict(goal) and '不通用' not in item['tags'] and re.search('通用[:：]',item['tags']) and len(slots)>1 and (not item.get('category') or library.target_category(goal)!=item.get('category')):
            cues=[c for c in library.common_ranges(item) if safe_cue(item,goal,c)]
            if not cues or len(slots)==1:
                raise ValueError('请保留商品实拍，并在目标里写明要用的通用动作。')
            choices.append(dict(slot=slot,cues=cues,item=item))
            del slots[key]
            pool=[row for row in pool if row['assetId']!=key]
    if not choices:
        choices=suggested if suggested is not None else supplements(brief,pool,files,limit)
    explicit=bool(re.search(r'\d\s*秒',goal))
    versions=[]
    if '人工模板' in goal and not intent.restrictions(goal) and not lines and (not explicit or 9<=spec['seconds']<=13):
        versions=recipe_versions(slots,choices,goal)
    if versions:
        if not re.search(r'竖屏|横屏|方形|\d\s*[:：]\s*\d',goal):
            spec['ratio']='3:4'
        if not explicit:
            spec['seconds']=11
    else:
        versions=balanced(pool,goal,lines,brief.mix_count,spec['seconds'],choices)
        if versions and not explicit:
            shortest=min(sum(s.pace for s in shots) for _,shots in versions)/FPS
            spec['seconds']=min(spec['seconds'],max(5,round(shortest)))
    if not versions:
        raise ValueError('缺少可区分的镜头，请再添加一段商品实拍，或开放匹配的通用片段。')
    versions=versions[:brief.mix_count]
    common=[]
    for shared in choices[:len(versions)]:
        item=shared['item']
        if shared['slot']>=len(files):
            extra.append(item)
        common.append(dict(source=shared['slot'],assetId=item['id'],name=item['name'],
                           detected=shared.get('detected',False),revision=item.get('revision'),
                           actions=[dict(action=a,start=b,end=c) for a,b,c in shared['cues']]))
    if common:
        names='、'.join(c['name'] for c in common)
        lookup+=' · 通用片段 '+names
        flowtrace.record('选镜 · 通用片段',names+' · 只取标注时段，不作为商品证明',commonSources=common)
    elif brief.common_shots:
        lookup+=' · 未添加通用片段'
    mixes=[dict(title=title,shots=[s.model_dump() for s in shots]) for title,shots in versions]
    note='、'.join(v['title'] for v in mixes)
    flowtrace.record('本机编排分镜',note,model='本机多版本混剪',quick=True,mixes=mixes,
                     requestedMix=brief.mix_count,lookup=lookup,added=[i['name'] for i in extra])
    edit=Edit(**spec,review=True,shots=versions[0][1])
    strategy=dict(product=goal[:48],buyer='浏览商品的买家',problem='从哪些角度展示商品？',
                  benefit=' · '.join(s.text for s in edit.shots if s.text)[:100],evidence=f'{len(slots)} 条商品原片'+('，另有通用片段' if common else ''),
                  lookup=lookup,missing='通用画面只说明动作，指定货号需核对同款。',retry_footage=False)
    if not lines and any(r.get('proof') for r in pool) and '人工模板' not in goal:
        import editorial
        strategy.update(editorial.strategy(pool,edit.shots,goal))
        flowtrace.record('核对各版卖点',strategy['evidence'],editorialPlan=True)
    return dict(edit=edit,strategy=strategy,notes=[note],polished=note,match=True,
                companions=[library.public(item) for item in extra])


def validate_sources(trace,files):
    import autocut
    keys={r['source']:r['assetId'] for r in trace['inventory']}
    revisions={x['source']:x['revision'] for x in trace.get('sourceChecks',[]) if x.get('revision') is not None}
    extras={x['source']:x for x in trace.get('commonSources',[])}
    keys.update({slot:x['assetId'] for slot,x in extras.items()})
    for slot,key in keys.items():
        common=extras.get(slot)
        if slot>=len(files) or autocut.digest(files[slot])!=key:
            raise ValueError('混剪素材已变化，请重新生成。')
        try:
            item=library.entry(key,archived=True)
        except ValueError:
            if slot in revisions:
                raise ValueError('素材已移出，请重新规划。')
            if common and slot==common['source']:
                raise ValueError('通用片段已移出，请重新选材。')
            continue
        if slot in revisions and revisions[slot]!=item['revision']:
            raise ValueError('原片标签或范围已改变，请重新规划。')
        if item['archived'] or DENY.search(item['tags'] if common else item['tags'].replace('不通用','')):
            raise ValueError('素材已移出或限制使用，请重新选材。')
        if common:
            if common.get('revision') and common['revision']!=item['revision']:
                raise ValueError('通用片段标记已更新，请重新选材。')
            current=list(scene_ranges(item)) if common.get('detected') else library.common_ranges(item)
            if any((c['action'],c['start'],c['end']) not in current for c in common['actions']):
                raise ValueError('通用片段范围有变化，请重新选材。')


def produce(edit,assets,files,tmp,trace,folder,progress,renderer):
    import autocut
    import quality
    validate_sources(trace,files)
    past=autocut.history(folder)
    kept=[]
    attempts=[]
    rendered=0
    mixes=list(trace['mixes'])
    if edit.batch_size!=trace['requestedMix']:
        raise ValueError('混剪数量已变化，请重新生成。')
    for n,mix in enumerate(mixes):
        proposal=edit.model_copy(deep=True)
        if trace.get('observedBatch'):
            proposal.seconds=mix['seconds']
        proposal.shots=[Shot(**s) for s in mix['shots']]
        shots=flowtrace.storyboard(proposal)
        sources=autocut.material_rows(proposal,assets,files,trace)
        title=mix['title']
        problems=quality.copy_issues(shots,sources)
        if problems:
            attempts.append(title+' · '+problems[0])
            continue
        stage=tmp/f'version-{n}'
        stage.mkdir()
        movie=stage/'review.mp4'
        def update(percent,message):
            progress(int((n+percent/100)*95/len(mixes)),f'第 {n+1}/{len(mixes)} 版 · {title} · {message}')
        update(1,'正在混剪')
        try:
            timing=renderer(proposal,files,stage,movie,update)
        except ValueError as exc:
            attempts.append(title+' · 未保存 · '+str(exc)[:100])
            continue
        rendered+=1
        autocut.bind_times(sources,timing['cuts'],timing['windows'])
        autocut.inspect_pixels(movie,sources)
        report=autocut.assessment(sources,shots,past,timing.get('review',''),timing['fps'])
        import editorial
        editorial.review(movie,sources,shots,trace,proposal,report)
        if trace.get('observedBatch') and report['problems'] and not mix.get('repair'):
            import observed_edit
            replacement=observed_edit.repair(trace,mix,report,files)
            if replacement:
                attempts.append(title+' · 复检换镜 · '+' '.join(report['problems']))
                mixes.append(replacement)
                continue
        peers=[p[1]['sources'] for p in kept]
        overlaps=[max(autocut.overlap(sources,prev),autocut.overlap(prev,sources)) for prev in peers]
        repeated=any(autocut.overlap([sources[0]],[old[0]])>=55 for old in peers)
        if report['overlap']>=90 and report['copy']>=85:
            attempts.append(title+' · 与历史成片高度重复，未再次保存')
            continue
        if max(overlaps,default=0)>=35 or repeated:
            attempts.append(title+' · 开头或同批取材重复，未保存')
            continue
        if any('动作长度不足' in s or '同片多次' in s or '静止' in s or '建议核对主体' in s
               for s in report['problems']):
            attempts.append(title+' · 未保存 · '+' '.join(report['problems']))
            continue
        report.update(chosen=title,peerOverlap=max(overlaps,default=0),variant=title)
        saved_trace=dict(trace,plan=shots,variant=title)
        saved_trace['commonSources']=[c for c in trace.get('commonSources',[])
                                      if any(s.source==c['source'] for s in proposal.shots)]
        saved_trace.pop('mixes',None)
        if trace.get('editorialPlan'):
            saved_trace['strategy']={**trace.get('strategy',{}),**editorial.strategy(
                trace['inventory'],proposal.shots,trace['goal'])}
        if trace.get('observedBatch'):
            saved_trace['strategy'].update(problem=title,benefit=mix['focus'])
            saved_trace.update(polished=title,measuredSeconds=proposal.seconds)
            if mix.get('repair'):
                report['repair']=mix['repair']
        record=dict(planning=saved_trace,export=shots,inspection=report,review=timing.get('review',''),
                    actualSeconds=timing['seconds'],interpolated=timing.get('interpolated',[]),
                    voiced=timing.get('voiced',False),ratio=proposal.ratio,animated=False)
        timing.update(sources=sources,selectedShots=mix['shots'])
        kept.append((movie,timing,record))
        attempts.append(title+(' · 仅供预览' if report['problems'] else ' · 本机初检通过'))
    if not kept:
        raise ValueError('未导出，'+(attempts[0] if attempts else '素材不足，请补拍不同动作。'))
    for _,timing,record in kept:
        record['inspection']['peerOverlap']=max((max(autocut.overlap(timing['sources'],other['sources']),
                autocut.overlap(other['sources'],timing['sources'])) for _,other,_ in kept if other is not timing),default=0)
    passed=sum(not r['inspection']['problems'] for _,_,r in kept)
    batch=dict(requested=edit.batch_size,accepted=passed,attempts=attempts,rendered=rendered,
               previews=len(kept)-passed,mixed=True)
    if len(kept)<edit.batch_size:
        batch['shortfall']=f'保留 {len(kept)} 版，缺少更多不同的可用镜头。'
    kept.sort(key=lambda take:bool(take[2]['inspection']['problems']))
    return kept,batch

