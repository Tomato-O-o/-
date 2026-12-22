"""Short captions from visible details and actions. No file identity or prices."""
import re
import intent
from library import product_text,target_category

VERBS={
    '打发':'搅打到蓬松','裱花':'挤出花纹','下锅':'放进锅里','翻拌':'翻拌均匀','拿取':'拿一颗看看',
    '融化':'慢慢化开','刮取':'刮一层薄片','切片':'切片看看','倒出':'慢慢倒出来',
    '夹起':'夹起来看一看','舀起':'舀一勺看看','开袋':'先看袋子里装了什么','倒水':'加点水',
    '搅拌':'轻轻搅一搅','倒入':'慢慢倒进去','翻炒':'在锅里翻一翻','沸腾':'锅里冒泡了',
    '切开':'看一眼切面','掰开':'里面是什么样？','开盖':'揭盖看一眼','冲泡':'加水冲泡',
    '试吃':'尝一口','穿搭':'上身是什么样？','烘烤':'进烤箱了','挤奶油':'再挤上奶油',
    '装碗':'盛进碗里','手持展示':'拿在手里有多大？','成品':'摆出来是这样','细节':'凑近看纹理',
}
DETAILS={'杯子':'留意杯口的形状','包装':'看看外观细节','手部':'和手指比比大小',
         '筷子':'留意筷子旁的细节','勺子':'一勺有多少？','碗':'来看看碗里这一份',
         '锅':'看看锅里的变化','餐盘':'装盘后是这样','原料':'先看原料','瓶子':'看一下瓶身'}
STAGES={'开袋':1,'切开':1,'洗菜':1,'打蛋':1,'倒入':2,'倒水':2,'冲泡':2,'翻炒':2,'搅拌':2,
        '煎蛋':2,'烘烤':2,'沸腾':2,'挤奶油':3,'开盖':3,'装碗':3,'夹起':4,'舀起':4,'试吃':5,'成品':4}


def arrange(rows):
    def stage(row):
        return next((STAGES[k] for k in row.get('actions',[]) if k in STAGES),1 if '原料' in row.get('objects',[]) else 2)
    if len({r.get('assetId') for r in rows})==1 and all(r.get('anchor') is not None for r in rows):
        return rows[:1]+sorted(rows[1:],key=lambda r:r['anchor'])
    return rows[:1]+sorted(rows[1:],key=stage)


def title(goal):
    text=product_text(goal)
    name=target_category(goal)
    if not name and text!=goal and re.fullmatch(r'[\w·-]{1,14}',text):
        name=text
    return name or ''


def captions(rows,goal,variant):
    result=['']*len(rows)
    if not rows:
        return result
    name=title(goal)
    detail=['颜色','形状','表面纹理']
    if name:
        result[0]=[name+'长什么样？',name+'，先看'+detail[variant%3],'一起来看看'+name][variant%3]
    occupied=set()
    if name and len({r.get('assetId') for r in rows})>1 and not intent.strict(goal):
        result[0]=[name+'，你喜欢哪一种？',name+'，对比一下外观',name+'的细节有何不同？'][variant%3]
    if name and name in rows[0].get('objects',[]):
        opening=next((v for v in rows[0].get('actions',[]) if v in ('翻拌','搅拌','打发','切片','夹起','掰开','冲泡','倒入','开袋')),None)
        if opening:
            result[0]=name+'，'+VERBS[opening]
            occupied.add(VERBS[opening])
    last=0 if result[0] else -2
    for i,row in enumerate(rows):
        if i-last<2 and len(rows)>4 or result[i]:
            continue
        needs={'舀起':'勺子','夹起':'筷子','手持展示':'手部','翻炒':'锅','装碗':'碗',
               '成品':'餐盘','挤奶油':'奶油','冲泡':'杯子','穿搭':'衣服','开袋':'包装'}
        options=[VERBS[k] for k in row.get('actions',[]) if k in VERBS and
                 (k not in needs or needs[k] in row.get('objects',[]))]
        if any(k.endswith('下锅') for k in row.get('actions',[])):
            options.insert(0,VERBS['下锅'])
        if '手持展示' in row.get('actions',[]) and i==len(rows)-1:
            options.insert(0,'近看表面纹理')
        options+=[DETAILS[k] for k in row.get('objects',[]) if k in DETAILS]
        line=next((v for v in options if v not in occupied and not intent.violates(goal,[],v)),None)
        if line:
            result[i]=line
            occupied.add(line)
            if line in (DETAILS['手部'],VERBS['手持展示']):
                occupied.update([DETAILS['手部'],VERBS['手持展示']])
            last=i
    for i,text in [(len(rows)//2,'近看'+detail[(variant+2)%3]),(len(rows)-1,'再看一眼'+detail[(variant+1)%3])]:
        if len(rows)>=3 and not result[i] and not any(result[max(0,i-1):i+2]):
            result[i]=text
    return result
