import sys,time,tempfile
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
sys.path.append(str(Path('.demo-tools/test-onnx').resolve()))
import matching as m
from engine import ROOT,DEMO
start=time.time()
session,tokenizer=m.runtime()
print([(i.name,i.shape,i.type) for i in session.get_inputs()])
print([(i.name,i.shape,i.type) for i in session.get_outputs()])
print('loaded',time.time()-start)
with tempfile.TemporaryDirectory(dir=ROOT) as folder:
    images = [ROOT/'demo'/i for i in DEMO]
    frames = m.candidates(images,Path(folder))
    queries = ['三只不同颜色的水杯','杯盖上的提环特写','一只橙色水杯','杯身白色字母特写','三色','外观','提手','杯身','红色背景上的一只橙色杯子']
    scores=m.similarities(queries,frames)
    for query,score in zip(queries,scores):
        print(query,score.round(2))
    print('match',time.time()-start)
