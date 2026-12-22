"""Local three-frame observations. A subject match never changes shop or licence data."""
from functools import lru_cache
from collections import Counter
import engine
from engine import cv2, np
import multiframe



def copy_for(subject, storyboard):
    """Describe only details selected for this actual version."""
    details = list(dict.fromkeys(s['description'] for s in storyboard
                                 if s.get('description') in {d[1] for d in DETAILS.values()}))
    if len(details)<2 or subject not in SUBJECTS:
        return None
    if subject == '酸枣面' and {'块状外观','表面碎粉','块体纹理','注水过程','杯中颜色'} <= set(details):
        return dict(title='一块酸枣面，加水后是什么颜色？',
                    description='先看看酸枣面表面的细粉和掰开后的纹理，再往碗里加水，看看汤色的变化。')
    title = f'{subject}实拍，从{details[0]}看到{details[-1]}'
    description = '先看' + subject + '的' + details[0]
    if len(details)>2:
        description += '，再看' + '、'.join(details[1:-1])
    description += '，最后看' + details[-1] + '。'
    return dict(title=title,description=description)

# Observable appearances only. Keep misleading alternatives in the same competition.
VIEWS = {
    '块状':'a rectangular brick of compressed brown powder held in hands',
    '细粉':'crumbly brown blocks with loose powder and crumbs on a board',
    '切块':'a metal knife slicing a rectangular block of brown food',
    '断面':'two hands tearing a block of crumbly brown food into pieces',
    '取粉':'a spoon holding brown crumbs over a jar',
    '加水':'a stream of water being poured into a cup with brown powder',
    '汤色':'a clear glass bowl of reddish brown tea close up',
    '果片':'a sliced dried apple ring with wrinkles held in fingers',
    '撕果片':'hands pulling apart a soft dried apple slice',
    '果干堆':'a pile of orange dried sliced apples',
    '糖霜':'a ball of candied salted egg yolk covered in white sugar crystals',
    '蛋黄芯':'a golden orange salted egg yolk with a white coating cut in half',
    '裹糖':'many round egg yolk balls being coated with sugar in a large metal pan',
    '调味粉':'a bowl of ground sesame powder seasoning with little seeds',
    '蘸料':'dipping food in a bowl of finely ground dry seasoning',
    '撒料':'a boiled egg or vegetables covered in powdered seasoning',
    '调料瓶':'a plastic seasoning shaker bottle with a printed label',
    '包装':'a packaged food box with a printed label',
    '人物':'a person talking to the camera or eating',
    '风景':'an outdoor scene or scenery',
    '广告':'an advertising poster with many text labels',
    '无关':'a frying pan with vegetables or meat',
    '果实':'fresh whole apples or other fresh fruit',
    '空镜':'an empty kitchen counter or empty utensils',
}
SUBJECTS = {
    '酸枣面': ('块状','细粉','切块','断面','取粉','加水','汤色'),
    '苹果干': ('果片','撕果片','果干堆'),
    '反沙咸蛋黄': ('糖霜','蛋黄芯','裹糖'),
    '芝麻盐': ('调味粉','蘸料','撒料','调料瓶'),
}


@lru_cache(maxsize=1)
def vocabulary():
    return multiframe.text_features(list(VIEWS.values()))


def triplets(rows, files):
    """Read three instants inside each cut. Do not use letterboxing or burnt-in subtitles as cues."""
    frames = []
    for slot, path in enumerate(files):
        jobs = []
        for i, row in enumerate(rows):
            if row['source'] != slot:
                continue
            a, t, b = row['start'], row['anchor'], row['end']
            gap = min(.48, .68 * min(t-a, b-t))
            if gap < .13:
                continue
            for at in (t-gap, t, t+gap):
                jobs.append((at, i))
        if not jobs:
            continue
        cap = cv2.VideoCapture(str(path))
        try:
            rate = cap.get(cv2.CAP_PROP_FPS)
            if not cap.isOpened() or not rate:
                raise ValueError('画面无法读取')
            current = -1
            for at, i in sorted(jobs):
                target = round(at * rate)
                if target-current > rate:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, target)
                    current = target - 1
                while current < target:
                    if not cap.grab():
                        raise ValueError('抽帧中断，不能确认实拍')
                    current += 1
                ok, image = cap.retrieve()
                if not ok:
                    raise ValueError('无法核对镜头动作')
                crop = rows[i]['crop']
                h,w = image.shape[:2]
                image = image[int(h*crop['top']):int(h*crop['bottom']),
                              int(w*crop['left']):int(w*crop['right'])]
                rgb = cv2.cvtColor(cv2.resize(image,(224,224)),cv2.COLOR_BGR2RGB)
                frames.append((i,round(at,3),rgb))
        finally:
            cap.release()
    frames.sort(key=lambda x:(x[0],x[1]))
    return frames


def lower_caption(crop, lines):
    edges = [line['top'] for line in lines if len(line['text'].strip()) >= 3
             and .65 <= line['top'] <= .94 and line['bottom']-line['top'] <= .14]
    if not edges:
        return crop
    return dict(crop, bottom=min(crop['bottom'],round(min(edges)-.016,4)))


def recover_captions(rows, files, target):
    """Read the whole frame when a subtitle may sit above the strip detector."""
    import clip_evidence
    sizes = {}
    for row in rows:
        if not row.get('crop') or row['crop']['bottom'] < .99:
            continue
        info = clip_evidence.cached(row['assetId'])
        if not info or not any(lower_caption(row['crop'], f['lines']) != row['crop']
                               for f in info.get('screens',[])):
            continue
        slot = row['source']
        lines = clip_evidence.read_frame(files[slot],row['anchor'])
        crop = lower_caption(row['crop'],lines)
        if crop == row['crop']:
            continue
        if slot not in sizes:
            sizes[slot] = engine.video_info(files[slot])[:2]
        w,h = sizes[slot]
        zoom = max(target[0]/(w*(crop['right']-crop['left'])),target[1]/(h*(crop['bottom']-crop['top'])))
        row.update(crop=crop, coverZoom=round(zoom,2), recoveredCaption=True)


def measure(rows, files, target=(720,960)):
    recover_captions(rows,files,target)
    samples = triplets(rows,files)
    if not samples:
        return
    labels = list(VIEWS)
    text = vocabulary()
    for start in range(0,len(samples),36):
        part = samples[start:start+36]
        vectors = multiframe.encode([x[2] for x in part])
        scores = vectors @ text.T * 100
        for j, block in enumerate(scores):
            three = part[3*j:3*j+3]
            grays = [cv2.cvtColor(x[2],cv2.COLOR_RGB2GRAY)[20:-20,20:-20] for x in three]
            delta = [round(float(cv2.absdiff(a,b).mean()),2) for a,b in zip(grays,grays[1:])]
            focus = [float(cv2.Laplacian(g,cv2.CV_32F).var()) for g in grays]
            order = np.argsort(-block.mean(axis=0))
            rows[three[0][0]]['observed'] = dict(
                times=[x[1] for x in three], delta=delta, focus=round(float(np.median(focus)),1),
                votes=[labels[x] for x in block.argmax(axis=1)],
                ranks={labels[k]:round(float(block[:,k].mean()),2) for k in order[:5]})


# Stage, visible detail and short caption. Never infer nutrition, origin, taste, or an offer.
DETAILS = {
    '块状': (0,'块状外观','酸枣面是这样一块'),
    '切块': (1,'分块近景','从中间切开看'),
    '细粉': (1,'表面碎粉','近看散落的细粉'),
    '断面': (1,'块体纹理','掰开看里面的纹理'),
    '取粉': (2,'勺中碎块','勺里的碎块'),
    '加水': (3,'注水过程','加水后是什么样？'),
    '汤色': (4,'杯中颜色','加水后的颜色'),
    '果干堆': (0,'果片外形','苹果干，先看外形'),
    '果片': (1,'果片边缘','近看果片的边缘'),
    '撕果片': (2,'果片纹理','再看果肉的纹理'),
    '裹糖': (0,'成批裹糖','反沙咸蛋黄，外层什么样？'),
    '糖霜': (1,'表层糖霜','外层裹着一粒粒糖霜'),
    '蛋黄芯': (2,'蛋黄切面','里面是金黄的蛋黄'),
    '调味粉': (0,'调料颗粒','芝麻盐的颗粒有多细？'),
    '蘸料': (1,'蘸料近景','试试拿来做蘸料'),
    '撒料': (2,'表面附着','也可以直接撒在食材上'),
}


def decide(row, subject):
    evidence = row.get('observed')
    p = row.get('proof', {})
    if (p.get('focus') != subject or not p.get('complete') or p.get('caution') or p.get('reason')
            or not (p.get('heard') or p.get('seen'))):
        return '品名证据不足或有冲突'
    if row.get('overlay') or row.get('promo') or row.get('titleRisk'):
        return '旧字幕或营销贴字'
    if not evidence or row['length'] < .85 or row.get('coverZoom',99) > 1.55:
        return '时长、尺寸或采样不足'
    if (min(evidence['delta']) < 2 or evidence['focus'] < 95 or
            row.get('takeQuality',{}).get('still') or row.get('takeQuality',{}).get('border')):
        return '静止、模糊或补边'
    best, second = list(evidence['ranks'])[:2]
    if best not in SUBJECTS[subject] or best not in DETAILS:
        return '非商品主体或只有包装'
    gap = evidence['ranks'][best] - evidence['ranks'][second]
    if evidence['votes'].count(best) < 2 or gap < .65:
        return '动作或形态缺少多帧支持'
    if any(x in ('人物','广告','风景') for x in evidence['votes']):
        return '转场混入无关画面'
    return ''


def candidates(rows, subject, past):
    import autocut
    valid = []
    for row in rows:
        reason = decide(row,subject)
        if reason:
            row['motionReject'] = reason
            continue
        e = row['observed']
        tag, second = list(e['ranks'])[:2]
        stage, feature, line = DETAILS[tag]
        if tag == '断面' and second == '细粉':
            tag = '细粉'
            stage, feature, line = DETAILS[tag]
        length = min(2.55, row['length']-.09)
        anchor = row['anchor']
        span = (anchor-length/2,anchor+length/2)
        prior = autocut.covered(*span, past.get(row['assetId'],[]))
        item = dict(stage=stage, detail=feature, kind=tag, caption=line,
                    margin=round(max(e['ranks'].values())-e['ranks'][second],2),
                    seconds=round(length,3), reuse=round(prior,3))
        row['visualDetail'] = item
        valid.append(row)
    counts = Counter(r['assetId'] for r in valid)
    return [r for r in valid if counts[r['assetId']] >= 2]


def sequence(pool, limit, *, excluded=()):
    """Keep source order, two independent originals, and introduction before result."""
    import autocut
    from math import floor
    chosen = []
    beam = [(0,[],0.,0.)]
    for _ in range(9):
        next_beam = []
        for score, rows, duration, reused in beam:
            kinds = Counter(r['visualDetail']['kind'] for r in rows)
            for row in pool:
                m = row['visualDetail']
                if rows and m['stage'] < rows[-1]['visualDetail']['stage']:
                    continue
                if kinds[m['kind']] >= 2 or (rows and rows[-1]['source'] == row['source']
                                             and rows[-1]['visualDetail']['kind'] == m['kind']):
                    continue
                if any(r['source'] == row['source'] and r['end'] > row['start']+.005 for r in rows):
                    continue
                if any(autocut.similar(row['fingerprint'],r['fingerprint']) for r in rows):
                    continue
                if not rows and (m['stage'] > 1 or m['seconds'] < .89):
                    continue
                seconds = duration + m['seconds']
                if seconds > limit + 2:
                    continue
                repeat = reused + m['seconds']*m['reuse']
                value = (score + min(4,m['margin'])*.28 + min(m['seconds'],2)
                         + (3 if not kinds[m['kind']] else -1.8)
                         - 4*m['reuse'] - (row['coverZoom']-1)*1.5)
                current = rows+[row]
                next_beam.append((value,current,seconds,repeat))
                length = min(limit,floor(seconds+.02))
                if length < 5 or repeat/seconds >= .34 or len(current)<3:
                    continue
                parts = Counter()
                for r in current:
                    parts[r['source']] += r['visualDetail']['seconds']
                if max(parts.values()) > .74*seconds:
                    continue
                stages = {r['visualDetail']['stage'] for r in current}
                if len(stages) < 2:
                    continue
                if m['kind'] in excluded:
                    continue
                chosen.append((value - .65*abs(limit-seconds) - 2*repeat,current,length))
        beam = sorted(next_beam,key=lambda x:x[0], reverse=True)[:96]
        if not beam:
            break
    if not chosen:
        return [], 0
    _, best, length = max(chosen,key=lambda x:x[0])
    return best,length


def observed_shots(subject, rows):
    from planner import Shot
    shots = []
    used = set()
    for i,r in enumerate(rows):
        d = r['visualDetail']
        text = d['caption'] if d['kind'] not in used else ''
        if d['kind'] == '断面' and d['margin'] < 3:
            text = '再看整块的纹理' if text else ''
        if text and d['seconds'] < 1.25:
            text = d['detail']
        if not i and subject not in text:
            text = subject+'，'+text.removeprefix('再')
        if i == 0 and d['seconds'] < 1.3:
            text = subject
        used.add(d['kind'])
        # An observation is distinct from a signed-off action or a shop confirmation.
        r['proof'] = dict(r['proof'], feature=d['detail'])
        shots.append(Shot(source=r['source'],anchor=r['anchor'],text=text,
                          purpose='实拍 · '+d['detail'],query=d['detail'],
                          pace=round(24*d['seconds']),framing=r['crop']))
    return shots


def build(subject, trace, edit, history, count=1):
    import flowtrace
    from collections import defaultdict
    prior = defaultdict(list)
    for _, sources, _ in history:
        for r in sources:
            if r.get('assetId') and 'inPoint' in r and 'outPoint' in r:
                prior[r['assetId']].append((r['inPoint'],r['outPoint']))
    pool = candidates(trace['inventory'],subject,prior)
    versions = []
    for _ in range(count):
        selected, seconds = sequence(pool, edit.seconds)
        if not selected:
            break
        if versions and seconds != edit.seconds:
            break
        shots = observed_shots(subject, selected)
        if sum(bool(s.text) for s in shots) < 2:
            break
        versions.append(dict(title=subject+' · '+'、'.join(dict.fromkeys(s.query for s in shots)),
                             shots=[s.model_dump() for s in shots]))
        if len(versions) == 1:
            edit.shots = shots
            edit.seconds = seconds
        pool = [r for r in pool if r not in selected]
    if not versions:
        raise ValueError('可验证的不同实拍动作不足，或历史取材过多，未凑数出片')
    edit.auto_check = True
    edit.batch_size = count
    trace.update(plan=flowtrace.storyboard(edit), mixes=versions, requestedMix=count,
                 model='本机多帧实物与动作识别',editorialPlan=True,
                 motionSubject=subject, measuredSeconds=edit.seconds,
                 polished=versions[0]['title'], notes=['按有效动作决定时长，不重复慢放补时。'])
    trace['strategy'].update(benefit=versions[0]['title'],evidence='原片品名线索与同一镜头前中后三帧交叉核对')
    return versions

