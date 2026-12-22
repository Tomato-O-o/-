"""Three local cuts using the supplied black bean campaign and a procedural macro insert."""
import json
import math
import os
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from engine import ROOT, FF, Image, ImageDraw, ImageFont, cv2 as cv, np, ff
from score import Music, SR, read, write
from bean_pour import liquid

cv.setNumThreads(3)
FONT = Path(os.environ['WINDIR'])/'Fonts'
RATE = 30
DEST = ROOT/'黑豆成片'
TITLES = {'main':'01-淘宝主图','feed':'02-逛逛早餐','detail':'03-详情讲解'}
# Seconds, setup, headline and narration. Durations are creative choices.
CUTS = {
    'main':[
        (2,'pack','东北黑豆',''),
        (1.5,'rain','一把黑豆',''),
        (1.5,'macro','黑亮的豆皮',''),
        (2,'core','里面是绿芯',''),
        (2,'model','早餐换个花样',''),
        (2,'milk','打成黑豆浆',''),
        (2,'spoon','煮粥，也能煲汤',''),
        (2,'jar','一罐 800 克','')],
    'feed':[
        (2.5,'model','明早吃什么？','明早吃什么？'),
        (1.5,'rain','一把黑豆','一把黑豆。'),
        (2,'spoon','两种早餐','换着做两种早餐。'),
        (1.5,'gesture','早餐第一杯','早餐第一杯，'),
        (2.5,'milk','豆浆配吐司','打成豆浆，配片吐司。'),
        (2.5,'bowl','加进杂粮粥','喜欢稠一点，就加进粥里。'),
        (2,'core','黑皮里面是绿芯','这种黑豆，里面是绿芯。'),
        (2,'jar','东北黑豆  ·  800 克','这一罐有八百克。'),
        (2,'pair','豆浆，还是粥？','你选哪一种？')],
    'detail':[
        (2.5,'pack','东北黑豆','这一罐，是东北黑豆。'),
        (2,'rain','黑皮，绿芯','黑色的豆皮里面，'),
        (2.5,'core','剥开是绿色','藏着一颗绿色的豆芯。'),
        (2,'macro','整粒黑豆','外皮黑亮，豆粒圆润。'),
        (3,'label','每罐净含量 800 克','包装上标的净含量，是八百克。'),
        (3,'model','家里怎么吃？','买回家，怎么吃呢？'),
        (3,'milk','01   早餐打豆浆','早餐可以打成黑豆浆，搭配吐司。'),
        (3,'bowl','02   杂粮一起煮','也可以搭配杂粮，煮一碗粥。'),
        (2.5,'spoon','03   煲汤也能放','煲汤也可以放一些。'),
        (3,'jar','东北黑豆  ·  800 克','东北黑豆，每罐八百克。')]
}

def smooth(x):
    x = max(0., min(1., x))
    return x*x*(3-2*x)


def image_sources(folder):
    return {f'{i}{shape}':cv.resize(cv.imdecode(np.fromfile(folder/f'图{i}_1440x{height}.png',np.uint8),1),
                                     (1440,height),interpolation=cv.INTER_CUBIC)
            for i in range(1,6) for shape,height in [('v',1920),('s',1440)]}


def crop(src, cx, cy, wide, w, h):
    # Inverse affine map keeps movement subpixel-accurate.
    scale=wide/w
    x = max(0,min(src.shape[1]-wide,cx-wide/2))
    y = max(0,min(src.shape[0]-h*scale,cy-h*scale/2))
    return cv.warpAffine(src,np.float32([[scale,0,x],[0,scale,y]]),(w,h),
                         flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP,borderMode=cv.BORDER_REPLICATE)


@lru_cache(16)
def field(n):
    y,x=np.indices((2*n,2*n),dtype=np.float32)
    x=(x-n+.5)/n
    y=(y-n+.5)/n
    z=np.sqrt(np.maximum(0.,1-x*x-y*y))
    alpha=np.clip((1-x*x-y*y)*n,0,1)
    return x,y,z,alpha


def bean(frame,cx,cy,r,angle,yaw,seed,defocus,travel):
    # Orthographic projection of an ellipsoid under two softboxes and a rim.
    n=max(8,round(r/4)*4)
    x,y,z,alpha=field(n)
    a,b=math.cos(angle),math.sin(angle)
    c,d=math.cos(yaw),math.sin(yaw)
    nx,ny=x*a-y*b,x*b+y*a
    u,v=x*c-z*d,y
    hilum=np.exp(-((u/.12)**2+(v/.36)**4)*2)*np.clip((z*c+x*d)*8,0,1)
    rough=np.sin(42*u+11*np.sin(v*9+seed))*np.sin(37*v+4*np.sin(23*u))
    light=np.maximum(0,-nx*.48-ny*.67+z*.56)
    gloss=np.exp(-((nx+.44)**2*19+(ny+.52)**2*57))*(1+.17*rough)
    rim=np.exp(-((nx-.78)**2*65+(ny+.28)**2*6))
    level=(9+light*29+gloss*155+rim*94+28*(1-z)**3+rough*3)
    color=np.stack([level*.94,level*.97,level],axis=-1)
    color+=hilum[...,None]*np.float32([77,112,124])
    obj=np.dstack([color,alpha*255]).clip(0,255).astype(np.uint8)
    m=np.float32([[a,-b*.78,n*1.2-n*(a-b*.78)],[b,a*.78,n*1.2-n*(b+a*.78)]])
    size=int(2.4*n)
    sprite=cv.warpAffine(obj,m,(size,size))
    if defocus>1:
        sprite=cv.GaussianBlur(sprite,(0,0),defocus)
    # Integrate the moving silhouette over part of a frame's exposure.
    if travel>2:
        kernel=min(2*round(n*.12)+1, 2*round(travel/2)+1)
        sprite=cv.blur(sprite,(1,kernel))
    composite(frame,sprite,int(cx-size/2),int(cy-size/2))


def composite(dst,rgba,x,y,opacity=1.):
    h,w=rgba.shape[:2]
    l,r=max(0,x),min(dst.shape[1],x+w)
    t,b=max(0,y),min(dst.shape[0],y+h)
    if r<=l or b<=t:
        return
    obj=rgba[t-y:b-y,l-x:r-x]
    alpha=obj[:,:,3:].astype(np.float32)*(opacity/255)
    base=dst[t:b,l:r]
    base[:]=base+(obj[:,:,:3].astype(np.float32)-base)*alpha


@lru_cache(2)
def particles():
    rng=np.random.default_rng(724)
    return sorted([(rng.uniform(.64,1.47),rng.uniform(-.79,.79),rng.uniform(-.7,.98),
                    rng.uniform(-.16,.16),rng.uniform(-6,6),rng.uniform(.063,.092))
                   for _ in range(48)],reverse=True)


def rain(plate,w,h,t):
    # Carry the real plate's palette and lighting through the animated insert.
    thumb=crop(plate,838,1210+t*47,695,90,round(h/w*90))
    backdrop=cv.GaussianBlur(thumb,(0,0),8)
    frame=cv.resize(backdrop,(w,h),interpolation=cv.INTER_CUBIC)
    frame=cv.addWeighted(frame,.67,np.full_like(frame,(178,223,226)),.33,0)
    for i,(depth,xx,delay,vx,spin,size) in enumerate(particles()):
        time=t-delay
        if time<0:
            continue
        x=w*(.5+(xx+vx*time)/depth)
        # Slow-motion gravity and parallax, seen from inside a falling stream.
        y=h*(.36+(-.84+.2*time+1.32*time*time)/depth)
        r=w*size/depth
        if -r*1.5<y<h+r*1.5 and -r*1.5<x<w+r*1.5:
            travel=h*(.2+2.64*time)/depth*.32/RATE
            bean(frame,x,y,r,spin*time/2+i,spin*time+i*3,i,max(0,abs(depth-1)-.13)*20,travel)
    return frame


def shot(src,key,w,h,t,progress):
    u=.12*progress+.88*smooth(progress)
    # Camera windows in source pixels. Stay clear of the original ad headlines.
    windows={
        'macro':('2s',792+177*u,847,506-55*u),
        'spoon':('2v',942-75*u,1345-22*u,694-97*u),
        'core':('1s',1118,403,415-71*u),
        'jar':('1v',978,1122-10*u,831-31*u),
        'label':('1v',902,1299+49*u,564-41*u),
        'pack':('5v',488,1266,936-24*u),
        'bowl':('4v',810-139*u,1239,776-73*u),
        'milk':('3v',881-14*u,1248-42*u,691-106*u),
        'pour':('3v',876,1149+26*u,705+30*u),
    }
    if key=='rain':
        return rain(src['2v'],w,h,t)
    if key in ('model','gesture'):
        v=src['talent']
        frame_id=round((3.9 if key=='gesture' else .28)*v.get(cv.CAP_PROP_FPS))+round(t*RATE)
        while v.get(cv.CAP_PROP_POS_FRAMES)<frame_id:
            if not v.grab():
                raise ValueError('模特片段过短')
        ok,frame=v.retrieve()
        if not ok:
            raise ValueError('模特视频解码失败')
        fh,fw=frame.shape[:2]
        if key=='gesture':
            return crop(frame,.465*fw,.58*fh,fw*(.57-.03*u),w,h)
        return crop(frame,.50*fw,.40*fh,fw*(.94+.06*u),w,h)
    if key=='pair':
        a=shot(src,'pour',w,h//2,t,progress)
        b=shot(src,'spoon',w,h-h//2,t,1-progress)
        result=np.vstack([a,b])
        result[h//2-3:h//2+3]=[209,237,244]
        return result
    name,x,y,width=windows[key]
    if key=='jar' and w/h>.65:
        name,x,y,width='5s',389,682+56*u,705-43*u
    if key=='milk' and w/h<.65:
        x,y,width=904-21*u,1284-46*u,542-52*u
    if key=='bowl' and w/h<.65:
        width=580-66*u
        y=1300
    if key=='spoon' and w/h<.65:
        width=601-35*u
    width=min(width,1.0*w/h*min(2*(src[name].shape[0]-y),y*2))
    frame=liquid(src[name],t) if key in ('milk','pour') else src[name]
    return crop(frame,x,y,width,w,h)


def font(file,size):
    return ImageFont.truetype(str(FONT/file),size)


@lru_cache(60)
def titles(w,h,style,headline,number,n,kind):
    top=kind=='rain'
    height=int(h*(.25 if top else .34))
    bg=np.zeros((height,w,4),np.uint8)
    bg[:,:,:3]=[13,27,19] if not top else [248,248,218]
    bg[:,:,3]=np.linspace(0,1,height)[:,None]**1.1 * 241
    if top:
        bg[:,:,3]=np.linspace(1,0,height)[:,None]**.4*248
    overlay=Image.new('RGBA',(w,height))
    draw=ImageDraw.Draw(overlay)
    left=int(w*.067)
    base=int(height*(.35 if top else .49))
    title_size=min(int(w*.085),int(w*.86/(len(headline)+.15)))
    ink='#183028' if top else '#fffcf0'
    accent='#485f23' if top else '#d3ec85'
    category={'main':'黑皮绿芯','feed':'早餐灵感','detail':'黑豆小档案'}[style]
    if kind in ('model','gesture'):
        category='早餐情景演绎'
    if top:
        category='豆粒动画示意'
        bg[:,:,:3]=[218,240,241]
    if kind in ('model','gesture','rain') or number==1 or number==n:
        draw.text((left,base-52),category,font=font('msyhbd.ttc',34),fill=accent)
    else:
        draw.rounded_rectangle((left,base-22,left+85,base-13),radius=4,fill=accent)
    draw.text((left-3,base+2),headline,font=font('msyhbd.ttc',title_size),fill=ink)
    return bg,cv.cvtColor(np.asarray(overlay),cv.COLOR_RGBA2BGRA)


def text_frame(frame,style,headline,number,n,kind,t,p):
    h,w=frame.shape[:2]
    top=kind=='rain'
    bg,words=titles(w,h,style,headline,number,n,kind)
    y=0 if top else h-len(bg)
    remaining=CUTS[style][number-1][0]-t-1/RATE
    enter=1. if number==1 else smooth((t-.015)/.27)
    leave=1. if number==n else smooth(remaining/.19)
    composite(frame,bg,0,y,.92*min(.65+.35*enter,.65+.35*leave))
    composite(frame,words,0,y+round(13*(1-enter)),enter*leave)


def focus_bridge(tail,head):
    """Pull focus separately on each side of the cut, before type is composited."""
    count=len(tail)
    for j,frame in enumerate(tail+head):
        distance=abs(j-count+.5)/count
        strength=smooth(1-distance)
        if strength<.02:
            yield frame
            continue
        small=cv.resize(frame,None,fx=.25,fy=.25,interpolation=cv.INTER_AREA)
        blur=cv.GaussianBlur(small,(0,0),.45+5.6*strength**2)
        expanded=cv.resize(blur,(frame.shape[1],frame.shape[0]),interpolation=cv.INTER_LINEAR)
        yield cv.addWeighted(frame,1-strength,expanded,strength,0)


def timeline(src,cuts,w,h):
    # Four frames on either side of a change of focus. Keep direct cuts for
    # related product details and preserve every voice cue on the timeline.
    pending=[]
    width=4
    for i,(seconds,key,_,_) in enumerate(cuts):
        frames=round(seconds*RATE)
        bridge_out=i+1<len(cuts) and (
            key in ('rain','milk') or cuts[i+1][1] in ('rain','milk','model','pair'))
        incoming=[]
        for j in range(frames):
            frame=shot(src,key,w,h,j/RATE,j/(frames-1))
            item=(frame,i,j,frames)
            if pending and j<width:
                incoming.append(item)
                if len(incoming)==width:
                    blended=focus_bridge([v[0] for v in pending],[v[0] for v in incoming])
                    for image,(_,idx,k,n) in zip(blended,pending+incoming):
                        yield image,idx,k,n
                    pending=[]
                    incoming=[]
            elif bridge_out and j>=frames-width:
                pending.append(item)
            else:
                yield item


def picture(folder,style,video,check=False):
    src=image_sources(folder)
    src['talent']=cv.VideoCapture(str(ROOT/'.demo-tools/pexels-8295300.mp4'))
    w,h=1080,1920 if style=='feed' else 1440
    cuts=CUTS[style]
    if not check:
        cmd=[FF,'-v','error','-y','-f','rawvideo','-s',f'{w}x{h}','-r',str(RATE),'-pix_fmt',
             'bgr24','-i','pipe:0','-an','-c:v','libx264','-threads','5','-crf','17',
             '-preset','veryfast','-pix_fmt','yuv420p','-movflags','+faststart',video]
        proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    previews=[]
    if check:
        stream=((shot(src,key,w,h,seconds/2,.5),i,seconds*RATE/2,seconds*RATE)
                for i,(seconds,key,_,_) in enumerate(cuts))
    else:
        stream=timeline(src,cuts,w,h)
    for frame,i,j,frames in stream:
        _,key,headline,_=cuts[i]
        text_frame(frame,style,headline,i+1,len(cuts),key,j/RATE,j/(frames-1))
        if check:
            previews.append(cv.resize(frame,(207,round(207*h/w)),interpolation=cv.INTER_AREA))
        else:
            proc.stdin.write(frame)
    src['talent'].release()
    if check:
        if len(previews)%2:
            previews.append(np.zeros_like(previews[-1]))
        cols=len(previews)//2
        sheet=np.vstack((np.hstack(previews[:cols]),np.hstack(previews[cols:])))
        cv.imencode('.jpg',sheet,[cv.IMWRITE_JPEG_QUALITY,95])[1].tofile(video)
    else:
        proc.stdin.close()
        if proc.wait():
            raise ValueError('编码失败')


def audio(style,work):
    cuts=CUTS[style]
    if style!='main':
        job={'lines':[c[3] for c in cuts],'speed':1.12}
        subprocess.run([sys.executable,'-X','utf8',ROOT/'voiceover.py',work],
                       input=json.dumps(job).encode('utf8'),check=True)
    duration=sum(c[0] for c in cuts)
    song=Music(duration,{'main':78,'feed':5,'detail':87}[style])
    song.arrange('温柔钢琴' if style=='detail' else '轻快上新',120)
    song.track*=.21 if style=='main' else .095
    t=0
    rng=np.random.default_rng(768)
    for i,(seconds,kind,_,line) in enumerate(cuts):
        if line:
            voice=read(work/f'line{i}.wav')
            edges=np.flatnonzero(abs(voice)>.008)
            voice=voice[max(0,edges[0]-1800):edges[-1]+2400]
            if len(voice)>(seconds-.06)*SR:
                rate=len(voice)/SR/(seconds-.06)
                if rate>1.42:
                    raise ValueError((line,rate))
                write(work/'raw.wav',voice)
                ff('-i',work/'raw.wav','-af',f'atempo={rate:.5f}',work/'quick.wav')
                voice=read(work/'quick.wav')
            song.add(t+.035,.72*voice/max(.05,abs(voice).max()))
        if kind=='rain':
            for moment in np.sort(rng.uniform(.04,seconds-.08,72)):
                song.note(t+moment,int(rng.integers(75,100)),.049,.014,'key')
                song.note(t+moment,0,.021,.007,'noise')
        if kind in ('milk','pour'):
            for j in range(int(seconds*40)):
                song.note(t+j*.023,int(rng.integers(70,83)),.011,.02,'bell')
        if kind in ('core','label'):
            for j,midi in enumerate([74,81,86]):
                song.note(t+.055*j,midi,.065,.17,'bell')
        t+=seconds
    write(work/'mix.wav',song.track)


if __name__=='__main__':
    DEST.mkdir(exist_ok=True)
    folder=Path(sys.argv[1])
    for kind in sys.argv[2:]:
        if kind=='check':
            for style in CUTS:
                picture(folder,style,ROOT/'.demo-tools'/f'{style}-qc.jpg',True)
            break
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            work=Path(tmp)
            audio(kind,work)
            picture(folder,kind,work/'base.mp4')
            ff('-i',work/'base.mp4','-i',work/'mix.wav','-map','0:v','-map','1:a',
               '-c:v','copy','-c:a','aac','-b:a','160k','-movflags','+faststart',
               DEST/(TITLES[kind]+'.mp4'))
            print('saved',kind,flush=True)
