"""Read-only product readiness in the library. Never upgrade search tags to identity."""
from collections import Counter
import re

import clip_evidence
import editorial
import intake_quality
import library
import product_story
import scene_tags
import smart_pick


ACTIONS = {
    '果仁形态': ('翻转果仁', '翻转|转动|翻面'),
    '颗粒外观': ('拨开颗粒', '拨开|拨动|摊开'),
    '冲泡变化': ('注水或冲泡', '加水|注水|冲泡|倒水'),
    '切面状态': ('掰开或切开', '掰开|撕开|切开'),
    '裹料展示': ('滚裹椰蓉', '滚裹|裹料|裹椰蓉'),
    '包装细节': ('开封', '开袋|开盖|开箱|拆封'),
    '夹心结构': ('分开内外层', '切开|掰开'),
    '烹饪变化': ('烹饪', '下锅|翻炒|出锅'),
}


def validate(item, revision):
    if not (item.get('video') and library.licensed(item) and item.get('indexState')=='ready'):
        raise ValueError('请选取已授权、已完成索引的在库视频')
    if item['revision']!=revision:
        raise ValueError('素材状态已更新，请刷新素材库')
    if not library.source(item['id']).is_file():
        raise ValueError('原片不可用，请重新扫描')


def signature(profile, fact):
    return tuple(str(x or '') for x in (profile.get('flavour'),profile.get('inside'),
                 fact.get('form'),fact.get('colour'),fact.get('role')))


def identity(row, goal, name):
    info=clip_evidence.cached(row['id'])
    profile=editorial.source_profile(info,goal) if info else {}
    fact=intake_quality.proof(name,info)
    text=clip_evidence.transcript(info)+' '+clip_evidence.screen_text(info) if info else ''
    if name=='芝麻' and '白芝麻' in text:
        fact['colour']='颜色冲突' if '黑芝麻' in text else '白芝麻'
    reject=bool(profile.get('caution') or smart_pick.conflict(profile,text,goal)
                or fact.get('conflict') or fact.get('form')=='形态冲突' or fact.get('colour')=='颜色冲突')
    return info, profile, fact, reject


def inspect(seed, catalog, ratio, used, trials=None):
    if ratio not in ('9:16','3:4'):
        raise ValueError('暂支持 9:16 和 3:4 全屏检查')
    tags=library.product_tags(seed)
    label=seed.get('category')
    group=library.product_group(seed)
    if not label or label=='待确认':
        label=next(iter(tags),'')
    if not label or label=='待确认':
        raise ValueError('尚无商品名，请先核对素材的商品标签')
    goal='免炖小米粥' if '免炖小米粥' in tags and label.endswith('小米粥') else label
    name=editorial.focus(goal) or goal
    if name not in (label,goal,*tags) and name!='小米粥':
        name=label
    _, base, first, conflict=identity(seed,goal,name)
    key=signature(base,first)
    topic=next((t for t in product_story.BRIEFS if product_story.brief(name,t)),first.get('topic',''))
    spec=product_story.brief(name,topic)
    if spec:
        buyer, benefit, retake, limit=spec
    else:
        buyer='需要确认商品实物的买家'
        benefit=first.get('view','商品外观，卖点待核实')
        retake=first.get('retake','包装品名、完整外观和使用结果')
        limit=first.get('limit','未经验证的规格、效果或用时')
    action, pattern=ACTIONS.get(topic,('关键操作','(?!)'))
    reasons=Counter()
    seen=set()
    import admission
    rows=[]
    extensions=[]
    for r in catalog:
        rid=r['id']
        if rid in seen or not library.licensed(r) or not r.get('video'):
            continue
        seen.add(rid)
        if goal not in library.product_tags(r) and (r.get('category')!=label or goal=='免炖小米粥'):
            if (not group and not conflict and not library.product_group(r) and
                    name in ('椰蓉','柿饼','小米粥') and r.get('indexState')=='ready' and not used.get(rid)):
                candidate=clip_evidence.cached(rid)
                if candidate and name in clip_evidence.transcript(candidate) and not admission.available(r):
                    text=admission.clue(r,name,candidate,goal)
                    if text:
                        extensions.append(dict(name=r['name'],reason=text))
            if r.get('category')!=label:
                continue
        if r.get('indexState')!='ready':
            reasons['索引未完成']+=1
            continue
        if group!=library.product_group(r):
            reasons['同款登记不同']+=1
            continue
        try:
            path=library._linked_path(r) if r.get('linked') else library.source(rid)
            if not path.is_file():
                raise ValueError
        except (ValueError,OSError):
            reasons['原片不可读或已变动']+=1
            continue
        info,p,fact,reject=identity(r,goal,name)
        if reject or conflict:
            reasons['主体或款式有冲突']+=1
            continue
        card=smart_pick.assess(r,info,smart_pick.dimensions('',ratio),used.get(rid,()))
        if not card['complete']:
            reasons['原声或字幕待分析']+=1
            continue
        if name=='小米粥' and goal=='免炖小米粥' and not p.get('brewSupported'):
            reasons['冲泡属性待核对']+=1
            continue
        if signature(p,fact)!=key:
            reasons['口味、形态或用途不一致或待核对']+=1
            continue
        q=intake_quality.frames(r)
        quality=bool(q.get('count',0)>=2 and q['soft']<2 and q['similar']<q['count']-1)
        detail=bool(topic and fact.get('topic')==topic)
        verified=any((s.get('manual') or s.get('checked')) and re.search(pattern,' '.join(s.get('actions',[])))
                     for s in scene_tags.segments(r))
        identified=bool(p.get('heard') or p.get('seen'))
        import reel_guard
        trial=(trials or {}).get(rid,[])
        w,h=r.get('width'),r.get('height')
        tw,th=smart_pick.dimensions('',ratio)
        floor=max(tw/w,th/h) if w and h else None
        clean=smart_pick.assess(r,info,(tw,th),[*used.get(rid,()),*trial]) if trial else card
        high=quality and card['adjacent']>=2
        fresh=quality and clean['adjacent']>=2
        size=f'{w}×{h}' if floor else '尺寸未知'
        seconds=r.get('seconds',0)
        fraction=reel_guard.covered(0,seconds,trial) if seconds else None
        gate=admission.grade(r,info,(tw,th),used.get(rid,()),trial,problem='',quality=q)
        rows.append(dict(name=r['name'],identified=identified,detail=detail,verified=verified,
                         level=gate['level'],seconds=gate['seconds'],ranges=gate['ranges'],
                         size=size,native=bool(floor and floor<=1),possible=bool(floor and floor<=1.55),
                         fresh=fresh,minimum=round(floor,2) if floor else None,
                         trialPercent=round(100*fraction,1) if fraction is not None else None,
                         adjacent=card['adjacent'],quality=quality,clear=high,
                         registered=card['registered']))
    total=len(rows)
    clear=sum(r['clear'] for r in rows)
    evidence=sum(r['detail'] for r in rows)
    ready=sum(r['clear'] and r['identified'] and r['detail'] for r in rows)
    confirmed=sum(r['verified'] for r in rows)
    eligible=[r for r in rows if r['level']==admission.LEVELS[0] and r['identified'] and r['detail'] and r['fresh']]
    lengths=[r['seconds'] for r in eligible if r['seconds']>=1]
    capacity=admission.need(lengths) if group and any(r['verified'] for r in eligible) else 0
    gaps=[]
    if conflict:
        gaps.append('当前原片有冲突，先核对主体和款式')
    if not group:
        gaps.append('核对包装和货号，登记同款')
    if total<2:
        gaps.append('补第二份独立实拍' if total else '缺少可用原片')
    if not any(r['identified'] for r in rows):
        gaps.append('补品名或包装特写')
    if not evidence:
        gaps.append('核实卖点与原片的关联')
    if ready<2:
        gaps.append('补两份有品名和卖点线索的清晰近景' if not ready else '再补一份有品名和卖点线索的清晰近景')
    if ready and not any(r['fresh'] and r['identified'] and r['detail'] for r in rows):
        gaps.append('已有清晰候选，但避开历史试剪和送审后缺少连续清晰采样')
    if not confirmed:
        gaps.append('缺已核对的'+action+'片段')
    if not capacity:
        gaps.append('尚缺满足同款、连续清晰和关键动作要求的 15 秒组合')
    if not group or not ready or not confirmed or not capacity:
        state='待补证据'
    else:
        state='待逐镜核对'
    return dict(product=goal,variant='、'.join(x for x in key if x),group=group,
                scope='已登记同款' if group else '同类候选，未确认同款',ratio=ratio,state=state,
                capacity=capacity,qualifiedSeconds=round(sum(lengths),2),supplementHints=extensions[:4],
                count=total,clear=clear,identified=sum(r['identified'] for r in rows),action=action,
                confirmed=confirmed,clues=evidence,ready=ready,gaps=gaps,excluded=dict(reasons),
                available=sum(r['fresh'] and r['identified'] and r['detail'] for r in rows),
                native=sum(r['native'] for r in rows),possible=sum(r['possible'] for r in rows),
                buyer=buyer,benefit=benefit,retake=retake,limit=limit,rows=rows)


def report(key, revision, ratio, folder):
    seed=library.entry(key)
    validate(seed,revision)
    import reel_guard
    catalog=library.catalog()
    trials=reel_guard.references(folder,{r['id'] for r in catalog if library.licensed(r)})
    result=inspect(seed,catalog,ratio,smart_pick.published_ranges(folder),trials)
    validate(library.entry(key),revision)
    return result
