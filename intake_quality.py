"""Library triage. Samples describe the source, never the SKU or the review outcome."""
from functools import lru_cache
import json
from pathlib import Path
import re

import clip_evidence
from engine import cv2, np

# Keep an observation distinct from its commercial interpretation.
TOPICS = (
    ('果仁形态', r'核桃(?:仁)?', r'核桃仁|整仁|果仁|脱壳', '果仁厚度和边缘', '同一颗正面转侧面', '整仁比例、产地和加工承诺'),
    ('颗粒外观', r'(?:生|熟)?(?:黑|白)?芝麻', r'芝麻|颗粒|碎粒', '颗粒大小和完整度', '同袋取样平铺，轻拨颗粒', '整袋碎粒比例和营养功效'),
    ('冲泡变化', r'(?:免(?:炖煮?|煮)(?:冲泡)?)?小米粥', r'免炖|免煮|冲泡|冲开|冲好|无需熬煮|不用煮', '冲泡后的米粒和稀稠', '同碗从加水到舀起回落', '冲泡用时和营养功效'),
    ('裹料展示', r'椰蓉', r'(?:裹|沾|粘|蘸).{0,4}椰蓉|椰蓉.{0,6}(?:滚|裹)|椰蓉小方', '椰蓉在甜品表面的效果', '原料、滚裹、侧面近景', '成品小方就是所售商品'),
    ('切面状态', r'柿饼', r'柿饼|果肉|掰开', '外皮和果肉的颜色', '同一枚掰开后停留在切面', '甜度、糖分或养生效果'),
    ('包装细节', r'.+', r'独立包装|开袋|开盖|开箱', '包装与开合方式', '完整包装到开封的连续动作', '规格、保质期与便利性承诺'),
    ('夹心结构', r'.+', r'内馅|夹心|馅料', '外层和内馅', '完整外观与切开后的近景', '馅料含量和口味'),
    ('烹饪变化', r'.+', r'下锅|出锅|翻炒', '烹饪前后的状态', '同一份食材从下锅到出锅', '烹饪时间和口感'),
)
SENSITIVE = re.compile(r'掉发|脱发|掉头发|养胃|养生|孕妇|疗效|降血|降糖|减肥|改善睡眠|高钙|高蛋白|无添加|不加糖|零添加|碱性食物|\d+\s*秒')
PEEL = re.compile(r'去皮(?:的)?核桃|核桃仁.{0,5}去皮|物理去皮|里面?那层皮.{0,8}去掉|去掉.{0,5}内皮|去衣核桃')
UNPEELED = re.compile(r'(?:没|不|未)(?:有)?去皮|带皮核桃|保留.{0,4}内皮')


def form(name, text):
    if name not in ('核桃','核桃仁'):
        return ''
    positive = PEEL.search(UNPEELED.sub('', text))
    if UNPEELED.search(text):
        return '形态冲突' if positive else '带皮'
    return '去皮' if positive else ''


def proof(name, info):
    if not info or not name or name=='待确认':
        return {}
    speech = clip_evidence.transcript(info)
    words = clip_evidence.screen_text(info)
    text = speech+' '+words
    state = form(name,text)
    result = dict(form=state, sensitive=list(dict.fromkeys(SENSITIVE.findall(text)))[:4])
    if name.endswith('小米粥') and '小米粥' not in text and re.search('玉米糁|玉米碴|玉米粥',text):
        result['conflict']='原声或字幕指向玉米制品，需复核小米粥标签'
        return result
    for topic, pattern, clue, view, retake, limit in TOPICS:
        if not re.fullmatch(pattern,name) or not re.search(clue,text):
            continue
        if topic=='冲泡变化' and not re.search('小米粥',text):
            continue
        if topic in ('包装细节','夹心结构','烹饪变化') and name not in text:
            continue
        hits=[frame['time'] for frame in info.get('screens',[]) if any(
            re.search(clue,row['text']) for row in frame['lines'])]
        via = [label for label,ok in [('原声',re.search(clue,speech)),('字幕',hits)] if ok]
        if not via:
            continue
        result.update(topic=topic,view=view,retake=retake,limit=limit,via=via,times=hits[:3])
        break
    if name=='椰蓉' and '椰蓉小方' in text:
        result['role']='配料应用'
    if re.fullmatch('(?:生|熟)?(?:黑|白)?芝麻',name) and '黑芝麻' in text and '白芝麻' not in text:
        result['colour']='黑芝麻'
    return result


def measure(images):
    scores=[]
    previous=None
    deltas=[]
    for image in images:
        core=cv2.cvtColor(np.asarray(image),cv2.COLOR_RGB2GRAY)[36:178,32:192]
        if not core.size:
            continue
        scores.append(round(float(abs(cv2.Laplacian(core,cv2.CV_32F)).mean()),2))
        if previous is not None:
            deltas.append(float(cv2.absdiff(core,previous).mean()))
        previous=core
    return dict(count=len(scores),low=min(scores,default=None),
                soft=sum(x<2 for x in scores),similar=sum(x<1.3 for x in deltas))


@lru_cache(maxsize=2048)
def _read(folder, stamps):
    from PIL import Image
    images=[]
    for i,stamp in enumerate(stamps):
        if stamp:
            with Image.open(folder/f'{i}.jpg') as image:
                images.append(np.array(image.convert('RGB').resize((224,224))))
    return measure(images)


@lru_cache(maxsize=3)
def _snapshot(path, stamp, index_stamp):
    try:
        data=json.loads(path.read_text('utf8'))
        if isinstance(data,dict) and data.get('index')==index_stamp and isinstance(data.get('items'),dict):
            return data['items']
    except (OSError,ValueError):
        pass
    return {}


def frames(item):
    import library
    key=item.get('id','')
    if not re.fullmatch('[a-f0-9]{64}',key):
        return {}
    if item.get('linked'):
        path=library.BASE/'intake-frames-v1.json'
        try:
            index_stamp=(library.BASE/'index'/'catalog.npz').stat().st_mtime_ns
            saved=_snapshot(path,path.stat().st_mtime_ns,index_stamp).get(key)
            if isinstance(saved,dict) and all(type(saved.get(k)) is int and 0<=saved[k]<=4
                                              for k in ('count','soft','similar')):
                return dict(saved)
        except FileNotFoundError:
            pass
    elif item.get('importQuality'):
        return dict(item['importQuality'])
    folder=library.BASE/'index'/key if item.get('linked') else library.directory(key)
    try:
        paths=[folder/f'{i}.jpg' for i in range(min(4,item.get('samples',0)))]
        stamps=tuple(p.stat().st_mtime_ns if p.is_file() else 0 for p in paths)
        return dict(_read(folder,stamps))
    except (OSError,ValueError,cv2.error):
        return {}


def rebuild():
    """Refresh the derived thumbnail cache only. Rights, OCR and user edits stay live."""
    import library
    import tempfile
    catalog=library.BASE/'index'/'catalog.npz'
    stamp=catalog.stat().st_mtime_ns
    result={}
    for key,item in library.indexed()[0].items():
        if not re.fullmatch('[a-f0-9]{64}',key) or not item.get('linked'):
            continue
        folder=catalog.parent/key
        paths=[folder/f'{i}.jpg' for i in range(min(4,item.get('samples',0)))]
        stamps=tuple(p.stat().st_mtime_ns if p.is_file() else 0 for p in paths)
        q=_read(folder,stamps)
        if q['count']==4:
            result[key]=q
    if catalog.stat().st_mtime_ns!=stamp:
        raise ValueError('原索引正在变化，保留旧缓存。')
    with tempfile.TemporaryDirectory(dir=library.BASE) as temp:
        target=library.BASE/'intake-frames-v1.json'
        staged=Path(temp)/target.name
        staged.write_text(json.dumps(dict(index=stamp,items=result)),'utf8')
        staged.replace(target)
    return len(result)


def card(item, info, check, portrait, *, quality=None):
    q=frames(item) if quality is None else quality
    note=proof(item.get('category',''),info)
    count=q.get('count',0)
    issues=[]
    if not check['complete'] or not check['total']:
        issues.append('补做原声与字幕分析')
    if count<3:
        issues.append('索引抽帧不足')
    elif q['soft']>=2 or q['similar']>=count-1:
        issues.append('多帧细节弱或画面变化小')
    if note.get('form')=='形态冲突':
        issues.append('核对去皮状态')
    if note.get('conflict'):
        issues.append(note['conflict'])
    if check['state']=='需复核':
        issues.append('检查贴字、宣传或已用时段')
    if check['state']=='尺寸待核实':
        issues.append('核对尺寸')
    if max(check['adjacent'],portrait['adjacent'])==1:
        issues.append('只有孤立采样点满足尺寸和文字要求，需复看前后画面')
    if issues:
        stage='待复核'
    elif check['adjacent']>=2:
        stage='竖屏候选'
    elif portrait['adjacent']>=2:
        stage='更适合3:4'
    else:
        stage='需补高清'
    if not check['usable'] and check['complete'] and check['state']=='放大预警':
        issues.append('补无贴字的原生竖版高清实拍')
    return dict(stage=stage,frames=q,otherZoom=portrait['bestZoom'],otherUsable=portrait['usable'],
                otherAdjacent=portrait['adjacent'],
                issues=issues,proof=note)
