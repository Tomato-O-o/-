"""Local, shop-scoped material suggestions and recorded same-item decisions."""
import json
import sqlite3
from contextlib import closing
import product_labels
import sku_images
import sku_match
from collections import Counter
import re
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictBool

import guanghe_review as review
import library

router = APIRouter(prefix='/materials')
BOUND = ('自动绑定', '人工绑定')
MARKER = re.compile(r'(?:^|[\s_，,；;-])(?:淘宝商品ID|商品ID|itemID)[-_:：= ]*([1-9][0-9]{7,18})(?=$|[\s_，,；;-])', re.I)
GROUP = re.compile(r'(?:^|[\s,，;；])同款[:：]([^\s,，;；]+)')
GENERIC = {'其他', '待确认', '冲调', '蔬菜', '饮料', '水果', '肉食', '酱料', '茶饮', '糕点', '零食', '果干', '食品'}
EXTRA_RISK = {
    '香肠': '肠衣|调料|腌料', '面条': '调料|拌面酱|面条机|面条碗',
    '黑豆': '五黑粉|豆浆|黑豆粉', '肉干': '果肉干|桂圆|龙眼', '卤蛋': '料包|卤料',
    '豆腐': '豆腐乳|豆腐干|豆腐皮|豆腐粉|鱼豆腐', '苦瓜': '茶|片|干|粉',
    '黄油': '黄油饼干|黄油酥', '鸡蛋': '鸡蛋糕|鸡蛋面|饼干|鸡蛋卷',
    '瓜子': '瓜子仁|瓜子酥', '花生': '花生酥|花生糖|花生碎|调料',
}


class PickerSync(review.Input):
    product: review.Item | None = None
    reuse: StrictBool = False


class Decision(review.Input):
    token: str = Field(pattern=r'^[0-9a-f]{64}$')
    action: Literal['人工绑定', '暂缓', '解除']
    itemId: str = Field(default='', pattern=r'^(?:[1-9][0-9]{7,18})?$')
    reviewer: str = Field(min_length=1, max_length=40)
    note: str = Field(min_length=1, max_length=240)
    checked: bool


def shops(db):
    return [r[0] for r in db.execute('SELECT DISTINCT shop FROM shop_search ORDER BY shop')]


def scope(db, shop):
    names = shops(db)
    if shop not in names:
        raise HTTPException(409, '请先在光合批量复核中查询本店商品')
    data = review.catalog(db, shop)
    return dict(data, shop=shop, single=len(names) == 1, matcher=sku_match.Matcher(
        shop, data['items'], review.now()[:10], len(names)==1))


def facts(item):
    group = library.product_group(item)
    stem = Path(item['name']).stem
    tags = item.get('tags', '')
    raw = stem + ' ' + tags
    marked = MARKER.findall(raw)
    ids = review.registered_ids({'groups': [group]}) | set(marked)
    hints = library.product_tags(item) if item.get('video') else [item.get('category') or '']
    labels = list(dict.fromkeys(x for x in hints
                                if x not in GENERIC and re.fullmatch(r'[\u4e00-\u9fff]{2,20}', x)))
    prefix = re.sub(r'[-_][1-9][0-9]{7,18}$', '', group)
    if prefix and re.fullmatch(r'[\u4e00-\u9fff]{2,20}', prefix) and prefix not in GENERIC:
        labels = list(dict.fromkeys([prefix, *labels]))
    ambiguous = (len(GROUP.findall(tags)) > 1 or len(ids) > 1 or
                 len(re.findall('商品ID|itemID', raw, re.I)) != len(marked) or
                 bool(ids and set(re.findall(r'(?<!\d)\d{8,}(?!\d)', raw)) - ids))
    stamp = review.digest([item['id'], item['name'], item['revision'], tags, labels, item.get('category'),
                           item.get('productOverride'), item.get('archived'), item.get('modified')])
    return dict(labels=labels, group=group, ids=sorted(ids), conflict=ambiguous, stamp=stamp)


def available(item):
    try:
        path = (library._linked_path(item) if item.get('linked') else
                library.directory(item['id']) / ('media' + item['extension']))
        return path.is_file() and path.stat().st_size == item['bytes']
    except (OSError, ValueError):
        return False


def suggestions(info, data):
    found = {}
    terms = info['labels'] or ['']
    for term in terms:
        for choice in review.candidates(dict(goal=term, groups=info['ids']), None, data['shop'], data['items']):
            if choice['exact']:
                choice['reason'] = '登记商品 ID 命中'
            if term in EXTRA_RISK and re.search(EXTRA_RISK[term], choice['name']):
                choice['risk'] = '可能是配料、工具或其他加工品'
            found.setdefault(choice['id'], choice)
    return sorted(found.values(), key=lambda x: (not x['exact'], bool(x['risk'])))


def last_decision(db, shop, key):
    row = db.execute('SELECT data FROM material_audit WHERE shop=? AND asset=? ORDER BY seq DESC LIMIT 1',
                     (shop, key)).fetchone()
    return json.loads(row[0]) if row else None


def binding_version(item):
    # Only immutable source identity and operator edits belong to a human confirmation.
    return review.digest([item.get(k) for k in ('id','name','revision','tags','productOverride','archived','modified')])


def manual_bindings(key=None):
    """Look up only the latest confirmed human choices for an unambiguous shop."""
    path=review.stage.DB
    if path.parent!=library.BASE or not path.is_file():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        tables={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'shop_search','material_audit'} <= tables:
            return {}
        names=shops(db)
        if len(names)!=1:
            return {}
        sql=("SELECT asset,data FROM material_audit a WHERE shop=? AND seq="
             "(SELECT MAX(seq) FROM material_audit b WHERE b.asset=a.asset AND b.shop=a.shop) "
             "AND json_extract(data,'$.action')='人工绑定' "
             "AND coalesce(json_extract(data,'$.actorType'),'')!='AI'")
        args=[names[0]]
        if key:
            sql+=' AND asset=?'
            args.append(key)
        found={asset:json.loads(raw) for asset,raw in db.execute(sql,args)}
        if not found:
            return {}
        products=review.catalog(db,names[0])['items']
        return {asset:log for asset,log in found.items()
                if products.get(log['itemId'],{}).get('name')==log['name']}


def label_for_binding(item,last):
    item=item.get('_beforeBinding',item)
    if (not last or last.get('action')!='人工绑定' or last.get('actorType')=='AI'
            or not last.get('checked') or item.get('archived')):
        return item
    info=facts(item)
    same_asset=(last['assetVersion']==binding_version(item) if 'assetVersion' in last
                else last.get('stamp')==info['stamp'])
    if not same_asset or info['conflict'] or (info['ids'] and info['ids']!=[last['itemId']]):
        return item
    if sku_match.variant_problem(item,sku_match.profile(last['name'])):
        return item
    row=dict(item,_beforeBinding=item)
    if 'subtitleProduct' in row:
        row['subtitleProduct']=dict(row['subtitleProduct'])
    return product_labels.bind(row,last['name'])


def evaluate(item, data, last):
    active=(last and last.get('action')=='人工绑定' and last.get('shop')==data['shop']
            and data['items'].get(last['itemId'],{}).get('name')==last.get('name'))
    item=label_for_binding(item,last if active else None)
    info = facts(item)
    if '_beforeBinding' in item:
        info['stamp']=last['stamp']
    ready = available(item)
    choices = suggestions(info, data)
    exact = next((x for x in choices if x['exact']), None)
    state, reason, bound = '待补查', '缓存中没有品名候选', ''
    if not ready:
        state, reason = '原件异常', '原件缺失或已变动，请重新扫描'
    elif info['conflict']:
        state, reason = '编号冲突', '商品编号或同款登记不唯一，请先修正'
    elif last and last['action'] == '人工绑定':
        product = data['items'].get(last['itemId'])
        if product and product['name'] == last['name'] and info['stamp'] == last['stamp']:
            state, reason, bound = '人工绑定', last['note'], product['id']
        else:
            state, reason = '需重审', '上次确认后素材或本店商品已变化'
    elif last:
        state, reason = ('暂缓' if last['action'] == '暂缓' else '已解除'), last['note']
    elif info['ids'] and not exact:
        state, reason = '编号未命中', '登记 ID 未在本店结果中查到，请核对店铺和编号'
    elif exact:
        labels = info['labels']
        if item.get('indexState') != 'ready':
            state, reason = '待复核', '原片尚未完成识别，完成后重新匹配'
        elif not data['single']:
            state, reason = '待复核', '存在多个店铺，请核对店铺归属'
        elif exact['updated'][:10] != review.now()[:10]:
            state, reason = '待复核', '请重新查询本店商品后再核对'
        elif (not labels or exact['risk'] or any(label not in exact['name'] for label in labels)
              or item.get('categorySource') in ('抽帧存疑', '文件名线索', '证据不足', '仅单模型推测')
              or not item.get('category') or item['category'] not in labels):
            state, reason = '待复核', '编号命中，品名证据不足或疑似其他规格'
        else:
            state, reason, bound = '自动绑定', '登记 ID 与本店商品及品名一致', exact['id']
    elif choices:
        if any(not x['risk'] for x in choices):
            state, reason = '待复核', '品名相符，需确认实物、包装和规格'
        else:
            state, reason = '仅相关', '仅有疑似相关品或配料'
    elif not info['labels']:
        state, reason = '缺品名', '缺少可检索的具体商品名'
    row = dict(id=item['id'], name=item['name'], video=item['video'], category=item.get('category') or '待确认',
                usage=library.usage(item), state=state, reason=reason, bound=bound,
                choices=[{k: x[k] for k in ('id', 'reason', 'risk')} for x in choices],
                last=last, **info, **{k:item.get(k) for k in product_labels.FIELDS})
    if item['video'] and 'matcher' in data:
        picker_code = data.get('selected','')
        best, selected = data['matcher'].classify(item,row,picker_code or bound)
        if bound and (problem := sku_match.variant_problem(item,data['matcher'].targets[bound])):
            row.update(state='需重审',reason=problem,bound='')
        elif bound and sku_match.needs_detail(data['matcher'].targets[bound][1]):
            checked = selected if not picker_code or picker_code==bound else data['matcher'].classify(item,row,bound)[1]
            if checked['tier'] not in (sku_match.HIGH, sku_match.AUTO):
                row.update(state='需重审',reason=checked['reason'],bound='')
        elif state=='自动绑定' and bound and item.get('canonical_product'):
            registered = selected if not picker_code or picker_code==bound else data['matcher'].classify(item,row,bound)[1]
            if registered and registered['tier']==sku_match.BLOCK:
                row.update(state='待复核',reason=registered['reason'],bound='')
        row['productMatch'] = best
        if best['tier']==sku_match.AUTO:
            row.update(state='自动绑定',reason=best['reason'],bound=best['itemId'])
        if picker_code and selected:
            # The batch endpoint recomputes this same selection before accepting any token.
            if selected['tier'] in (sku_match.HIGH, sku_match.AUTO):
                decision = subject_gate(item, picker_code, data['matcher'])
                if decision.role not in ('primary', 'formal_only'):
                    tier = sku_match.WAIT if decision.role == 'identity' else sku_match.BLOCK
                    selected = dict(selected, tier=tier, reason=decision.reason, strong=False)
                elif decision.role == 'formal_only':
                    selected = dict(selected, formalOnly=True, reason=decision.reason, strong=False)
            row['selectedMatch'] = selected
    row['token'] = review.digest([data['shop'], data['version'], info, last, row['state'],
                                  row['bound'], ready, row.get('productMatch'), row['usage'],
                                  item.get('canonical_product'), item.get('product_form')])
    return row


def persist(db, shop, row):
    raw = json.dumps({k:v for k,v in row.items() if k!='selectedMatch'}, ensure_ascii=False)
    db.execute('INSERT INTO material_match VALUES(?,?,?,?) ON CONFLICT(shop,asset) DO UPDATE SET '
               'data=excluded.data,updated=excluded.updated WHERE material_match.data<>excluded.data',
               (shop, row['id'], raw, review.now()))


def subject_gate(item, code, matcher):
    import related_preview as preview

    raw = item.get('_beforeBinding', item)
    base = matcher.targets[code]
    image = matcher.photos.get(code)
    query = preview.product_query.parse(matcher.products[code]['name'])
    target, scores = preview.scored_target(raw, query, image, matcher.indexed)
    decision = preview.visual_decision(raw, target, scores, image is not None)
    if decision.role not in ('primary', 'formal_only'):
        return decision
    if target != base or sku_match.short_subject(sku_match.known(raw), base):
        return preview.scene_mix.SubjectDecision('identity', '缺少正式同款依据')
    return decision


def delivery_groups(items, code, shop='', name=''):
    """Read-only, per-edit eligibility. Never use a preview score as an approval."""
    linked, held = edit_links(items)
    candidates = []
    for item in items:
        key = item['id']
        group = library.product_group(item) or linked.get(key, '')
        raw = item.get('_beforeBinding', item)
        if (item.get('archived') or raw.get('archived')
                or re.search('不补镜|禁用|禁止使用|不可用', raw.get('tags', ''))
                or key in held or linked.get(key, code) != code
                or not item.get('video') or item.get('previewOnly') or item.get('indexState') != 'ready'
                or (group and group != code and not group.endswith('-' + code))):
            continue
        row = facts(item)
        if row['conflict'] or (row['ids'] and row['ids'] != [code]):
            continue
        candidates.append((item, group, row))
    if not candidates:
        return {}
    from p1 import base
    import related_preview
    result = {}
    with review.database() as db:
        names = shops(db)
        if len(names) != 1 or (shop and names[0] != shop):
            return {}
        shop = names[0]
        product = base.products(db, shop).get(code)
        if not product or product.get('conflictingTitles') or (name and name != product['name']):
            return {}
        matcher = scope(db, shop)['matcher']
        current = matcher.products.get(code)
        if (not current or current['name'] != product['name']
                or current.get('imageUrl') != product.get('imageUrl')):
            return {}
        for item, group, row in candidates:
            key = item['id']
            # Without an existing group only a new AUTO match can qualify.
            # Matcher requires a current two-view reference score for AUTO.
            if not group and code not in matcher.photos:
                continue
            if (related_preview.blocked(db, shop, key, code)
                    or (not group and last_decision(db, shop, key))
                    or subject_gate(item, code, matcher).role not in ('primary', 'formal_only')
                    or sku_match.variant_problem(item, sku_match.profile(product['name']))):
                continue
            raw = item.get('_beforeBinding', item)
            usage = library.usage(item)
            if not usage or (raw is not item and not library.licensed(raw)):
                continue
            row.update(state='待复核', usage=usage, bound=code if group else '')
            best, checked = matcher.classify(item, row, code)
            if not checked or checked['tier'] not in (sku_match.HIGH, sku_match.AUTO):
                continue
            if group or (best['itemId'] == code and best['tier'] == sku_match.AUTO):
                result[key] = group or code
    return result


def edit_links(items):
    """Read only live, single-shop confirmations. Never confer a licence or change tags."""
    if review.stage.DB.parent != library.BASE or not review.stage.DB.is_file():
        return {}, set()
    indexed = {item.get('id'): item for item in items if item.get('id')}
    linked, held = {}, set()
    if not indexed:
        return linked, held
    with review.database() as db:
        names = shops(db)
        if len(names) != 1:
            return linked, held
        shop = names[0]
        data = scope(db, shop)
        for key, raw in db.execute(
                "SELECT asset,data FROM material_match WHERE shop=? AND "
                "(json_extract(data,'$.bound')<>'' OR json_extract(data,'$.last') IS NOT NULL)",
                (shop,)):
            item = indexed.get(key)
            if not item:
                continue
            saved = json.loads(raw)
            code = saved['bound']
            last = last_decision(db, shop, key)
            if (not code or last != saved['last'] or item.get('archived') or not library.licensed(item)
                    or not item.get('video') or item.get('indexState') != 'ready'
                    or item.get('previewOnly') or re.search('不补镜|禁用|禁止使用|不可用', item.get('tags', ''))):
                held.add(key)
                continue
            live = evaluate(item, data, last)
            if (live['bound'] != code or live['stamp'] != saved['stamp']
                    or (live['ids'] and live['ids'] != [code])):
                held.add(key)
                continue
            linked[key] = code
    return linked, held


def sync_items(db, data, items):
    rows = []
    for item in items:
        if item['archived']:
            db.execute('DELETE FROM material_match WHERE shop=? AND asset=?', (data['shop'], item['id']))
            continue
        row = evaluate(item, data, last_decision(db, data['shop'], item['id']))
        persist(db, data['shop'], row)
        rows.append(row)
    return rows


def on_intake(item, *, reuse=False):
    """Called after the local file is committed. Never change a licence or a same-item tag."""
    if review.stage.DB.parent != library.BASE:
        return '素材库与店铺目录不一致'
    try:
        # The index worker reports only an ID. Read the completed entry before extracting views.
        source = item if 'samples' in item else library.entry(item['id'],True)
        if source.get('video') and not source.get('archived') and source.get('samples',0)>=4:
            sku_images.frames(source,sku_images.views(),build=True)
        if reuse and source.get('video'):
            return '按选品实时匹配'
        with review.database(True) as db:
            names = shops(db)
            if len(names) != 1:
                return '待选择店铺' if names else '待查询本店'
            data = scope(db, names[0])
            current = library.entry(item['id'], True)
            rows = sync_items(db, data, [current])
            return rows[0]['state'] if rows else '已移出'
    except (HTTPException, OSError, ValueError, KeyError, TypeError):
        return '匹配异常，请重新匹配'


def after_scan():
    if review.stage.DB.parent != library.BASE or not review.stage.DB.exists():
        return '本机暂无店铺记录'
    try:
        with review.database() as db:
            names = shops(db)
            if len(names) != 1:
                return '请在素材商品复核中选择店铺'
            bound = db.execute(
                "SELECT count(*) FROM material_match WHERE shop=? AND json_extract(data,'$.bound')<>''",
                (names[0],)).fetchone()[0]
        return f"索引更新完成，历史已绑定 {bound}，新素材按选品实时匹配"
    except (HTTPException, OSError, ValueError, KeyError, TypeError):
        return '本机商品匹配异常，请在素材商品复核中重新匹配'


@router.get('')
def page():
    return FileResponse(library.ROOT/'web/materials.html')


@router.get('/status')
def status(request: Request):
    with review.database() as db:
        can_import = any(getattr(r, 'path', '') == '/library' and 'POST' in r.methods for r in request.app.routes)
        return dict(materialMatch=True, shops=shops(db), canImport=can_import, sourceSearch=True)


def prepare_picker(shop, product):
    # Never perform CDN I/O under the SQLite write transaction or library lock.
    with library.LOCK:
        with review.database() as db:
            if shops(db)!=[shop]:
                raise HTTPException(409,'请先核对当前店铺。')
            data = review.catalog(db,shop)
            saved = data['items'].get(product.id)
        if saved and saved['name'] != product.name:
            raise HTTPException(409,'商品标题已变化，请核对本店商品。')
        photo = product.imageUrl or (saved or {}).get('imageUrl')
        current = product.model_copy(update={'imageUrl':photo})
        if not saved or photo!=saved.get('imageUrl') or saved['updated'][:10]!=review.now()[:10]:
            review.save_search(review.Search(shop=shop,term=product.id,items=[current],version=data['version']))
    if photo:
        sku_images.prepare(shop,current.model_dump())


def counts(rows, field):
    tally = Counter(r[field]['tier'] for r in rows if r['video'] and field in r)
    return {tier:tally[tier] for tier in sku_match.TIERS}


def process_info(item, *, missing_name=False):
    info = {key: item.get(key) for key in ('indexState', 'importQuality', 'actions', 'addedAt')}
    info['uploaded'] = not item.get('linked')
    samples = (info['importQuality'] or {}).get('count')
    if not info['uploaded'] or not item.get('video') or not library.licensed(item):
        return info
    if isinstance(samples, int) and samples > 0 and isinstance(item.get('times'), list):
        info['times'] = item['times'][:samples]
    if missing_name and info['indexState'] == 'ready':
        info['hasText'] = bool(recorded_text(item['id']))
    return info


@router.post('/sync')
def sync(change: PickerSync):
    product = getattr(change,'product',None)
    if getattr(change,'reuse',False) and not product:
        raise HTTPException(422,'请先选择商品。')
    if product:
        prepare_picker(change.shop, product)
        if getattr(change,'reuse',False):
            import related_preview
            try:
                return related_preview.picker(change.shop,product)
            except (ValueError,OSError,KeyError) as exc:
                raise HTTPException(409,'商品或素材信息变化，请重新选品') from exc
    with library.LOCK:
        items = library.catalog(include_stills=True)
        with review.database(True) as db:
            data = scope(db, change.shop)
            if product:
                saved = data['items'].get(product.id)
                if (not data['single'] or not saved or saved['name'] != product.name or
                        (product.imageUrl and saved.get('imageUrl')!=product.imageUrl)):
                    raise HTTPException(409, '店内商品已变化，请更新本店商品。')
                data['selected'] = product.id
            rows = sync_items(db, data, items)
            active = {row['id'] for row in rows}
            stale = [key for key, in db.execute('SELECT asset FROM material_match WHERE shop=?', (change.shop,))
                     if key not in active]
            db.executemany('DELETE FROM material_match WHERE shop=? AND asset=?',
                           [(change.shop, key) for key in stale])
    media = {item['id']: item for item in items}
    for row in rows:
        item = media[row['id']]
        row['process'] = process_info(item, missing_name=not product and row['state'] == '缺品名')
        match = row.get('selectedMatch')
        if match:
            row['sourceFit'] = None
            if match.get('formalOnly'):
                row['sourceFit'] = {'rank': 0, 'trial': False, 'manual': False,
                                    'formalOnly': True, 'reason': match['reason']}
                continue
            if match['tier']==sku_match.HIGH and not row['bound']:
                score = match['visualScore']
                row['sourceFit'] = dict(rank=int(match['strong'])*2+(score if score is not None else -1),
                                        trial=False,reason=match['reason'])
    query = summary = ''
    stats = counts(rows,'selectedMatch')
    if product:
        query = data['matcher'].targets[product.id][1] or product.name[:16]
        summary = ('已比对主图' if product.id in data['matcher'].photos else '缺主图，仅人工核对')
        summary += f" · 排除冲突 {stats['冲突排除']} 条"
    gap = sku_match.supplement(query) if product else ''
    if gap and any((r.get('last') or {}).get('itemId') == product.id
                   and r['state']=='需重审' and not r['bound'] for r in rows):
        gap += '。旧来源证据不符，已暂停使用'
    return dict(shop=change.shop, rows=rows, products=data['items'], version=data['version'], time=review.now(),
                indexedSearch=True, sourceTerm=query, sourceSummary=summary, sourceGap=gap,
                matchStats=counts(rows,'productMatch'),
                selectedStats=stats, photoCount=len(data['matcher'].photos), batchBinding=True)


class RecognitionProgress(review.Input):
    version: int = Field(ge=0)
    waiting: list[Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]] = Field(min_length=1, max_length=750)


@router.post('/recognition')
def recognition(change: RecognitionProgress):
    """Re-evaluate only finished imports from this shop's review list. Never write decisions."""
    import autoindex
    waiting = set(change.waiting)
    if len(waiting) != len(change.waiting):
        raise HTTPException(422, '素材编号重复')
    with library.LOCK, review.database() as db:
        version = db.execute('SELECT MAX(version) FROM shop_search WHERE shop=?', (change.shop,)).fetchone()[0]
        if version != change.version:
            raise HTTPException(409, '本店商品已变化，请重新匹配')
        placeholders = ','.join('?' for _ in waiting)
        known = {key for key, in db.execute(
            f'SELECT asset FROM material_match WHERE shop=? AND asset IN ({placeholders})',
            (change.shop, *waiting))}
        if known != waiting:
            raise HTTPException(409, '素材列表已变化，请重新匹配')
        with autoindex.LOCK:
            active = {folder.name: state for folder, state in autoindex.ACTIVE.items()
                      if folder.parent == library.BASE and folder.name in waiting}
        rows = []
        data = None
        for key in waiting - active.keys():
            if autoindex.status(library.directory(key))['indexState'] not in ('ready', 'failed'):
                continue
            try:
                item = library.entry(key)
            except (ValueError, OSError):
                raise HTTPException(409, '素材已变化，请重新匹配')
            if item.get('linked') or not item.get('video'):
                continue
            if data is None:
                data = scope(db, change.shop)
            row = evaluate(item, data, last_decision(db, change.shop, key))
            rows.append(dict(row, process=process_info(item, missing_name=row['state'] == '缺品名')))
        return dict(shop=change.shop, version=version, rows=rows,
                    running=[key for key, state in active.items() if state == 'processing'])


class ClipRequest(review.Input):
    token: str = Field(pattern=r'^[a-f0-9]{64}$')


def recorded_text(key):
    """Keep time cues separate from product identity. Do not start OCR or transcription here."""
    import clip_evidence
    import flowtrace
    import math
    info = clip_evidence.cached(key) or {}
    result = []

    def add(kind, at, value):
        if (type(at) not in (int, float) or not math.isfinite(at) or at < 0
                or not isinstance(value, str) or not re.search(r'[a-zA-Z0-9一-鿿]', value)):
            return
        result.append(dict(kind=kind, time=at, text=value.strip()[:600]))

    for span in info.get('speech', []):
        if isinstance(span, dict) and 'music' not in str(span.get('event', '')).lower():
            add('口播转写', span.get('start'), span.get('text'))
    for frame in info.get('screens', []):
        if not isinstance(frame, dict) or not isinstance(frame.get('lines'), list):
            continue
        words = [line['text'] for line in frame['lines']
                 if isinstance(line, dict) and isinstance(line.get('text'), str)]
        add('画面文字', frame.get('time'), ' · '.join(dict.fromkeys(words)))
    return flowtrace.clean(sorted(result, key=lambda cue: cue['time']))


@router.post('/{key}/segments')
def review_segments(key: str, change: ClipRequest):
    """Expose only saved time ranges and labels for the selected, authorized review row."""
    import scene_tags
    if not re.fullmatch('[a-f0-9]{64}', key):
        raise HTTPException(422, '无效素材编号')
    with library.LOCK, review.database() as db:
        data = scope(db, change.shop)
        try:
            item = library.entry(key)
        except (ValueError, OSError):
            raise HTTPException(409, '素材已移出，请重新匹配')
        if not library.licensed(item):
            raise HTTPException(403, '未取得使用授权，无法查看镜头')
        if not item.get('video') or item.get('indexState') != 'ready' or not available(item):
            raise HTTPException(409, '原片不可用或识别未完成，请重新匹配')
        row = evaluate(item, data, last_decision(db, change.shop, key))
        if row['token'] != change.token:
            raise HTTPException(409, '商品、素材或复核信息变化，请重新匹配')
        clips = scene_tags.segments(item)
        fields = ('start', 'end', 'objects', 'actions', 'manual', 'checked', 'uncertain')
        return dict(segments=[{k: clip[k] for k in fields if k in clip} for clip in clips],
                    cues=recorded_text(key))


class BatchRow(BaseModel):
    model_config = review.Input.model_config
    id: str = Field(pattern=r'^[a-f0-9]{64}$')
    token: str = Field(pattern=r'^[a-f0-9]{64}$')


class BatchBind(review.Input):
    itemId: str = Field(pattern=r'^[1-9][0-9]{7,18}$')
    checked: StrictBool
    rows: list[BatchRow] = Field(min_length=1,max_length=6)


@router.post('/bind-batch')
def bind_batch(change: BatchBind):
    if not change.checked or len({r.id for r in change.rows})!=len(change.rows):
        raise HTTPException(422,'请核对同款，勿重复勾选')
    with library.LOCK, review.database(True) as db:
        data = scope(db, change.shop)
        if not data['single'] or change.itemId not in data['items']:
            raise HTTPException(409,'店铺或商品已变化')
        data['selected'] = change.itemId
        saved = []
        for entry in change.rows:
            decision = Decision(shop=change.shop,itemId=change.itemId,action='人工绑定',checked=True,
                                token=entry.token,reviewer='本机选品操作员',note='选品页批量核对同款')
            saved.append(record_decision(db,entry.id,decision,data,candidate_only=True))
        return dict(count=len(saved),skipped=sum(bool(r.get('skipped')) for r in saved),rows=saved)


@router.post('/{key}/decision')
def decide(key: str, change: Decision):
    with library.LOCK, review.database(True) as db:
        return record_decision(db, key, change, scope(db, change.shop))


def record_decision(db, key, change, data, *, evidence=None, candidate_only=False):
    """Caller holds the library lock and a write transaction. Evidence is local-only."""
    if change.shop != data['shop']:
        raise HTTPException(409, '店铺已变化')
    try:
        item = library.entry(key)
    except (OSError, ValueError):
        raise HTTPException(409, '素材已移出或不存在')
    last = last_decision(db, change.shop, key)
    row = evaluate(item, data, last)
    # A same-product replay may carry the token from before the successful commit.
    # Revalidate the live binding before ignoring that token. Other stale writes still fail.
    if (candidate_only and row['bound']==change.itemId and row['state'] in BOUND
            and row.get('selectedMatch',{}).get('tier') in (sku_match.HIGH,sku_match.AUTO)):
        return dict(row,skipped=True)
    if row['token'] != change.token:
        raise HTTPException(409, '素材、店铺商品或复核记录已变化，请重新匹配')
    if candidate_only and (row.get('selectedMatch',{}).get('tier')!=sku_match.HIGH
            or not row['usage'] or row['group'] or not item['video'] or item.get('indexState')!='ready'
            or item.get('previewOnly') or item.get('archived') or re.search('不补镜|禁用|禁止使用|不可用',item.get('tags',''))):
        raise HTTPException(409,'候选已变化或与商品冲突，整批未绑定，请重新核对')
    product = data['items'].get(change.itemId)
    if change.action == '人工绑定':
        if product and sku_match.needs_detail(sku_match.profile(product['name'])[1]):
            checked = data['matcher'].classify(item,row,change.itemId)[1]
            if checked['tier'] not in (sku_match.HIGH,sku_match.AUTO):
                raise HTTPException(409,checked['reason'])
        if (not change.checked or not product or row['bound'] or row['conflict'] or
                row['state'] == '原件异常' or (row['ids'] and change.itemId not in row['ids']) or
                product['updated'][:10] != review.now()[:10]):
            raise HTTPException(409, '请先解除原绑定，核对登记编号、今日店铺商品和实物规格')
    elif change.itemId or (change.action == '解除') != bool(row['bound']) or row['state'] == '暂缓':
        raise HTTPException(409, '当前状态不能执行此操作')
    log = dict(change.model_dump(exclude={'token'}), stamp=row['stamp'], name=product['name'] if product else '',
               previous=row['bound'], seq=(last or {}).get('seq', 0)+1, updated=review.now())
    if change.action=='人工绑定' and not evidence:
        log['assetVersion']=binding_version(item)
    if evidence:
        # The stored action is the original protocol's explicit binding / hold command.
        # Keep AI attribution separate from operator identity and from platform approvals.
        choices = [c['id'] for c in row['choices'] if not c['risk']]
        if (last or row['state'] != '待复核' or choices != [evidence['candidate']] or
                evidence['verdict'] not in ('同款', '待补证', '候选不符') or
                (evidence['verdict'] == '同款') != (change.action == '人工绑定') or
                change.action not in ('人工绑定', '暂缓') or
                (change.itemId and change.itemId != choices[0])):
            raise HTTPException(409, '复核对象或候选已变更')
        log['evidence'] = evidence
        log['actorType'] = 'AI'
    db.execute('INSERT INTO material_audit VALUES(?,?,?,?)',
               (change.shop, key, log['seq'], json.dumps(log, ensure_ascii=False)))
    updated = evaluate(item, data, log)
    persist(db, change.shop, updated)
    return updated
