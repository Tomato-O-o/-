"""Evidence and the minimal action vocabulary. No asset identifiers in inference."""
import re
import numpy as np

RULES=[
    ('鸡蛋入碗',r'磕蛋(?:入碗)?|鸡蛋入碗|打入.*鸡蛋|打鸡蛋|鸡蛋打入.*碗|敲开鸡蛋|磕鸡蛋'),
    ('搅拌',r'搅打|搅拌.*|搅匀|搅动|打匀|搅散|混合搅拌'),
    ('加盐',r'加(?:点|入|少许)?盐|撒盐|放盐'),('倒入',r'倒入.*|倾倒|倒进.*|往.*倒|倒水|倒油|注入.*'),
    ('翻炒',r'.*翻炒.*|炒匀|锅中炒制'),('舀起',r'舀起.*|用勺舀出|勺子舀起|盛出|盛汤|盛饭'),
    ('切片',r'切片|切成片|切薄片|切成薄片'),('切开',r'切开.*|切肉|切菜|切葱|切断'),
    ('掰开',r'掰开.*|手掰|掰断'),('开袋',r'开袋.*|撕开.*|拆袋|打开包装'),
    ('夹起',r'夹起.*|夹出'),('试吃',r'试吃.*|品尝|咬一口|吃肉|吃面|咀嚼'),
    ('展示成品',r'成品|成品展示|展示成品|装盘成品'),('展示包装',r'展示包装|包装展示'),
    ('展示',r'展示|细节|手持展示|细节展示|特写|装碗'),('清洗',r'洗菜|清洗.*|冲洗.*'),
    ('烘烤',r'烤制|烘烤|放入烤箱'),('冲泡',r'冲泡.*|泡茶'),('打发',r'打发.*'),
    ('打蛋待辨',r'打蛋|打蛋液')]
STATES={
 '鸡蛋入碗':('带壳或已破壳','碗中未搅匀','蛋液入碗'),'搅拌':('混合前','混合中','搅动混合'),
 '加盐':('添加前','已加盐','加入盐'),'倒入':('原容器内','目标容器内','转移内容物'),
 '开袋':('袋口闭合','袋口打开','露出内容物'),'切片':('切片前','片状','切出薄片'),
 '切开':('切开前','已切开','露出切面'),'掰开':('掰开前','已分开','露出内部'),
 '舀起':('容器中','勺中','舀起局部'),'夹起':('夹取前','已夹起','展示夹取物'),
 '翻炒':('锅内','翻动中','翻动食材'),'清洗':('清洗前','清洗中','清洗表面')}
PROOF={'切片':'切片厚度','切开':'切面与内部结构','掰开':'内部质地','展示包装':'包装外观',
       '倒入':'流动性或颗粒外观','开袋':'开袋方式','舀起':'勺中形态','展示成品':'成品外观','展示':'外观'}
def norm(word):
    return next((tag for tag,pattern in RULES if re.fullmatch(pattern,word.strip())),word.strip())

def words(s):
    return list(dict.fromkeys(v.strip() for v in re.split(r'[，、,\s]+',s) if v.strip()))

def channels(info):
    if info.get('audio') not in ('silent','ready') or info.get('ocr')!='ready':
        raise ValueError('视听分析不完整')
    if not isinstance(info.get('screens'),list) or not isinstance(info.get('speech'),list):
        raise ValueError('分析记录损坏')
    return ['有效' if info['audio']=='ready' and any(x['text'].strip() and 'music' not in x.get('event','').lower()
            for x in info['speech']) else '不适用',
            '有效' if any(x['lines'] for x in info['screens']) else '不适用']

def evidence(info,a,b):
    lines=[line for f in info['screens'] if a<=round(f['time']*1000)<b for line in f['lines']]
    # 24s ASR blocks are context only. Approximate subtitle-length phrase positions for ranking.
    context=[];speech=[]
    for q in info['speech']:
        x,y=round(q['start']*1000),round(q['end']*1000)
        if y<=a or x>=b or 'music' in q.get('event','').lower():continue
        txt=q['text'];context.append(txt)
        for match in re.finditer(r'[^，。！？、,；]+',txt):
            t=x+(match.start()+match.end())*(y-x)/(2*max(1,len(txt)))
            if a<=t<b:speech.append(match.group())
    return ' '.join(dict.fromkeys(x['text'] for x in lines)), ' '.join(speech), ''.join(context), any(x['top']<.65 and x['bottom']>.3 for x in lines)

def physical(points,end):
    changes=np.array([p[1] for p in points])
    cuts=[0,end]
    for i in np.argsort(-changes):
        if changes[i]<24: break
        t=points[i][0]
        local=changes[max(0,i-5):i+6]
        if changes[i]>=min(53,max(24,1.72*np.median(local)+3)) and min(abs(t-c) for c in cuts)>=300:
            cuts.append(t)
    return sorted(cuts)

def windows(m,r,info):
    pts=m['points'];end=m['ms']
    cuts=physical(pts,end)
    old=r['segments'];bounds=set(cuts)
    trusted=lambda q:q.get('manual') or q.get('checked')
    for q in old:
        if q.get('astra') and q['actions']:
            left,right=round(q['start']*1000),round(q['end']*1000)
            # Motion inside an observed action is a physical hint, not a semantic split.
            for pt in pts:
                if left+240<pt[0]<right-240 and pt[1]<41:
                    bounds.discard(pt[0])
    for i,q in enumerate(old):
        a,b=round(q['start']*1000),min(end,round(q['end']*1000))
        if trusted(q):
            bounds={c for c in bounds if not a<c<b and (abs(c-a)>160 and abs(c-b)>160 or c in (0,end))}
            bounds.update((max(0,a),b))
        elif i and (q.get('astra') or old[i-1].get('astra') or (q['actions'] and old[i-1]['actions'])):
            prev=old[i-1]
            if (prev['actions']!=q['actions'] or prev['objects']!=q['objects']) and min(abs(a-c) for c in bounds)>300:
                if q['actions'] or prev['actions']:bounds.add(a)
    # An adjacent reviewed interval can be separated by a short, intentional gap.
    fixed=[(max(0,round(q['start']*1000)),min(end,round(q['end']*1000))) for q in old if trusted(q)]
    for a,b in fixed:
        bounds={t for t in bounds if not a<t<b}
    bounds.update(x for pair in fixed for x in pair)
    bounds=sorted(c for c in bounds if 0<=c<=end)
    for a,b in zip(bounds,bounds[1:]):
        pool=[p for p in pts if a<=p[0]<b]
        matches=[(min(b,round(q['end']*1000))-max(a,round(q['start']*1000)),q) for q in old]
        matches=[(over,q) for over,q in matches if over>0 and (over>=.45*(b-a) or a<=round(q['time']*1000)<b)]
        q=max(matches,key=lambda t:(trusted(t[1]) or False,t[0],len(t[1]['actions'])),default=(0,{}))[1]
        ocr,_,ctx,_=evidence(info,a,b)
        # Local action sequence supported by both the anchored utterance and visual change peaks.
        if (not trusted(q) and re.search('打入.{0,6}蛋|磕.{0,3}蛋',ocr) and
                re.search('蛋.{0,6}(?:加|放|撒).{0,3}盐.{0,3}搅',ctx) and '鸡蛋' in q.get('objects',[])):
            peaks=sorted((p for p in pool if p[1]>=14 and a+350<p[0]<b-300),key=lambda p:-p[1])
            pivots=[]
            for peak in peaks:
                if all(abs(peak[0]-t)>=300 for t in pivots):pivots.append(peak[0])
                if len(pivots)==2:break
            if len(pivots)==2:
                edges=[a,*sorted(pivots),b]
                for u,v,act in zip(edges,edges[1:],['鸡蛋入碗','加盐','搅拌']):
                    yield u,v,q,act,cuts
                continue
        yield a,b,q,'',cuts

def fit(w,h):
    if not w or not h:return []
    return [name for name,x,y in [('3:4',1080,1440),('9:16',1080,1920),('1:1',1080,1080)]
            if max(x/w,y/h)<=1.55]

def annotate(e,objects,actions):
    e['objects']=list(dict.fromkeys(objects))
    e['actions']=list(dict.fromkeys(norm(x) for x in actions))
    primary=next(iter(e['actions']),'')
    before,after,result=STATES.get(primary,('未知','未知','未知'))
    if primary.startswith('展示'):before=after='展示中';result='呈现外观'
    e.update(before=before,after=after,result=result,proof=PROOF.get(primary,'无明确卖点证据'))
    known=bool(objects and primary and primary!='打蛋待辨')
    independent=known and e['source'] in ('复核','人工修正','多模态抽帧') and e['duration']>=750
    e['independent']='可独立候选' if independent else ('依赖前后文' if known else '待复核')
    e['usable']=bool(independent and e['safe'] and not e['risk'] and (primary.startswith('展示') or e.get('complete')))
    return e

def describe(e):
    return ' '.join(e['objects']+e['actions']+[e['before'],e['after'],e['result'],e['ocr'],e['speech']]).strip()[:240]

