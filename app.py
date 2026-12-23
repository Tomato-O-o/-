import json
import logging
import re
import shutil
import tempfile
import threading
import webbrowser
import sys
import subprocess
import uuid
import wave
import hashlib
from concurrent.futures import ThreadPoolExecutor
from starlette.concurrency import run_in_threadpool
from datetime import datetime
from pathlib import Path

import uvicorn
import director
import artwork
import flowtrace
import quality
import guanghe_stage
import guanghe_review
import asyncio
import material_match
from time import monotonic
import library
import originals
import autoindex
from p0_mvp.server import app as shot_library
from p1.server import app as film_library
import astra_review
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
import scene_export
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError, ConfigDict
from typing import Annotated, Literal
import score
from engine import ROOT, DEMO, DEMO_PROMPT, PICTURES, VIDEOS, render
from planner import Request as Brief, Edit, parse, SHOWCASE

FILM_PREVIEW = '--film-preview' in sys.argv
PORT = 18738 if FILM_PREVIEW else 18730
URL = f'http://127.0.0.1:{PORT}'
OUT = ROOT/'output'
OUT.mkdir(exist_ok=True)
AUDIO = ROOT/'audio'
AUDIO.mkdir(exist_ok=True)
audio_lock = threading.Lock()
FILM = ROOT/'奶龙的一生-星星灯.mp4'
@asynccontextmanager
async def lifespan(application):
    stock = None
    background = getattr(application.state, 'stock_enabled', False)

    def foreground_busy():
        return (analysis_lock.locked() or audio_lock.locked() or
                any(job.get('state') in ('uploading', 'running') for job in list(jobs.values())))

    if background:
        import stock_worker
        stock = stock_worker.Worker(foreground_busy)
        film_library.state.stock = stock
        stock.thread.start()

    def on_indexed(row):
        if stock:
            stock.notify()
            return '按选品实时匹配'
        return material_match.on_intake(row, reuse=True)

    worker=autoindex.Worker(on_indexed=on_indexed, background=background, busy=foreground_busy)
    application.state.intake_lock = asyncio.Lock()
    application.state.indexer=worker
    try:
        if PORT == 18730:
            worker.resume()
        yield
    finally:
        if stock:
            stock.close()
            del film_library.state.stock
        worker.close()
        del application.state.indexer


app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None,lifespan=lifespan)
pool = ThreadPoolExecutor(max_workers=1)
jobs = {}
assist_receipts = {}
LIMIT = 1024**3
analysis_lock = threading.Lock()

@app.middleware('http')
async def local_only(request: Request, next_call):
    headers = request.headers
    if (FILM_PREVIEW and request.method not in ('GET', 'HEAD')
            and request.url.path not in ('/films/p1/take', '/shots/search')):
        return JSONResponse({'detail':'成片库试用期间，原工作台仅可查看。请在主版本操作。'},403)
    # Only allow a top-level navigation to the static front door from another site.
    landing = (request.method == 'GET' and request.url.path in ('/', '/guanghe') and
               headers.get('sec-fetch-mode') == 'navigate' and
               headers.get('sec-fetch-dest') == 'document')
    if (headers.get('host') != f'127.0.0.1:{PORT}' or headers.get('origin',URL) != URL or
        (headers.get('sec-fetch-site') == 'cross-site' and not landing) or
        (request.method == 'POST' and headers.get('x-local-edit') != '1')):
        return JSONResponse({'detail':'仅限本机剪辑页面访问'},403)
    if request.method == 'POST':
        size = headers.get('content-length','')
        media = request.url.path.startswith('/jobs/') or request.url.path in ('/match','/compose','/library')
        max_bytes = LIMIT+1048576 if media else 65536
        if request.url.path.startswith('/art/'):
            max_bytes = 12*1024*1024
        if not size.isdecimal() or int(size) > max_bytes:
            return JSONResponse({'detail':'请求过大，请减少素材或缩短提示词'},413)
    movie = re.fullmatch(r'/guanghe/([a-f0-9]{32})(?:/video|/cover)?/?', request.url.path)
    if movie and request.method in ('GET', 'HEAD'):
        receipt = assist_receipt(movie[1])
        if receipt:
            try:
                await run_in_threadpool(verify_receipt, receipt)
            except HTTPException as exc:
                return JSONResponse({'detail': exc.detail}, exc.status_code, headers={'Cache-Control': 'no-store'})
    response = await next_call(request)
    if request.url.path.startswith('/guanghe'):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
    if request.url.path in ('/', '/setup') or request.url.path.endswith(('.js', '.css', '.html')):
        response.headers['Cache-Control'] = 'no-cache'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if request.url.path.startswith(('/shots/', '/films/')):
        response.headers['Cache-Control'] = 'no-store'
        return response
    response.headers['Content-Security-Policy'] = ("default-src 'self'; media-src 'self' blob:; "
        "img-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
    return response

@app.get('/')
def index():
    return FileResponse(ROOT/'web/index.html')

@app.get('/setup')
def setup():
    templates={}
    for mode in ('atmosphere','product'):
        templates[mode]={}
        for ratio in ('1:1','3:4','9:16','16:9'):
            spec=artwork.SceneRequest(prompt='{{scene}}',ratio=ratio,mode=mode)
            endpoint,payload=artwork.describe(spec)
            templates[mode][ratio]=dict(**payload,endpoint=endpoint)
    return {'filmPreview':FILM_PREVIEW,'confirmedMaterials':True,'listingLedger':True,'guangheStage':PORT == 18730, 'files':DEMO, 'prompt':DEMO_PROMPT,'showcase':SHOWCASE,'compose':True,'localEditorial':True,'smartLibrary':True,'productCoverage':True,'admissionLevels':True,'subtitleProduct':True,'analysisBoard':True,'art':artwork.MODEL,
            'artTemplates':templates,
            'placements':True,'sceneDemo':artwork.path('9df9c80850ab4aa79ea506c9a7fd0e17').is_file(),
            'ai':bool(director.credential()),'models':director.TEXT_MODELS,
            'styles':list(score.STYLES),'story':FILM.exists()}

@app.post('/director')
def script(brief:director.Brief):
    try:
        return director.write_script(brief)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc

class AudioSpec(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    kind: Literal['music','voice']
    seconds: int = Field(default=15,ge=5,le=60)
    bpm: int = Field(default=120,ge=60,le=180)
    style: str = Field(default='星夜童话',max_length=20)
    seed: int = Field(default=42,ge=0,le=999999)
    text: str = Field(default='',max_length=240)
    speed: float = Field(default=1,ge=.75,le=1.3)

@app.post('/sound')
def sound(spec:AudioSpec):
    if not audio_lock.acquire(blocking=False):
        raise HTTPException(409,'本机正在制作音频，请等待完成')
    try:
        name = spec.kind+'-'+uuid.uuid4().hex
        with tempfile.TemporaryDirectory(dir=ROOT,prefix='.sound-') as folder:
            path = Path(folder)/'line0.wav'
            if spec.kind=='music':
                if spec.style not in score.STYLES:
                    raise HTTPException(422,'请从列表选择配乐风格')
                name+=f'-{spec.bpm}'
                score.generate(path,spec.seconds,spec.style,spec.bpm,spec.seed)
            else:
                if not re.search('[一-龥A-Za-z]',spec.text):
                    raise HTTPException(422,'请先输入中文或英文旁白')
                lines=[x.strip() for x in re.split(r'[。！？\n]+',spec.text) if x.strip()]
                data=json.dumps({'speed':spec.speed,'lines':lines})
                res=subprocess.run([sys.executable,'-X','utf8',ROOT/'voiceover.py',folder],
                    input=data.encode(),timeout=165,capture_output=True,cwd=ROOT,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if res.returncode or not lines:
                    raise HTTPException(422,'语音生成失败，请检查文本和本机语音模型')
                if len(lines)>1:
                    chunks=[score.read(Path(folder)/f'line{i}.wav') for i in range(len(lines))]
                    score.write(path,score.np.concatenate(chunks))
            with wave.open(str(path),'rb') as w:
                duration=w.getnframes()/w.getframerate()
            name+='.wav'
            path.rename(AUDIO/name)
            return {'file':name,'length':round(duration,2)}
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(408,'合成超时，请减少旁白字数') from exc
    finally:
        audio_lock.release()

@app.get('/audio/{name}')
def listen(name:str):
    if not re.fullmatch(r'(?:music-[0-9a-f]{32}-\d{2,3}|voice-[0-9a-f]{32})\.wav',name) or not (AUDIO/name).is_file():
        raise HTTPException(404,'未找到音频')
    return FileResponse(AUDIO/name,media_type='audio/wav')

@app.get('/story')
def film():
    return FileResponse(FILM,media_type='video/mp4')

@app.get('/story/plan')
def film_plan():
    captions=json.loads((ROOT/'story/旁白.json').read_text('utf8'))['lines']
    sounds={}
    for kind in ('music','voice'):
        src=ROOT/f'story/clips/{kind}.wav'
        with src.open('rb') as f:
            uid=hashlib.file_digest(f,'sha256').hexdigest()[:32]
        name=f'{kind}-{uid}'+('-120' if kind=='music' else '')+'.wav'
        if not (AUDIO/name).exists():
            shutil.copyfile(src,AUDIO/name)
        sounds[kind]=name
    return {'lines':captions,'titles':['破壳','追星','登台','停电','发明','白头','点亮','赠灯','万家灯火'],**sounds}

@app.get('/story/{index}')
def clip(index:int):
    if index not in range(9):
        raise HTTPException(404)
    return FileResponse(ROOT/f'story/clips/scene{index}.mp4')

@app.get('/demo/{name}')
def sample(name:str):
    if name not in DEMO+['随行杯样片.mp4','01-外观.jpg','02-提手.jpg']:
        raise HTTPException(404)
    return FileResponse(ROOT/'demo'/name)

@app.post('/plan')
def plan(brief:Brief):
    try:
        return parse(brief)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc

async def read_files(form,tmp):
    files = form.getlist('media')
    if form.get('demo') == 'story' and not files:
        return [ROOT/f'story/clips/scene{i}.mp4' for i in range(9)]
    if form.get('demo') == 'yes' and not files:
        return [ROOT/'demo'/x for x in DEMO]
    total = 0
    inputs = []
    for i,item in enumerate(files):
        ext = library.media_suffix(getattr(item,'filename','') or '')
        if ext not in PICTURES | VIDEOS:
            raise ValueError('不支持该素材类型')
        dest = tmp/f'input{i}{ext}'
        with dest.open('wb') as f:
            while block := await item.read(1048576):
                total += len(block)
                if total > LIMIT:
                    raise ValueError('本次素材合计超过 1 GB')
                f.write(block)
        if not dest.stat().st_size:
            raise ValueError('请移除空文件')
        inputs.append(dest)
    if 'slots' in form:
        slots = json.loads(form['slots'])
        if not isinstance(slots,list) or not 1<=len(slots)<=24 or slots.count(None)!=len(inputs):
            raise ValueError('请重新选取素材')
        combined = []
        direct = iter(inputs)
        for key in slots:
            if key is None:
                combined.append(next(direct))
                continue
            if not isinstance(key,str):
                raise ValueError('素材编号无效')
            path = library.source(key)
            total += path.stat().st_size
            if total>LIMIT:
                raise ValueError('本次素材合计超过 1 GB')
            combined.append(path)
        return combined
    return inputs

def graded_media(item,used,trial):
    import admission,clip_evidence
    data=library.public(item,used=used)
    if item.get('video') and not item.get('archived'):
        issue=admission.available(item)
        info=clip_evidence.cached(item['id']) if not issue else None
        data['admission']=admission.grade(item,info,(1080,1920),used,trial,problem=issue)
    return data


def reviewed_media(item):
    import smart_pick,reel_guard
    key=item['id']
    return graded_media(item,smart_pick.published_ranges(OUT).get(key,()),reel_guard.references(OUT,{key}).get(key,()))


@app.get('/library')
def catalog():
    import smart_pick
    used=smart_pick.published_ranges(OUT)
    import reel_guard
    rows=library.catalog()
    trials=reel_guard.references(OUT,{r['id'] for r in rows if library.licensed(r)})
    return [graded_media(item,used.get(item['id'],()),trials.get(item['id'],())) for item in rows]

@app.get('/product-coverage/{key}')
def product_coverage(key:str,revision:int,ratio:str='9:16'):
    import product_coverage as coverage
    try:
        return coverage.report(key,revision,ratio,OUT)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


def enqueue_media(item):
    if not item.get('video') or item['archived'] or item.get('linked') or item.get('indexState')=='ready':
        return False
    folder=library.directory(item['id'])
    worker=getattr(app.state,'indexer',None)
    if worker is None:
        autoindex.build(folder)
        return True
    return worker.enqueue(folder)


@app.get('/library/uploads')
def upload_status():
    return [library.public(row) for row in library.catalog() if not row.get('linked')]


@app.get('/library/analysis/status')
def analysis_status(after:int=0):
    import library_analysis
    if not 0<=after<=10**15:
        raise HTTPException(422,'无效的更新时间')
    try:
        return library_analysis.updates(after,folder_out=OUT)
    except (ValueError,OSError) as exc:
        raise HTTPException(503,'分析进度暂时不可用，请稍后刷新。') from exc


class AnalysisControl(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    action: Literal['start','pause','resume']


@app.post('/library/analysis/control')
def analysis_control(spec:AnalysisControl):
    import library_analysis
    try:
        return library_analysis.control(spec.action)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503,'无法调整本机分析，请刷新查看任务状态。') from exc


@app.get('/library/astra/status')
def astra_status():
    return astra_review.status(library.BASE)


class ReviewControl(BaseModel):
    model_config=ConfigDict(strict=True,extra='forbid')
    paused: bool


@app.post('/library/astra/control')
def astra_control(spec:ReviewControl):
    if not astra_review.stamp(library.BASE):
        raise HTTPException(409,'尚无核验任务')
    astra_review.pause(library.BASE,spec.paused)
    if not spec.paused:
        astra_review.wake(library.BASE)
    return astra_status()


@app.post('/library/{key}/astra')
def astra_single(key:str,spec:library.Recognition):
    if not re.fullmatch('[0-9a-f]{64}',key):
        raise HTTPException(404,'素材不存在')
    try:
        with library.LOCK:
            row=library.entry(key)
            if spec.revision!=row['revision'] or row.get('linked'):
                raise ValueError('仅支持对当前版本的新上传视频按需核验')
            if not row.get('astra'):
                if not row.get('astraAvailable') or not director.credential():
                    raise ValueError('请核对素材状态或模型配置')
                astra_review.enqueue(library.BASE,[row],'manual')
        astra_review.wake(library.BASE)
        return reviewed_media(library.entry(key))
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc


@app.post('/library/{key}/evidence')
def source_evidence(key:str,spec:library.Recognition):
    import clip_evidence
    from autocut import digest
    if not analysis_lock.acquire(blocking=False):
        raise HTTPException(409,'正在分析其他素材，请稍后再试。')
    try:
        def validate():
            item=library.entry(key)
            if (item['revision']!=spec.revision or item.get('indexState')!='ready' or
                    not item.get('video') or not library.licensed(item)):
                raise ValueError('素材或使用状态已变化，请刷新列表后核对。')
            return item
        row=validate()
        path=library.source(key)
        if digest(path)!=key:
            raise ValueError('原片已变更，请重新入库。')
        info=clip_evidence.collect(path,key,row['seconds'])
        current=validate()
        details=clip_evidence.summary(info)
        details['labels']={k:current.get(k) for k in ('subtitleProduct','category','categorySource','group','visual','productHint')}
        details['labels']['productTags']=library.product_tags(current)
        import smart_pick
        details['labels']['suitability']=smart_pick.library_card(
            current,info,smart_pick.published_ranges(OUT).get(key,()))
        return details
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503,'原片读取或保存失败，请检查文件与磁盘。') from exc
    finally:
        analysis_lock.release()


@app.post('/library/{key}/multiframe')
def recognize_segments(key:str,spec:library.Recognition):
    import shot_index
    if not analysis_lock.acquire(blocking=False):
        raise HTTPException(409,'本机正在分析其他素材，请稍后再试。')
    try:
        item=library.entry(key)
        if not item.get('video') or item.get('indexState')!='ready' or not library.licensed(item):
            raise ValueError('请先检查视频的索引和使用状态。')
        shot_index.build(key,deep=True,refresh=True,revision=spec.revision)
        result=reviewed_media(library.entry(key))
        if not result['multiFrame']:
            raise ValueError('多帧标签暂时不可用，请检查本机模型。')
        return result
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc
    except Exception as exc:
        logging.warning('多帧识别失败 %s',type(exc).__name__)
        raise HTTPException(503,'多帧识别未完成，请检查本机模型和原片后重试。') from exc
    finally:
        analysis_lock.release()


@app.post('/library/{key}/retry')
def retry_media(key:str):
    try:
        item=library.entry(key)
        enqueue_media(item)
        return reviewed_media(library.entry(key))
    except ValueError as exc:
        raise HTTPException(404,'素材不可用') from exc


@app.get('/library/references')
def media_references():
    # The final movie is the commit marker. Include direct uploads with the exact same content.
    mapping={}
    for movie in sorted(OUT.glob('成片-*.mp4'),reverse=True):
        if not re.fullmatch(r'成片-\d{8}-\d{6}-[a-f0-9]{32}\.mp4',movie.name):
            continue
        shots=history_sources(movie.name)
        record=flowtrace.read(movie.with_suffix('.workflow.json')) or {}
        selected={r.get('assetId') for r in originals.describe(record,shots)}
        selected.update(s.get('assetId') for s in shots if s.get('from')!='生成')
        goal=(record.get('planning') or {}).get('goal','')[:60]
        variant=(record.get('inspection') or {}).get('variant','')
        for key in selected:
            if not originals.valid(key):
                continue
            used=[s for s in shots if s.get('assetId')==key and s.get('from')!='生成']
            seconds=sum(max(0,s['end']-s['start']) for s in used
                        if isinstance(s.get('end'),(float,int)) and isinstance(s.get('start'),(float,int)))
            mapping.setdefault(key,[]).append(dict(file=movie.name,title=' · '.join(filter(None,[goal,variant])),
                shots=len(used),seconds=round(seconds,3)))
    return mapping


@app.post('/library')
async def add_to_library(request: Request):
    worker = getattr(app.state, 'indexer', None)
    if not worker:
        return await import_uploads(request)
    if app.state.intake_lock.locked():
        raise HTTPException(409,'另一批素材正在入库，请等待完成后再导入')
    async with app.state.intake_lock:
        worker.imports += 1
        try:
            return await import_uploads(request)
        finally:
            if worker.background:
                worker.next_start = max(worker.next_start, monotonic() + 6)
            worker.imports -= 1


@app.get('/library/index/status')
def intake_status():
    return app.state.indexer.control()


@app.post('/library/index/{action}')
def intake_control(action: Literal['pause','resume']):
    try:
        return app.state.indexer.control(action)
    except OSError:
        raise HTTPException(503, '无法保存后台识别设置，请检查素材盘')


async def import_uploads(request):
    added,errors,duplicates=[],[],[]
    with tempfile.TemporaryDirectory(prefix='.import-',dir=ROOT) as work:
        async with request.form(max_files=24,max_fields=0) as form:
            uploads=form.getlist('media')
            if not uploads:
                raise HTTPException(422,'请选择要入库的视频')
            if sum(f.size or 0 for f in uploads)>LIMIT:
                raise HTTPException(422,'每批素材合计不能超过 1 GB')
            for i,file in enumerate(uploads):
                name=Path(file.filename or '未命名文件').name
                ext=library.media_suffix(name)
                if len(name)>240:
                    name=name[:240-len(ext)]+ext
                try:
                    if ext not in VIDEOS:
                        raise ValueError('素材库仅支持 MP4、MOV、M4V、WebM 视频')
                    if not file.size:
                        raise ValueError('空文件或格式不支持')
                    if shutil.disk_usage(library.BASE).free < 2*1024**3 + file.size*2:
                        raise ValueError('素材盘空间不足，请先释放空间并预留 2 GB')
                    path=Path(work)/f'input{i}{ext}'
                    with path.open('wb') as output:
                        await run_in_threadpool(shutil.copyfileobj,file.file,output)
                    item,created=await run_in_threadpool(library.import_file,path,name)
                    if not created:
                        duplicates.append(name)
                    await run_in_threadpool(enqueue_media,item)
                    result = await run_in_threadpool(library.public, item)
                    result['materialMatch'] = '按选品实时匹配'
                    added.append(result)
                except ValueError as exc:
                    errors.append(f'{name} · {exc}')
                except OSError:
                    errors.append(f'{name} · 文件读写失败')
    return {'added':added,'duplicates':duplicates,'errors':errors}


@app.post('/library/select')
def choose_media(spec:library.Search,request:Request):
    if not analysis_lock.acquire(blocking=False):
        raise HTTPException(409,'本机正在分析素材')
    try:
        key=request.headers.get('x-workflow-id')
        if key and not flowtrace.valid(key):
            raise ValueError('无效的过程编号')
        import smart_pick
        used=smart_pick.published_ranges(OUT)
        return [library.public(item,used=used.get(item['id'],())) for item in library.select(spec,key,used=used,folder=OUT)]
    except MemoryError as exc:
        raise HTTPException(503,'本机可用内存不足，选镜未完成，请稍后重试。') from exc
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    finally:
        analysis_lock.release()

@app.get('/selection/{key}')
def selection_state(key:str):
    with flowtrace.lock:
        search=flowtrace.searches.get(key) if flowtrace.valid(key) else None
        if not search or monotonic()-search[0]>=7200:
            raise HTTPException(404,'预选记录已失效，请重新预选')
        return search[2]


@app.get('/library/{key}/segments/{index}/thumb')
def segment_preview(key:str,index:int,revision:int):
    try:
        return Response(scene_export.thumbnail(key,index,revision),media_type='image/jpeg',
                        headers={'Cache-Control':'no-store'})
    except (ValueError,OSError) as exc:
        raise HTTPException(404,'片段预览不可用') from exc


@app.post('/library/segments/export')
def export_segments(selection:scene_export.Selection):
    if not scene_export.busy.acquire(blocking=False):
        raise HTTPException(409,'正在导出片段，请稍后重试。')
    try:
        return Response(scene_export.render(selection),media_type='video/mp4',
                        headers={'Cache-Control':'no-store','Content-Disposition':'attachment; filename="cuts.mp4"'})
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503,'无法读取素材或写入临时文件，请检查磁盘。') from exc
    finally:
        scene_export.busy.release()


@app.post('/library/{key}')
def edit_media(key:str,spec:library.Update):
    try:
        item=library.update(key,spec)
        enqueue_media(item)
        result = reviewed_media(item)
        result['materialMatch'] = material_match.on_intake(item, reuse=True)
        return result
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc

@app.get('/library/{key}/related')
def similar_media(key:str):
    try:
        return library.related_media(key)
    except ValueError as exc:
        raise HTTPException(404,'素材不可用') from exc


@app.get('/library/{key}/{kind}')
def library_file(key:str,kind:Literal['media','thumb']):
    try:
        src=library.source(key) if kind=='media' else library.thumbnail(key)
        return FileResponse(src)
    except ValueError as exc:
        raise HTTPException(404,'素材不存在或已移出') from exc

@app.get('/art')
def artwork_list():
    return [p.stem for p in sorted(artwork.FOLDER.glob('*.png'),
            key=lambda p:p.stat().st_mtime,reverse=True) if re.fullmatch('[a-f0-9]{32}',p.stem)]

@app.get('/art/{key}/image')
def get_art(key:str):
    if not re.fullmatch('[a-f0-9]{32}',key) or not artwork.path(key).is_file():
        raise HTTPException(404,'图片不存在')
    return FileResponse(artwork.path(key))

@app.get('/art/{key}/workflow')
def art_workflow(key:str):
    if not flowtrace.valid(key) or not artwork.status(key):
        raise HTTPException(404,'没有找到生图任务')
    return flowtrace.read(artwork.path(key).with_suffix('.workflow.json')) or {}

@app.get('/art/{key}')
def art_state(key:str):
    if not re.fullmatch('[a-f0-9]{32}',key):
        raise HTTPException(404,'未找到生成任务')
    result = artwork.status(key)
    if not result:
        raise HTTPException(404,'未找到生成任务')
    return result

@app.post('/art/{key}')
async def make_art(key:str,request:Request):
    try:
        previous = artwork.status(key)
        if previous:
            return previous
        async with request.form(max_files=1,max_fields=1,max_part_size=16384) as form:
            spec = artwork.SceneRequest.model_validate_json(form.get('spec',''))
            reference = form.get('reference')
            if spec.allow_reference!=(reference is not None) or spec.allow_reference!=(spec.mode=='product'):
                raise ValueError('请确认参考图授权')
            pixels = None
            if reference is not None:
                pixels = await run_in_threadpool(artwork.sanitize,await reference.read(),1536)
        previous = artwork.reserve(key)
        if previous:
            return previous
        pool.submit(artwork.run,key,spec,pixels)
        return {'state':'running','key':key}
    except (ValidationError,AttributeError) as exc:
        raise HTTPException(422,'请检查画面描述和参考图') from exc
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc

def draft_from_media(brief,files,folder,*,inventory_only=False):
    if brief.mix_count>1 and not brief.local_cut:
        raise ValueError('多版本混剪需要本机编排')
    if brief.preview_only and not brief.local_cut:
        raise ValueError('待核实素材仅支持本机试剪')
    if brief.local_cut and (not brief.strict_sources or brief.placement!='feed' or brief.timing!='even'
                            or brief.additions or brief.narration or brief.local_story or brief.talent is not None):
        raise ValueError('本机快剪仅支持逛逛常规剪辑，请关闭补图、指定模特和外部旁白')
    if brief.local_story:
        import fieldcuts
        return fieldcuts.local_plan(brief.local_story,files)
    if brief.placement!='free':
        import campaign
        from matching import candidates,framing,inventory
        import guanghe
        layouts={} if brief.placement=='feed' else None
        flowtrace.record('识别商品画面','本机识别文字、重复图和画面布局')
        keep=campaign.info(files,brief.ratio,layouts)
        windows={}
        evidence=keep
        if layouts and '导入顺序' not in brief.prompt and '完整海报' not in brief.prompt:
            usable,windows=guanghe.inventory(keep,layouts)
            if usable and any(i!=brief.talent for i in usable):
                keep=usable
            elif not usable:
                raise ValueError('这些素材里只有表格或文字，没有识别到可展示的商品画面')
        campaign.cast(brief,files,keep)
        filtered=[dict(source=i,reason='相似版式已合并' if i not in evidence else
                       ('参数表' if guanghe.is_table(evidence[i]) else '缺少干净的商品区域'))
                  for i in range(len(files)) if i not in keep]
        flowtrace.record('筛选素材',f'保留 {len(keep)} 份，过滤 {len(filtered)} 份',
                         filtered=filtered)
        import selling
        study=selling.enabled(brief) or (brief.local_cut and brief.placement=='feed')
        extra=[]
        category=''
        base_count=len(files)
        allow=study and not brief.preview_only and brief.fill_from_library and not re.search(
                '只用|仅用|只剪|仅剪|不用素材库|不要补|不补镜|不使用素材库|仅使用上传|纯图|仅图片|不要视频|不要素材库|不从库里|仅限上传|只使用',brief.prompt)
        if allow:
            flowtrace.record('查找同款','核对文件内容及同款标签')
            extra=library.companions(files,LIMIT,strict=True) if brief.strict_sources else library.companions(files,LIMIT)
            files=list(files)
            for item in extra:
                keep[len(files)]=[]
                evidence[len(files)]=[]
                files.append(library.source(item['id']))
        flowtrace.record('提取候选镜头','定位场景切点和取景范围')
        sampling={'mix_count':brief.mix_count} if brief.mix_count>1 else {}
        frames=candidates(files,folder,eligible=keep,study=study,windows=windows if study else None,**sampling)
        if study:
            import movement,categories
            movement.study(frames,files)
            guess=None
            retry=False
            if brief.preview_only:
                category=library.target_category(brief.prompt)
                if category=='甘草金桔' and '甘草' not in brief.prompt:
                    import autocut
                    if not all(library.REVIEWED.get(autocut.digest(files[i]))==category for i in keep):
                        category='金桔'
                lookup=f'{category or "按名称匹配"} · {len(keep)} 份试剪素材，同款或授权未确认'
                flowtrace.record('核对试剪素材',lookup,previewOnly=True,category=category,model='本机试剪')
            elif extra:
                lookup='匹配到同款视频'
            elif not allow:
                lookup='本次仅使用指定素材'
            elif brief.strict_sources:
                lookup='仅使用指定素材，未找到其他已授权同款实拍'
            elif re.search('只限同款|仅同款|只要同款|不要同类',brief.prompt):
                lookup='未找到已关联的同款视频'
            elif len(files)>=24:
                lookup='已达单次素材上限'
            elif sum(f.anchor is not None for f in frames)>=3:
                lookup='优先使用已有视频片段'
            elif not library.video_pool()[0]:
                lookup='素材库暂无视频索引'
                retry=True
            else:
                retry=True
                flowtrace.record('识别品类','未匹配到同款，结合目标、文字和画面判断品类')
                guess,refs=categories.detect(brief.prompt,evidence,frames)
                import continuity
                from planner import instructions
                duration=instructions(brief)[0]['seconds']
                recipe=(guess=='面条' and 10<=duration<=24 and continuity.soup_goal(brief.prompt)
                        and all(f.anchor is None for f in frames))
                matches=categories.related(guess,refs,3,prefer_recipe=recipe)
                flowtrace.record('检索同类场景',f'{guess or "未确认品类"} · {len(matches)} 个候选视频',
                                 category=guess,candidates=[dict(name=m['name'],id=m['id']) for m in matches])
                lookup=f'{guess} · 未找到相似实拍' if guess else '未能确认商品品类'
                if matches:
                    lookup=f'{guess} · 候选视频没有合适的动作'
                for candidate in matches:
                    flowtrace.record('检查候选',candidate['name'])
                    verify_recipe=candidate.pop('verify_recipe',False)
                    path=library.source(candidate['id'])
                    if path in files:
                        flowtrace.record('跳过候选','已在本次输入中')
                        continue
                    if sum(p.stat().st_size for p in files)+candidate['bytes']>LIMIT:
                        lookup=f'{guess} · 补镜后超过素材大小限制'
                        flowtrace.record('跳过候选',lookup)
                        continue
                    additions=candidates([path],folder,eligible={0},study=True)
                    movement.study(additions,[path])
                    shots=categories.keep_actions(additions,guess)
                    if guess=='腊肠':
                        import fieldcuts
                        if candidate['id']==fieldcuts.REELS['腊肠']['key']:
                            for shot in shots:
                                shot.usage=('腊肠切片特写' if shot.anchor<3.17 else
                                            '揭盖展示腊肠饭' if shot.anchor<6.17 else
                                            '淋入酱汁' if shot.anchor<7.5 else '腊肠配饭')
                            shots=[shot for shot in shots if shot.anchor>=3.17]
                        elif candidate.get('reviewed'):
                            flowtrace.record('跳过候选','该段是原料展示，不能作为烹饪动作')
                            continue
                    if verify_recipe and not continuity.check_recipe(shots):
                        flowtrace.record('跳过候选','未验证出连续的制作动作')
                        continue
                    if not shots:
                        flowtrace.record('跳过候选','没有通过动作和场景筛选的片段')
                        continue
                    flowtrace.record('选中补镜',f'{candidate["name"]} · {len(additions)} 段中保留 {len(shots)} 段'+
                                     (' · 连续烹饪过程已核对' if verify_recipe else ''))
                    for f in shots:
                        f.index=len(files)
                    frames.extend(shots)
                    evidence[len(files)]=[]
                    files.append(path)
                    category=guess
                    extra=[candidate]
                    lookup=f'{guess} · 找到{len(shots)}段可用动作'
                    break
            if guess=='面条':
                before={f.index for f in frames}
                frames=categories.noodle_photos(frames,windows,base_count)
                filtered.extend(dict(source=i,reason='拼图或重复的干面特写') for i in sorted(before-{f.index for f in frames}))
            flowtrace.record('核对选镜范围',lookup,filtered=filtered,lookup=lookup,
                             added=[m['name'] for m in extra])
            labels=framing(frames)
            import autocut
            pool=[]
            if brief.strict_sources:
                from engine import SIZES
                from planner import instructions
                options=instructions(brief)[0]
                target=SIZES[options['ratio']] if options['fit']=='cover' else None
                pool=autocut.inventory(files,frames,windows,labels,evidence,brief.prompt,target=target,
                                       canonical_product=brief.canonical_product,product_form=brief.product_form)
                if inventory_only and brief.local_cut and not allow:
                    # Internal batch planning uses these exact candidates. Avoid building
                    # and then discarding an unrelated, template-based first edit.
                    return pool
                if brief.local_cut:
                    import smart_pick
                    used=smart_pick.published_ranges(OUT)
                    if brief.mix_count==1 and not instructions(brief)[1]:
                        import reel_guard,admission
                        admission.mark(pool,files,target)
                        fresh=reel_guard.prepare(pool,files,target,brief.prompt,OUT,used)
                        if fresh is not None:
                            flowtrace.record('核对清晰度和试剪历史',
                                f'{sum(bool(r.get("hdCandidate")) for r in pool)} 个全屏清晰候选，复核新增 {fresh} 个未取用片段。试剪与送审分开。',inventory=pool)
                    if used:
                        for row in pool:
                            spans=used.get(row.get('assetId'))
                            if spans and row.get('anchor') is not None:
                                row['submittedFraction']=autocut.covered(row['start'],row['end'],spans)
                        count=sum(r.get('submittedFraction',0)>0 for r in pool)
                        flowtrace.record('核对已送审时段',f'{count} 个候选与历史送审时段有交集，优先新镜头',inventory=pool)
            if brief.local_cut and (brief.mix_count>1 or brief.common_shots):
                import remix,intent
                choices=None
                if brief.mix_count==1 and any(intent.requested(a,brief.prompt) for a in intent.ACTIONS):
                    choices=remix.supplements(brief,pool,files,LIMIT)
                if brief.mix_count>1 or choices:
                    return remix.plan(brief,pool,files,extra,lookup,LIMIT,choices)
            if brief.local_cut:
                result=autocut.local_plan(brief,pool)
            else:
                result=selling.plan(brief,evidence,windows,frames,labels,category,base_count)
            if retry and not extra and not guess and allow:
                # A second local lookup can offer candidates without a new paid planning call.
                product=result['strategy'].get('product','')
                import video_index
                keys=[k for k,p in video_index.ALIASES.items() if re.search(p,product)]
                if len(keys)==1:
                    try:
                        ranked=library.rank(library.Search(goal=keys[0]))
                    except ValueError:
                        ranked=[]
                    offered=[]
                    for score_value,item in ranked:
                        if not item['video'] or re.search('同款[:：]|不补镜',item['tags']):
                            continue
                        try:
                            library.source(item['id'])
                        except ValueError:
                            continue
                        offered.append(dict(name=item['name'],id=item['id'],score=round(score_value,2)))
                        if len(offered)>=4:
                            break
                    lookup=f'分析后补查{keys[0]} · {len(offered)} 条供复核，未确认同款，未混入'
                    flowtrace.record('分析后补查',lookup,lookup=lookup,candidates=offered)
            result['strategy'].update(lookup=lookup,retry_footage=retry and not extra)
            if extra:
                result['companions']=[library.public(item) for item in extra]
                used=[s for s in result['edit'].shots if s.source>=base_count]
                names=list(dict.fromkeys(extra[s.source-base_count]['name'] for s in used))
                reason=f'{category}同类场景示意，未确认同款' if category else '同款素材库'
                result['strategy']['sources']=f'{reason} · 实际使用{len(used)}镜 · '+ '、'.join(names)
            return result
        labels=framing(frames)
        hints=inventory(frames,labels)
        for hint in hints:
            if hint[0]-1==brief.talent:
                hint[2]='指定模特'
        rows=guanghe.recipe(brief,evidence,keep) if windows and '多种吃法' in brief.prompt else []
        outline=[row[3] for row in rows]
        flowtrace.record('规划分镜',f'从 {len(frames)} 个候选画面中规划镜头，计划补图 {brief.additions} 张',
                         inventory=[dict(id=i,source=v[0]-1,description=v[2],tags=f'{v[1]} · {v[3]}')
                                    for i,v in enumerate(hints,1)])
        result=director.compose(brief,hints if brief.visual else None,evidence,outline)
        if rows:
            guanghe.bind_recipe(result,rows,windows)
            product=guanghe.product_name(evidence)
            for shot in result['edit'].shots:
                shot.text=shot.text.replace('【品名】',product)
            result['polished']=result['polished'].replace('【品名】',product)
        else:
            campaign.assign(result,brief,keep,frames,labels,files,folder)
            if windows:
                guanghe.apply_windows(result,windows)
        return result
    if not brief.visual:
        flowtrace.record('规划分镜','依据创作目标和素材列表编排')
        return director.compose(brief)
    from matching import candidates, framing, inventory, match_frames
    frames = candidates(files,folder)
    labels = framing(frames)
    flowtrace.record('规划分镜',f'已抽取 {len(frames)} 个画面')
    result = director.compose(brief,inventory(frames,labels))
    if result['match']:
        return match_frames(result,files,folder,frames,brief.names,labels)
    return result

@app.get('/examples/field')
def field_examples():
    import fieldcuts
    result=[]
    for product,spec in fieldcuts.REELS.items():
        try:
            item=library.entry(spec['key'])
            library.source(item['id'])
        except ValueError:
            continue
        if re.search('不补镜|同款[:：]',item['tags']):
            continue
        result.append(dict(product=product,goal=spec['goal'],item=library.public(item)))
    return result

@app.get('/examples/market/{kind}')
def market_clip(kind:Literal['main','feed','detail']):
    from bean_film import DEST,TITLES
    src=DEST/(TITLES[kind]+'.mp4')
    if not src.is_file():
        raise HTTPException(404,'本机没有该案例')
    return FileResponse(src,media_type='video/mp4')

@app.get('/workflow/{key}')
def planning_record(key:str):
    data=flowtrace.snapshot(key)
    if data is None:
        raise HTTPException(404,'暂无规划过程')
    return data

@app.get('/history/{key}/workflow')
def export_record(key:str):
    if flowtrace.valid(key):
        movie=next(OUT.glob(f'成片-*-{key}.mp4'),None)
        if movie:
            data=flowtrace.read(movie.with_suffix('.workflow.json')) or {}
            if data:
                data['quality']=quality.assess(data,history_sources(movie.name))
            return data
    raise HTTPException(404,'未找到成片')

@app.post('/compose')
@app.post('/match')
async def match(request:Request):
    if not analysis_lock.acquire(blocking=False):
        raise HTTPException(409,'本机正在分析其他素材，请稍后再试')
    try:
        with tempfile.TemporaryDirectory(prefix='.match-',dir=ROOT) as work:
            folder = Path(work)
            async with request.form(max_files=24,max_fields=2,max_part_size=65536) as form:
                brief = Brief.model_validate_json(form.get('brief',''))
                files = await read_files(form,folder)
            if len(files)!=len(brief.names):
                raise ValueError('文件数量已改变，请重新导入')
            if request.url.path == '/compose':
                trace=request.headers.get('x-workflow-id')
                with flowtrace.planning(trace,brief,form,director.DEFAULT_MODEL):
                    result=await run_in_threadpool(draft_from_media,brief,files,folder)
                    if trace:
                        flowtrace.finish(result)
                        result['workflow']=flowtrace.snapshot(trace)
                    return result
            result = parse(brief)
            from matching import match_frames
            return await run_in_threadpool(match_frames,result,files,folder)
    except ValidationError as exc:
        raise HTTPException(422,'请检查素材和剪辑要求') from exc
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logging.exception('Visual matching failed')
        raise HTTPException(500,'画面分析失败，请检查本机模型，或关闭画面选镜后重试') from exc
    finally:
        analysis_lock.release()

def asset_list(form,inputs):
    slots=json.loads(form['slots']) if 'slots' in form else [None]*len(inputs)
    uploads=iter(form.getlist('media'))
    assets=[]
    for path,slot in zip(inputs,slots):
        if slot:
            item=library.entry(slot)
            name=item['name']
            kind='素材库'
        else:
            file=next(uploads,None)
            name=Path(file.filename).name if file else path.name
            kind='上传' if file else '示例'
        assets.append({'name':name[:240],'from':kind,'libraryId':slot,'type':'视频' if path.suffix.lower() in VIDEOS else '图片'})
    return assets


def source_list(form,inputs,edit):
    assets=asset_list(form,inputs)
    return [dict(assets[s.source] if not s.generated else
                 {'name':'AI 补图','from':'生成','type':'图片'},anchor=s.anchor,slot=s.source) for s in edit.shots]

def history_sources(name):
    path=(OUT/name).with_suffix('.sources.json')
    if not path.is_file():
        return []
    try:
        return json.loads(path.read_text('utf8'))
    except (OSError,ValueError):
        return []

def save_batch(key,takes,batch,timeline,started):
    # Publish the primary MP4 last. Its workflow is the durable job receipt.
    names=[f'成片-{datetime.now():%Y%m%d-%H%M%S}-{key if not i else uuid.uuid4().hex}.mp4'
           for i in range(len(takes))]
    batch=dict(batch,files=names)
    for i,(movie,timing,record) in enumerate(takes):
        record.update(timeline=timeline,renderSeconds=round(monotonic()-started,2))
        record['inspection'].update(batch=batch,index=i+1)
        timing['quality']=record['quality']=quality.assess(record,timing['sources'])
        timing.update(workflowSaved=True,batch=batch)
        movie.with_suffix('.sources.json').write_text(json.dumps(timing['sources'],ensure_ascii=False),encoding='utf8')
        if not flowtrace.save(movie.with_suffix('.workflow.json'),record):
            raise ValueError('无法保存质检报告，未交付本批成片，请检查磁盘空间')
    publish(names,takes)
    message=f'目标 {batch["requested"]} 条 · 本机初检通过 {batch["accepted"]} 条'
    if batch.get('mixed'):
        message+=f' · 共保存 {len(takes)} 版，其中 {batch["previews"]} 版仅供预览'
    elif not batch['accepted']:
        message+=' · 仅保留 1 条预览'
    return dict(state='ready',file=names[0],percent=100,message=message,timing=takes[0][1])


def publish(names,takes):
    moved=[]
    try:
        for name,(movie,*_) in reversed(list(zip(names,takes))):
            for ext in ('.sources.json','.workflow.json','.mp4'):
                target=(OUT/name).with_suffix(ext)
                movie.with_suffix(ext).rename(target)
                moved.append(target)
    except OSError:
        for path in reversed(moved):
            path.unlink(missing_ok=True)
        raise


def run(key,edit,inputs,tmp,sources=None,workflow=None,assets=None):
    started=monotonic()
    timeline=[]
    candidate=''
    def progress(percent,message):
        nonlocal candidate
        if percent==4 and '条候选' in message:
            candidate=message.split(' · ')[0]
        elif percent in (3,99):
            candidate=''
        elif candidate:
            message=candidate+' · '+message
        timeline.append(dict(title=message,percent=percent,seconds=round(monotonic()-started,2)))
        jobs[key] = {'state':'running','percent':percent,'message':message}
    try:
        trace=workflow.get('planning') or {}
        if edit.auto_check:
            import autocut
            if not trace.get('plan') or not trace.get('inventory'):
                raise ValueError('未找到可用的选镜记录，请重新生成分镜。')
            progress(2,'读取历史成片和原片取材记录')
            takes,batch=autocut.produce(edit,assets,inputs,tmp,trace,OUT,progress,render)
            import scene_tags
            takes,batch=scene_tags.verified_takes(takes,batch,trace.get('goal',''))
            progress(99,'保存来源、质检报告和批次结果')
            with originals.preserve(OUT,inputs,assets,trace,edit.keep_originals) as rows:
                for _,_,record in takes:
                    record['originals']=rows
                    if workflow.get('assist'):
                        record['assist']=workflow['assist']
                if workflow.get('assist'):
                    recheck_assist(workflow['assist'])
                jobs[key]=save_batch(key,takes,batch,timeline,started)
            return
        name = f'成片-{datetime.now():%Y%m%d-%H%M%S}-{key}.mp4'
        if sources:
            quality.identify(sources,inputs)
            if edit.placement=='feed':
                conflicts=quality.copy_issues(flowtrace.storyboard(edit),sources)
                if conflicts:
                    raise ValueError('未导出，'+conflicts[0]+'。请修改台词或替换镜头。')
            for shot,item in zip(edit.shots,sources):
                shot.illustration=item['identity']=='同类示意'
        movie=tmp/name
        timing = render(edit,inputs,tmp,movie,progress)
        for item,window in zip(sources or [],timing.get('windows',[])):
            item.update(window)
        if sources:
            import scene_tags
            scene_tags.verify(movie,trace.get('goal',''),sources,flowtrace.storyboard(edit))
        progress(99,'保存来源与核对结果')
        if sources:
            for item,start,end in zip(sources,timing['cuts'],timing['cuts'][1:]):
                item.update(start=round(start,2),end=round(end,2))
            timing['sources']=sources
        movie.with_suffix('.sources.json').write_text(json.dumps(sources or [],ensure_ascii=False),encoding='utf8')
        with originals.preserve(OUT,inputs,assets,trace,edit.keep_originals) as rows:
            workflow['originals']=rows
            workflow.update(export=flowtrace.storyboard(edit),review=timing.get('review',''),
                            actualSeconds=timing.get('seconds'),interpolated=timing.get('interpolated',[]),
                            voiced=timing.get('voiced',False),ratio=edit.ratio,animated=timing.get('animated',False))
            workflow.update(timeline=timeline,renderSeconds=round(monotonic()-started,2))
            workflow['quality']=quality.assess(workflow,sources or [])
            timing['quality']=workflow['quality']
            if not flowtrace.save(movie.with_suffix('.workflow.json'),workflow):
                raise ValueError('未能保存原素材记录，请检查磁盘空间。')
            publish([name],[(movie,timing,workflow)])
            timing['workflowSaved']=True
        jobs[key] = {'state':'ready','file':name, 'percent':100,'message':'成片已保存',
                     'timing':timing}
    except (subprocess.TimeoutExpired, TimeoutError):
        jobs[key] = {'state':'failed','message':'剪辑超时，请缩短原片或降低分辨率后重试。','timeline':timeline}
    except ValueError as exc:
        jobs[key] = {'state':'failed','message':str(exc),'timeline':timeline}
    except Exception:
        logging.exception('Render failed')
        jobs[key] = {'state':'failed','message':'处理失败，请检查磁盘空间和系统中文语音','timeline':timeline}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

@app.get('/jobs/{key}')
async def status(key:str, assist:bool=False):
    receipt = assist_receipt(key)
    if assist and not receipt:
        if jobs.get(key, {}).get('state') == 'uploading':
            raise HTTPException(404, '选品任务尚未完成核对')
        exists = key in jobs or (flowtrace.valid(key) and next(OUT.glob(f'成片-*-{key}.mp4'), None))
        raise HTTPException(409 if exists else 404, '没有可复核的选品任务，请重新选品')
    if receipt:
        await run_in_threadpool(verify_receipt, receipt)
    if key in jobs:
        job=jobs[key]
        if assist:
            job = dict(job, assist=receipt)
        if job.get('planning'):
            events=(flowtrace.snapshot(key) or {}).get('events',[])
            if events:
                return dict(job,message=events[-1]['title'])
        return job
    if re.fullmatch('[a-f0-9]{32}',key):
        result = next(OUT.glob(f'成片-*-{key}.mp4'),None)
        if result:
            row=history_info(result)
            batch=row['quality'].get('inspection',{}).get('batch')
            return {**({'assist':receipt} if assist else {}),'state':'ready','file':result.name,'percent':100,'message':'成片已保存',
                    'timing':{'sources':row['sources'],'quality':row['quality'],'batch':batch}}
    raise HTTPException(404,'没有找到此任务，请检查本地成片记录')

def render_sources(form,inputs,edit):
    if not inputs or any(s.source>=len(inputs) for s in edit.shots):
        raise ValueError('请检查素材与分镜的对应关系')
    if edit.batch_size>1 and not edit.auto_check:
        raise ValueError('批量生成需要开启自动选镜与质检')
    if edit.auto_check and (edit.placement!='feed' or not edit.review or edit.local_animation or
                            edit.timing!='even' or edit.narration or any(
                            s.generated or s.scene_prompt for s in edit.shots)):
        raise ValueError('批量和自动返工仅适用于常规逛逛实拍剪辑')
    assets=asset_list(form,inputs)
    sources=source_list(form,inputs,edit)
    return assets,sources


def validate_plan(edit,trace):
    if edit.auto_check and (not trace or trace.get('state')!='ready' or
                            trace.get('plan')!=flowtrace.storyboard(edit)):
        raise ValueError('分镜已变化或记录过期，请重新规划，手动修改后请使用高级编辑')


def assist_receipt(key):
    if not flowtrace.valid(key):
        return None
    if key in jobs:
        return assist_receipts.get(key)
    movie = next(OUT.glob(f'成片-*-{key}.mp4'), None)
    if movie:
        return (flowtrace.read(movie.with_suffix('.workflow.json')) or {}).get('assist')


def recheck_assist(receipt):
    from types import SimpleNamespace
    slots = receipt['ids']
    if (not isinstance(slots, list) or not 1 <= len(slots) <= 6 or len(set(slots)) != len(slots)
            or not all(isinstance(k, str) and re.fullmatch('[a-f0-9]{64}', k) for k in slots)
            or not isinstance(receipt['preview'], bool) or not isinstance(receipt['manual'], bool)
            or not receipt['shop'] or not receipt['version'] or len(receipt['stamps']) != len(slots)):
        raise ValueError('选品记录不完整，请重新选品')
    brief = SimpleNamespace(names=[''] * len(slots), prompt='', preview_only=receipt['preview'],
                            canonical_product=receipt['subject'], product_form=receipt['form'])
    return check_assist_sources(slots, receipt['item'], brief, receipt.copy())


def verify_receipt(receipt):
    try:
        recheck_assist(receipt)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise HTTPException(409, '店铺、商品或原片授权已变化，请重新选品') from exc


def check_assist_sources(slots,item_id,brief,receipt=None):
    import related_preview
    if receipt is None:
        receipt = {}
    if not slots or len(set(slots)) != len(slots) or len(slots) > 6:
        raise ValueError('请重新选择一至六条不同的原片')
    manual = receipt.get('manual', False)
    if manual and not brief.preview_only:
        raise ValueError('手选试剪不能转为正式剪辑')
    items=[library.entry(slot) for slot in slots]
    if [row['id'] for row in items] != slots:
        raise ValueError('原片编号已变化')
    with guanghe_review.database() as db:
        shops=material_match.shops(db)
        product=guanghe_review.catalog(db,shops[0])['items'].get(item_id) if len(shops)==1 else None
    if not product:
        raise ValueError('无法核实当前店铺和商品，请重新选品')
    shop = shops[0]
    version = related_preview.product_version(shop, item_id, product)
    stamps = [material_match.facts(row.get('_beforeBinding', row))['stamp'] for row in items]
    snapshot = {'shop': shop, 'version': version, 'stamps': stamps, 'ids': slots,
                'item': item_id, 'preview': brief.preview_only, 'manual': manual}
    if any(receipt.get(k, v) != v for k, v in snapshot.items()):
        raise ValueError('店铺、商品或原片已变化，请重新选品')
    import sku_match
    linked,held=material_match.edit_links(items)
    if brief.preview_only:
        saved, usable, targets, _ = related_preview.preview_sources(
            item_id, items, held, manual=manual, shop=shop, automatic_batch=True
        )
        if related_preview.product_version(shop, item_id, saved) != version:
            raise ValueError('商品资料已变化，请重新选品')
        if any(slot not in usable for slot in slots):
            raise ValueError('原片缺少相符的主体、规格或授权证据')
        target = related_preview.shared_target(product['name'], slots, targets)
    else:
        target = sku_match.profile(product['name'])
    _,name,form=target
    if ((brief.canonical_product and brief.canonical_product!=name) or
            (brief.product_form and brief.product_form!=form)):
        raise ValueError('商品品名或形态已变化，请重新选品')
    snapshot.update(subject=name, form=form)
    brief.canonical_product,brief.product_form=name,form
    if name and not brief.prompt.startswith(name):
        brief.prompt=name+'，'+brief.prompt
    # A saved association is historical metadata. Recheck the original frames even
    # on direct job submissions and when resuming work after planning.
    matcher = None
    if not brief.preview_only:
        matcher = sku_match.Matcher(shops[0], {item_id: product}, guanghe_review.now()[:10])
    for item in items:
        if len(sku_match.images.usable_views(item)) < 2:
            raise ValueError('缺少两幅独立的商品画面，请补充实拍')
        if matcher:
            if problem := sku_match.variant_problem(item,target):
                raise ValueError(problem)
            row = dict(state='待复核', usage=library.usage(item))
            _, checked = matcher.classify(item, row, item_id)
            if checked['tier'] not in (sku_match.HIGH, sku_match.AUTO):
                raise ValueError(checked['reason'])
    verified = {}
    if not brief.preview_only:
        verified = material_match.delivery_groups(items, item_id, shops[0], product['name'])
    if len(brief.names)!=len(items):
        raise ValueError('原片数量已变化，请重新选品')
    groups=set()
    for item in items:
        key=item['id']
        facts=material_match.facts(item)
        if facts['conflict'] or (facts['ids'] and facts['ids']!=[item_id]):
            raise ValueError('原片登记商品编号与选品不一致')
        if (key in held or not library.licensed(item) or not item.get('video')
                or item.get('indexState')!='ready' or item.get('archived')):
            raise ValueError('原片暂不可用，请重新核对')
        if brief.preview_only:
            continue
        group=verified.get(key,'')
        if group:
            groups.add(group)
        if (linked.get(key,item_id)!=item_id or (group and group!=item_id and not group.endswith('-'+item_id))
                or (not brief.preview_only and (not group or item.get('previewOnly')))):
            raise ValueError('原片同款核对未通过，请重新选品')
    if len(groups)>1:
        raise ValueError('原片同款组不一致')
    snapshot['group'] = next(iter(groups), '')
    if receipt.get('group', snapshot['group']) != snapshot['group']:
        raise ValueError('原片同款组已变化，请重新选品')
    receipt.update(snapshot)
    brief.names=[item['name'] for item in items]
    return {item['id']: dict(item=item_id, shop=shops[0], name=product['name'])
            for item in items if item['id'] in verified and item['id'] not in linked
            and not library.product_group(item)}


def plan_and_render(key,brief,inputs,tmp,form,slots,item_id,receipt):
    with library.delivery_scope() as evidence:
        _plan_and_render(key,brief,inputs,tmp,form,slots,item_id,evidence,receipt)


def _plan_and_render(key,brief,inputs,tmp,form,slots,item_id,evidence,receipt):
    try:
        evidence.update(check_assist_sources(slots,item_id,brief,receipt))
        with flowtrace.planning(key,brief,form,director.DEFAULT_MODEL):
            result=draft_from_media(brief,inputs,tmp)
            flowtrace.finish(result)
        edit=Edit.model_validate({**result['edit'].model_dump(),'auto_check':True,'batch_size':1})
        if evidence != check_assist_sources(slots,item_id,brief,receipt):
            raise ValueError("同款资格已变化，请重新选品")
        assets,sources=render_sources(form,inputs,edit)
        trace=flowtrace.snapshot(key)
        validate_plan(edit,trace)
    except Exception as exc:
        message='素材分析失败，请核对原片和本机模型'
        if isinstance(exc,(subprocess.TimeoutExpired,TimeoutError)):
            message='分析超时，请减少原片数量或缩短原片后重试。'
        elif isinstance(exc,ValueError) and not isinstance(exc,ValidationError):
            message=str(exc)[:150]
        else:
            logging.exception('Assistant planning failed')
        jobs[key]={'state':'failed','message':message}
        shutil.rmtree(tmp,ignore_errors=True)
        return
    finally:
        analysis_lock.release()
    run(key,edit,inputs,tmp,sources,{'planning':trace,'assist':receipt},assets)


@app.get('/assist/stock/{item}')
def stock_offer(item: str, shop: str, version: str = ''):
    import stock_queue
    worker = getattr(film_library.state, 'stock', None)
    if not worker or not worker.initialized:
        raise HTTPException(503, '预生产库存尚未就绪，请稍后刷新')
    try:
        data = stock_queue.status(shop, item)
        rows = data['rows']
        headers = {'Cache-Control': 'no-store'}
        if not version:
            result = {'previewOnly': True, 'name': data['name'], 'rows': rows[:1]}
            return JSONResponse(result, headers=headers)
        if not any(row['id'] == version for row in rows):
            raise HTTPException(409, '商品或试片信息变化，请重新选品')
        return FileResponse(stock_queue.play(shop, version, item), media_type='video/mp4', headers=headers)
    except (OSError, ValueError, KeyError):
        raise HTTPException(503, '无法核对库存信息，请稍后重试')


class CombinationPreview(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    item: str = Field(pattern=r'^[1-9][0-9]{7,18}$')
    shop: str | None = Field(default=None, min_length=1)
    version: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    sources: list[Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]] = Field(default_factory=list, max_length=6)


@app.post('/assist/combinations')
def combination_preview(change: CombinationPreview):
    import mix_preview
    if not analysis_lock.acquire(blocking=False):
        raise HTTPException(409, '本机正在分析其他素材，请稍后重试')
    try:
        if change.shop or change.version:
            import related_preview
            shop, name, image = mix_preview.current(change.item)
            current = related_preview.product_version(shop, change.item, {'name': name, 'imageUrl': image})
            if change.shop != shop or change.version != current:
                raise ValueError('店铺或商品信息已变化')
        return mix_preview.produce(change.item, change.sources)
    except (ValueError, OSError, KeyError, TypeError):
        logging.exception('组合试剪未通过复核')
        raise HTTPException(409, '商品、镜头或授权信息缺失或已变化，请重新核对')
    finally:
        analysis_lock.release()


@app.get('/assist/combinations/{item_id}')
def combination_video(item_id: str, version: str):
    import mix_preview
    try:
        movie, _ = mix_preview.lookup(item_id, version)
    except (ValueError, OSError, KeyError, TypeError):
        raise HTTPException(409, '组合试剪已失效，请重新核对')
    return FileResponse(movie, media_type='video/mp4', headers={'Cache-Control':'no-store'})


class PepperPreview(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    item: str = Field(pattern=r'^[1-9][0-9]{7,18}$')
    primary: str = Field(pattern=r'^[0-9a-f]{64}$')


@app.post('/assist/cooking-preview')
def cooking_preview(change: PepperPreview):
    import pepper_story
    if not analysis_lock.acquire(blocking=False):
        raise HTTPException(409, '本机正在分析其他素材，请稍后重试')
    try:
        import related_preview
        if not related_preview.preview_allowed(change.item, [library.entry(change.primary)], {change.primary}):
            raise ValueError('主片不符合试剪条件')
        result = pepper_story.produce(change.item, change.primary)
        if result and not related_preview.lookup(change.item):
            raise ValueError('搭配试剪已失效')
        return result
    except (ValueError, OSError, KeyError, TypeError):
        logging.exception('本机搭配试剪未通过复核')
        raise HTTPException(409, '搭配镜头或同款信息已变化，已停止，请重新核对')
    finally:
        analysis_lock.release()


@app.get('/assist/proof/{item_id}')
def assistant_proof(item_id: str, version: str = ''):
    import related_preview
    try:
        found = related_preview.lookup(item_id)
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(409, '试剪来源或证据变化，请重新核对')
    if not version:
        return JSONResponse(found[1] if found else None, headers={'Cache-Control':'no-store'})
    if not found or found[1]['sha'] != version:
        raise HTTPException(409, '试剪已失效')
    return FileResponse(found[0], media_type='video/mp4', headers={'Cache-Control':'no-store'})


@app.post('/assist/jobs',status_code=202)
async def start_assist_job(request:Request):
    # Keep the preallocated id on disconnect. API clients may also request a server id.
    key=request.headers.get('x-workflow-id',uuid.uuid4().hex)
    return await assist_job(request,key)


@app.post('/assist/jobs/{key}')
async def assist_job(request:Request,key:str):
    state=await enqueue_job(request,key,assistant=True)
    return dict(state,job_id=key)


@app.post('/jobs/{key}')
async def submit(request:Request,key:str):
    return await enqueue_job(request,key,assistant=False)


async def assist_request(request):
    async with request.form(max_files=0, max_fields=7, max_part_size=65536) as form:
        required = {'itemId', 'slots', 'brief'}
        if (not required <= form.keys() or len(form.multi_items()) != len(form)
                or set(form) - required - {'selection', 'shop', 'version', 'stamps'}
                or form.get('selection', 'auto') not in ('auto', 'manual')):
            raise ValueError('选品参数错误')
        item_id = form['itemId']
        brief = Brief.model_validate_json(form['brief'])
        slots = json.loads(form['slots'])
        if (not re.fullmatch('[1-9][0-9]{0,18}',item_id)
                or not isinstance(slots,list) or not 1<=len(slots)<=6
                or not all(isinstance(k,str) and re.fullmatch('[a-f0-9]{64}',k) for k in slots)
                or len(slots)!=len(set(slots)) or not brief.local_cut or not brief.strict_sources
                or brief.fill_from_library or brief.voice or brief.mix_count!=1 or brief.common_shots):
            raise ValueError('选品剪辑仅支持一至六条不同的本机同款实拍')
        receipt = {'manual': form.get('selection') == 'manual',
                   'request': guanghe_review.digest(brief.model_dump(mode='json'))}
        for field in ('shop', 'version', 'stamps'):
            if field in form:
                receipt[field] = json.loads(form[field]) if field == 'stamps' else form[field]
        await run_in_threadpool(check_assist_sources, slots, item_id, brief, receipt)
        return form, slots, item_id, brief, receipt


async def enqueue_job(request:Request,key:str,*,assistant:bool):
    if not re.fullmatch('[a-f0-9]{32}',key):
        raise HTTPException(422,'无效的剪辑任务')
    if key in jobs or next(OUT.glob(f'成片-*-{key}.mp4'),None):
        original = assist_receipt(key)
        if assistant or original:
            if not assistant or not original:
                raise HTTPException(409, '无法核实原任务，请重新选品')
            try:
                *_, current = await assist_request(request)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                raise HTTPException(409, '选品或授权发生变化，请重新选品') from exc
            if current != original:
                raise HTTPException(409, '任务编号已用于其他选品或剪辑参数')
        return await status(key)
    if any(j['state'] in ('uploading','running') for j in jobs.values()):
        raise HTTPException(409,'本机正在导出其他视频，请稍后再试')
    lock_owned=False
    # The final receipt and MP4 are published by same-volume renames.
    work_root = ROOT if ROOT.stat().st_dev == OUT.stat().st_dev else OUT.resolve()
    tmp = Path(tempfile.mkdtemp(prefix='.job-',dir=work_root))
    assist_receipts.pop(key, None)
    jobs[key] = {'state':'uploading','message':'正在导入素材','percent':1}
    try:
        if assistant:
            lock_owned=analysis_lock.acquire(blocking=False)
            if not lock_owned:
                jobs.pop(key,None)
                shutil.rmtree(tmp,ignore_errors=True)
                raise HTTPException(409,'本机正在分析其他素材，请稍后再试')
            form, slots, item_id, brief, receipt = await assist_request(request)
            assist_receipts[key] = receipt
            inputs=await read_files(form,tmp)
            jobs[key]={'state':'running','message':'正在分析镜头和编排文案','percent':1,'planning':True}
            pool.submit(plan_and_render,key,brief,inputs,tmp,form,slots,item_id,receipt)
            lock_owned=False
            return jobs[key]
        async with request.form(max_files=24,max_fields=2,max_part_size=65536) as form:
            edit = Edit.model_validate_json(form['edit'])
            inputs = await read_files(form,tmp)
            assets,sources=render_sources(form,inputs,edit)
        jobs[key] = {'state':'running','message':'准备剪辑','percent':2}
        trace=flowtrace.snapshot(request.headers.get('x-workflow-id'))
        workflow={'planning':trace if trace and trace['state']=='ready' else None}
        validate_plan(edit,trace)
        pool.submit(run,key,edit,inputs,tmp,sources,workflow,assets)
        return jobs[key]
    except (HTTPException, asyncio.CancelledError):
        jobs.pop(key,None)
        shutil.rmtree(tmp,ignore_errors=True)
        raise
    except Exception as exc:
        shutil.rmtree(tmp,ignore_errors=True)
        msg = '素材或分镜格式有误，请检查后重试'
        if isinstance(exc, ValueError) and not isinstance(exc, (ValidationError,json.JSONDecodeError)):
            msg = str(exc)[:100]
        jobs[key] = {'state':'failed','message':msg}
        raise HTTPException(422,msg) from exc
    finally:
        if lock_owned:
            analysis_lock.release()

review_lock=threading.Lock()


class VideoListing(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True,str_strip_whitespace=True)
    shop: str=Field(min_length=1,max_length=80)
    itemId: str=Field(pattern=r'^[1-9][0-9]{0,18}$')
    name: str=Field(min_length=1,max_length=150)
    videoId: str=Field(default='',max_length=100,pattern=r'^[A-Za-z0-9_-]*$')
    status: Literal['待核对','未上架','已上架','已下架']


class PlatformResult(BaseModel):
    listing: VideoListing | None=None
    model_config=ConfigDict(extra='forbid',strict=True,str_strip_whitespace=True)
    state: Literal['未送审','审核中','通过','驳回']
    reason: str=Field(default='',max_length=300)
    revision: int=Field(ge=0)


def review_info(p):
    path=p.with_suffix('.platform.json')
    if not path.exists():
        return dict(state='未送审',reason='',revision=0)
    data=flowtrace.read(path)
    if (not isinstance(data,dict) or type(data.get('revision')) is not int or data['revision']<1
            or data.get('state') not in ('未送审','审核中','通过','驳回')):
        return dict(state='记录异常',reason='',revision=-1)
    if 'listing' in data:
        try:
            VideoListing.model_validate(data['listing'])
        except ValidationError:
            return dict(state='记录异常',reason='',revision=-1)
    if 'firstDecision' not in data:
        # Older files were overwritten on each edit. Only a single revision is unambiguous.
        data['firstDecision']=data['state'] if data['revision']==1 and data['state'] in ('通过','驳回') else (
            '未知' if data['revision']>1 else None)
    if (data['firstDecision'] not in (None,'通过','驳回','未知')
            or (not data['firstDecision'] and data['state'] in ('通过','驳回'))):
        return dict(state='记录异常',reason='',revision=-1)
    return data


@app.post('/history/{key}/review')
def review_result(key:str,change:PlatformResult):
    movie=next(OUT.glob(f'成片-*-{key}.mp4'),None) if flowtrace.valid(key) else None
    if not movie or not movie.is_file():
        raise HTTPException(404,'找不到成片')
    if change.state=='驳回' and not change.reason:
        raise HTTPException(422,'请填写淘宝的驳回原因')
    with review_lock:
        old=review_info(movie)
        if old['revision']!=change.revision:
            raise HTTPException(409,'记录已变化，请刷新成片记录后重新确认。')
        first=old.get('firstDecision')
        if first is None and change.state in ('通过','驳回'):
            first=change.state
        data=dict(state=change.state,reason=change.reason if change.state=='驳回' else '',
                  firstDecision=first,revision=change.revision+1,updated=datetime.now().isoformat(timespec='seconds'))
        listing=change.listing.model_dump() if change.listing else old.get('listing')
        if listing:
            if listing['status']=='已上架' and change.state!='通过':
                raise HTTPException(422,'已上架的视频需核实审核通过。请在上架与审核中同时核对两项状态。')
            if listing['status'] in ('已上架','已下架') and not listing['videoId']:
                raise HTTPException(422,'请填写光合视频 ID，以便核对上架记录。')
            if listing['videoId']:
                for other in OUT.glob('成片-*.platform.json'):
                    if other!=movie.with_suffix('.platform.json'):
                        entry=flowtrace.read(other)
                        saved=entry.get('listing') if isinstance(entry,dict) else None
                        if isinstance(saved,dict) and saved.get('videoId')==listing['videoId']:
                            raise HTTPException(409,'这个光合视频 ID 已关联其他成片，请核对。')
            data['listing']=listing
        if not flowtrace.save(movie.with_suffix('.platform.json'),data):
            raise HTTPException(500,'审核结果未保存，请检查磁盘空间')
    return data


def history_info(p):
    sources=history_sources(p.name)
    data=flowtrace.read(p.with_suffix('.workflow.json')) or {}
    return dict(file=p.name,size=p.stat().st_size,sources=sources,quality=quality.assess(data,sources),platform=review_info(p),
                originals=originals.describe(data,sources),originalsRecorded='originals' in data,
                title=((data.get('planning') or {}).get('goal','')[:66]+
                       (' · '+data['inspection']['variant'] if data.get('inspection',{}).get('variant') else '')))

@app.get('/history/{key}/originals/{slot}')
def original_media(key:str,slot:int):
    movie=next(OUT.glob(f'成片-*-{key}.mp4'),None) if flowtrace.valid(key) else None
    if movie and movie.is_file() and slot>=0:
        data=flowtrace.read(movie.with_suffix('.workflow.json')) or {}
        try:
            row=data['originals'][slot]
            if row.get('from')=='示例' and row.get('name') in DEMO:
                path=ROOT/'demo'/row['name']
            elif row.get('from')=='示例' and re.fullmatch(r'scene[0-8]\.mp4',row.get('name','')):
                path=ROOT/'story/clips'/row['name']
            else:
                path=originals.copy_path(OUT,row)
            if row['slot']==slot and path.is_file() and path.stat().st_size==row['bytes']:
                return FileResponse(path)
        except (KeyError,IndexError,TypeError,ValueError,OSError):
            pass
    raise HTTPException(404,'没有找到这份原件，可能未留存或已移动。')


@app.get('/history')
def history():
    return [history_info(p) for p in sorted(OUT.glob('成片-*.mp4'),reverse=True)
            if re.fullmatch(r'成片-\d{8}-\d{6}-[a-f0-9]{32}\.mp4',p.name)]

@app.get('/output/{name}')
def result(name:str):
    if not re.fullmatch(r'成片-\d{8}-\d{6}-[a-f0-9]{32}\.mp4',name) or not (OUT/name).is_file():
        raise HTTPException(404,'该成片已移动或删除')
    receipt = assist_receipt(Path(name).stem.rsplit('-', 1)[1])
    if receipt:
        verify_receipt(receipt)
    return FileResponse(OUT/name)

app.include_router(material_match.router)
app.include_router(guanghe_review.routes(lambda: OUT))
app.include_router(guanghe_stage.routes(lambda: OUT))
shot_library.state.origin=URL
app.mount('/shots',shot_library)
film_library.state.origin=URL
app.mount('/films',film_library)
app.mount('/web',StaticFiles(directory=ROOT/'web'),name='web')

if __name__ == '__main__':
    import urllib.request
    if '--serve' not in sys.argv:
        try:
            with urllib.request.urlopen(URL+'/setup',timeout=1) as resp:
                if json.load(resp).get('art') == artwork.MODEL:
                    webbrowser.open(URL)
                    sys.exit()
        except (OSError,ValueError):
            pass
        threading.Timer(1.2,webbrowser.open,args=(URL,)).start()
    astra_review.wake(library.BASE)
    uvicorn.run(app,host='127.0.0.1',port=PORT,access_log=False,proxy_headers=False)
