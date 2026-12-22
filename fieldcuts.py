"""Hand-logged footage for repeatable local demonstration edits.
The cue points describe these exact files only; never infer SKU from a filename.
"""
import hashlib

import flowtrace
import library
from planner import Edit, Shot, Framing
from engine import inspect

REELS={
    '腊肠':dict(
        key='d1eb88750d694ab53c32254844942b8a56a84393e31fc2dd08634ebbca486982',
        goal='腊肠煲仔饭 · 揭盖看切面',buyer='喜欢做煲仔饭的人',problem='白饭加什么更有食欲？',
        benefit='薄切铺饭，舀一勺能带起米饭和腊肠',proof=[2,5],seconds=9,top=0,
        cuts=[
            (3.92,1.56,'揭盖露出腊肠饭','腊肠饭，最馋这一口。'),
            (1.00,1.48,'腊肠切面红白纹理','腊肠切成薄片，红白相间。'),
            (2.46,1.05,'筷子夹起一叠薄片',''),
            (6.84,1.43,'沿切片淋入酱汁','铺上一圈，淋点酱汁。'),
            (9.62,2.12,'勺子舀起米饭和腊肠','这一勺，饭和肉都有。'),
        ]),
    '面条':dict(
        key='a081ba6dd51df6bbfb4db1cf50f97a9ef1e3e01f5583977ce3ae07cf0981b31e',
        goal='早餐细面 · 一团一团取用',buyer='早上给自己做饭的人',problem='一个人煮面怎么掌握分量？',
        benefit='分团的细面可以按食量取用',proof=[2,3,8],seconds=13,top=.095,
        cuts=[
            (3.15,2.1,'筷子从汤里挑起细面','一个人煮面，放多少？'),
            (7.58,2.22,'手中展示一团和两团细面','面条分成一团一团的。'),
            (9.99,2.06,'面团逐个入锅','吃多少，就下多少。'),
            (11.95,1.25,'筷子搅开细面',''),
            (20.04,1.18,'热汤浇进碗底','先浇上热汤，'),
            (22.51,1.25,'筷子捞面入碗',''),
            (23.96,1.13,'加上煎蛋','再配一个煎蛋。'),
            (25.95,1.61,'挑起一筷子热汤面','早餐就有了。'),
        ]),
    '腊肉':dict(
        key='124a0126444c9a7bca20be9c22fbd665c946a6f4a6d614d73dcde4bcd48137b3',
        goal='家常炒腊肉 · 看一片的肥瘦层次',buyer='给家里准备下饭菜的人',problem='一片腊肉的肥瘦怎么看？',
        benefit='从侧面看清肥瘦相间的层次，再看下锅效果',proof=[2,4,8],seconds=11,top=0,
        cuts=[
            (.57,1.02,'筷子夹起炒好的腊肉','一片腊肉，肥瘦怎么看？'),
            (1.96,1.17,'侧面展示肉片的层次',''),
            (2.96,1.02,'腊肉外观近景',''),
            (5.60,.74,'刀切薄片','切成薄片，肥瘦分明。'),
            (6.65,1.16,'切片摊开',''),
            (7.83,.85,'锅里翻炒肉片','下锅炒一炒，'),
            (9.79,1.27,'倒入配菜一起翻炒','加点配菜一起炒。'),
            (11.47,1.38,'配菜与肉片翻炒',''),
            (13.57,2.09,'炒好的腊肉装盘','今晚就吃这道菜。'),
        ]),
}


def local_plan(product,files):
    spec=REELS[product]
    if len(files)!=1:
        raise ValueError('本地剪辑示范仅支持对应的单条已标注原片')
    item=library.entry(spec['key'])
    if '不补镜' in item.get('tags','') or '同款:' in item.get('tags','') or '同款：' in item.get('tags',''):
        raise ValueError('这条原片已限定使用范围，请从素材库选择其他视频')
    path=files[0]
    if path.resolve()!=library.source(spec['key']).resolve():
        raise ValueError('剪辑单与所选原片不一致')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=spec['key']:
            raise ValueError('原片内容已变化，请重新核对')
    flowtrace.record('筛选素材','人工标注原片已核对文件摘要，不混入其他货号',filtered=[],
                     model='本地剪辑单 · 人工标注',category=product,local=True)
    flowtrace.record('查找同款','只使用这条原片，不推断在售货号',lookup='人工选定单条实拍 · 未绑定商品货号')
    flowtrace.record('提取候选镜头','本机检测原片切点，核对人工标注时间')
    _,duration,scenes=inspect(path)
    shots=[]
    candidates=[]
    for i,(anchor,pace,role,line) in enumerate(spec['cuts'],1):
        span=next(((a,b) for a,b,*_ in scenes if a<=anchor<b),None)
        if not span or anchor>=duration:
            raise ValueError('素材与原剪辑单不匹配')
        candidates.append(dict(id=i,source=0,description=role,tags='人工标注',anchor=anchor))
        shots.append(Shot(source=0,anchor=anchor,query=role,purpose=role,text=line,
                          pace=round(pace*24),duration=max(1,round(pace)),
                          framing=Framing(top=spec['top'],bottom=1),aim=[.5,.5]))
    flowtrace.record('整理镜头标签',f'检测到 {len(scenes)} 个原片段，采用 {len(shots)} 处标注',inventory=candidates)
    analysis=dict(product=product,**{k:spec[k] for k in ('benefit','problem','buyer','proof')})
    flowtrace.record('分析商品卖点',spec['benefit'],analysis=analysis)
    prompt='先看使用结果，再看食材细节，用同一条实拍完成动作，最后回到菜品。'
    flowtrace.record('编排分镜',prompt)
    edit=Edit(seconds=spec['seconds'],placement='feed',fit='cover',review=True,shots=shots)
    flowtrace.record('校验分镜','核对来源与取材点，字幕及语音需以成片为准')
    strategy=dict(analysis,missing='待核对在售货号与使用授权',lookup='人工选片，单一来源',
                  evidence='重点核对第'+'、'.join(map(str,spec['proof']))+'镜',sources='同一原片 · 场景示意')
    return dict(edit=edit,strategy=strategy,notes=[strategy['missing']],polished=prompt,match=True)
