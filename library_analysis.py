"""Local subtitle/voice batch control for the library. No external inference."""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
import clip_evidence as ev
import library
from engine import ROOT

_LOCK=threading.Lock()
_CHILD=None


def directory():
    # Reconnect to the existing offline import before creating a new local job.
    prior=ROOT/'字幕识别-1218'
    home=library.BASE/'analysis'
    if library.BASE==ROOT/'library' and not home.exists() and (prior/'全库进度.json').is_file():
        return prior
    return home


def running(folder):
    if _CHILD is not None and _CHILD.poll() is None:
        return True
    path=folder/'全库任务.lock'
    if not path.exists():
        return False
    import msvcrt
    with path.open('r+b') as f:
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            return True
        msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
        return False


def status():
    folder=directory()
    path=folder/'全库进度.json'
    record=json.loads(path.read_text('utf8')) if path.is_file() else {}
    active=running(folder)
    paused=(folder/'暂停.txt').exists()
    state=record.get('state','')
    errors=len(record.get('failures',{}))
    if not active:
        phase='已中断' if state in ('正在分析','等待内存','重试','已暂停','已中断','正在启动') else '空闲'
    elif paused:
        phase='已暂停' if state=='已暂停' else '正在暂停'
    elif state in ('等待内存','重试','正在分析'):
        phase=state
    else:
        phase='正在启动'
    current=''
    if active and phase in ('正在分析','重试','正在暂停'):
        current=record.get('current','')
    return dict(active=active,paused=paused,phase=phase,failed=errors,current=current,
                seconds=record.get('average') if active else None)


def updates(after,*,folder_out=None):
    """Send only completed changes. Never replace unsaved edits or return raw paths."""
    snapshot=time.time_ns()//1_000_000
    changes=[]
    import smart_pick
    used=None
    folder=library.BASE/ev.VERSION
    if folder.exists():
        with os.scandir(folder) as entries:
            for file in entries:
                if not re.fullmatch(r'[a-f0-9]{64}\.json',file.name) or not file.is_file(follow_symlinks=False):
                    continue
                try:
                    if file.stat().st_mtime_ns//1_000_000 < after-1500:
                        continue
                    key=file.name[:-5]
                    info=ev.cached(key)
                    if not info:
                        continue
                    item=library.entry(key)
                    if not library.licensed(item) or item.get('indexState')!='ready':
                        continue
                    if used is None:
                        used=smart_pick.published_ranges(folder_out) if folder_out else {}
                    changes.append(dict(id=key,revision=item['revision'],editorial=ev.summary(info),
                                        suitability=smart_pick.library_card(item,info,used.get(key,())),
                                        productTags=library.product_tags(item),
                                        **{k:item.get(k) for k in ('subtitleProduct','category','categorySource','group','visual','productHint',
                                            'canonical_product','canonical_source','product_form','canonical_evidence','sceneProducts')}))
                except (FileNotFoundError,ValueError):
                    continue
    with _LOCK:
        return dict(status(),cursor=snapshot,changes=changes)


def control(action):
    global _CHILD
    with _LOCK:
        folder=directory()
        pause=folder/'暂停.txt'
        if action=='pause':
            if not running(folder):
                raise ValueError('没有运行中的本机分析，请刷新。')
            pause.touch(exist_ok=True)
        elif action=='resume' and running(folder):
            pause.unlink(missing_ok=True)
        elif action in ('start','resume'):
            if not running(folder):
                home=library.BASE/'analysis'
                home.mkdir(exist_ok=True)
                (home/'暂停.txt').unlink(missing_ok=True)
                with (home/'run.log').open('ab') as output:
                    _CHILD=subprocess.Popen([sys.executable,'-B','-X','utf8',ROOT/'library_analysis.py','--run'],
                        cwd=ROOT,stdin=subprocess.DEVNULL,stdout=output,stderr=output,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        else:
            raise ValueError('未知的本机分析操作')
        return status()


def scan():
    import msvcrt
    import ctypes
    from uuid import uuid4
    import logging
    folder=library.BASE/'analysis'
    folder.mkdir(exist_ok=True)
    with (folder/'全库任务.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            return
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(),0x4000)
        failed={}
        elapsed=[]
        def publish(state,current=''):
            data=dict(state=state,current=current,failures=failed,pid=os.getpid(),
                      average=sum(elapsed)/len(elapsed) if elapsed else None)
            tmp=folder/(uuid4().hex+'.tmp')
            try:
                tmp.write_text(json.dumps(data,ensure_ascii=False),'utf8')
                # A status reader on Windows can briefly hold the preceding file open.
                for attempt in range(5):
                    try:
                        tmp.replace(folder/'全库进度.json')
                        break
                    except PermissionError:
                        if attempt==4:
                            raise
                        time.sleep(.1)
            finally:
                tmp.unlink(missing_ok=True)
        publish('正在启动')
        try:
            for row in library.catalog():
                key=row['id']
                if not library.licensed(row) or row.get('indexState')!='ready' or ev.ready(ev.cached(key)):
                    continue
                while (folder/'暂停.txt').exists():
                    publish('已暂停')
                    time.sleep(2)
                started=time.monotonic()
                try:
                    item=library.entry(key,True)
                    if not library.licensed(item) or item.get('indexState')!='ready' or ev.ready(ev.cached(key)):
                        continue
                    publish('正在分析',item['name'])
                    if not item.get('seconds') or not ev.ready(ev.collect(library.source(key),key,item['seconds'])):
                        failed[key]='未完成'
                except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
                    failed[key]=type(exc).__name__
                    logging.exception('本机素材分析未完成 %s',key[:8])
                elapsed.append(time.monotonic()-started)
        except Exception:
            publish('已中断')
            raise
        publish('扫描完成')


if __name__=='__main__' and sys.argv[1:]==['--run']:
    scan()
