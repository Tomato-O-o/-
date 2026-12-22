"""Compare one confirmed edit and isolated product-category previews, on this PC only."""
import argparse
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import os
import time
import re

import batch_capacity as batch
import capacity_screen
import daily_batch


def plans(scan, tasks=None):
    if tasks is None:
        tasks = list(daily_batch.production_groups(scan['records']))
    by_id = {r['id']:r for r in scan['records'] if r['code']}
    for code, _, ids, _ in tasks:
        rows = [by_id[key] for key in ids]
        yield rows[0]['category'], code, rows, [code]
    tentative = defaultdict(list)
    for row in scan['records']:
        name = row['category']
        if not name or name in ('其他','待确认') or row['held'] or row['code']:
            continue
        if row['state']=='待复核' and row['options'] and row['原尺寸试算']['seconds'] >= 1:
            tentative[name].append(row)
    for name,rows in tentative.items():
        if len(rows) < 2:
            continue
        ids = set.intersection(*(set(r['options']) for r in rows))
        candidates = sorted(i for i in ids if name in scan['products'][i]['name'])
        if candidates:
            yield name, '', rows[:12], candidates


def selected_groups(scan, tasks, preview_limit):
    if type(preview_limit) is not int or preview_limit < 0:
        raise ValueError('试剪预览组数需为非负整数')
    for group in plans(scan, tasks):
        if not group[1]:
            if not preview_limit:
                continue
            preview_limit -= 1
        yield group


def run(out, root, preview_limit=3):
    import subject_audit
    start = time.monotonic()
    scan = capacity_screen.screen(out)
    subject_audit.audit(scan,out)
    results = []
    tasks = list(daily_batch.production_groups(scan['records']))
    sizes = {tuple(ids):size for _,size,ids,_ in tasks}
    gaps = list(daily_batch.shortfalls(scan['records'], tasks))
    (out/'同款选材缺口.txt').write_text('\n'.join(gaps), 'utf-8-sig')
    with daily_batch.isolated(out, root):
        for index,(subject,code,rows,options) in enumerate(selected_groups(scan,tasks,preview_limit),1):
            batch.engine.SIZES['3:4'] = sizes[tuple(r['id'] for r in rows)] if code else (720,960)
            label = re.sub(r'[^\w-]', '_', subject)[:48]
            folder = out / (f'{index:03}-{label}' + ('-同款' if code else '-仅试剪'))
            folder.mkdir(exist_ok=False)
            batch.app.OUT = folder
            info = dict(subject=subject,code=code,candidates=options,folder=folder.name,localOnly=True)
            try:
                items = [batch.library.entry(r['id']) for r in rows]
                with batch.review.database() as db:
                    if batch.match.shops(db) != [scan['shop']]:
                        raise ValueError('本机店铺变化，停止本组')
                job = batch.trial(code,items,folder,'3:4',15,2,1,observe=True,preview=not code)
                info['trial'] = job
                for check in job.get('checks',[]):
                    if not code and not check['blockers']:
                        raise ValueError('试剪状态异常，不计入初检通过')
                    info['eligible'] = bool(code and daily_batch.qualifies(check,code,job['ids']))
            except (ValueError, OSError, batch.stage.HTTPException) as exc:
                info.update(eligible=False,error=str(getattr(exc,'detail',exc)))
                print('本组未完成',info['error'],flush=True)
            results.append(info)
            batch.save(folder/'结果.json',info)
    report = dict(shop=scan['shop'],elapsed=round(time.monotonic()-start,2),groups=results,
                  localPassed=sum(bool(r.get('eligible')) for r in results),submitted=0,approvalRate=None)
    batch.save(out/'批剪结果.json',report)
    text = ['本机剪辑实测，未发布、未上传。待确认商品仅作预览。',
            f'本次待核商品最多预览 {preview_limit} 组，已确认同款按日批条件独立选材。', *gaps]
    for r in results:
        job = r.get('trial',{})
        text.append(r['folder']+'　'+r.get('error',job.get('message','未导出')))
        text.extend('　'+name for name in job.get('batch',{}).get('files',[]))
    text.append(f"通过本机检查 {report['localPassed']} 条，用时 {report['elapsed']} 秒。")
    (out/'批剪结果.txt').write_text('\n'.join(text),'utf-8-sig')
    import motion_report
    motion_report.review_page(out,report)
    print('\n'.join(text))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--preview-limit', type=int, default=3, help='待核商品最多预览几组，0 表示只剪已确认商品')
    args = parser.parse_args()
    if args.preview_limit < 0:
        parser.error('预览组数不能小于零')
    root = Path(__file__).resolve().parent/'00_剪序工作区/04_交付与验收'
    now = datetime.now()
    out = root/f'{now:%Y-%m-%d}/多帧试剪-{now:%H%M%S-%f}'
    root.mkdir(exist_ok=True,parents=True)
    with daily_batch.batch_lock(root):
        out.mkdir(parents=True)
        print(out,flush=True)
        run(out, root, args.preview_limit)
    if args.open:
        os.startfile(str(out/'打开批剪复核.html'))
