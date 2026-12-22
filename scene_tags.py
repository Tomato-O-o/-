"""Multi-label scene estimates, calibrated against the local library, never product proof."""
from functools import lru_cache
from engine import np
import re
import library
import shot_index
import intent

OBJECTS={
    '蓝莓':['新鲜蓝莓深蓝色浆果'],
    '黄油':['切一块淡黄色黄油块','锅里放入了一块黄油','烘焙用的黄油打发'],
    '糖浆':['锅里熬煮糖浆焦糖液体'],'裱花袋':['手挤裱花袋'],'烤盘':['烘焙用的烤盘'],
    '蛋挞':['葡式蛋挞酥皮蛋挞','奶油水果蛋挞挞皮'],'奶油':['裱花袋挤出奶油花朵'],
    '鸡蛋':['锅里的金黄煎鸡蛋荷包蛋','碗里打入的生鸡蛋蛋黄','金黄色炒鸡蛋和鸡蛋液'],
    '碗':['盛着食物的陶瓷碗有清楚的碗边','把碗里的食材倒出来'],
    '锅':['厨房里灶台上的炒锅','煮东西的锅和锅沿'],
    '锅铲':['拿着锅铲炒菜'], '筷子':['用筷子夹食物'], '勺子':['用勺子舀起食物'],
    '辣椒':['切好的红辣椒和青辣椒'],'葱':['切好的绿色葱花'],
    '肉':['正在烹饪肉末肉丝肉片','生鲜红肉和切成块的牛羊肉','炖好的带骨熟肉和肉块'],
    '菜刀':['手握菜刀正在砧板上切菜'],'白萝卜':['白萝卜整根和切块的萝卜'],
    '八角':['星形八角大料香料特写'],'桂皮':['卷成筒的桂皮肉桂香料'],
    '花椒':['盘中干花椒粒特写'],'香料':['烹饪用的干香料八角桂皮花椒'],
    '料包':['手里拿着白色无纺布炖肉调料包'],'肉汤':['一锅煮熟的肉块和肉汤'],
    '包装':['商品袋子外包装标签'], '手部':['手指拿着商品展示'], '人物':['出镜人物的脸部正脸'],
    '杯子':['水杯杯口玻璃杯'], '瓶子':['瓶装产品瓶子瓶口'], '餐盘':['盘子里装的成品菜'],
    '面条':['锅中或碗里有面条'], '米饭':['碗里装满熟米饭'],'食用油':['食用油倒出来'],
    '黑豆':['黑色豆子黑豆'], '核桃':['剥壳的核桃仁'],'花生':['一盘花生米'],'红枣':['红枣干大枣'],
    '牛奶':['牛奶倒入杯子'], '水果':['新鲜水果'], '蔬菜':['绿色叶子蔬菜'],
    '衣服':['服装展示穿搭全身'], '爆米花':['一堆爆米花成品'],
    '鞋子':['展示运动鞋鞋子'], '背包':['提着手提包或背包'], '电器':['厨房小家电机器'],
    '桌面':['商品摆在桌子上'], '户外':['户外风景或果园'], '原料':['散装未加工的食材原料'],
}
ACTIONS={
    '切肉':'手拿菜刀在案板上切肉块肉片','煮肉':'锅中正在煮肉炖肉汤',
    '吃肉':'人物拿着肉正在大口吃肉啃骨头','吃面':'人正在用筷子吃面条',
    '切菜':'手拿菜刀在砧板上切蔬菜','盛汤':'勺子从锅里舀汤盛汤',
    '调料展示':'展示烹饪用的干香料和调味料特写',
    '切片':'用刀切成薄片','打发':'打蛋器搅拌打发奶油黄油','裱花':'挤裱花袋在烤盘上挤花',
    '挤奶油':'裱花袋往点心上挤出白色奶油','烘烤':'烤箱里烘烤点心',
    '煎蛋':'在锅里煎荷包蛋煎鸡蛋','打蛋':'碗中搅打鸡蛋液','炒蛋':'锅铲翻炒鸡蛋块',
    '热锅':'开火加热空锅','切葱':'用刀切葱花','洗菜':'水龙头下洗蔬菜',
    '盛饭':'用勺子把米饭盛到碗里','倒水':'正在倒入清水水流','装碗':'食物盛在碗中展示',
    '倒油':'从油瓶倒出食用油','翻炒':'锅铲翻炒锅里的菜','搅拌':'搅拌碗中的食材',
    '开袋':'双手撕开食品包装袋','试吃':'人正在咬一口食物','倒入':'从容器里倒出食材到锅或碗里',
    '夹起':'筷子夹起食物','开盖':'手揭开锅盖','掰开':'双手掰开展示里面',
    '穿搭':'模特穿搭衣服展示上身','冲泡':'热水冲泡杯中的粉末','切开':'刀切开食材',
    '舀起':'勺子从碗里舀起食物','成品':'一盘做好的成品菜特写','沸腾':'锅中沸腾冒泡',
    '手持展示':'手握着商品向镜头展示','细节':'商品局部的材质纹理特写',
}
DISTRACTORS={
    '其他干货':['一堆黑色桑葚干果','一堆粉末状的辣椒粉调料粉','干红辣椒辣椒段'],
    '肉块展示':['砧板上展示还没切的整块肉','生肉块放在桌面上'],
    '锅中翻炒':['锅铲正在翻炒肉块','锅里油炸食物'],
}
GROUPS={**OBJECTS,**{k:[v] for k,v in ACTIONS.items()},**DISTRACTORS}
LABELS=[*OBJECTS,'蛋糕',*ACTIONS]


@lru_cache(maxsize=1)
def classifier():
    from video_index import text_vectors
    terms=[q for vals in GROUPS.values() for q in vals]
    matrix=text_vectors(terms)
    _,base=library.indexed()
    if base is None or len(base)<24:
        return matrix,34.,4.
    raw=base.reshape(-1,512)@matrix.T*100
    return matrix,raw.mean(0),np.maximum(raw.std(0),2.0)


def scores(features):
    matrix,means,std=classifier()
    raw=features@matrix.T*100
    z=(raw-means)/std
    out={}
    start=0
    for name,terms in GROUPS.items():
        end=start+len(terms)
        out[name]=np.max(np.minimum(z[:,start:end],(raw[:,start:end]-29)/3.2),axis=1)
        start=end
    return out


def repeated_cake_views(features):
    import categories
    if len(features)<2 or features.shape[-1]!=512:
        return np.zeros(len(features),dtype=bool)
    hits=categories.cake_views(features)
    return hits if hits.sum()>=2 else np.zeros_like(hits)


def describe(features):
    values=scores(features)
    cake=repeated_cake_views(features)
    result=[]
    for i in range(len(features)):
        limits={'锅':1.9,'碗':1.65,'鸡蛋':2.55,'食用油':3.0,'锅铲':2.7,'面条':2.35,
                '料包':3.6,'肉':2.55,'桂皮':3.1,'花椒':2.7,'八角':2.7,'香料':2.6,
                '黄油':3.1,'烤盘':3.0,'爆米花':3.35,'蛋挞':2.6,'奶油':2.85,'糖浆':2.9}
        objects=sorted((k for k in OBJECTS if values[k][i]>=limits.get(k,2.25)),key=lambda k:-values[k][i])[:6]
        if cake[i] and '蛋挞' not in objects:
            objects=['蛋糕',*objects[:5]]
        for spice in ('八角','花椒','桂皮'):
            if spice in objects and (values[spice][i] < values['其他干货'][i]+.4 or
                                     values['香料'][i] < 2.2):
                objects.remove(spice)
        support={'切菜':('菜刀','蔬菜'),'盛汤':('勺子',),'调料展示':('香料',),
                 '煎蛋':('鸡蛋','锅'),'炒蛋':('鸡蛋','锅'),'打蛋':('鸡蛋',),
                 '舀起':('勺子',),'夹起':('筷子',),'穿搭':('衣服',),'倒油':('食用油',),
                 '翻炒':('锅',),'热锅':('锅',),'装碗':('碗',),'裱花':('裱花袋',),'挤奶油':('奶油',),
                 '手持展示':('手部',),'盛饭':('米饭',),'开袋':('包装',),'冲泡':('杯子',)}
        if '鸡蛋' in objects and any(k in objects and values[k][i]>values['鸡蛋'][i] for k in ('黄油','爆米花','蛋挞')):
            objects.remove('鸡蛋')
        # Require independent visual evidence for a compound action.
        def strong(name,level):
            return values[name][i]>=level
        compound={
            '切肉': (strong('肉',2.3) and strong('菜刀',1.5) and strong('切肉',2.4)
                   and values['切肉'][i]>=values['肉块展示'][i]-.25
                   and values['切肉'][i]>values['锅中翻炒'][i], ['菜刀','肉']),
            '煮肉': (strong('煮肉',1.85) and strong('肉汤',2.3)
                   and values['煮肉'][i]>=values['锅中翻炒'][i], ['肉','肉汤']),
            '吃肉': (strong('吃肉',2.65) and strong('试吃',1.55) and
                   values['吃肉'][i]>values['吃面'][i]+.5, ['人物','肉']),
            '吃面': (strong('吃面',2.65) and strong('人物',1.5) and strong('面条',1.1), ['人物','面条']),
        }
        acts=[k for k in ACTIONS if k not in compound and values[k][i]>=2.6
              and all(x in objects for x in support.get(k,()))]
        for name,(accepted,labels) in compound.items():
            if accepted:
                acts.append(name)
                objects=list(dict.fromkeys(labels+objects))[:6]
        if strong('香料',2.2) and set(objects).intersection(('八角','花椒','桂皮')):
            acts.append('调料展示')
            objects=list(dict.fromkeys(['香料','调料']+objects))[:8]
        acts=sorted(set(acts),key=lambda k:(-values[k][i],k))[:2]
        if '煎蛋' in acts and '炒蛋' in acts:
            acts=acts[:1]
        if '蛋挞' in objects and values['蛋挞'][i]>values['鸡蛋'][i] and '锅' not in objects:
            acts=[k for k in acts if k not in ('煎蛋','炒蛋')]
        result.append((objects,acts))
    return result


@lru_cache(maxsize=1400)
def _segments(key,path,stamp):
    edges,features=shot_index.get(key)
    try:
        extra=shot_index.temporal(path,stamp)
        if extra is not None:
            import multiframe
            return [dict(start=round(float(a),3),end=round(float(b),3),time=round(float(t),3),**row)
                    for (a,b,t),row in zip(edges,multiframe.classify(
                        features,extra,shot_index.detailed(path,stamp)),strict=True)]
    except (OSError,ImportError,ValueError,KeyError,RuntimeError) as exc:
        import logging
        logging.warning('多帧特征不可用，使用基础标签 %s (%s)',key[:8],type(exc).__name__)
    return [dict(start=round(float(a),3),end=round(float(b),3),time=round(float(t),3),
                 objects=objects,actions=acts)
            for (a,b,t),(objects,acts) in zip(edges,describe(features))]


def aligned_samples(found, samples, previous):
    """Move only known earlier samples to the single child containing their actual frame."""
    def signature(row):
        return row['start'],row['end'],row['time']
    current={signature(s):i for i,s in enumerate(found)}
    prior={tuple(round(float(t),3) for t in edge) for edge in previous}
    result={}
    for sample in samples:
        if not sample['objects'] and not sample['actions']:
            continue
        sig=signature(sample)
        point=sample.get('sampleTime',sample['time'])
        if not sample['start']<=point<sample['end']:
            continue
        i=current.get(sig)
        if i is None and sig in prior:
            i=next((j for j,s in enumerate(found) if s['start']<=point<s['end'] and
                    min(s['end'],sample['end'])-max(s['start'],sample['start'])>=
                    .5*(s['end']-s['start'])),None)
        if i is not None:
            distance=abs(found[i]['time']-point)
            if i not in result or distance<result[i][0]:
                result[i]=(distance,sample)
    return {i:v[1] for i,v in result.items()}


def combine_sample(row, remote):
    """Only augment detailed rows. A local vote never becomes an Astra observation."""
    if not row.get('detailed'):
        return dict(remote,astra=True)
    import multiframe
    observed=remote['objects']+remote['actions']
    support=row['support']
    forbidden={name for group in multiframe.EXCLUSIVE if set(group).intersection(observed)
               for name in group if name not in observed}
    local={}
    for field in ('objects','actions'):
        local[field]=[name for name in row[field] if name not in forbidden and support.get(name,0)>=2]
    local['actions']=[name for name in local['actions'] if not forbidden.intersection(
        multiframe.REQUIRES.get(name,()))]
    # A momentary pose can coexist with a sustained action. Keep corroborated motion,
    # but don't turn adding ingredients or plating into a frying sequence.
    if remote['actions']:
        transfer=any(re.search('倒|淋|撒|挤入|装盘|盛出|下锅',a) for a in remote['actions'])
        local['actions']=[name for name in local['actions'] if name in remote['actions'] or (
            support[name]==3 and not (transfer and name in ('翻炒','煎蛋','炒蛋','打蛋','搅拌')))]
    combined={k:list(dict.fromkeys(remote[k]+local[k]))[:8] for k in local}
    votes={name:support[name] for field in local for name in local[field] if name in combined[field]}
    return dict(row,**combined,astra=True,sampleTime=remote.get('sampleTime',remote['time']),
                observed=observed,support=votes)


def segments(item):
    if not item.get('video') or item.get('archived') or not re.fullmatch('[a-f0-9]{64}',item.get('id','')):
        return []
    key=item['id']
    cached=shot_index.get(key)
    if cached is None:
        return []
    path=shot_index.path_for(key)
    found=item['checkedSegments'] if item.get('replaceSegments') else _segments(key,path,path.stat().st_mtime_ns)
    remote_rows=item.get('_astraShots',[])
    prior=shot_index.prior_index(path,path.stat().st_mtime_ns) if (
        remote_rows and found and found[0].get('detailed')) else None
    sampled=aligned_samples(found,remote_rows,prior[0] if prior else [])
    result=[]
    for i,row in enumerate(found):
        checked=next((s for s in item.get('checkedSegments',[]) if
                      abs(s['start']-row['start'])<.01 and abs(s['end']-row['end'])<.01),None)
        edit=item.get('shotEdits',{}).get(str(i))
        labels=edit or checked
        remote=sampled.get(i)
        if not labels and remote:
            result.append(combine_sample(row,remote))
            continue
        result.append(dict({k:v for k,v in row.items() if k not in ('support','uncertain')},
                           manual=bool(edit),checked=bool(checked),
                           objects=labels['objects'],actions=labels['actions']) if labels else row)
    return result


def match_filter(rows,goal):
    words=[k for k in LABELS if k in goal]
    if not words:
        return []
    return [row for row in rows if all(k in row['objects']+row['actions'] for k in words)]


def conflict(item,goal):
    denied=intent.restrictions(goal)
    if not denied:
        return ''
    selected=windows(item,goal)
    if selected is not None:
        return '' if selected else '没有符合要求的片段'
    names=[a for a,_,_ in library.common_ranges(item)]
    names.extend([item.get('tags',''),item.get('category','')])
    for row in segments(item):
        names.extend(row['actions']+row['objects'])
    hit=intent.violates(goal,names,' '.join(names))
    if hit:
        return hit
    # A forbidden object may be in the background of a positive action.
    cached=shot_index.get(item['id']) if re.fullmatch('[a-f0-9]{64}',item.get('id','')) else None
    if cached:
        values=scores(cached[1])
        for name in denied & OBJECTS.keys():
            if any(v>=1.8 and str(i) not in item.get('shotEdits',{}) for i,v in enumerate(values[name])):
                return name
    return ''


class ExcludedContent(ValueError):
    """The individual render contains an excluded cue."""


def verified_takes(takes,batch,goal):
    kept=[]
    blocked=[]
    for i,(movie,timing,record) in enumerate(takes,1):
        try:
            verify(movie,goal,timing['sources'],record['export'])
        except ExcludedContent as exc:
            blocked.append(f'候选 {i} · '+str(exc))
            continue
        kept.append((movie,timing,record))
    if not blocked:
        return takes,batch
    if not kept:
        raise ValueError(' '.join(blocked))
    passed=sum(not r['inspection']['problems'] for _,_,r in kept)
    return kept,dict(batch,accepted=passed,previews=len(kept)-passed,
                     shortfall=f'保留 {len(kept)} 版，另有版本命中排除项。',
                     attempts=[*batch.get('attempts',[]),*blocked])


def verify(movie,goal,sources,shots):
    groups=set()
    for source in sources:
        if source.get('conflict'):
            raise ValueError('素材存在使用限制或同款编号冲突，请重新选材。')
        key=source.get('assetId')
        if source.get('from')=='生成':
            continue
        try:
            item=library.entry(key,True) if key else None
        except ValueError:
            item=None
        if item and (item['archived'] or intent.DENIED.search(item['tags'])):
            raise ValueError('素材已移出或限制使用。')
        if (source.get('usage') or intent.strict(goal) or intent.LICENSE.search(goal)) and not (item and library.licensed(item)):
            raise ValueError('使用状态有变化，请重新选材。')
        if source.get('commonAction') and intent.strict(goal):
            raise ValueError('指定同款时不能加入其他商品的通用镜头。')
        if not source.get('commonAction'):
            spans=windows(item,goal) if item else None
            if spans is not None and not any(s['start']-.01<=source.get('inPoint',-1) and
                                              source.get('outPoint',601)<=s['end']+.01 for s in spans):
                raise ValueError('成片取材超出了对应商品的片段范围，请重新选镜。')
            groups.add(library.editing_group(item, goal) if item else '')
    intent.verify_group(goal,groups)
    denied=intent.restrictions(goal)
    if not denied:
        return
    labels=[s.get('commonAction','') for s in sources]
    words=' '.join([*labels,*[s.get('text','') for s in shots]])
    if intent.violates(goal,labels,words):
        raise ExcludedContent('分镜或文案包含已排除的内容。')
    from engine import ff
    buf=ff('-i',str(movie),'-vf','fps=2,scale=224:224','-pix_fmt','rgb24','-f','rawvideo','-')
    frames=np.frombuffer(buf,dtype=np.uint8).reshape((-1,224,224,3))
    for i in range(0,len(frames),12):
        for j,(objects,actions) in enumerate(describe(shot_index.encode(list(frames[i:i+12])))):
            found=intent.violates(goal,objects+actions,' '.join(objects+actions))
            if found:
                raise ExcludedContent(f'成片约 {(i+j)/2:.1f} 秒疑似含有已排除的「{found}」，未保存，请换镜。')


# Each product has to win in several distinct views, independently of other products.
PRODUCTS=('黄油','爆米花','核桃','花生','黑豆','红枣','蛋挞','面条','牛奶','米饭','辣椒',
          '鸡蛋','食用油','杯子','背包','鞋子','衣服')
@lru_cache(maxsize=1400)
def visual_products(key,path,stamp):
    cached=shot_index.get(key)
    if not cached:
        return ()
    bounds,features=shot_index.prior_index(path,stamp) or cached
    values=scores(features)
    votes=np.stack([values[name] for name in PRODUCTS])
    winner=votes.argmax(0)
    margin=votes.max(0)-np.partition(votes,-2,axis=0)[-2]
    results=[]
    cake=repeated_cake_views(features)
    if cake.any() and np.ptp(bounds[cake,2])>=1.2:
        results.append((bounds[cake,0].min(),'蛋糕'))
    for n,name in enumerate(PRODUCTS):
        valid=(winner==n)&(margin>.65)&(votes[n]>=3.)
        if valid.sum()>=2 and votes[n,valid].max()>=4 and np.ptp(bounds[valid,2])>=1.2:
            results.append((bounds[valid,0].min(),name))
    return tuple(name for _,name in sorted(results))


def detected_products(item):
    key=item.get('id','')
    if item.get('archived') or not re.fullmatch('[a-f0-9]{64}',key):
        return ()
    path=shot_index.path_for(key)
    return visual_products(key,path,path.stat().st_mtime_ns) if path.is_file() else ()


def enrich(item):
    if not item.get('video') or item.get('archived') or item.get('reviewed') or item.get('productOverride'):
        return item
    if item.get('categorySource') in ('画面文字','已有标签','文件名线索'):
        return item
    names=detected_products(item)
    if names:
        item['sceneProducts']=list(names)
    # A prop or container in a recipe stays searchable as a scene object.
    primary=[name for name in names if name not in ('杯子','背包','鞋子','衣服')]
    if len(primary)>=2 or primary==['蛋糕']:
        import categories
        item.update(products=primary,category=primary[0],group=categories.PARENT.get(primary[0],'其他'),
                    categorySource='多片段推测',visual=' · '.join(primary+item.get('actions',[])[:3]))
    return item


def windows(item,goal):
    """Restrict a mixed reel to runs showing the requested product, never the whole file."""
    products=item.get('products',[])
    if len(products)<2 and item.get('categorySource')!='多片段推测':
        return None
    title=library.product_text(goal)
    selected={name for name in products if name in title}
    selected={name for name in selected if not any(name!=other and name in other for other in selected)}
    if not selected:
        selected={library.target_category(goal)} & set(products)
    if not selected:
        return None
    spans=[]
    for s in segments(item):
        if not selected.intersection(s['objects']):
            continue
        if intent.violates(goal,s['objects']+s['actions'],' '.join(s['objects']+s['actions'])):
            continue
        if spans and 0<=s['start']-spans[-1]['end']<.11:
            spans[-1]['end']=s['end']
        else:
            spans.append(dict(start=s['start'],end=s['end']))
    return spans

