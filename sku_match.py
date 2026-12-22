"""Picker decision policy. Scores are cosine similarities, not probabilities."""
from functools import lru_cache
import re

import product_labels as labels
import source_identity as identity
import sku_images as images
from engine import np

AUTO, HIGH, BLOCK, WAIT = TIERS = ('自动绑定','高优候选','冲突排除','待补查')
STRONG = labels.MANUAL | labels.TEXT | {labels.ASTRA}
UNKNOWN = identity.NOISE | {'','酱料','面食','其他素材','待复核','肉食','调味品'}
GARLIC = {'蒜蓉酱','蒜蓉辣椒酱','蒜泥辣椒酱'}
OPPOSITES = [('带壳','去皮'),('带壳','去壳'),('带壳','鲜果'),('果干','鲜果'),
             ('主食面条','调味料'),('夹心','带壳'),('夹心','去壳'),('夹心','去皮')]
WALNUT = re.compile('^(?:新疆|山西|青皮|湿|鲜|薄皮|纸皮|带壳|去皮|去壳|薄壳|原味|椒盐|蜂蜜|琥珀|脱衣)*核桃(?:果?仁)?$')


def form(text):
    value = labels.form_of(text)
    if value == '未明确' and re.search('面条|挂面|拉面|方便面|意大利面|通心粉',text):
        return '主食面条'
    return value


@lru_cache(maxsize=2048)
def profile(title):
    text = identity.normalize(title)
    term = identity.product_term(text)
    if re.search('蒜[泥蓉].{0,3}(?:辣椒酱|剁椒酱)',text):
        term = '蒜蓉辣椒酱'
    if re.search('老坛酸菜.{0,3}(?:调料|料包|调味料)',text):
        term = '老坛酸菜调料'
    # Product heads outrank ingredients, serving suggestions and SEO keywords.
    head = re.split('官方|旗舰|专用|家用|搭配|适用|适合',text,1)[0] or text
    main = re.search('豆腐乳|咖啡豆|桂圆肉干|蒸肉米粉|豆浆粉|月饼枧水|皮蛋肠|盐焗鸡粉|'
                     '红豆沙馅|烧烤调料|香肠调料|腌蛋料|酱肉腌料|焖饭酱汁|豆腐王|泡打粉|'
                     '酵母粉?|色素|猪肠衣|老面味酵子|姜黄芝麻盐|五黑粉|红曲米粉|'
                     '黑芝麻糍粑|芝麻丸|五谷杂粮|麻薯包|夹心饼干|苏打饼干|黄油饼干|'
                     '巧克力泥巴派|蔬菜面|面条|挂面|豆腐干|桂圆抱莲子|黄桃罐头|夹核桃|'
                     '擂茶|裙带菜|果肉干|馒头|鲜核桃|脱衣蜂蜜核桃仁|红肠|苹果脆片',head)
    if main and term not in GARLIC and form(text)!='调味料':
        term = main[0]
    if main and re.search('料|粉|汁|酵|色素|肠衣|馅',main[0]):
        term = main[0]
    if re.search('核桃(?:油|酥|糕|软糕|粉|馅)|黑芝麻丸|五黑粉',text):
        term = re.search('核桃(?:油|酥|糕|软糕|粉|馅)|黑芝麻丸|五黑粉',text)[0]
    if re.search('紫苏酱|西瓜酱|皮蛋烧椒酱|腊肉下饭菜',text):
        term = re.search('紫苏酱|西瓜酱|皮蛋烧椒酱|腊肉下饭菜',text)[0]
    if WALNUT.fullmatch(term):
        term = labels.standard(term)
    return text, labels.specific_name(text) or term, form(text)


def family(text):
    if WALNUT.fullmatch(text):
        return '核桃'
    if text in GARLIC or text.endswith('辣椒酱'):
        return '辣椒酱'
    return re.sub(r'^(?:鲜摘|新鲜|鲜|带壳|去壳|去皮|去核)|(?:果?干|冻干)$','',text)


def known(item):
    word = identity.normalize(item.get('canonical_product') or item.get('category'))
    return '' if word in UNKNOWN or len(word)<2 else labels.standard(word)


def form_conflict(item, wanted):
    # A human SKU binding must not erase the physical form observed in the source.
    original = item.get('_beforeBinding',item)
    actual = original.get('product_form')
    if not actual or actual == '未明确':
        actual = form(known(original))
    return any({actual,wanted} == {a,b} for a,b in OPPOSITES)


NEEDED = {
    '山楂片': '能看清山楂片品名、圆片形状和断面的实拍',
    **{n+'色糙米': '能看清'+n+'色米品名和多色混合米粒的实拍' for n in '三五七九十'},
    '吐司': '方形切片吐司的整片、切边和对应包装',
    '全麦面包': '能辨认全麦品名、包装和面包成品的实拍',
    '牛油果小馒头': '牛油果菜菜小馒头的包装、颜色和单颗大小',
    '小馒头': '能辨认小馒头品名和单颗形状的成品实拍',
    '火鸡面酱': '火鸡面酱料瓶身、辣度和酱体，不能只拍拌面',
    '甜面酱': '能看清甜面酱品名和包装的同款实拍',
}


def variant_problem(item, target):
    """Use only pre-binding observations. A selected SKU title is never visual evidence."""
    title, term, wanted = target
    raw = item.get('_beforeBinding', item)
    if form_conflict(raw, wanted):
        return '原片形态与绑定商品冲突'
    if term not in NEEDED:
        return ''
    name = known(raw)
    observed_food = (raw.get('_observedFood') or [''])[0]
    if term == '山楂片' and (observed_food == '刺梨干' or name == '刺梨干'):
        return '原片中的刺梨干与山楂片不符'
    if term.endswith('色糙米') and (observed_food == '大麦仁' or name in ('大麦仁','大麦米')):
        return '大麦仁是单一谷物，不能作为' + term + '同款'
    subtitle = raw.get('subtitleProduct') or {}
    evidence = ' '.join(x for x in raw.get('canonical_evidence') or [] if isinstance(x, str))
    observed = name + ' ' + evidence
    if subtitle.get('strong') or subtitle.get('explicit'):
        observed += ' ' + (subtitle.get('name') or '')
    observed = observed.replace('土司', '吐司')
    if raw.get('canonical_source') == '人工绑定' or re.search('不是|并非|未见|未显示|无法确认', observed):
        return '缺少独立的原片证据，请补' + NEEDED[term]
    if term in ('吐司', '全麦面包', '小馒头', '牛油果小馒头'):
        if (subtitle.get('recipe') or re.search('预拌粉|面粉|揉面|面团|面包粉|发酵粉', observed)
                or (term == '吐司' and re.search('餐包|圆面包|圆形|汉堡|面包卷', observed))):
            return '原料、制作过程或成品外形不符，请补' + NEEDED[term]
    for pattern in (r'(?:红|黄|绿|蓝|黑|白|紫)色(?:包装|袋|瓶)', r'\d+(?:\.\d+)?(?:克|毫升)(?:装|/袋|/瓶)',
                    r'(?:迷你|大号|小号)(?:馒头|吐司|面包)', r'(?:独立包装|散装|瓶装|罐装)'):
        expected = set(re.findall(pattern, title))
        actual = set(re.findall(pattern, observed))
        if expected and actual and expected.isdisjoint(actual):
            return '原片包装、颜色或尺寸与商品描述不符'
    if term == '火鸡面酱' and (name in ('面条', '火鸡面', '方便面') or '特辣' in observed and '特辣' not in title):
        return '面食或辣度与所选酱料不符'
    if term.endswith('色糙米'):
        if re.search('单一谷物|单色米|只有一种|仅一种|纯大麦|单一品种', observed):
            return '单一谷物与多色混合米不符'
        proven = (name == term or labels.specific_name(observed) == term) and (
            observed_food == term or re.search('多色|多种颜色|混合米粒|多种米粒|混合谷物', observed))
    elif term == '山楂片':
        if re.search('刺梨|山楂糖醋|山楂汁|山楂糕|山楂球|山楂条|果丹皮', observed):
            return '品种或加工形态与山楂片不符'
        proven = name == term and (observed_food == term or re.search('圆片|圆形|片状|切片|薄片', observed))
    elif term == '吐司':
        proven = '吐司' in observed and re.search('切片|方形|方片|方块|方正|片状|吐司片', observed)
    elif term == '牛油果小馒头':
        proven = '牛油果' in observed and '小馒头' in observed
    else:
        proven = term in observed
    if not proven or raw.get('canonical_source') not in STRONG:
        return '原片只识别到' + (name or '未明确品类') + '，请补' + NEEDED[term]
    return ''


def upload_problem(items, title):
    target = profile(title)
    term = target[1]
    if term not in NEEDED and term not in ('蒜蓉辣椒酱', '剁椒酱') and not (term == '苹果干' and '切片' in title):
        return ''
    if not items:
        return '缺少可核对的主商品来源'
    packaging = False
    for item in items:
        raw = item.get('_beforeBinding', item)
        if problem := variant_problem(raw, target):
            return problem
        seen = ' '.join(x for x in raw.get('canonical_evidence') or [] if isinstance(x, str))
        if term in ('蒜蓉辣椒酱', '剁椒酱') and (known(raw) != term or raw.get('canonical_source') not in STRONG):
            return '只有辣椒或做菜画面，缺少蒜蓉酱同款证据，不能自动上传'
        if term == '苹果干' and (known(raw) != term or not re.search('切片|片状|苹果干片', seen)):
            return '缺少切片规格证据，不能自动上传'
        if re.search('包装|袋装|瓶身|品名标签', seen) and not re.search('未见|无包装|模糊|看不清', seen):
            packaging = True
    if not packaging:
        return '缺少原片包装证据，不能自动上传'
    return ''


def compare(item, word, target):
    title, term, wanted = target
    if term in NEEDED:
        problem = variant_problem(item, target)
        if problem:
            return BLOCK, problem, False
        if word in ('面包','馒头','调味料','酱料','酱','杂粮','糙米') or term in word or specific_variant(word,term):
            word = term
    actual = item.get('product_form')
    if not actual or actual == '未明确':
        actual = form(word)
    if not word:
        return WAIT,'主商品待确认',False
    if word in title and (re.search(r'专用粉|专用料|调糖包|(?<!葱)伴侣|盐卤|凝固剂|汉堡胚|豆腐王', title)
                          or (word in {'黑芝麻','芝麻','黄豆','五花肉','牛奶','咖啡','豆腐','鸡蛋','黄油'}
                              and re.search('下饭菜|糍粑|软糕|脆哨|面包|饼干|腌料|香肠|豆腐乳|糖包|蛋糕',title))):
        return BLOCK,'配料、用途与成品不同',False
    if form_conflict(item,wanted):
        observed = item.get('_beforeBinding',item).get('product_form') or actual
        return BLOCK,f'形态冲突 · {observed} / {wanted}',False
    if term=='陈皮瓜子' and word=='瓜子':
        return HIGH,'瓜子 · 需核对陈皮口味与包装',False
    if word != term and ('夹心' in (actual,wanted) and actual != wanted):
        return BLOCK,'夹心与单品不符',False
    if (term in GARLIC and word in ('辣椒酱','蒜蓉酱')) and word != term:
        return HIGH,word+' · 请核对蒜蓉及辣椒配方',False
    if word == '核桃' and term == '纸皮核桃' and actual == '未明确':
        return HIGH,'核桃 · 需确认带壳与产地',False
    if (WALNUT.fullmatch(term) and WALNUT.fullmatch(word) and '核桃仁' in (word,term)
            and word.endswith('仁') and term.endswith('仁') and word != term):
        return HIGH,'核桃仁 · 需核对口味及去皮工艺',False
    if (term and word != term and word in title and len(word)>len(term) and term in word
            and not identity.FORMS.match(title.split(word,1)[1])
            and title.index(word) <= 10 and not re.search('粉|配料|调料|蘸料',title[:title.index(word)])):
        return HIGH,word+' · 核对具体规格',False
    if word != term and not (WALNUT.fullmatch(word) and WALNUT.fullmatch(term)
                            and actual == wanted == '带壳'):
        if term and (word in term or term in word or family(word) == family(term)):
            return BLOCK,f'品种不符 · {word} / {term}',False
        if word not in title or term or title.index(word)>8 or identity.OTHER.match(title.split(word,1)[1]):
            return (BLOCK,'主商品不同',False) if term else (WAIT,'目标主商品待核',False)
        if identity.FORMS.match(title.split(word,1)[1]):
            return BLOCK,'加工形态不符',False
        return HIGH,word+' · 请核对主商品',False
    if any((a in word and b in title) or (b in word and a in title) for a,b in identity.VARIANTS):
        return BLOCK,'规格相反',False
    if (word in title and (title.index(word)>10 or
            re.search(r'配料|调料|拌饭|粉|蘸料|搭配|饼干|馅料|腌料|粉丝|专用',title[:title.index(word)]))):
        return WAIT,'仅见用途或配料线索',False
    if wanted=='调味料' and actual=='未明确' and not re.search('调料|酱|粉|盐|醋|油|料汁',word):
        return BLOCK,'食材与调味料不符',False
    strong = (actual == wanted and actual != '未明确' and
              item.get('canonical_source') in STRONG and (word == term or actual == '带壳'))
    return HIGH,word+' · '+(actual if actual!='未明确' else '规格待核'),strong


def specific_variant(word, term):
    return labels.specific_name(word) == term or (term == '吐司' and '土司' in word)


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
                                               or (term and family(term)==root))]
        return self.related[word]

    def classify(self, item, row, selected=''):
        word = known(item)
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
            frames = images.frames(item,self.indexed)
        found = {}
        for code in codes:
            target = self.targets[code]
            tier,reason,strong = compare(item,word,target)
            score = support = None
            if code in self.photos and frames is not None:
                values = np.sort(frames @ self.photos[code])
                if len(values) >= 2 and np.isfinite(values[-2:]).all():
                    score,support = (round(float(x),5) for x in values[-1:-3:-1])
            if row.get('conflict') or (ids and code not in ids) or (linked and linked!=code):
                tier,reason = BLOCK,'已登记其他商品或编号冲突'
            elif target[1] in NEEDED and tier == BLOCK:
                strong = False
            elif target[1] in NEEDED and (score is None or support is None or score < .50 or support < .45):
                tier, reason, strong = WAIT, '主图与原片多帧证据不足，请核对包装与外形', False
            elif linked == code and row['state']=='人工绑定' and last.get('actorType')!='AI' and not form_conflict(item,target[2]):
                tier,reason = HIGH,'沿用人工绑定'
            elif tier!=BLOCK and audit.get('candidate')==code and audit.get('verdict')=='候选不符':
                tier,reason = BLOCK,'历史复核不符 · '+last['note']
            elif tier!=BLOCK and (row['state'] in ('需重审','原件异常','已解除') or
                                  (row['state']=='暂缓' and not (last.get('actorType')=='AI'
                                   and audit.get('candidate')==code and audit.get('verdict')=='待补证'))):
                tier,reason = WAIT,'历史记录待复核'
            elif tier==HIGH and not linked and (row.get('group') or not row['usage']
                    or item.get('indexState')!='ready' or item.get('previewOnly')
                    or re.search('不补镜|禁用|禁止使用|不可用',item.get('tags',''))):
                tier,reason = WAIT,'已有同款组或原片暂不可用'
            elif tier==HIGH and row['state']=='暂缓':
                reason = '待补证 · '+last['note']
            if target[1] in NEEDED and tier == HIGH and not linked:
                strong = False
                reason = target[1] + ' · 仅品类相符，请逐条核对包装和规格'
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
