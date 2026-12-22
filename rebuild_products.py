"""Rebuild the offline product evidence index using the existing catalog thumbnails."""
import json
from PIL import Image

from engine import np
import library
import multiframe
import product_evidence
import video_index
from product_vocab import TERMS


def rebuild():
    base=library.BASE
    path=base/'index'/'catalog.npz'
    stamp=path.stat().st_mtime_ns
    with np.load(path,allow_pickle=False) as data:
        rows=json.loads(str(data['metadata']))
        features=data['features']
    existing={}
    if product_evidence.stamp(base):
        with np.load(base/product_evidence.VERSION,allow_pickle=False) as old:
            existing=dict(zip(old['ids'].tolist(),old['vectors'],strict=True))
    keys=[]
    vectors=[]
    for i,row in enumerate(rows):
        key=row['id']
        if row.get('samples',0)<4:
            continue
        vec=existing.get(key)
        if vec is None:
            frames=[]
            for j in (0,2,3):
                with Image.open(base/'index'/key/f'{j}.jpg') as image:
                    frames.append(np.asarray(image.convert('RGB').resize((224,224))))
            vec=multiframe.encode(frames)[0]
        keys.append(key)
        vectors.append(vec)
        if i%50==0:
            print(f'{i}/{len(rows)}',flush=True)
    en=multiframe.text_features(list(TERMS.values()))
    cn=video_index.text_vectors([video_index.LABELS.get(k,k) for k in TERMS])
    if path.stat().st_mtime_ns!=stamp:
        raise RuntimeError('目录已变化，请重新执行')
    product_evidence.publish(base,keys,np.stack(vectors),features[[i for i,r in enumerate(rows) if r.get('samples',0)>=4]],en,cn)
    print(f'本机商品复核索引已更新，共 {len(keys)} 份')


if __name__=='__main__':
    rebuild()
