"""Derive a searchable product from independently timed OCR samples. Never set rights."""
import re
import unicodedata
from collections import defaultdict
import product_vocab

# Related search terms must refer to the same finished product. A component of a
# composite food (e.g. a filling) is not a synonym for the product.
NAMES={
    '松花蛋':'皮蛋','变蛋':'皮蛋','核桃仁':'核桃','核桃果仁':'核桃','黑芝麻':'芝麻',
    '五蔬面':'面条','蔬菜面':'面条','龙须面':'面条','挂面':'面条','鸡蛋面':'面条','竹升面':'面条',
    '免炖小米粥':'小米粥','即食小米粥':'小米粥','免炖煮小米粥':'小米粥','速食小米粥':'小米粥',
    '玉米碴':'玉米碴','玉米糁':'玉米碴','酱油醋':'酱油醋','黄焖酱':'黄焖酱',
    '桂圆抱莲子':'桂圆抱莲子','桂圆夹莲子':'桂圆抱莲子','红枣夹核桃':'枣夹核桃',
    '枣夹核桃':'枣夹核桃','小米辣':'小米辣','小米粉':'小米粉','植物黄油':'植物黄油',
    '蛋挞皮':'蛋挞皮','蛋挞液':'蛋挞液','牛奶饮料':'牛奶饮料','黑芝麻糊':'芝麻糊',
    '保温杯':'保温杯','随行杯':'随行杯','运动鞋':'运动鞋','洗面奶':'洗面奶',
    '花椒粉':'花椒粉','辣椒粉':'辣椒粉','玉米油':'玉米油','脂渣':'脂渣','卤香干':'豆干','椰蓉小方':'椰蓉小方','原味核桃仁':'核桃','椒盐核桃仁':'核桃','熟黑芝麻':'芝麻','玉米爆米花':'爆米花',
}
GROUPS={
    '芝麻叶':'果蔬生鲜','鱼皮花生':'坚果与果干','苹果冻干脆片':'坚果与果干',
    '豌豆粉':'米面主食','烤鸭蛋':'果蔬生鲜','海鸭蛋黄酱':'粮油调味',
    '花椒粉':'粮油调味','辣椒粉':'粮油调味','玉米油':'粮油调味','脂渣':'零食糕点','椰蓉小方':'零食糕点','桂圆抱莲子':'坚果与果干','枣夹核桃':'坚果与果干','酱油醋':'粮油调味','黄焖酱':'粮油调味',
    '玉米碴':'米面主食','小米粉':'米面主食','小米辣':'果蔬生鲜','植物黄油':'粮油调味',
    '蛋挞皮':'零食糕点','蛋挞液':'零食糕点','牛奶饮料':'冲饮茶饮',
}
# Keep product forms intact. Never infer the raw ingredient from a processed item.
FORMS=set("""
黄瓜籽粉 黄瓜籽 黄瓜子粉 芝麻叶 芝麻盐 芝麻粉 熟白芝麻粉 黑芝麻粉 咸蛋黄酱 鸭蛋黄酱 海鸭蛋黄酱 蛋黄酱 烤鸭蛋
沙琪玛 榴莲奶盖沙琪玛 榴芒奶盖沙琪玛 山药沙琪玛 小酥肉粉 烤鸡翅腌料 蒸肉米粉
辣椒面 辣椒水 青花椒粉 香菜籽粉 调味粉 椒盐粉 辣椒酱 青竹梅酱 甜面酱 开心果酱 开心果奶油
花生粉 芝麻花生酱 芝麻酱 花生酱 鱼皮花生 杏仁片 果蔬干 苹果干 苹果冻干脆片 苹果脆片 冻干苹果片 冻干苹果圈 玫瑰鲜花饼 玫瑰花醋 牛肉干 牛肉干腌料
红薯干 红薯条 红薯粉皮 红薯小粉皮 豆花粉 豆腐花粉 玉米碴子 玉米糊 玉米淀粉 低筋粉 小麦粉
虫草花 冲泡小米粥 免煮冲泡小米粥 肠粉预拌粉 荞麦粉 红烧肉调料包 火锅底料 浓缩鸡汁
杏皮茶 老鹰茶 意大利面 椰蓉 椰子粉 纯可可粉 可可粉 西梅干 速溶咖啡 黑咖啡 绿葡萄干 爆米花原料套装
黄芥末粉 芥末粉 酒心巧克力 花生油 菠萝蜜果肉 蛋糕粉 压片糖果 无花果干夹核桃
""".split())
GENERIC={'厨师','炖煮','调料','酱料','烘焙','杯具','锅具','餐具','蔬菜','肉食','水果','炒菜','冲调','饮料','糕点','服装','收纳'}
VOCAB={term for term,group in product_vocab.GROUPS.items() if len(term)>1 and
       group!='场景与展示' and term not in GENERIC}
TERMS=re.compile('|'.join(re.escape(n) for n in sorted(VOCAB|NAMES.keys()|FORMS,key=lambda n:(-len(n),n))))
EXCLUDE=re.compile(r'不(?:是|用|要|加|放|含|选)|并非|没有|无添加|替代|代替|对比|相比|比起|配料|配方|辅料|食材|配菜|加入|放入|倒入|加上|撒上|淋入|搭配|适用于|用来做|做法|一勺|适量|少许|若干|[0-9.]+(?:克|g|毫升|ml|斤|勺|个|颗)|元起|下单|关注我|链接|赠送|满减|直播间|口味对比|比普通|比平时|比一般|比其他|比市面|、|混合|咱把|打发|包裹着|倒进|搅匀|调成|翻炒|(?:和|跟|像).{1,8}(?:一样|相似)|和面|款[，,。！!]*$',re.I)
TITLE=re.compile(r'^(?:产品名称|商品名称|商品名|品名|产品名)[:：]?([\u4e00-\u9fff]{2,16})$')
PRESENT=re.compile(r'这是|这款|这包|我们家|咱家|推荐|今天介绍|这个是|这就是|精选|甄选|正宗|不能错过这|一款|主打')
SUFFIX=re.compile(r'味|奶油|吐司|可颂|拿铁|曲奇|酸奶|果肉|奶盖|腌料|调味|预拌|籽|馅|叶|可可|代用品|调味料|提取物|替代品|蛋糕|辣酱|饮料|果汁|面包|饼干|夹心|果酱|粉|汁|酱|粥|油|糊|罐头|干|片|饼')
EXPLICIT=re.compile(r'电话|微信|地址|产地|许可|保质期|配料|净含量|产品标准|价格|商标|品牌|功效|治愈|减肥|降血|全网|最好|第一')


RECIPE=re.compile(r'怎么做|家常菜|这道菜|教程|做法|食谱|学会了|备好食材|食材清单|菜谱|做起来|出锅装盘|做给家人')
STEPS=re.compile(r'下锅|大火|小火|锅中|上锅|入锅|转中火|抓拌|搅拌均匀|裹满|拍扁|焯水|切块|切段|切片|切成|腌制|收汁|翻炒|装盘|煮开|出锅|放入|加入|倒入|撒上|调味|打发|[0-9]+(?:克|g|ml|毫升|勺)',re.I)


def recipe_context(info,speech):
    texts=[r['text'] for f in info.get('screens',[]) for r in f['lines']]
    content=' '.join([speech,*dict.fromkeys(texts)])
    steps=len(set(STEPS.findall(content)))
    filling=re.search(r'入馅|包入馅|做馅|制成馅料',content)
    return bool(filling) or steps>=3 or (steps>=1 and bool(RECIPE.search(content)))


def category(name):
    return NAMES.get(name,name)


def focus(title):
    word=re.split(r'[，,。；;|\n]',title)[0].strip()
    return word if word in NAMES or word in FORMS or word=='小米粥' else ''


def extract(line):
    text=re.sub(r'\s+','',unicodedata.normalize('NFKC',line)).strip('『』「」“”！!。.，,·~')
    if not text or EXCLUDE.search(text) or EXPLICIT.search(text):
        return None
    named=TITLE.fullmatch(text)
    if named:
        return named[1],3
    hits=list(TERMS.finditer(text))
    if not hits or len({category(m[0]) for m in hits})!=1:
        return None
    hit=hits[0]
    if SUFFIX.match(text[hit.end():]) or text[:hit.start()].endswith(('夹','配','加','拌','炒','含','比','无')):
        return None
    return hit[0],2 if PRESENT.search(text) or text==hit[0] else 1


def detect(info):
    """Report only bounded, traceable candidates. Repeated rows on one frame count once."""
    if not info or info.get('ocr')!='ready':
        return None
    import clip_evidence
    speech=clip_evidence.transcript(info)
    groups=defaultdict(dict)
    for frame in info.get('screens',[]):
        at=frame['time']
        lines=[r['text'] for r in frame['lines']]
        matches=[item for raw in lines if (item:=extract(raw))]
        # Multi-product catalog grids and recipe lists are not title cards.
        grid=len({category(name) for name,_ in matches})>=3 or any(re.search('配料表|食材清单',s) for s in lines)
        for name,level in matches:
            if grid and level<3:
                continue
            key=category(name)
            choice=(level,len(name),name)
            if choice>groups[key].get(at,(0,0,'')):
                groups[key][at]=choice
    if not groups:
        return None
    scored=[]
    for key,sightings in groups.items():
        names={v[2] for v in sightings.values()}
        name=max(names,key=lambda n:(sum(v[2]==n for v in sightings.values()),len(n),n))
        spoken=any(n in speech and not re.search(r'(?:不是|不含|不用|并非|替代|不加).{0,5}'+re.escape(n),speech)
                   for n in names|{key})
        times=sorted(sightings)
        count=len(times)
        titles=sum(1 for f in info['screens'] if any(
            re.sub(r'[\s，。！!「」『』“”·,.~]','',r['text'])==name for r in f['lines']))
        level=max(v[0] for v in sightings.values())
        # Explicit titles rank ahead of unrelated words printed on the same package.
        score=2*min(5,count)+level+2*spoken+6*(level==3)
        distinct=count>=2 and times[-1]-times[0]>=.45
        variants={r['text'] for f in info['screens'] if f['time'] in sightings
                  for r in f['lines'] if (item:=extract(r['text'])) and category(item[0])==key}
        repeated=distinct and (level>=2 or len(variants)>=2 and (spoken or count>=3))
        strong=repeated or (level==3 and spoken) or (spoken and level==2 and count==1 and
                  any(PRESENT.search(row['text']) and name in row['text'] for frame in info['screens'] for row in frame['lines']))
        if any(re.search(r'(?:不是|并非|替代|不含|不加)(?:普通的?|一般的?)?'+re.escape(n),speech) for n in names):
            strong=False
        if count==1 and level==1 and not spoken:
            continue
        points=[dict(time=t,name=sightings[t][2]) for t in times]
        scored.append((score,dict(name=name,category=key,points=points[:4],frames=count,
                                  heard=spoken,explicit=level==3,strong=strong,titles=titles)))
    if not scored:
        return None
    # Repeated ingredient words on packaging must not outrank an explicit spoken introduction.
    introductions=[hit['name'] for _,hit in scored if hit['strong'] and hit['frames']>=2
                   and hit['name'] in FORMS and re.search(r'(?:这款|这包|这就是)'+re.escape(hit['name']),speech)]
    scored=[(score,hit) for score,hit in scored if hit['explicit'] or
            not any(hit['name']!=full and hit['name'] in full for full in introductions)]
    scored.sort(key=lambda x:-x[0])
    best=scored[0][1]
    for score,rival in scored[1:]:
        if rival['category'] not in best['name'] and (scored[0][0]-score<3 or
                rival['strong'] and not best['explicit']):
            best.update(strong=False,conflict=rival['name'])
            break
    if not best['explicit'] and recipe_context(info,speech):
        # A repeated recipe ingredient may be present visually without being the marketed product.
        best.update(strong=False,recipe=True)
    return best


def confirms_form(row,hit,info):
    """Only displace an unreviewed visual guess with evidence of the specific finished form."""
    if row.get('categorySource')!='双模型推测' or not hit['heard'] or hit.get('conflict') or hit.get('recipe'):
        return False
    import clip_evidence
    speech=clip_evidence.transcript(info)
    words=clip_evidence.screen_text(info)
    old=row.get('category')
    if not old or old in speech or old in words:
        return False
    # Require the whole phrase in both channels. An ingredient alias is insufficient.
    forms={p['name'] for p in hit['points'] if len(p['name'])>=3 and (p['name'] in FORMS or p['name'] in NAMES)}
    for name in forms:
        if name not in speech or name not in words:
            continue
        if re.search(r'(?:不是|并非|不含|不加|配料|搭配|相比|用来做|加入).{0,6}'+re.escape(name),speech):
            continue
        if hit['points'][0]['time']>8 or name not in speech[:80]:
            continue
        if (hit['frames']>=2 and (speech.count(name)>=2 or speech.count(hit['category'])>=2)
                or re.search(r'(?:这款|这包|这就是|今天介绍的?|这一款)'+re.escape(name),speech)):
            return True
    return False


def apply(row,info):
    """A read-time label, separate from the original index and human reviews."""
    hit=detect(info)
    if not hit:
        return row
    row['subtitleProduct']=hit
    label=hit['category']
    old=row.get('category','')
    unknown=old in ('','其他','待确认','商品待识别')
    astra=row.get('astra') or {}
    fixed=(row.get('productOverride') or row.get('categorySource') in
           {'用户纠正','人工修正','人工绑定','已有标签'} or
           (row.get('reviewed') and not row.get('categorySource')) or
           (row.get('reviewed') and not hit['explicit'] and row.get('categorySource')=='双模型推测') or
           (astra.get('state')=='recognized' and astra.get('confidence')=='高' and
            row.get('categorySource')=='Astra 多帧核验'))
    tags=list(dict.fromkeys([hit['name'],label]))
    same=old in tags or old in [p['name'] for p in hit['points']]
    if fixed:
        hit['state']='retained'
        existing={category(term) for term in (row.get('products') or [old]) if term and term!='待确认'}
        if hit['strong'] and existing and not same and label not in existing:
            hit['reviewMismatch']=True
    elif not hit['strong']:
        hit['state']='candidate'
    elif same:
        hit['state']='supported'
    elif (unknown or hit['explicit'] or confirms_form(row,hit,info) or
          (hit['heard'] and hit['titles']>=2 and old in GENERIC and label not in GENERIC) or
          hit['titles']>=3 and row.get('categorySource')=='双模型推测' or
          hit['heard'] and hit['titles']>=2 and old in hit['name']):
        hit.update(state='applied',previous=old)
        row.pop('productHint',None)
        row.update(category=label,categorySource='字幕识别',
                   group=product_vocab.GROUPS.get(label,GROUPS.get(label,'其他素材')),
                   visual=' · '.join([hit['name'],*row.get('actions',[])[:3]]))
        row.pop('products',None)
    else:
        hit.update(state='conflict',previous=old)
    return row
