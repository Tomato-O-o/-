"""Local evidence, framing and story constraints for the Guanghe editor."""
import re
from planner import Framing

# See 光合剪辑依据.md for the observed examples. Numeric defaults are editor choices.
PROMPT = """你为淘宝光合做一条竖屏短视频。用户即使只说推荐的视频，也要交付能直接朗读的内容。
热度榜借鉴炒凉粉：第一帧就有成品、正在发生的动作或能辨认的细节。不要整屏海报、片头和参数表。
引流榜借鉴蔬菜卷：提一个具体问题，下一镜用近景回答。讲食材就让人看到食材，不用字幕代替证据。
成交榜借鉴流沙包：有人物就让动作连接到商品特写，最后回到实际用法或成品。不得冒充试吃、背书。
先在心里选一个主线。已有视频按动作开始、变化、结果选切点，优先连续的现场动作。
只有照片时通过景别和构图变化讲清一件事，不虚构运动。给主体留出空间，短句与画面同义。
仅在确有对应素材时安排人物、手部、烹饪和包装。没有规格依据就省略，绝不说资料不全。
禁止说购买前先确认商品、画面所示、看一看、照片没有显示、请查看说明、下单前仔细核对等泛用话术。
每句尽量在十个字内，首句不超过八字。开头紧、细节稍停、结尾利落。台词不逐条念海报。
首镜和连续动作直切，仅时间或场所明显改变时可以用一次短叠化。保留商品原色。"""

def is_table(words):
    text = ''.join(words)
    return bool(re.search('营养成分表|配料表|参数表|尺码表|产品参数|规格参数',text)
                or ('品名' in text and re.search('配料|保质期|贮存方式|食用方式',text)))

def product_name(inventory):
    for words in inventory.values():
        for i,word in enumerate(words[:-1]):
            candidate = words[i+1]
            if word in ('品名','产品名称','商品名称') and re.fullmatch('[一-龥]{2,10}',candidate):
                if any(candidate in ''.join(other) for other in inventory.values() if other is not words):
                    return candidate
    return ''

def subject_window(layout):
    """Find a clean image band, excluding headline icons, text rails and footer."""
    aspect,boxes = layout
    if len(boxes)<2:
        return None
    best = None
    for left,right in [(0,1),(.08,.92),(.35,1),(0,.65),(.20,.80)]:
        spans = sorted((y,b) for x,y,r,b in boxes if r>left and x<right)
        start = .025
        for y,b in spans+[(.985,1)]:
            top = start + .013
            bottom = y - .013
            # Detail posters often have unlabelled pictograms above the bottom text.
            if aspect<.72 and y>.85 and y<.98:
                bottom=min(bottom,y-.108)
            height=bottom-top
            if height>=.225 and bottom>.33:
                center=(top+bottom)/2
                score=min(height,aspect*(right-left)*16/9)-.23*abs(center-.57)
                score-=.08*(1-right+left)
                if best is None or score>best[0]:
                    best=(score, Framing(left=left,top=top,right=right,bottom=bottom))
            start=max(start,b)
    return best[1] if best else None

def inventory(keep,layouts):
    windows={}
    usable={}
    for i,words in keep.items():
        if is_table(words):
            continue
        if i in layouts and len(words)>=2:
            crop=subject_window(layouts[i])
            if not crop:
                continue
            windows[i]=crop
        usable[i]=words
    return usable,windows

def recipe(brief,keep,usable):
    """For a vague goal, bind each cooking method to its own illustrated page."""
    if (brief.additions or brief.talent is not None or brief.timing!='even'
            or not brief.visual or brief.narration or len(usable)<4
            or not re.fullmatch(r'[请帮我做生成一条个款给来这商品的推荐种草视频短带货剪辑一下吧啊！。 ，,]*',brief.prompt.replace('多种吃法','').strip())
            or any(not words for words in usable.values())):
        return []
    name=product_name(keep)
    if not name:
        return []
    chosen=[]
    def take(pattern,role,line,query):
        for idx,words in usable.items():
            if idx in [row[0] for row in chosen] or not re.search(pattern,''.join(words[:3])):
                continue
            chosen.append((idx,role,line,query))
            return True
        return False
    # The information sheet supplies a name, never a visual.
    take('食材状态|口感脆嫩|夹起|筷子|入口清爽','成品提问','猜猜，这是什么菜？','成品近景')
    if not take('人工挑选|晾晒|原料|晒干|自然晾干','揭晓食材','它叫'+name+'。','原料特写'):
        return []
    if take('热炒|快炒|爆炒','热炒','趁热炒一盘。','热炒成品'):
        if '鸡蛋' in ''.join(usable[chosen[-1][0]]):
            idx,role,_,query=chosen[-1]
            chosen[-1]=(idx,role,'跟鸡蛋一起炒，',query)
    take('凉拌|凉菜','凉拌','或者拌个凉菜。','凉拌成品')
    take('煲汤|炖汤|做汤','汤菜','再来碗'+name+'汤。','一碗热汤')
    if len(chosen)<4 or chosen[0][1]!='成品提问':
        return []
    return chosen

def bind_recipe(result,rows,windows):
    """Keep facts local. Accept new narration only when it fits its assigned action."""
    edit=result['edit']
    approved=[]
    for i,(source,role,fallback,visual) in enumerate(rows):
        shot=edit.shots[i]
        line=shot.text.strip()
        keyword={'成品提问':'[？?]','揭晓食材':'【品名】','热炒':'炒','凉拌':'拌','汤菜':'汤'}[role]
        safe=bool(re.search(keyword,line) and len(line)<=12 and not re.search(
            r'元|斤|克|功效|免洗|泡发|无沙|第一|最|促销|优惠|[0-9]|镜头|画面|海报|商品|资料|确认|炒做成菜|也可以$|成品近景',line))
        approved.append(safe)
        shot.source=source
        shot.anchor=None
        shot.purpose=role
        shot.query=visual
        shot.poster=False
        shot.duration=2 if i<len(rows)-1 else 3
        shot.transition='cut'
        shot.effect='clean'
    # Treat the lines as one paragraph. Never mix fragments from conflicting scripts.
    if not all(approved):
        for shot,row in zip(edit.shots,rows):
            shot.text=row[2]
    result['match']=True
    return apply_windows(result,windows)

def apply_windows(result,windows):
    for i,shot in enumerate(result['edit'].shots):
        if shot.generated or shot.scene_prompt or shot.source not in windows:
            continue
        shot.framing=windows[shot.source]
        shot.poster=False
        shot.motion='push' if i%2 else 'pull'
    result['notes']=[s for s in result['notes'] if not s.startswith('自带文案的海报')]
    return result
