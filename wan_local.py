"""Optional on-device Wan 2.2 TI2V via built-in ComfyUI nodes, no cloud route."""
import io
import os
import re
import time
import uuid

import requests
from PIL import Image,ImageOps
from engine import ff,PICTURES,FPS

HOST='http://127.0.0.1:8188'
WEIGHTS={'UNETLoader':('unet_name','wan2.2_ti2v_5B_fp16.safetensors'),
         'VAELoader':('vae_name','wan2.2_vae.safetensors'),
         'CLIPLoader':('clip_name','umt5_xxl_fp8_e4m3fn_scaled.safetensors')}
FORMATS={'16:9':(832,480),'9:16':(480,832),'3:4':(480,640),'1:1':(608,608)}

def enabled():
    return os.environ.get('JIANXU_WAN_LOCAL')=='1'

def workflow(name,shot,ratio,frames):
    width,height=FORMATS[ratio]
    def node(kind,**inputs):
        return {'class_type':kind,'inputs':inputs}
    action='A hand gently picks up the product, showing the real surface and shape.'
    if re.search('食材|干货|炒蛋|炒菜|菜品|成品装在',shot.query):
        action='Chopsticks gently lift a small portion, loose pieces fall naturally under gravity.'
    prompt=('Photoreal product close-up, one continuous take. '+action+
            ' Keep the exact material, color, packaging, background and lighting of the first frame. '
            'Fixed camera, realistic local subject motion. '+shot.query)
    return {
        '1':node('LoadImage',image=name),
        '2':node('UNETLoader',unet_name=WEIGHTS['UNETLoader'][1],weight_dtype='default'),
        '3':node('CLIPLoader',clip_name=WEIGHTS['CLIPLoader'][1],type='wan'),
        '4':node('VAELoader',vae_name=WEIGHTS['VAELoader'][1]),
        '5':node('CLIPTextEncode',clip=['3',0],text=prompt),
        '6':node('CLIPTextEncode',clip=['3',0],text='slideshow, zoom, still, melting, deformed fingers, extra objects, text'),
        '7':node('Wan22ImageToVideoLatent',vae=['4',0],width=width,height=height,batch_size=1,
                 length=4*((frames+2)//4)+1,start_image=['1',0]),
        '8':node('ModelSamplingSD3',model=['2',0],shift=8.0),
        '9':node('KSampler',model=['8',0],seed=uuid.uuid4().int%(2**52),steps=20,cfg=5.0,
                 sampler_name='uni_pc',scheduler='simple',positive=['5',0],negative=['6',0],
                 latent_image=['7',0],denoise=1.0),
        '10':node('VAEDecode',samples=['9',0],vae=['4',0]),
        '11':node('SaveAnimatedWEBP',images=['10',0],filename_prefix='JianXu/shot',fps=float(FPS),
                  lossless=False,quality=94,method='default')}

def request(session,method,route,**kwargs):
    r=session.request(method,HOST+route,timeout=(3,30),allow_redirects=False,**kwargs)
    if r.status_code!=200:
        raise ValueError('本机图生视频服务未接受请求，请检查工作流和模型')
    return r

def generate(session,path,shot,ratio,frames,dest):
    stream=io.BytesIO()
    with Image.open(path) as src:
        img=ImageOps.exif_transpose(src).convert('RGB')
        if shot.framing:
            box=shot.framing
            img=img.crop((box.left*img.width,box.top*img.height,box.right*img.width,box.bottom*img.height))
        ImageOps.fit(img,FORMATS[ratio]).save(stream,'PNG')
    name=uuid.uuid4().hex+'.png'
    uploaded=request(session,'POST','/upload/image',files={'image':(name,stream.getvalue(),'image/png')}).json()
    if uploaded.get('name')!=name:
        raise ValueError('图生视频参考帧核验失败')
    job=request(session,'POST','/prompt',json={'prompt':workflow(name,shot,ratio,frames)}).json()
    key=job.get('prompt_id','')
    if not re.fullmatch('[0-9a-fA-F-]{32,36}',key):
        raise ValueError('本机图生视频任务未确认，请核对队列，未重试')
    deadline=time.monotonic()+1200
    while time.monotonic()<deadline:
        item=request(session,'GET','/history/'+key).json().get(key)
        if item:
            break
        time.sleep(2)
    else:
        raise ValueError(f'本机图生视频仍未确认，请核对任务 {key}，未重复提交')
    images=item.get('outputs',{}).get('11',{}).get('images',[])
    if not images or item.get('status',{}).get('status_str')=='error':
        raise ValueError('图生视频未输出有效动画，请检查本机显存和模型')
    params={k:images[0].get(k,'') for k in ['filename','type','subfolder']}
    response=request(session,'GET','/view',params=params)
    with Image.open(io.BytesIO(response.content),formats=['WEBP']) as video:
        if video.size!=FORMATS[ratio] or video.n_frames<frames:
            raise ValueError('本机生成的画面时长或分辨率不足')
        for i in range(frames):
            video.seek(i)
            video.convert('RGB').save(dest.parent/f'wan-{i:03}.png')
    ff('-framerate',str(FPS),'-i',dest.parent/'wan-%03d.png','-frames:v',str(frames),
       '-pix_fmt','yuv420p','-c:v','libx264','-crf','16',dest)

def animate(edit,files,times,tmp,update):
    if not enabled() or not edit.review or edit.placement!='feed' or not all(
            p.suffix.lower() in PICTURES for p in files):
        return False
    if len(edit.shots)>4 or any(b-a>121 for a,b in zip(times,times[1:])):
        return False
    import movement
    results=[]
    with requests.Session() as session:
        session.trust_env=False
        try:
            for node,(field,weight) in WEIGHTS.items():
                spec=request(session,'GET','/object_info/'+node).json()
                if weight not in spec[node]['input']['required'][field][0]:
                    raise ValueError('本机 Wan 视频模型未就绪')
            for i,shot in enumerate(edit.shots):
                update(11,f'本机生成动作 {i+1}/{len(edit.shots)} · AI 演示')
                path=tmp/f'wan{i}.mp4'
                generate(session,files[shot.source],shot,edit.ratio,times[i+1]-times[i],path)
                data=movement.proxy(path)
                if movement.inspect_window(data,0,len(data)/6,0,1).strength<.15:
                    raise ValueError('生成画面缺少有效动作，已停止导出')
                results.append(path)
        except (requests.RequestException,KeyError,TypeError,OSError) as exc:
            raise ValueError('本机 Wan 状态异常，请核对 ComfyUI 队列，未重新提交') from exc
    for i,shot in enumerate(edit.shots):
        shot.source=i
        shot.anchor=None
        shot.framing=None
        shot.motion='hold'
    files[:]=results
    return True
