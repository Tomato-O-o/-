"""Conservative local checks for Guanghe. No network requests or platform verdicts."""
from pathlib import Path
import re

# Deliberately narrow patterns. A price, a question, or a mention of AI alone is not a violation.
_REDIRECT = re.compile(r'(?:加我?微[信芯]|微信(?:号|下单|转账)|私下(?:交易|付款)|扫码(?:支付|加群|下单|联系)|站外下单|私聊转账|加QQ群)',re.I)
_CLAIM = re.compile(r'全网(?:最低|最便宜|第一|销量第[1一])|历史最低价|百分百有效|100%有效|包治|根治|治愈|防脱发|治疗失眠|降(?:血糖|血压|血脂)|[0-9一二三四五六七八九十]+天(?:瘦|减重)')
_NEGATIVE = re.compile(r'不要|不支持|不能|并非|不是|切勿|谨防|拒绝|没有|不可|不具备|禁止|无法|勿信')


def copy_risk(line):
    text=re.sub(r'[\s\u200b]+','',line or '')
    for pattern,reason in ((_REDIRECT,'疑似引导站外交易或加联络方式，请核实并去除导流'),
                           (_CLAIM,'疑似绝对化价格、排名或功效宣传，请核对事实和资质')):
        for match in pattern.finditer(text):
            if not _NEGATIVE.search(text[max(0,match.start()-7):match.start()]):
                return reason
    return ''


def clean_candidates(pool,goal):
    """Avoid filler in un-timed detail reels, retaining the original pool when evidence is scarce."""
    if re.search(r'\d\s*(?:秒|分)|指定|对比|多款|合集|教程|步骤|过程|全部|每条|每个',goal):
        return pool
    topics={row.get('visualProof',{}).get('topic') for row in pool}
    if len(topics)!=1 or not topics.issubset({'裹料展示','颗粒外观','切面状态','果仁形态'}):
        return pool
    if any(row.get('verified') or (row.get('allowed') and not row.get('trimOnly')) for row in pool):
        return pool
    clean=[row for row in pool if not row.get('overlay') and not row.get('promo')
           and row.get('texture',0)>=4 and row.get('length',0)>=.8
           and row['visualProof'].get('margin',-10)>=0]
    if not clean:
        return pool
    best=min(row.get('coverZoom',1) for row in clean)
    # Keep the best available cluster. The normal absolute quality gate still runs after render.
    clean=[row for row in clean if row.get('coverZoom',1)<=max(1.55,best*1.20)]
    if len(clean)<4 or sum(min(2,r['length']) for r in clean)<6:
        return pool
    if len({r['source'] for r in pool})>1 and len({r['source'] for r in clean})<2:
        return pool
    if sum(bool(row['visualProof'].get('supported')) for row in clean)<2:
        return pool
    return clean


def footage_gap(pool,shots):
    """Predict enlargement before paying the cost of rendering a full-frame draft."""
    lookup={(r['source'],r['anchor']):r['coverZoom'] for r in pool if r.get('coverZoom')}
    zooms=[lookup.get((s.source,s.anchor)) for s in shots]
    affected=[str(i) for i,z in enumerate(zooms,1) if z and z>1.55]
    if not affected:
        return ''
    note='第'+'、'.join(affected)+f'镜铺满后预计最高放大 {max(z for z in zooms if z):.2f} 倍，超过本机清晰度预警线。'
    if lookup and min(lookup.values())>1.55:
        note+='已测候选均需过度放大，优先补拍与成片比例一致、无贴字的高清原片。'
    else:
        note+='优先换用同一商品、同一动作且清晰度足够的镜头。'
    return note


def reminders(record,sources):
    """Manual review remains separate from hard blockers and final platform decisions."""
    notes=[]
    if any(s.get('identity')=='运营素材' and not s.get('sku') for s in sources):
        notes.append('光合送审前 · 核对主商品、规格、口味与挂载商品，运营素材标记不能证明同款。')
    if sources:
        notes.append('光合送审前 · 复核原视频、音乐、出镜人物等使用权，以及营销或转载声明。')
    if record.get('voiced') or record.get('animated') or any(s.get('from')=='生成' for s in sources):
        notes.append('光合声明 · 核实配音和画面是否含 AI 生成素材，按实际内容选择发布页声明。')
    return notes


def trusted_folder(folder):
    # Accept only the managed directory junctions created by the workspace migration.
    from engine import ROOT
    folder = Path(folder).absolute()
    try:
        physical = folder.resolve(strict=True)
        if not physical.is_dir():
            return None
        if physical == folder:
            return physical
        if ROOT.name != '开发源码' or ROOT.parent.name != '程序版本管理' or ROOT.parents[1].name != '程序':
            return None
        rel = folder.relative_to(ROOT)
        if rel == Path('output'):
            expected = ROOT.parents[2]/'素材'/'自动成片'
        elif rel.parts and rel.parts[0] in ('00_剪序工作区','自动剪辑验证-1218','字幕识别-1218','成片严审-1219'):
            expected = ROOT.parent/'历史交付'/rel
        else:
            return None
        return physical if physical == expected and '..' not in rel.parts else None
    except (OSError, ValueError, RuntimeError):
        return None


def related_folders(folder):
    # Do not pull in test folders, archives, other projects or undeclared workspaces.
    from engine import ROOT as root
    choices=[root/p for p in ('output','自动剪辑验证-1218/试用成片','字幕识别-1218/试用成片',
                              '成片严审-1219/试用成片','成片严审-1219/光合验收成片','成片严审-1219/光合预检成片',
                              '成片严审-1219/智能选材成片','成片严审-1219/品质策划成片',
                              '成片严审-1219/入库质检成片','成片严审-1219/商品策划成片','成片严审-1219/高清去重成片','成片严审-1219/准入补选成片')]
    local = trusted_folder(folder)
    choices = [p for candidate in choices if (p := trusted_folder(candidate)) is not None]
    if local not in choices:
        return []
    return [p for p in choices if p != local]
