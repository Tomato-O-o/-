"""Only started by the installed service that owns the desktop mutex."""

import logging
import shutil
import threading
import time

import autoindex
import stock_queue as q
from p1 import base as b


class Worker:
    def __init__(self, busy):
        self.busy = busy
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.changed = threading.Event()
        self.changed.set()
        self.shop = None
        self.initialized = False
        self.note = "准备盘点"
        self.thread = threading.Thread(
            target=self.loop, name="local-stock", daemon=True
        )

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join(timeout=10)

    def notify(self):
        self.changed.set()
        self.wake.set()

    def hold(self):
        with autoindex.LOCK:
            indexing = bool(autoindex.ACTIVE)
        if self.stop.is_set() or indexing or self.busy():
            return "等待前台剪辑或素材入库结束"
        if shutil.disk_usage(b.HOME).free < 2 * 1024**3:
            return "剩余磁盘空间不足 2 GB"
        return ""

    def paused(self):
        with b.connect(q.DB) as db:
            return not db.execute(
                "select enabled from setting where shop=?", (self.shop,)
            ).fetchone()[0]

    def loop(self):
        scan_at = 0
        delay = 1
        while not self.stop.is_set():
            self.wake.wait(delay)
            self.wake.clear()
            if self.stop.is_set():
                break
            delay = 6
            try:
                if not self.initialized:
                    self.shop = b.read(b.HOME / "S0/对账.json")["shop"]
                    q.init(self.shop)
                    q.recover(self.shop)
                    self.initialized = True
                self.note = self.hold()
                if self.note:
                    continue
                if self.changed.is_set() or time.monotonic() >= scan_at:
                    self.changed.clear()
                    self.note = "核对素材与主题"
                    scan_at = 0
                    found = q.planner.candidates(self.hold)
                    if self.hold() or self.changed.is_set():
                        continue
                    q.refresh(self.shop, found)
                    scan_at = time.monotonic() + 900
                if self.paused():
                    self.note = "已暂停新增试片"
                    continue
                q.scope(self.shop)
                job = q.claim(self.shop)
                if not job:
                    self.note = "等待新素材或次日额度"
                    delay = 30
                    continue
                self.note = "正在制作" + job["term"]
                q.run(job, lambda: self.hold() or self.paused())
                self.note = "等待下一条任务"
                delay = 2
            except InterruptedError:
                self.note = "前台优先，稍后继续"
            except Exception:
                logging.getLogger(__name__).exception("本机预生产暂不可用")
                self.note = "盘点或队列异常，请检查素材和授权"
                delay = 60
