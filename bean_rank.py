"""Original 9:16 black-soybean edits. All cue points are in frames at 30 fps."""
from functools import lru_cache
from pathlib import Path
import json
import math
import shutil
import subprocess
import sys
import tempfile

from bean_film import ROOT, DEST, FF, RATE, cv, np, Image, ImageFont, ImageDraw, font
from bean_film import ff, crop, image_sources, smooth, liquid, composite
from score import Music, SR, read, write

W, H = 1080, 1920
PREFIX = {'short': '04-早餐换一杯-10秒', 'story': '05-这杯用的什么豆-16秒'}
PREFIX.update(traffic='06-引流-黑豆里面什么颜色-11秒', sale='07-成交-一罐多少克-18秒')
VOICE = [
    '这杯豆浆用的是哪种豆子？','看这一勺。','外面是黑的，','仔细看，里面是绿色的。',
    '这就是绿芯黑豆。','一罐八百克。','明早，给吐司换个搭配吧。','来一杯热乎的黑豆浆。'
]
CUT = {
    'short': [(42,'breakfast'),(26,'hands'),(61,'impact'),(44,'lift'),
              (36,'grain'),(33,'bowl'),(58,'wide')],
    'story': [(81,'impact'),(40,'lift'),(39,'grain'),(64,'heart'),
              (53,'bowl'),(51,'label'),(50,'breakfast'),(27,'hands'),(75,'wide')],
    'traffic': [(52,'lift'),(54,'grain'),(40,'heart'),(34,'core'),
                (45,'breakfast'),(24,'hands'),(48,'wide'),(33,'bowl')],
    'sale': [(43,'breakfast'),(22,'hands'),(68,'package'),(53,'lift'),
             (38,'heart'),(26,'core'),(44,'impact'),(52,'wide'),
             (39,'bowl'),(60,'pan'),(95,'size')]
}
SPEECH = [0,81,121,160,224,277,328,405]
SUBS = [(0,'这杯豆浆'),(20,'用的是哪种豆子？'),(81,'看这一勺'),(121,'外面是黑的'),
        (160,'仔细看，里面是绿色的'),(224,'这就是绿芯黑豆'),(277,'一罐 800 克'),
        (328,'明早，给吐司换个搭配吧'),(405,'来一杯热乎的黑豆浆')]
BOARD_LINES = ["这一勺黑豆，里面也是黑的吗？","凑近看，","是绿色的。","明早打豆浆，","你会选这种绿芯黑豆吗？","早餐想自己打豆浆？","先看看这款东北黑豆。","外面是黑色的豆皮。","里面，是绿色的豆芯。","早上打成豆浆，配一片吐司。","下单前，别忘了看一眼规格。","这一罐，净含量八百克。"]
BOARD_CUES = {'traffic':[0,76,111,184,235], 'sale':[0,65,133,186,250,356,449]}
BOARD_SUBS = {
    'traffic':[(0,'这一勺黑豆'),(28,'里面也是黑的吗？'),(76,'凑近看'),(106,'是绿色的'),
               (180,'明早打豆浆'),(235,'你会选这种绿芯黑豆吗？')],
    'sale':[(0,'早餐想自己打豆浆？'),(65,'先看看这款东北黑豆'),(133,'外面是黑色的豆皮'),
            (186,'里面是绿色的豆芯'),(250,'早上打成豆浆'),(294,'配一片吐司'),
            (346,'下单前'),(385,'别忘了看一眼规格'),(445,'这一罐，净含量 800 克')]
}


def spoon_mesh(photo):
    # Trace the visible rim and uppermost row of beans on the supplied plate.
    upper=[(58,582),(72,541),(94,520),(89,500),(93,468),(111,454),(168,440),
           (176,413),(193,378),(216,355),(265,349),(293,337),(315,303),(338,288),
           (363,266),(400,254),(431,260),(455,273),(476,264),(501,262),(536,271),
           (552,252),(583,231),(611,226),(643,235),(668,265),(698,250),(735,244),
           (765,253),(797,286),(821,301),(834,325),(874,333),(903,348),(916,370),
           (972,361),(1040,345),(1079,331)]
    lower=[(1079,525),(1000,601),(930,681),(864,745),(777,801),(699,830),
           (633,847),(533,858),(433,858),(333,847),(240,823),(164,782),
           (102,716),(68,654)]
    points=np.int32(upper+lower)+[360,750]
    mask=np.zeros(photo.shape[:2],np.uint8)
    cv.fillPoly(mask,[points.astype(np.int32)],255)
    mask=cv.GaussianBlur(mask,(0,0),3.9)
    return np.dstack([photo,mask])


def scoop(src, u):
    # A short arc from the tabletop toward the lens. Depth affects both scale
    # and focus. Keep the background camera independent of the wooden spoon.
    if 'mesh' not in src:
        src['mesh']=spoon_mesh(src['2v'])
    back=crop(src['3v'],884-29*u,1309,550,135,240)
    back=cv.GaussianBlur(back,(0,0),6.2)
    frame=cv.resize(back,(W,H),interpolation=cv.INTER_CUBIC)
    pts=np.float32([[410,970],[1410,970],[1410,1615],[410,1615]])
    # Physical pitch and roll about the spoon handle in a pinhole camera.
    center=np.float32([870,1290])
    x,y=(pts-center).T
    pitch=.17*(1-u)-.06*u
    roll=-.14+.22*u
    z=1930-600*u+np.sin(pitch)*y
    scale=2180/z
    yc=y*np.cos(pitch)
    screen=np.stack([(x*np.cos(roll)-yc*np.sin(roll))*scale+579-110*u,
                     (x*np.sin(roll)+yc*np.cos(roll))*scale+1475-490*u-50*np.sin(u*np.pi)],1)
    matrix=cv.getPerspectiveTransform(pts,screen.astype(np.float32))
    obj=cv.warpPerspective(src['mesh'],matrix,(W,H),flags=cv.INTER_LINEAR)
    if u<.39:
        obj=cv.GaussianBlur(obj,(0,0),.35+5*(1-smooth(u/.39)))
    composite(frame,obj,0,0)
    return frame


@lru_cache(64)
def words(text,size,shade):
    face=font('msyhbd.ttc',size)
    top=Image.new('RGBA',(W,size*2))
    draw=ImageDraw.Draw(top)
    ink='#ffe331' if shade=='yellow' else '#fffcf4'
    draw.text((W/2,size),text,font=face,anchor='mm',fill=ink,stroke_width=max(3,size//11),
              stroke_fill='#150f09')
    return cv.cvtColor(np.asarray(top),cv.COLOR_RGBA2BGRA)


def caption(frame,mode,k,key):
    if mode in BOARD_SUBS:
        cue,line=next(pair for pair in reversed(BOARD_SUBS[mode]) if pair[0]<=k)
        accent=cue in (0,28,106,186,235,445)
        sz=76 if accent else 66
        # Keep a line in one position even when it spans two shots.
        lower={'traffic':(106,180,235),'sale':(0,186)}
        y=1400 if cue in lower[mode] else 263
        composite(frame,words(line,sz,'yellow' if accent else 'white'),0,y-sz)
    elif mode=='short':
        for y,line in [(195,'明早的豆浆'),(303,'试试用黑豆打')]:
            composite(frame,words(line,94,'yellow'),0,y-94)
    else:
        line=next(s for f,s in reversed(SUBS) if k>=f)
        sz=72 if k<81 else 65
        y=1435 if key in ('breakfast','hands') else 286
        composite(frame,words(line,sz,'yellow' if k<81 or k>=405 else 'white'),0,y-sz)
    if key in ('breakfast','hands'):
        composite(frame,words('早餐情景演绎',32,'white'),0,1590,.94)
    if key in ('impact','wide','lift'):
        composite(frame,words('画面为动效示意',31,'white'),0,1590,.90)


def camera(src,key,j,n):
    p=j/max(n-1,1)
    u=smooth(p)*.76+.24*p
    t=j/RATE
    if key in ('breakfast','hands'):
        cap=src['actor']
        ok,raw=cap.read()
        if not ok:
            raise RuntimeError('人物素材不足')
        if key=='breakfast':
            return crop(raw,raw.shape[1]/2,raw.shape[0]/2,raw.shape[1]*(1-.06*u),W,H)
        return crop(raw,1050-110*u,2370+90*u,1280-110*u,W,H)
    if key=='lift':
        return scoop(src,u)
    if key=='impact':
        # Camera follows the stream towards the point where it hits the surface.
        return crop(liquid(src['3v'],t),881-39*u,1076+138*u,360+75*u,W,H)
    if key=='wide':
        return crop(liquid(src['3v'],t+.6),915-26*u,1272+18*u,490+65*u,W,H)
    if key=='grain':
        return crop(src['2v'],760+170*u,1248-36*u,446-84*u,W,H)
    if key=='heart':
        # Move from the black skin to the two actual exposed green centers.
        return crop(src['4v'],757+71*u,1417-69*u,337-82*u,W,H)
    if key=='bowl':
        return crop(src['5v'],945-55*u,1411-40*u,387+170*u,W,H)
    if key=='label':
        return crop(src['5v'],377,1200-50*u,563-23*u,W,H)
    if key=='core':
        return crop(src['1s'],1129-14*u,389+18*u,218-22*u,W,H)
    if key=='package':
        return crop(src['5v'],407-14*u,1245-24*u,720-48*u,W,H)
    if key=='pan':
        return crop(src['5v'],863-473*u,1312-70*u,642+62*u,W,H)
    if key=='size':
        # Keep the printed net weight readable during the last two seconds.
        settle=smooth(min(p/.43,1))
        return crop(src['5v'],373-30*settle,1210+56*settle,562-133*settle,W,H)
    raise ValueError(key)


def look(frame):
    # Slight warm contrast and lifted midtones. Keep label whites neutral.
    return cv.LUT(frame,grade())


@lru_cache(1)
def grade():
    v=np.arange(256,dtype=np.float32)/255
    mid=v*(1-v)
    base=v+(v-.5)*mid*.30
    return (np.column_stack((base-.08*mid,base,base+.085*mid))*255).clip(0,255).astype(np.uint8).reshape(256,1,3)


def frames(src,mode,preview=False):
    src['actor']=cv.VideoCapture(str(ROOT/'.demo-tools/pexels-8295300.mp4'))
    start=0
    try:
        for n,key in CUT[mode]:
            for j in range(n):
                if preview and j not in (1,n//2,n-2):
                    if key in ('breakfast','hands'):
                        src['actor'].grab()
                    continue
                frame=look(camera(src,key,j,n))
                caption(frame,mode,start+j,key)
                yield frame
            start+=n
    finally:
        src['actor'].release()


def pour_sound(song, start, duration, seed):
    # A layer of continuous water noise and short upward-pitched air bubbles.
    rng=np.random.default_rng(seed)
    n=round(SR*duration)
    t=np.arange(n)/SR
    gain=np.minimum(1,t/.08)*np.minimum(1,(duration-t)/.18)
    noise=rng.normal(size=n)
    def low(k):
        return np.convolve(noise,np.ones(k)/k,mode='same')
    liquid_noise=(low(7)-low(39))*.042
    for tick in rng.uniform(.01,duration-.09,round(duration*158)):
        i=round(tick*SR)
        u=t[:round(SR*.072)]
        pitch=rng.uniform(380,1870)*(1+.23*tick/duration)
        wave=np.sin(2*np.pi*pitch*(u+u*u*rng.uniform(.9,3.8)))
        liquid_noise[i:i+len(u)]+=wave*rng.uniform(.006,.036)*np.minimum(1,u*1020)*np.exp(-112*u)
    song.add(start,liquid_noise*gain)


def mix(mode,work,voice_cache=None):
    length=sum(n for n,_ in CUT[mode])/RATE
    song=Music(length,{'short':282,'story':154,'traffic':328,'sale':268}[mode])
    upbeat=mode in ('short','traffic')
    song.arrange('轻快上新' if upbeat else '温柔钢琴',112 if upbeat else 108)
    song.track*=.33 if mode=='short' else .155
    offset=0
    for n,key in CUT[mode]:
        if key in ('wide','impact'):
            pre=.12 if offset else 0.
            pour_sound(song,offset/RATE-pre,n/RATE+pre,n)
        elif key=='lift':
            rng=np.random.default_rng(21)
            for moment in sorted(rng.uniform(.08,.53,32)):
                song.note(offset/RATE+moment,int(rng.integers(53,76)),.026,.019,'key')
                song.note(offset/RATE+moment,0,.027,.008,'noise')
        offset+=n
    if mode=='story' or mode in BOARD_CUES:
        cues=BOARD_CUES.get(mode,SPEECH)
        lines=BOARD_LINES if mode in BOARD_CUES else VOICE
        first=len(BOARD_CUES['traffic']) if mode=='sale' else 0
        if voice_cache is None:
            voice_cache=work
            spec=json.dumps({'lines':lines[first:first+len(cues)],'speed':1.05 if mode in BOARD_CUES else 1.08})
            first=0
            subprocess.run([sys.executable,'-X','utf8',ROOT/'voiceover.py',work],
                           input=spec.encode('utf8'),check=True)
        for i,(a,b) in enumerate(zip(cues,cues[1:]+[offset])):
            voice=read(voice_cache/f'line{i+first}.wav')
            edges=np.flatnonzero(abs(voice)>.006)
            voice=voice[max(0,edges[0]-790):edges[-1]+1800]
            if len(voice)/SR>(b-a)/RATE-.05:
                raise ValueError(f'配音第{i+1}句超长')
            song.add(a/RATE+.035,voice*.79/np.max(abs(voice)))
    else:
        song.track*=1.9
    song.track[:1200]*=np.linspace(0,1,1200)
    song.track[-14000:]*=np.linspace(1,0,14000)
    write(work/'song.wav',song.track)


def render(folder,mode,voice_cache=None):
    src=image_sources(folder)
    DEST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        work=Path(tmp)
        mix(mode,work,voice_cache)
        output=work/'clip.mp4'
        cmd=[FF,'-v','error','-nostdin','-y','-f','rawvideo','-s',f'{W}x{H}',
             '-r',str(RATE),'-pix_fmt','bgr24','-i','pipe:0','-i',work/'song.wav',
             '-c:v','libx264','-crf','16','-threads','5','-preset','veryfast','-pix_fmt','yuv420p',
             '-c:a','aac','-b:a','160k','-movflags','+faststart',output]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
            for frame in frames(src,mode):
                proc.stdin.write(frame)
        if proc.returncode:
            raise RuntimeError('编码失败')
        result=DEST/(PREFIX[mode]+'.mp4')
        output.replace(result)
        shutil.copy2(result,ROOT/f'web/bean-rank-{mode}.mp4')
        return result


if __name__=='__main__':
    for variant in PREFIX:
        print(render(Path(sys.argv[1]),variant))
