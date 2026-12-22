"""Standalone Electron material review with the same library and local store as the editor."""
from contextlib import asynccontextmanager
import asyncio
import logging
import re

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import app as editor

editor.PORT = 18732
editor.URL = 'http://127.0.0.1:18732'


def import_stamps():
    # The editor may still be open on an earlier build. Watch local intake records only.
    result = {}
    for path in editor.library.BASE.glob('*/info.json'):
        key = path.parent.name
        if re.fullmatch('[a-f0-9]{64}', key):
            index = path.parent / editor.autoindex.VERSION
            result[key] = (path.stat().st_mtime_ns, index.stat().st_mtime_ns if index.exists() else 0)
    return result


async def follow_imports(previous):
    while True:
        await asyncio.sleep(15)
        try:
            current = await asyncio.to_thread(import_stamps)
            for key, stamp in list(current.items()):
                if previous.get(key) != stamp:
                    state = await asyncio.to_thread(editor.material_match.on_intake, {'id': key})
                    if state.startswith('匹配异常'):
                        logging.warning('入库记录需要重新匹配 %s', key[:8])
                        current.pop(key)
            previous = current
        except OSError:
            logging.warning('素材目录变化，下一轮重新检查')


@asynccontextmanager
async def lifespan(application):
    worker = editor.autoindex.Worker(on_indexed=editor.material_match.on_intake)
    editor.app.state.indexer = worker
    watcher = asyncio.create_task(follow_imports(import_stamps()))
    try:
        yield
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        worker.close()
        del editor.app.state.indexer


app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=lifespan)
app.middleware('http')(editor.local_only)
app.include_router(editor.material_match.router)
app.get('/library/uploads')(editor.upload_status)
app.get('/library/{key}/{kind}')(editor.library_file)
app.post('/library')(editor.add_to_library)
app.mount('/web', StaticFiles(directory=editor.ROOT/'web'), name='web')
