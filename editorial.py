"""Offline editorial evidence. Raw OCR and speech stay in clip_evidence, never in cloud prompts."""
import re
from collections import Counter
import clip_evidence
import intent
import selling_evidence as evidence_rules
import library
import visual_proof
import guanghe_check

SYNONYMS = {'龙眼':('桂圆',), '皮蛋':('松花蛋','变蛋'), '桂圆':('龙眼',),
            '松花蛋':('皮蛋',),'面条':('挂面','细面','面饼')}
# Only a controlled noun or an observable property may reach a generated caption.
FILLINGS = ('核桃仁','核桃','莲子','花生','芝麻','豆沙','奶油','巧克力','草莓','芋泥','果酱','蛋黄','红枣','芝士')
SAUCES = ('生抽','老抽','酱油','蚝油','醋','食用油','香油','料酒','豆瓣酱','黄豆酱','辣椒酱','番茄酱')
RISK = re.compile(r'包赔|全网|[0-9.]+\s*元|[¥￥]|下单|加微信|直播间|点击购买|限时|工厂直|厂家直|买一送|购物车|包邮|减肥|降血|治愈|销量第一')
ACTIONS = {
    '夹层展示':'夹层展示','切面展示':'切面展示','铺层':'铺层','淋面':'淋面',
    '切片':'切片','切开':'切开','剥开':'剥开','掰开':'掰开','翻炒':'翻炒','开盖':'开盖',
    '倒入':'倒入','倒水':'倒水','搅拌':'搅拌','冲泡':'冲泡','揭盖':'开盖','烘烤':'烘烤',
    '试吃':'试吃','夹起':'夹起','舀起':'舀起','装碗':'装碗','开袋':'开袋','穿搭':'穿搭',
    '打发':'打发','融化':'融化','成品':'成品','手持展示':'手持展示','裱花':'裱花'}
DETAIL = re.compile(r'局部|特写|手指|近景|切面')
INTERIOR = ('掰开','切开','剥开','切片')


def focus(goal):
    name = library.product_text(goal)
    first = re.split(r'[，,。；;\s\n]',name.strip())[0]
    first = re.sub(r'^(?:我要|推荐|介绍|拍摄|帮我|做个|给我|剪一条|给大家|拍一条)+','',first)
    first = re.sub(r'(短视频|宣传片|视频|混剪)$','',first)
    simple = first if re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9]{2,12}',first) else ''
    import subtitle_product,product_labels
    if simple and product_labels.specific_name(simple)==simple:
        return simple
    precise=subtitle_product.focus(name)
    if precise and subtitle_product.category(precise) in ('小米粥','桂圆抱莲子','枣夹核桃','酱油醋','植物黄油'):
        return subtitle_product.category(precise)
    category=library.target_category(goal)
    if category and simple and re.fullmatch(r'(?:黑|白|熟|生)?'+re.escape(category)+r'(?:糊|丸|油|乳|糕|饼|糖|酥|粉|酱)',simple):
        return simple
    if simple and (not category or re.fullmatch(re.escape(category)+'(?:粥|皮|液|粉|饼|酱|汁|醋|辣|茶|饮料)',simple)):
        return simple
    return category or simple


FEATURES={
    '切面状态':'[溏糖流]心|剥开|掰开|切面|蛋黄',
    '外皮层次':'酥皮|起酥|花边|挞皮|外皮层次',
    '果仁形态':'果仁|核桃仁|剥壳|去壳|整仁',
    '冲泡变化':evidence_rules.BREW,
    '烹饪变化':'翻炒|煮开|下锅|出锅|煮熟',
    '包装细节':'独立包装|开袋|开箱|开盖|包装细节',
    '上身版型':'穿搭|上身|版型|显肩|袖口|衣摆',
}
FORMS=r'醋|膏|酱|汁|粉|饮料|调味料|味饼干|代用品|辣|粥|茶包|口味|糊|丸|油|乳|糕|饼|糖|酥'
FLAVOURS=r'椒盐|原味|麻辣|香辣|奶香味|五香味|海盐味|抹茶味|草莓味|黑酥|水果味'


def requested_topic(goal):
    positive=' '.join(part for negative,part in intent.clauses(goal) if not negative)
    emphasis=re.search(r'(?:卖点|主打|想看|突出|重点|侧重|强调)[^，。；\n]{1,40}',positive)
    if emphasis:
        return next((t for t,pattern in [('夹心结构','夹心|内馅|包裹'),*FEATURES.items()]
                     if re.search(pattern,emphasis[0])),'' )
    return ''


def corroborated_names(item,name,form,speech,words):
    """A shorter product name must come from the original recording in both channels."""
    raw=item.get('_beforeBinding',item)
    import sku_match
    if (not sku_match.same_subject(raw.get('canonical_product'), name) or raw.get('canonical_source')!='OCR+口播'
            or not form or form=='未明确' or raw.get('product_form')!=form):
        return ()
    evidence=[raw.get('canonical_product'), *(raw.get('canonical_evidence') or [])]
    # Only omit a use, never a flavour, main ingredient or physical form.
    short=re.sub(r'(?:拌[面饭粉菜]|炒[菜饭面]|蘸[食料]|烘焙|冲泡|烹饪|烧烤|佐餐|专用)(?=酱|调料|调味料|粉|油|汁)', '',name)
    if short==name or len(short)<3:
        return ()
    labels=[]
    for label in evidence:
        if not isinstance(label,str) or not (label==short or short.endswith('酱') and label==short+'汁'):
            continue
        token=re.escape(label)
        if (label in speech and label in words
                and not re.search(r'(?:不是|并非|不含|不用|替代|不加|不放|不推荐)(?:这款)?'+token,speech+' '+words)
                and not re.search(token+r'(?:味|风味|代用品|粉|饼干|饮料)',speech+' '+words)):
            labels.append(label)
    return tuple(dict.fromkeys(labels))


def source_profile(info,goal,*,canonical_product='',product_form='',item=None):
    import intake_quality
    name=canonical_product or focus(goal)
    speech=clip_evidence.transcript(info)
    words=clip_evidence.screen_text(info)
    text=speech+' '+words
    aliases=(name,*SYNONYMS.get(name,())) if name else ()
    if item and clip_evidence.ready(info):
        aliases+=corroborated_names(item,canonical_product,product_form,speech,words)
    spoken=any(a in speech for a in aliases)
    visible=any(a in words for a in aliases)
    profile=dict(focus=name,canonical_product=name,product_form=product_form,heard=spoken,seen=visible,complete=clip_evidence.ready(info),
                 reason='',caution='',feature='',inside='',flavour='')
    if not name:
        return profile
    import product_labels
    observed = product_labels.food_identity(info)
    if item and item.get('video') and canonical_product:
        import sku_images
        if len(sku_images.usable_views(item)) < 2:
            profile['reason'] = '缺少独立的主体画面，请补充不同角度的实拍'
            return profile
    if (observed and observed[0] != name and observed[0] not in aliases
            and name not in observed[0] and observed[0] not in name and not spoken and not visible):
        profile['reason'] = f'原片实物为{observed[0]}，与目标{name}不符'
        return profile
    profile['detailEvidence']=intake_quality.proof(name,info)
    if profile['detailEvidence'].get('conflict'):
        profile['reason']=profile['detailEvidence']['conflict']
        return profile
    # Compound names must not prove their ingredients. Repeated recipe labels can disprove
    # a weak visual guess, even on a reel with a music-only soundtrack.
    deny=re.search(r'(?:并非|不是)(?:(?:普通的?)?(?:生抽|老抽))?'+re.escape(name),text)
    variants=Counter(re.findall(re.escape(name)+'(?:'+FORMS+')',text))
    advertised=evidence_rules.accessory(text,aliases)
    profile['brewSupported']=evidence_rules.brewing(text,aliases)
    if advertised:
        profile['reason']='原片主推「'+advertised+'」，「'+name+'」只是使用场景'
    elif deny:
        profile['reason']='原片有否定说明「'+deny[0]+'」'
    elif variants and not re.search(re.escape(name)+'(?!'+FORMS+')',text) and (
            variants.most_common(1)[0][1]>=2 or visual_proof.GRAINS.fullmatch(name)):
        profile['reason']='原片反复介绍「'+variants.most_common(1)[0][0]+'」，不能证明「'+name+'」'
    elif name in SAUCES and not spoken and not visible:
        other=Counter(re.findall(r'([\u4e00-\u9fff]{1,4}(?:酱|醋|油|汁|调味料))\s*\d+\s*(?:g|克|ml|毫升)',words,re.I))
        if other and other.most_common(1)[0][1]>=2:
            profile['reason']='配方多次出现「'+other.most_common(1)[0][0]+'」，找不到目标调料'
    if not spoken and not visible and not profile['reason']:
        import subtitle_product
        hit=subtitle_product.detect(info)
        if (hit and hit['strong'] and hit['heard'] and hit['frames']>=2
                and hit['category']!=subtitle_product.category(name)
                and all(a not in hit['name'] and hit['name'] not in a for a in aliases)):
            profile['reason']='字幕和口播都在介绍「'+hit['name']+'」，缺少「'+name+'」的依据'
    if not spoken and not profile['reason']:
        import product_vocab
        terms=[term for term in product_vocab.GROUPS if len(term)>=2 and term not in name
               and term not in ('原料','材料','食材','配料','辅料','主料','调料')
               and name not in term and text.count(term)>=2]
        if terms:
            competitor=max(terms,key=lambda t:(text.count(t),len(t)))
            if speech.count(competitor)>=3 and words.count(competitor)>=2:
                profile['reason']='口播反复介绍「'+competitor+'」，画面列表不能证明目标是「'+name+'」'
            elif not visible:
                profile['caution']='原片多次提到'+competitor+'，未确认目标主体'
    for filling in FILLINGS:
        if (filling in speech and filling in words and
                re.search(r'(?:包裹|包着|包的|夹着|里面是|内馅|夹心|包入|裹着).{0,10}'+filling,speech)
                and not re.search(r'不含|没有|无添加|替代',speech[:80])):
            profile.update(inside=filling,feature='夹心结构')
            if filling not in goal and not re.search(r'夹心|包裹',goal):
                profile['caution']='原片提到夹有'+filling+'，请确认目标是否为夹心款'
            break
    if not profile['feature']:
        requested=requested_topic(goal)
        for feature,pattern in sorted(FEATURES.items(),key=lambda pair:pair[0]!=requested):
            if feature=='冲泡变化' and not profile['brewSupported']:
                continue
            if (spoken or visible) and re.search(pattern,text):
                profile['feature']=feature
                break
    if not profile['reason'] and (spoken or visible):
        # A suggestion to break a seed in a buying guide is not a shot of its interior.
        if visual_proof.GRAINS.fullmatch(name) and profile['feature'] in ('', '切面状态'):
            profile['feature']='颗粒外观'
        if (name=='椰蓉' and not profile['feature'] and '椰蓉小方' in text and
                re.search(r'椰蓉.{0,5}(?:打个滚|滚一圈)|(?:裹|沾|粘|蘸).{0,4}椰蓉',text)):
            profile['feature']='裹料展示'
    flavours=set(re.findall(FLAVOURS,text))
    if len(flavours)>1:
        profile['caution']='原片包含多种口味，请确认取材范围'
    if len(flavours)==1:
        profile['flavour']=next(iter(flavours))
        requested=set(re.findall(FLAVOURS,' '.join(p for n,p in intent.clauses(goal) if not n)))
        if requested and not requested.intersection(flavours):
            profile['reason']='原片口味为'+profile['flavour']+'，与目标不同'
    return profile


def analyze(files,frames,items,keys,goal,*,canonical_product='',product_form=''):
    import flowtrace
    profiles={}
    screens={}
    skipped=[]
    for slot,key in keys.items():
        item=items[slot]
        if files[slot].suffix.lower() not in library.VIDEOS:
            continue
        seconds=item.get('seconds') or max(f.end for f in frames if f.index==slot)
        info=clip_evidence.collect(files[slot],key,seconds,persist=bool(item))
        profiles[slot]=dict(source=slot,revision=item.get('revision'),**source_profile(
            info,goal,canonical_product=canonical_product,product_form=product_form,item=item))
        profile=profiles[slot]
        if product_form:
            import sku_match,product_labels
            if sku_match.form_conflict(item,product_form) or (product_form=='带壳' and
                    product_labels.kernel_evidence(clip_evidence.transcript(info),clip_evidence.screen_text(info))):
                profile['reason']='原片形态与选品不符'
        profile['specific']=evidence_rules.specific(item,profile['focus'],goal)
        screens[slot]=info['screens']
        if profiles[slot]['reason']:
            skipped.append(f'原片 {slot+1} · '+profiles[slot]['reason'])
    if profiles and len(profiles)==len(keys) and all(p['reason'] or p['caution'] and not (p['heard'] or p['seen']) for p in profiles.values()):
        for slot,p in profiles.items():
            if not p['reason']:
                p['reason']=p['caution']
                skipped.append(f"原片 {slot+1} · "+p['reason'])
    if profiles:
        detail='；'.join(skipped) or f'核对 {len(profiles)} 条原片，按画面与原声寻找可展示的细节'
        flowtrace.record('核对原声和画面文字',detail,sourceChecks=list(profiles.values()))
        if len(skipped)==len(keys):
            raise ValueError('未找到能证明目标的原片。'+detail+'。请补充主体、包装或使用过程实拍。')
    return profiles,screens


def candidate_screens(f,path,screens):
    # A lower caption crossing the joined OCR strips can masquerade as a top banner.
    # Check the actual original frame rather than borrowing text from adjacent scenes.
    if (f.anchor is not None and f.safe_top>=.22 and f.safe_bottom==1 and
            not any(f.begin<=s['time']<f.end for s in screens) and
            any(abs(s['time']-f.begin)<.25 or abs(s['time']-f.end)<.25 for s in screens)):
        return [dict(time=f.anchor,lines=clip_evidence.read_frame(path,f.anchor))]
    return screens


def annotate(candidate,objects,actions,rows,profile,screens):
    anchor=candidate.anchor
    original=next((r for r in rows if r['start']<=anchor<r['end']),{})
    verified=bool(original.get('checked') or original.get('manual'))
    at=original.get('actions',[])
    observed=set(original.get('objects',[])) | set(objects)
    supported=[]
    for word in (at if verified else [*actions,*at]):
        action=ACTIONS.get(word)
        if action and (verified or word in at and (word in actions or original.get('astra') or
                original.get('support',{}).get(word,0)>=2)):
            supported.append(action)
    # A utensil alone cannot prove an action.
    if not verified:
        if '人物' not in observed:
            supported=[a for a in supported if a!='试吃']
        if {'夹起','舀起'}<=set(actions+at) or {'筷子','勺子'}<=observed:
            supported=[a for a in supported if a not in ('夹起','舀起')]
    labels=[row for f in screens if candidate.begin<=f['time']<candidate.end for row in f['lines']]
    overlay=[r['text'] for r in labels if r['bottom']>candidate.safe_top+.012
             and r['top']<candidate.safe_bottom-.012 and len(r['text'].strip())>=2]
    if verified and set(supported).intersection({'夹层展示','铺层','淋面','裱花'}) and not profile['feature']:
        profile=dict(profile,feature=evidence_rules.DECORATION)
    return dict(proof=profile,confirmedActions=list(dict.fromkeys(supported)),
                overlay=len(overlay),promo=bool(RISK.search(' '.join(overlay)) or guanghe_check.copy_risk(' '.join(overlay))),
                verified=verified)


def weight(row):
    p=row.get('proof')
    if not p:
        return 0
    return (min(0,max(-6,row.get('detailRank',0)))*.65+4*int(p['heard'])+4*int(p['seen'])+3*int(row['verified'])+
            3*bool(row['confirmedActions'])+2*bool(p['feature'])-
            5*min(row['overlay'],3)-6*bool(p['caution'])+visual_proof.adjust(row))


def coherent(pool):
    """Do not mix explicitly different flavours or fillings just to increase source count."""
    if not any(r.get('proof') for r in pool):
        return pool
    def key(r):
        p=r.get('proof',{})
        return (p.get('flavour',''),p.get('inside',''))
    defend=[r for r in pool if r.get('proof',{}).get('heard') or r.get('proof',{}).get('seen') or r.get('verified')]
    if defend:
        pool=[r for r in pool if r in defend or not r.get('proof')]
    pool=evidence_rules.one_variant(pool)
    forms={r.get('proof',{}).get('detailEvidence',{}).get('form','') for r in pool}
    if len(forms)>1 or '形态冲突' in forms:
        grouped={form:[r for r in pool if r.get('proof',{}).get('detailEvidence',{}).get('form','')==form]
                 for form in forms if form!='形态冲突'}
        if not grouped:
            raise ValueError('核桃去皮状态冲突，请确认同款实拍。')
        pool=max(grouped.values(),key=lambda group:(len({r['source'] for r in group}),sum(r['length'] for r in group)))
    best=max(pool,key=lambda r:(weight(r),r.get('match',0)))
    flavour,inside=key(best)
    if not flavour:
        flavour=next((key(r)[0] for r in sorted(pool,key=weight,reverse=True) if key(r)[0]),'')
    chosen=[r for r in pool if key(r)[0] in ('',flavour) and key(r)[1]==inside]
    clean=[r for r in chosen if not r.get('overlay')]
    if len(clean)>=4 and sum(r['length'] for r in clean)>=6:
        chosen=clean
    return chosen or pool


# Pick a visual question only when the candidate pool can answer it.
PROBES={
    '颗粒外观':'谷物颗粒的大小和颜色特写',
    '裹料展示':'方块甜品表面裹着椰蓉',
    '夹心结构':'手指掰开食物露出里面的夹心馅料特写',
    '切面状态':'手里掰开的两半食物露出流动的内心和横切面',
    '果仁形态':'手里拿着完整果仁展示细节',
    '外皮层次':'酥皮点心的边缘和酥脆的层次特写',
    '冲泡变化':'杯子里冲泡搅拌展示质地',
    evidence_rules.DECORATION:'展示食品的夹层、裱花或表面淋酱的细节',
    '烹饪变化':'锅里正在煮食物的过程',
    '包装细节':'手里打开商品袋子展示包装',
    '上身版型':'模特穿着服装展示衣服的版型细节',
}


def prioritize(pool,frames):
    import matching
    topics=list(dict.fromkeys(r['proof']['feature'] for r in pool if r.get('proof',{}).get('feature')))
    if not topics:
        return
    selected=[r for r in pool if r.get('proof',{}).get('feature')]
    endings=['完整带壳未剥开的蛋','双手剥蛋壳','切成两半露出里面的蛋黄','凉拌皮蛋切成多块摆在盘子上有辣椒配菜']
    eggs=any(r['proof']['focus'] in ('皮蛋','松花蛋','变蛋') for r in selected)
    views={}
    extra=[]
    for r in selected:
        topic=visual_proof.topic_for(r['proof'])
        if topic and topic not in views:
            views[topic]=len(extra)
            extra.extend(visual_proof.prompts(topic,r['proof']['focus']))
    if views:
        extra.extend(visual_proof.DISTRACTORS)
        if '冲泡变化' in views:
            extra.extend(visual_proof.DRY)
            extra.extend(['水壶往杯里倒入一股透明的热水','有红枣的粥','没有配料的黄色粥'])
    scores=matching.similarities([PROBES[t] for t in topics]+['远景全貌','人物面对镜头说话','文字海报广告']+extra+
                                 (endings if eggs else []),
                                 [frames[r['id']-1] for r in selected])
    for i,r in enumerate(selected):
        ix=topics.index(r['proof']['feature'])
        # Relative ranking within a source. Never treat this as product identity.
        r['detailRank']=round(float(scores[ix,i]-max(scores[ix])),2)
        r['detailMargin']=round(float(scores[ix,i]-max(scores[len(topics):len(topics)+3,i])),2)
        topic=visual_proof.topic_for(r['proof'])
        if topic:
            start=len(topics)+3
            offset=start+views[topic]
            rivals=start+2*len(views)
            end=rivals+len(visual_proof.DISTRACTORS)
            if topic=='冲泡变化':
                end+=len(visual_proof.DRY)
            indices=[offset,offset+1,*range(rivals,end)]
            r['visualProof']=visual_proof.classify(r,topic,scores[indices,i])
            if topic=='冲泡变化' and r['proof']['focus']=='小米粥':
                r['pouring']=bool('倒进杯' in r['description'] and scores[end,i]>max(scores[offset:offset+2,i]))
                r['toppingCue']=round(float(scores[end+1,i]-scores[end+2,i]),2)
        if eggs and r['proof']['focus'] in ('皮蛋','松花蛋','变蛋'):
            # Relative semantic order only. Do not promote these predictions to captions.
            values=scores[-len(endings):,i]
            r['phase']=int(values.argmax())
            r['reveal']=round(float(values[2]-max(values[0],values[1],values[3])),2)


def angle(rows):
    return next((r['proof']['feature'] for r in rows if r.get('proof',{}).get('feature')),'')


def arrange(rows,variant):
    if not rows:
        return []
    def rank(r):
        return (weight(r)+max(-10,r.get('detailRank',-5))+min(4,max(-5,r.get('reveal',0)))+
                min(5,max(-6,r.get('detailMargin',0)))+2*bool(DETAIL.search(r['description']))+
                3*bool(set(r.get('confirmedActions',[])).intersection(INTERIOR))+
                min(2,r['length'])+2*min(.75,r['movement']))
    if angle(rows)==evidence_rules.DECORATION:
        finished=[r for r in rows if r.get('verified') and '成品' in r.get('confirmedActions',[])]
        opening=min(finished or rows,key=lambda r:r['anchor'])
        return [opening,*sorted((r for r in rows if r is not opening),key=lambda r:r['anchor'])]
    topic=angle(rows)
    if any(r.get('visualProof',{}).get('topic')==topic for r in rows):
        return visual_proof.sequence(rows,topic,variant)
    opening=max(rows,key=rank)
    if variant%3==1:
        broad=[r for r in rows if not r.get('overlay') and '整体' in r['description']]
        if broad:
            opening=max(broad,key=rank)
    tail=[r for r in rows if r is not opening]
    # Use one continuous sequence at a time. Do not shuttle between unrelated recipes.
    tail.sort(key=lambda r:(r['source']!=opening['source'],r['source'],r['anchor'] or 0))
    if all('phase' in r for r in rows):
        tail.sort(key=lambda r:(r['phase'],r.get('reveal',0) if r['phase']==2 else 0))
        return [opening,*tail]
    if angle(rows) in ('夹心结构','切面状态','果仁形态','外皮层次') and len(tail)>2:
        detail=max(tail,key=rank)
        tail.remove(detail)
        tail.insert(0 if angle(rows)=='夹心结构' else len(tail),detail)
    return [opening,*tail]


# A scene classifier can guide attention. Only corroborated actions can describe a process.
ACTION_LINES = {
    '开袋': '从袋口打开', '开盖': '掀开盖子', '倒入': '倒进去', '倒水': '加水',
    '冲泡': '加水冲开', '搅拌': '轻轻搅一搅', '翻炒': '在锅里翻匀', '融化': '慢慢化开了',
    '舀起': '舀一勺看稀稠', '夹起': '夹起来看一看', '装碗': '盛进碗里',
    '掰开': '掰开看里面', '切开': '切开看里面', '切片': '切片后看厚度', '剥开': '剥开外层',
    '穿搭': '上身看版型', '打发': '打发后看质地', '烘烤': '烘烤时留意颜色',
    '手持展示': '和手指比比大小', '裱花': '挤出花纹', '试吃': '尝一口',
    '切面展示': '里面的纹理更清楚了',
}


def caption_allowed(row, line, goal):
    if not line or row.get('promo') or row.get('overlay') or row.get('proof',{}).get('reason'):
        return False
    if RISK.search(line) or guanghe_check.copy_risk(line) or intent.violates(goal, [], line):
        return False
    # Use the same maximum hold as local_shots. Never truncate a sentence mid-word.
    available = min(3.6, row.get('length', 3) * (0.98 if row.get('takeQuality') else 1.2))
    return len(line) * .16 + .2 <= min(available, row.get('captionSeconds', available))


# Only use labels from accepted visual events. Never turn transcript or OCR into claims.
EVENT_ACTIONS = (
    ('切面|断面|展示内侧', '切面展示'), ('剥壳', '剥壳'), ('切片', '切片'),
    ('切段|切块|切开', '切开'), ('拉伸|拉扯', '拉开'), ('煸炒|翻炒|拌炒', '翻炒'),
    ('煮沸', '煮沸'), ('炖煮|焖煮', '炖煮'), ('捞出', '捞出'), ('盛入碗', '装碗'),
    ('摆盘|装盘|盛盘|盛菜', '装盘'), ('浇料汁|淋汁', '淋汁'), ('夹取', '夹起'),
    ('清洗|洗净', '清洗'), ('去皮|削皮', '去皮'), ('浸泡|泡发', '浸泡'),
    ('铺晒|晾晒', '晾晒'), ('手持|手捏|托举', '手持展示'),
)
EVENT_LINES = {
    '剥壳': '剥去外壳', '拉开': '拉开看里面', '捞出': '捞出来', '装盘': '盛出来，装盘',
    '淋汁': '淋上料汁', '清洗': '先洗一洗', '浸泡': '放进去泡一泡', '去皮': '削去外皮',
    '晾晒': '摊开晾晒', '煮沸': '锅里沸腾了', '炖煮': '在锅里慢慢煮', '成品': '可以上桌了',
}


def event_rows(events, seconds, roles):
    rows = []
    for e, duration, role in zip(events, seconds, roles, strict=True):
        acts = []
        for label in e.get('actions', []):
            if re.search('未见|没有|无法|疑似|可能|不确定|未确认|并非', label):
                continue
            action = ACTIONS.get(label) or next((a for pattern, a in EVENT_ACTIONS
                                                if re.search(pattern, label)), '')
            if action and action != '试吃' and action not in acts:
                acts.append(action)
        rows.append(dict(confirmedActions=acts, objects=e.get('objects', []), role=role, eventShot=True,
                         length=duration, captionSeconds=duration))
    return rows


def narrative(rows, name, goal, lines):
    """Preserve the director's factual lines, then connect actions, details and pairing."""
    used = set(filter(bool, lines))

    def say(i, *options):
        if lines[i]:
            return False
        for line in options:
            if line and line not in used and len(line) <= 16 and caption_allowed(rows[i], line, goal):
                lines[i] = line
                used.add(line)
                return True
        return False

    main = []
    pairs = []
    for i, row in enumerate(rows):
        role = row.get('role', '主片') if row.get('eventShot') else '主片'
        if role == '主片':
            main.append(i)
            continue
        # An illustration must be identified even when the shot is too short for detail.
        objects = set(row.get('objects', []))
        drink = next((word for word in ('茶', '咖啡', '牛奶')
                      if objects & {word, word + '汤', word + '水', word + '液'}), '')
        detail = {'配饮': '来杯' + drink if drink else '配杯饮品', '茶点': '配点茶点',
                  '冲泡': '倒入热水', '备菜': '切点配菜', '佐餐': '配道菜',
                  '备料': '准备配料', '使用': '日常用法'}.get(role, '')
        if role == '佐餐':
            side = next((food for food in ('米饭', '面条', '饺子', '米粉') if food in objects), '')
            if side:
                detail = '配' + side
        if not say(i, '搭配示意·' + detail if detail else '', '搭配示意'):
            lines[i] = '搭配示意'
        if role == '配饮' and drink and drink in lines[i]:
            pairs.append((i, drink))
    if not main:
        return lines

    first, last = main[0], main[-1]
    actions = {i: rows[i].get('confirmedActions', []) for i in main}
    reveals = [i for i in main[1:] if any(a in INTERIOR for a in actions[i])]
    if reveals and lines[first] == name:
        lines[first] = ''
        used.discard(name)
    if pairs and first < pairs[0][0] < last:
        drink = pairs[0][1]
        say(first, name + '配什么喝？', name + '配啥？', name)
        say(last, '一口' + name + '，一口' + drink, '再喝一口' + drink)
    elif reveals:
        say(first, name + '里面什么样？', name)
    if not lines[first] and rows[first].get('eventShot'):
        intro = next((verb + name for act, verb in [('舀起','舀一勺'), ('夹起','夹起'), ('切开','切开')]
                      if act in actions[first]), '')
        say(first, intro, name)

    seen_actions = set()
    for i in main:
        if lines[i]:
            seen_actions.update(a for a in actions[i] if a[:1] in lines[i])
            continue
        if not rows[i].get('eventShot') and (not any(lines[:i]) or i == first):
            continue
        for act in actions[i]:
            if act in seen_actions or (act == '试吃' and not rows[i].get('verified')):
                continue
            choices = []
            if act in INTERIOR:
                if '果肉' in rows[i].get('objects', []):
                    choices.append(act + '，看看果肉')
                choices.append('切片看厚薄' if act == '切片' else act + '看里面')
            if act == '搅拌' and '倒入' in seen_actions:
                choices.append('倒好再搅匀')
            choices.extend([ACTION_LINES.get(act), EVENT_LINES.get(act)])
            if say(i, *choices):
                seen_actions.add(act)
                break
    # The next cut can be discarded by the reading-time or overlay checks.
    if lines[first].endswith('里面什么样？') and not any(any(a in lines[i] for a in INTERIOR) for i in reveals):
        lines[first] = name if caption_allowed(rows[first], name, goal) else ''
    return lines


def event_script(term, events, seconds, roles=None):
    rows = event_rows(events, seconds, roles if roles is not None else ['主片'] * len(events))
    return narrative(rows, term, term, [''] * len(rows))


def scene_lines(rows, name, topic, variant, goal):
    lines = [''] * len(rows)
    used = set()
    def put(i, key, *options):
        if key in used or lines[i]:
            return False
        for line in options:
            if line not in lines and caption_allowed(rows[i], line, goal):
                lines[i] = line
                used.add(key)
                return True
        return False

    # References to an accompaniment do not confer product identity or ingredient claims.
    staples = {'面条': '面', '米饭': '饭', '米粉': '粉', '饺子': '饺子', '蔬菜': '菜'}
    meals = []
    for i, row in enumerate(rows):
        p = row.get('proof', {})
        if p.get('product_form') == '调味料' and (p.get('heard') or p.get('seen') or row.get('verified')):
            objects = set(row.get('objects', []))
            if objects.intersection({'碗', '餐盘', '锅'}):
                meals.extend((i, obj) for obj in staples if obj in objects)
    # One uncorroborated object label in a busy scene is insufficient.
    meals = [(i, obj) for i,obj in meals if (
        sum(obj in r.get('objects', []) for r in rows) >= 2 or
        any(cue + staples[obj] in name for cue in ('拌','配','蘸')) or
        rows[i].get('verified'))]
    granular = sum('干货' in r.get('description', '') for r in rows) >= 2
    closeups = [i for i,r in enumerate(rows) if DETAIL.search(r.get('description',''))]
    if meals:
        opening = f'{name}怎么吃'
    elif granular:
        opening = f'挑{name}，先看颗粒'
    else:
        opening = {
            '切面状态': f'{name}，从外到里看',
            '包装细节': f'{name}的包装',
            '夹心结构': f'看看{name}的夹心',
            '上身版型': f'{name}穿上身',
            '冲泡变化': f'{name}的冲泡过程',
            '果仁形态': f'近看{name}的形状',
            '外皮层次': f'近看{name}的外皮',
        }.get(topic, '')
    first = next((i for i,r in enumerate(rows) if caption_allowed(r,name,goal)), None)
    if first is None:
        return lines
    if meals and any(i > first for i,_ in meals):
        for i, obj in meals:
            bowl = '碗' in rows[i].get('objects',[]) and obj in ('米饭','面条','米粉')
            if i > first and put(i, 'meal', f'来一碗{obj}' if bowl else f'搭配{obj}', f'配{obj}'):
                opening += '？'
                break
    meal_index = next((i for i,line in enumerate(lines) if line), None)
    if not opening or (meals and 'meal' not in used):
        if '舀起' in rows[first].get('confirmedActions', []):
            opening = f'舀一勺{name}'
            used.add('舀起')
        elif DETAIL.search(rows[first].get('description','')):
            opening = (f'近看{name}的表面', f'{name}的纹理，凑近看')[variant % 2]
            if len(closeups) >= 3 and any('手指' in rows[i].get('description','') for i in closeups):
                opening = f'{name}有多厚，别只看正面'
        else:
            opening = name
    put(first, 'opening', opening, name)

    for i, row in enumerate(rows):
        if i <= first or lines[i] or sum(map(bool,lines)) >= 5:
            continue
        if meal_index is not None and i < meal_index:
            if '筷子' in row.get('objects', []) and '筷子' in row.get('description',''):
                put(i, 'prep', '备好一双筷子')
            continue
        acts = row.get('confirmedActions', [])
        for act in acts:
            if act == '试吃' and not row.get('verified'):
                continue
            if act == '手持展示' and put(i, act, '和手指比比大小', '比比大小'):
                break
            if act in ACTION_LINES and put(i, act, ACTION_LINES[act]):
                break
        if lines[i]:
            continue
        desc = row.get('description','')
        detail = DETAIL.search(desc)
        if i-first < 2 or lines[i-1] or any(lines[i+1:i+2]):
            continue
        if topic == '夹心结构' and detail and row.get('proof',{}).get('inside'):
            put(i, 'inside', '里面包着'+row['proof']['inside'])
        elif topic == '切面状态' and (detail or not desc):
            if 'outside' not in used and i < len(rows)//2:
                put(i, 'outside', '先看外层的颜色', '看外层')
            elif i >= len(rows)//2:
                put(i, 'inside', '再比比里外的颜色' if 'outside' in used else '对比里外的颜色', '里外对比')
        elif granular and detail:
            if 'size' not in used:
                put(i, 'size', '摊开比比大小', '比比大小')
            else:
                put(i, 'edge', '再留意有没有碎粒', '留意碎粒')
        elif '手指' in desc and ('手部' in row.get('objects', []) or row.get('verified')):
            put(i, '手持展示', '和手指比比大小', '对比大小')
        elif '手指' in desc and not acts and '舀起' not in used:
            put(i, 'edge', '从边缘看厚薄', '看边缘')
        elif '搅拌' in acts and '搅拌' in used:
            put(i, 'texture', '搅匀了，再看稀稠')
        elif '多个主体同框' in desc and len(closeups) >= 3:
            put(i, 'group', '放在一起对比', '放一起比')
        elif '整体外观' in desc and any(DETAIL.search(r.get('description','')) for r in rows[:i]):
            put(i, 'shape', '再看整体的形状', '再看轮廓')
        elif detail and topic != '烹饪变化' and '舀起' not in used:
            put(i, 'detail', '细看表面的纹理', '看纹理')
        elif '成品' in desc and 'meal' in used and i > meals[0][0]:
            put(i, 'plate', '这一碗就齐了', '开饭了')
    if '别只看正面' in lines[first] and 'edge' not in used:
        lines[first] = name
    return lines


def script(rows,goal,variant):
    if not rows:
        return []
    topic = angle(rows)
    profile = next((r['proof'] for r in rows if r.get('proof',{}).get('feature')), rows[0].get('proof',{}))
    name = profile.get('focus','')
    text = [''] * len(rows)
    if not name:
        return text
    if topic and any(r.get('visualProof',{}).get('topic') == topic for r in rows):
        text = visual_proof.captions(rows,topic,name,goal)
    elif topic == evidence_rules.DECORATION:
        text = evidence_rules.decoration_script(rows,profile.get('specific') or name)
    elif topic == '切面状态' and all('phase' in r for r in rows) and len(rows) >= 6:
        # The existing interior phase model supplies the order, not the degree of doneness.
        text[0] = f'{name}的切面'
        exposed = [i for i,r in enumerate(rows) if i >= 3 and r['phase'] == 2]
        if exposed:
            center = max(exposed,key=lambda i:rows[i].get('reveal',0))
            if center >= 4:
                text[max(2,center//3)] = '先看蛋白透不透'
            text[center] = '再看蛋黄的稠度'
            if center < len(rows)-2:
                text[-1] = '溏心和实心，差在这里'
    else:
        text = narrative(rows, name, goal, scene_lines(rows,name,topic,variant,goal))
    seen = set()
    for i,line in enumerate(text):
        if line in seen or not caption_allowed(rows[i],line,goal):
            text[i] = ''
        elif line:
            seen.add(line)
    # A filtered answer must never leave a question hanging.
    for i, line in enumerate(text):
        if line.endswith(('？','?')) and not any(t and not t.endswith(('？','?')) for t in text[i+1:]):
            text[i] = name if i == 0 and name not in text and caption_allowed(rows[i],name,goal) else ''
    return text


def strategy(pool,shots,goal,*,sources=()):
    rows=[r for s in shots for r in pool if s.source==r['source'] and s.anchor==r['anchor']]
    topic=angle(rows)
    hints=list(dict.fromkeys(r['proof']['caution'] for r in rows if r.get('proof',{}).get('caution')))
    requested=requested_topic(goal)
    if requested and requested!=topic:
        hints.append('没有找到能证明「'+requested+'」的原片。')
    if not topic:
        hints.append('尚缺能证明卖点的操作或细节特写。')
    lines=[s.text for s in shots if s.text]
    visual=any(r.get('visualProof',{}).get('topic')==topic for r in rows)
    if visual and len(lines)<2:
        hints.append('缺少能回答开头的清晰近景，请补拍'+topic+'。')
    if not sources:
        gap=guanghe_check.footage_gap(pool,shots)
        if gap:
            hints.append(gap)
    if sources:
        if len({s['assetId'] for s in sources if s.get('assetId')})==1:
            hints.append('只有一条来源，请补同款的另一机位实拍。')
        soft=[str(i) for i,s in enumerate(sources,1) if s.get('picture',{}).get('zoom',1)>1.55]
        if soft:
            subject={'颗粒外观':'颗粒大小和碎粒','切面状态':'切开后内部纹理','裹料展示':'甜品表面的裹料',
                     '冲泡变化':'冲好后的状态','果仁形态':'果仁边缘和厚度'}.get(topic,'商品主体')
            hints.append('第'+'、'.join(soft)+'镜放大过多，请补拍'+subject+'的高清全屏近景，主体居中并留出字幕区域。')
    evidence=[]
    for i,r in enumerate(rows,1):
        p=r.get('proof',{})
        clues=[k for k,ok in [('原声',p.get('heard')),('画面文字',p.get('seen')),('人工复核',r.get('verified'))] if ok]
        if visual:
            if not visual_proof.supports(r,topic) or not shots[i-1].text:
                continue
            clues.append('近景匹配（模型）')
        if clues and (p.get('feature') or r.get('confirmedActions')) and (shots[i-1].text or r.get('confirmedActions')):
            evidence.append(f'第{i}镜 · 原片{r["source"]+1} {r["anchor"]:.1f}秒 · '+ '、'.join(clues))
    if topic==evidence_rules.DECORATION and '中间这一层是果酱' in lines and '表面淋上果酱' in lines:
        topic='夹层和表面都有果酱'
    subject=next((r['proof']['specific'] for r in rows if r.get('proof',{}).get('specific')),None)
    buyer='想知道夹层里有什么的买家' if topic=='夹层和表面都有果酱' else '关注'+(topic or '实际外观')+'的买家'
    benefit=topic or '外观预览，购买理由待确认'
    import product_story
    coverage=product_story.shot_plan(rows,topic,goal,sources=sources)
    if visual and len(lines)>1:
        buyer={'颗粒外观':'在意颗粒完整度的买家','切面状态':'想看清内外差别的买家',
               '冲泡变化':'在意冲好后稀稠程度的买家','果仁形态':'在意果仁厚度和完整度的买家',
               '裹料展示':'想看椰蓉裹在甜品上是什么效果的买家'}.get(topic,buyer)
        benefit=' → '.join(lines[1:])
        facts=[r['proof']['detailEvidence'] for r in rows
               if r.get('proof',{}).get('detailEvidence',{}).get('topic')==topic and visual_proof.supports(r,topic)]
        if facts:
            fact=facts[0]
            benefit=fact['view']+' · '+benefit
            advice='' if coverage else '建议补拍'+fact['retake']+'。'
            hints.append(advice+'现有画面不能证明'+fact['limit']+'。')
            if fact.get('role'):
                hints.append('这是配料应用场景，需另拍原料确认销售主体。')
    for i,r in enumerate(rows,1):
        q=r.get('takeQuality')
        if q and (q['unstable'] or q['still'] or q['border'] or q.get('hold',0)>=.5):
            risk='疑似留边' if q['border'] else '画面变化小' if q['still'] or q.get('hold',0)>=.5 else '细节不稳定'
            hints.append(f'第{i}镜{risk}，请核对前后画面或补拍稳定近景。')
    if coverage:
        buyer=coverage['buyer']
        benefit=coverage['benefit']+' · '+' → '.join(lines[1:])
        hints.insert(0,f"{coverage['scope']} · {coverage['sourceCount']}份原片 · 匹配{len(coverage['details'])}镜 · 清晰候选{len(coverage['clear'])}镜。"+'，'.join(coverage['gaps']))
    return dict(product=subject or focus(goal) or goal[:40],buyer=buyer,coverage=coverage,
                problem=lines[0] if lines else '需要可用的实拍说明',
                benefit=benefit,
                evidence='；'.join(evidence[:4]) or '仅有画面推测，核对后再用',
                missing='；'.join(hints))


def normalized(line):
    return re.sub(r'[^\w]','',line).lower()


def overlap_caption(detected,caption):
    from difflib import SequenceMatcher
    first,second=normalized(detected),normalized(caption)
    return bool(first and second and (first in second or second in first or
                SequenceMatcher(None,first,second,autojunk=False).ratio()>=.72))


def review(movie,sources,shots,trace,edit,report):
    """Only measured results from the finished take. Never substitute the unrendered script."""
    import subprocess
    from difflib import SequenceMatcher
    import logging
    if not trace.get('sourceChecks'):
        return
    pool=trace['inventory']
    checks={p['source']:p for p in trace['sourceChecks']}
    warnings=report['warnings']
    problems=report['problems']
    reviewed=[]
    matched=[]
    spoken=[]
    evidence=set()
    checked=set()
    def issue(pos,reason,repair=True):
        stamp=f"第{pos+1}镜 {sources[pos]['start']:.1f}秒 · "
        problems.append(stamp+reason)
        if repair:
            reviewed[pos]['replace']=True
    for i,(s,shot) in enumerate(zip(sources,shots,strict=True)):
        pos=shot['source']
        profile=checks.get(pos,{})
        row=next((r for r in pool if r['source']==pos and r['anchor']==shot['anchor']),{})
        matched.append(row)
        caption=shot['text']
        result=dict(start=s['start'],end=s['end'],shot=i+1,replace=False,
                    topic=row.get('proof',{}).get('feature',profile.get('feature','')),action=row.get('confirmedActions',[]))
        reviewed.append(result)
        if profile and not s.get('commonAction'):
            if profile['reason']:
                issue(i,profile['reason'])
            if profile['caution'] and pos not in checked:
                issue(i,profile['caution'],False)
            if not profile['complete'] and pos not in checked:
                issue(i,'原声或画面文字未分析完，需复核来源。',False)
            if profile['heard'] or profile['seen'] or row.get('verified') or s.get('sku') or s.get('confirmation'):
                evidence.add(pos)
            elif pos not in checked:
                issue(i,'这条原片缺少可核对的主体线索。',False)
            checked.add(pos)
            if trace.get('editorialPlan') and not row:
                issue(i,'选镜不在本次分析范围内。')
        if caption and trace.get('editorialPlan'):
            error=evidence_rules.mismatch(caption,profile,row)
            if error:
                issue(i,error,False)
            visual_topic=visual_proof.topic_for(profile)
            if visual_topic and not visual_proof.supports(row,visual_topic):
                issue(i,'本镜缺少「'+visual_topic+'」的近景支持，请更换画面或撤掉解说。')
            anchor=shot.get('anchor')
            if visual_topic and (anchor is None or not s.get('inPoint',-1)<=anchor<=s.get('outPoint',-1)):
                issue(i,'解说的依据时间点未落在实际选段内。')
        if caption and edit.voice:
            spoken.append(i)
        if caption:
            for term,action in [('尝一口','试吃'),('夹起来','夹起'),('舀一勺','舀起'),('在锅里翻','翻炒')]:
                if term in caption and action not in result['action'] and not s.get('commonAction'):
                    issue(i,'缺少与口播对应的'+action+'动作，需重新选镜。')
        try:
            samples=[]
            times=[s['start']+(s['end']-s['start'])*fraction for fraction in (.2,.5,.8)]
            if trace.get('editorialPlan'):
                offset=min(.08,(s['end']-s['start'])*.1)
                # Short bursts of old captions often survive only at a cut boundary.
                times.insert(0,s['start']+offset)
                times.append(s['end']-offset)
            for at in times:
                lines=clip_evidence.read_frame(movie,at)
                residue=[line for line in lines if not (edit.subtitles and overlap_caption(line['text'],caption))
                         and len(normalized(line['text']))>=2 and '场景示意' not in line['text']]
                risk=guanghe_check.copy_risk(' '.join(line['text'] for line in lines))
                if not risk and any(RISK.search(line['text']) for line in residue):
                    risk='保留了原片的营销或价格文字，请换干净原片。'
                if not risk and (len(residue)>=2 or any(line['bottom']>.64 and line['top']<.97 for line in residue)):
                    risk='原片文字干扰主体或新字幕，需更换干净画面。'
                samples.append(dict(at=round(at,3),extra=len(residue),risk=risk))
            result['textChecks']=samples
            result['extraText']=max(row['extra'] for row in samples)
            flagged=next((sample for sample in samples if sample['risk']),None)
            if flagged:
                issue(i,f"抽检 {flagged['at']:.2f}秒 · "+flagged['risk'])
            elif result['extraText']:
                warnings.append(f"第{i+1}镜 {s['start']:.1f}秒 · 仍有其他文字，核对品牌与贴字。")
        except (OSError,ValueError,RuntimeError,ImportError,clip_evidence.engine.cv2.error) as exc:
            logging.warning('成片文字复核失败 (%s)',type(exc).__name__)
            issue(i,'成片文字抽检未完成。',False)
    if not evidence and not checked:
        problems.append('没有可交叉核对的主体线索，请补包装或主体实拍。')
    if trace.get('editorialPlan'):
        if matched and all(matched):
            import product_story
            coverage=product_story.shot_plan(matched,angle(matched),trace.get('goal',''),sources=sources)
            if coverage:
                report['productCoverage']=coverage
                if coverage['unsupported']:
                    problems.append('指定卖点缺少可验证依据：'+'、'.join(coverage['unsupported']))
                if len(coverage['details'])<2:
                    problems.append('缺少两段可对应商品卖点的实拍，请补拍后重剪。')
        if shots and shots[0]['text'].endswith(('？','?')) and not any(
                s['text'] and not s['text'].endswith(('？','?')) for s in shots[1:]):
            problems.append('开场只有提问，缺少画面对应的解说回答。')
        specific={checks.get(s['source'],{}).get('specific') for s in shots}
        if len(specific-{None,''})>1:
            problems.append('成片混用了不同的商品款式，请按同款重新选镜。')
        requested=requested_topic(trace.get('goal',''))
        if requested and not any(row['topic']==requested for row in reviewed):
            problems.append('未找到指定卖点「'+requested+'」的依据。')
        if not any(row['topic'] for row in reviewed) or sum(bool(s['text']) for s in shots)<2:
            problems.append('卖点缺少对应实拍或解说，请补充使用过程、结构或结果特写。')
        if not shots[0]['text']:
            problems.append('开头缺少能引出卖点的内容。')
    if any(s.get('identity')=='运营素材' for s in sources):
        warnings.append('使用标记仅表示可取材，发布前需核对所售款式与原片。')
    if spoken:
        spans=[(sources[i]['start'],sources[j]['start'] if j<len(sources) else sources[-1]['end'])
               for i,j in zip(spoken,spoken[1:]+[len(sources)])]
        try:
            state,lines=clip_evidence.transcribe(movie,spans)
            if state!='ready' or len(lines)!=len(spoken):
                raise ValueError('无法复核口播')
            for i,line in zip(spoken,lines):
                expected=normalized(shots[i]['text'])
                actual=normalized(line['text'])
                similarity=SequenceMatcher(None,expected,actual,autojunk=False).ratio()
                reviewed[i]['voiceMatch']=round(similarity*100)
                if not actual or similarity<.54:
                    issue(i,'成片语音与文案转写不一致，请回听该句。',False)
                elif similarity<.78:
                    warnings.append(f"第{i+1}镜 {sources[i]['start']:.1f}秒 · 请复听读音。")
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            logging.warning('成片原声复核失败 (%s)',type(exc).__name__)
            problems.append('未成功回听合成口播，请人工复核。')
    report['editorial']=reviewed
    report['evidenceSources']=len(evidence)
    report['problems']=list(dict.fromkeys(problems))
    report['warnings']=list(dict.fromkeys(warnings))
