"""Read shop confirmations and run an isolated local production trial. No platform operations."""
from collections import defaultdict, Counter
from datetime import datetime
from pathlib import Path
import json
import tempfile
import time
import uuid

import app
import admission
import autocut
import engine
import flowtrace
import guanghe_review as review
import guanghe_stage as stage
import library
import material_match as match
from planner import Request


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf8')


def trial(code, items, out, ratio, duration, mixes, count, *, observe=False, preview=False):
    key = uuid.uuid4().hex
    start = time.monotonic()
    ids = [x['id'] for x in items]
    topic = Counter(x['category'] for x in items).most_common(1)[0][0]
    goal = f'{topic}，{duration}秒，{ratio}'
    info = dict(goal=goal, code=code, requested=count, mixes=mixes, ids=ids, target=engine.SIZES[ratio])
    if preview and (code or not observe):
        raise ValueError('仅允许未绑定素材做隔离的实物识别试剪')
    info['previewOnly'] = preview
    print(goal, code, len(items), '条素材', flush=True)
    try:
        if observe:
            import observed_edit
            if (not topic or topic in ('待确认','其他') or len(set(ids)) < 2
                    or any(x['category'] != topic for x in items)):
                raise ValueError('请核实主商品并提供同款的两份独立原片')
            mixes = max(2, mixes)
        brief = Request(prompt=goal, names=[x['name'] for x in items], placement='feed',
                        seconds=duration, ratio=ratio, visual=True, strict_sources=True,
                        local_cut=True, mix_count=mixes, fit='cover', fill_from_library=False,
                        preview_only=preview, voice=False, music=True, subtitles=True)
        files = [library.source(k) for k in ids]
        with tempfile.TemporaryDirectory(dir=out) as tmp, flowtrace.planning(
                key, brief, {'slots':json.dumps(ids)}, '本机'):
            if observe:
                pool = app.draft_from_media(brief, files, Path(tmp), inventory_only=True)
                if preview and not flowtrace.snapshot(key).get('previewOnly'):
                    raise ValueError('缺少试剪记录，停止本组')
                try:
                    observed_edit.measure(pool, files, topic, engine.SIZES[ratio])
                    result = observed_edit.plan(brief, topic, pool, files, autocut.history(out), count)
                finally:
                    info['candidates'] = len(pool)
                    info['screen'] = dict(Counter(r.get('motionReject', '多帧支持') for r in pool))
                    info['planningSeconds'] = round(time.monotonic()-start, 2)
                    save(out / f'识别-{key}.json', dict(ids=ids, subject=topic, inventory=pool))
                info['actualGoalSeconds'] = result['edit'].seconds
            else:
                result = app.draft_from_media(brief, files, Path(tmp))
            flowtrace.finish(result)
            trace = flowtrace.snapshot(key)
            edit = result['edit']
            edit.auto_check = True
            edit.batch_size = count
            info['planned'] = len(trace.get('mixes') or [edit])
            info['shots'] = [s.text for s in edit.shots]
        assets = [{'name':x['name'], 'type':'视频', 'libraryId':x['id'], 'from':'素材库'} for x in items]
        refreshed = [library.entry(k) for k in ids]
        live, held = match.edit_links(refreshed)
        if (any(admission.available(x) or x['id'] in held for x in refreshed)
                or (preview and (live or any(library.editing_group(x) for x in refreshed)))
                or (not preview and (not code or any(live.get(k) != code or library.editing_group(x) != code
                                                      for k, x in zip(ids, refreshed))))):
            raise ValueError('同款关联变化，停止本组')
        print(info['planned'], '版', info['shots'], flush=True)
        app.run(key, edit, files, Path(tempfile.mkdtemp(dir=out)), workflow={'planning':trace}, assets=assets)
        result = app.jobs.pop(key)
        info.update(state=result['state'], message=result['message'], batch=result.get('timing', {}).get('batch', {}))
        if result['state'] == 'failed':
            info['timeline'] = result.get('timeline', [])
        info['checks'] = [stage.snapshot(out / name) for name in info['batch'].get('files', [])]
        if observe:
            info['suggestions'] = {c['file']:dict(
                title=stage.metadata(out/c['file'],'.workflow.json',{})['planning']['variant'],
                description='，'.join(c['lines']))
                for c in info['checks'] if not preview and not c['blockers'] and c['groups']==[code]}
    except ValueError as exc:
        info.update(state='failed', message=str(exc))
    info['elapsed'] = round(time.monotonic() - start, 2)
    save(out / f'任务-{key}.json', info)
    print(info['message'], info['elapsed'], info.get('batch',{}).get('attempts'), flush=True)
    return info


def main():
    now = datetime.now()
    out = Path('00_剪序工作区/04_交付与验收') / f'{now:%Y-%m-%d}/批剪实测-{now:%H%M%S-%f}'
    out.mkdir(parents=True)
    print(out, flush=True)
    start = time.monotonic()
    items = [x for x in library.catalog() if x.get('video') and not x.get('archived')]
    links, held = match.edit_links(items)
    with review.database() as db:
        shops = match.shops(db)
        if len(shops) != 1:
            raise ValueError('需要可唯一识别的本店商品库')
        shop = shops[0]
        products = match.scope(db, shop)['items']
    groups = defaultdict(list)
    for item in items:
        code = links.get(item['id'])
        if code in products and not admission.available(item):
            groups[code].append(item)
    old = app.OUT
    history = autocut.history
    old_history = history(old)
    credential = app.director.credential
    app.director.credential = lambda: None
    app.OUT = out
    autocut.history = lambda folder: old_history + autocut.folder_history(folder)
    results = []
    try:
        for code, group in groups.items():
            for j in range(0, len(group), 24):
                subset = group[j:j+24]
                if len(subset) < 2:
                    continue
                primary = trial(code, subset, out, '3:4', 15, 5, 5)
                results.append(primary)
                if not primary.get('batch', {}).get('accepted'):
                    results.append(trial(code, subset, out, '3:4', 15, 1, 3))
    finally:
        app.OUT = old
        autocut.history = history
        app.director.credential = credential
    save(out/'实测.json', dict(started=now.isoformat(), elapsed=round(time.monotonic()-start,2),
        shop=shop, products=len(products), videos=len(items), confirmed=len(links), held=len(held),
        groups={k:products[k]['name'] for k in groups}, history=len(old_history), results=results))


if __name__ == '__main__':
    main()
