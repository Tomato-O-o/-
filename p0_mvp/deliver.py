"""Reproducible acceptance ledger, review samples and a report on real inputs only."""
from base import *
from contextlib import closing
import csv, collections, random, io, re
import verify,groups,indexer,search,semantics,align

DEST=HOME/'交付'
BLIND=DEST/'待人工核验'
def field(x):
    if isinstance(x,(list,tuple,dict)):x=dump(x)
    if isinstance(x,str) and x.lstrip().startswith(('=','+','-','@')):return "'"+x
    return x
def table(path,cols,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    with tmp.open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.writer(f)
        writer.writerow(cols.split())
        for row in rows:writer.writerow([field(x) for x in row])
    tmp.replace(path)

def bundle(c,rec,check,pairs):
    snapshots=read(SNAP/'校验.json')
    pilot=read(HOME/'S0.json')
    metadata={r['k']:json.loads(r['meta']) for r in c.execute('select * from asset')}
    states={r['k']:(r['state'],r['why']) for r in c.execute('select * from asset')}
    totals=check['counts']
    def source_rows():
        for k,r in rec.items():
            m=metadata[k]
            yield [k,r['name'],*states[k],r['oldIndex'],r['category'],r['usage'],m.get('ms'),
                   len(m.get('cuts',[]))-1,m.get('count'),m.get('fresh'),*m.get('channels',['未知','未知']),
                   m.get('scan'),m.get('time'),m.get('cache'),m.get('bytes'),0]
    table(DEST/'01原片处理台账.csv','原片哈希 原片名 状态 原因 旧片段索引 原片分类 授权登记 总毫秒 物理镜头数 语义窗口数 新算视觉数 语音 画面文字 预扫秒 索引秒 帧缓存字节 镜头载荷字节 本轮API费用元',source_rows())
    table(DEST/'03历史区间映射.csv','原片名 起毫秒 止毫秒 旧对象 旧动作 当前片段ID 代表帧毫秒 关联方式 原标签与时间一致',check['mapped'])
    table(DEST/'04疑似重复对.csv','镜头A 镜头B 视觉余弦',pairs)
    table(DEST/'05试跑30条.csv','原片哈希 预扫秒 抽样模型秒 有效采样 视觉探针 文本探针 本轮API费用元 缓存字节',
          [[x[f] for f in ('id','scan','embedding','valid','frames','texts','cost','bytes')] for x in pilot['sample']])
    table(DEST/'06物理切点.csv','原片哈希 物理边界毫秒 跳过区间与原因',
          ([k,m['cuts'],m['skips']] for k,m in metadata.items()))
    valid_bindings={k for k,r in rec.items() if search.permitted(r) and search.binding(r)}
    group_counts=collections.Counter();rows=[];candidate_keys=set()
    def detail():
        for row in c.execute('select * from event order by k,start'):
            e=json.loads(row['record']);k=e['k'];r=rec[k]
            usable=e['usable'] and not row['conflict']
            g=row['grp']
            if g:group_counts[g]+=1
            if usable:candidate_keys.add(g or e['id'])
            rows.append((k,e['id'],e['start'],e['end'],g,usable))
            yield [k,r['name'],e['id'],row['rev'],e['physical'],e['start'],e['end'],e['at'],r['category'],
                   e['rawObjects'],e['rawActions'],e['objects'],e['actions'],e['source'],e['before'],e['after'],
                   e['result'],e['proof'],e['independent'],e['safe'],e['risk'],e['fit'],r['usage'],
                   '有本机登记' if k in valid_bindings else '未确认',e['ocr'],e['speech'],e['motion'],g,
                   bool(row['conflict']),usable,'有效' if e['objects'] or e['actions'] or e['ocr'] or e['speech'] else '无语义证据']
    table(DEST/'02镜头明细.csv','原片ID 原片名 片段ID 修订号 物理镜头序号从0 起毫秒 止毫秒 代表帧毫秒 整片分类 原对象 原动作 对象 标准动作 来源 推测始态 推测末态 结果推测 可见卖点线索 独立性 技术安全区间 风险 画幅 登记 同款 字幕采样 口播估计 运动幅度 近重复组 分类冲突 独立候选 文本通道',detail())
    blind(c,rows,rec,pairs)
    disk=sum(p.stat().st_size for p in HOME.rglob('*') if p.is_file())
    n=len(rec)
    version={p.name:sha(p) for p in HERE.iterdir() if p.suffix in ('.py','.html','.css','.js')}
    save(DEST/'版本与口径.json',dict(source=version,baseline=snapshots,model=pilot['model'],model_sha=pilot['sha'],
         actions=semantics.RULES,states=semantics.STATES,goals=pilot['goals'],snapshot='1.0.13',samplingHz=8,
         costCNY=0,clock='原片毫秒，左闭右开',dbSchema=indexer.VERSION))
    save(DEST/'校验结果.json',check)
    t=totals
    scan_avg=sum(m['scan'] for m in metadata.values())/n
    model_avg=sum(m['time'] for m in metadata.values())/n
    counts=collections.Counter(v[0] for v in states.values())
    bad=[q for q in check['mapped'] if not q[-1]]
    summary=dict(t,groups=len(group_counts),members=sum(group_counts.values()),pairs=len(pairs),
                 unique_candidates=len(candidate_keys),disk=disk,scan_avg=scan_avg,index_avg=model_avg,
                 misalign=len(bad),states=dict(counts))
    save(DEST/'统计.json',summary)
    print(summary,flush=True)
    return summary

def blind(c,rows,rec,pairs):
    if (BLIND/'抽样锁.json').exists():return
    rng=random.Random(122212)
    skip=set(read(SNAP/'试跑.json'))
    skip.update(k for k,r in rec.items() if r.get('fixedTimeline'))
    by_group=collections.defaultdict(set)
    for k,_,_,_,group,_ in rows:
        if group:by_group[group].add(k)
    # Never place an observed pilot group in the independent sample.
    def expand(keys):
        prev=-1
        while prev!=len(keys):
            prev=len(keys)
            for members in by_group.values():
                if keys.intersection(members):keys.update(members)
    expand(skip)
    population=sorted(set(rec)-skip)
    chosen=[]
    for cond in (lambda r:r.get('category')=='待确认',lambda r:r.get('height')==720,
                 lambda r:not r.get('linked'),lambda r:r.get('seconds',0)>40,lambda r:True):
        sample=[k for k in population if k not in skip and cond(rec[k])]
        for _ in range(6):
            if not sample:break
            k=rng.choice(sample)
            chosen.append(k);skip.add(k);expand(skip)
            sample=[v for v in sample if v not in skip]
    assert len(chosen)==30
    eligible=[row for row in rows if row[-1] and row[0] not in skip]
    rng.shuffle(eligible);seen=set();audit=[]
    for k,id_,a,b,g,_ in eligible:
        if (g or id_) in seen:continue
        audit.append([len(audit)+1,k,id_,rec[k]['name'],a,b,'','',''])
        seen.add(g or id_)
        if len(audit)==50:break
    assert len(audit)==50
    table(BLIND/'A_30条原片标注.csv','样本 原片哈希 原片文件 20%复核 起毫秒 止毫秒 商品 动作 动作对象 始态 末态 备注',
        ([i,k,str(media_path(rec[k])),i%5==0,'','','','','','','',''] for i,k in enumerate(chosen,1)))
    table(BLIND/'B_50个独立候选.csv','编号 原片哈希 片段ID 原片名称 起毫秒 止毫秒 真正独立可剪 是否截断 理由',audit)
    same=[(a,b) for a,b,_ in pairs if a[:64] not in skip and b[:64] not in skip]
    if len(same)<20:raise ValueError('无法抽取 20 对近重复候选')
    picks=rng.sample(same,20)
    pool=collections.defaultdict(list)
    for k,eid,a,b,g,_ in rows:
        if k not in skip and not g and rec[k]['category']!='待确认':
            pool[rec[k]['category']].append((k,eid))
    names=[n for n,v in pool.items() if len(set(x[0] for x in v))>1]
    for name in rng.sample(names,20):
        k,first=rng.choice(pool[name])
        picks.append((first,rng.choice([eid for other,eid in pool[name] if other!=k])))
    rng.shuffle(picks)
    table(BLIND/'C_40对近重复核对.csv','序号 片段A 片段B 实际是否重复 理由',
          ([i,a,b,'',''] for i,(a,b) in enumerate(picks,1)))
    table(BLIND/'D_25道独立检索题.csv','编号 计划题型 查询词 必需条件 认可的原片与区间 前五返回 是否首条命中 是否前五命中 硬条件违规',
          ([i,'有解' if i<=20 else '无解','','','','','','',''] for i in range(1,26)))
    save(BLIND/'抽样锁.json',dict(seed=122212,ids=chosen,review=50,questions=25,pairs=40,truth='未标注'))
    (BLIND/'标注说明.md').write_text("""# 独立复核（尚未完成人工验收）
先从 A 表文件路径打开原片，不能先看预测标签。一行一个事件，复制行增加事件。单人精标，样本号为 5 的倍数的六条由第二人复核。标注不明确的地方请保留原因。
B 表按原片时间回看，逐个判断能否独立剪用。C 表的最后两段数字是起止毫秒。表内只有待核对的疑似重复与相似非重复候选，需在人工确认后满足各 20 对，不能直接当答案。
D 表请独立命题并先确定正确区间。须验证无解题确实无解。已有开发和回归案例不参与盲测。
判定条件见交付报告，样本不足应补采，不填虚构分数。
""",encoding='utf8')

def main():
    records=manifest()
    with closing(db()) as c:
        if c.execute("select count(*) from asset where state not in ('成功','不适用')").fetchone()[0]:
            raise ValueError('先完成待处理原片')
        for r in records.values():
            if r.get('fixedTimeline'):align.realign(c,r)
        check=verify.validate(c,records,deep=True)
        if check['bad'] or not all(t[-1] for t in check['mapped']):
            save(HOME/'阻断项.json',check)
            raise ValueError('一致性未通过')
        pairs=groups.group(c,records)
        with c:
            c.execute('begin')
            check=verify.validate(c,records)
            bundle(c,records,check,pairs)
if __name__=='__main__':main()
