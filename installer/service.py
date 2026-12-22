"""Installed local service. Exit gracefully after the owning desktop closes."""
import ctypes
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path

# pythonw has no console. Logging libraries still expect streams with isatty().
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf8')

import uvicorn


def serve(owner):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    parent = kernel.OpenProcess(0x100000, False, owner)
    if not parent:
        raise RuntimeError('剪序桌面已关闭')
    preview = '--film-preview' in sys.argv
    mutex = r'Local\JianxuFilmPreview' if preview else r'Local\JianxuStudioService'
    gate = kernel.CreateMutexW(None, False, mutex)
    if not gate or ctypes.get_last_error() == 183:
        raise RuntimeError('剪序服务仍在运行')
    # Both handles are held for the process lifetime, including worker shutdown.
    import app
    app.app.state.stock_enabled = not preview and app.PORT == 18730
    version = (Path(__file__).parent / 'release.txt').read_text(encoding='utf-8')

    @app.app.get('/desktop-state')
    def state():
        with app.autoindex.LOCK:
            indexing = len(app.autoindex.ACTIVE)
        busy = (app.analysis_lock.locked() or app.audio_lock.locked()
                or any(job.get('state') in ('uploading', 'running') for job in list(app.jobs.values())))
        return dict(owner=owner, version=version, busy=busy, indexing=indexing)

    server = uvicorn.Server(uvicorn.Config(app.app, host='127.0.0.1', port=app.PORT,
                                            access_log=False, proxy_headers=False))

    def shutdown():
        kernel.WaitForSingleObject(parent, 0xffffffff)
        worker = getattr(app.app.state, 'indexer', None)
        if worker is not None:
            worker.resume_pending = True
        server.should_exit = True

    threading.Thread(target=shutdown, daemon=True).start()
    server.run()


if __name__ == '__main__':
    serve(int(sys.argv[1]))
