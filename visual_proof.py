"""Bind buyer-facing observations to candidate frames. Model scores only rank visual cues."""
import re
import take_quality

VIEWS = {
    '颗粒外观': ('密密麻麻的一颗颗芝麻谷物近景', '勺子或碗里装满芝麻颗粒'),
    '切面状态': ('切开的果肉横截面特写', '双手撕开食物展示果肉内部特写'),
    '果仁形态': ('手指拿着一颗核桃仁特写', '碗里一堆剥壳的核桃仁'),
    '冲泡变化': ('勺子舀起浓稠的粥汤', '碗里黄色的米粥和水混在一起'),
    '裹料展示': ('表面裹着椰蓉的方块糕点特写', '盘中摆着许多白色方块糕点'),
}
DISTRACTORS = ('有人面对镜头说话或吃东西', '田间收获和晾晒农产品', '食物的包装广告图片',
               '锅中搅拌牛奶液体', '手指捏着柿子上面的果蒂', '镜头前展示完整的水果')

GRAINS = re.compile(r'^(?:黑|白|熟|生|熟黑|熟白)?(?:芝麻|小米|藜麦|大米|绿豆|红豆|黑豆|黄豆|燕麦粒)$')
DRY = ('干燥的一粒粒金黄色小米', '袋子里倒出一堆干粮谷物', '桌上的干米粒特写')


def topic_for(profile):
    name = profile.get('focus', '')
    feature = profile.get('feature', '')
    if feature == '颗粒外观' and GRAINS.fullmatch(name):
        return feature
    if feature == '切面状态' and re.search('饼$|果$|柿子$|水果$|糕$|面包$', name):
        return feature
    if feature == '冲泡变化' and re.search('粥$|糊$|羹$', name):
        return feature
    if feature == '果仁形态' and '核桃' in name:
        return feature
    if feature == '裹料展示' and name == '椰蓉':
        return feature
    return ''


def prompts(topic, name):
    if topic == '冲泡变化' and name != '小米粥':
        return ('勺子舀起浓稠的粥汤', '碗里冲泡好的' + name)
    if topic == '颗粒外观':
        return tuple(q.replace('芝麻', name) for q in VIEWS[topic])
    if topic == '切面状态' and not re.search('柿|果', name):
        return ('切开的' + name + '横截面特写', '掰开' + name + '露出内部的特写')
    return VIEWS[topic]


def classify(row, topic, scores):
    """Contrast close views with likely distractions, without claiming a product identity."""
    detail = float(max(scores[:2]))
    other = float(max(scores[2:]))
    margin = round(detail - other, 2)
    # This is a relative model score, never a confidence percentage.
    # A wet bowl can resemble other liquids. Test the dry/prepared distinction
    # separately from the general scene margin rather than conflating the two.
    supported = margin >= 2 and not row.get('promo') and not row.get('overlay')
    dry_margin = None
    if topic == '冲泡变化':
        if len(scores) != 2 + len(DISTRACTORS) + len(DRY):
            supported = False
        else:
            dry_margin = round(detail - float(max(scores[-len(DRY):])), 2)
            supported = supported and dry_margin >= 5
    return dict(topic=topic, margin=margin, dryMargin=dry_margin, supported=supported,
                cue=int(scores[1] > scores[0]), rival=(DISTRACTORS + DRY)[int(scores[2:].argmax())])


def supports(row, topic):
    match = row.get('visualProof', {})
    return bool(topic and match.get('topic') == topic and match.get('supported')
                and topic_for(row.get('proof', {})) == topic and not row.get('overlay')
                and not row.get('promo'))


def confirm_porridge(pool, files):
    """Recheck two neighbouring frames on ambiguous wet close-ups. Both must pass."""
    from types import SimpleNamespace
    import engine
    import matching
    from PIL import Image
    rows = [r for r in pool if r.get('proof', {}).get('focus') == '小米粥'
            and r.get('visualProof', {}).get('topic') == '冲泡变化'
            and -1 <= r['visualProof']['margin'] < 2 and (r['visualProof']['dryMargin'] or 0) >= 5
            and not r.get('overlay') and not r.get('promo') and not r.get('allowed')
            and not r.get('verified') and r['length'] >= 1.2][:6]
    if not rows:
        return
    frames = []
    for row in rows:
        path = files[row['source']]
        for fraction in (.3, .7):
            at = row['start'] + (row['end'] - row['start']) * fraction
            buf = engine.ff('-ss', str(at), *engine.source(path), '-map', '0:v:0', '-frames:v', '1',
                            '-vf', 'scale=720:900:flags=bicubic,format=rgb24', '-f', 'rawvideo', 'pipe:1')
            if len(buf) != 720 * 900 * 3:
                return
            im = Image.frombytes('RGB', (720, 900), buf)
            crop = row['crop']
            im = im.crop((0, int(crop['top'] * 900), 720, int(crop['bottom'] * 900)))
            frames.append(SimpleNamespace(pixels=engine.np.asarray(im.resize((224, 224), Image.Resampling.BICUBIC))))
    scores = matching.similarities(list(VIEWS['冲泡变化'] + DISTRACTORS + DRY), frames)
    for i, row in enumerate(rows):
        checks = [classify(row, '冲泡变化', scores[:, 2 * i + n]) for n in (0, 1)]
        row['neighbourChecks'] = checks
        if all(check['supported'] for check in checks):
            row['centreCheck'] = row['visualProof']
            row['visualProof'] = dict(min(checks, key=lambda r: r['margin']), confirmedAt=[.3, .7])


def adjust(row):
    proof = row.get('visualProof')
    if not proof:
        return 0
    if supports(row, proof['topic']):
        return 4 + min(4, proof['margin'] / 2)
    return -6 if proof['margin'] < -1 else 0


def persimmon_detail(row):
    values = row.get('takeQuality',{}).get('orange',[])
    return (row.get('proof',{}).get('focus')=='柿饼' and supports(row,'切面状态')
            and len(values)==3 and min(values)>=.15)


def sequence(rows, topic, variant):
    import reel_guard
    guarded=reel_guard.sequence(rows,topic)
    if guarded:
        return guarded
    """Reserve early and closing details before placing context shots."""
    details = [r for r in rows if supports(r, topic)]
    if not details:
        return rows
    def priority(row):
        # A high semantic score can still belong to an out-of-focus or heavily cropped take.
        return (min(6, row['visualProof']['margin']) + min(28, row.get('texture', 0)) * .20
                + min(row['length'], 2) - 2 * row.get('cropCost', 0) + take_quality.bonus(row))
    details.sort(key=priority, reverse=True)
    if variant % 2 and len(details) > 2:
        details[0], details[1] = details[1], details[0]
    context = [r for r in rows if not supports(r, topic)]
    if topic=='果仁形态' and len(details)>=3 and any(r.get('takeQuality') for r in details):
        # A hand-held close-up is better evidence for thickness than a tray of nuts.
        details.sort(key=lambda r: ('手指' not in r.get('description',''),
                                    r.get('coverZoom',99)>1.55,
                                    r.get('takeQuality',{}).get('low',0)<6))
        if len(rows)>=8 and len(details)>=4 and not variant%2:
            # The short and long details should be separated by a context shot.
            # Match the thickness and edge lines to close views, not the serving bowl.
            inserts=sorted(context+details[4:],key=lambda r:(r['source'],r['anchor']))
            return [details[0],inserts[0],details[1],inserts[1],details[2],
                    *inserts[2:-1],details[3],inserts[-1]]
    fruit = [r for r in details if persimmon_detail(r)]
    if len(fruit)>=3 and len(rows)>=4:
        # Keep the two sustained, longer takes for the opening and the final answer.
        fruit.sort(key=lambda r:(r['length']>=2,priority(r)),reverse=True)
        other=[r for r in rows if r not in fruit[:3]]
        return [fruit[0],other[0],fruit[2],*other[1:],fruit[1]]
    placed = {0: details.pop(0)}
    closing = len(rows) - (2 if len(rows) >= 8 and topic != '冲泡变化' else 1)
    positions = (2, closing, (len(rows) - 1) // 2)
    if topic == '冲泡变化' and len(details) == 1 and len(rows) > 4:
        # Keep a supported result at the end. Do not finish on uncooked grain.
        positions = (closing, 2)
    for pos in positions:
        if details and pos < len(rows) and pos not in placed:
            # A final spoken observation needs enough sustained footage to finish naturally.
            if pos == len(rows)-1 and any(r.get('takeQuality') for r in details):
                details.sort(key=lambda r: (r['length'] >= 1.9, priority(r)), reverse=True)
            placed[pos] = details.pop(0)
    tail = iter(sorted(context + details, key=lambda r: (r['source'], r['anchor'])))
    if topic == '冲泡变化' and len(rows) >= 4:
        pour = next((r for r in context if r.get('pouring')), None)
        if pour and 1 not in placed:
            placed[1] = pour
            context.remove(pour)
            tail = iter(sorted(context + details, key=lambda r: (r['source'], r['anchor'])))
    return [placed[i] if i in placed else next(tail) for i in range(len(rows))]


def captions(rows, topic, name, goal=''):
    out = [''] * len(rows)
    indices = [i for i, r in enumerate(rows) if supports(r, topic)]
    if not indices or indices[0] != 0 or len(indices) < 2:
        out[0] = name + '实拍'
        return out
    if len(rows)==4 and rows[-1].get('supplement') and rows[-1].get('guarded'):
        if topic=='裹料展示' and rows[2].get('coatingAt') and 3 in indices:
            return ['椰蓉怎么装饰甜品？','','','裹在小方上']
        if topic=='切面状态' and all(persimmon_detail(rows[i]) for i in (0,2,3)):
            return ['柿饼里面什么颜色？','','看切面','里面偏橙红色']
        if topic=='冲泡变化' and rows[2].get('previousContext',rows[2].get('bowlContext'))==rows[1]['anchor'] and 3 in indices:
            return ['小米粥有多稠？','','','看粥怎么流动']
    lines = {
        '颗粒外观': (f'{name}碎粒多吗？', '对比一下颗粒大小', '找找碎粒', '再看表面的光泽'),
        '切面状态': (f'{name}掰开啥样？', '对比内外的颜色', '细看果肉纹理', '再看果肉有多厚'),
        '果仁形态': (f'{name}仁有多厚？' if name=='核桃' else f'{name}有多厚？',
                  '近看果仁的厚度', '沿着边缘找缺口', '再对比果仁大小'),
        '冲泡变化': (f'{name}冲完有多稠？', '米粒和米汤一起看', '看米汤流动', '你喜欢这种稠度吗？'),
        '裹料展示': ('小方外面裹了啥？', '这层是椰蓉', '细看颗粒', '看看边角裹得匀吗？'),
    }[topic]
    if topic == '切面状态' and not re.search('柿|果', name):
        lines = (lines[0], '外层和里面，对比着看', '再看里面的纹理', '近看边缘的厚度')
    if (topic=='切面状态' and name=='柿饼' and len(rows)>=4 and rows[-1]['length']>=2
            and all(persimmon_detail(rows[i]) for i in (0,2,-1))):
        out[0],out[2],out[-1]='柿饼里面什么颜色？','掰开看','里面偏橙红色'
        if len(rows)>=5:
            out[2]='对比内外的颜色'
        return out
    if (topic=='冲泡变化' and name=='小米粥' and len(rows)==3 and indices==[0,2]
            and rows[2].get('previousContext')==rows[1]['anchor'] and rows[2]['length']>=2):
        return ['小米粥有多稠？','','看勺里的米粒']
    if topic == '冲泡变化' and name != '小米粥':
        lines = (lines[0], '看冲好后的质地', '再看浓稠程度', '你偏爱稀一点还是稠一点？')
    if topic == '颗粒外观' and '芝麻' not in name:
        lines = (*lines[:3], '再看颗粒的颜色')
    facts=[rows[i]['proof'].get('detailEvidence',{}) for i in indices]
    if topic=='裹料展示' and all(f.get('role')=='配料应用' for f in facts):
        lines=('椰蓉怎么装饰甜品？','裹在小方表面',*lines[2:])
    positions = [0]
    for i in indices[1:]:
        if i - positions[-1] >= 2:
            positions.append(i)
    if len(positions) == 1 and rows[0]['length'] >= 2:
        positions.append(indices[1])
    if len(positions) < 2:
        out[0] = name + '实拍'
        return out
    if len(positions) > 4:
        positions = [positions[0], positions[1], positions[len(positions)//2], positions[-1]]
    if topic=='果仁形态' and len(rows)>=8:
        details=[0,2,4,len(rows)-2]
        if all(i in indices and rows[i].get('takeQuality') for i in details):
            positions=details
    if len(rows)==4 and positions==[0,2] and 3 in indices and topic in ('颗粒外观','冲泡变化'):
        # Keep the last observation short and reserve a pause after the voice.
        if rows[2]['length']>=1.5 and rows[3]['length']>=1.6 and rows[3].get('takeQuality'):
            positions.append(3)
            if topic=='颗粒外观':
                lines=(lines[0], '对比颗粒大小', '再找碎粒')
            elif name=='小米粥':
                lines=(lines[0], '看清米粒', '再看米汤')
                if any(r.get('pouring') for r in rows) and all(
                        f.get('topic')=='冲泡变化' and len(f.get('via',()))==2 for f in facts):
                    lines=('小米粥冲出来有多稠？','先看米粒','再看米汤')
    if (topic=='裹料展示' and positions==[0,2] and len(rows)==4 and rows[-1].get('guarded')
            and 3 in indices and rows[2]['length']<1.5 and rows[-1]['length']>=2):
        positions=[0,3]
    if len(positions)==2 and topic=='颗粒外观':
        lines=(lines[0], '看颗粒边缘有没有破损')
        if len(rows)==3 and indices==[0,1,2] and all(r.get('takeQuality') and r['length']>=2 for r in rows):
            positions=[0,1,2]
            black=all(r.get('proof',{}).get('detailEvidence',{}).get('colour')=='黑芝麻' for r in rows)
            product='黑芝麻' if name=='芝麻' and black else name
            lines=(f'{product}碎粒多吗？','对比颗粒大小','再看有没有碎粒')
    if positions[-1]==len(rows)-1 and rows[-1].get('takeQuality') and rows[-1]['length']<1.45 and len(positions)>2:
        positions.pop()
    import product_story
    lines=product_story.copy_for(rows,topic,name,positions,lines,goal)
    for index, line in zip(positions, lines):
        out[index] = line
    return out
