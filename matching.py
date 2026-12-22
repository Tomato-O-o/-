"""Local Chinese-CLIP text-to-frame retrieval. No outbound calls."""
from dataclasses import dataclass, replace
from functools import lru_cache
import hashlib
import json
import re
import sys

from engine import ROOT, inspect, ff, source, np, Image
from planner import boundaries

MODEL = ROOT/'models'
sys.path.insert(0,str(ROOT/'.inference'))

@dataclass
class Candidate:
    index: int
    scene: int
    anchor: float | None
    length: float
    pixels: np.ndarray
    caption: str = ''
    safe_top: float = 0
    safe_bottom: float = 1
    begin: float = 0
    end: float = 0
    action: object | None = None
    usage: str = ''

@lru_cache(maxsize=1)
def runtime():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    path = MODEL/'model.onnx'
    with path.open('rb') as f:
        checksum = hashlib.file_digest(f,'sha256').hexdigest()
    if checksum != 'a2c2849329eafb24100acec5a9421a39f8cb445296444c5c98855b69e5e7a751':
        raise ValueError('本机模型文件校验失败，请重新下载模型')
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    session = ort.InferenceSession(str(path),opts,providers=['CPUExecutionProvider'])
    tokenizer = Tokenizer.from_file(str(MODEL/'tokenizer.json'))
    tokenizer.enable_truncation(max_length=52)
    tokenizer.enable_padding()
    return session,tokenizer

def video_frame(index,scene,t,length,pixels):
    """Read subtitle strips locally. Keep only the central picture for classification."""
    import campaign
    strips=np.concatenate((pixels[:180],pixels[660:]))[:,:,::-1].copy()
    lines,_=campaign.reader()(strips)
    top,bottom=0,1
    words=[]
    for box,text,conf in lines or []:
        if conf<.78 or len(text)<3:
            continue
        words.append(text[:36])
        y=min(p[1] for p in box)
        # Only clear the actual text plus a small guard for outlines and OCR jitter.
        margin=min(18,max(8,(max(p[1] for p in box)-y)*.24))
        if y<180:
            top=max(top,min(.23,(max(p[1] for p in box)+margin)/900))
        else:
            bottom=min(bottom,(y+480-margin)/900)
    focus=pixels[int(top*900):int(bottom*900)]
    small=np.asarray(Image.fromarray(focus).resize((224,224),Image.Resampling.BICUBIC))
    return Candidate(index,scene,t,length,small,''.join(words),top,bottom)

@lru_cache(maxsize=160)
def sampled_video(path, digest, t):
    """Cache pixels and OCR only. The caller owns all ranking, edits and permissions."""
    frame = ff('-ss',str(t),*source(path),'-map','0:v:0','-frames:v','1',
               '-vf','scale=720:900:flags=bicubic,format=rgb24','-f','rawvideo','pipe:1')
    if len(frame) != 720*900*3:
        raise ValueError('无法读取候选画面')
    return video_frame(0,0,t,0,np.frombuffer(frame,dtype=np.uint8).reshape(900,720,3))


def candidates(paths,folder,eligible=None,*,study=False,windows=None,mix_count=1):
    frames = []
    budget = min(16, max(3,96//len(paths)))
    if study:
        from engine import VIDEOS
        count=sum(p.suffix.lower() in VIDEOS for p in paths)
        budget=min(22,96//max(1,count))
    for index,path in enumerate(paths):
        if eligible is not None and index not in eligible:
            continue
        try:
            processed,length,scenes = inspect(path,scratch=folder)
            if not length:
                with Image.open(processed) as image:
                    if windows and index in windows:
                        box=windows[index]
                        w,h=image.size
                        image=image.crop((box.left*w,box.top*h,box.right*w,box.bottom*h))
                    pixels = np.asarray(image.resize((224,224),Image.Resampling.BICUBIC))
                frames.append(Candidate(index,0,None,0,pixels))
                continue
            if study:
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            chosen = list(range(len(scenes)))
            if study:
                chosen=[k for k,(a,b,*_) in enumerate(scenes) if b-a>=.94] or chosen
            if len(chosen)>budget:
                if eligible is not None:
                    # In a busy food edit keep longer gestures over very short flashes.
                    bins=np.array_split(chosen,budget)
                    chosen=[max(group.tolist(),key=lambda k:scenes[k][1]-scenes[k][0])
                            for group in bins]
                else:
                    chosen = np.linspace(0,len(scenes)-1,budget,dtype=int).tolist()
            for k in chosen:
                a,b,_,_ = scenes[k]
                spacing=1.65 if mix_count>1 else 4
                count = min(budget//len(chosen),max(1,int((b-a)//spacing)))
                for sample in range(count):
                    t = a+(b-a)*(sample+.5)/count
                    if study:
                        cached = sampled_video(path,digest,t)
                        frames.append(replace(cached,index=index,scene=k,length=(b-a)/count,
                                              begin=a+(b-a)*sample/count,end=a+(b-a)*(sample+1)/count,
                                              pixels=cached.pixels.copy()))
                        continue
                    size='224:224'
                    frame = ff('-ss',str(t),*source(path),'-map','0:v:0','-frames:v','1',
                               '-vf',f'scale={size}:flags=bicubic,format=rgb24','-f','rawvideo','pipe:1')
                    if len(frame)==224*224*3:
                        pixels = np.frombuffer(frame,dtype=np.uint8).reshape(224,224,3)
                        frames.append(Candidate(index,k,t,b-a,pixels))
            if not frames or frames[-1].index!=index:
                raise ValueError('没有可用画面')
        except ValueError as exc:
            raise ValueError(f'第 {index+1} 份素材：{exc}') from exc
    return frames

def similarities(queries,frames,*,features=False):
    session, tokenizer = runtime()
    config = json.loads((MODEL/'preprocessor_config.json').read_text(encoding='utf8'))
    mean = np.array(config['image_mean'],dtype='float32')
    std = np.array(config['image_std'],dtype='float32')
    # Expand a framing instruction, without inventing any product features.
    descriptions = ['放大拍摄的'+q if '特写' in q and '放大' not in q else q for q in queries]
    tokens = tokenizer.encode_batch(descriptions)
    args = {'input_ids': np.array([t.ids for t in tokens],dtype='int64'),
            'attention_mask': np.array([t.attention_mask for t in tokens],dtype='int64'),
            'token_type_ids': np.array([t.type_ids for t in tokens],dtype='int64')}
    names = {i.name for i in session.get_inputs()}
    inputs = {name:value for name,value in args.items() if name in names}
    blocks = []
    for start in range(0,len(frames),4):
        rgb = np.stack([f.pixels for f in frames[start:start+4]]).astype('float32')
        inputs['pixel_values'] = np.ascontiguousarray(((rgb/255.0-mean)/std).transpose(0,3,1,2))
        if features:
            return session.run(['text_embeds','image_embeds','logits_per_text'],inputs)
        scores, = session.run(['logits_per_text'],inputs)
        blocks.append(scores)
    return np.concatenate(blocks,axis=1)

def choose(scores,frames):
    # Resolve conflicts by assigning the most distinctive match first.
    pending = list(range(scores.shape[0]))
    available = list(range(len(frames)))
    result = {}
    while pending:
        if not available:
            available = list(range(len(frames)))
        def preference(row):
            ordered = sorted(available,key=lambda k:float(scores[row,k]),reverse=True)
            best = ordered[0]
            gap = scores[row,best]-scores[row,ordered[1]] if len(ordered)>1 else 0
            return float(gap),float(scores[row,best]),best
        row = max(pending,key=preference)
        best = preference(row)[2]
        result[row] = frames[best]
        pending.remove(row)
        available = [k for k in available if not (frames[k].index==frames[best].index and
                     frames[k].scene==frames[best].scene and
                     (frames[k].anchor==frames[best].anchor or frames[k].length<8))]
    return result

def framing(frames):
    """Coarse composition hints only. Never send pixels, names or local paths."""
    labels = ['画面中没有人只有商品','人物的手正在拿东西','出现一个人的脸',
              '一件单独的商品','同一张图片有三个并排的商品',
              '整个商品正面全景','只拍到一部分的产品局部特写']
    scores = similarities(labels,frames)
    labels = []
    for i,frame in enumerate(frames):
        who = ('无人物','手部','人物')[int(np.argmax(scores[:3,i]))]
        if scores[6,i]-scores[5,i]>1.5:
            view = '局部细节'
        elif scores[4,i]>scores[3,i]:
            view = '多个主体同框'
        elif scores[6,i]-scores[5,i]>1:
            view = '局部细节'
        else:
            view = '整体外观'
        labels.append((who,view))
    return labels


def inventory(frames,labels=None):
    hints = []
    for frame,(who,view) in zip(frames,labels or framing(frames)):
        medium = '照片' if frame.anchor is None else f'视频段约{frame.length:.1f}秒'
        hint = [frame.index+1,medium,who,view]
        if hint not in hints:
            hints.append(hint)
    return hints

def match_frames(result,paths,folder,frames=None,names=None,labels=None,copy_by_id=None):
    edit = result['edit']
    targets = [(i,s) for i,s in enumerate(edit.shots) if s.query and not s.scene_prompt and not s.model_clip]
    if not targets:
        return result
    if frames is None:
        frames = candidates(paths,folder)
    scores = similarities([s.query for _,s in targets],frames)
    times = boundaries(edit)
    if edit.placement=='feed':
        for row,(i,shot) in enumerate(targets):
            length=(times[i+1]-times[i])/24
            action=re.search('夹起|端起|翻炒|倒入|下锅|举起|掰开|舀起|搅拌|展示动作|盛出|拉丝',shot.query)
            for col,frame in enumerate(frames):
                if frame.anchor is None:
                    continue
                scores[row,col] += (4 if action else 1.5) - 6*max(0,1-frame.length/length)
                if labels and labels[col][0] in ('手部','人物') and re.search('手|人物|模特',shot.query):
                    scores[row,col] += 3
    if copy_by_id:
        from campaign import grams
        for row,(_,shot) in enumerate(targets):
            terms=grams(shot.query+' '+shot.text)
            for col,frame in enumerate(frames):
                common=terms & grams(' '.join(copy_by_id[frame.index]))
                scores[row,col] += min(4,len(common))*3
    if labels:
        for row,(_,shot) in enumerate(targets):
            if re.search('同框|并排|多色|一排',shot.query):
                desired = '多个主体同框'
            elif re.search('特写|局部|近景|细节|微距',shot.query):
                desired = '局部细节'
            elif re.search('整体|全景|完整|全貌|全身',shot.query):
                desired = '整体外观'
            else:
                continue
            for col,(_,view) in enumerate(labels):
                if view==desired:
                    scores[row,col] += 4
    if names:
        # Descriptive local file names can distinguish similar close-ups.
        # Only use shared Chinese terms; ignore camera serials and extensions.
        for row,(_,shot) in enumerate(targets):
            words = re.findall(r'(?=([\u4e00-\u9fff]{2}))',shot.query+ ' '+shot.text)
            whole = re.search('整体|全景|完整|全貌|全身',shot.query)
            for col,frame in enumerate(frames):
                name = names[frame.index]
                if whole and re.search('全景|整体|全貌|外观|全身',name):
                    scores[row,col] += 5
                elif not whole and any(word in name for word in words):
                    scores[row,col] += 6
    selected = choose(scores,frames)
    short = []
    for row,(i,shot) in enumerate(targets):
        frame = selected[row]
        shot.source = frame.index
        shot.anchor = frame.anchor
        if frame.length and frame.length+.04 < (times[i+1]-times[i])/24:
            short.append(str(i+1))
    if short:
        result['notes'].append('第 '+'、'.join(short)+' 镜片段偏短，将停留末帧。')
    if len(frames)<len(targets):
        result['notes'].append('候选画面不足，部分镜头重复。')
    result['notes'].append(f'比较了 {len(frames)} 帧，匹配结果不代表已核实商品卖点。')
    return result
