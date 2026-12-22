"""Resolve one primary product per asset. No SKU, rights or video edits are written here."""
import re
from collections import Counter
from functools import lru_cache

import astra_review
import source_identity
import subtitle_product as subtitle

FIELDS = ('canonical_product','canonical_source','product_form','canonical_evidence')
MANUAL = {'人工修正','用户纠正','已有标签','人工绑定'}
ASTRA = 'Astra 高置信度'
TEXT = {'OCR','口播','OCR+口播'}
UNKNOWN = '待确认'
# Lexical entries supply nouns only. No noun selects a score or admission rule.
CATEGORIES = {
    '方形切片': ('吐司', '方包', '方形切片面包', '方形切片蛋糕'),
    '面点': ('面包', '馒头', '餐包', '花卷', '可颂'),
    '带壳籽类': ('瓜子', '葵花籽', '南瓜籽', '西瓜籽'),
    '主食面条': ('面条', '挂面', '拉面', '方便面', '意大利面', '通心粉'),
    '杯具': ('随行杯', '保温杯', '水杯', '茶杯', '玻璃杯'),
    '灯具': ('台灯', '吊灯', '壁灯', '落地灯'),
    '厨具': ('炒锅', '蒸锅', '汤锅', '菜刀'),
}
FINISHED = tuple(word for group in ('方形切片', '主食面条', '杯具', '灯具', '厨具')
                 for word in CATEGORIES[group])
COLOURS = re.compile(r'([二两三四五六七八九十2-9])色(?:混合|杂粮)?(糙米|米|谷物|杂粮|豆|蔬菜|面条)(?!粉|糕|饼|糊|酒)')
NUMBERS = str.maketrans('两23456789', '二二三四五六七八九')
NOUNS = set("""吐司 全麦面包 馒头 面包 预拌粉 面包粉 面粉 随行杯 保温杯 水杯 杯具
辣椒酱 剁椒酱 拌面酱 面酱 火鸡面酱 甜面酱 纸皮核桃 鲜核桃 大麦仁 瓜子 瓜子仁
调味料 料包 豆腐乳 咖啡豆 桂圆肉干 蒸肉米粉 豆浆粉 月饼枧水 皮蛋肠 盐焗鸡粉
红豆沙馅 烧烤调料 香肠调料 腌蛋料 酱肉腌料 焖饭酱汁 豆腐王 泡打粉 酵母粉 酵母
色素 猪肠衣 老面味酵子 姜黄芝麻盐 五黑粉 红曲米粉 黑芝麻糍粑 芝麻丸 黑芝麻丸
五谷杂粮 麻薯包 夹心饼干 苏打饼干 黄油饼干 巧克力泥巴派 蔬菜面 面条 挂面 豆腐干
黄桃罐头 擂茶 裙带菜 果肉干 红肠 苹果脆片 核桃油 核桃酥 核桃糕 核桃粉 核桃馅
紫苏酱 西瓜酱 皮蛋烧椒酱 腊肉下饭菜""".split())
for group, terms in CATEGORIES.items():
    NOUNS.update(terms)
    if group.endswith('具'):
        NOUNS.add(group)
FLAVOUR = r'陈皮|五香|椒盐|蜂蜜|海盐|奶油|香辣|蒜香|黑糖|原味|琥珀|葱油|蒜蓉|牛油果|巧克力|芝麻|草莓'
KERNEL = re.compile(r'(?:去皮|脱衣|去壳|物理去皮)?(' + FLAVOUR + r')?([一-鿿]{2})果?仁')
PEELED = re.compile(r'(?<!不)(?<!未)(?:物理去皮|去皮|脱衣)')
SHELL = re.compile(r'(?<!不)(?:带壳|纸皮|薄皮|薄壳)')
FRUIT = r'(?:苹果|梨|芒果|西梅|草莓|樱桃|榴莲|葡萄|蓝莓|香蕉|菠萝|黄桃|蔓越莓|无花果|桂圆|红枣|荔枝|山楂|猕猴桃|柿子|杏|梅子|桑葚)'
INTRO = re.compile(r'(?:这款|这袋|这包|这瓶|今天介绍的是|我推荐的是|这就是|主打的是|品名[是:：])(?:正宗的?|咱家的?)?')
NAMES = re.compile('|'.join(re.escape(term) for term in sorted(
    (NOUNS | subtitle.VOCAB | set(subtitle.NAMES) | subtitle.FORMS | source_identity.EXTRA) - subtitle.GENERIC,
    key=lambda term: (-len(term),term))))
COMPOUND = re.compile(r'[\u4e00-\u9fff]{2,6}?(?:调料包?|调味料|料包)')
QUALIFIED = re.compile(r'(?:新鲜|鲜摘|鲜)'+FRUIT+r'|(?:纸皮|薄皮|带壳|薄壳|去皮|去核){1,2}(?:'+NAMES.pattern+')')
NEGATIVE = re.compile(r'不是|并非|不含|不加|不放|不买|替代|对比|配料|原料|加入|用来做|搭配|不推荐|不建议|别买')


SPELLING = {'土司':'吐司', '牛扎糖':'牛轧糖', '牛軋糖':'牛轧糖'}
SYNONYMS = {'大麦米':'大麦仁', '大麦':'大麦仁'}
MATCH_ALIASES = {'松花蛋':'皮蛋', '变蛋':'皮蛋', '龙眼':'桂圆'}


def normalize_name(text):
    text = source_identity.normalize(text)
    for alias, canonical in SPELLING.items():
        text = text.replace(alias, canonical)
    text = COLOURS.sub(lambda m: m[1].translate(NUMBERS) + '色' +
                       {'米':'糙米'}.get(m[2],m[2]), text)
    return SYNONYMS.get(text, text)


def specific_name(text):
    """Resolve compounds before their ingredients, ignoring usage and shop suffixes."""
    head = re.split('官方|旗舰|搭配|适用|适合|用来做|可做|配料|用于|专用|家用', normalize_name(text), 1)[0]
    if not head:
        return ''
    counted = COLOURS.search(head)
    if counted:
        return counted[0]
    candidates = []
    for start in range(len(head)):
        hit = NAMES.match(head, start)
        if not hit:
            continue
        word = hit[0]
        if re.fullmatch(FLAVOUR, word) and NAMES.match(head, hit.end()):
            continue
        if re.match('粉|机|模具|盒|仁|专用|酱|调料|口味', head[hit.end():]):
            continue
        prefix = re.search(r'(' + FLAVOUR + r')(?:([一-鿿])\2)?(?:小|迷你)?$', head[:start])
        if prefix:
            word = prefix[1] + ('小' if head[:start].endswith('小') else '') + word
        elif head[:start].endswith('小') and len(word) == 2:
            word = '小' + word
        candidates.append((start, word))
    if not candidates:
        return ''
    if any(w.endswith('酱') for _,w in candidates):
        candidates = [(i,w) for i,w in candidates if w.endswith('酱')]
    # Finished forms and qualified compounds outrank standalone ingredients.
    return min(candidates, key=lambda pair: (
        len(pair[1]) < 3 and not pair[1].endswith(FINISHED),
        pair[0], -len(pair[1])))[1]


def form_of(product):
    if re.search('夹心|[一-鿿][夹抱裹][一-鿿]', product):
        return '夹心'
    if re.search('调味料|调料|腌料|料包|底料|蘸料|酱(?!菜)|料汁', product):
        return '调味料'
    if PEELED.search(product):
        return '去皮'
    if re.search('去壳|脱壳|[一-鿿]仁', product):
        return '去壳'
    if SHELL.search(product) or product.endswith(CATEGORIES['带壳籽类']):
        return '带壳'
    if re.search(FRUIT+r'(?:果)?干|果干|冻干'+FRUIT,product):
        return '果干'
    if re.search('鲜果|青皮|(?:新鲜|鲜摘|鲜)'+FRUIT+r'$',product):
        return '鲜果'
    return '未明确'


def standard(name):
    name = normalize_name(name)
    if name.endswith('仁'):
        name = re.sub('^(?:有机|特级|纯天然|野生|物理去皮|去皮|脱衣|去壳)+', '', name)
        name = re.sub('(?<=.)果仁$', '仁', name)
    return name


def bind(row, title, source='人工绑定'):
    name = title
    if source == '人工绑定':
        name = specific_name(title) or explicit_intro('这款'+title) or source_identity.product_term(title) or title
    project(row,standard(name),source,form_of(title),[title[:100]])
    return row


def project(row,name,source,form,evidence,aliases=()):
    # Compatibility fields are projections of this decision; never promote scene objects.
    row.update(canonical_product=name,canonical_source=source,product_form=form,
               canonical_evidence=evidence)
    if name!=row.get('category'):
        row['previousCategory']=row.get('category')
        row.pop('productHint',None)
        row['group']=subtitle.GROUPS.get(name,astra_review.group_for_product(name))
    row['category']=name
    row['categorySource']={ASTRA:'Astra 多帧核验','OCR':'字幕识别','OCR+口播':'口播字幕交叉核对',
                           '口播':'口播识别'}.get(source,source)
    row['products']=list(dict.fromkeys([name,*aliases]))
    row['visual']=' · '.join([name,*row.get('actions',[])[:3]])
    hit=row.get('subtitleProduct')
    if hit and source not in TEXT:
        hit.update(state='retained')
        if hit.get('strong') and hit['name']!=name and hit['category']!=name:
            hit['reviewMismatch']=True


def explicit_intro(line):
    for intro in INTRO.finditer(line[:110]):
        if NEGATIVE.search(line[max(0,intro.start()-8):intro.start()]):
            continue
        tail=line[intro.end():]
        match=COMPOUND.match(tail) or KERNEL.match(tail) or QUALIFIED.match(tail) or NAMES.match(tail)
        if not match:
            continue
        name=match[0]
        suffix=tail[len(name):]
        if (name not in subtitle.GENERIC and not subtitle.SUFFIX.match(suffix)
                and not re.match('蛋|仁|果仁|夹|调料|专用|味|做的|做成|做法|配料|酥|糖|果干',suffix)):
            return name
    return ''


def kernel_evidence(speech,screen):
    return (re.search(r'(?:熟|椒盐|脱壳|去壳|免剥|不用剥壳的)[一-鿿]{2}仁',screen)
            or (re.search(r'[一-鿿]{2}仁', speech) and re.search('去(?:了)?壳的|免剥壳|不用剥壳',speech)))


@lru_cache(maxsize=8192)
def _mentioned(text):
    if re.search(FLAVOUR, text):
        return specific_name(text)
    match = COLOURS.search(text) or NAMES.search(text)
    return match[0] if match else ''


USAGE = r'(?:拌|蘸|炒|烧|烤|腌)[面饭粉菜肉鱼鸡]'
PROCESSED = re.compile('(' + FLAVOUR + ')(' + USAGE + ')?(调味料|调料|酱|蘸料|料包|粉|馅)(?:汁|料)?')


def compound_identity(speech, lines):
    """Retain a modifier only when both channels name the finished product."""
    found = {}
    for spoken in PROCESSED.finditer(speech):
        if NEGATIVE.search(speech[max(0,spoken.start()-5):spoken.start()]):
            continue
        for at, text in lines:
            if NEGATIVE.search(text):
                continue
            for printed in PROCESSED.finditer(text):
                if (spoken[1], spoken[3]) != (printed[1], printed[3]):
                    continue
                if spoken[2] and printed[2] and spoken[2] != printed[2]:
                    return None
                name = spoken[1] + (spoken[2] or printed[2] or '') + spoken[3]
                evidence = ['口播 ' + spoken[0], f'OCR {at}秒 {printed[0]}']
                found[name] = (name, 'OCR+口播', form_of(name), evidence)
    if len(found) > 1:
        explicit = [key for key in found if re.search(USAGE, key)]
        if len(explicit) == 1 and all(re.sub(USAGE, '', key) == re.sub(USAGE, '', explicit[0])
                                      for key in found):
            return found[explicit[0]]
    return next(iter(found.values())) if len(found) == 1 else None


def food_identity(info):
    """Only independent channels or separated titles may corroborate a named subject."""
    speech = ''.join(normalize_name(s.get('text')) for s in info.get('speech', []))
    all_lines = [(f.get('time'), normalize_name(line.get('text')))
                 for f in info.get('screens', []) for line in f.get('lines', [])]
    if choice := compound_identity(speech, all_lines):
        return choice
    if source_identity.joint_intro(speech, ''.join(t for _,t in all_lines)) or PEELED.search(speech):
        return None
    hits = {}
    for at, text in all_lines:
        if not isinstance(at,(float,int)):
            continue
        if NEGATIVE.search(text):
            continue
        name = _mentioned(text)
        if not name or (text != name and (len(name) < 3 or re.search('下锅|放入|煮|喜欢的|喜欢吃的', text))):
            continue
        if re.search('(?:'+NEGATIVE.pattern+').{0,4}'+re.escape(name), speech):
            continue
        if name not in speech and text != name:
            continue
        hits.setdefault(name, {})[at] = text
    choices = []
    for name, seen in hits.items():
        spoken = name in speech
        if not spoken and max(seen)-min(seen) < .45:
            continue
        choices.append((name, 'OCR+口播' if spoken else 'OCR', form_of(name),
                        [f'OCR {at}秒 {text[:45]}' for at,text in list(seen.items())[:4]]))
    repeated = [c for c in choices if sum(t == c[0] for t in hits[c[0]].values()) >= 2]
    if len(repeated) == 1:
        return repeated[0]
    return choices[0] if len(choices)==1 else None


def text_choice(row,info):
    if row.get('_observedFood'):
        return row['_observedFood']
    speech=''.join(source_identity.normalize(s.get('text')) for s in info.get('speech',[]))
    lines=[(f.get('time'),source_identity.normalize(x.get('text')))
           for f in info.get('screens',[]) for x in f.get('lines',[])]
    screen=''.join(text for _,text in lines)
    # A filename is never independent support for text in a frame.
    hit=row.get('subtitleProduct') or {}
    titles={m[1] for _,text in lines if (m:=subtitle.TITLE.fullmatch(text)) and not subtitle.EXPLICIT.search(text)}
    # A lone, unknown OCR string in a recipe needs corroboration. Do not infer from a list.
    if len(titles)==1:
        title=next(iter(titles))
        if (title not in speech and screen.count(title)<2 and not NAMES.fullmatch(title)
                and not COMPOUND.fullmatch(title) and not KERNEL.fullmatch(title) and form_of(title)=='未明确'
                and subtitle.recipe_context(info,speech)):
            return
    if len(titles)>1:
        return
    name=next(iter(titles),'')
    if not name:
        name=source_identity.joint_intro(speech,screen)
    if not name and not hit.get('recipe') and not hit.get('conflict'):
        name=explicit_intro(speech)
        if name and COMPOUND.fullmatch(name) and name not in screen:
            # Drop an unconfirmed prefix when a complete, shorter package name is visible.
            name=next((t for _,t in lines if name.endswith(t) and COMPOUND.fullmatch(t)),name)
        if not name:
            name=next((n for _,text in lines if (n:=explicit_intro(text))), '')
    if not name and not hit and not subtitle.recipe_context(info,speech):
        # Include known compounds absent from the legacy subtitle vocabulary.
        observed={}
        for at,text in lines:
            if at is not None and (NAMES.fullmatch(text) or QUALIFIED.fullmatch(text)):
                observed.setdefault(text,set()).add(at)
        repeated=[t for t,times in observed.items() if len(times)>=2 and max(times)-min(times)>=.45]
        if len(repeated)==1 and not re.search(r'(?:不是|不含|并非|不用)'+re.escape(repeated[0]),speech):
            name=repeated[0]
    if not name and hit.get('strong') and not hit.get('recipe') and not hit.get('conflict'):
        competing={t for _,t in lines if NAMES.fullmatch(t) and hit['name'] not in t and t not in hit['name']}
        counts=Counter(t for _,t in lines)
        repeated_other=any(t!=hit['name'] and count>=2 and re.fullmatch('[一-鿿]{2,8}',t)
                           for t,count in counts.items())
        if (not hit.get('heard') and not hit.get('explicit') and
                (len(competing)>=2 or (repeated_other and hit.get('titles',0)==2
                 and len(counts)>=6 and not re.search('品名|调味料|净含量|产品类别',screen)))):
            return
        # Decide on the text itself. Neither a visual label nor its reviewed flag has a vote.
        repeated_title=hit.get('titles',0)>=2
        spoken_name=hit.get('heard') and hit['name'] in speech[:85] and (
            hit['name'] in subtitle.FORMS or hit['name'] in subtitle.NAMES)
        if repeated_title or spoken_name:
            name=hit['name']
        elif hit.get('frames',0)>=3:
            # Preserve a repeated finished product instead of reducing it to a raw ingredient.
            compound=next((term for term,count in counts.most_common() if count>=2 and
                           re.fullmatch(r'[一-鿿]{3,8}',term) and (term==hit['name']+'糖' or
                           term in speech and re.fullmatch(
                               '(?:原味|陈皮|五香|椒盐|蜂蜜|海盐|奶油|香辣|蒜香|黑糖)'+re.escape(hit['name']),term))), '')
            if compound:
                name=compound
            elif ending:=next((t for t in counts if re.fullmatch('[一-鿿]{1,3}[糖饼酥糕]',t)
                               and hit['name']+t in speech),None):
                name=hit['name']+ending
            elif row.get('category') in (UNKNOWN,None,'其他',hit['name'],hit['category']):
                name=hit['name']
    kernels = KERNEL.search(speech[:110])
    if (not titles and kernels and KERNEL.search(screen) and not hit.get('recipe')
            and not NEGATIVE.search(speech+screen)
            and (PEELED.search(speech) or PEELED.search(screen))):
        base = kernels[2]
        flavor = next((word for word in FLAVOUR.split('|') if word+base in screen and word in speech),'')
        name = flavor+base+'仁'
    if not name:
        return
    form=form_of(name)
    name=standard(name)
    terms=[name]
    if name.endswith('仁'):
        terms += [name[-3:], name[-3:-1]+'果仁']
        if PEELED.search(speech) and PEELED.search(screen):
            form='去皮'
    if re.search('[抱夹裹]',name):
        terms.extend(re.split('[抱夹裹]',name))
        terms += [re.sub('[抱夹裹]',v,name) for v in '爆包']
    heard=any(word in speech for word in terms)
    written=any(word in screen for word in terms)
    if not (heard or written):
        return
    source='OCR+口播' if heard and written else '口播' if heard else 'OCR'
    evidence=[]
    if heard:
        excerpt=next((s for s in re.split('[，。！？,!?]',speech) if any(word in s for word in terms)), '')
        evidence.append('口播 '+excerpt[:60])
        if form=='去皮' and not PEELED.search(excerpt):
            process=next((s for s in re.split('[，。！？,!?]',speech) if PEELED.search(s)), '')
            if process:
                evidence.append('口播 '+process[:60])
    for at,text in lines:
        if any(word in text for word in terms) or form=='去皮' and PEELED.search(text):
            evidence.append(f'OCR {at}秒 '+text[:55])
    return name,source,form,evidence[:9]


def fuse(row,info=None):
    """Manual > validated Astra > direct product text > visual fallback."""
    import library
    info=info or {}
    label=row.get('category') or UNKNOWN
    origin=row.get('categorySource') or ''
    group=library.product_group(row)
    explicit=re.fullmatch(r'([\u4e00-\u9fff]{2,20})[-_][1-9]\d{7,18}',group)
    if row.get('productOverride') or origin in MANUAL or explicit:
        if explicit and not row.get('productOverride'):
            return bind(row,explicit[1])
        manual=(row.get('productOverride') or label).split()[0]
        project(row,standard(manual),origin if origin in MANUAL else '人工修正',form_of(manual),
                [manual],(row.get('products') or [])[1:])
        return row
    quality = row.get('importQuality') or {}
    if (row.get('video') and row.get('samples') and row.get('indexState')=='ready'
            and (quality.get('similar', 0) >= 2 or quality.get('soft', 0) >= 2
                 or not quality and origin in ('画面识别','仅单模型推测','证据不足'))):
        import sku_images
        if len(sku_images.usable_views(row)) < 2:
            project(row, UNKNOWN, '证据不足', '未明确', ['缺少不同角度的清晰主体画面'])
            return row
    if origin in ('双模型推测','双视觉模型','画面识别','多片段推测','抽帧复核'):
        row['_visualProduct'] = label
    if info and (observed := food_identity(info)):
        row['_observedFood'] = observed
    astra=row.get('astra') or {}
    if origin=='Astra 多帧核验' and astra.get('state')=='recognized' and astra.get('confidence')=='高':
        # Keep lower-priority text visible for auditing, never as an alternative primary label.
        if info and (proposal:=subtitle.detect(info)):
            row['subtitleProduct']=proposal
        project(row,label,ASTRA,form_of(label),[astra.get('reason',''),*astra.get('evidence',[])])
        return row
    if info:
        # Keep the detector's audit data, but it cannot write over a higher-ranked decision.
        proposal=subtitle.detect(info)
        if proposal:
            proposal['state']='candidate'
            if proposal['strong']:
                proposal['state']='supported' if label in (proposal['name'],proposal['category']) else 'conflict'
            row['subtitleProduct']=proposal
        decision=text_choice(row,info)
        if decision:
            name,source,form,evidence=decision
            aliases=[]
            if form=='调味料':
                speech=''.join(s.get('text','') for s in info.get('speech',[]))
                objects = [m[0] for m in NAMES.finditer(speech) if m[0] not in name]
                if objects:
                    row['sceneProducts']=list(dict.fromkeys([*row.get('sceneProducts',[]),*objects]))
            if name.endswith('仁') and len(name)>3:
                aliases.append(name[-3:])
            if name in subtitle.NAMES and subtitle.category(name) not in (name, name[:-1]):
                aliases.append(subtitle.category(name))
            hit=row.get('subtitleProduct')
            if hit:
                hit['state']=('supported' if label==name else 'applied') if hit['name'] in [name,*aliases] else 'retained'
            project(row,name,source,form,evidence,aliases)
            return row
    fallback={'双模型推测':'双视觉模型','画面文字':'OCR','字幕复核':'OCR'}.get(origin,origin or '基础分类')
    row.update(canonical_product=label,canonical_source=fallback if label!=UNKNOWN else '证据不足',
               product_form=form_of(label),canonical_evidence=[origin or '基础分类',label])
    return row
