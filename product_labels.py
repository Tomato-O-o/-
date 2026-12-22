"""Resolve one primary product per asset. No SKU, rights or video edits are written here."""
import re
from collections import Counter

import astra_review
import source_identity
import subtitle_product as subtitle

FIELDS = ('canonical_product','canonical_source','product_form','canonical_evidence')
MANUAL = {'人工修正','用户纠正','已有标签','人工绑定'}
ASTRA = 'Astra 高置信度'
TEXT = {'OCR','口播','OCR+口播'}
UNKNOWN = '待确认'
WALNUT = re.compile(r'(?:去皮|脱衣|去壳|物理去皮)?(蜂蜜|椒盐|琥珀|原味)?核桃(?:果?仁)')
PEELED = re.compile(r'(?<!不)(?<!未)(?:物理去皮|去皮|脱衣)')
SHELL = re.compile(r'(?<!不)(?:带壳|纸皮|薄皮|薄壳)')
FRUIT = r'(?:苹果|梨|芒果|西梅|草莓|樱桃|榴莲|葡萄|蓝莓|香蕉|菠萝|黄桃|蔓越莓|无花果|桂圆|红枣|荔枝|山楂|猕猴桃|柿子|杏|梅子|桑葚)'
INTRO = re.compile(r'(?:这款|这袋|这包|这瓶|今天介绍的是|我推荐的是|这就是|主打的是|品名[是:：])(?:正宗的?|咱家的?)?')
NAMES = re.compile('|'.join(re.escape(term) for term in sorted(
    (subtitle.VOCAB | set(subtitle.NAMES) | subtitle.FORMS | source_identity.EXTRA) - subtitle.GENERIC,
    key=lambda term: (-len(term),term))))
COMPOUND = re.compile(r'[\u4e00-\u9fff]{2,6}?(?:调料包?|调味料|料包)')
QUALIFIED = re.compile(r'(?:新鲜|鲜摘|鲜)'+FRUIT+r'|(?:纸皮|薄皮|带壳|薄壳)核桃|(?:去皮|去核){1,2}红枣')
NEGATIVE = re.compile(r'不是|并非|不含|不加|不放|不买|替代|对比|配料|原料|加入|用来做|搭配|不推荐|不建议|别买')


def specific_name(text):
    # Keep the selling variant when the general vocabulary only knows the base food.
    head = re.split('搭配|适用|适合|用来做|可做|配料|用于', text, 1)[0]
    rice = re.search(r'([三五七九十3579])色(?:混合|杂粮)?(?:糙米|米)(?!粉|糕|饼|糊|酒)', head)
    if rice:
        count = rice[1].translate(str.maketrans('3579', '三五七九'))
        return count + '色糙米'
    if '山楂片' in head and not re.search('调味料|料包|果茶|泡茶|山楂片粉', head):
        return '山楂片'
    if not re.search('面包粉|面粉|预拌粉|吐司粉|馒头粉|模具|吐司盒|面包机|酵母', head):
        if re.search('牛油果.{0,4}小馒头', head):
            return '牛油果小馒头'
        if re.search('[吐土]司(?!酱|模|盒|粉)', head):
            return '吐司'
        if '全麦面包' in head:
            return '全麦面包'
        if '小馒头' in head:
            return '小馒头'
    sauce = re.search('火鸡面酱|甜面酱', head)
    if sauce:
        return sauce[0]
    match = re.search(r'葱油拌面酱|陈皮瓜子(?!仁)',text)
    return match[0] if match else ''


def form_of(product):
    if re.search('夹心|夹核桃|抱莲子|夹枣',product):
        return '夹心'
    if re.search('调味料|调料|蛋料$|料包|底料|蘸料|腌料|酱油|辣椒酱|蒜蓉酱|拌面酱|甜面酱|火鸡面酱',product):
        return '调味料'
    if PEELED.search(product):
        return '去皮'
    if re.search('去壳|脱壳|核桃仁|核桃果仁|瓜子仁|花生仁|杏仁果',product):
        return '去壳'
    if SHELL.search(product) or '陈皮瓜子' in product:
        return '带壳'
    if re.search(FRUIT+r'(?:果)?干|果干|冻干'+FRUIT,product):
        return '果干'
    if re.search('鲜果|鲜核桃|青皮核桃|(?:新鲜|鲜摘|鲜)'+FRUIT+r'$',product):
        return '鲜果'
    return '未明确'


def standard(name):
    if match:=WALNUT.fullmatch(re.sub('^(?:有机|特级|纯天然|野生)','',name)):
        return (match[1] or '')+'核桃仁'
    return name


def bind(row, title, source='人工绑定'):
    """Resolve a confirmed shop title without treating an ingredient or a numeric SKU as the name."""
    name=title
    if source=='人工绑定':
        compound=WALNUT.search(title)
        if compound and not re.search('夹核桃|核桃仁[粉酥糕]',title):
            name=compound[0]
        else:
            introduced=explicit_intro('这款'+title)
            name=specific_name(title) or introduced or source_identity.product_term(title) or title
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
        match=COMPOUND.match(tail) or WALNUT.match(tail) or QUALIFIED.match(tail) or NAMES.match(tail)
        if not match:
            continue
        name=match[0]
        suffix=tail[len(name):]
        if (name not in subtitle.GENERIC and not subtitle.SUFFIX.match(suffix)
                and not re.match('蛋|仁|果仁|夹|调料|专用|味|做的|做成|做法|配料|酥|糖|果干',suffix)):
            return name
    return ''


def kernel_evidence(speech,screen):
    return (re.search('(?:熟|椒盐|脱壳|去壳|免剥|不用剥壳的)瓜子仁',screen)
            or ('瓜子仁' in speech and re.search('去(?:了)?壳的|免剥壳|不用剥壳',speech)))


def food_identity(info):
    """Require separate observations for names commonly confused by appearance."""
    speech = ''.join(source_identity.normalize(s.get('text')) for s in info.get('speech', []))
    lines = [(f.get('time'), source_identity.normalize(line.get('text')))
             for f in info.get('screens', []) for line in f.get('lines', [])]
    for name, pattern in (('刺梨干', '刺梨干'), ('山楂片', '山楂片'),
                          ('大麦仁', r'^(?:大麦米|大麦仁|大麦)$'),
                          ('七色糙米', r'[七7]色(?:杂粮|混合)?糙?米(?!粉|糕|糊|酒)')):
        if re.search(r'(?:不是|不含|并非|替代|搭配|加入|原料).{0,4}' + re.escape(name), speech):
            continue
        hits = [(t, s) for t,s in lines if re.search(pattern,s)
                and not re.search('不是|不含|并非|配料|替代|搭配|加入|对比|原料',s)]
        spoken = bool(re.search(pattern,speech))
        times = {t for t,_ in hits if isinstance(t,(float,int))}
        if not (hits and spoken or len(times)>1 and max(times)-min(times)>=.45):
            continue
        if name == '大麦仁' and not any(s in ('大麦仁','大麦米') for _,s in hits):
            continue
        return (name, 'OCR+口播' if spoken else 'OCR',
                '果干' if name=='刺梨干' else '未明确',
                [f'OCR {t}秒 {s[:45]}' for t,s in hits[:4]])


def text_choice(row,info):
    if row.get('_observedFood'):
        return row['_observedFood']
    speech=''.join(source_identity.normalize(s.get('text')) for s in info.get('speech',[]))
    lines=[(f.get('time'),source_identity.normalize(x.get('text')))
           for f in info.get('screens',[]) for x in f.get('lines',[])]
    screen=''.join(text for _,text in lines)
    # A package label naming kernels differs from a tasting shot describing the inside.
    if detected:=kernel_evidence('',screen):
        return '瓜子仁','OCR','去壳',[detected[0]]
    if kernel_evidence(speech,''):
        return '瓜子仁','口播','去壳',[speech[:100]]
    sauce = r'葱油(?:拌面)?酱(?:汁|料)?'
    spoken,printed = re.search(sauce,speech),re.search(sauce,screen)
    if (spoken and printed or (spoken or printed) and '葱油拌面酱' in row.get('name','')):
        return ('葱油拌面酱','OCR+口播' if spoken and printed else ('口播' if spoken else 'OCR'),
                '调味料',[m[0] for m in (spoken,printed) if m])
    hit=row.get('subtitleProduct') or {}
    titles={m[1] for _,text in lines if (m:=subtitle.TITLE.fullmatch(text)) and not subtitle.EXPLICIT.search(text)}
    # A lone, unknown OCR string in a recipe needs corroboration. Do not infer from a list.
    if len(titles)==1:
        title=next(iter(titles))
        if (title not in speech and screen.count(title)<2 and not NAMES.fullmatch(title)
                and not COMPOUND.fullmatch(title) and not WALNUT.fullmatch(title) and form_of(title)=='未明确'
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
    # Finished kernels outrank the raw in-shell ingredient in the same description.
    kernels=WALNUT.search(speech[:110])
    if (not titles and kernels and WALNUT.search(screen) and not hit.get('recipe')
            and not re.search('夹核桃|核桃仁[粉酥糕]|配料表|不含核桃|不是核桃|加入核桃仁',speech+screen)
            and (not name or name in ('核桃','核桃仁','核桃果仁') or WALNUT.fullmatch(name))
            and (PEELED.search(speech) or PEELED.search(screen) or hit.get('strong') and hit.get('category')=='核桃')):
        flavor=next((word for word in ('蜂蜜','椒盐','琥珀','原味')
                     if word+'核桃' in screen and word in speech),'')
        name=flavor+'核桃仁'
    if not name:
        return
    form=form_of(name)
    name=standard(name)
    terms=[name]
    if name.endswith('核桃仁'):
        terms+=['核桃仁','核桃果仁']
        if PEELED.search(speech) and PEELED.search(screen):
            form='去皮'
    if name=='桂圆抱莲子':
        terms+=['桂圆爆莲子','桂圆肉','莲子']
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
    if info and (observed := food_identity(info)):
        row['_observedFood'] = observed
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
            if '酸菜' in name and form=='调味料':
                aliases.append('酸菜')
                speech=''.join(s.get('text','') for s in info.get('speech',[]))
                if '面条' in speech:
                    row['sceneProducts']=list(dict.fromkeys([*row.get('sceneProducts',[]),'面条']))
            if name.endswith('核桃仁') and name!='核桃仁':
                aliases.append('核桃仁')
            if name in subtitle.NAMES and subtitle.category(name) not in ('核桃',name):
                aliases.append(subtitle.category(name))
            hit=row.get('subtitleProduct')
            if hit:
                hit['state']=('supported' if label==name else 'applied') if hit['name'] in [name,*aliases] else 'retained'
            project(row,name,source,form,evidence,aliases)
            return row
    if (origin in ('仅单模型推测','文件名线索','证据不足') and label in ('面条',UNKNOWN)
            and re.fullmatch(r'葱油拌面酱(?:\s*[(（]\d+[)）])?\.\w+',row.get('name',''))):
        project(row,'葱油拌面酱','文件名线索','调味料',[row['name']])
        return row
    fallback={'双模型推测':'双视觉模型','画面文字':'OCR','字幕复核':'OCR'}.get(origin,origin or '基础分类')
    row.update(canonical_product=label,canonical_source=fallback if label!=UNKNOWN else '证据不足',
               product_form=form_of(label),canonical_evidence=[origin or '基础分类',label])
    return row
