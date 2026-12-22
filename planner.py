"""Offline, deterministic Chinese briefing -> editable shot list."""
import re
from math import ceil
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator

Transition = Literal['cut','dissolve','slideleft','slideright','circleopen','vertopen',
                     'hblur','pixelize','fadewhite','fadeblack','wipeleft','smoothup']
Effect = Literal['clean','detail','vignette','warm','mono','focus']

class Spec(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    seconds: int = Field(default=15, ge=5, le=60)
    ratio: Literal['9:16', '1:1', '16:9', '3:4'] = '9:16'
    voice: bool = True
    music: bool = True
    subtitles: bool = True
    fit: Literal['contain', 'cover'] = 'cover'
    timing: Literal['even', 'beat', 'showcase'] = 'even'
    placement: Literal['free','main','feed','detail'] = 'free'
    track: str | None = Field(default=None,pattern=r'^music-[0-9a-f]{32}-(?:[6-9][0-9]|1[0-7][0-9]|180)\.wav$')
    narration: str | None = Field(default=None,pattern=r'^voice-[0-9a-f]{32}\.wav$')

class Request(Spec):
    prompt: str = Field(max_length=1200)
    canonical_product: str = Field(default='',max_length=100)
    product_form: str = Field(default='',max_length=20)
    names: list[str] = Field(min_length=1, max_length=24)
    visual: bool = False
    additions: int = Field(default=0,ge=0,le=3)
    scene_mode: Literal['atmosphere','product'] = 'atmosphere'
    talent: int | None = Field(default=None,ge=0,le=23)
    share_copy: bool = False
    fill_from_library: bool = True
    strict_sources: bool = False
    local_cut: bool = False
    preview_only: bool = False
    mix_count: int = Field(default=1,ge=1,le=5)
    common_shots: bool = False
    local_story: Literal['面条','腊肠','腊肉'] | None = None

class Framing(BaseModel):
    model_config = ConfigDict(strict=True,extra='forbid',allow_inf_nan=False)
    left: float = Field(default=0,ge=0,lt=1)
    right: float = Field(default=1,gt=0,le=1)
    top: float = Field(ge=0,lt=1)
    bottom: float = Field(gt=0,le=1)

    @model_validator(mode='after')
    def size(self):
        if self.right-self.left < .22 or self.bottom-self.top < .18:
            raise ValueError('取景区域过小')
        return self

class ClipRange(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True,allow_inf_nan=False)
    start: float = Field(ge=0,lt=600)
    end: float = Field(gt=0,le=600)


class Shot(BaseModel):
    clip_range: ClipRange | None = None
    model_config = ConfigDict(extra='forbid', strict=True)
    source: int = Field(ge=0, le=23)
    text: str = Field(max_length=36)
    anchor: float | None = Field(default=None,ge=0,le=600,allow_inf_nan=False)
    query: str = Field(default='',max_length=100)
    purpose: str = Field(default='',max_length=32)
    duration: int = Field(default=1,ge=1,le=60)
    motion: Literal['hold','push','pull'] = 'hold'
    transition: Transition = 'cut'
    effect: Effect = 'clean'
    overlap: int = Field(default=6,ge=3,le=15)
    generated: str | None = Field(default=None,pattern='^[a-f0-9]{32}$')
    scene_prompt: str = Field(default='',max_length=600)
    poster: bool = False
    illustration: bool = False
    model_clip: bool = False
    framing: Framing | None = None
    pace: int = Field(default=0,ge=0,le=240)
    aim: list[float] = Field(default_factory=list,max_length=2)

    @model_validator(mode='after')
    def check_aim(self):
        if self.clip_range and (self.anchor is None or not self.clip_range.start<=self.anchor<self.clip_range.end):
            raise ValueError('取景时间超出通用片段')
        if self.aim and (len(self.aim)!=2 or not all(0<=x<=1 for x in self.aim)):
            raise ValueError('运镜区域超出画面')
        return self

class Edit(Spec):
    shots: list[Shot] = Field(min_length=1, max_length=20)
    review: bool = False
    local_animation: bool = False
    auto_check: bool = False
    batch_size: int = Field(default=1,ge=1,le=5)
    confirmed_inputs: bool = False
    keep_originals: bool = False

    @property
    def action_edit(self):
        return (self.review and self.placement=='feed' and self.timing=='even'
                and not self.narration and all(s.pace for s in self.shots))

def phrase_end(edit,start):
    if not edit.action_edit:
        return start+1
    return next((i for i in range(start+1,len(edit.shots)) if edit.shots[i].text.strip()),
                len(edit.shots))

def action_times(edit,durations):
    """Give a spoken phrase room across multiple cuts without freezing its first shot."""
    ends=[0]
    while ends[-1]<len(edit.shots):
        ends.append(phrase_end(edit,ends[-1]))
    weights=[s.pace for s in edit.shots]
    groups=list(zip(ends,ends[1:]))
    needs=[max(10*(b-a),ceil((durations[a]/MAX_TEMPO+VOICE_MARGIN)*FPS)) for a,b in groups]
    length=max(edit.seconds,ceil(sum(needs)/FPS))*FPS
    cuts=[0]
    for g,(a,b) in enumerate(groups):
        start=cuts[-1]
        end=min(length-sum(needs[g+1:]),max(start+needs[g],round(length*sum(weights[:b])/sum(weights))))
        for j in range(a+1,b):
            cut=start+round((end-start)*sum(weights[a:j])/sum(weights[a:b]))
            cuts.append(min(end-10*(b-j),max(cuts[-1]+10,cut)))
        cuts.append(end)
    return cuts

# TikTok SMB Creative Playbook, p.16. The editor uses the midpoints of
# these example ranges. The filename tags below are local matching hints.
SHOWCASE = [
    ('中景 · 介绍商品', 2, 3, ['介绍','外观','正面']),
    ('特写 · 使用细节', 2, 3, ['特写','细节','局部']),
    ('中景 · 操作过程', 5, 7, ['操作','演示','使用','上身']),
    ('广角 · 使用环境', 5, 7, ['场景','环境','广角','全景']),
    ('中景或特写 · 使用结果', 2, 3, ['结果','效果','对比']),
    ('中景或特写 · 行动引导', 2, 3, ['结尾','引导','收尾']),
]

FPS = 24
VOICE_MARGIN = 0.18
MAX_TEMPO = 1.20

def beat_grid(edit):
    # The original score in .demo-tools/music.py places a kick every 0.5 s.
    bpm = int(edit.track[:-4].split('-')[-1]) if edit.track else 120
    return FPS * 60 / bpm if edit.timing == 'beat' else 1

def boundaries(edit: Edit):
    count = len(edit.shots)
    if edit.action_edit:
        return action_times(edit,[0]*count)
    if edit.timing == 'showcase':
        if count != 6 or edit.seconds != 22:
            raise ValueError('商品展示模板需要 6 个镜头、22 秒，请切换为自由模式再编辑时长')
        times = [0]
        for _,low,high,_ in SHOWCASE:
            times.append(times[-1] + (low+high)*12)
        return times
    if edit.timing == 'beat' and not edit.music:
        raise ValueError('卡点需要开启内置配乐')
    grid = beat_grid(edit)
    if count > edit.seconds:
        raise ValueError('每个镜头至少需要 1 秒')
    # Reserve one second per shot, then rescale the planned extra time.
    extra = [shot.duration-1 for shot in edit.shots]
    total = sum(extra)
    times = [0]
    for i in range(1,count):
        seconds = i+(edit.seconds-count)*sum(extra[:i])/total if total else edit.seconds*i/count
        frame = int(int(seconds*24/grid + .5)*grid + .5)
        times.append(max(times[-1]+24,min(frame,(edit.seconds-count+i)*24)))
    return times+[edit.seconds*24]

def align_voice(edit: Edit, durations, narration=0):
    """Fit measured speech into the cut, keeping room for every later line."""
    count = len(edit.shots)
    if len(durations) != count:
        raise ValueError('配音与分镜数量不匹配')
    if edit.action_edit:
        return action_times(edit,durations)
    target = max(edit.seconds, count)
    planned = boundaries(edit.model_copy(update={'seconds': target}))

    def minimums(speed):
        return [max(FPS, ceil((d / speed + VOICE_MARGIN) * FPS)) for d in durations]

    # Only extend when even the fastest allowed delivery cannot fit.
    seconds = max(target, ceil(sum(minimums(MAX_TEMPO)) / FPS),
                  ceil(narration / MAX_TEMPO + VOICE_MARGIN))
    end = seconds * FPS
    for speed in (1, 1.05, 1.10, 1.15, MAX_TEMPO):
        needs = minimums(speed)
        if sum(needs) <= end:
            break
    remaining = sum(needs)
    times = [0]
    grid = beat_grid(edit)
    for cut, required in zip(planned[1:-1], needs):
        remaining -= required
        low, high = times[-1] + required, end - remaining
        ideal = round(cut * end / planned[-1])
        frame = min(high, max(low, ideal))
        if grid > 1 and (frame != cut or seconds != target):
            beat = round(frame / grid)
            choices = [int(i * grid + .5) for i in (beat, beat-1, beat+1)]
            frame = min((f for f in choices if low <= f <= high),
                        key=lambda f: abs(f - ideal), default=frame)
        times.append(frame)
    return times + [end]

def visual_phrases(directions):
    """Separate shot descriptions from copy and timing instructions."""
    explicit = re.search(r'(?:画面|镜头顺序|分镜)[：:]\s*([^。；;\n]+)', directions)
    if explicit:
        phrases = re.split(r'[，,、|→>]+|然后|接着|最后|再',explicit[1])
    else:
        sequence = re.search(r'(?:依次(?:展示|拍摄)?|首先|先|开头)([^。；;\n]+)', directions)
        if not sequence:
            return []
        phrases = re.split(r'[，,、|→>]+|然后|接着|最后|再|后看|后拍|(?<!之)后(?=外观|全景|特写|细节)',sequence[1])
        if len(phrases)>1 and '、' in sequence[1]:
            phrases[-1:] = phrases[-1].split('和',1)
    result = []
    for phrase in phrases:
        phrase = re.sub(r'^(?:先|再|展示|拍摄|切到|看看|看|拍|是)+','',phrase.strip()).strip()
        if not phrase or re.search(r'配音|字幕|配乐|音乐|女声|旁白|静音|秒|横屏|竖屏|卡点|镜头数',phrase):
            continue
        if len(phrase)>100:
            raise ValueError('每个画面描述请控制在 100 字以内')
        result.append(phrase)
    return result

def instructions(req: Request):
    text = req.prompt.strip()
    if not text or any(len(name) > 260 for name in req.names):
        raise ValueError('请填写剪辑提示，并检查素材文件名长度')
    spec = req.model_dump(exclude={'prompt','canonical_product','product_form','names','visual','additions','scene_mode','talent','share_copy',
                                   'fill_from_library','local_story','strict_sources','local_cut','preview_only','mix_count','common_shots'})
    lines = [s.strip() for s in re.findall(r'[“「"]([^”」"\n]+)[”」"]', text) if s.strip()]
    directions = re.sub(r'[“「"][^”」"\n]*[”」"]', '', text)
    length = re.search(r'(?:^|[^\d.])(\d+(?:\.\d+)?)\s*秒', directions)
    if length:
        value = float(length[1])
        if not value.is_integer() or not 5 <= value <= 60:
            raise ValueError('成片时长支持 5–60 整秒')
        spec['seconds'] = int(value)
    elif req.timing == 'showcase':
        spec['seconds'] = 22
    for match in re.finditer(r'竖屏|横屏|方形|正方形|9[:：]16|16[:：]9|1[:：]1|3[:：]4', directions):
        word = match[0].replace('：', ':')
        spec['ratio'] = {'竖屏':'9:16', '横屏':'16:9', '方形':'1:1', '正方形':'1:1'}.get(word, word)
    for field, terms in [('voice', '配音|旁白|人声|口播|女声'), ('music', '背景音乐|配乐|音乐|BGM'),
                         ('subtitles', '字幕')]:
        if re.search(f'(?:不要|不用|关闭|去掉|不加|无|不配|不需要|取消)(?:加|带)?(?:{terms})', directions, re.I):
            spec[field] = False
        elif re.search(f'(?:{terms})', directions, re.I):
            spec[field] = True
    if re.search('静音|无声', directions):
        spec.update(voice=False, music=False)
    if re.search('铺满|满屏|全屏|裁切填充', directions):
        spec['fit'] = 'cover'
    if re.search('完整画面|保留全图|不裁切', directions):
        spec['fit'] = 'contain'
    return spec, lines, directions

def parse(req: Request):
    spec, lines, directions = instructions(req)
    stems = [re.sub(r'^\d+[-_ .]*', '', Path(name).stem).lower() for name in req.names]
    # Match full descriptive names or short phrases such as "提手" in "提手特写".
    def position(stem):
        for size in range(min(14, len(stem)), 1, -1):
            hits = [directions.lower().find(stem[j:j+size]) for j in range(len(stem)-size+1)]
            valid = [i for i in hits if i >= 0]
            if valid:
                return min(valid)
        return len(directions)
    order = list(range(len(stems)))
    if '导入顺序' not in directions:
        order.sort(key=lambda i: position(stems[i]))
    if not lines:
        copy = re.search(r'(?:卖点|文案|字幕[：:]|突出|主打|强调)[：:是为 ]*([^。！\n]+)', directions)
        if copy:
            lines = [s.strip() for s in re.split('[、|，,；;]', copy[1]) if s.strip()
                     and not re.search('配音|字幕|音乐|秒|镜头|横屏|竖屏|节奏|配乐', s)]
    if len(lines) > 20 or any(len(s) > 36 for s in lines):
        raise ValueError('最多 20 句文案，每句最多 36 字，可用多组中文双引号分开')
    sec = spec['seconds']
    notes = []
    requested = re.search(r'(\d+)\s*(?:个)?镜头', directions)
    visual = req.visual and '导入顺序' not in directions and '按文件名' not in directions
    phrases = visual_phrases(directions) if visual else []
    n = max(len(lines), min(len(order),sec,20))
    if phrases and req.timing != 'showcase':
        n = max(len(phrases),len(lines))
        if n > 20:
            raise ValueError('一次最多支持 20 个镜头')
    if requested:
        n = int(requested[1])
        if not max(1,len(lines),len(phrases)) <= n <= 20:
            raise ValueError('请指定 1–20 个镜头，镜头数量须容纳文案和画面')
    if req.timing == 'showcase':
        if sec != 22 or (requested and n != 6) or max(len(lines),len(phrases)) > 6:
            raise ValueError('该模板为 22 秒、6 镜，提示词请删除冲突的时长、镜头数或多余文案')
        spec['seconds'] = sec = 22
        n = 6
        available = order.copy()
        slots = []
        missing = []
        for i,(_,_,_,tags) in enumerate(SHOWCASE):
            found = next((idx for idx in available if any(t in stems[idx] for t in tags)),None)
            if found is not None:
                available.remove(found)
            else:
                missing.append(str(i+1))
            slots.append(found)
        order = [s if s is not None else (available.pop(0) if available else order[i%len(order)])
                 for i,s in enumerate(slots)]
        if missing and not visual:
            notes.append('第 '+ '、'.join(missing) +' 镜为占位素材，未命中文件名，请核对或补拍。')
    elif '卡点' in directions and '不卡点' not in directions:
        spec['timing'] = 'beat'
    if spec['timing'] == 'beat' and not spec['music']:
        raise ValueError('请开启配乐或取消卡点')
    spec['seconds'] = max(sec, n)
    shots = []
    for i in range(n):
        source = order[i % len(order)]
        caption = ''
        if lines and i == 0:
            caption = lines[0]
        elif len(lines) > 1:
            for index in range(1, len(lines)):
                if round(index * (n - 1) / (len(lines) - 1)) == i:
                    caption = lines[index]
        query = ''
        if visual:
            if i<len(phrases):
                query = phrases[i]
            elif req.timing=='showcase':
                query = SHOWCASE[i][0].replace(' · ','，')
            elif not phrases:
                query = caption
        shots.append(Shot(source=source, text=caption,query=query))
    if not lines and (spec['voice'] or spec['subtitles']):
        if not re.search('配音|旁白|人声|口播|女声', directions):
            spec['voice'] = False
        notes.append('未提供文案。可直接剪画面，或填写分镜文案再开启配音。')
    if visual and any(s.query for s in shots):
        notes.append('本机按画面相似度选镜，请核对匹配结果。')
    elif n > len(order):
        notes.append('镜头多于素材，部分素材会轮流使用。')
    elif len(order) > n:
        notes.append(f'按当前节奏选用前 {n} 份素材，可在分镜中替换。')
    return {'edit': Edit(**spec, shots=shots), 'notes': notes}
