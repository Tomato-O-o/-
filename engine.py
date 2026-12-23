"""MP4 renderer. Intermediates are scoped to the current job."""
import os
import json
import logging
import re
import shutil
import subprocess
import time
import sys
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps
from planner import FPS, VOICE_MARGIN, align_voice, phrase_end

ROOT = Path(__file__).resolve().parent
if (ROOT/'.vision').is_dir():
    sys.path.insert(0,str(ROOT/'.vision'))
import cv2
import numpy as np
from scenedetect import ContentDetector
FF = next((ROOT/'.runtime/imageio_ffmpeg/binaries').glob('ffmpeg*.exe'), None)
if not FF:
    try:
        import imageio_ffmpeg
        FF = imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        FF = shutil.which('ffmpeg')
EFFECTS = {
    'detail':'unsharp=5:5:0.65:3:3:0',
    'focus':"gblur=sigma=6:enable='lt(t,0.08)',gblur=sigma=2.5:enable='between(t,0.08,0.17)'",
    'vignette':'vignette=angle=PI/5',
    'warm':'colorbalance=rm=0.045:bm=-0.04',
    'mono':'hue=s=0',
}
SIZES = {'9:16':(1080,1920), '1:1':(1080,1080), '16:9':(1920,1080), '3:4':(1080,1440)}
PICTURES = {'.jpg','.jpeg','.png','.webp'}
VIDEOS = {'.mp4','.mov','.m4v','.webm'}
DEMO = ['01-外观.mp4','02-提手.mp4','03-杯身.jpg','04-三色.jpg','05-全景.jpg']
DEMO_PROMPT = ('剪一条15秒竖屏随行杯视频，依次展示外观、提手、杯身、三色和全景。加女声和轻快配乐。\n'
               '“出门，带上这抹橙”“一拎就走”“五百毫升随行杯”“三种颜色，随心挑”“今天选哪一款？”')

class RenderTimeout(ValueError):
    """Local transcoding deadline expired, with the child already stopped."""


def check_cancel(cancel):
    if cancel and cancel():
        raise InterruptedError('已停止本次渲染')


def run_encoder(cmd, cancel, timeout=180):
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    if cancel is None:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=timeout, creationflags=flags)
    check_cancel(cancel)
    deadline = time.monotonic() + timeout
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, creationflags=flags) as child:
        try:
            while True:
                check_cancel(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                try:
                    out, err = child.communicate(timeout=min(.15, remaining))
                except subprocess.TimeoutExpired:
                    continue
                check_cancel(cancel)
                return subprocess.CompletedProcess(cmd, child.returncode, out, err)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()


def media_path(path, *, extended=False):
    """Use Win32 extended syntax for local/UNC paths, keeping relative metadata portable."""
    path = Path(path)
    if os.name != 'nt' or str(path).startswith(('\\\\?\\', '\\\\.\\')):
        return path
    absolute = os.path.abspath(path)
    if not extended and len(absolute) < 248:
        return path
    if absolute.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + absolute[2:])
    return Path('\\\\?\\' + absolute)


def ff(*args, probe=False, cancel=None):
    if not FF:
        raise ValueError('缺少 FFmpeg，请先安装本机运行依赖')
    cmd = [FF, '-nostdin', '-y', '-hide_banner', '-loglevel', 'info' if probe else 'error',
           '-filter_complex_threads', '3', '-filter_threads', '3', *args]
    try:
        p = run_encoder(cmd, cancel)
    except subprocess.TimeoutExpired as exc:
        raise RenderTimeout('本机处理超时，已停止。请缩短原片或降低分辨率后重试。') from exc
    if p.returncode:
        raise ValueError('视频解码或编码失败，请检查素材格式与磁盘空间')
    return p.stderr.decode(errors='replace') if probe else p.stdout

def source(path):
    # Limit demuxers as well as protocols. Local inputs may be mislabeled.
    return ['-protocol_whitelist','file','-format_whitelist','mov,matroska,webm',
            '-threads','3','-i',media_path(path)]

def align_scene_cuts(cuts,samples):
    """Motion after a cut can push a merged detector event a few samples late."""
    aligned=[cuts[0]]
    for i,t in enumerate(cuts[1:-1],1):
        def difference(j):
            return cv2.mean(cv2.absdiff(samples[j-1],samples[j]))[:3]
        nearby=range(max(aligned[-1]+2,t-2),min(t+2,cuts[i+1]-2)+1)
        scores={j:sum(difference(j))/3 for j in nearby}
        best=max(scores,key=scores.get,default=t)
        if t in scores and scores[best]>max(36,1.45*scores[t]):
            t=best
        aligned.append(t)
    return aligned+[cuts[-1]]

def inspect(path, *, scratch=None):
    if path.suffix.lower() in PICTURES:
        stem = path.parent.name if path.stem=='media' else path.stem
        target = (scratch or path.parent) / (stem+'.still.png')
        try:
            with Image.open(path, formats=('PNG','JPEG','WEBP')) as img:
                if img.width * img.height > 48_000_000:
                    raise ValueError('请使用不超过 4800 万像素的图片')
                img = ImageOps.exif_transpose(img)
                img.thumbnail((3840,3840))
                bg = Image.new('RGB', img.size, 'white')
                rgba = img.convert('RGBA')
                bg.paste(rgba, mask=rgba.getchannel('A'))
                bg.save(target)
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError('图片无法读取，请换用 JPG、PNG 或 WebP') from exc
        return target, 0, []
    info = ff(*source(path), '-map','0:v:0','-frames:v','1','-f','null','-',probe=True)
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)',info)
    if not m:
        raise ValueError('无法确定视频时长，请转成普通 MP4')
    duration = int(m[1])*3600 + int(m[2])*60 + float(m[3])
    if not 0.12 <= duration <= 600:
        raise ValueError('单条视频支持 0.12 秒到 10 分钟')
    # Low-resolution proxy for cut detection. Detection precision is approximate.
    rate = 6
    raw = ff(*source(path), '-t',str(duration), '-an','-vf','fps=6,scale=128:72,format=bgr24',
             '-f','rawvideo','pipe:1')
    samples = np.frombuffer(raw,dtype=np.uint8).reshape((-1,72,128,3))
    detector = ContentDetector(min_scene_len=3)
    cuts = [0]
    quality = []
    for i,frame in enumerate(samples):
        cuts.extend(detector.process_frame(i,frame))
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        # A local heuristic for comparing frames, not a platform metric.
        score = np.mean(np.abs(cv2.Laplacian(gray,cv2.CV_32F)))
        quality.append(float(score + .5*gray.std() - .25*abs(gray.mean()-128)))
    cuts.append(len(samples))
    cuts=align_scene_cuts(cuts,samples)
    scenes = []
    for a,b in zip(cuts,cuts[1:]):
        if b <= a:
            continue
        end = duration if b == len(samples) else b/rate
        scores = quality[a:b]
        scenes.append((a/rate,end,float(np.median(scores)),(a+int(np.argmax(scores))+.5)/rate))
    if not scenes:
        raise ValueError('无法获取镜头画面')
    return path, duration, scenes

def select_start(length, scenes, seconds, occurrence):
    if length <= seconds:
        return 0
    # Keep cuts outside the selected segment where a long enough scene exists.
    complete = [s for s in scenes if s[1]-s[0] >= seconds]
    ranked = sorted(complete or scenes,key=lambda s:s[2],reverse=True)
    a,b,_,center = ranked[occurrence%len(ranked)]
    if not complete:
        return max(0,min(length-seconds,(a+b-seconds)/2))
    margin = min(1/6,(b-a-seconds)/2)
    if occurrence >= len(ranked):
        center = (a+b)/2 if (occurrence//len(ranked))%2 else b
    return max(a+margin,min(b-seconds-margin,center-seconds/2))

def subtitle(path, text, w, h, *, guanghe=False, accent=False, lower=False):
    layer = Image.new('RGBA',(w,h))
    draw = ImageDraw.Draw(layer)
    base = max(26, int(min(w,h) * (.077 if guanghe and accent else (.064 if guanghe else .061))))
    fontpath = Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/msyhbd.ttc'
    for size in range(base, max(10, int(min(w,h)*.032)), -2):
        font = ImageFont.truetype(str(fontpath), size)
        rows = ['']
        for ch in text:
            if draw.textlength(rows[-1]+ch, font=font) > w*.82:
                rows.append('')
            rows[-1] += ch
        if len(rows)<=2 and (not guanghe or len(rows)==1 or
                (len(rows[-1])>=3 and rows[-1][0] not in '。，？！、：…')):
            break
    for i,row in enumerate(rows):
        if guanghe:
            # Follow the reference film's type and leave the central action clear.
            y = int(h * (.73 if lower else .15) + (i-(len(rows)-1)/2)*size*1.35)
            draw.text((w/2,y),row,font=font,anchor='mm',fill='#ffe331' if accent else '#fffcf4',
                      stroke_width=max(1,size//11),stroke_fill='#150f09')
            continue
        y = int(h*.845 + (i-(len(rows)-1)/2)*size*1.42)
        width = draw.textlength(row,font=font)
        draw.rounded_rectangle((w/2-width/2-25, y-size*.68, w/2+width/2+25,y+size*.73),
                               radius=14,fill=(25,21,19,204))
        draw.text((w/2,y),row,font=font,anchor='mm',fill='white')
    layer.save(path)

def speak(text, path):
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        voice = win32com.client.Dispatch('SAPI.SpVoice')
        voices = voice.GetVoices('Language=804')
        if not voices.Count:
            raise ValueError('未找到系统中文语音，请关闭配音后再试')
        voice.Voice = voices.Item(0)
        stream = win32com.client.Dispatch('SAPI.SpFileStream')
        stream.Open(str(path.resolve()),3,False)
        try:
            voice.AudioOutputStream = stream
            voice.Rate = 1
            voice.Speak(text,16)  # SVSFIsNotXML
        finally:
            stream.Close()
    finally:
        pythoncom.CoUninitialize()
    with wave.open(str(path),'rb') as wav:
        return wav.getnframes() / wav.getframerate()

def clean_edges(path,start,end,length):
    """Refine 6 fps boundaries before interpolating short source shots."""
    if not .6<=end-start<=4 or (start==0 and end==length):
        return start,end
    origin=max(0,start-.2)
    raw=ff('-ss',str(origin),*source(path),'-t',str(end+.2-origin),'-an',
           '-vf','fps=30,scale=80:48,format=rgb24','-f','rawvideo','pipe:1')
    proxy=np.frombuffer(raw,dtype=np.uint8).reshape(-1,48,80,3)
    changes=np.abs(np.diff(proxy.astype(np.int16),axis=0)).mean(axis=(1,2,3))
    times=origin+(1+np.arange(len(changes)))/30
    def edge(t,direction):
        window=np.where(abs(times-t)<=.16)[0]
        if not len(window):
            return t
        peak=window[changes[window].argmax()]
        if changes[peak]<18:
            return t+direction*.07
        return float(times[peak])+direction*.035
    return edge(start,1) if start>0 else start,edge(end,-1) if end<length else end

def video_info(path, *, cancel=None):
    info=ff(*source(path),'-map','0:v:0','-frames:v','1','-f','null','-',probe=True,cancel=cancel)
    video=next((line for line in info.splitlines() if 'Video:' in line and 'wrapped_avframe' not in line),'')
    dimensions=re.search(r'\b(\d{2,5})x(\d{2,5})\b',video)
    rate=re.search(r'([\d.]+) fps',video)
    if not dimensions or not rate:
        raise ValueError('无法读取素材的尺寸或帧率，请检查原片')
    w,h=map(int,dimensions.groups())
    if re.search(r'rotation of -?(90|270)\.0',info):
        w,h=h,w
    return w,h,float(rate[1])


def framing_cost(width,height,target):
    """Small tie breaker for equally relevant footage, never a replacement for subject matching."""
    x,y=target[0]/width,target[1]/height
    return min(2.5,2*(1-min(x,y)/max(x,y))+max(0,max(x,y)-1.5)*.7)


def protected_fit(shot, size, fit, video):
    width,height,rate=video
    box=shot.framing
    x=width*(box.right-box.left if box else 1)
    y=height*(box.bottom-box.top if box else 1)
    factors=(size[0]/x,size[1]/y)
    cover=max(factors)
    zoom=cover if fit=='cover' else min(min(factors),1.5)
    return dict(width=width,height=height,fps=rate,protected=False,fit=fit,
                zoom=round(zoom,2),requestedZoom=round(cover,2),
                visibleFraction=round(min(factors)/cover,3) if fit=='cover' else 1)


MAX_FOREGROUND_ZOOM = 1.50


def safe_picture(video, size, bounds, fit):
    """Protect the selected rectangle. Do not restore excluded captions or cut either edge."""
    width, height, rate = video
    left, top, right, bottom = bounds
    # The input crop and output raster both use even chroma dimensions.
    cw = 2 * int(width * (right-left) / 2 + 1e-7)
    ch = 2 * int(height * (bottom-top) / 2 + 1e-7)
    if min(cw, ch) < 2:
        raise ValueError('取景区域不足，请扩大范围或更换原片')
    w, h = size
    cover = max(w/cw, h/ch)
    inside = min(w/cw, h/ch)
    reasons = []
    if cover > MAX_FOREGROUND_ZOOM:
        reasons.append('超出放大上限')
    if cw*h != ch*w:
        reasons.append('铺满会裁去画面边缘')
    protected = fit == 'cover' and bool(reasons)
    scale = min(inside, MAX_FOREGROUND_ZOOM)
    fw, fh = (2*int(n*scale/2+1e-7) for n in (cw,ch))
    if min(fw, fh) < 2:
        raise ValueError('画面比例异常，请更换原片或调整取景区域')
    return dict(width=width, height=height, fps=rate, protected=protected,
                fit='contain' if protected else fit, requestedFit=fit,
                requestedZoom=round(cover, 3), zoom=round(max(fw/cw, fh/ch), 3),
                requestedVisibleFraction=round(inside/cover, 4), visibleFraction=1,
                foreground=[fw, fh], sourceCrop=[cw,ch], protection=reasons if protected else [])


def preflight(edit, profiles):
    """Decide all video layouts before any clip is encoded, including reselected shots."""
    result = []
    for shot in edit.shots:
        if shot.generated or shot.source not in profiles:
            result.append(None)
            continue
        box = shot.framing
        bounds = (box.left,box.top,box.right,box.bottom) if box else (0,0,1,1)
        result.append(safe_picture(profiles[shot.source], SIZES[edit.ratio], bounds, edit.fit))
    return result


def soft_background(size, foreground, prefix):
    """Use the same permitted pixels for the blurred canvas and the sharp foreground."""
    w,h = size
    fw,fh = foreground
    # Feather only *outside* the sharp frame. A hard seam against a scaled
    # background can look like a baked-in bar, especially on moving edges.
    x = min((w-fw)//4*2, fw//4*2, 48)
    y = min((h-fh)//4*2, fh//4*2, 48)
    if not x and not y and (fw,fh)==(w,h):
        return f'scale={fw}:{fh}:flags=lanczos,setsar=1'
    layers = (f'split=2[{prefix}bg][{prefix}fg];'
              f'[{prefix}bg]scale={max(8,w//6)}:{max(8,h//6)}:flags=area,gblur=sigma=9,'
              f'scale={w}:{h},setsar=1[{prefix}canvas];'
              f'[{prefix}fg]scale={fw}:{fh}:flags=lanczos,setsar=1')
    if x or y:
        width, height = fw+2*x, fh+2*y
        a = f'min(X,W-1-X)/{x}' if x else '1'
        b = f'min(Y,H-1-Y)/{y}' if y else '1'
        layers += (f',format=yuv420p,pad={width}:{height}:{x}:{y},'
                   f'fillborders=left={x}:right={x}:top={y}:bottom={y}:mode=smear[{prefix}extended];'
                   f'nullsrc=s={width}x{height},trim=end_frame=1,format=gray,'
                   f"geq=lum='255*min(1,min({a},{b}))'[{prefix}alpha];"
                   f'[{prefix}extended][{prefix}alpha]alphamerge')
    return (layers + f'[{prefix}sharp];'
            f'[{prefix}canvas][{prefix}sharp]overlay=(W-w)/2:(H-h)/2:shortest=1')


def focus_offset(samples,horizontal,fraction):
    """One stable crop for the shot. Look for sustained edges, colour contrast and action."""
    # Work along the axis which will be cropped. Weak or split evidence favours the centre.
    scale=96
    signals=[]
    previous=None
    for rgb in samples:
        pixels=cv2.resize(rgb,(scale,scale),interpolation=cv2.INTER_AREA)
        gray=cv2.cvtColor(pixels,cv2.COLOR_RGB2GRAY).astype(np.float32)
        edges=np.abs(cv2.Sobel(gray,-1,1,0))+np.abs(cv2.Sobel(gray,-1,0,1))
        lab=cv2.cvtColor(pixels,cv2.COLOR_RGB2LAB).astype(np.float32)
        contrast=np.linalg.norm(lab-np.median(lab,axis=(0,1)),axis=2)
        energy=np.minimum(edges/200,1)+np.minimum(contrast/90,1)
        if previous is not None:
            energy+=np.minimum(abs(gray-previous)/48,1)
        previous=gray
        energy[:3]=energy[-3:]=0
        energy[:,:3]=energy[:,-3:]=0
        signals.append(energy.mean(axis=0 if horizontal else 1))
    if not signals:
        return .5
    activity=np.median(signals,axis=0)
    width=max(2,min(scale-1,round(scale*fraction)))
    total=activity.sum()
    if total<1:
        return .5
    # Prefer keeping the detail away from the cut lines, not just inside them.
    scores=np.convolve(activity,.35+.65*np.hanning(width),'valid')/total
    offsets=np.linspace(0,1,len(scores))
    scores-=.4*(offsets-.5)**2
    best=int(scores.argmax())
    return float(offsets[best]) if scores[best]-scores[len(scores)//2]>.015 else .5


def shot_offset(path,shot,start,duration,profile,size):
    box=shot.framing
    left,top,right,bottom=(box.left,box.top,box.right,box.bottom) if box else (0,0,1,1)
    horizontal=profile['width']*(right-left)*size[1]>profile['height']*(bottom-top)*size[0]
    # Use only frames in the selected interval, before any new captions are drawn.
    proxy=ff('-ss',str(start),*source(path),'-an','-t',str(duration),'-frames:v','3',
             '-vf',f'fps=3/{duration:.6f},scale=160:160:flags=area,format=rgb24','-f','rawvideo','pipe:1')
    samples=np.frombuffer(proxy,np.uint8).reshape(-1,160,160,3)
    sample_area=samples[:,int(top*160):int(bottom*160),int(left*160):int(right*160)]
    shift=focus_offset(sample_area,horizontal,profile['visibleFraction'])
    return (shift,.5) if horizontal else (.5,shift)


def segment(media, edit, shot, frames, occurrence, dest, tail=0, window=None, fps=FPS, video=None, layout=None):
    w,h = SIZES[edit.ratio]
    seconds = (frames+tail)/fps
    fit=edit.fit
    foreground=f'{w}:{h}'
    if video:
        profile=layout or protected_fit(shot,(w,h),fit,video)
        fit=profile['fit']
        if layout:
            foreground=':'.join(map(str,profile['foreground']))
        elif fit=='contain':
            frame=shot.framing
            cw=video[0]*(frame.right-frame.left if frame else 1)
            ch=video[1]*(frame.bottom-frame.top if frame else 1)
            foreground=f'{max(2,min(w,int(cw*.75)*2))}:{max(2,min(h,int(ch*.75)*2))}'
        if window is not None:
            window['picture']=profile
    path,length,candidates = media
    stretch=1
    if length:
        if shot.anchor is None:
            start = select_start(length,candidates,seconds,occurrence)
            end = length
        else:
            span = next((s for s in candidates if s[0] <= shot.anchor < s[1]),None)
            if span is None:
                raise ValueError('素材时间点已失效，请重新生成分镜')
            a,end = span[:2]
            if edit.action_edit:
                a,end=clean_edges(path,a,end,length)
            if shot.clip_range:
                a=max(a,shot.clip_range.start)
                end=min(end,shot.clip_range.end)
                if end-a<.4 or seconds>(end-a)*1.45+.15:
                    raise ValueError('标注片段可用时长不足，请扩大范围或更换素材。')
            start = max(a,min(end-seconds,shot.anchor-seconds/2))
            if edit.placement=='feed' and seconds>end-start:
                # A slight slow-down at a cut is less distracting than a frozen last frame.
                stretch=min(1.45 if edit.action_edit else 1.32,seconds/max(.05,end-start))
        if window is not None:
            window.update(inPoint=round(start,3),outPoint=round(min(end,start+seconds/stretch),3),
                          speed=round(1/stretch,3))
        inputs = ['-ss',str(start),'-t',str(end-start), *source(path)]
    else:
        inputs = ['-loop','1','-framerate',str(fps),'-i',path]
    common = '[0:v]'
    if stretch>1:
        common+=f'setpts={stretch:.6f}*(PTS-STARTPTS),'
    if shot.framing and not shot.generated:
        box=shot.framing
        common += (f'crop=iw*{box.right-box.left:.6f}:ih*{box.bottom-box.top:.6f}:'
                   f'iw*{box.left:.6f}:ih*{box.top:.6f},')
    interpolate=edit.action_edit and stretch>1.06 and end-start>=.45
    if interpolate:
        # Interpolate inside the source shot before captions, with no cross-cut blending.
        common+=("scale=w='min(iw,1080)':h='min(ih,1080)':force_original_aspect_ratio=decrease:"
                 "force_divisible_by=2,format=yuv420p,tpad=stop_mode=clone:stop_duration=0.18,"
                 f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,")
    common += f'fps={fps},setsar=1,tpad=stop_mode=clone:stop_duration={seconds},'
    if layout and layout['protected']:
        graph = common + soft_background((w,h), layout['foreground'], 'safe') + '[scene]'
    elif shot.poster and not shot.generated:
        graph = (common + f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                 f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0xf5f3e9[scene]')
    elif fit == 'cover':
        crop=f'crop={w}:{h}'
        if length and edit.action_edit and shot.aim:
            y0,y1=shot.aim
            focus=f'({y0:.5f}+({y1-y0:.5f})*(1-cos(PI*n/{max(1,frames-1)}))/2)'
            if shot.model_clip and '端着' in shot.query and w>h and frames>=24:
                # A vertical presentation cannot fit the face and tray in a wide crop.
                # Cut to the tray on the gesture instead of panning across the face.
                focus=f'if(lt(n,{round(frames*.43)}),.22,.68)'
            crop+=f":(iw-ow)/2:'max(0,min(ih-oh,ih*{focus}-oh/2))'"
        elif length and video and profile['visibleFraction']<.93 and not shot.aim:
            dx,dy=shot_offset(path,shot,start,min(end-start,seconds/stretch),profile,(w,h))
            profile['cropOffset']=[round(dx,3),round(dy,3)]
            crop+=f':(iw-ow)*{dx:.6f}:(ih-oh)*{dy:.6f}'
        graph = common + f'scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2:flags=lanczos,{crop}[scene]'
    else:
        graph = (common + f'scale={foreground}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,'
                 f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x171717[scene]')
    label = 'scene'
    if not length and shot.motion != 'hold' and (not shot.poster or shot.generated):
        # Allow room for the zoom on an explicitly uncropped still.
        start = '1' if shot.motion=='push' else '1.10'
        step = '+' if shot.motion=='push' else '-'
        if fit=='contain':
            graph += (f';[scene]scale={int(w/2.2)*2}:{int(h/2.2)*2},'
                      f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x171717[border]')
            label = 'border'
        phase=f'on/{max(1,frames+tail-1)}'
        zoom=f'{start}{step}0.10*{phase}'
        center='0.5'
        if edit.placement=='feed' and shot.framing:
            ease=f'(1-cos(PI*{phase}))/2'
            zoom=f'1.16-0.16*{ease}' if shot.motion=='pull' else f'1+0.16*{ease}'
            center='.28' if shot.motion=='pull' else '.64'
        graph += (f';[{label}]scale={w*2}:{h*2},format=yuv444p,'
                  f"zoompan=z='{zoom}':x='iw/2-iw/zoom/2':"
                  f"y='(ih-ih/zoom)*{center}':d={frames+tail}:s={w}x{h}:fps={fps}[motion]")
        label = 'motion'
    if shot.effect != 'clean':
        graph += f';[{label}]{EFFECTS[shot.effect]}[styled]'
        label = 'styled'
    caption=edit.subtitles and shot.text.strip() and (not shot.poster or shot.generated)
    synthetic=edit.local_animation and length and path.parent==dest.parent and path.name.startswith('wan')
    if caption or synthetic or shot.illustration:
        title = dest.with_suffix('.png')
        opening = shot is edit.shots[0]
        if caption:
            subtitle(title, shot.text.strip(), w,h,guanghe=edit.placement=='feed',
                     accent=opening or shot is edit.shots[-1],
                     lower=opening or shot.model_clip or edit.action_edit or synthetic)
        if synthetic or shot.illustration:
            layer=Image.open(title).convert('RGBA') if caption else Image.new('RGBA',(w,h))
            fontpath=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/msyhbd.ttc'
            ImageDraw.Draw(layer).text((w*.05,h*.06),'AI 合成演示' if synthetic else '场景示意',fill='white',
                                      font=ImageFont.truetype(str(fontpath),max(24,round(min(w,h)*.035))),
                                      stroke_width=3,stroke_fill='black')
            layer.save(title)
        inputs += ['-i',title]
        graph += f";[{label}][1:v]overlay=0:0:enable='lt(n,{frames})'[captioned]"
        label = 'captioned'
    # Normalize before stream-copy concat. JPEG and phone clips can otherwise
    # switch pixel format and color range partway through a single track.
    graph += (f';[{label}]setsar=1,scale=iw:ih:in_range=auto:out_range=tv:'
              'out_color_matrix=bt709,format=yuv420p,'
              'setparams=range=limited:colorspace=bt709:color_primaries=bt709:color_trc=bt709[out]')
    ff(*inputs, '-filter_complex',graph, '-map','[out]','-frames:v',str(frames+tail),
       '-an','-c:v','libx264','-chroma_sample_location','left','-x264-params','chromaloc=0',
       '-threads','5','-crf','16' if video else '19','-preset','fast' if video else 'veryfast',dest)
    return interpolate

def transition_group(parts, lengths, shots, dest, fps=FPS):
    inputs, filters = [], []
    offset = 0
    last = 'in0'
    for i,part in enumerate(parts):
        inputs.extend(['-threads','2','-i',part])
        filters.append(f'[{i}:v]fps={fps},format=yuv444p[in{i}]')
        if i:
            mode = 'fade' if shots[i].transition=='dissolve' else shots[i].transition
            filters.append(f'[{last}][in{i}]xfade=transition={mode}:duration={shots[i].overlap/fps}:'
                           f'offset={offset/fps:.8f}[mix{i}]')
            last = f'mix{i}'
        offset += lengths[i]
    filters.append(f'[{last}]format=yuv420p,setsar=1[out]')
    ff(*inputs,'-filter_complex',';'.join(filters),'-map','[out]','-frames:v',str(offset),
       '-an','-c:v','libx264','-threads','5','-crf','18','-preset','veryfast',
       '-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709',
       '-chroma_sample_location','left','-x264-params','chromaloc=0',dest)

def feed_voice(edit,tmp):
    """Batch local narration in a subprocess so the vision DLLs stay isolated."""
    import score
    lines=[(i,s.text.strip()) for i,s in enumerate(edit.shots) if s.text.strip()]
    if not lines or not (ROOT/'models/melo/model.int8.onnx').is_file():
        return {}
    import hashlib
    takes={i:ROOT/'audio'/'reviewed'/(hashlib.sha256(text.encode()).hexdigest()+'.wav') for i,text in lines}
    if all(path.is_file() for path in takes.values()):
        return {i:(path,len(score.read(path))/score.SR) for i,path in takes.items()}
    spec={'lines':[text for _,text in lines],'speed':.95 if edit.action_edit else 1.0}
    paths={}
    try:
        subprocess.run([sys.executable,'-X','utf8',ROOT/'voiceover.py',tmp],cwd=ROOT,
                       input=json.dumps(spec).encode(),capture_output=True,timeout=165,
                       check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        for j,(i,_) in enumerate(lines):
            samples=score.read(tmp/f'line{j}.wav')
            active=np.flatnonzero(abs(samples)>.004)
            if not len(active):
                continue
            samples=samples[max(0,active[0]-2400):active[-1]+3500]
            path=tmp/f'narrated{i}.wav'
            score.write(path,samples*.78/np.max(abs(samples)))
            paths[i]=(path,len(samples)/score.SR)
    except (OSError,subprocess.SubprocessError,ValueError,wave.Error):
        logging.warning('Local neural narration unavailable, using system speech')
        return {}
    return paths if len(paths)==len(lines) else {}

def prepare_voice(edit, tmp, update):
    durations = [0.0] * len(edit.shots)
    narration = 0
    clips = []
    if edit.voice and edit.narration:
        path = ROOT/'audio'/edit.narration
        if not path.is_file():
            raise ValueError('所选旁白不存在，请重新生成')
        with wave.open(str(path),'rb') as wav:
            narration = wav.getnframes()/wav.getframerate()
        clips.append((path, narration, 0, len(edit.shots)))
    elif edit.voice:
        update(3,'正在合成配音并自动对齐镜头')
        prepared=feed_voice(edit,tmp) if edit.placement=='feed' else {}
        for i, shot in enumerate(edit.shots):
            if shot.text.strip():
                update(3 + int(8*i/len(edit.shots)), '正在合成配音并自动对齐镜头')
                if i in prepared:
                    path,durations[i]=prepared[i]
                else:
                    path = tmp/f'speech{i}.wav'
                    durations[i] = speak(shot.text.strip(), path)
                clips.append((path, durations[i], i, phrase_end(edit,i)))

    times = align_voice(edit, durations, narration)
    tracks, graph, labels = [], [], []
    for number, (path, duration, start, stop) in enumerate(clips, 1):
        available = (times[stop] - times[start]) / FPS - VOICE_MARGIN
        rate = max(1, duration / available)
        speed = f'atempo={rate:.7f},' if rate > 1 else ''
        delay = round(times[start]*1000/FPS) + 65
        tracks.extend(['-i', path])
        graph.append(f'[{number}:a]{speed}adelay={delay}:all=1[v{number}]')
        labels.append(f'[v{number}]')
    return times, tracks, graph, labels

def review_movie(path,shots,times,animated=False):
    """Check the decoded, subtitled frames locally before publishing the file."""
    import matching,movement
    raw=ff('-i',path,'-an','-vf','fps=8,scale=224:224,format=rgb24','-f','rawvideo','pipe:1')
    frames=np.frombuffer(raw,dtype=np.uint8).reshape(-1,224,224,3)
    samples=[]
    warnings=[]
    action_time=0
    for i,(a,b) in enumerate(zip(times,times[1:])):
        group=frames[round(a*8/FPS):round(b*8/FPS)]
        if shots[i].anchor is not None or animated:
            action_time+=(b-a)*movement.motion_ratio(group)
        middle=group[:,52:170,14:-14]
        if not len(group) or middle.max()<9:
            raise ValueError(f'成片第 {i+1} 镜未检测到有效画面，已停止保存')
        if shots[i].anchor is not None and len(group)>=6:
            delta=np.abs(np.diff(middle.astype(np.float32),axis=0))
            if np.max(delta[-5:].mean(axis=(1,2,3)))<.25:
                warnings.append(f'第{i+1}镜末尾静止')
        samples.append(matching.Candidate(i,0,None,0,group[len(group)//2]))
    scores=matching.similarities([s.query or s.purpose or '商品' for s in shots],samples)
    for i,row in enumerate(scores):
        # Relative similarity is a review hint, never evidence of a product claim.
        if row.max()-row[i]>7:
            warnings.append(f'第{i+1}镜建议核对主体')
    import quality
    if all(hasattr(shot,'text') for shot in shots):
        warnings.extend(quality.inspect_cropped(shots,frames,times,FPS))
    ratio=action_time/times[-1]
    message=f'抽检{len(samples)}镜，约{ratio:.0%}的时段有局部动作。'
    if ratio<.2:
        warnings.insert(0,'实拍动作不足，当前为图文预览')
    if animated:
        message='AI 合成演示 · '+message
    return message+'，'.join(warnings)

def plan_render(edit, files):
    if any(s.source >= len(files) for s in edit.shots):
        raise ValueError('请检查素材与分镜的对应关系')
    profiles={}
    if edit.placement=='feed' and not edit.local_animation:
        for i in {s.source for s in edit.shots if not s.generated}:
            if files[i].suffix.lower() in VIDEOS:
                profiles[i]=video_info(files[i])
    return profiles, preflight(edit, profiles)


def render(edit, files, tmp, output, update, *, prepared=None):
    count = len(edit.shots)
    profiles, layouts = plan_render(edit, files) if prepared is None else prepared
    if profiles:
        protected=sum(bool(p and p['protected']) for p in layouts)
        update(5,f'构图预检 · {protected} 镜保留完整取景区域')
    times, tracks, graph, labels = prepare_voice(edit, tmp, update)
    animated=False
    if edit.local_animation:
        import wan_local
        edit=edit.model_copy(deep=True)
        files=list(files)
        animated=wan_local.animate(edit,files,times,tmp,update)
    seconds = times[-1] // FPS
    clock=times
    fps=FPS
    if profiles:
        # Convert absolute boundaries once, never accumulate rounding errors across cuts.
        rate=max(v[2] for v in profiles.values())
        fps=max(24,min(60,round(rate)))
        times=[round(t*fps/FPS) for t in clock]
        update(10,f'画质保护 · {fps} 帧/秒，已预检画面边缘和放大倍率')
    timing = {'cuts':[frame / fps for frame in times], 'seconds':seconds,'fps':fps,
              'voiced':bool(labels),'animated':animated}
    group, lengths = [], []
    cache, used, parts = {}, {}, []
    for j,shot in enumerate(edit.shots):
        if shot.scene_prompt and not shot.generated:
            raise ValueError(f'第 {j+1} 镜还没有生成画面，请生成或改用本地素材')
        index = shot.generated or shot.source
        progress = 11+int(75*j/count)
        update(progress,f'准备镜头 {j+1} / {count}')
        a,b = times[j:j+2]
        if index not in cache:
            update(progress,f'分析第 {j+1} 镜素材')
            try:
                if shot.generated:
                    import artwork
                    src = artwork.path(shot.generated)
                    if not src.is_file():
                        raise ValueError('生成图已移走，请重新选择')
                else:
                    src = files[index]
                cache[index] = inspect(src,scratch=tmp)
            except ValueError as exc:
                raise ValueError(f'第 {j+1} 镜素材：{exc}') from exc
        update(progress+1,f'剪辑镜头 {j+1} / {count}')
        part = tmp/f'clip{j}.mp4'
        next_shot = edit.shots[j+1] if j+1<count else None
        tail = next_shot.overlap if next_shot and next_shot.transition!='cut' else 0
        if fps!=FPS:
            tail=round(tail*fps/FPS)
        display=shot
        # Blank script entries intentionally clear the previous subtitle.
        window={}
        timing.setdefault('windows',[]).append(window)
        if segment(cache[index],edit,display,b-a,used.get(index,0),part,tail,window,fps,profiles.get(index),layouts[j]):
            timing.setdefault('interpolated',[]).append(j+1)
        used[index] = used.get(index,0)+1
        group.append(part)
        lengths.append(b-a)
        if tail:
            continue
        if len(group)>1:
            update(progress+1,'正在合成镜头转场')
            part = tmp/f'group{j}.mp4'
            group_shots=edit.shots[j+1-len(group):j+1]
            if fps!=FPS:
                group_shots=[s.model_copy(update={'overlap':round(s.overlap*fps/FPS)}) for s in group_shots]
            transition_group(group,lengths,group_shots,part,fps)
        group, lengths = [], []
        parts.append(f"file '{part.name}'\n")
    update(90, '合并画面与声音')
    playlist = tmp/'list.txt'
    playlist.write_text(''.join(parts),encoding='ascii')
    if edit.music:
        song = ROOT/'audio'/edit.track if edit.track else ROOT/'demo/steps.wav'
        if edit.placement=='feed' and not edit.track and edit.timing=='even':
            import score
            song=tmp/'backing.wav'
            if edit.review:
                score.action_score(song,seconds,timing['cuts'],edit.shots)
            else:
                score.generate(song,seconds,'轻快上新',120,328)
        if not song.is_file():
            raise ValueError('配乐文件已移动，请重新生成')
        tracks.extend(['-stream_loop','-1','-i',song])
        volume = (0.17 if edit.placement=='feed' else 0.28) if labels else 0.63
        graph.append(f'[{len(labels)+1}:a]volume={volume},afade=t=out:st={seconds-.8}:d=0.8[m]')
        labels.append('[m]')
    if labels:
        graph.append(''.join(labels)+f'amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.95,apad[a]')
        tracks.extend(['-filter_complex',';'.join(graph),'-map','0:v:0','-map','[a]','-c:a','aac',
                       '-ar','44100','-ac','2','-b:a','160k'])
    final = tmp/'merged.mp4'
    ff('-f','concat','-safe','1','-i',playlist,*tracks,'-c:v','copy','-t',str(seconds),
       '-movflags','+faststart',final)
    update(97,'核对成片时长')
    info = ff('-i',final,'-map','0:v:0','-c','copy','-f','null','-',probe=True)
    m = re.search(r'frame=\s*(\d+).*?Lsize=', info)
    if not m or int(m[1]) != times[-1] or (labels and 'Audio: aac' not in info):
        raise ValueError('成片帧数或音轨不完整，请检查素材后重试')
    if edit.review and edit.placement=='feed':
        update(98,'本机 AI 抽检成片与商品镜头')
        timing['review']=review_movie(final,edit.shots,clock,animated)
        if timing.get('interpolated'):
            numbers='、'.join(map(str,timing['interpolated']))
            timing['review']+=f' 第{numbers}镜已做运动补帧。'
    final.rename(output)
    return timing

