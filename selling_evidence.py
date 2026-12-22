"""Local evidence checks for product roles and reviewed product variants."""
import re

BREW=r'冲泡|冲调|冲开|(?:热水|开水|温水)(?:一|直接)?冲'
PREPARABLE=r'粉$|糊$|粥$|茶$|咖啡|冲饮|饮品|饮料|豆浆|燕麦|麦片|汤$|羹$|可可|奶昔'
OFFER=re.compile(r'(?:这款|这瓶|这袋|这包|这罐|推荐的|我们家的)([\u4e00-\u9fff]{0,10}?(?:果酱|调味酱|调味料|预拌粉|奶油|酱汁|蘸料|糖浆|模具|烤盘|料理机|滤纸|清洁剂|保养油|鞋垫))')
DECORATION='夹层与装饰'


def accessory(text,aliases):
    for line in re.split(r'[。！？\n]',text):
        for match in OFFER.finditer(line):
            product=match[1]
            if any(a in product for a in aliases):
                continue
            context=line[match.end():match.end()+36]
            if any(re.search(r'(?:适配|适合|配各类|用来|拿来|专用|专门做|可以做|搭配).{0,10}'+re.escape(a),context)
                   for a in aliases):
                return product
    return ''


def brewing(text,aliases):
    if not any(re.search(PREPARABLE,a) for a in aliases):
        return False
    # Contrast with a previous purchase is not a preparation instruction for this product.
    if re.search(r'(?:以前买的|别人家|别家|之前买的).{0,14}(?:冲泡|冲调|冲开)',text):
        return False
    for fragment in re.split(r'[。！!？?\n]',text):
        for match in re.finditer(BREW,fragment):
            if re.search('无需|不需|不用|不能|不适合|免于',fragment[max(0,match.start()-5):match.start()]):
                continue
            window=fragment[max(0,match.start()-48):match.end()+36]
            if any(a in window for a in aliases):
                return True
    # A ready-to-mix product may introduce its name and demonstrate preparation in separate sentences.
    first=text[:110]
    return bool(any(a in first for a in aliases) and re.search('免煮|免炖|不用开火|不用煮',first)
                and re.search('热水|开水|温水',first) and re.search('冲泡|冲调',text)
                and not re.search('免冲泡|不用冲泡|无需冲泡|不能冲泡',text))


def specific(item,focus,goal):
    if not focus or not item.get('reviewed') or re.search('对比|多款|多种口味|合集',goal):
        return ''
    names=[t for t in item.get('products',[]) if t!=focus and t.endswith(focus) and
           re.fullmatch(r'[\u4e00-\u9fff]{3,12}',t)]
    return names[0] if len(names)==1 else ''


def one_variant(pool):
    """Prefer a reviewed series with distinct actions over an assortment of unrelated variants."""
    named={r['proof']['specific'] for r in pool if r.get('proof',{}).get('specific') and r.get('verified')}
    if not named:
        return pool
    def coverage(name):
        clips=[r for r in pool if r.get('proof',{}).get('specific')==name and r.get('verified')]
        actions={a for r in clips for a in r.get('confirmedActions',[])}
        return (len(actions),sum(min(2,r.get('length',0)) for r in clips if not r.get('overlay')),
                max(r.get('match',0) for r in clips))
    best=max(sorted(named),key=coverage)
    family=[r for r in pool if r.get('proof',{}).get('specific')==best]
    if len(named)>1 or (len(family)>=3 and coverage(best)[1]>=3):
        return family
    return pool


def decoration_script(rows,name):
    text=['']*len(rows)
    def index(action,start=1):
        return next((i for i,r in enumerate(rows) if i>=start and r.get('verified')
                     and action in r.get('confirmedActions',[])),None)
    layer=index('夹层展示')
    piping=index('裱花')
    glaze=index('淋面')
    if layer is not None:
        text[0]=f'{name}，中间夹了什么？'
        objects=rows[layer].get('objects',[])
        filling=next((x for x in ('果酱','奶油','巧克力','豆沙') if x in objects),'')
        text[layer]=f'中间这一层是{filling}' if filling else '看中间的夹层'
    elif piping is not None:
        text[0]=f'{name}，花纹怎么做？'
        text[piping]='看裱花的手法'
    elif glaze is not None:
        text[0]=f'{name}，表面怎么装饰？'
    else:
        text[0]=f'{name}的层次，仔细看'
    if glaze is not None and not any(text[max(1,glaze-1):glaze+1]):
        text[glaze]='表面淋上果酱' if '果酱' in rows[glaze].get('objects',[]) else '看表面怎么淋'
    elif layer is not None:
        cut=index('切面展示',layer+2)
        if cut is not None:
            text[cut]='切开看层次'
    return text


def mismatch(caption,profile,row):
    fact=profile.get('detailEvidence',{})
    if fact.get('topic') and not re.search('不能|并非|不代表|无法|不要',caption):
        if re.search(r'\d+\s*秒.{0,6}(?:冲好|即食|能喝|搞定)|整仁率|零碎粒|没有碎粒保证|防脱|治疗|降血糖|不加糖|零添加',caption):
            return '原声、旧字幕和商品近景不能单独证明用时、成分、比例或功效，请核实后再用。'
    if re.search(BREW,caption) and not profile.get('brewSupported'):
        return '原片没有证明主商品需要冲泡，请重写解说。'
    for term,action in [('中间这一层是','夹层展示'),('表面淋上','淋面'),('看表面怎么淋','淋面'),('看裱花','裱花')]:
        if term in caption and (not row.get('verified') or action not in row.get('confirmedActions',[])):
            return '解说和本镜的已核实动作不一致。'
    if '表面淋上果酱' in caption and '果酱' not in row.get('objects',[]):
        return '本镜没有证明表面淋的是果酱。'
    if '中间这一层是' in caption and caption.split('中间这一层是')[-1] not in row.get('objects',[]):
        return '本镜没有对应的夹层食材证据。'
    return ''
