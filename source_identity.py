"""Local product evidence for the picker, independent of visual similarity or publication rights."""
import re
import unicodedata
from pathlib import Path

import clip_evidence
import subtitle_product as titles


EXTRA = set("""山楂球 山楂干 山楂卷 山楂条 山楂糕 山楂片 山楂饼 牛轧糖 奶糖 花生糖 雪花酥 酸枣面 酸枣粉
桂圆抱莲子 老坛酸菜调料 蒜蓉辣椒酱 蒜蓉酱 核桃仁 红枣 地皮菜 刺梨干 荔枝罐头 红枣干 蔓越莓干 肉松饼 蛋黄酥 沙琪玛 蛋黄饼 牛肉粒 生椰拿铁
荔枝干 桂圆干 草莓干 苹果汁 苹果干 芒果干 牛奶粉 麦芽糖 老婆饼 糖醋汁 奶枣 果丹皮 芒果干 榴莲干 香蕉片 香蕉干 葡萄干 红薯干 红薯粉 酸枣糕 山楂汁 代餐粉""".split())
NOISE = {'果干','零食','食品','其他','水果','待确认','糕点','茶饮','饮料','干果','冲饮','果脯','坚果','糖果',
         '点心','小吃','蔬菜','调味料','食材','早餐','特产','原料','烘焙','面食','礼盒','调料','冲调'}
# Keep compounds before their components, e.g. 花生牛轧糖 should not match ordinary peanuts.
FORMS = re.compile('球|卷|糕|酥|膏|汁|酱|茶|饮料|罐头|脆片|粉|干|饼|棒|糖|条|片|油|馅|冻干|调味料')
RELATED = re.compile(r'配料|搭配|用于|制作|做成|做法|做出|放入|适合做|用来做|不是|不含|比如|代替|加点|添加|专用|做个|做了|准备|做[的这]?款?$')
OTHER = re.compile(r'专用|模具|工具|包装袋|配料|口味|味的|夹心饼干|机|原料|调味料|酱料|教程|做法')
WEAK = {'双模型推测','抽帧存疑','证据不足','仅单模型推测','文件名线索'}
VARIANTS = (('空心','实心'),('无核','带核'),('去核','有核'),('无糖','含糖'),('原味','麻辣'))


def normalize(value):
    value = unicodedata.normalize('NFKC', value or '').lower()
    return re.sub(r'\s+', '', value).replace('牛扎糖','牛轧糖').replace('牛軋糖','牛轧糖').replace('沙其玛','沙琪玛')


SHELL = re.compile(r'(?:纸皮|薄皮|薄壳|带壳)核桃')
OTHER_WALNUT = re.compile(r'蜂蜜核桃|椒盐核桃|琥珀核桃|去[壳皮]|脱[壳衣]|不带壳|鲜核桃|青皮核桃|夹核桃|核桃(?:果?仁|粉|酥|油|乳|奶|糕)')
GARLIC = re.compile(r'蒜[蓉茸泥](?:辣椒|剁椒)?酱')
# Only promote an explicit product introduction confirmed by both channels.
INTRO = re.compile(r'(?:这款|这袋|这瓶|这个|试试|推荐|安利)(?:正宗的?|咱家的?)?'
                   r'((?:老坛|四川|川味)?酸菜(?:调料包?|调味料)|蒜[蓉茸泥](?:辣椒|剁椒)?酱|'
                   r'(?:蜂蜜|椒盐|原味|琥珀)?核桃仁|酸枣面|蔓越莓干)')


def joint_intro(speech, screen):
    """Return the advertised product, without deciding which source wins."""
    lead = speech[:100]
    if not lead or not screen or re.search(r'不是这款|并非|不含|替代|对比|用来做', lead):
        return
    intro = INTRO.search(lead)
    label = ''
    if intro and intro[1] in screen:
        label = intro[1]
    elif re.search(r'桂圆[抱包爆夹裹]莲子', lead) and '桂圆' in screen and '莲子' in screen:
        label = '桂圆抱莲子'
    elif '酸枣面' in lead and '酸枣面' in screen and '酸枣面' in speech[:40]:
        label = '酸枣面'
    return label


def reconcile(row, info):
    # Legacy callers only request a joint OCR / speech confirmation.
    import library
    if (row.get('productOverride') or library.product_group(row)
            or row.get('categorySource') in {'人工修正','用户纠正','人工绑定','已有标签','Astra 多帧核验'}):
        return
    speech = ''.join(normalize(line.get('text')) for line in info.get('speech', []))
    screen = ''.join(normalize(line.get('text')) for frame in info.get('screens', []) for line in frame.get('lines', []))
    label = joint_intro(speech, screen)
    if not label or label == row.get('category'):
        return
    aliases = [label]
    if '酸菜' in label:
        aliases.append('酸菜')
        if '面条' in speech and '面条' in screen:
            row['sceneProducts'] = list(dict.fromkeys([*row.get('sceneProducts', []), '面条']))
    if label.endswith('核桃仁') and label != '核桃仁':
        aliases.append('核桃仁')
    row['previousCategory'] = row.get('category')
    row.pop('subtitleProduct', None)
    library.apply_product(row, ' '.join(aliases), '口播字幕交叉核对')


def product_term(title, labels=()):
    text = normalize(title)
    if GARLIC.search(text):
        return '蒜蓉辣椒酱' if '辣椒酱' in text or '剁椒酱' in text else '蒜蓉酱'
    if SHELL.search(text) and not OTHER_WALNUT.search(text):
        return '纸皮核桃'
    known = set(titles.VOCAB) | set(titles.NAMES) | titles.FORMS | EXTRA
    known.update(label for label in labels if len(label) >= 2)
    hits = []
    for label in known - NOISE:
        word = normalize(label)
        start = text.find(word)
        if start < 0 or len(word) < 2:
            continue
        # A token embedded in a longer registered form cannot vote for its ingredient.
        suffix = FORMS.match(text, start + len(word))
        if suffix and word not in EXTRA and not FORMS.search(word[-1]):
            word += suffix.group()
        if OTHER.match(text[start+len(word):]):
            continue
        hits.append((word,start))
    if not hits:
        return ''
    return min(hits, key=lambda pair: (-len(pair[0]), pair[1], pair[0]))[0]


def mentioned(text, target):
    for hit in re.finditer(re.escape(target), text):
        before, after = text[max(0,hit.start()-10):hit.start()], text[hit.end():]
        if RELATED.search(before) or OTHER.match(after) or FORMS.match(after):
            continue
        if any(target != word and target in word and word in text[max(0,hit.start()-6):hit.end()+6]
               for word in EXTRA):
            continue
        return True
    return False


def match(item, labels, title, term, info):
    name = normalize(Path(item['name']).stem)
    voice = [normalize(line.get('text')) for line in info.get('speech', [])]
    screens = [normalize(row.get('text')) for frame in info.get('screens', []) for row in frame.get('lines', [])]
    text = '|'.join([name, *voice, *screens])
    if any((a in title and b in text) or (b in title and a in text) for a,b in VARIANTS):
        return None
    category = normalize(item.get('category'))
    if term == '纸皮核桃':
        if OTHER_WALNUT.search(category + '|' + text):
            return None
        if category not in NOISE | {'核桃', '纸皮核桃', '薄皮核桃', '薄壳核桃', '带壳核桃', '生核桃'}:
            return None
        if SHELL.search(text) or SHELL.search(category):
            return dict(reason='带壳核桃，产地和规格待核', rank=3,
                        trial=bool(SHELL.search(''.join(voice)[:80]) and SHELL.search(''.join(screens))))
        if category in {'核桃', '生核桃'}:
            return dict(reason='核桃 · 是否带壳待核', rank=1, trial=False)
        return None
    if term in {'蒜蓉酱','蒜蓉辣椒酱'}:
        if re.search('青辣椒酱|韭菜花|牛肉酱|不含蒜|无蒜|蒜味花生', category + '|' + text):
            return None
        if category not in NOISE | {'辣椒酱','蒜蓉酱','蒜蓉辣椒酱','蒜泥酱','蒜泥辣椒酱','剁椒酱','辣酱'}:
            return None
        if GARLIC.search(text) or GARLIC.search(category):
            chilli = bool(re.search('辣椒|剁椒', category + '|' + text))
            return dict(reason='蒜蓉酱 · 口味和规格待核', rank=3, trial=bool(
                chilli == ('辣椒' in term) and GARLIC.search(''.join(voice)[:80])
                and GARLIC.search(''.join(screens)) and not titles.recipe_context(info, ' '.join(voice))))
        if category in {'辣椒酱','剁椒酱','辣酱'} and term == '蒜蓉辣椒酱':
            return dict(reason=category+' · 蒜蓉成分待核，仅供预览', rank=1, trial=False)
        return None
    if term=='红枣' and re.search('桂圆|莲子|酸枣面|阿胶枣|蜜枣|蔓越莓干', text):
        return None
    if term=='酸菜' and '酸菜' in category and '调' in category:
        return dict(reason=category+' · 请核对规格', rank=2, trial=False)
    tagged = term == category or (category in NOISE and term in {normalize(label) for label in labels})
    # Spoken ingredient lists often repeat in OCR. Count the product introduction
    # before counting repeated words in the ingredients, filling or recipe.
    lead = next((line for line in voice if len(line) > 4), '')[:85]
    if not lead:
        lead = ''.join(screens[:3])[:55]
    intro = re.split(r'配料|包裹着|外面是|里面是|内馅|原料|添加了|制作方法|做法', lead)[0]
    if term in intro and not tagged and term not in name:
        earlier = intro[:intro.index(term)]
        if any(other in earlier for other in EXTRA if other != term and other not in term):
            return None
    if any(other.startswith(term) and other != term and other in intro for other in EXTRA):
        return None
    named = mentioned(name, term)
    spoken = any(mentioned(line, term) for line in voice)
    written = any(mentioned(line, term) for line in screens)
    confident = item.get('categorySource') not in WEAK
    if not (spoken or written or named or (tagged and confident)):
        return None
    family = bool(category and len(category) > 1 and term.startswith(category) and term != category)
    if category and category not in NOISE and not tagged:
        if category in intro and category not in term and term not in category and not named:
            return None
        if family and spoken and term in intro:
            pass
        elif confident or not (named or (spoken and written)):
            return None
    # Reject references to a product as a recipe, ingredient, or comparison.
    if not (named or tagged) and (not (spoken and (written or family)) or term not in intro
                                  or titles.recipe_context(info, ' '.join(voice))):
        return None
    if tagged and not (named or spoken or written) and (term in text or not confident or
            (intro and any(other in intro for other in EXTRA if other != term and other not in term))):
        return None
    reasons = [key for key, hit in [('文件名',named),('口播',spoken),('字幕',written),('品名标签',tagged)] if hit]
    return dict(reason='、'.join(reasons)+'含「'+term+'」', rank=len(reasons),
                trial=tagged and (spoken or written or named) and not titles.recipe_context(info, ' '.join(voice)))


def annotate(rows, media, title):
    term = product_term(title, {s for row in rows for s in row['labels']})
    title = normalize(title)
    for row in rows:
        row['sourceFit'] = None
        if (not term or not row['video'] or not row['usage'] or row['bound'] or row['conflict']
                or row['last'] or row['group'] or row['process']['indexState'] != 'ready'):
            continue
        item = media[row['id']]
        evidence = clip_evidence.cached(row['id']) or {}
        row['sourceFit'] = match(item, row['labels'], title, term, evidence)
    return term


def source_summary(rows, term):
    family = {'纸皮核桃':'核桃','蒜蓉辣椒酱':'辣椒酱'}.get(term, term)
    related = [r for r in rows if family and r['video'] and any(family in x for x in [r['category'],*r['labels']])]
    if not related:
        return ''
    held = sum(r['state']=='暂缓' for r in related)
    parts = [f'{family}相关标签 {len(related)} 条']
    if held:
        parts.append(f'{held} 条已暂缓')
    if term == '纸皮核桃':
        parts.append('已排除核桃仁、鲜核桃和配料镜头')
    return '，'.join(parts)+'。'
