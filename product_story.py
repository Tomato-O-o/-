"""Evidence required to answer a buying question. Library clues and rendered views stay separate."""
import re

# key = visual topic. The first two fields describe the buying decision and safe scope.
BRIEFS = {
    '果仁形态': ('想挑完整果仁的买家','看厚度、边缘和完整度','同一颗果仁从正面转到侧面，整仁与碎仁同框','整仁率、加工方式或产地'),
    '颗粒外观': ('在意整粒与碎粒区别的买家','通过大小和轮廓辨认颗粒','同袋随机倒出，浅盘平铺后拨开颗粒','整袋碎粒比例或营养功效'),
    '冲泡变化': ('想知道冲好后有多稠的买家','看米粒和米汤的稀稠程度','同一碗连续拍干料、加水和舀起回落','冲泡用时或营养功效'),
    '裹料展示': ('想给甜品裹椰蓉的买家','区分椰蓉原料与裹好后的小方','先拍椰蓉原料，再连拍滚裹和成品边角','销售的是成品小方或裹料用量'),
    '切面状态': ('在意果肉和表皮差异的买家','看外皮和果肉的颜色差异','同光线拍完整外皮，掰开后保持果肉近景','甜度、含糖量或保健效果'),
}

def brief(name,topic):
    exact={'果仁形态':'核桃(?:仁)?','颗粒外观':'(?:生|熟)?(?:黑|白)?芝麻',
           '冲泡变化':'(?:免(?:炖煮?|煮)(?:冲泡)?)?小米粥','裹料展示':'椰蓉','切面状态':'柿饼'}
    if topic in exact and re.fullmatch(exact[topic],name or ''):
        return BRIEFS[topic]
    return None


def eligible(row,topic):
    import visual_proof
    q=row.get('takeQuality',{})
    return (visual_proof.supports(row,topic) and not row.get('titleRisk')
            and not q.get('still') and not q.get('border') and not q.get('unstable')
            and q.get('hold',0)<1 and row.get('length',0)>=.8)


def preview_length(row,goal,duration):
    """Limit weak texture cutaways in automatic, untimed previews."""
    if re.search(r'\d\s*(?:秒|分)|指定|每条|全部|步骤|过程|开箱|对比|多款|教程|合集',goal):
        return duration
    topic=row.get('visualProof',{}).get('topic')
    if topic not in ('冲泡变化','裹料展示') or not brief(row.get('proof',{}).get('focus'),topic):
        return duration
    if row.get('verified') or (row.get('allowed') and not row.get('trimOnly')):
        return duration
    if eligible(row,topic) and row.get('takeQuality',{}).get('low',99)<3:
        return min(duration,1.78)
    return duration


def detail_pool(rows,goal):
    """Drop redundant weak cutaways only in unscripted, untimed product previews."""
    if not rows or re.search(r'\d\s*(?:秒|分)|指定|每条|全部|步骤|过程|开箱|对比|多款|教程|合集',goal):
        return rows
    if any(r.get('verified') or (r.get('allowed') and not r.get('trimOnly')) or not r.get('takeQuality') for r in rows):
        return rows
    topic=rows[0].get('visualProof',{}).get('topic')
    if not brief(rows[0].get('proof',{}).get('focus'),topic):
        return rows
    if any(r.get('visualProof',{}).get('topic')!=topic for r in rows):
        return rows
    useful=[r for r in rows if eligible(r,topic)]
    if topic=='冲泡变化':
        # A visible liquid alone is not evidence of grain structure.
        useful=[r for r in rows if r.get('pouring') or (r in useful and r['takeQuality'].get('low',0)>=2.4)]
        if not any(r.get('pouring') for r in useful) or sum(eligible(r,topic) for r in useful)<3:
            return rows
    elif topic=='裹料展示':
        # Prefer a clean product close-up over a talking head, milk or a recipe cutaway.
        if not any('手持展示' in r.get('confirmedActions',[]) for r in useful):
            return rows
    else:
        return rows
    if (len(useful)>=4 and sum(min(2.3,r['length']) for r in useful)>=5.5 and
            {r['source'] for r in useful}=={r['source'] for r in rows}):
        return useful
    return rows


def unsupported(topic, goal):
    import intent
    patterns={
        '果仁形态':r'整仁率|整仁比例|百分之百完整|原产地',
        '颗粒外观':r'碎粒率|碎粒比例|零碎粒|一颗不碎|生发|防脱',
        '冲泡变化':r'\d+\s*(?:秒|分钟)(?:钟)?(?:就能|即可|就|内)?(?:冲|泡|吃|喝|出粥)|即冲即食|养胃',
        '裹料展示':r'椰蓉用量|用量比例|每份用量',
        '切面状态':r'含糖量|糖度|无糖|甜度|不加糖',
    }
    return list(dict.fromkeys(word for negative,part in intent.clauses(goal) if not negative
                              for word in re.findall(patterns[topic],part)))


def shot_plan(rows,topic,goal,*,sources=()):
    """Verify each observable cue against selected anchors; do not infer unobserved operations."""
    import visual_proof
    name=next((r['proof']['focus'] for r in rows if r.get('proof',{}).get('feature')==topic
               and r.get('proof',{}).get('focus')), '')
    spec=brief(name,topic)
    if not spec or not any(r.get('takeQuality') for r in rows):
        return {}
    buyer,benefit,retake,limit=spec
    details=[]
    clear=[]
    actions=[]
    for i,r in enumerate(rows,1):
        source=sources[i-1] if i<=len(sources) else {}
        if source and not source.get('inPoint',0)<=r['anchor']<=source.get('outPoint',-1):
            continue
        if r.get('pouring') and topic=='冲泡变化':
            actions.append(i)
        if not eligible(r,topic):
            continue
        if topic=='切面状态' and not visual_proof.persimmon_detail(r):
            continue
        details.append(i)
        zoom=source.get('picture',{}).get('zoom',r.get('coverZoom'))
        if zoom and zoom<=1.55 and not source.get('borderCheck') and r.get('takeQuality'):
            clear.append(i)
    gaps=[]
    unsupported_terms=unsupported(topic,goal)
    if unsupported_terms:
        gaps.append('指定内容缺少依据，暂不承诺'+'、'.join(unsupported_terms))
    if sources and any(s.get('identity')=='运营素材' for s in sources):
        gaps.append('核对包装与所售款式')
    if topic=='裹料展示' and all(r.get('proof',{}).get('detailEvidence',{}).get('role')=='配料应用' for r in rows):
        benefit='仅展示甜品的裹层效果，原料本身待核对'
    if topic=='冲泡变化':
        context=any(r.get('bowlContext') is not None and r['bowlContext']==p.get('anchor')
                    and p.get('source')==r.get('source') for p,r in zip(rows,rows[1:]))
        benefit='看冲好后的米粒和米汤，需核对是否同一碗' if actions else '只看成品稀稠，加水过程待核对' if context else '只看成品稀稠，缺加水过程'
    if topic=='颗粒外观' and all(r.get('proof',{}).get('detailEvidence',{}).get('colour')=='黑芝麻' for r in rows):
        benefit='观察黑芝麻的大小和完整度'
    if topic=='切面状态' and len(details)<2:
        benefit='颜色证据不足，仅展示外观'
    count=len({r.get('assetId') or r['source'] for r in rows})
    if count<2:
        gaps.append('补同款第二份独立实拍')
    if len(clear)<2:
        gaps.append('再补一段清晰卖点近景' if clear else '补两段清晰卖点近景')
    if topic=='冲泡变化' and not actions:
        gaps.append('已取相邻碗景，需核对加水动作和同碗连续性' if context else '缺加水镜头')
    # None of the current model tags alone can verify a complete demonstration.
    gaps.append('待核对或补拍'+retake)
    return dict(product=name,buyer=buyer,benefit=benefit,limit=limit,details=details,
                clear=clear,actions=actions,sourceCount=count,gaps=gaps,unsupported=unsupported_terms,
                scope='外观实拍' if len(details)>=2 else '证据不足')


def copy_for(rows,topic,name,positions,lines,goal):
    """Use only cues actually present on the selected takes."""
    if not brief(name,topic) or not all(r.get('takeQuality') for r in rows):
        return lines
    if not all(eligible(rows[i],topic) for i in positions):
        return lines
    if topic=='果仁形态' and len(positions)>=3:
        question='挑核桃仁看哪里？' if rows[0].get('guarded') else '核桃仁整不整？'
        if '厚度' in goal and '完整' not in goal:
            question='核桃仁有多厚？'
        if rows[0].get('guarded'):
            return (question,'从侧面看厚度','沿着边缘找缺口','再看果仁的轮廓')
        return (question,'近看果仁的厚度','沿着边缘找缺口','对比果仁的大小')
    if topic=='裹料展示' and all(r['proof'].get('detailEvidence',{}).get('role')=='配料应用' for r in rows):
        answer='裹在小方上' if positions[1]==len(rows)-1 and rows[-1].get('guarded') else '看小方表面的椰蓉'
        return ('椰蓉怎么装饰甜品？',answer,'再看边角','看表面的纹理')
    if topic=='冲泡变化' and any(r.get('pouring') for r in rows):
        if len(positions)>=3:
            return ('小米粥冲完有多稠？','看勺里的米粒','再看米汤','你喜欢这种稠度吗？')
    if topic=='颗粒外观' and len(positions)==3 and len(rows)==3:
        grain='黑芝麻' if name=='芝麻' and all(
            r['proof'].get('detailEvidence',{}).get('colour')=='黑芝麻' for r in rows) else name
        question=grain+('碎粒多吗？' if '碎粒' in goal else '颗粒均匀吗？')
        if rows[0].get('guarded') and '碎粒' not in goal:
            question='挑'+grain+'看什么？'
        return (question,'对比颗粒大小','再看有没有碎粒')
    return lines
