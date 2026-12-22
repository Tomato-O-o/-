"""Offline product evidence shared by folder imports and new uploads."""
from functools import lru_cache
import os
import tempfile
from pathlib import Path

from engine import np
from product_vocab import TERMS, GROUPS

VERSION='product-views-v1.npz'
LABELS=tuple(TERMS)
SCENES={name for name in LABELS if GROUPS[name]=='场景与展示'} | {'锅具','餐具','厨师','汤','炒菜','炖煮'}
# A person in a recipe is weak evidence for clothing. A cooking tool can also be a prop.
CONTEXT={'服装','洗护','护肤品','收纳','杯具','茶具','纸巾','毛巾','箱包','鞋靴','食用油','白糖','面粉'}
PROTECTED={'用户纠正','抽帧复核','抽帧存疑','逐段复核','人工修正','画面文字','已有标签','文件名线索','多帧画面识别'}


def decide(en,cn):
    """Inputs are calibrated similarities, not probabilities. Count distinct views."""
    if len(en)!=3 or len(cn)!=4 or not np.isfinite(en).all() or not np.isfinite(cn).all():
        raise ValueError('商品复核特征异常')
    combined=.60*en.mean(0)+.40*cn.mean(0)
    k=int(combined.argmax())
    name=LABELS[k]
    gap=combined[k]-np.partition(combined,-2)[-2]
    votes=(en[:,k]>=1.25)&(cn[[0,2,3],k]>=.8)
    hits=int(votes.sum())
    # Both models must independently favor the object in more than one view.
    clear=(hits>=2 and en[:,k].mean()>=1.65 and cn[:,k].mean()>=1.10
           and combined[k]>=1.85 and gap>=.20)
    if name in CONTEXT:
        clear=clear and hits==3 and combined[k]>=2.7 and gap>=.50
    if name in SCENES:
        clear=False
    # A previous coarse classification may stay if independent views also support it.
    supported={LABELS[j] for j in np.flatnonzero((combined>=1.42)&
               (combined>=combined[k]-.48)&((en>=1.15).sum(0)>=2)&((cn>=.8).sum(0)>=2))
               if LABELS[j] not in CONTEXT|SCENES}
    return name,clear,hits,supported


def apply(row,decision):
    if (row.get('reviewed') or row.get('productOverride') or row.get('products')
            or row.get('categorySource') in PROTECTED):
        return
    name,clear,hits,supported=decision
    old=row.get('category','')
    if clear:
        label=name
    elif old in supported:
        label=old
    else:
        label='待确认'
    group=GROUPS.get(label,'待确认')
    row.update(category=label,group=group,categorySource='双模型推测' if label!='待确认' else '证据不足',
               visual=' · '.join([label,*row.get('actions',[])[:3]]))
    if label=='待确认' and name not in SCENES and hits>=2:
        row['productHint']=name


@lru_cache(maxsize=1)
def load(path,stamp):
    with np.load(path,allow_pickle=False) as data:
        if tuple(data['labels'])!=LABELS:
            raise ValueError('商品词库有变化，需要重建复核索引')
        en,cn=data['en'],data['cn']
        if en.shape!=(len(LABELS),768) or cn.shape!=(len(LABELS),512):
            raise ValueError('商品复核模型不匹配')
        refs=tuple(data[k] for k in ('en','cn','emean','estd','cmean','cstd'))
        return dict(zip(data['ids'].tolist(),data['vectors'],strict=True)),refs


def stamp(base):
    path=base/VERSION
    return path.stat().st_mtime_ns if path.is_file() else 0


def classify(english,chinese,refs):
    en,cn,em,es,cm,cs=refs
    a=(english@en.T*100-em)/es
    b=(chinese@cn.T*100-cm)/cs
    return [decide(x,y) for x,y in zip(a,b,strict=True)]


def catalog(base,rows,features):
    version=stamp(base)
    if not version:
        return
    vectors,refs=load(base/VERSION,version)
    pairs=[(r,i) for i,r in enumerate(rows) if r['id'] in vectors and r.get('samples',0)>=4]
    if not pairs:
        return
    en=np.stack([vectors[r['id']] for r,i in pairs])
    cn=features[[i for r,i in pairs]]
    predictions=classify(en,cn,refs)
    for (row,_),decision in zip(pairs,predictions,strict=True):
        apply(row,decision)


def uploaded(base,row,pixels,features):
    version=stamp(base)
    if not version or len(pixels)<4 or row.get('categorySource') in PROTECTED:
        return
    import multiframe
    _,refs=load(base/VERSION,version)
    en=multiframe.encode([pixels[j] for j in (0,2,3)])
    apply(row,classify(en,features[None],refs)[0])


def publish(base,keys,vectors,features,en,cn):
    """Publish one consistent calibration snapshot. No edits to source media."""
    if len(keys)<24 or len(set(keys))!=len(keys) or vectors.shape!=(len(keys),3,768) or features.shape!=(len(keys),4,512):
        raise ValueError('商品复核样本不完整')
    a=vectors@en.T*100
    b=features@cn.T*100
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError('商品特征包含无效值')
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        path=Path(tmp)/VERSION
        np.savez(path,labels=LABELS,ids=keys,vectors=vectors,en=en,cn=cn,
                 emean=a.mean((0,1)),estd=a.std((0,1)).clip(1.0),
                 cmean=b.mean((0,1)),cstd=b.std((0,1)).clip(1.0))
        os.replace(path,base/VERSION)
