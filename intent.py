"""Shared parsing of product constraints and instructions for local planning."""
from functools import lru_cache
import re
import unicodedata

SKU = re.compile(r'(?:货号|款号|商品编号|(?<![A-Za-z])sku)\s*(?:为|是|[:：=])?\s*([A-Za-z0-9][A-Za-z0-9_.\-/]*|[\u4e00-\u9fff]+[\w.-]*)',re.I)
STRICT = re.compile(r'(?:只|仅|必须|限定|严格|一定要)[^，,。；;\n]{0,12}同款|不要同类|禁止同类|不接受同类')
LICENSE = re.compile(r'(?:只|仅|必须|限定)[^，,。；;\n]{0,8}(?:已授权|有使用权|有授权)')
DENIED = re.compile(r'未授权|未获授权|授权到期|授权过期|取消授权|撤销授权|禁止使用|不可用|禁用')
NEG = re.compile(r'不允许|不需要|不能|不要|不用|不许|不想|不可以|禁止|去掉|别|排除|避免|取消|不含|不加|不放|不带|无(?=蛋|鸡蛋|辣椒|配料)')
OBJECTS = {
    '鸡蛋':r'鸡蛋|煎蛋|炒蛋|荷包蛋|蛋黄|蛋液|打蛋|蛋白|煮蛋|(?<![笨坏皮])蛋(?!糕|白粉|卷|挞|撻|塔)',
    '黄油':'黄油','奶油':'奶油','蓝莓':'蓝莓','糖浆':'糖浆|焦糖','烤盘':'烤盘','裱花袋':'裱花袋','蛋挞':'蛋挞|蛋撻|蛋塔','碗':'碗','锅':'锅','辣椒':'辣椒|青椒|红椒|辣味|放辣|加辣','肉':'肉末|肉馅|肉片|猪肉|牛肉|羊肉|鸡肉|肉丝|放肉|加肉|肉块|熟肉|生肉|(?:不要|不吃|不含|不用|不带|排除)肉(?!桂)',
    '葱':'葱','面条':'面条|挂面|拉面|吃面','牛奶':'牛奶|奶粉','花生':'花生','核桃':'核桃',
    '八角':'八角|大料','桂皮':'桂皮|肉桂','花椒':'花椒','调料':'调料|香料|调味料',
    '白萝卜':'白萝卜','料包':'料包','菜刀':'菜刀',
    '黑豆':'黑豆','红枣':'红枣','包装':'包装|外盒','人物':'人物|人脸|露脸|真人|出镜',
    '手部':'手部|手指|人手','杯子':'杯子|水杯','筷子':'筷子','勺子':'勺子|汤勺',
    '爆米花':'爆米花','衣服':'衣服|服装','瓶子':'瓶子|瓶装','食用油':'食用油|倒油',
    '水果':'水果','蔬菜':'蔬菜','米饭':'米饭|白饭','餐盘':'餐盘|盘子',
}
ACTIONS = {
    '切肉':'切肉|切牛肉|切羊肉','煮肉':'煮肉|炖肉|煮牛肉|煮羊肉','吃肉':'吃肉|啃骨头',
    '吃面':'吃面','盛汤':'盛汤|舀汤','切菜':'切菜','调料展示':'展示调料|调料展示|香料展示',
    '煎蛋':'煎蛋|荷包蛋|煎鸡蛋','打蛋':'磕蛋|打蛋|打散鸡蛋|搅打蛋液|打鸡蛋|打入鸡蛋',
    '炒蛋':'炒蛋|鸡蛋炒|炒鸡蛋','切葱':'切葱|葱花','热锅':'热锅|锅烧热',
    '洗菜':'清洗蔬菜|洗菜','盛饭':'盛饭|拌饭','倒水':'倒水|加水',
    '装碗':'装碗|盛入碗|盛到碗|装进碗','倒油':'倒油|倒入食用油','翻炒':'翻炒|炒菜',
    '搅拌':'搅拌|搅匀','开袋':'开袋|拆袋|打开包装','试吃':'试吃|品尝',
    '倒入':'倒入|倒进','夹起':'夹起|挑起','挤奶油':'挤奶油','裱花':'裱花','打发':'打发','翻拌':'翻拌','黄油下锅':'黄油下锅','开盖':'开盖|揭盖|揭开锅盖',
    '掰开':'掰开|掰断','穿搭':'穿搭|上身','冲泡':'冲泡','切开':'切开|切片',
}


def item_target(goal):
    normalized = unicodedata.normalize('NFKC', goal)
    item_ids = re.findall(r'商品\s*ID\s*(?:为|是|[:=])?\s*([1-9][0-9]{7,18})(?![0-9])', normalized, re.I)
    if len(set(item_ids)) > 1 or len(item_ids) != len(re.findall(r'商品\s*ID', normalized, re.I)):
        raise ValueError('请只指定一个完整的数字商品 ID。')
    return item_ids[0] if item_ids else ''


def sku(goal):
    normalized=unicodedata.normalize('NFKC',goal)
    matches={m.rstrip('.').casefold() for m in SKU.findall(normalized)}
    item = item_target(goal)
    if item:
        matches.add(item)
    if len(matches)>1:
        raise ValueError('检测到多个目标货号，请一次指定一个。')
    return next(iter(matches),'')


def same(value,expected):
    return unicodedata.normalize('NFKC',value).strip().casefold()==expected


def strict(goal):
    return bool(STRICT.search(goal) or sku(goal))


def clauses(goal):
    # Stop negation at clause boundaries and explicit changes of direction.
    for part in re.split(r'[，,。；;！!？?\n]|但(?:是)?|改成|改用|换成|只要|然后|接着',goal):
        m=NEG.search(part)
        if not m:
            yield False,part
        else:
            yield False,part[:m.start()]
            yield True,part[m.start():]


@lru_cache(maxsize=256)
def restrictions(goal):
    denied=set()
    for negative,part in clauses(goal):
        if not negative:
            continue
        objects={k for k,pattern in OBJECTS.items() if re.search(pattern,part)}
        actions={k for k,pattern in ACTIONS.items() if re.search(pattern,part)}
        if re.search('步骤|过程|动作',part) and actions:
            objects.clear()
        denied.update(objects|actions)
    return frozenset(denied)


def requested(action,goal):
    if action in restrictions(goal):
        return False
    pattern=ACTIONS.get(action,re.escape(action))
    for negative,part in clauses(goal):
        if negative or not re.search(pattern,part):
            continue
        if not any(re.search(OBJECTS[k],action) for k in restrictions(goal) if k in OBJECTS):
            return True
    return False


def violates(goal,labels,words=''):
    for item in sorted(restrictions(goal)):
        pattern=OBJECTS.get(item) or ACTIONS.get(item) or re.escape(item)
        if item in labels or re.search(pattern,words):
            return item
    return ''


def verify_group(goal,groups):
    target=sku(goal)
    required=strict(goal)
    if required and (not groups or '' in groups or len(groups)!=1 or
                     target and not same(next(iter(groups)),target)):
        raise ValueError('没有符合目标货号或仅同款要求的已授权同款素材，请核对商品编号。')

