"""Offline batch planning from a supplied subject and observed actions, without SKU scripts."""
from collections import Counter, defaultdict
from functools import lru_cache

import autocut
import clip_evidence
import flowtrace
import multiframe
import product_motion as motion
from engine import np
from planner import Edit, Shot, instructions


# A question needs a matching shot later in the edit. No inferred price, taste or origin.
# stage, visual contrast prompt, buyer question, factual caption
CUES = {
    '外形': (0, 'a pile of food items on display', '外形什么样？', '先看整体外形'),
    '手持': (0, 'fingers holding up one piece of food close to the camera', '近看什么样？', '换个角度看细节'),
    '表面': (1, 'a macro close up showing surface details and texture of food', '表面什么样？', '近看表面纹理'),
    '颗粒': (1, 'loose grains and powder in a bowl shown close up', '颗粒有多细？', '近看颗粒大小'),
    '开袋': (1, 'hands opening a retail package', '怎么开袋？', '看打开包装的过程'),
    '切开': (2, 'a knife cutting through food on a board', '怎么切开？', '看刀切下去的过程'),
    '掰开': (2, 'two hands pulling food apart into halves', '掰开后什么样？', '掰开看里面'),
    '取用': (2, 'a spoon scooping small pieces or powder from a container', '怎么取用？', '看一勺舀起的样子'),
    '夹取': (2, 'chopsticks lifting a piece of food', '夹起来什么样？', '看夹起的样子'),
    '倒入': (2, 'a flowing stream of liquid pouring into a bowl or cup', '倒进去什么样？', '看倒入时的变化'),
    '撒料': (2, 'seasoning particles falling onto food from a shaker', '怎么撒在食物上？', '看撒料的过程'),
    '蘸取': (2, 'a hand dipping food into a dish of seasoning', '蘸上后什么样？', '看表面蘸上的颗粒'),
    '搅拌': (2, 'a spoon stirring a mixture in a bowl', '怎么拌开？', '看搅拌的过程'),
    '翻炒': (2, 'a spatula stir frying food in a pan', '在锅里怎么翻炒？', '看锅里翻炒的过程'),
    '切面': (3, 'close up of the inside of food cut into halves showing a cross section', '里面什么样？', '近看切面和内层'),
    '杯中': (3, 'a glass cup or glass bowl filled with a drink', '杯中是什么颜色？', '近看杯中的颜色'),
}
NEGATIVES = {
    '人物': 'a talking head or a person eating', '空镜': 'an empty table or empty utensils',
    '广告': 'an advertisement or a screen of text', '风景': 'outdoor landscapes',
    '包装': 'printed labels on retail packaging', '厨房': 'wide shot of a kitchen',
}
LABELS = [*CUES, *NEGATIVES]
MAX_RESELECTIONS = 2
ACTION_CHECKS = {
    '外形':'商品外形特写', '手持':'手拿着产品展示', '表面':'实物表面纹理','颗粒':'碗中的粉末颗粒',
    '开袋':'打开包装袋', '切开':'用刀切开食物', '掰开':'两只手掰开食物',
    '取用':'勺子舀起食物', '夹取':'筷子夹取食物', '倒入':'倒水',
    '撒料':'瓶子撒调料', '蘸取':'蘸调料', '搅拌':'搅拌', '翻炒':'锅里翻炒',
    '切面':'切成两半的食物', '杯中':'杯子里的饮料'
}


def grounded_kind(row, best, alternatives):
    """Do not turn a single model's action prediction into a statement of fact."""
    seen = set(row.get('confirmedActions', ()))
    objects = set(row.get('objects', ()))
    aliases = {'手持':'手持展示', '取用':'舀起', '夹取':'夹起', '切面':'切面展示'}
    if best in ('外形','表面') or aliases.get(best, best) in seen:
        return best
    tools = {'切开':{'刀','菜刀'}, '取用':{'勺子'}, '夹取':{'筷子'}, '翻炒':{'锅','锅铲'},
             '蘸取':{'碗','餐盘'}, '撒料':{'调料瓶','瓶子'}, '搅拌':{'碗','杯子','锅'}}
    if best == '蘸取' and '瓶子' in objects:
        return ''
    if best in tools and not objects.intersection(tools[best]):
        return ''
    if best in alternatives[:2] and best != '开袋':
        return best
    if '手持展示' in seen:
        return '手持'
    if '包装' in row.get('objects', []):
        return ''
    # Conflicting action verbs cannot be used as a selling point.
    if '外形' in alternatives[:2] or '表面' in alternatives[:2]:
        return '外形' if row.get('description') == '整体外观' else '表面'
    return ''


@lru_cache(maxsize=1)
def action_vectors():
    return multiframe.text_features([c[1] for c in CUES.values()] + list(NEGATIVES.values()))


def subject_terms(subject, rows):
    # Compare the product to props and neighbouring foods observed in this actual batch.
    others = Counter(s for row in rows for s in row.get('objects', [])
                     if s and s not in subject and subject not in s)
    background = ['人物', '广告', '空碗', '餐具', '厨房', '一盘菜', '蔬菜', '空桌子']
    return [subject, '特写'+subject, '一盘'+subject] + list(dict.fromkeys(
        [s for s in background if s not in subject and subject not in s] +
        [s for s, _ in others.most_common(10)]))


def evidence(row, subject, votes, scores, margins):
    proof = row.get('proof', {})
    if (proof.get('focus') != subject or not proof.get('complete') or proof.get('reason')
            or proof.get('caution') or not (proof.get('heard') or proof.get('seen'))):
        return '主商品缺证或原片信息有冲突'
    if row.get('overlay') or row.get('promo') or row.get('titleRisk'):
        return '文字遮挡或营销信息'
    if row.get('coverZoom', 99) > 1.55 or row['length'] < .85:
        return '放大或时长不合格'
    quality = row.get('takeQuality', {})
    if quality.get('border') or quality.get('still'):
        return '静止或有补边'
    if sum(v > 0 for v in margins) < 2 or margins[1] <= 0:
        return '主商品不突出，可能是配料或背景'
    best, second = list(scores)[:2]
    if (best not in CUES or votes.count(best) < 2 or votes[1] != best
            or scores[best]-scores[second] < .65 or any(v in NEGATIVES for v in votes)):
        return '动作不一致或混入无关画面'
    return ''


def measure(rows, files, subject, target):
    import shot_index
    import video_index
    motion.recover_captions(rows, files, target)
    terms = subject_terms(subject, rows)
    queries = video_index.text_vectors(terms + list(ACTION_CHECKS.values()))
    for row in rows:
        row['motionReject'] = '片段不足以连续抽帧'
    # Keep memory bounded even when a group contains 24 long videos.
    for slot in sorted({row['source'] for row in rows}):
        group = [row for row in rows if row['source'] == slot and row.get('crop')
                 and row.get('anchor') is not None and row['length'] >= .85]
        if not group:
            continue
        samples = motion.triplets(group, files)
        for start in range(0, len(samples), 36):
            part = samples[start:start+36]
            frames = [x[2] for x in part]
            action = multiframe.encode(frames) @ action_vectors().T * 100
            combined = (shot_index.encode(frames) @ queries.T * 100).reshape(-1, 3, len(queries))
            similarity = combined[:, :, :len(terms)]
            for j, block in enumerate(action):
                triplet = part[3*j:3*j+3]
                row = group[triplet[0][0]]
                peers = similarity[j, :, 3:]
                margins = similarity[j, :, :3].max(1) - peers.max(1)
                votes = [LABELS[i] for i in block.argmax(axis=1)]
                scores = {LABELS[k]: round(float(block[:, k].mean()), 2)
                          for k in np.argsort(-block.mean(0))[:4]}
                secondary = [list(ACTION_CHECKS)[idx] for idx in
                             np.argsort(-combined[j, :, len(terms):].mean(0))[:3]]
                row['observation'] = dict(times=[x[1] for x in triplet], votes=votes, scores=scores,
                    secondary=secondary,
                    target=subject, contrast=[terms[3+i] for i in peers.argmax(1)],
                    margins=[round(float(v), 2) for v in margins])
                reason = evidence(row, subject, votes, scores, margins)
                if reason:
                    row['motionReject'] = reason
                    continue
                kind = grounded_kind(row, next(iter(scores)), secondary)
                if not kind:
                    row['motionReject'] = '动作缺少独立画面支持'
                    continue
                row['observation']['kind'] = kind
                grays = [motion.cv2.cvtColor(x[2], motion.cv2.COLOR_RGB2GRAY)[20:-20,20:-20]
                         for x in triplet]
                deltas = [motion.cv2.absdiff(a,b).mean() for a,b in zip(grays,grays[1:])]
                focus = np.median([motion.cv2.Laplacian(g, motion.cv2.CV_32F).var() for g in grays])
                if min(deltas) < 2 or focus < 95:
                    row['motionReject'] = '静止或模糊'
                    continue
                row.pop('motionReject')


def pool_for(rows, history):
    past = defaultdict(list)
    for _, sources, _ in history:
        for source in sources:
            if source.get('assetId') and 'inPoint' in source and 'outPoint' in source:
                past[source['assetId']].append((source['inPoint'], source['outPoint']))
    pool = []
    for row in rows:
        if row.get('motionReject') or not row.get('observation'):
            continue
        scores = row['observation']['scores']
        best, second = list(scores)[:2]
        kind = row['observation']['kind']
        stage, _, question, caption = CUES[kind]
        t = row['anchor']
        a, b = row['start'], row['end']
        if row.get('allowed'):
            a = max(a, row['allowed']['start'])
            b = min(b, row['allowed']['end'])
        length = min(2.55, 2*min(t-a, b-t)-.09)
        if length < .8:
            row['motionReject'] = '动作落在允许片段边界'
            continue
        reuse = autocut.covered(t-length/2, t+length/2, past[row['assetId']])
        row['visualDetail'] = dict(kind=kind, stage=stage, seconds=round(length, 3),
            margin=round(scores[best]-scores[second], 2) if best == kind else 0,
            question=question, caption=caption, reuse=round(reuse, 3), detail=kind)
        pool.append(row)
    return pool


def old_caption(row, files):
    if 'edgeCheck' not in row:
        t = row['anchor']
        offset = row['visualDetail']['seconds']/2 - .08
        box = row['crop']
        row['edgeCheck'] = []
        for at in (t-offset, t, t+offset):
            lines = clip_evidence.read_frame(files[row['source']], at)
            hit = any(line['top'] < box['bottom']-.01 and
                      line['bottom'] > box['top']+.64*(box['bottom']-box['top'])
                      and len(line['text'].strip()) >= 2 for line in lines)
            row['edgeCheck'].append(dict(at=round(at, 3), extra=hit))
            if hit:
                break
    return any(x['extra'] for x in row['edgeCheck'])


def storyboard(subject, selected, focus):
    shots = []
    used = set()
    for i, row in enumerate(selected):
        d = row['visualDetail']
        kind = d['kind']
        if i == 0:
            question = CUES[focus][2]
            caption = subject + '，' + question if d['seconds'] >= 1.4 and len(subject+question)<36 else subject
        elif kind in used or d['seconds'] < 1.15:
            caption = ''
        else:
            caption = d['caption']
        used.add(kind)
        shots.append(Shot(source=row['source'], anchor=row['anchor'], text=caption,
                          purpose='实拍 · '+kind, query=kind, pace=round(24*d['seconds']),
                          framing=row['crop']))
    return shots


def repair(trace, mix, report, files):
    """One bounded replacement after independent checks of the rendered pixels."""
    if mix.get('repair') or not trace.get('observedBatch'):
        return None
    failed = [item['shot']-1 for item in report.get('editorial', []) if item['replace']]
    if not failed:
        return None
    def key(shot):
        return shot['source'], shot['anchor']
    excluded = {key(mix['shots'][i]) for i in failed}
    for other in trace['mixes']:
        if other is not mix:
            excluded.update(map(key, other['shots']))
    pool = [row for row in trace['inventory'] if key(row) not in excluded and
            row.get('visualDetail') and not row.get('motionReject')]
    focuses = {other['focus'] for other in trace['mixes'] if other is not mix}
    chosen, seconds = motion.sequence(pool, mix['seconds'], excluded=focuses)
    if not chosen or any(old_caption(row, files) for row in chosen):
        return None
    for row in chosen:
        row['proof'] = dict(row['proof'], feature=row['visualDetail']['kind'])
    focus = chosen[-1]['visualDetail']['kind']
    subject = trace['motionSubject']
    shots = storyboard(subject, chosen, focus)
    if sum(bool(shot.text) for shot in shots) < 2:
        return None
    return dict(title=subject+'，'+CUES[focus][2], focus=focus, seconds=seconds,
                repair=dict(replaced=[i+1 for i in failed], reasons=list(report['problems'])),
                shots=[s.model_dump() for s in shots])


def plan(brief, subject, rows, files, history, count):
    spec, _, _ = instructions(brief)
    pool = pool_for(rows, history)
    versions = []
    focuses = set()
    retries = []
    while len(versions) < count and pool:
        chosen, seconds = motion.sequence(pool, spec['seconds'], excluded=focuses)
        if not chosen:
            break
        bad = [row for row in chosen if old_caption(row, files)]
        if bad:
            for row in bad:
                row['motionReject'] = '片段边缘或中间残留原字幕'
            if len(retries) >= MAX_RESELECTIONS:
                break
            retries.append([row['id'] for row in bad])
            pool = [row for row in pool if not row.get('motionReject')]
            continue
        focus = chosen[-1]['visualDetail']['kind']
        shots = storyboard(subject, chosen, focus)
        if sum(bool(shot.text) for shot in shots) < 2:
            break
        for row in chosen:
            row['proof'] = dict(row['proof'], feature=row['visualDetail']['kind'])
        versions.append(dict(title=subject+'，'+CUES[focus][2], focus=focus, seconds=seconds,
                             shots=[s.model_dump() for s in shots]))
        focuses.add(focus)
        pool = [row for row in pool if row not in chosen]
    flowtrace.record('按实拍问题选镜', f'有效版本 {len(versions)}，旧字重选 {len(retries)} 次',
                     inventory=rows, reselections=retries)
    if not versions:
        raise ValueError('缺少能说明同一商品的连续动作和结果，或有旧字、历史重复。请核对识别明细。')
    first = versions[0]
    spec['seconds'] = first['seconds']
    edit = Edit(**spec, review=True, shots=[Shot(**s) for s in first['shots']],
                auto_check=True, batch_size=count)
    flowtrace.record('通用多帧选镜', first['title'], model='本机商品与动作交叉识别',
                     editorialPlan=True, motionSubject=subject, observedBatch=True,
                     mixes=versions, requestedMix=count)
    return dict(edit=edit, strategy=dict(product=subject, problem=first['title'],
                benefit=first['focus'], evidence='品名线索与逐镜三帧对照，定位见素材记录'),
                polished=first['title'], notes=['按有效动作确定时长，不足不补量。'])
