"""Local review decisions for final, cropped shots. No automatic release approval."""
import re
import guanghe_check
from collections import Counter

EMPTY_TALK = re.compile(r'整体都拍到了|就是这样|拍得清楚|看得清楚|镜头|画面里|外观可见|实物啥样|腊肠啥样|特别在哪儿|展示一下|选购更有数')
IDENTITY = re.compile(r'就是这|这[款个包袋盒根]|我家|同款|本[品款]|原装|收到的|实物|到手')
ACTION = re.compile(r'拆开|打开包装|开袋|切开看|掰开看|倒进锅|刚出锅|撕开看')
WHOLE = re.compile(r'整根|一整条|完整全貌|两端|整体都')
GROUP = re.compile(r'(?:^|[\s,，;；])同款[:：]([^\s,，;；]+)')


def classify(sources, record=None):
    record = record or {}
    if not sources:
        return '来源待核'
    if record.get('animated') or any(s['from']=='生成' for s in sources):
        return '合成预览'
    if sources and (all(s['type']=='图片' for s in sources) or '图文预览' in record.get('review','')):
        return '图文预览'
    if any(s.get('identity')=='同类示意' for s in sources):
        return '场景示意'
    if any(s['from']=='素材库' and not s.get('identity') for s in sources):
        return '同款待核'
    return '待人工复核'


def identify(sources, inputs):
    import library
    import hashlib
    groups = []
    for path in inputs:
        with path.open('rb') as stream:
            key = hashlib.file_digest(stream,'sha256').hexdigest()
        import intent
        try:
            entry = library.entry(key,True)
        except ValueError:
            entry = {'tags':''}
        tags = entry['tags']
        matched = GROUP.findall(tags)
        groups.append((key,library.editing_group(entry),library.usage(entry),
                       len(matched)>1 or bool(intent.DENIED.search(tags)) or entry.get('archived',False)))
    used = {groups[s['slot']][1] for s in sources if s['from']!='生成' and not s.get('commonAction')}
    for s in sources:
        key, group, licensed, restricted = groups[s.pop('slot')]
        if restricted or len(used-{''})>1:
            s['conflict']=True
        s['licensed']=bool(licensed and not s.get('conflict'))
        if group:
            s['sku']=group
            if evidence := library.delivery_evidence(key):
                s['editEvidence']=evidence
        if s['licensed']:
            s['usage']=licensed
        if s['from']=='生成':
            s['identity']='生成示意'
            continue
        s['assetId']=key
        if s.get('commonAction'):
            s['identity']='通用片段 · '+s['commonAction']
        elif group and used=={group}:
            s['identity']='同款标签一致'
        elif s['from']=='素材库':
            s['identity']='运营素材' if s['licensed'] else '同类示意'
        else:
            s['identity']='指定素材'


def copy_issues(shots,sources):
    issues=[]
    lines=Counter()
    for pos,(shot,source) in enumerate(zip(shots,sources),1):
        line=shot.get('text','').strip()
        if not line:
            continue
        key=re.sub(r'[\W_]+','',line)
        lines[key]+=1
        reason=guanghe_check.copy_risk(line)
        if reason:
            issues.append(f'第{pos}镜 · 光合送审预检 · '+reason)
            continue
        if (source.get('identity') in ('同类示意','运营素材') or source.get('commonAction')) and IDENTITY.search(line):
            reason='示意素材不能指认为本品'
        elif source['type']=='图片' and ACTION.search(line):
            reason='静态图无法证明操作过程'
        elif WHOLE.search(line) and (source['type']=='图片' or '切片' in shot.get('description','')):
            reason='整根或全貌需要核实竖裁后两端，当前证据不足'
        elif EMPTY_TALK.search(line) or lines[key]>1:
            reason='重复台词或制作说明，缺少新信息'
        if reason:
            issues.append(f'第{pos}镜 · {reason}「{line}」')
    return issues


def assess(record,sources):
    record=record or {}
    status=classify(sources,record)
    issues=copy_issues(record.get('export',[]),sources)
    warnings=guanghe_check.reminders(record,sources)
    if status=='来源待核':
        warnings.append('逐镜来源记录缺失，无法确认实拍或商品身份。请找回来源记录或重新导出。')
    elif status in ('场景示意','同款待核'):
        warnings.append('缺少同款关联。请核对原片、货号与使用授权，不能用示意镜头证明本品表现。')
    elif status=='图文预览':
        warnings.append('动作证据不足，保留预览。补同款连续实拍后再生成。')
    elif status=='合成预览':
        warnings.append('含合成画面，需逐镜核对商品外观与标识。')
    if not record.get('planning'):
        warnings.append('没有完整规划记录，不能复原当时的判断。')
    if '建议核对' in record.get('review','') or '静止' in record.get('review',''):
        warnings.append(record['review'])
    report=record.get('inspection')
    if report:
        issues=list(dict.fromkeys(issues+report['problems']))
        warnings=list(dict.fromkeys(warnings+report['warnings']))
        status='仅供预览' if issues else '本机初检通过'
        return dict(status=status,blockers=issues,warnings=warnings,inspection=report)
    return dict(status=status, blockers=issues, warnings=warnings)


def refine(result,category):
    """Reject false proof before a misleading claim reaches voice synthesis."""
    import flowtrace
    edit=result['edit']
    strategy=result['strategy']
    removed=[]
    seen=set()
    for n,s in enumerate(edit.shots,1):
        stock=bool(category)
        source=dict(type='图片' if s.anchor is None else '视频',
                    identity='同类示意' if stock else '指定素材')
        issues=copy_issues([dict(text=s.text,description=s.query)],[source])
        phrase=re.sub(r'[\W_]+','',s.text)
        if s.text and (issues or phrase in seen or (category and IDENTITY.search(s.text))):
            removed.append(f'第{n}镜 · '+(issues[0].split(' · ')[-1] if issues else '删去重复或指认性表述'))
            s.text=''
        elif phrase:
            seen.add(phrase)
    if category:
        strategy['missing']='同类画面仅作场景示意，没有确认同款。'+strategy.get('missing','')
        strategy['evidence']='同类镜头只说明用法，不能证明本品表现。原规划待核。'
    if removed:
        result['notes'].extend(removed)
        strategy['evidence']='原分镜包含证据不足的台词，已移除。请核对剩余画面。'
        strategy['benefit']='购买理由待补证'
        result['polished']='已删除无证据或重复的台词。请用本品实拍补充购买理由。'
    flowtrace.record('核对文案',f'排除 {len(removed)} 条可疑口播，逐镜核对来源',corrections=removed)
    if not any(s.text for s in edit.shots) and edit.voice and not edit.narration:
        raise ValueError('口播缺少有效证据，已停止导出。请补充本品细节或实拍，查看工作流的文案核对。')
    return result


def inspect_cropped(shots,frames,times,fps):
    """Compare competing visual descriptions on rendered frames, not the uncropped input."""
    import matching
    terms=['一整根完整的香肠两端都在画面里','盘中的许多腊肠切片特写',
           '切成薄片的腊肉','筷子夹住一片香肠','塑料袋包装的食品',
           '一碗煮好的面条','未下锅的干面团','米饭上铺满腊肠']
    checks=[]
    for i,shot in enumerate(shots):
        line=shot.text
        if not line:
            continue
        if WHOLE.search(line) and re.search('肠',shot.query+shot.purpose+line):
            checks.append((i,[0],[1,2,3],'整根与切片'))
        elif re.search('切片|薄片',line) and re.search('肉|肠',shot.query+shot.purpose+line):
            checks.append((i,[1,2,3],[0,4],'切片细节'))
        elif '干面' in line:
            checks.append((i,[6],[5],'干面与熟面'))
    if not checks:
        return []
    samples=[]
    for i,*_ in checks:
        start,stop=times[i:i+2]
        for fraction in (.25,.5,.75):
            at=min(len(frames)-1,int((start+(stop-start)*fraction)*8/fps))
            samples.append(matching.Candidate(i,0,None,0,frames[at]))
    scores=matching.similarities(terms,samples)
    warnings=[]
    for j,(i,want,avoid,name) in enumerate(checks):
        window=scores[:,3*j:3*j+3]
        diff=window[want].max(0)-window[avoid].max(0)
        if (diff < -4).sum()>=2:
            raise ValueError(f'第{i+1}镜 · {name}与导出画面疑似冲突，已停止保存。请核对裁切或修改台词。')
        if (diff < 1).sum()>=2:
            warnings.append(f'第{i+1}镜建议核对{name}')
    return warnings
