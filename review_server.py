"""Standalone local review window, also usable while the editor is busy on 18730."""
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import app as editor
import guanghe_review
import guanghe_stage

editor.PORT = 18731
editor.URL = 'http://127.0.0.1:18731'
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
app.middleware('http')(editor.local_only)
app.include_router(editor.material_match.router)
app.get('/library/{key}/{kind}')(editor.library_file)
app.include_router(guanghe_review.routes(lambda: editor.OUT))
app.include_router(guanghe_stage.routes(lambda: editor.OUT))
app.mount('/web', StaticFiles(directory=editor.ROOT/'web'), name='web')
