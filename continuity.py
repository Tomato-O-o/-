"""Find continuous recipe demonstrations before choosing isolated highlight shots."""
import re

from engine import np


def soup_goal(goal):
    return not re.search('(?:不要|不加|不放|不吃|无|忌).{0,3}蛋|炒面|拌面|凉面|干吃|不煮|火锅|素面|不做汤面|只看|不做饭|只展示',goal)


def recurring_table(features,margin):
    """Shortlist only. A similar serving at both ends must bracket a different preparation view."""
    from video_index import text_vectors
    table,pot,boil=text_vectors(['煎蛋热汤面','手把干面饼放进沸水锅','沸水中煮面条'])
    ends=features[:,[0,-1]]
    middle=features[:,1:-1]
    same=(ends[:,0]*ends[:,1]).sum(1)
    change=same-(middle*ends[:,1:]).sum(2).min(1)
    cooked=(ends@table*100).min(1)
    boiling=(middle@np.stack([pot,boil]).T*100).max((1,2))
    return ((same>.84)&(change>.12)&(cooked>40)&(boiling>39)&((margin>-2).sum(1)>=3))


def contiguous(frames):
    return all(a.index==b.index and abs(a.end-b.begin)<.12 for a,b in zip(frames,frames[1:]))


def check_recipe(shots):
    """Validate a single continuous pan-to-table run with both pictures and local captions."""
    from matching import similarities
    if len(shots)<8:
        return False
    scores=similarities(['筷子挑起一大束细面条','手把干面饼放进沸水锅','筷子在煮面锅里搅拌面条',
                         '碗底调料葱花辣椒','勺子往碗里倒热汤','把面条放进汤碗里','一碗放有煎蛋的汤面'],shots)
    for j in range(1,len(shots)-6):
        run=shots[j:j+7]
        if not contiguous(run) or sum(f.length for f in run)<10:
            continue
        if not (re.search('锅|煮',run[0].caption+run[1].caption)
                and re.search('调料|生抽|葱|香菜',run[2].caption)
                and re.search('汤|开水',run[3].caption) and '蛋' in run[5].caption):
            continue
        if any(scores[k,j+i]<threshold for i,(k,threshold) in enumerate(
                [(1,36),(2,39),(3,39),(4,37),(5,39),(6,39),(0,39)])):
            continue
        intro=next((f for i,f in enumerate(shots[:j]) if f.index==run[0].index
                    and scores[0,i]>40 and scores[6,i]>39),None)
        if intro is None:
            continue
        intro.usage='成品开场挑起热汤面'
        for f,label in zip(run,STAGES):
            f.usage=label
        shots[:]=[intro,*run]
        return True
    return False


STAGES=['干面入沸水','锅里拨散面条','调料入碗','舀汤入碗','捞面入汤','加一颗煎蛋','挑起热汤面收尾']


def recipe_sequence(goal,study,script,frames,original,seconds):
    from selling import Cut,RISK
    if not soup_goal(goal) or not 10<=seconds<=24:
        return []
    dry=next((i for i,f in enumerate(frames,1) if f.index<original and '干面条原貌' in f.usage),None)
    parts={f.usage:i for i,f in enumerate(frames,1) if f.index>=original}
    labels=['成品开场挑起热汤面','商品原貌',*STAGES]
    parts['商品原貌']=dry
    if not all(parts.get(key) for key in labels):
        return []
    ids=[parts[key] for key in labels]
    if not set(ids).intersection(study.proof):
        return []
    # Keep the director's usable lines on their own gestures, never carry a line to a different action.
    lines={c.id:c.line for c in script.shots}
    defaults=['早餐，来碗热汤面？','拿一团细面，','等水开了再下锅。','用筷子搅一搅。',
              '调个汤底。','浇上热汤，再把面捞进碗里。','','加个煎蛋，','趁热开吃吧！']
    if seconds<16:
        defaults=['早餐吃什么？','试试细面。','水开下面，拨散。','','调个碗底，','浇汤，捞面。','','加个蛋，开吃！','']
    cues=['早|热汤面','细面|干面','下锅|下面','拨散|煮熟','碗底|调味|葱花','(舀|浇).*捞','捞|入碗','蛋','开吃|开饭|趁热']
    result=[]
    for i,(key,n) in enumerate(zip(labels,ids)):
        line=lines.get(n,'')
        if (not defaults[i] or not 4<=len(line)<=len(defaults[i])+1 or not re.search(cues[i],line) or RISK.search(line)
                or re.search('清楚|画面|镜头|炒菜|答案是|[0-9]|劲道|不糊|分钟|不用|绝不|功效|保证|免洗|零添加',line)):
            line=defaults[i]
        result.append(Cut(id=n,role=key,line=line,seconds=2))
    script.prompt='成品开场，展示原商品。下锅后按原片顺序调碗底、加汤、捞面和加蛋，挑面收尾。'
    return result


def pace_recipe(shots,frames,ids):
    """Weight each action by usable footage. Pin the opening and the seasoning to the gesture."""
    if [s.purpose for s in shots]!=['成品开场挑起热汤面','商品原貌',*STAGES]:
        return False
    for i,(shot,n,target) in enumerate(zip(shots,ids,[2.25,1.65,2.3,1.55,1.55,2.1,1.55,1.4,2.3])):
        f=frames[n-1]
        shot.pace=round(24*min(target,f.length if f.anchor is not None else target))
        if f.anchor is not None:
            shot.anchor=f.anchor
            if i==4:
                shot.anchor=max(f.anchor,f.end-target/2-.12)
            shot.aim=[.5,.5]
    return True
