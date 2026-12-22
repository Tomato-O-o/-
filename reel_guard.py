"""Quality and continuity checks for local product reels. Trial history has no platform status."""
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import json
import math
import re

import engine
from engine import cv2
import product_story
import take_quality
import visual_proof

BASE=Path(__file__).resolve().parent/'成片严审-1219'
ARCHIVE=BASE/'历史试剪区间.json'


def merge(spans):
    result=[]
    for a,b in sorted(spans):
        if not result or a>result[-1][1]:
            result.append((a,b))
        else:
            result[-1]=(result[-1][0],max(b,result[-1][1]))
    return result


def validated(row):
    return (isinstance(row,list) and len(row)==3 and isinstance(row[0],str)
            and re.fullmatch('[0-9a-f]{64}',row[0]) and all(
                type(x) in (float,int) and math.isfinite(x) for x in row[1:]) and 0<=row[1]<row[2])


def references(folder,keys):
    # The curated reference is an explicit list of clip IDs and ranges, never a directory crawl.
    import guanghe_check
    result=defaultdict(list)
    if ARCHIVE.is_file():
        try:
            records=json.loads(ARCHIVE.read_text('utf8'))
            if not isinstance(records,list) or not records:
                raise ValueError
            for record in records:
                for row in record['ranges']:
                    if not validated(row):
                        raise ValueError
                    if row[0] in keys:
                        result[row[0]].append(tuple(row[1:]))
        except (OSError,KeyError,TypeError,ValueError) as exc:
            raise ValueError('历史试剪区间文件不可读或格式错误，请重新核对索引') from exc
    for path in [Path(folder),*guanghe_check.related_folders(folder)]:
        for meta in path.glob('成片-*.sources.json'):
            if not meta.with_suffix('').with_suffix('.mp4').is_file():
                continue
            try:
                sources=json.loads(meta.read_text('utf8'))
                for r in sources:
                    row=[r.get(k) for k in ('assetId','inPoint','outPoint')]
                    if validated(row) and row[0] in keys:
                        result[row[0]].append(tuple(row[1:]))
            except (AttributeError,TypeError,OSError,ValueError):
                import logging
                logging.warning('本地试剪记录不可读，未计入历史区间')
    return {k:merge(v) for k,v in result.items()}


def unused(start,end,spans):
    cursor=start
    for a,b in merge(spans):
        if a>=end:
            break
        if a>cursor:
            yield cursor,min(a,end)
        cursor=max(cursor,b)
    if cursor<end:
        yield cursor,end


def covered(start,end,spans):
    if end<=start:
        return 0
    return round(max(0,1-sum(b-a for a,b in unused(start,end,spans))/(end-start)),5)


def stable(row):
    q=row.get('takeQuality',{})
    return bool(q and not any(q.get(k) for k in ('border','still','unstable')) and q.get('hold',0)<1
                and not any(row.get(k) for k in ('promo','overlay','titleRisk')))


def offset_candidates(pool,files,target,spans):
    """Recheck fresh subranges of long scenes. Never shift a manual or confirmed action."""
    import autocut
    alternatives=[]
    for r in pool:
        topic=r.get('visualProof',{}).get('topic')
        if (topic not in ('颗粒外观','果仁形态','切面状态','裹料展示') or r.get('verified')
                or r.get('allowed') or r.get('confirmedActions') or not visual_proof.supports(r,topic)
                or r.get('titleRisk') or r['length']<3 or r['end']>600):
            continue
        past=spans.get(r['assetId'])
        if not past or not covered(r['start'],r['end'],past):
            continue
        for a,b in unused(r['start'],r['end'],past):
            a,b=round(a+.08,3),round(b-.08,3)
            if b-a<1.42:
                continue
            mid=round((a+b)/2,3)
            cand=dict(r,anchor=mid,start=a,end=b,length=round(b-a,3),allowed=dict(start=a,end=b),
                      trimOnly=True,previousAnchor=r['anchor'])
            cand.pop('takeQuality',None)
            alternatives.append(cand)
            if len(alternatives)>=12:
                break
        if len(alternatives)>=12:
            break
    if not alternatives:
        return []
    sizes={s:engine.video_info(files[s])[:2] for s in {r['source'] for r in alternatives}}
    take_quality.annotate(alternatives,files,sizes,target,autocut.suspect_borders)
    checked=[]
    for r in alternatives:
        if stable(r) and r['takeQuality']['low']>=4:
            checked.append(r)
    return verify_views(checked,files,target)


def frames_for(rows,files,target):
    """Inspect the actual cover area at three positions within each candidate."""
    frames=[]
    for slot in sorted({r['source'] for r in rows}):
        cap=cv2.VideoCapture(str(files[slot]))
        try:
            for i,r in enumerate(rows):
                if r['source']!=slot:
                    continue
                for n,f in enumerate((.25,.5,.75)):
                    at=r['start']+f*(r['end']-r['start'])
                    if not cap.set(cv2.CAP_PROP_POS_MSEC,at*1000):
                        return []
                    ok,g=cap.read()
                    if not ok:
                        return []
                    box=r.get('crop') or {}
                    h,w=g.shape[:2]
                    g=g[round(h*box.get('top',0)):round(h*box.get('bottom',1)),
                        round(w*box.get('left',0)):round(w*box.get('right',1))]
                    h,w=g.shape[:2]
                    scale=max(target[0]/w,target[1]/h)
                    x=max(0,int((w-target[0]/scale)/2))
                    y=max(0,int((h-target[1]/scale)/2))
                    g=cv2.resize(g[y:h-y,x:w-x],(224,224),interpolation=cv2.INTER_AREA)
                    frames.append((3*i+n,SimpleNamespace(pixels=cv2.cvtColor(g,cv2.COLOR_BGR2RGB))))
        finally:
            cap.release()
    return [entry[1] for entry in sorted(frames)]


def verify_views(rows,files,target):
    import matching,autocut
    accepted=[]
    for topic in sorted({r['visualProof']['topic'] for r in rows}):
        group=[r for r in rows if r['visualProof']['topic']==topic]
        frames=frames_for(group,files,target)
        if not frames:
            continue
        prompts=list(visual_proof.prompts(topic,group[0]['proof']['focus'])+visual_proof.DISTRACTORS)
        scores=matching.similarities(prompts,frames)
        for i,r in enumerate(group):
            checks=[visual_proof.classify(r,topic,scores[:,i*3+n]) for n in range(3)]
            if not all(v['supported'] for v in checks):
                continue
            gray=cv2.cvtColor(frames[i*3+1].pixels,cv2.COLOR_RGB2GRAY)
            r.update(visualProof=min(checks,key=lambda x:x['margin']),fingerprint=autocut.signature(gray[28:-28,16:-16]),
                     texture=r['takeQuality']['median'],movement=min(1,r['takeQuality']['change']/40),
                     freshChecks=[x['margin'] for x in checks])
            accepted.append(r)
    return accepted


LIQUID=['往透明玻璃碗里的小米倒入开水','壶嘴往碗里倒一股透明热水','一杯金黄色的小米粥插着勺子',
        '勺子舀起金黄色米粥露出米粒和汤水','勺子舀起粥滴落到杯子里','一颗颗干燥的谷物','舀起的干燥小米颗粒',
        '女子面对镜头说话','白色牛奶','打鸡蛋','红枣粥','玻璃杯里一勺金黄色小米粥','一股白色牛奶倒入杯子']


def liquid_pair(pool,files,target):
    """An adjacent context shot is not evidence of water, recipe, duration or batch identity."""
    import matching
    pairs=[]
    for r in pool:
        v=r.get('visualProof',{})
        if (v.get('topic')!='冲泡变化' or r.get('proof',{}).get('focus')!='小米粥'
                or v.get('supported') or v['margin']<0 or (v.get('dryMargin') or 0)<5
                or not stable(r) or r['length']<2 or r.get('allowed') or r.get('verified')):
            continue
        prev=next((p for p in pool if p['source']==r['source'] and abs(p['end']-r['start'])<.05
                   and p['length']>=1 and stable(p) and p.get('takeQuality',{}).get('low',0)>4
                   and not p.get('allowed') and not p.get('verified')),None)
        if prev and prev.get('visualProof',{}).get('topic')=='冲泡变化':
            pairs.append((prev,r))
    if not pairs:
        return
    pairs=pairs[:6]
    frames=frames_for([r for pair in pairs for r in pair],files,target)
    if not frames:
        return
    scores=matching.similarities(LIQUID,frames)
    for i,(prev,r) in enumerate(pairs):
        s=scores[:,i*6:i*6+6]
        margin=s[[2,3,4,11]].max(0)-s[[0,1,5,6,7,8,9,10,12]].max(0)
        if not all(t==11 for t in s[:,:3].argmax(0)) or min(margin[3:])<2 or not any(t in (3,4) for t in s[:,3:].argmax(0)):
            continue
        # Check that the boundary frames share actual local features and geometry.
        continuity=shared_view(frames[i*6+2].pixels,frames[i*6+3].pixels)
        if not continuity:
            continue
        r['centreCheck']=r['visualProof']
        r['visualProof']=dict(r['visualProof'],supported=True,margin=round(float(min(margin[3:])),2),
                              matchedPoints=continuity)
        prev['nextDetail']=r['anchor']
        r['previousContext']=prev['anchor']


def shared_view(a,b):
    orb=cv2.ORB_create(nfeatures=600,edgeThreshold=12,fastThreshold=12)
    ka,da=orb.detectAndCompute(cv2.cvtColor(a,cv2.COLOR_RGB2GRAY),None)
    kb,db=orb.detectAndCompute(cv2.cvtColor(b,cv2.COLOR_RGB2GRAY),None)
    if da is None or db is None:
        return 0
    matches=cv2.BFMatcher(cv2.NORM_HAMMING,crossCheck=True).match(da,db)
    points=[m for m in matches if m.distance<48 and
            math.dist(ka[m.queryIdx].pt,kb[m.trainIdx].pt)<14]
    cells={(int(ka[m.queryIdx].pt[0]//56),int(ka[m.queryIdx].pt[1]//56)) for m in points}
    return len(points) if len(points)>=10 and len(cells)>=3 else 0

def prepare(pool,files,target,goal,folder,submitted):
    if not target or not pool or re.search('指定|每条|全部|步骤|过程|开箱|对比|多款|教程|合集|试吃|每个',goal):
        return
    if any(not r.get('takeQuality') or not r.get('coverZoom') or r.get('verified') or (r.get('allowed') and not r.get('trimOnly'))
           or not r.get('visualProof') or r.get('anchor') is None for r in pool):
        return
    topics={(r['visualProof']['topic'],r.get('proof',{}).get('focus')) for r in pool}
    if len(topics)!=1:
        return
    topic,name=next(iter(topics))
    if not product_story.brief(name,topic):
        return
    refs=references(folder,{r['assetId'] for r in pool})
    seen={key:merge(refs.get(key,[])+list(submitted.get(key,()))) for key in {r['assetId'] for r in pool}}
    if topic=='冲泡变化':
        liquid_pair(pool,files,target)
    extra=offset_candidates(pool,files,target,seen)
    first=max(r['id'] for r in pool)+1
    for n,r in enumerate(extra):
        r['id']=first+n
    pool.extend(extra)
    for r in pool:
        span=r.get('allowed') or r
        start=max(r['start'],span['start'],r['anchor']-1.15)
        end=min(r['end'],span['end'],r['anchor']+1.15)
        r['trialFraction']=covered(start,end,refs.get(r['assetId'],()))
        r['guarded']=True
        r['hdCandidate']=stable(r) and r.get('coverZoom',99)<=1.55
    return len(extra)


def guided(pool,base,goal):
    import admission
    preferred=admission.pick(pool,goal)
    if preferred:
        return preferred
    if not pool or not all(r.get('guarded') for r in pool):
        return base
    topic=pool[0]['visualProof']['topic']
    ready=[r for r in pool if stable(r) and r['length']>=.8 and visual_proof.supports(r,topic)
           and not r.get('submittedFraction')]
    timed=re.search(r'\d\s*(?:秒|分)',goal)
    if topic=='冲泡变化' and not timed and not re.search('加水|冲泡步骤|冲调|注水',goal):
        for end in sorted(ready,key=lambda r:r['trialFraction']):
            if 'previousContext' not in end:
                continue
            before=next((p for p in pool if p['source']==end['source'] and p['anchor']==end['previousContext']
                         and not p.get('submittedFraction')),None)
            opening=[p for p in ready if p['source']==end['source'] and p['anchor']<end['previousContext']
                     and p['length']>=2 and p['takeQuality']['low']>=4]
            if before and opening and end['coverZoom']<=min(r['coverZoom'] for r in ready)*1.1:
                start=min(opening,key=lambda r:(r['coverZoom'],r['trialFraction']))
                return [start,before,end]
    if topic=='颗粒外观' and not timed:
        # Fresh long-scene offsets still need sufficient texture and movement.
        fresh=sorted([r for r in ready if r.get('freshChecks') and r['takeQuality'].get('low',0)>=5
                      and r['takeQuality'].get('hold',1)<.5 and r['length']>=2],
                     key=lambda r:(r['coverZoom']>1.55,-r['takeQuality']['low']))
        if fresh:
            other=[r for r in ready if r['assetId']!=fresh[0]['assetId'] and r['length']>=2
                   and r['takeQuality'].get('low',0)>=6 and r['takeQuality'].get('hold',1)<.5]
            same=[r for r in fresh if r['assetId']==fresh[0]['assetId']]
            if other and len(same)>=2:
                # Keep a neighbouring macro view when both fresh takes pass quality review.
                first=same[0]
                second=min(same[1:],key=lambda r:(not r['hdCandidate'],abs(r['anchor']-first['anchor'])))
                return [min(other,key=lambda r:(not r['hdCandidate'],r['trialFraction'])),first,second]
    if topic=='果仁形态' and timed:
        # Only replace an over-enlarged view with equivalent evidence at a similar or better scale.
        options=[r for r in ready if r['trialFraction']<.1 and r['takeQuality']['low']>=6
                 and r['length']>=1.5 and r['takeQuality']['change']>=3 and r not in base]
        result=list(base)
        for r in options:
            old=[p for p in result if p['assetId']==r['assetId'] and not p['hdCandidate']
                 and p['trialFraction']>.8 and r['coverZoom']<=p['coverZoom']*1.03
                 and p['length']<=r['length']+.4 and p in base]
            if old:
                result[result.index(min(old,key=lambda p:p['takeQuality']['low']))]=r
        return result
    return base


def sequence(rows,topic):
    import admission
    order=admission.arrange(rows,topic)
    if order:
        return order
    if not rows or not all(r.get('guarded') for r in rows):
        return
    if topic=='冲泡变化' and len(rows)==3:
        ordered=sorted(rows,key=lambda r:r['anchor'])
        if len({r['source'] for r in rows})==1 and ordered[-1].get('previousContext')==ordered[1]['anchor']:
            return ordered
    if topic=='颗粒外观' and len(rows)==3 and any(r.get('freshChecks') for r in rows):
        return sorted(rows,key=lambda r:(bool(r.get('freshChecks')),r['source'],r['anchor']))
    if topic=='裹料展示' and len(rows)==4 and len({r['source'] for r in rows})==1:
        ordered=sorted(rows,key=lambda r:r['anchor'])
        if all(visual_proof.supports(r,topic) for r in ordered) and ordered[-1]['length']>=2:
            return ordered
    if topic=='切面状态' and len(rows)==4 and len({r['source'] for r in rows})==1:
        ordered=sorted(rows,key=lambda r:r['anchor'])
        if all(visual_proof.persimmon_detail(ordered[i]) for i in (0,2,3)) and ordered[-1]['length']>=2:
            return ordered
    if topic=='果仁形态' and len(rows)>=6:
        # Preserve a clear opening; return each camera's remaining views in source order.
        primary=min(rows,key=lambda r:(not r['hdCandidate'],-r['takeQuality']['low']))['source']
        first=sorted((r for r in rows if r['source']==primary),key=lambda r:r['anchor'])
        other=sorted((r for r in rows if r['source']!=primary),key=lambda r:(r['source'],r['anchor']))
        if len(first)==3 and len(other)>=4 and all(visual_proof.supports(r,topic) for r in rows):
            return [*first,*other]


def identity_check(rows,sources):
    """Evidence of matching views must never confer a commercial identity."""
    skus={s.get('sku') for s in sources if s.get('sku')}
    conflict=[]
    if len(skus)>1:
        conflict.append('同款登记')
    for field,label in [('flavour','口味'),('inside','内馅'),('form','去皮状态'),
                        ('colour','颜色'),('role','原料用途')]:
        values=set()
        for row in rows:
            proof=row.get('proof',{})
            values.add(proof.get(field) or proof.get('detailEvidence',{}).get(field))
        if len({x for x in values if x})>1 or '形态冲突' in values or '颜色冲突' in values:
            conflict.append(label)
    if conflict:
        return '款式存在冲突',conflict
    if len(skus)==1 and all(s.get('sku') in skus for s in sources):
        return '同款登记一致',[]
    if len({r['assetId'] for r in rows})==1:
        return '同一原片，商品待核对',[]
    return '跨原片，同款待核对',[]


def measure(rows,sources):
    previous={}
    reverse=[]
    adjacent=[]
    switches=[]
    matched=[]
    last=None
    for i,(r,s) in enumerate(zip(rows,sources),1):
        key=r['assetId']
        a,b=s['inPoint'],s['outPoint']
        if key in previous and a<previous[key]-.05:
            reverse.append(i)
        previous[key]=b
        if last is not None:
            if last[0]!=key:
                switches.append(i)
            elif -.05<=a-last[1]<=.6:
                adjacent.append(i)
                if r.get('previousContext')==last[2] and r['visualProof'].get('matchedPoints'):
                    matched.append(i)
        last=(key,b,r['anchor'])
    identity,conflict=identity_check(rows,sources)
    return dict(reverse=reverse,adjacent=adjacent,changes=switches,matched=matched,
                identity=identity,conflict=conflict)


def audit(report,shots,sources,trace,folder):
    pool=trace.get('inventory',[])
    import admission
    grades={i['id']:i['level'] for i in (trace.get('search') or {}).get('admissions',[])}
    pending=[i for i,s in enumerate(sources,1) if s.get('assetId') in grades and grades[s['assetId']]!=admission.LEVELS[0]]
    if pending:
        report['admissionReview']=pending
        report['problems'].append('第'+'、'.join(map(str,pending))+'镜未达到素材优先准入条件，仅供试剪，请先补齐商品和清晰度证据。')
    extras={item['id'] for item in (trace.get('search') or {}).get('supplements',[])}
    if extras:
        hits=[i for i,s in enumerate(sources,1) if s.get('assetId') in extras]
        report['supplementCheck']=dict(candidates=len(extras),shots=hits)
        if hits:
            report['problems'].append('补选原片仅有内容线索，请核对所售商品和用途后再交付。')
    lookup={(r['source'],r['anchor']):r for r in pool if r.get('guarded')}
    rows=[lookup.get((s['source'],s['anchor'])) for s in shots]
    if not rows or not all(rows) or len(rows)!=len(sources):
        return
    refs=references(folder,{r['assetId'] for r in rows})
    stats=measure(rows,sources)
    sec=total=0
    for r,s in zip(rows,sources):
        t=s['end']-s['start']
        total+=t
        fraction=covered(s['inPoint'],s['outPoint'],refs.get(r['assetId'],()))
        sec+=t*fraction
        s['trialReuse']=round(100*fraction,2)
    stats.update(reused=round(100*sec/max(.001,total),2),freshSeconds=round(total-sec,3),
                 clear=[i+1 for i,(r,s) in enumerate(zip(rows,sources)) if stable(r)
                        and s.get('picture',{}).get('zoom',99)<=1.55 and not s.get('borderCheck')])
    report['continuity']=stats
    if stats['conflict']:
        report['problems'].append('商品证据冲突，请分开取材。'+'、'.join(stats['conflict']))
    if stats['reverse']:
        report['problems'].append('同一原片有倒序或重复，请核实动作顺序。')
    if stats['reused']>=55:
        report['problems'].append(f"内部试剪累计复用 {stats['reused']}%，可用新镜头不足，请补同款原片。")
    if stats['changes'] and any(s.get('identity')=='运营素材' for s in sources):
        report['warnings'].append('仅有同类线索，不同机位的款式与操作连续性仍需人工核实。')
    if any(r.get('pouring') for r in rows) and len({r['assetId'] for r in rows})>1:
        report['problems'].append('注水与展示跨原片，缺少同一容器连续实拍依据。')
