"""On-device product poster grouping and casting for the three commerce cuts."""
from functools import lru_cache
from pathlib import Path
import re
import sys

from PIL import Image

from engine import ROOT, VIDEOS, PICTURES
from planner import Shot

sys.path[:0] = [str(ROOT/'.ocr'),str(ROOT/'.inference')]


@lru_cache(maxsize=1)
def reader():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=3,inter_op_num_threads=1)


def recognize(path, boxes=None):
    import numpy as np
    with Image.open(path) as photo:
        if photo.width*photo.height>48_000_000:
            raise ValueError('图片尺寸超出限制')
        photo.thumbnail((1080,1440))
        data = np.array(photo.convert('RGB'))[:,:,::-1].copy()
        ratio = photo.width/photo.height
    lines,_ = reader()(data)
    words = []
    for box,text,conf in lines or []:
        if boxes is not None and conf >= .64:
            xs,ys=zip(*box)
            boxes.append((min(xs)/photo.width,min(ys)/photo.height,
                          max(xs)/photo.width,max(ys)/photo.height))
        if conf<.8 or len(text)<2:
            continue
        if abs(box[2][1]-box[0][1])>1.65*abs(box[2][0]-box[0][0]):
            continue
        text = re.sub(r'[^\u4e00-\u9fffA-Za-z0-9]','',text)
        if text and text not in words:
            words.append(text[:26])
    return ratio,words[:20]


def grams(value):
    return {value[i:i+2] for i in range(len(value)-1)}


def info(paths,ratio,layouts=None):
    w,h=map(int,ratio.split(':'))
    scored=[]
    for i,path in enumerate(paths):
        if path.suffix.lower() in PICTURES:
            if layouts is None:
                aspect,words=recognize(path)
            else:
                boxes=[]
                aspect,words=recognize(path,boxes)
                layouts[i]=(aspect,boxes)
            scored.append((abs(aspect-w/h),i,words))
    keep = {i:[] for i,path in enumerate(paths) if path.suffix.lower() in VIDEOS}
    signatures = []
    for _,i,words in sorted(scored):
        sig=grams(''.join(words[:4]))
        if len(sig)>=5 and any(len(sig&known)/min(len(sig),len(known))>=.62
                               for known in signatures):
            continue
        if len(sig)>=5:
            signatures.append(sig)
        keep[i]=words
    return keep


def cast(brief,paths,keep):
    if brief.talent is None:
        return
    i=brief.talent
    if i>=len(paths) or paths[i].suffix.lower() not in VIDEOS:
        raise ValueError('请从已选视频中指定模特片段')
    if len(keep)<2:
        raise ValueError('除模特视频外，还需一份商品素材')


def assign(result,brief,keep,frames,labels,paths,folder):
    from matching import match_frames
    shots = result['edit'].shots
    selected = [(f,label) for f,label in zip(frames,labels)
                if f.index in keep and f.index!=brief.talent]
    if brief.talent is not None:
        result['notes'].append('人物镜头使用指定视频，请确认使用授权。')
    if len(keep)<len(paths):
        result['notes'].append(f'同版海报已合并 {len(paths)-len(keep)} 份。')
    # The model shot is an explicit part of the script, never a CLIP fallback.
    positions=[i for i,s in enumerate(shots) if not s.scene_prompt and not s.model_clip]
    if not positions or not selected:
        raise ValueError('请至少保留一个商品实拍或商品图镜头')
    keys = sorted(set(f.index for f,_ in selected))
    for pos,i in enumerate(positions):
        shots[i].source = keys[pos%len(keys)]
    if result['match']:
        match_frames(result,paths,folder,[f for f,_ in selected],brief.names,
                     [label for _,label in selected],keep)
    for i in positions:
        shot = shots[i]
        if len(keep[shot.source])>=2:
            shot.poster=True
            shot.motion='hold'
    if any(s.poster for s in shots):
        result['notes'].append('自带文案的海报保留原图，关闭该镜字幕，避免压字。')
    if not any(path.suffix.lower() in VIDEOS for path in paths):
        result['notes'].append('目前没有实拍视频。可加入人物、操作或使用结果的动态镜头。')
    return result
