"""25 independently executed field and retrieval checks. Not a human relevance score."""
from deliver import *
from search import Query
TOPICS=[
 ('鸡蛋打入玻璃碗','玻璃碗','鸡蛋入碗'),('锅里翻炒','锅','翻炒'),('切肉','肉','切开'),
 ('打开包装袋','包装','开袋'),('夹起食物','筷子','夹起'),('杯中冲泡','杯子','冲泡'),
 ('倒入牛奶','牛奶','倒入'),('打发黄油','黄油','打发'),('洗菜','蔬菜','清洗'),
 ('切成片','菜刀','切片'),('舀饭','米饭','舀起'),('成品展示','餐盘','展示成品'),
 ('加入食用油','食用油','倾倒'),('切葱','葱','切开'),('人物品尝','人物','试吃'),
 ('开锅盖','锅','开盖'),('开盖','电器','开盖'),('煮肉','肉','煮肉'),
 ('翻炒食材','锅铲','锅中翻炒'),('倒进杯中','杯子','倒入')]
def run():
    tasks=[Query(q=q,subject=obj,action=act) for q,obj,act in TOPICS]
    tasks.extend(Query(q=q,subject=obj,action=act,low=500000,high=600000) for q,obj,act in TOPICS[:5])
    log=[]
    with closing(db()) as c:
        for n,task in enumerate(tasks,1):
            start=time.perf_counter()
            result=search.search(c,task)
            violations=0;ids=[]
            for e in result['items'][:5]:
                assert e['end']>e['start']
                if not task.low<=e['end']-e['start']<=task.high or task.subject not in e['objects'] and not any(
                       x.endswith(task.subject) and task.subject in ('锅','碗','杯') for x in e['objects']):
                    violations+=1
                if semantics.norm(task.action) not in e['actions']:violations+=1
                ids.append(e['id'])
            log.append([n,task.q,task.subject,task.action,task.low,task.high,result['count'],ids,
                        violations,round(time.perf_counter()-start,3)])
            print(n,result['count'],violations,flush=True)
    table(DEST/'07独立字段测试.csv','题号 查询词 主体 动作 最短毫秒 最长毫秒 命中数 前五片段ID 字段违规数 耗时秒',log)
    save(DEST/'字段复测.json',log)
if __name__=='__main__':run()
