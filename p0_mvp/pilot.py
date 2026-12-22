"""S0 cost pilot. Never creates a paid network task."""
from scan import *
import matching,video_index,shot_index

def freeze_pilot():
    ks=read(SNAP/'试跑.json')
    if len(set(ks))!=30: raise ValueError('请先完成抽样')
    if (HOME/'S0.json').exists():return
    records=manifest()
    measured=[]
    for k in ks:
        m,blob=load(k)
        info=read(HOME/'文字'/(k+'.json'))
        if not clip_evidence.ready(info): raise ValueError('试跑未完成')
        tic=time.perf_counter()
        # Independent visual and semantic probes for estimating the marginal cost per window.
        pts=[p for p in m['points'] if p[5]>p[4] and p[3]>=16]
        if not pts:raise ValueError('未找到清晰采样')
        frames=[image(blob,pts[i]) for i in np.linspace(0,len(pts)-1,min(4,len(pts))).astype(int)]
        vis=shot_index.encode(frames)
        txt=video_index.text_vectors([' '.join(q['objects']+q['actions']) or '画面待确认'
                                      for q in records[k]['segments'][:12]] or ['待确认'])
        if not np.isfinite(vis).all() or not np.isfinite(txt).all():raise ValueError('模型输出错误')
        measured.append(dict(id=k,scan=m['sec'],embedding=round(time.perf_counter()-tic,3),
                             valid=len(pts),frames=len(vis),texts=len(txt),cost=0,
                             bytes=target(k).stat().st_size+(HOME/'文字'/(k+'.json')).stat().st_size))
    save(HOME/'S0.json',dict(sample=measured,model='Chinese-CLIP ONNX CPU',sha=sha(DEV/'models/model.onnx'),
         labels='主体+动作，单人标注/20%复核，IoU≥0.5，边界±500ms，近重复按组隔离',
         limitCNY=0,remote=False,minimumFreeGiB=3,goals=dict(product=.85,actionP=.85,actionR=.80,
         state=.80,boundary=.85,top1=.80,top5=.90,independent=.90,dupP=.90,dupR=.80,coverage=1)))
    print('S0',np.mean([r['scan'] for r in measured]),np.mean([r['embedding'] for r in measured]),
          np.mean([r['bytes'] for r in measured]),flush=True)
if __name__=='__main__':freeze_pilot()
