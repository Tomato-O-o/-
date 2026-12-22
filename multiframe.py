"""Local SigLIP2 evidence for time-aligned shots. No network calls."""
from functools import lru_cache
from engine import np
import fetch_siglip


@lru_cache(maxsize=2)
def session(kind):
    import matching  # loads bundled inference dependencies
    import onnxruntime as ort
    model=fetch_siglip.verified('onnx/'+kind+'_model_fp16.onnx')
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=4
    opts.inter_op_num_threads=1
    opts.enable_cpu_mem_arena=False
    return ort.InferenceSession(str(model),opts,providers=['CPUExecutionProvider'])


def normal(vectors):
    return vectors/np.maximum(np.linalg.norm(vectors,axis=-1,keepdims=True),1e-8)


def encode(frames):
    if not frames or len(frames)%3:
        raise ValueError('需要完整的片段采样帧')
    encoder=session('vision')
    results=[]
    for i in range(0,len(frames),3):
        batch=np.stack(frames[i:i+3]).astype('float32')/127.5-1
        values=encoder.run(['pooler_output'],{'pixel_values':np.ascontiguousarray(batch.transpose(0,3,1,2))})[0]
        results.append(normal(values))
    result=np.stack(results)
    if result.shape!=(len(frames)//3,3,768) or not np.isfinite(result).all():
        raise ValueError('多帧图像特征异常')
    return result


THINGS = {
    '锅':'a cooking pot or frying pan on the stove', '碗':'a bowl containing food',
    '菜刀':'a kitchen knife on a cutting board', '筷子':'chopsticks holding food',
    '锅铲':'a spatula in a wok', '勺子':'a spoon or ladle holding food',
    '杯子':'a cup or glass with a drink', '瓶子':'a beverage bottle or cooking oil bottle',
    '餐盘':'a plate of food on a table', '烤盘':'a baking tray filled with pastries',
    '鸡蛋':'chicken eggs or egg yolks', '肉':'pieces of meat, pork or beef',
    '鱼':'a fish for cooking', '虾':'shrimp or prawns', '面条':'noodles',
    '米饭':'cooked white rice', '辣椒':'chili peppers', '蔬菜':'vegetables',
    '水果':'fresh or dried fruit', '葱':'green onions', '白萝卜':'a white daikon radish',
    '黄油':'a yellow block of butter', '奶油':'whipped cream', '牛奶':'milk',
    '爆米花':'popcorn', '蛋挞':'egg custard tarts', '蛋糕':'a cake',
    '面包':'bread', '糕点':'a pastry with filling', '饼干':'cookies or biscuits',
    '黑豆':'black soybeans', '红枣':'dried red jujube dates', '花生':'peanuts',
    '核桃':'walnuts', '蓝莓':'blueberries', '腰果':'cashew nuts', '坚果':'nuts',
    '花椒':'sichuan peppercorns', '桂皮':'cinnamon sticks', '八角':'star anise',
    '香料':'a mixture of dried spices', '辣椒粉':'red chili powder',
    '茶叶':'loose tea leaves', '茶汤':'brewed tea in a cup', '粉末':'powdered ingredients',
    '食用油':'cooking oil', '酱料':'sauce', '包装':'a product package with printed label',
    '人物':'the face of a person', '衣服':'clothing being modeled', '背包':'a backpack',
    '鞋子':'shoes', '狗':'a dog', '猫':'a cat', '户外':'an outdoor scene',
    '裱花袋':'a piping bag for cake decoration', '电器':'a kitchen appliance',
    '厨房':'a kitchen counter', '砧板':'a cutting board', '手部':'hands holding an object',
}
VERBS = {
    '倒入':'pouring ingredients into a container', '舀起':'scooping food with a spoon',
    '夹起':'lifting food with chopsticks', '试吃':'a person taking a bite of food',
    '切开':'slicing food with a knife', '搅拌':'stirring a mixture with a spoon',
    '翻炒':'stir frying in a wok with a spatula', '掰开':'hands breaking food open in half',
    '沸腾':'bubbles boiling in a pot', '开盖':'a hand lifting the lid off a pot',
    '倒水':'pouring water into a glass', '倒油':'pouring cooking oil into a pan',
    '打蛋':'cracking eggs into a bowl', '煎蛋':'frying eggs in a pan',
    '炒蛋':'scrambling eggs in a pan', '切肉':'a knife slicing meat on a cutting board',
    '切菜':'chopping vegetables with a knife', '煮肉':'meat boiling in a pot of soup',
    '吃肉':'a person biting into a piece of meat','吃面':'a person eating noodles',
    '手持展示':'a hand holding up a product for display', '烘烤':'baking food in an oven',
    '裱花':'piping icing onto a pastry', '冲泡':'brewing tea with hot water',
    '穿搭':'a fashion model showing an outfit', '开袋':'opening a package',
}
VOCAB = {**THINGS, **VERBS}


@lru_cache(maxsize=1)
def language():
    return text_features(list(VOCAB.values()))


def text_features(descriptions):
    encoder=session('text')
    from tokenizers import Tokenizer
    tokenizer=Tokenizer.from_file(str(fetch_siglip.verified('tokenizer.json')))
    tokenizer.enable_padding(length=64,pad_id=0,pad_token='<pad>')
    tokenizer.enable_truncation(max_length=64)
    prompts=['this is a photo of '+description+'.' for description in descriptions]
    codes=tokenizer.encode_batch(prompts)
    outputs=[]
    for i in range(0,len(codes),8):
        ids=np.asarray([row.ids for row in codes[i:i+8]],dtype=np.int64)
        outputs.append(encoder.run(['pooler_output'],{'input_ids':ids})[0])
    return normal(np.concatenate(outputs))


def align(temporal):
    return normal(temporal.astype('float32')) @ language().T * 100


# Express each phrase relative to its usual response on the development clips.
REFERENCE=fetch_siglip.TARGET/'calibration.npz'


def calibrate(samples,path):
    text=language()
    raw=normal(samples.astype('float32')) @ text.T * 100
    np.savez(path,labels=list(VOCAB),text=text,mean=raw.mean((0,1)),
             deviation=raw.std((0,1)).clip(.9))


@lru_cache(maxsize=2)
def reference(path,stamp):
    with np.load(path,allow_pickle=False) as data:
        labels,text,mu,sd=(data[k] for k in ('labels','text','mean','deviation'))
    if (labels.tolist()!=list(VOCAB) or text.shape!=(len(labels),768)
            or mu.shape!=sd.shape or mu.shape!=(len(labels),)
            or not all(np.isfinite(a).all() for a in (text,mu,sd)) or np.min(sd)<=0):
        raise ValueError('多帧识别模型与词表不匹配')
    return text,mu,sd


REQUIRES={
    '切肉':('菜刀','肉'), '切菜':('菜刀','蔬菜'), '切开':('菜刀',),
    '吃肉':('人物','肉'), '吃面':('人物','面条'), '试吃':('人物',),
    '煎蛋':('锅','鸡蛋'), '打蛋':('鸡蛋',), '炒蛋':('锅','鸡蛋'),
    '煮肉':('锅','肉'), '沸腾':('锅',), '开盖':('锅',), '翻炒':('锅',),
    '夹起':('筷子',), '舀起':('勺子',), '倒油':('食用油',), '开袋':('包装',),
    '穿搭':('衣服',), '裱花':('裱花袋',), '冲泡':('杯子',),
}
EXCLUSIVE=[('黄油','鸡蛋','蛋挞','爆米花'),('核桃','腰果','花生','黑豆'),
           ('吃面','吃肉'),('切肉','切菜'),('煎蛋','炒蛋')]
SPECIFIC={'黄油','鸡蛋','蛋挞','爆米花','花椒','桂皮','八角','食用油','牛奶','奶油','黑豆','红枣'}
COMMON={'锅','碗','勺子','筷子','杯子','蔬菜','肉','人物','手部','烤盘'}


def fuse(clip,frames):
    """Count independent supporting frames. A single visual vote cannot create a label."""
    ranks={}
    support={}
    for name,values in frames.items():
        middle=sorted(values)[1]
        cn=clip.get(name)
        if cn is None:
            if middle<2.85:
                continue
            strength=middle
        else:
            strength=.52*min(4.,cn)+.48*middle
            limit=2.4 if name in SPECIFIC else 1.4 if name in COMMON else 1.5 if name in VERBS else 2.05
            if (middle<.85 or cn<.8 or strength<limit
                    or name in SPECIFIC and min(middle,cn)<1.85):
                continue
        ranks[name]=strength
        support[name]=sum(float(x)>=.45 for x in values)
    for family in EXCLUSIVE:
        candidates=sorted((name for name in family if name in ranks),key=ranks.get,reverse=True)
        if len(candidates)>1:
            uncertain=ranks[candidates[0]]-ranks[candidates[1]]<.25
            for name in candidates[0 if uncertain else 1:]:
                del ranks[name]
    names=sorted(ranks,key=lambda name:-ranks[name])
    objects=[name for name in names if name in THINGS][:4]
    actions=[name for name in names if name in VERBS and
             all(x in objects for x in REQUIRES.get(name,()))][:2]
    if '倒入' not in actions and any(name in actions for name in ('倒水','倒油')):
        actions.append('倒入')
        support['倒入']=max(support[name] for name in actions if name in ('倒水','倒油'))
    return dict(objects=objects,actions=actions,multi=True,
                support={name:support[name] for name in objects+actions})


def refine(row, clip, frames, cn, en):
    """Add independently supported probes and recover compound actions lost to top-k."""
    import scene_lexicon as lex
    objects,actions,support = row['objects'],row['actions'],row['support']
    def add(name, votes, target):
        if name not in target and len(target)<(6 if target is objects else 4):
            target.append(name)
            support[name]=sum(float(v)>=.45 for v in votes)

    candidates=[]
    for name,left,right in zip(lex.PROBES,cn,en.T,strict=True):
        middle=sorted(right)[1]
        floor=2.55 if name in lex.OBJECTS else 2.25
        if name=='腌制':
            if not ('肉' in objects or min(clip['肉'],sorted(frames['肉'])[1])>=.95 or
                    '鸡翅' in objects):
                continue
            floor=1.9
        if min(left,middle)>=1.55 and (left+middle)*.5>=floor:
            candidates.append((name,float(left+middle),right))
    for name,_,votes in sorted(candidates,key=lambda item:-item[1]):
        if name in ('包装袋','包装盒') and ('包装袋' in objects or '包装盒' in objects):
            continue
        if name=='打发' and '打蛋器' not in objects and not any(v[0]=='打蛋器' for v in candidates):
            continue
        add(name,votes,objects if name in lex.OBJECTS else actions)

    def paired(name, low, high):
        return clip[name]>=low and sorted(frames[name])[1]>=high

    # A close-up may show only a mouth. Still require separate evidence for a person.
    if paired('试吃',1.,2.2) and sorted(frames['人物'])[1]>=1.:
        add('人物',frames['人物'],objects)
        if '人物' in objects:
            add('试吃',frames['试吃'],actions)
    if paired('翻炒',1.25,2.) and paired('锅',.35,1.25):
        add('锅',frames['锅'],objects)
        if '锅' in objects:
            add('翻炒',frames['翻炒'],actions)
    if '打发' in actions and '打蛋器' in objects:
        add('搅拌',next(v[2] for v in candidates if v[0]=='打发'),actions)
    return row


def classify(features,temporal,detailed=False):
    import scene_tags
    if temporal.shape!=(len(features),3,768) or not np.isfinite(temporal).all():
        raise ValueError('片段和多帧特征未对齐')
    text,mu,sd=reference(REFERENCE,REFERENCE.stat().st_mtime_ns)
    raw=normal(temporal.astype('float32')) @ text.T * 100
    z=(raw-mu)/sd
    clip=scene_tags.scores(features)
    if detailed:
        import scene_lexicon
        cn,en=scene_lexicon.scores(features,temporal)
    result=[]
    for i,values in enumerate(z):
        local={name:float(row[i]) for name,row in clip.items()}
        frames=dict(zip(VOCAB,values.T.tolist(),strict=True))
        row=fuse(local,frames)
        if detailed:
            refine(row,local,frames,cn[i],en[i])
            row['detailed']=True
        result.append(row)
    return result


