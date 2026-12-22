"""Local category and action estimates. No SKU or brand inference."""
import re
from functools import lru_cache
from engine import np

GROUPS={
    '米面主食':'面条 米粉 馒头 面食 大米 小米 杂粮',
    '豆类与干货':'黑豆 豆类 地皮菜 海带 蘑菇',
    '坚果与果干':'花生 核桃 红枣 坚果 芝麻 果干 甘草金桔',
    '果蔬生鲜':'鸡蛋 蛋黄 卤蛋 皮蛋 鹌鹑蛋 咸蛋黄 蔬菜 水果 鱼虾 肉食 腊肠 腊肉',
    '粮油调味':'辣椒 酱料 调料 食用油 黄油',
    '冲饮茶饮':'茶饮 豆浆 冲调 粉末 饮料',
    '零食糕点':'糖果 糕点 蛋糕 蛋挞 蛋黄酥 爆米花',
    '家常菜':'西红柿炒蛋 煎蛋 炒蛋 炖煮 主菜',
    '日用百货':'服装 洗护 家居 日用 杯具 茶具 餐具 护肤品 收纳 鞋靴 箱包',
    '场景与展示':'包装 原料 人物 户外 商品标识'}
PARENT={name:group for group,words in GROUPS.items() for name in words.split()}
MOVES={
    '外观展示':'纯色背景中独立展示商品的外观','结构细节':'商品的提手盖子和局部结构细节',
    '商标特写':'商品表面英文字母商标特写','人物出镜':'人物面对镜头讲解商品','手持展示':'手里拿着商品向镜头展示',
    '食材特写':'一堆食材纹理细节特写','锅中翻炒':'锅铲在炒锅里翻炒菜肴',
    '下锅煮沸':'煮锅里的食物正在水中煮沸','筷子夹起':'筷子夹起食物或挑起面条',
    '勺子舀起':'勺子舀起食物特写','液体倒入':'液体成股倒进杯子或碗里',
    '开袋展示':'用手打开包装袋取出商品','试吃':'一个人张嘴吃东西',
    '装盘成品':'盘子或碗里摆好的成品菜肴','掰开展示':'手指将食物掰成两半',
    '生产加工':'工厂生产线机器加工车间','户外采摘':'田野里种植或采摘植物'}
NOODLE=['干挂面一把黄色的细鸡蛋面条','锅里煮沸的黄色面条','碗里的炒面细面条',
        '筷子挑起一大束细面条','面条','干面条一捆黄色细面条特写']
OTHER=['凉粉米线粉丝','螺蛳粉','红薯粉','意大利面条','饺子馄饨','面条调料辣椒酱',
       '绿色蔬菜面条','黑色荞麦面','擀面皮']

@lru_cache(maxsize=1)
def vectors():
    from video_index import LABELS,text_vectors
    keys=list(LABELS)
    matrix=text_vectors(list(LABELS.values())+list(MOVES.values())+NOODLE+OTHER)
    n=len(keys)
    m=n+len(MOVES)
    return keys,matrix[:n],matrix[n:m],matrix[m:m+len(NOODLE)],matrix[m+len(NOODLE):]

def classify(rows,features,reference=None):
    keys,classes,actions,noodle,others=vectors()
    raw=features@classes.T*100
    # Reduce the preference for labels that score highly on nearly every product.
    def calibrate(matrix,embeddings):
        if reference is not None and len(reference)<12:
            # A first upload has no population to normalize against.
            return (matrix-matrix.mean(axis=2,keepdims=True))/np.maximum(matrix.std(axis=2,keepdims=True),1.0)
        base=matrix if reference is None else reference@embeddings.T*100
        return (matrix-base.mean(axis=(0,1)))/np.maximum(base.std(axis=(0,1)),1.0)
    z=calibrate(raw,classes)
    votes=.63*z.mean(1)+.37*z.max(1)
    # Require independent product evidence for visually ambiguous cooking scenes.
    if '爆米花' in keys:
        votes[:,keys.index('爆米花')]=-np.inf
    move_raw=features@actions.T*100
    move_scores=calibrate(move_raw,actions)
    ns=(features@noodle.T*100).max(axis=2)
    gap=ns-(features@others.T*100).max(axis=2)
    for i,row in enumerate(rows):
        k=int(votes[i].argmax())
        label=keys[k] if votes[i,k]>=1.05 else '待确认'
        if (ns[i].max()>41 and (ns[i]>=39).sum()>=2 and
                (gap[i]>.1).sum()>=2 and votes[i,keys.index('面条')]>=1.05):
            label='面条'
            k=keys.index(label)
        if reference is not None and (raw[i,:,k].max()<35 or label=='其他'):
            label='待确认'
        if label!='待确认' and (np.partition(votes[i],-2)[-2]>votes[i,k]-.10
                                or (z[i,:,k]>=1.).sum()<min(2,len(z[i]))):
            label='待确认'
        row['category']=label
        row['group']=PARENT.get(label,'待确认')
        row['cover']=int(raw[i,:,k].argmax())%row['samples']
        points=[]
        for j,t in enumerate(row['times']):
            idx=int(move_scores[i,j].argmax())
            move=list(MOVES)[idx] if move_scores[i,j,idx]>=1.25 else ''
            if reference is not None and (move_raw[i,j,idx]<38 or
                    (points and points[-1]['action']==move and t-points[-1]['time']<5)):
                continue
            if move:
                points.append({'time':t,'action':move})
        row['points']=points
        row['actions']=list(dict.fromkeys(p['action'] for p in points))
        row['visual']=' · '.join([label]+row['actions'][:3])

    refine_products(rows,features)


@lru_cache(maxsize=1)
def product_vectors():
    from video_index import text_vectors
    return text_vectors(['爆米花','在炒锅里自制爆米花玉米粒爆开锅盖','一堆圆球爆米花零食',
                         '玉米粥玉米糊','黄豆鹰嘴豆','炒鸡蛋','剥壳的核桃仁','玉米粉玉米碴','黄油烘焙'])


@lru_cache(maxsize=1)
def dessert_vectors():
    from video_index import text_vectors
    return text_vectors(['葡式蛋挞酥皮蛋挞','烤盘上金黄色的蛋挞点心','奶油水果蛋挞挞皮',
                         '地皮菜地木耳干货食材','奶油蛋糕甜点烘焙','饼干面包','鸡蛋炒菜','披萨比萨',
                         '中式酥饼月饼','烙饼南瓜饼','坚果果干','烤红薯','煎鸡蛋荷包蛋','水果切片'])


@lru_cache(maxsize=1)
def cake_vectors():
    from video_index import text_vectors
    return text_vectors(['蛋糕','奶油生日蛋糕','切开的水果夹层蛋糕','奶油蛋糕甜点烘焙',
                         '奶油水果蛋挞挞皮','面包奶油泡芙','糕点饼干','慕斯布丁甜品',
                         '蛋糕粉','蛋糕模具','水果切片','果酱','中式酥饼月饼','鸡蛋炒菜'])


def cake_views(features):
    raw=features@cake_vectors().T*100
    detail=raw[...,1:4].max(-1)
    # Require both the plain noun and a concrete view to beat similar desserts.
    return (raw[...,0]>=38)&(detail>=41)&(detail-raw[...,4:].max(-1)>=1.)


def refine_products(rows,features):
    # Per-prompt CLIP means and standard deviations measured on 946 source videos.
    # Fixed calibration keeps a single upload comparable with the full catalogue.
    if not rows:
        return
    # Only apply the auxiliary prompt bank to embeddings from the local encoder.
    use_extra=features.shape[-1]==512
    if use_extra:
        cake=cake_views(features)
        sweet=features@dessert_vectors().T*100
        match=sweet[:,:,:3].max(2)
        gap=match-sweet[:,:,3:].max(2)
    raw=features@product_vectors().T*100
    z=(raw-[30.5,36.8,29.1,35.9,32.2,30.3,32.1,33.9,33.2])/[2.8,3.3,3.6,3.1,3.2,2.9,3.5,2.9,2.9]
    evidence=z[:,:,:3].max(2)
    margin=evidence-z[:,:,3:].max(2)
    scores=.5*evidence.mean(1)+.5*evidence.max(1)+.3*margin.mean(1)
    for i,row in enumerate(rows):
        if row.get('reviewed') or row.get('categorySource') in ('画面文字','已有标签','文件名线索'):
            continue
        # Require the plain product description as well as multiple views.
        if use_extra and ((match[i]>=41)&(gap[i]>=1.2)).sum()>=2 and (sweet[i,:,0]>=42).sum()>=2 and match[i].max()>=45 and gap[i].mean()>0:
            row.update(category='蛋挞',group=PARENT['蛋挞'],categorySource='多帧画面识别',
                       visual=' · '.join(['蛋挞',*row.get('actions',[])[:3]]),
                       cover=int(match[i].argmax())%max(1,row.get('samples',4)))
            continue
        if use_extra and cake[i].sum()>=2:
            row.update(category='蛋糕',group=PARENT['蛋糕'],categorySource='多帧画面识别',
                       visual=' · '.join(['蛋糕',*row.get('actions',[])[:3]]),
                       cover=int(cake[i].argmax())%max(1,row.get('samples',4)))
            continue
        if scores[i]>=3.1 and margin[i].max()>=.8 and (evidence[i]>=2.4).sum()>=2:
            row.update(category='爆米花',group=PARENT['爆米花'],categorySource='多帧画面识别',
                       visual=' · '.join(['爆米花',*row.get('actions',[])[:3]]),
                       cover=int(evidence[i].argmax())%max(1,row.get('samples',4)))


def detect(prompt,evidence,frames):
    """Use explicit category, then corroborated local OCR or several consistent views."""
    from video_index import ALIASES
    from matching import similarities
    def names(text):
        return {k for k,p in ALIASES.items() if re.search(p,text)}
    explicit=names(prompt)
    matches=[names(''.join(words)) for words in evidence.values() if words]
    repeated={k for k in ALIASES if sum(k in m for m in matches)>=2}
    if len(explicit)>1 or len(repeated)>1 or (explicit and repeated and explicit!=repeated):
        return None,None
    keys,matrix,_,noodle,_=vectors()
    samples=[f for f in frames if f.anchor is None]
    if not samples:
        samples=frames[:8]
    if not samples:
        return None,None
    embeddings=np.concatenate([similarities(['商品'],samples[i:i+4],features=True)[1]
                               for i in range(0,len(samples),4)])
    scores=embeddings@matrix.T*100
    j=keys.index('面条')
    scores[:,j]=np.maximum(scores[:,j],(embeddings@noodle.T*100).max(axis=1)-1)
    guess=explicit or repeated
    if not guess:
        votes=[keys[int(row.argmax())] for row in scores if row.max()>=39]
        guess={k for k in ALIASES if votes.count(k)>=max(2,len(samples)*.45)}
        if len(samples)==1 and scores.max()>=43 and np.sort(scores[0])[-2]+2<scores.max():
            guess={keys[int(scores.argmax())]} & ALIASES.keys()
    if len(guess)!=1:
        return None,None
    key=next(iter(guess))
    mask=scores[:,keys.index(key)]>=scores.max(1)-2.5
    if not mask.any() and not repeated and not (explicit and key in ('腊肠','腊肉') and scores[:,keys.index(key)].max()>=35):
        return None,None
    return key,embeddings[mask] if mask.any() else embeddings

def related(category,refs,limit,*,prefer_recipe=False):
    import library
    rows,features=library.video_pool()
    if not rows or not category or limit<=0:
        return []
    keys,classes,_,noodle,others=vectors()
    recurring=np.zeros(len(features),dtype=bool)
    if category=='面条':
        scores=(features@noodle.T*100).max(2)
        margin=scores-(features@others.T*100).max(2)
        eligible=(margin>0).sum(1)>=3
        if prefer_recipe:
            from continuity import recurring_table
            recurring=recurring_table(features,margin)
        scores=scores+.55*np.clip(margin,-6,4)
    else:
        scores=features@classes[keys.index(category)]*100
        eligible=(scores>=37).sum(1)>=2
    similarity=(features@refs.T*100).max(2)
    combined=scores+.30*similarity
    rank=.62*combined.max(1)+.38*combined.mean(1)
    candidates=[]
    for item in rows.values():
        n=item['offset']
        reviewed=item.get('reviewed') and item.get('category')==category
        if not (eligible[n] or recurring[n] or reviewed) or item.get('category')!=category or similarity[n].max()<60:
            continue
        try:
            info=library.entry(item['id'])
            if re.search('同款[:：]|不补镜|禁用|未授权|禁止使用|不可用|授权到期',info['tags']):
                continue
            library.source(item['id'])
        except ValueError:
            continue
        if recurring[n]:
            info=dict(info,verify_recipe=True)
        candidates.append((float(rank[n])+20*int(recurring[n]),info))
    return [item for _,item in sorted(candidates,key=lambda pair:-pair[0])[:limit]]

def keep_actions(frames,category):
    """Limit category B-roll to moving usage details; no packs, brands or factory shots."""
    from matching import similarities
    if not frames:
        return []
    blocked=['包装袋商品广告','商品生产工厂流水线工人','镜头前人物的脸','品牌标签大字标志']
    if category=='面条':
        actions=['筷子挑起一大束煮好的细面条','沸水锅里下面条','锅里煮沸的黄色面条','炒面拌面成品','一碗热汤面']
        blocked+=['干的金黄色盘成一团的挂面','装在盒子里的干面条','绿色蔬菜面条','饺子宽粉米线']
    else:
        actions=[category+text for text in ('食材局部特写','下锅烹饪','手上展示','装盘成品')]
    if category=='腊肠':
        actions=['煲仔饭上铺着腊肠切片','用勺子舀起腊肠饭','腊肠入菜翻炒']
        blocked+=['烤肠或热狗','整根香肠和塑料包装','悬挂晾晒的腊肠']
    scores=similarities(actions+blocked,frames)
    taken=[]
    for i,f in enumerate(frames):
        a=int(scores[:len(actions),i].argmax())
        if (f.action.strength<.14 or scores[a,i]<35 or scores[a,i]<scores[len(actions):,i].max()
                or re.search('工厂|生产线|品牌|旗舰店|抢购|下单|优惠|元一|厂家直销',f.caption)):
            continue
        f.usage=actions[a]
        if f.safe_top:
            f.safe_top=max(f.safe_top,.20)
        taken.append(f)
    return taken

def noodle_photos(frames,windows,original):
    """Keep a clear product view, separate dry noodles from dishes and discount empty boards."""
    from dataclasses import replace
    from engine import cv2
    from matching import similarities
    from planner import Framing
    pictures=[f for f in frames if f.index<original and f.anchor is None]
    if not pictures:
        return frames
    queries=['一团整齐的干挂面，细面条特写','干面条盘成的面饼','锅里煮着面条',
             '盘中的炒面','碗里的汤面','空白木案板撒面粉','木板桌面纹理特写','多张食物照片上下拼贴的海报']
    views=[]
    for f in pictures:
        views.extend([f,replace(f,pixels=cv2.resize(f.pixels[:112],(224,224))),
                      replace(f,pixels=cv2.resize(f.pixels[112:],(224,224)))])
    scores=similarities(queries,views)
    dry=[]
    skip=set()
    for i,f in enumerate(pictures):
        full,upper,lower=scores[:,3*i:3*i+3].T
        raw=max(full[:2])
        if full[7]>=max(full[:5])-1 and full[7]>=37:
            skip.add(f.index)
        elif raw>=40 and raw>max(full[2:5])+2 and upper[:2].max()>max(upper[5:7])+2:
            board=max(lower[5:7])
            dry.append((float(raw+.35*full[1]-.38*board),f))
            f.usage='干面条原貌，未烹饪'
            if board>=40 and board>=max(lower[:2])-1:
                box=windows.get(f.index,Framing(top=0,bottom=1))
                height=box.bottom-box.top
                if height>=.34:
                    windows[f.index]=box.model_copy(update={'bottom':box.top+height*.55})
        elif max(full[2:5])>=38:
            f.usage=queries[int(full[2:5].argmax())+2]+'（静态）'
    if dry:
        _,best=max(dry,key=lambda pair:pair[0])
        skip.update(f.index for _,f in dry if f is not best)
    if len(skip)==len(pictures):
        return frames
    return [f for f in frames if f.index not in skip]

def soup_sequence(goal,study,script,frames,original,seconds):
    """Repair a fragmented soup demo only when its distinct gestures are available."""
    from matching import similarities
    from selling import Cut
    from continuity import contiguous,soup_goal
    if not soup_goal(goal):
        return []
    # Prefer one adjacent pair for the pan and one for the serving. The plated
    # result can open the story, but the egg should enter the bowl only once.
    if 6<=seconds<=10 and '汤面' in study.benefit+study.problem+study.product:
        dry=next((i for i,f in enumerate(frames,1) if f.index<original
                  and '干面条原貌' in getattr(f,'usage','')),None)
        clips_in_order=[(i,f) for i,f in enumerate(frames,1) if f.index>=original]
        for k in range(len(clips_in_order)-4):
            window=clips_in_order[k:k+5]
            shot_ids=[i for i,_ in window]
            bowl,lift,drop,boil,egg=[f for _,f in window]
            if (not dry or '热汤面' not in bowl.usage or '挑起' not in lift.usage
                    or '锅里' not in drop.usage or '锅里' not in boil.usage or '热汤面' not in egg.usage
                    or not contiguous([bowl,lift]) or not contiguous([drop,boil,egg])
                    or lift.index!=drop.index or drop.begin-lift.end>3 or '蛋' not in egg.caption
                    or not set(study.proof).intersection([dry,*shot_ids])):
                continue
            a,b,c,d,e=shot_ids
            script.prompt='先看成品，认清干面，再按下锅、拨散、配蛋、挑面剪辑。'
            steps=[(a,'热汤面开场','早餐吃什么？'),(dry,'商品原貌','试试这款细面。'),
                   (c,'面条入锅','水开下面，轻轻拨散。'),(d,'锅中拨散',''),
                   (e,'配蛋','配个煎蛋，'),(b,'挑面收尾','开吃啦！')]
            return [Cut(id=i,role=r,line=line,seconds=2 if i==dry else 1) for i,r,line in steps]
    intent=re.sub(r'\d+\s*秒|(?:16|9|1|3)\s*[:：]\s*(?:9|16|1|4)|横屏|竖屏|方形','',goal)
    if (not 8<=seconds<=18 or '汤面' not in study.benefit+study.problem
            or not re.fullmatch(r'[请帮我做生成一条个款给来这商品的推荐种草视频短带货剪辑一下吧啊！。 ，,面条细早餐热汤]*',intent.strip())
            or not (sum(0<len(c.line)<=3 for c in script.shots)>=3
                    or any(re.search('答案是|炒菜|成品清楚|这份食材|装盘效果',c.line) for c in script.shots)
                    or script.shots[-1].id<=len(frames) and script.shots[-1].id>0
                    and frames[script.shots[-1].id-1].anchor is None)):
        return []
    def clips(term):
        return [i for i,f in enumerate(frames,1) if f.index>=original and term in f.usage]
    pot=clips('锅里')
    pair=next(((a,b) for a,b in zip(pot,pot[1:]) if
               abs(frames[a-1].end-frames[b-1].begin)<.12),None)
    lifts=clips('挑起')
    bowls=clips('热汤面')
    if not pair or len(lifts)<2 or len(bowls)<3:
        return []
    scores=similarities(['生的细面条整齐地盘成团特写','锅里的面条','装盘的炒面','汤面里面有一颗煎鸡蛋'],frames)
    dry=[i for i,f in enumerate(frames,1) if f.index<original and f.anchor is None
         and scores[0,i-1]>=40 and scores[0,i-1]>max(scores[1:,i-1])+2]
    if not dry:
        return []
    product=max(dry,key=lambda i:scores[0,i-1]-max(scores[1:,i-1]))
    egg=max(bowls,key=lambda i:scores[3,i-1])
    if scores[3,egg-1]<43 or scores[3,egg-1]<max(scores[:3,egg-1])+3:
        return []
    others=[i for i in bowls if i!=egg]
    first,second=pair
    steps=[(lifts[0],'挑面开场','早上吃什么？',2),(product,'商品原貌','试试这款细面。',2),
           (first,'面条入锅','水开下面，轻轻拨散。',1),(second,'锅中煮开','',1),
           (others[-1],'盛碗','再配个煎蛋。',1),(egg,'加蛋','',1),
           (others[0],'热汤面特写','一口面，一口热汤。',1),(lifts[-1],'挑面收尾','',2)]
    if not set(study.proof).intersection(i for i,*_ in steps):
        return []
    script.prompt='用挑面动作开场，回到原商品，连剪下锅、拨散、配蛋和挑面。同类用法示意。'
    return [Cut(id=i,role=r,line=line,seconds=t) for i,r,line,t in steps]

def ensure_mix(cuts,items,study,original,seconds):
    """Retain the user's product and use related media only as cutaways."""
    from selling import Cut
    base=[i for i,row in items.items() if row[0]<=original]
    footage=[i for i,row in items.items() if row[0]>original]
    if not base or not footage:
        return cuts
    if not any(c.id in base for c in cuts):
        primary=next((i for i in study.proof if i in base),base[0])
        cuts.insert(1,Cut(id=primary,role='原商品展示',line='',seconds=2))
    if not any(c.id in footage for c in cuts):
        cuts.insert(min(2,len(cuts)),Cut(id=footage[0],role='食用场景示意',line='',seconds=1))
    while len(cuts)>min(seconds,20):
        for j in range(len(cuts)-1,-1,-1):
            keep=[c.id for n,c in enumerate(cuts) if n!=j]
            if set(keep)&set(base) and set(keep)&set(footage) and set(keep)&set(study.proof):
                cuts.pop(j)
                break
        else:
            break
    return cuts
