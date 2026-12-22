"""Standalone local-only daily batch: scan, skip weak groups, render and recheck."""
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import os
import sys
import time

import batch_capacity as batch
import capacity_screen

MODES = [('3:4', (1080,1440)), ('原尺寸试算', (720,960))]


def targets(records, *, duration=15):
    """Choose a single resolution per product. Do not sum incompatible budgets."""
    grouped = defaultdict(dict)
    for row in records:
        if row['code'] and not row['held']:
            grouped[row['code']][row['id']] = row
    for code, by_id in grouped.items():
        group = list(by_id.values())
        if len({row.get('category') for row in group}) > 1:
            continue
        for tag, size in MODES:
            ranked = sorted([r for r in group if r[tag]['level'] == batch.admission.LEVELS[0]
                             and r[tag]['seconds'] >= 1], key=lambda r: -r[tag]['seconds'])
            if batch.admission.need([r[tag]['seconds'] for r in ranked], duration):
                for j in range(0, len(ranked), 24):
                    subset = ranked[j:j+24]
                    amount = batch.admission.need([r[tag]['seconds'] for r in subset], duration)
                    if amount:
                        yield code, size, [r['id'] for r in subset], min(amount, 5)
                break


def production_groups(records):
    """Use a five-second minimum for admission only. Exact cuts must still pass review."""
    yield from targets(records, duration=5)


def shortfalls(records, tasks):
    admitted = {code for code, *_ in tasks}
    by_code = defaultdict(list)
    for row in records:
        if row['code'] and row['code'] not in admitted:
            by_code[row['code']].append(row)
    for code, rows in by_code.items():
        if len({row['category'] for row in rows if not row['held']}) > 1:
            yield f'{code} · 同一商品有不同品名，请先核实主商品'
        for row in rows:
            details = '，'.join(f"{size[0]}宽 {row[tag]['seconds']} 秒（{row[tag]['reason']}）"
                               for tag, size in MODES)
            yield f"{code} · {row['name']} · {details}"
        yield f'{code} · 需两份不同来源同时满足同款、授权和清晰新片段预算，缺少时请补拍'


def qualifies(check, code, ids):
    keys = set(check['materialIds'])
    return (not check['blockers'] and check['status'] == '本机初检通过' and
            check['groups'] == [code] and 2 <= len(keys) and keys.issubset(ids))


@contextmanager
def isolated(out, root):
    original = batch.app.OUT
    history = batch.autocut.history
    credential = batch.app.director.credential
    default_size = batch.engine.SIZES['3:4']
    past = history(original)
    for other in root.glob('*/本机日批-*'):
        if other != out and other.is_dir() and other.resolve() == other.absolute():
            past.extend(batch.autocut.folder_history(other))
    try:
        batch.app.OUT = out
        batch.app.director.credential = lambda: None
        batch.autocut.history = lambda folder: past + batch.autocut.folder_history(folder)
        yield
    finally:
        batch.engine.SIZES['3:4'] = default_size
        batch.app.director.credential = credential
        batch.app.OUT = original
        batch.autocut.history = history


def run(out, root):
    import subject_audit
    start = time.monotonic()
    scan = capacity_screen.screen(out)
    subject_audit.audit(scan,out)
    tasks = list(production_groups(scan['records']))
    checks = []
    log = list(shortfalls(scan['records'], tasks))
    with isolated(out, root):
        for code, size, ids, count in tasks:
            batch.engine.SIZES['3:4'] = size
            try:
                items = [batch.library.entry(k) for k in ids]
                current, _ = batch.match.edit_links(items)
                with batch.review.database() as db:
                    valid = batch.match.shops(db) == [scan['shop']]
                if not valid or any(current.get(k) != code for k in ids):
                    raise ValueError('店铺或绑定变化，已跳过')
                result = batch.trial(code, items, out, '3:4', 15, count, count, observe=True)
                log.append(f"{code} · {size[0]}×{size[1]} · {result['message']}")
                for info in result.get('checks', []):
                    if qualifies(info, code, ids):
                        checks.append(info['file'])
                    else:
                        log.append('  拦截 ' + '、'.join(info['blockers'][:3] or ['同款或来源待核对']))
            except (ValueError, OSError, batch.stage.HTTPException) as exc:
                log.append(f'{code} · 未完成 · {getattr(exc, "detail", str(exc))}')
    total = sum(bool(r['code']) for r in scan['records'])
    lines = [scan['shop'], '仅本机试剪，未上传或送审。真实审核率未知。',
             f"本店缓存 {len(scan['products'])} 件，视频 {len(scan['records'])} 条，同款确认 {total} 条。",
             f"符合本轮选材条件 {len(tasks)} 组，本机初检通过 {len(checks)} 条，耗时 {time.monotonic()-start:.1f} 秒。",
             '每组优先 1080×1440，清晰时长不足时试算 720×960。每组最多试剪 5 版，多帧选镜按动作长度剪至 5 至 15 秒。',
             '只选同一商品至少两条有授权、已确认、未用清晰采样足够的原片。请核实规格、使用权和声明。',
             *checks, *log]
    if not tasks:
        lines.append('本轮没有足够的新镜头。已用片段保留在历史中，未确认商品不参与生产。')
    (out/'本机日批结果.txt').write_text('\n'.join(lines), encoding='utf-8-sig')
    print('\n'.join(lines))
    return checks


@contextmanager
def batch_lock(root):
    # A lock is released by the OS on exit, including after an interrupted run.
    import msvcrt
    with (root/'.daily-batch.lock').open('a+b') as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit('日批已在运行或无法加锁，请查看当前任务。')
        yield


def main():
    root = Path(__file__).resolve().parent/'00_剪序工作区/04_交付与验收'
    root.mkdir(exist_ok=True, parents=True)
    now = datetime.now()
    out = root/f'{now:%Y-%m-%d}/本机日批-{now:%H%M%S-%f}'
    with batch_lock(root):
        out.mkdir(exist_ok=False, parents=True)
        print(out, flush=True)
        run(out, root)
    if '--open' in sys.argv:
        os.startfile(str(out))


if __name__ == '__main__':
    main()
