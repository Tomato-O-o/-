"""Picker decision policy. Scores are cosine similarities, not probabilities."""
from functools import lru_cache
import re

import product_labels as labels
import product_query
import source_identity as identity
import sku_images as images

AUTO, HIGH, BLOCK, WAIT = TIERS = ('自动绑定','高优候选','冲突排除','待补查')
STRONG = labels.MANUAL | labels.TEXT | {labels.ASTRA}
UNKNOWN = identity.NOISE | {'','酱料','面食','其他素材','待复核','肉食','调味品'}
OPPOSITES = [('带壳','去皮'),('带壳','去壳'),('带壳','鲜果'),('果干','鲜果'),
             ('主食面条','调味料'),('夹心','带壳'),('夹心','去壳'),('夹心','去皮')]
# Category nouns and shape descriptors are shared by all product policies.
PACKAGING = re.compile('包装|袋装|瓶身|罐装|品名标签')
SLICE_EVIDENCE = re.compile(r'圆片|方形|方片|方块|方正|片状|切片|薄片|切边')
BLEND_EVIDENCE = re.compile(r'多色|多种颜色|混合米粒|多种米粒|混合谷物|多种豆类|多种蔬菜')
VARIANT_CUES = (
    r'[红黄绿蓝黑白紫]色(?:包装|袋|瓶|标|款)',
    r'\d+(?:\.\d+)?(?:克|毫升)(?:装|/袋|/瓶)',
    r'(?:迷你|大号|小号)', r'(?:独立包装|散装|瓶装|罐装)',
    r'(?:特辣|微辣|不辣)', r'(?:原味|奶油味|巧克力味|草莓味|焦糖味|五香味|椒盐味)',
    r'(?:冻干|晒干|油炸)', r'(?:切片|整颗)',
)


def needs_detail(term):
    return (term.endswith(('片','酱','调味料', *labels.CATEGORIES['面点'], *labels.CATEGORIES['方形切片']))
            or bool(labels.COLOURS.search(term)))


def supplement(term):
    return f'能看清{term}主体、形态与包装的不同角度实拍' if term else ''


def form(text):
    if product_query.SHELLED.search(text) and not product_query.IN_SHELL.search(text):
        return '去壳'
    value = labels.form_of(text)
    if value == '未明确' and any(noun in text for noun in labels.CATEGORIES['主食面条']):
        return '主食面条'
    return value


def match_name(text):
    # Keep the source spelling and its tags intact in the library.
    name = labels.standard(text)
    return labels.MATCH_ALIASES.get(name, name)


@lru_cache(maxsize=2048)
def profile(title):
    query = product_query.parse(title)
    text = query.title
    term = match_name(query.primary())
    main = query.phrase(term)
    physical = form(main)
    # Explicit shell state may follow a sales boundary. A trailing ingredient
    # ending in 仁, on the other hand, must not change the form of the main item.
    clause = product_query.CONTEXT.split(text, 1)[0]
    if (product_query.SHELLED.search(clause) or product_query.IN_SHELL.search(clause)
            or '夹心' in clause):
        physical = form(clause)
    if query.leading and term.endswith('面'):
        physical = '主食面条'
    if physical == '未明确':
        physical = form(term)
    return text, term, physical


def interpretation(query, raw, scores):
    """Choose a title interpretation after scoring. A photo cannot waive a conflict."""
    target = profile(query.title)
    word = known(raw)
    term = target[1]
    if (not word or same_subject(word, term) or not query.describes(word)
            or query.auxiliary_for(term)):
        return target
    # A verified longer listing name must occur as a unit, not in the usage tail.
    specific = (len(word) > len(term) and
                (query.head == word or (term and (word.endswith(term) or word.startswith(term)))))
    if (specific and not needs_detail(term) and not labels.COLOURS.search(query.title)
            and (visual_identity(raw) or exact_reference(scores))
            and not form_conflict(raw, target[2])):
        shape = form(word)
        return query.title, word, shape if shape != '未明确' else target[2]
    return target


def family(text):
    return re.sub(r'^(?:鲜摘|新鲜|鲜|带壳|去壳|去皮|去核|纸皮|薄皮)|(?:果?干|冻干)$','',text)


def same_subject(word, term):
    if not word or not term:
        return False
    if labels.MATCH_ALIASES.get(word,word) == labels.MATCH_ALIASES.get(term,term):
        return True
    # Only an abbreviated usage may differ. Never equate two different variants.
    left, right = (labels.PROCESSED.fullmatch(name) for name in (word, term))
    return bool(left and right and (left[1],left[3]) == (right[1],right[3])
                and not (left[2] and right[2]))


def visual_identity(item):
    """Product evidence that does not depend on a listing title or a transcript."""
    raw = item.get('_beforeBinding',item)
    source = raw.get('canonical_source')
    return (source in {labels.ASTRA, '双视觉模型', '画面识别', '抽帧复核'}
            or same_subject(labels.standard(raw.get('_visualProduct','')),known(raw)))


def coarse_match(word, term):
    """A category ending in 具/类 is only a search hint, never SKU proof."""
    if not word or not term or word == term:
        return False
    return any(a.endswith(('具','类')) and (b.endswith(a[:-1]) or b in labels.CATEGORIES.get(a, ()))
               for a,b in ((word,term),(term,word)) if len(a)>1)


def exact_reference(scores):
    return bool(scores and scores[0] >= .99999 and scores[1] >= .72)


def known(item):
    word = identity.normalize(item.get('canonical_product') or item.get('category'))
    return '' if word in UNKNOWN or len(word)<2 else match_name(word)


def form_conflict(item, wanted):
    # A human SKU binding must not erase the physical form observed in the source.
    original = item.get('_beforeBinding',item)
    actual = original.get('product_form')
    if not actual or actual == '未明确':
        actual = form(known(original))
    return any({actual,wanted} == {a,b} for a,b in OPPOSITES)


def visual_requirements(target):
    """Names which must describe the object itself, not a separate prop or action."""
    title, term, wanted = target
    q = product_query.parse(title)
    prefix = q.modifier(term) if term and term in q.head else ''
    if wanted == '去壳' and term and term + '仁' in q.head:
        return (term + '仁', '去壳' + term)
    if term.endswith(('脆片', '干片', '切片')):
        return (term,)
    suffix = q.head.partition(term)[2] if term else ''
    if re.match(r'干(?!货|拌|炒|煮|净)', suffix) and not suffix.startswith('干片'):
        return (term + '干', '干制' + term)
    if shape := product_query.SHAPE.match(suffix):
        return (term + shape[0],)
    shape = product_query.SHAPE.search(prefix)
    if shape:
        return (shape[0] + term,)
    process = product_query.PROCESS.search(prefix)
    if process:
        return (prefix + term,)
    # A compound recipe with a different visible body is not a generic staple.
    if (len(prefix) >= 4 and labels.NAMES.search(prefix)
            and (wanted == '主食面条' or re.search(r'果蔬|蔬菜|多色|混合|纯[红黄绿蓝紫黑白]色', title))):
        return (prefix + term,)
    if colour := q.colour(term):
        return (colour[0][0] + term, colour[0][0] + '色' + term)
    return ()


def short_subject(name, target):
    """Generate a lead only. A full visual label is still required at source."""
    _, term, _ = target
    return bool(len(name) >= 2 and name != term and
                (term in (name + '脆片', name + '切片', name + '干片', name + '仁')
                 or re.sub(r'(?<=.)[大中小](?=.$)', '', term) == name))


def role_problem(raw, target):
    title, term, _ = target
    query = product_query.parse(title)
    if query.auxiliary_for(term):
        return '制作辅料与制成品主体不同'
    seen = ' '.join(x for x in raw.get('canonical_evidence') or [] if isinstance(x, str))
    if product_query.READY.search(title) and re.search(r'泡发|入汤|下锅煮|加入.{0,3}汤', seen):
        return '仅有泡发或烹煮用途，不能替代即食成品'
    return ''


def variant_problem(item, target, *, visual_label=''):
    return variant_issue(item, target, visual_label=visual_label)[1]


def variant_issue(item, target, *, visual_label=''):
    """Return a stable reason group independently of the message shown to users."""
    title, term, wanted = target
    raw = item.get('_beforeBinding', item)
    if problem := role_problem(raw, target):
        return 'context', problem
    if form_conflict(raw, wanted):
        return 'conflict', '原片形态与绑定商品冲突'
    name = known(raw)
    seen = ' '.join(x for x in raw.get('canonical_evidence') or [] if isinstance(x,str))
    observed = labels.normalize_name(f'{name} {seen} {visual_label}')
    query = product_query.parse(title)
    state = query.variant_state(term, observed)
    if state == 'conflict':
        return 'conflict', '原片颜色或口味与商品冲突'
    if state == 'unknown':
        return 'identity', '原片未能证实商品指定的颜色或口味'
    # Peeling in the footage is evidence of the incoming form, not the delivered form.
    shell = product_query.IN_SHELL.search(observed) or re.search(
        r'(?<!已)(?<!未)剥壳(?:过程|特写|试吃|后)', observed)
    if wanted == '去壳' and shell:
        return 'conflict', '原片带壳，与商品的去壳要求冲突'
    if wanted == '去壳' and product_query.SHELLED.search(title) and raw.get('product_form') != '去壳' and not (
            product_query.SHELLED.search(observed) or re.search(r'果仁|已剥好', observed)):
        return 'identity', '原片缺少去壳形态依据'
    if (wanted == '去壳' and term and term + '仁' in query.head
            and not (raw.get('product_form') == '去壳' or term + '仁' in observed
                     or product_query.SHELLED.search(observed))):
        return 'identity', '原片未能证实净仁形态'
    if wanted == '带壳' and product_query.SHELLED.search(observed) and not shell:
        return 'conflict', '原片已去壳，与商品的带壳要求冲突'
    for pattern in VARIANT_CUES:
        requested = set(re.findall(pattern, title))
        actual = set(re.findall(pattern, observed))
        if requested and actual and requested.isdisjoint(actual):
            return 'conflict', '原片包装、口味、规格或尺寸与商品描述不符'
    if not needs_detail(term):
        return '', ''
    detected = (raw.get('_observedFood') or [''])[0]
    if detected and not same_subject(detected, term):
        return 'conflict', f'原片中的{detected}与{term}不符'
    if (raw.get('canonical_source') not in STRONG - {'人工绑定'}
            or re.search('不是|并非|未见|未显示|无法确认', observed)
            or (term not in observed and not same_subject(name, term))):
        return 'identity', '缺少独立的原片证据，请补' + supplement(term)
    if not re.search('粉$|面团$',term) and re.search('预拌粉|面粉|揉面|面团|面包粉|发酵粉',observed):
        return 'conflict', '原料或加工过程不能证明成品'
    square = term.endswith(labels.CATEGORIES['方形切片']) or re.search('方形|方片', title)
    if (square or term.endswith('片')) and not (SLICE_EVIDENCE.search(seen) or visual_label.endswith(('脆片', '干片', '切片'))):
        return 'identity', '缺少成品形态依据，请补' + supplement(term)
    if labels.COLOURS.search(term):
        if re.search('单一谷物|单色米|只有一种|仅一种|单一品种',observed):
            return 'conflict', '单一原料不能证明混合商品'
        if not BLEND_EVIDENCE.search(seen):
            return 'identity', '缺少混合成品形态依据，请补' + supplement(term)
    if square and re.search('圆面包|圆形|汉堡|面包卷|餐包|球形|圆片', observed):
        return 'conflict', '成品外形与所选规格冲突'
    return '', ''


def upload_problem(items, title):
    target = profile(title)
    term = target[1]
    if not items and not needs_detail(term) and '切片' not in title:
        return ''
    if not items:
        return '缺少可核对的主商品来源'
    packaging = False
    for item in items:
        raw = item.get('_beforeBinding', item)
        if raw.get('video') and len(images.usable_views(raw)) < 2:
            return '缺少独立主体画面，不能自动上传'
        if problem := variant_problem(raw, target):
            return problem
        seen = ' '.join(x for x in raw.get('canonical_evidence') or [] if isinstance(x,str))
        if '切片' in title and (known(raw) != term or not re.search('切片|片状|薄片|干片', seen)):
            return '缺少切片规格证据，不能自动上传'
        if PACKAGING.search(seen) and not re.search('未见|无包装|模糊|看不清', seen):
            packaging = True
    if (needs_detail(term) or '切片' in title) and not packaging:
        return '缺少原片包装证据，不能自动上传'
    return ''


def compare(item, word, target, *, visual_label=''):
    title, term, wanted = target
    if not word:
        return WAIT,'主商品待确认',False
    if form_conflict(item,wanted):
        return BLOCK,'形态冲突 · 原片和目标商品不同',False
    actual = item.get('product_form')
    if not actual or actual == '未明确':
        actual = form(word)
    if any((a in word and b in title) or (b in word and a in title) for a,b in identity.VARIANTS):
        return BLOCK,'规格相反',False
    if '夹心' in (actual,wanted) and actual != wanted:
        return BLOCK,'夹心与单品不符',False
    if same_subject(word,term) or (visual_label == term and short_subject(word, target)):
        word = term
    if term and word != term and (term.endswith(word) or family(word)==family(term)):
        # A less specific label may be listed for review but cannot prove a variant.
        if actual == wanted == '调味料' or wanted=='带壳' and actual=='未明确':
            return HIGH,word+' · 需核对口味、包装和形态',False
    if problem := variant_problem(item, target, visual_label=visual_label):
        return BLOCK,problem,False
    if word != term:
        if needs_detail(term) and term in ''.join(str(x) for x in item.get('canonical_evidence') or []):
            return HIGH,term+' · 核实规格',False
        if not term:
            return WAIT,'目标主商品待核',False
        return BLOCK,f'主商品不同 · {word} / {term}',False
    if word in title and (title.index(word)>10 or identity.RELATED.search(title[:title.index(word)])
                          or identity.OTHER.match(title.split(word,1)[1])):
        return WAIT,'仅见用途或配料线索',False
    if wanted=='调味料' and actual=='未明确':
        return BLOCK,'食材与调味料不符',False
    strong = (actual == wanted and actual != '未明确' and
              item.get('canonical_source') in STRONG and not needs_detail(term))
    return HIGH,word+' · '+(actual if actual!='未明确' else '规格待核'),strong


def result(tier, reason, code='', score=None, support=None):
    return dict(tier=tier, reason=reason, itemId=code, visualScore=score, secondFrame=support)


class Matcher:
    def __init__(self, shop, products, today, single=True):
        self.products = products
        self.today = today
        self.single = single
        self.targets = {code:profile(p['name']) for code,p in products.items()}
        self.photos = {}
        self.related = {}
        for code,p in products.items():
            # A verified local shop-card snapshot is only a fallback for legacy, URL-less rows.
            source = p if p.get('imageUrl') else dict(p,imageUrl='card-210-'+code)
            v = images.load(images.photo_path(shop,source),(768,))
            if v is not None:
                self.photos[code] = v
        self.indexed = images.views() if self.photos else {}

    def codes(self, word):
        if word not in self.related:
            root = family(word)
            self.related[word] = [code for code,(title,term,_) in self.targets.items()
                                  if word and (word in title or (len(root)>=2 and root in title)
                                               or (term and family(term)==root) or coarse_match(word, term) or same_subject(word, term))]
        return self.related[word]

    def classify(self, item, row, selected=''):
        raw = item.get('_beforeBinding',item)
        word = known(raw)
        last = row.get('last') or {}
        audit = last.get('evidence') or {}
        linked = row.get('bound') or ''
        ids = row.get('ids',[])
        codes = dict.fromkeys(self.codes(word))
        for code in [*ids,linked,selected]:
            if code in self.targets:
                codes[code] = None
        frames = None
        if self.photos.keys() & codes.keys():
            frames = images.frames(raw,self.indexed) if images.usable_views(raw) else None
        positions = images.usable_views(raw) if codes else ()
        found = {}
        for code in codes:
            target = self.targets[code]
            tier,reason,strong = compare(raw,word,target)
            scores = images.independent_scores(frames,self.photos.get(code),positions)
            score,support = scores or (None,None)
            alias = coarse_match(word,target[1])
            if alias and not variant_problem(raw,target):
                if exact_reference(scores):
                    tier,reason,strong = HIGH,'主图与独立实拍一致，名称粒度不同，请核对款式',False
                else:
                    tier,reason,strong = WAIT,'仅有大类相符，需核对具体款式',False
            if row.get('conflict') or (ids and code not in ids) or (linked and linked!=code):
                tier,reason = BLOCK,'已登记其他商品或编号冲突'
            elif tier == BLOCK:
                strong = False
            elif len(positions) < 2 or (code in self.photos and (not scores or score < .50 or support < .45)):
                tier,reason,strong = WAIT,'缺少两幅独立有效的主体画面，请补不同角度的实拍',False
            elif scores is None and (needs_detail(target[1]) or raw.get('canonical_source') in labels.TEXT
                                     and not visual_identity(raw)):
                tier,reason,strong = WAIT,'缺少主图与原片的多帧核对',False
            elif tier!=BLOCK and audit.get('candidate')==code and audit.get('verdict')=='候选不符':
                tier,reason = BLOCK,'历史复核不符 · '+last['note']
            elif tier!=BLOCK and (row['state'] in ('需重审','原件异常','已解除') or
                                  (row['state']=='暂缓' and not (last.get('actorType')=='AI'
                                   and audit.get('candidate')==code and audit.get('verdict')=='待补证'))):
                tier,reason = WAIT,'历史记录待复核'
            elif tier==HIGH and ((not linked and row.get('group')) or not row['usage']
                    or item.get('archived')
                    or item.get('indexState')!='ready' or item.get('previewOnly')
                    or re.search('不补镜|禁用|禁止使用|不可用',item.get('tags',''))):
                tier,reason = WAIT,'已有同款组或原片暂不可用'
            elif tier==HIGH and linked == code and row['state']=='人工绑定' and last.get('actorType')!='AI':
                reason = '沿用人工绑定'
            elif tier==HIGH and row['state']=='暂缓':
                reason = '待补证 · '+last['note']
            if needs_detail(target[1]) and tier == HIGH and not linked:
                strong = False
                reason = target[1] + ' · 仅品类相符，请逐条核对包装和规格'
            if tier not in (HIGH,AUTO):
                strong = False
            found[code] = dict(result(tier,reason,code,score,support),strong=strong,
                               canonical_product=target[1],product_form=target[2])
        matches = [r for r in found.values() if r['tier']==HIGH]
        matches.sort(key=lambda r:(r['strong'],r['visualScore'] if r['visualScore'] is not None else -2),
                     reverse=True)
        if matches:
            best = matches[0]
            score = best['visualScore']
            if (not last and not linked and not ids and self.single and best['strong']
                    and score is not None and score>=.84 and best['secondFrame']>=.72
                    and self.products[best['itemId']]['updated'][:10]==self.today
                    and all(r['visualScore'] is not None and score-r['visualScore']>=.04 for r in matches[1:])):
                best.update(tier=AUTO,reason=best['reason']+' · 主图与多帧吻合')
        else:
            best = result(WAIT,'本店暂无明确对应商品')
            related = [found[c] for c in self.codes(word)]
            if related and all(r['tier']==BLOCK for r in related):
                best = max(related,key=lambda r:(
                    '形态冲突' in r['reason'] or '历史复核' in r['reason'],
                    family(word)==family(self.targets[r['itemId']][1]),
                    r['visualScore'] is not None))
        return best, found.get(selected)
