"""Local candidate snapshots and manual decisions. No write access to Taobao."""
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import re
import sqlite3
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

import guanghe_stage as stage
from sku_images import CDN


class Input(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', str_strip_whitespace=True)
    shop: str = Field(min_length=1, max_length=80, pattern=r'^[^\x00-\x1f]+$')


class Item(BaseModel):
    model_config = Input.model_config
    id: str = Field(pattern=r'^[1-9][0-9]{0,18}$')
    name: str = Field(min_length=1, max_length=100)
    imageUrl: str | None = Field(default=None, max_length=768, pattern=CDN)


class Search(Input):
    term: str = Field(min_length=2, max_length=40, pattern=r'^[\u4e00-\u9fffA-Za-z0-9]+$')
    items: list[Item] = Field(max_length=60)
    version: int = Field(ge=0, le=2**31-1)


class Decision(Input):
    token: str = Field(pattern=r'^[0-9a-f]{64}$')
    decision: Literal['通过', '退回', '撤回']
    reviewer: str = Field(min_length=1, max_length=40)
    note: str = Field(max_length=300)
    watched: bool


@contextmanager
def database(write=False):
    try:
        with closing(sqlite3.connect(stage.DB, timeout=5)) as db, db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            db.execute('CREATE TABLE IF NOT EXISTS drafts(movie TEXT PRIMARY KEY, data TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS shop_search(shop TEXT, term TEXT, version INTEGER, '
                       'items TEXT, updated TEXT, PRIMARY KEY(shop, term))')
            db.execute('CREATE TABLE IF NOT EXISTS manual_reviews(movie TEXT, shop TEXT, seq INTEGER, '
                       'data TEXT, PRIMARY KEY(movie, shop, seq))')
            db.execute('CREATE TABLE IF NOT EXISTS material_match(shop TEXT, asset TEXT, data TEXT, '
                       'updated TEXT, PRIMARY KEY(shop, asset))')
            db.execute('CREATE TABLE IF NOT EXISTS material_audit(shop TEXT, asset TEXT, seq INTEGER, '
                       'data TEXT, PRIMARY KEY(shop, asset, seq))')
            yield db
    except (sqlite3.Error, ValueError, TypeError, KeyError):
        raise HTTPException(503, '本地复核记录异常，请刷新核对，勿重复提交')


def now():
    return datetime.now(stage.CST).isoformat(timespec='seconds')


def catalog(db, shop):
    rows = db.execute('SELECT term,version,items,updated FROM shop_search WHERE shop=? ORDER BY version',
                      (shop,)).fetchall()
    found = {}
    for term, _, raw, stamp in rows:
        for item in json.loads(raw):
            found[item['id']] = dict(item, updated=stamp)
    for term, _, raw, _ in rows:
        if term.isdigit() and not json.loads(raw):
            found.pop(term, None)
    return dict(items=found, version=rows[-1][1] if rows else 0,
                searches=[dict(term=r[0], count=len(json.loads(r[2])), updated=r[3]) for r in rows])


def save_search(change):
    seen = set()
    for item in change.items:
        stage.product_ref(item.id)
        if item.id in seen or (item.id != change.term if change.term.isdigit() else change.term not in item.name):
            raise HTTPException(422, '商品重复或与查询条件不符')
        seen.add(item.id)
    with database(True) as db:
        version = db.execute('SELECT COALESCE(MAX(version),0) FROM shop_search WHERE shop=?',
                             (change.shop,)).fetchone()[0]
        if version != change.version:
            raise HTTPException(409, '店铺候选已有更新，请刷新核对')
        raw = json.dumps([item.model_dump(exclude_none=True) for item in change.items], ensure_ascii=False)
        db.execute('INSERT INTO shop_search VALUES(?,?,?,?,?) ON CONFLICT(shop,term) DO UPDATE SET '
                   'version=excluded.version,items=excluded.items,updated=excluded.updated',
                   (change.shop, change.term, version+1, raw, now()))
    return {'version': version+1, 'count': len(seen)}


def term_for(goal):
    text = re.split(r'[,，。·；\s:：/]', re.sub(r'^(?:商品名称[：:]|我要给推荐|这个是|推荐这个|家常炒|早餐)', '',
                                         goal.strip()))[0]
    text = re.sub(r'(炒鸡蛋|炒蛋|煲仔饭)$', '', text)
    if not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9]{2,20}', text) or re.search(
            r'视频|未命名|记录异常|剪辑|素材|帮我|文案|推荐|做一|给我|生成|^成片|秒$', text):
        return ''
    return text


def registered_ids(info):
    return {m[1] for group in info['groups']
            if (m := re.search(r'(?:^|[-_])([1-9][0-9]{7,18})$', group))}


RELATED = {
    '核桃': r'丸|糖|酥|糕|饼|馅|油|酱|五黑粉|代餐|糊',
    '芝麻': r'丸|酥糖|糍粑|盐|糕|饼|馅|油|酱|五黑粉|代餐|糊|擂茶|青团',
    '皮蛋': r'皮蛋粉|皮蛋肠|烧椒酱|冰皮蛋糕',
    '蛋糕': r'粉|果酱|饼干|铜锣烧|色素',
    '腊肉': r'腌料|底料|下饭菜|腊肠|香肠',
    '腊肠': r'肠衣|红肠',
    '酱油': r'芥末酱|芥末膏',
    '爆米花': r'薏米|专用玉米|香精',
    '金桔': r'老婆饼|桔饼|橘饼|金桔油',
}


def candidates(info, draft, shop, products):
    term = term_for(info['goal'])
    ids = registered_ids(info)
    saved = draft.get('itemId') if draft and draft['shop'] == shop else ''
    choices = []
    for item in products.values():
        name = item['name']
        match = item['id'] in ids
        if not (match or item['id'] == saved or (term and term in name)):
            continue
        reason = '同款组编号' if match else ('本店草稿' if item['id'] == saved else '品名包含「' + term + '」')
        risk = ''
        if ids and not match:
            risk = '与登记编号不一致'
        elif term and term not in name:
            risk = '品名不同，请核对'
        elif term in RELATED and re.search(RELATED[term], name):
            risk = '可能是其他加工品或配料'
        elif term and term != '椰蓉' and any(term + suffix in name for suffix in ('粉', '油', '酱', '模具', '工具', '机器', '机', '盒', '包装')):
            risk = '可能是配料或工具'
        choices.append(dict(item, reason=reason, risk=risk, exact=match))
    choices.sort(key=lambda x: (not x['exact'], bool(x['risk']), x['id'] != saved,
                                x['name'].find(term) if term else 0, x['id']))
    return choices


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def row_for(db, shop, key, info, products):
    raw = db.execute('SELECT data FROM drafts WHERE movie=?', (key,)).fetchone()
    draft = json.loads(raw[0]) if raw else None
    previous = db.execute('SELECT data FROM manual_reviews WHERE shop=? AND movie=? ORDER BY seq DESC LIMIT 1',
                          (shop, key)).fetchone()
    last = json.loads(previous[0]) if previous else None
    other = bool(draft and draft['shop'] != shop)
    choices = candidates(info, draft, shop, products)
    issues = stage.precheck(info, draft if not other else None)
    ids = registered_ids(info)
    linked = []
    for asset in info.get('materialIds', []):
        record = db.execute('SELECT data FROM material_match WHERE shop=? AND asset=?', (shop, asset)).fetchone()
        if not record:
            continue
        match = json.loads(record[0])
        if not match['bound']:
            if match['last']:
                issues.append('主素材商品已解除、暂缓或需重审')
            continue
        import material_match
        try:
            current = stage.library.entry(asset)
            link = material_match.evaluate(current, material_match.scope(db, shop), match['last'])
            if link['bound'] != match['bound'] or link['stamp'] != match['stamp']:
                issues.append('主素材绑定已变化，请重新匹配')
                continue
        except (OSError, ValueError):
            issues.append('主素材不可用，请重新核对')
            continue
        linked.append((asset, link['bound'], link['token']))
    bound_ids = {row[1] for row in linked}
    if len(bound_ids | ids) > 1 and bound_ids:
        issues.append('主素材绑定了不同商品或与同款登记冲突')
    if bound_ids and draft and not other and draft['itemId'] not in bound_ids:
        issues.append('草稿与主素材绑定商品不符')
    if bound_ids:
        choices = [dict(products[code], exact=True, reason='主素材绑定商品',
                        risk='主素材绑定不完整或有冲突' if len(linked) != len(info['materialIds'])
                        or len(bound_ids | ids) != 1 else '') for code in sorted(bound_ids)] + [
                            choice for choice in choices if choice['id'] not in bound_ids]
    if len(info['groups']) > 1:
        issues.append('存在多个同款组')
    if other:
        issues.append('已有其他店铺草稿，不能覆盖')
    if draft and not other:
        item = products.get(draft['itemId'])
        if not item or item['name'] != draft['name']:
            issues.append('本店结果未核实当前商品 ID 和名称')
        elif item['updated'][:10] != now()[:10]:
            issues.append('请在今天重新查询本店商品')
        if ids and draft['itemId'] not in ids:
            issues.append('商品与同款组登记编号不符')
        if not draft['spec'] or not draft['description']:
            issues.append('请补齐规格和视频描述')
    if not choices:
        issues.append('尚无本店候选')
    basis = digest([key, shop, info['fingerprint'], draft, issues,
                    [(x['id'], x['name']) for x in choices]] + ([linked] if linked else []))
    state = '待复核'
    if last and last['decision'] != '撤回':
        state = last['decision'] if last['basis'] == basis else '需重审'
    seq = last['seq'] if last else 0
    return dict(key=key, term=term_for(info['goal']), ids=sorted(ids), choices=choices, issues=issues,
                state=state, last=last, other=other, revision=draft['revision'] if draft else 0,
                fingerprint=info['fingerprint'], basis=basis, token=digest([basis, seq]))


def routes(output):
    router = APIRouter(prefix='/guanghe/batch')

    @router.get('/status')
    def status():
        with database() as db:
            row = db.execute('SELECT shop FROM shop_search ORDER BY updated DESC, version DESC LIMIT 1').fetchone()
        return {'batchReview': True, 'lastShop': row[0] if row else ''}

    @router.post('/search')
    def save(change: Search, background_tasks: BackgroundTasks):
        import sku_images
        receipt = save_search(change)
        for item in change.items:
            if item.imageUrl:
                background_tasks.add_task(sku_images.prepare,change.shop,item.model_dump())
        return receipt

    @router.get('/queue')
    def queue(shop: str = Query(min_length=1, max_length=80)):
        if not shop.strip() or shop.strip() != shop or re.search(r'[\x00-\x1f]', shop):
            raise HTTPException(422, '请填写店铺名称')
        snapshots = {}
        for key, path in stage.movies(output()).items():
            try:
                snapshots[key] = stage.snapshot(path)
            except HTTPException as error:
                snapshots[key] = str(error.detail)
        with database() as db:
            data = catalog(db, shop)
            items = data.pop('items')
            rows = []
            for key, info in snapshots.items():
                if isinstance(info, str):
                    rows.append(dict(key=key, state='记录异常', issues=[info], choices=[], term='', ids=[]))
                else:
                    rows.append(row_for(db, shop, key, info, items))
        return dict(data, shop=shop, rows=rows, productCount=len(items), products=list(items.values()))

    @router.post('/{key}/decision')
    def decide(key: str, change: Decision):
        path = stage.movies(output()).get(key)
        if not path:
            raise HTTPException(404, '成片不存在')
        with database(True) as db:
            info = stage.snapshot(path)
            products = catalog(db, change.shop)['items']
            row = row_for(db, change.shop, key, info, products)
            if change.token != row['token'] or row['other']:
                raise HTTPException(409, '成片、草稿、候选或复核状态已变化，请刷新后核对')
            if change.decision == '撤回':
                if row['state'] not in ('通过', '退回'):
                    raise HTTPException(409, '当前没有可撤回的复核')
            elif row['state'] in ('通过', '退回'):
                raise HTTPException(409, '已复核，请先撤回或修订草稿')
            if change.decision == '通过' and (row['issues'] or not change.watched):
                raise HTTPException(409, '待核项未解决，不能通过复核')
            if change.decision != '通过' and not change.note:
                raise HTTPException(422, '请填写原因')
            seq = (row['last'] or {}).get('seq', 0) + 1
            log = dict(change.model_dump(exclude={'token'}), seq=seq, updated=now(), basis=row['basis'],
                       fingerprint=info['fingerprint'], revision=row['revision'])
            db.execute('INSERT INTO manual_reviews VALUES(?,?,?,?)',
                       (key, change.shop, seq, json.dumps(log, ensure_ascii=False)))
            return row_for(db, change.shop, key, info, products)

    return router
