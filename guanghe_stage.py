"""Local-only Taobao product associations and Guanghe handoff. No upload or publish client."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

import engine
import guanghe_check
import library
import quality

ROOT = engine.ROOT
DB = ROOT / 'library' / 'guanghe-drafts.sqlite'
FINAL = ROOT / '00_剪序工作区/04_交付与验收/2026-12-19/10_素材准入与自动补选/本轮样片'
MOVIE = re.compile(r'成片-([0-9]{8})-([0-9]{6})-([a-f0-9]{32})\.mp4')
ITEM = re.compile(r'[1-9][0-9]{0,18}')
DOMAINS = {'item.taobao.com', 'detail.tmall.com', 'detail.m.tmall.com', 'h5.m.taobao.com'}
CST = timezone(timedelta(hours=8))


def product_ref(value):
    value = value.strip()
    domain = 'item.taobao.com'
    if not ITEM.fullmatch(value):
        try:
            parsed = urlsplit(value)
            ids = parse_qs(parsed.query, keep_blank_values=True).get('id', [])
        except ValueError:
            raise HTTPException(422, '商品链接格式错误')
        if (parsed.scheme not in ('https', 'http') or parsed.netloc.lower() not in DOMAINS
                or parsed.path not in ('/item.htm', '/awp/core/detail.htm') or len(ids) != 1):
            raise HTTPException(422, '请使用淘宝或天猫商品详情页的完整链接，或直接粘贴数字商品 ID')
        value = ids[0]
        if parsed.hostname.endswith('tmall.com'):
            domain = 'detail.tmall.com'
    if not ITEM.fullmatch(value) or int(value) > 2**63 - 1:
        raise HTTPException(422, '商品 ID 应为正整数，请勿填写 SKU 编号或短链接')
    return {'itemId': value, 'url': f'https://{domain}/item.htm?id={value}'}


class Product(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    reference: str = Field(min_length=1, max_length=4096)


class Draft(Product):
    shop: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=100)
    spec: str = Field(default='', max_length=150)
    title: str = Field(max_length=30)
    description: str = Field(max_length=1000)
    channel: Literal['待确认', '逛逛', '猜你喜欢']
    declaration: Literal['待确认', '内容无需标注', '含AI生成内容', '含虚构演绎内容', '内容为转载',
                         '个人观点，仅供参考', '内容含营销信息']
    cover: Literal['前段', '中间', '后段']
    checked: bool
    rights: bool
    revision: int = Field(ge=0, le=2**31-1)
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')


def movies(out):
    # Both routes must use the same physical directory for the MP4 and its sidecars.
    # Resolve the managed output junction first, so its entries win over archive copies.
    primary = guanghe_check.trusted_folder(out)
    if primary is None:
        return {}
    folders = [primary, *guanghe_check.related_folders(primary)]
    archive = guanghe_check.trusted_folder(FINAL)
    if archive is not None:
        folders.extend(physical for folder in archive.glob('*-v31')
                       if (physical := guanghe_check.trusted_folder(folder)) is not None)
    result = {}
    for folder in dict.fromkeys(folders):
        for path in folder.glob('成片-*.mp4'):
            match = MOVIE.fullmatch(path.name)
            if match and path.is_file() and not path.is_symlink():
                result.setdefault(match[3], path)
    return result


def metadata(path, suffix, fallback):
    source = path.with_suffix(suffix)
    if not source.exists():
        return fallback
    if source.is_symlink():
        raise HTTPException(409, '记录路径不正确')
    try:
        return json.loads(source.read_text('utf-8-sig'))
    except (OSError, ValueError):
        raise HTTPException(409, '成片记录损坏，请先核对原件')


def history():
    if not DB.exists():
        return {}
    try:
        with closing(sqlite3.connect(DB, timeout=3)) as db:
            return {key: json.loads(data) for key, data in db.execute(
                'SELECT movie, data FROM drafts ORDER BY rowid DESC')}
    except (ValueError, sqlite3.Error):
        raise HTTPException(503, '本地草稿暂时无法读取，请刷新核对')


def store(key, data, *, same_shop=False):
    try:
        with closing(sqlite3.connect(DB, timeout=4)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS drafts(movie TEXT PRIMARY KEY, data TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS versions(movie TEXT, revision INTEGER, data TEXT, '
                       'PRIMARY KEY(movie, revision))')
            row = db.execute('SELECT data FROM drafts WHERE movie=?', (key,)).fetchone()
            old = json.loads(row[0]) if row else {}
            if same_shop and old and old['shop'] != data['shop']:
                raise HTTPException(409, '已有其他店铺的草稿，请切换店铺')
            if data['revision'] != old.get('revision', 0):
                raise HTTPException(409, '已有更新，请刷新后核对草稿，未覆盖之前的修改')
            if data.get('verifiedGroup'):
                for value, in db.execute('SELECT data FROM drafts WHERE movie<>?', (key,)):
                    prior = json.loads(value)
                    if (prior.get('verifiedGroup') == data['verifiedGroup']
                            and prior['shop'] == data['shop'] and prior['itemId'] != data['itemId']):
                        raise HTTPException(409, '同一店铺下该同款组已关联不同商品，请核实原草稿或取消核对勾选')
            data = dict(data, revision=data['revision'] + 1,
                        updated=datetime.now(CST).isoformat(timespec='seconds'))
            packed = json.dumps(data, ensure_ascii=False)
            db.execute('INSERT INTO versions VALUES(?,?,?)', (key, data['revision'], packed))
            db.execute('INSERT INTO drafts VALUES(?,?) ON CONFLICT(movie) DO UPDATE SET data=excluded.data',
                       (key, packed))
            return data
    except (ValueError, sqlite3.Error):
        raise HTTPException(503, '本机草稿存储异常，请刷新核对保存结果')


def snapshot(path):
    try:
        return inspect_movie(path)
    except (KeyError, TypeError, AttributeError, ValueError, OSError, IndexError):
        raise HTTPException(409, '文件或来源记录异常，请先核实成片')


def inspect_movie(path):
    workflow = metadata(path, '.workflow.json', {})
    sources = metadata(path, '.sources.json', [])
    platform = metadata(path, '.platform.json', {'state': '未送审'})
    if not isinstance(workflow, dict) or not isinstance(sources, list) or not isinstance(platform, dict):
        raise HTTPException(409, '本地记录不完整，请复核')
    audit = quality.assess(workflow, sources)
    problems = list(audit['blockers'])
    if audit['status'] != '本机初检通过' or not audit.get('inspection') or not sources:
        problems.append('需要完整的本机初检通过记录')
    if platform.get('state') != '未送审' or platform.get('firstDecision') or (platform.get('listing') or {}).get('videoId'):
        problems.append('已有送审记录或结果不明，请先核对光合作品')
    groups = set()
    material_ids = set()
    evidence = []
    checked = {}
    imported = bool(sources) and library.imports_authorized()
    for src in sources:
        key = src.get('libraryId') or src.get('assetId')
        if src.get('libraryId') and src.get('assetId') and src['libraryId'] != src['assetId']:
            problems.append('原片标识冲突，请核对素材来源')
        group = src.get('sku', '')
        if src.get('conflict') or src.get('previewOnly') or not src.get('licensed'):
            problems.append('存在授权不明、冲突或仅供预览的来源')
        if key:
            try:
                current = library.entry(key)
                imported = imported and current.get('video') is True and library.licensed(current)
                live = library.editing_group(current)
                proof = src.get('editEvidence')
                if proof:
                    import material_match
                    identity = (key, group, proof.get('shop'), proof.get('name'))
                    if not group or proof.get('item') != group or not all(identity):
                        problems.append('缺少本次剪辑的商品核对记录')
                    else:
                        if identity not in checked:
                            checked[identity] = material_match.delivery_groups(
                                [current], group, proof['shop'], proof['name']).get(key)
                        if checked[identity] != group or (live and live != group):
                            problems.append('本次剪辑的商品资格已变化，请重新选品')
                        else:
                            live = group
                if not library.licensed(current) or not library.source(key).is_file():
                    problems.append('素材已限制使用或原件不可读')
                if group and live != group:
                    problems.append('同款登记已变化，请重新生成并核对')
                group = live or group
            except (OSError, ValueError):
                imported = False
                problems.append('来源已移动、未入库或已停用')
        else:
            imported = False
            problems.append('缺少原片标识')
        if not src.get('commonAction'):
            if key:
                material_ids.add(key)
            if group:
                groups.add(group)
            else:
                problems.append('有主商品镜头未登记同款')
        evidence.append((key, group))
    if len(groups) != 1:
        problems.append('请先确认所有主商品镜头属于同一款')
    lines = [row.get('text', '').strip() for row in workflow.get('export', []) if row.get('text')]
    goal = (workflow.get('planning') or {}).get('goal', '').strip()
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256')
    digest.update(json.dumps([workflow, sources, platform, evidence, problems], sort_keys=True).encode())
    eligible = bool(audit.get('inspection') and sources and material_ids and not problems
                    and audit['status'] == '本机初检通过')
    return dict(file=path.name, goal=goal, formEligible=eligible, importAuthorized=imported, status=audit['status'], blockers=list(dict.fromkeys(problems)),
                warnings=audit['warnings'], groups=sorted(groups), materialIds=sorted(material_ids),
                lines=lines, fingerprint=digest.hexdigest(),
                originals=list(dict.fromkeys(s.get('name', '来源未知') for s in sources)),
                aiHint=bool(workflow.get('voiced') or workflow.get('animated') or
                            any(s.get('from') == '生成' for s in sources)))


def precheck(info, draft):
    issues = info['blockers'][:]
    if not draft:
        return issues + ['还未关联淘宝商品']
    import sku_match
    if draft.get('name') and not issues:
        problem = sku_match.upload_problem([library.entry(key) for key in info.get('materialIds', [])],
                                           draft['name'])
        if problem:
            issues.append(problem)
    if info['fingerprint'] != draft['fingerprint']:
        issues.append('成片或来源信息已变化，需重新核对')
    if not draft['checked']:
        issues.append('请在光合确认当前店铺可挂该商品，并核对同款及规格')
    if not draft['rights'] and not info.get('importAuthorized'):
        issues.append('请核实视频、人物、配乐及使用权')
    if not draft['title'] or draft['channel'] == '待确认' or draft['declaration'] == '待确认':
        issues.append('请补全标题、频道和创作者声明')
    for line in (draft['title'], draft['description']):
        risk = guanghe_check.copy_risk(line)
        if risk:
            issues.append(risk)
    return list(dict.fromkeys(issues))


def cover_image(path, position):
    cap = engine.cv2.VideoCapture(str(path))
    try:
        count = int(cap.get(engine.cv2.CAP_PROP_FRAME_COUNT))
        cap.set(engine.cv2.CAP_PROP_POS_FRAMES, int(count * {'前段': .15, '中间': .5, '后段': .8}[position]))
        ok, frame = cap.read()
        if ok:
            ok, encoded = engine.cv2.imencode('.jpg', frame)
            if ok:
                return encoded.tobytes()
    finally:
        cap.release()
    raise HTTPException(422, '封面读取失败，请检查视频')



def fill_offer(info, draft):
    if info.get('status') != '本机初检通过' or info.get('blockers') != []:
        return None
    if not info.get('formEligible') or not info.get('importAuthorized') or len(info['groups']) != 1:
        return None
    import guanghe_review as review
    import material_match
    import sku_match
    item_id = info['groups'][0].split('-')[-1]
    if not ITEM.fullmatch(item_id):
        return None
    with review.database() as db:
        shops = material_match.shops(db)
        if len(shops) != 1:
            return None
        shop = shops[0]
        item = review.catalog(db, shop)['items'].get(item_id)
    if not item:
        return None
    name = item['name']
    _, subject, form = sku_match.profile(name)
    if not subject or re.split('[，,]', info['goal'])[0] != subject:
        return None
    items = [library.entry(key) for key in info['materialIds']]
    if any(sku_match.variant_problem(row, sku_match.profile(name)) for row in items):
        return None
    if sku_match.upload_problem(items, name):
        return None
    topic = re.sub(r'[^\w]', '', subject)[:20]
    if not topic:
        return None
    if draft:
        if (draft['fingerprint'] != info['fingerprint'] or draft['itemId'] != item_id or
                draft['shop'] != shop or draft['name'] != name or not draft['checked'] or
                not draft['rights'] or draft.get('verifiedGroup') != info['groups'][0]):
            return None
        title, body = draft['title'], draft['description']
        if not title or not body or '#' not in body:
            return None
    else:
        lines = list(dict.fromkeys(' '.join(line.split()) for line in info['lines'] if line.strip()))
        title = (lines[0] if lines and subject in lines[0] else subject + '实拍')[:30]
        extra = '。'.join(line.rstrip('。') for line in lines if line != title)
        body = extra[:850] or f'{subject}长什么样？镜头拉近，一起看看实物的颜色和细节。'
        body += f' #{topic} #实物展示'
    if any(guanghe_check.copy_risk(text) for text in (title, body)):
        return None
    return dict(itemId=item_id, shop=shop, name=name, title=title, description=body,
                preview=bool(info['blockers']), revision=draft['revision'] if draft else 0)


class FillRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    itemId: str = Field(pattern=r'^[1-9]\d{0,18}$')
    name: str = Field(min_length=1, max_length=100)
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    preview: bool
    revision: int = Field(ge=0)


def routes(output):
    router = APIRouter(prefix='/guanghe')

    def find(key):
        p = movies(output()).get(key)
        if p is None:
            raise HTTPException(404, '找不到该成片，可能已移动')
        return p

    @router.get('')
    def page():
        return FileResponse(Path(__file__).resolve().parent / 'web/guanghe.html', headers={'Cache-Control': 'no-store'})

    @router.get('/list')
    def listing():
        drafts = history()
        rows = []
        for key, path in movies(output()).items():
            try:
                w = metadata(path, '.workflow.json', {})
                goal = (w.get('planning') or {}).get('goal', '').strip()
            except (AttributeError, HTTPException):
                goal = '记录异常'
            draft = drafts.get(key)
            rows.append(dict(key=key, goal=goal or '未命名成片', stamp=path.name[3:18],
                             version=path.parent.name, draft=draft))
        return sorted(rows, key=lambda x: x['stamp'], reverse=True)

    @router.post('/product')
    def parse(product: Product):
        return product_ref(product.reference)

    @router.get('/{key}')
    def detail(key: str):
        data = snapshot(find(key))
        draft = history().get(key)
        return dict(data, draft=draft, issues=precheck(data, draft), fillOffer=fill_offer(data, draft))

    @router.post('/{key}/fill-draft')
    def prepare_form(key: str, change: FillRequest):
        data = snapshot(find(key))
        draft = history().get(key)
        offer = fill_offer(data, draft)
        if (not offer or change.fingerprint != data['fingerprint'] or
                any(offer[k] != getattr(change, k) for k in ('itemId', 'name', 'preview', 'revision'))):
            raise HTTPException(409, '选品、同款、成片或草稿已变化，请重新选品')
        if not draft:
            payload = dict(shop=offer['shop'], name=offer['name'], spec='', title=offer['title'],
                           description=offer['description'], cover='中间', channel='逛逛', declaration='待确认',
                           fingerprint=data['fingerprint'], revision=0, checked=True, rights=True,
                           verifiedGroup=data['groups'][0], **product_ref(change.itemId))
            draft = store(key, payload, same_shop=True)
        return dict(draft=draft)

    @router.get('/{key}/video')
    def video(key: str):
        return FileResponse(find(key), media_type='video/mp4')

    @router.get('/{key}/cover')
    def cover(key: str, position: Literal['前段', '中间', '后段']):
        return Response(cover_image(find(key), position), media_type='image/jpeg',
                        headers={'Cache-Control': 'no-store'})

    @router.post('/{key}/draft')
    def save(key: str, change: Draft, review_shop: str = ''):
        if review_shop and change.shop != review_shop:
            raise HTTPException(409, '店铺与复核队列不符')
        info = snapshot(find(key))
        if info['fingerprint'] != change.fingerprint:
            raise HTTPException(409, '成片或来源信息已变化，请刷新复核')
        ref = product_ref(change.reference)
        verified = info['groups'][0] if change.checked and len(info['groups']) == 1 and not info['blockers'] else ''
        payload = dict(change.model_dump(exclude={'reference'}), verifiedGroup=verified, **ref)
        if info.get('importAuthorized'):
            payload['rights'] = True
        issues = precheck(info, payload)
        return dict(draft=store(key, payload, same_shop=bool(review_shop)), issues=issues)

    return router
