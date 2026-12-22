"""Extra object and action probes. Keep the legacy SigLIP vocabulary immutable."""
from functools import lru_cache
from engine import np
import fetch_siglip

OBJECTS = {
    '包装袋': ('食品塑料袋包装袋', 'a plastic food pouch or bag held in a hand'),
    '包装盒': ('印字的商品外包装纸盒', 'a cardboard product box with printed graphics'),
    '玻璃罐': ('装食物的玻璃罐子', 'a glass jar of food'),
    '打蛋器': ('手持打蛋器搅拌奶油', 'a whisk or mixer beating ingredients'),
    '滤网': ('不锈钢漏勺滤网', 'a wire mesh strainer'),
    '烤箱': ('打开烤箱放入烤盘', 'a kitchen oven and baking rack'),
    '鸡翅': ('鸡翅鸡翅中', 'chicken wings'),
    '柠檬': ('切开的黄色柠檬片', 'yellow lemon slices or wedges'),
    '番茄': ('鲜红的西红柿', 'fresh red tomatoes'),
    '土豆': ('土豆块土豆片马铃薯', 'sliced potatoes'),
    '黄瓜': ('绿色黄瓜切片', 'a sliced cucumber'),
    '豆腐': ('嫩豆腐块', 'cubes of tofu'),
    '大蒜': ('大蒜蒜瓣蒜末', 'garlic cloves or minced garlic'),
    '生姜': ('生姜块姜片', 'ginger root or slices'),
    '草莓': ('红色新鲜草莓', 'fresh strawberries'),
    '玉米': ('黄色的玉米粒或玉米棒', 'yellow corn kernels or corn on the cob'),
    '巧克力': ('深色巧克力块', 'pieces of chocolate'),
    '纸巾': ('抽出一张白色纸巾', 'white tissues in a dispenser'),
    '毛巾': ('毛巾浴巾', 'a soft towel'),
}
ACTIONS = {
    '腌制': ('用手把生肉和调料抓匀腌制', 'raw meat being mixed with seasoning in a bowl to marinate'),
    '撒料': ('把调料粉撒到食物上', 'sprinkling powdered seasoning onto food'),
    '淋酱': ('将酱汁淋在菜上', 'drizzling sauce over food'),
    '打发': ('用打蛋器搅打奶油', 'whisking cream in a bowl with a mixer'),
    '揉面': ('双手揉面团', 'kneading dough by hand'),
    '清洗': ('用流水冲洗食材', 'rinsing food under running water'),
    '剥皮': ('用手剥去外皮', 'peeling off a fruit skin by hand'),
    '拆箱': ('用手打开快递纸箱', 'unboxing a cardboard shipping box'),
    '擦拭': ('用布擦拭桌面', 'wiping a surface with a cloth'),
}
PROBES = {**OBJECTS, **ACTIONS}
FILE = fetch_siglip.TARGET / 'scene-probes-v2.npz'


def calibrate(clip, temporal, target=FILE):
    """Fit response scales from unlabeled local features, never from benchmark judgments."""
    import multiframe
    from video_index import text_vectors
    cn, en = zip(*PROBES.values())
    params = {}
    for lang, frames, text in [('cn', clip, text_vectors(list(cn))),
                               ('en', temporal, multiframe.text_features(list(en)))]:
        raw = multiframe.normal(frames.astype('float32')) @ text.T * 100
        params[lang] = text
        params[lang + '_mean'] = raw.mean(0)
        params[lang + '_std'] = raw.std(0).clip(2 if lang == 'cn' else .9)
    np.savez(target, names=list(PROBES), prompts=list(PROBES.values()), **params)


@lru_cache(maxsize=2)
def reference(path, stamp):
    with np.load(path, allow_pickle=False) as data:
        if data['names'].tolist() != list(PROBES) or data['prompts'].tolist() != [list(v) for v in PROBES.values()]:
            raise ValueError('镜头扩展词表与模型不一致')
        result = {}
        for lang, dim in [('cn', 512), ('en', 768)]:
            text, mu, sd = (data[lang + suffix] for suffix in ('', '_mean', '_std'))
            if (text.shape != (len(PROBES), dim) or mu.shape != sd.shape or mu.shape != (len(PROBES),)
                    or not all(np.isfinite(a).all() for a in (text, mu, sd)) or np.min(sd) <= 0):
                raise ValueError('镜头扩展词表参数异常')
            result[lang] = (text, mu, sd)
        return result


def scores(clip, temporal):
    import multiframe
    params = reference(FILE, FILE.stat().st_mtime_ns)
    def score(lang, features):
        text, mu, sd = params[lang]
        raw = multiframe.normal(features.astype('float32')) @ text.T * 100
        z = (raw - mu) / sd
        return np.minimum(z, (raw - 29) / 3.2) if lang == 'cn' else z
    return score('cn', clip), score('en', temporal)
