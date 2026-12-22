"""Read-only evidence for library retrieval. Editorial hints never confer rights or SKU status."""
from collections import defaultdict
import re

import clip_evidence
import guanghe_check
import intake_quality


def published_ranges(folder):
    """Look only at actual local review registrations, not A/B drafts in archives."""
    import autocut
    ranges=defaultdict(list)
    for path in [folder,*guanghe_check.related_folders(folder)]:
        for _,rows,_ in autocut.folder_history(path,submitted_only=True):
            for row in rows:
                if isinstance(row.get('assetId'),str) and 'inPoint' in row and 'outPoint' in row:
                    ranges[row['assetId']].append((row['inPoint'],row['outPoint']))
    return ranges


def dimensions(goal,ratio):
    from engine import SIZES
    matches=re.findall(r'竖屏|横屏|方形|9[:：]16|16[:：]9|1[:：]1|3[:：]4',goal)
    choice=matches[-1].replace('：',':') if matches else ratio
    return SIZES[{'竖屏':'9:16','横屏':'16:9','方形':'1:1'}.get(choice,choice)]


def assess(item,clues,target,used=()):
    """Approximate the visible height after clearing old captions at sampled times."""
    w,h=item.get('width'),item.get('height')
    spans=[]
    for frame in (clues or {}).get('screens',[]):
        top,bottom=0.,1.
        extra=False
        labels=frame['lines']
        for line in labels:
            if line['bottom']<.26:
                top=max(top,line['bottom']+.015)
            elif line['top']>.66:
                bottom=min(bottom,line['top']-.015)
            else:
                extra=True
        zoom=round(max(target[0]/w,target[1]/(h*(bottom-top))),2) if w and h and target else None
        at=frame['time']
        risk=guanghe_check.copy_risk(' '.join(x['text'] for x in labels))
        used_here=any(a<=at<b for a,b in used)
        spans.append(dict(time=at,zoom=zoom,extra=extra,risk=bool(risk),used=used_here))
    clean=[r for r in spans if not (r['extra'] or r['risk'] or r['used'])]
    best=sorted(clean,key=lambda r:(r['zoom'] or 99,r['time']))
    usable=sum(bool(r['zoom'] and r['zoom']<=1.55) for r in clean)
    streak=longest=0
    for point in sorted(spans,key=lambda s:s['time']):
        if point['zoom'] and point['zoom']<=1.55 and not (point['extra'] or point['risk'] or point['used']):
            streak+=1
        else:
            streak=0
        longest=max(longest,streak)
    complete=clip_evidence.ready(clues)
    state='待分析'
    if complete and spans:
        if not clean:
            state='需复核'
        elif not target:
            state='有候选'
        elif w and h:
            state='优先查看' if usable else '放大预警'
        else:
            state='尺寸待核实'
    return dict(state=state,total=len(spans),clear=len(clean),usable=usable,adjacent=longest,
                bestZoom=best[0]['zoom'] if best else None,
                times=[r['time'] for r in best[:4]],extra=sum(r['extra'] for r in spans),
                risk=sum(r['risk'] for r in spans),used=sum(r['used'] for r in spans),
                registered=bool(used),complete=complete)


def library_card(item,clues,used=()):
    primary=assess(item,clues,(1080,1920),used)
    other=assess(item,clues,(1080,1440),used)
    primary['intake']=intake_quality.card(item,clues,primary,other)
    return primary


def conflict(profile,text,goal):
    """Reject a compound product as evidence for its ingredient, not general recipe usage."""
    reason=profile.get('reason','')
    name=profile.get('focus')
    if reason or not name:
        return reason
    if name=='核桃' and not re.search('夹|无花果|沙琪玛|枣|组合|多款|对比',goal):
        match=re.search(r'(?:无花果干?|红枣|大枣)(?:加|夹|包)(?:了|的)?核桃|核桃(?:仁)?(?:沙琪玛|酥饼|糕)|无花果干.{0,5}组合',text)
        if match:
            return '主商品可能是「'+match[0]+'」，不能按普通核桃取材'
    if profile.get('caution') and not (profile.get('heard') or profile.get('seen')):
        return profile['caution']
    return ''


def prioritize(scores,spec,category,used):
    """Rank within the already eligible set; retain explicit manual and SKU boundaries."""
    import editorial
    import library
    target=dimensions(spec.goal,spec.ratio) if spec.fit=='cover' else None
    if not category or not scores:
        return scores,[]
    multiple=re.search('多款|对比|组合|合集|多种',spec.goal)
    ranked=[]
    reasons=[]
    for score,item in scores:
        key=item['id']
        clues=clip_evidence.cached(key) if library.licensed(item) else None
        card=assess(item,clues,target,used.get(key,()))
        profile={}
        if clues and category:
            profile=editorial.source_profile(clues,spec.goal)
            text=clip_evidence.transcript(clues)+' '+clip_evidence.screen_text(clues)
            reason=conflict(profile,text,spec.goal)
            if reason:
                reasons.append(item['name']+' · '+reason)
                continue
        if not clues:
            ranked.append((score-6,dict(item,selection=card)))
            continue
        heard,seen=profile.get('heard',False),profile.get('seen',False)
        bonus=2*heard+2*seen+int(bool(profile.get('feature')))
        q=intake_quality.frames(item)
        card['frames']=q
        if target and card['complete'] and (heard or seen):
            reliable=q.get('count',0)>=3 and q.get('soft',0)<2 and q.get('similar',0)<q['count']-1
            if reliable and card['adjacent']>=2 and not profile.get('caution'):
                # Prefer a stable stretch at the actual output ratio within a compatible family.
                bonus+=3
                card['hdSeries']=True
        card['form']=profile.get('detailEvidence',{}).get('form','')
        if q.get('count',0)>=3 and (q['soft']>=2 or q['similar']>=q['count']-1):
            bonus-=3
        if profile.get('caution'):
            bonus-=5
        if card['total']:
            bonus+=4*card['clear']/card['total']+5*card['usable']/card['total']
            bonus-=min(5,card['risk']*2)+5*card['used']/card['total']
            if card['bestZoom']:
                bonus-=4*max(0,card['bestZoom']-1.55)
        flavour=profile.get('flavour','')
        if profile.get('focus')=='核桃':
            kind=re.search(r'蜂蜜(?=.{0,3}核桃)|椒盐|原味|鲜核桃(?!仁)|生核桃仁|物理去皮',text)
            if kind:
                flavour=kind[0]
        if flavour and flavour not in spec.goal and flavour!='原味' and not multiple:
            bonus-=4
        card.update(heard=heard,seen=seen,feature=profile.get('feature',''),flavour=flavour,
                    caution=profile.get('caution',''))
        ranked.append((score+bonus,dict(item,selection=card)))
    if not reasons and not any(item['selection']['complete'] for _,item in ranked):
        if not multiple and re.search('去皮|带皮|去衣',spec.goal) and editorial.focus(spec.goal) in ('核桃','核桃仁'):
            raise ValueError('原声或字幕未分析完成，无法确认核桃去皮状态。')
        return scores,[]
    if not ranked and reasons:
        raise ValueError('候选原片与目标不符，请补同款实拍。'+'。'.join(reasons[:3]))
    ranked.sort(key=lambda pair:pair[0],reverse=True)
    if ranked and not multiple:
        flavours={i['selection'].get('flavour') for _,i in ranked}
        import intent
        positive=' '.join(part for negative,part in intent.clauses(spec.goal) if not negative)
        if category in ('核桃','核桃仁') or editorial.focus(spec.goal) in ('核桃','核桃仁'):
            requested_form=intake_quality.form('核桃',positive)
            if not requested_form and re.search('去皮|去衣',positive):
                requested_form='去皮'
            families=defaultdict(list)
            for pair in ranked:
                families[pair[1]['selection'].get('form','')].append(pair)
            choices=[k for k in families if k!='形态冲突']
            if requested_form:
                choices=[k for k in choices if k==requested_form]
            if not choices:
                raise ValueError('缺少能确认核桃去皮状态的原片，请补同款实拍。')
            chosen=max(choices,key=lambda k:(min(2,len(families[k])),families[k][0][0]))
            for kind,group in families.items():
                if kind!=chosen:
                    reasons.extend(item['name']+' · 去皮状态不同或未确认，分开取材' for _,item in group)
            ranked=families[chosen]
            flavours={i['selection'].get('flavour') for _,i in ranked}
        wanted=next((f for f in sorted(filter(None,flavours)) if f in positive),None)
        requested=re.search('椒盐|蜂蜜|原味|生核桃仁|物理去皮|鲜核桃(?!仁)',positive)
        if requested and category in ('核桃','核桃仁') and requested[0] not in flavours:
            raise ValueError('缺少能证明「'+requested[0]+'」款式的原片，请确认商品后补充素材。')
        # Compare families, not just their first item. Prefer a second matched angle.
        available=sorted(filter(None,flavours))
        def family_score(label):
            group=[score for score,i in ranked if i['selection'].get('flavour')==label]
            return group[0]+min(2,len(group)-1)*2
        selected=wanted or (max(available,key=family_score) if available else '')
        if not wanted and selected and family_score(selected)<ranked[0][0]-5:
            selected=''
        strict_family=bool(selected and (wanted or sum(i['selection'].get('flavour')==selected for _,i in ranked)>=2))
        def compatible(label):
            return label==selected or (not label and not strict_family)
        for _,i in ranked:
            label=i['selection'].get('flavour')
            if not compatible(label):
                reasons.append(i['name']+' · 不混用其他或未知款式「'+(label or '未确认')+'」')
        ranked=[p for p in ranked if compatible(p[1]['selection'].get('flavour',''))]
    return ranked,reasons


def focus_pool(pool,goal):
    """Reduce filler in untimed detail stories without changing prescribed steps or timing."""
    if pool and all(r.get('visualProof',{}).get('topic')=='果仁形态' and r.get('takeQuality')
                    and not r.get('verified') and not r.get('allowed') for r in pool):
        if not re.search('指定|对比|多款|合集|教程|步骤|过程|全部|每条|每个|包装|试吃|开箱',goal):
            best=min(r.get('coverZoom',1) for r in pool)
            active=[r for r in pool if r['movement']>=.18 and r['takeQuality']['low']>=6
                    and r.get('coverZoom',1)<=max(1.55,best*1.20)
                    and (r.get('coverZoom',1)<=1.55 or r['length']>=1.5)
                    and r['visualProof'].get('supported') and not r.get('overlay')]
            requested=re.search(r'(\d+)\s*秒',goal)
            if (requested and len(active)>=6 and {r['source'] for r in active}=={r['source'] for r in pool}
                    and sum(min(r['length'],2.4) for r in active)>=int(requested[1])):
                return active
    if re.search(r'\d\s*(?:秒|分)|指定|对比|多款|合集|教程|步骤|过程|全部|每条|每个|试吃|人物|开箱',goal):
        return pool
    if any(r.get('verified') or (r.get('allowed') and not r.get('trimOnly')) for r in pool):
        return pool
    topics={r.get('visualProof',{}).get('topic') for r in pool}
    if len(topics)!=1 or not topics.issubset({'颗粒外观','切面状态','冲泡变化','果仁形态','裹料展示'}):
        return pool
    topic=next(iter(topics))
    def eligible(r):
        v=r['visualProof']
        if (r.get('overlay') or r.get('promo') or r.get('texture',0)<4
                or r.get('length',0)<.8 or '人物' in r.get('objects',[])):
            return False
        if topic=='冲泡变化':
            if r.get('pouring'):
                return True
            if '打蛋' in r.get('actions',[]) and '勺子' in r.get('objects',[]):
                return False
            if r.get('toppingCue',0)>0 and '枣' not in goal:
                return False
            return (v.get('dryMargin') or 0)>=5 and v.get('margin',-10)>=-2
        if topic=='颗粒外观' and r.get('movement',1)<.16:
            return False
        return v.get('margin',-10)>=(2 if topic=='切面状态' else 0)
    clean=[r for r in pool if eligible(r)]
    if topic=='切面状态' and clean and all(r.get('proof',{}).get('focus')=='柿饼' for r in clean):
        from visual_proof import persimmon_detail
        fruit=[r for r in clean if persimmon_detail(r)]
        if len(fruit)>=3 and sum(min(2.3,r['length']) for r in fruit)>=5.5 and len(clean)>4:
            usable=[r for r in clean if r in fruit or r['visualProof'].get('margin',0)>=3]
            if len(usable)>=4 and {r['source'] for r in usable}=={r['source'] for r in pool}:
                return usable
    if topic=='颗粒外观':
        # Macro shots of grains lose their buying value when only the backdrop is in focus.
        detailed=[r for r in clean if r['texture']>=10 and r['length']>=1.5
                  and r['visualProof'].get('supported')]
        moving=[r for r in detailed if r.get('takeQuality',{}).get('hold',0)<.5]
        # When a short pause is unavoidable, still exclude full-second freezes.
        if len(moving)<3:
            moving=[r for r in detailed if r.get('takeQuality',{}).get('hold',0)<1]
        if len(moving)<len(detailed) and len(moving)>=3 and len({r['source'] for r in moving})>=2:
            if sum(min(r['length'],2.3) for r in moving)>=6:
                return moving
        if len(detailed)>=4 and len({r['source'] for r in detailed})>=2:
            return detailed
    if topic=='冲泡变化':
        sequence=[r for r in clean if r.get('pouring') or r['visualProof'].get('supported')]
        if (len(sequence)>=4 and any(r.get('pouring') for r in sequence)
                and sum(bool(r['visualProof'].get('supported')) for r in sequence)>=3
                and len({r['source'] for r in sequence})>=2
                and sum(min(2,r['length']) for r in sequence)>=6):
            return sequence
    if (len(clean)>=4 and sum(min(2,r['length']) for r in clean)>=5.4
            and sum(bool(r['visualProof'].get('supported')) for r in clean)>=2
            and (len({r['source'] for r in pool})==1 or len({r['source'] for r in clean})>=2)):
        return clean
    return pool
