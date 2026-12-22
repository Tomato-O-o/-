"""Local shot library, mounted in the editor or launched standalone."""
if __package__:
    from .base import *
    from .search import Query, Edit, correct, search, rights, roster, permitted
else:
    from base import *
    from search import Query, Edit, correct, search, rights, roster, permitted
from contextlib import closing
import secrets, threading, webbrowser
import uvicorn
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse

PORT=18736
HOST='127.0.0.1:'+str(PORT)
ORIGIN='http://'+HOST
SESSION=secrets.token_urlsafe(32)
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.state.origin=ORIGIN

@app.middleware('http')
async def local(request:Request,call_next):
    origin=app.state.origin
    path=request.url.path.removeprefix(request.scope.get('root_path',''))
    if request.headers.get('host')!=origin.removeprefix('http://') or request.headers.get('origin',origin)!=origin or request.headers.get('sec-fetch-site','none') not in ('same-origin','none'):
        return JSONResponse({'detail':'限本机同源访问'},403)
    if path not in ('/','/style.css','/desk.js','/status') and request.cookies.get('jx_review')!=SESSION:
        return JSONResponse({'detail':'请重新打开镜头检索台'},403)
    if request.method=='POST' and (request.headers.get('origin')!=origin or request.headers.get('x-jx')!='1'):
        return JSONResponse({'detail':'拒绝跨站提交'},403)
    if path not in ('/','/style.css','/desk.js') and not DB.is_file():
        return JSONResponse({'detail':'本机镜头索引尚未就绪'},503)
    resp=await call_next(request)
    resp.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':"default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
        'Referrer-Policy':'no-referrer'})
    return resp

@app.exception_handler(PermissionError)
async def denied(_,exc):
    return JSONResponse({'detail':'原片权限或内容已变化，禁止访问'},403)

@app.get('/')
def main(request:Request):
    resp=FileResponse(HERE/'desk.html')
    resp.set_cookie('jx_review',SESSION,path=request.scope.get('root_path','')+'/',httponly=True,samesite='strict')
    return resp
@app.get('/style.css')
def css():return FileResponse(HERE/'style.css')
@app.get('/desk.js')
def js():return FileResponse(HERE/'desk.js',media_type='text/javascript')

@app.get('/status')
def status():
    with closing(db()) as c:
        counts=dict(c.execute('select state,count(*) from asset group by state'))
        t=c.execute("""select count(*),sum(json_extract(record,'$.usable') and conflict=0),
           count(distinct nullif(grp,'')),sum(rev>1) from event""").fetchone()
        errors=[dict(key=r['k'][:10],reason='处理失败，查看本机处理台账') for r in
                c.execute("select k from asset where state='失败' limit 10") if permitted(roster()[r['k']])]
        return dict(app='jianxu-p0',total=sum(counts.values()),counts=counts,events=t[0],
                    usable=t[1] or 0,groups=t[2],edits=t[3] or 0,errors=errors)

@app.post('/search')
def find(q:Query):
    with closing(db()) as c:
        return search(c,q)

@app.post('/edit')
def edit(spec:Edit):
    try:
        with closing(db()) as c:
            return correct(c,spec)
    except RuntimeError as exc:raise HTTPException(409,'标签版本已变化，请刷新重试') from exc
    except ValueError as exc:raise HTTPException(422,'标签不合法或片段不存在') from exc

@app.get('/play/{key}')
def play(key:str):
    r=rights(key)
    return FileResponse(media_path(r),media_type='video/mp4',headers={'Content-Disposition':'inline'})

if __name__=='__main__':
    if '--open' in sys.argv:
        threading.Timer(1.8,lambda:webbrowser.open(ORIGIN)).start()
    uvicorn.run(app,host='127.0.0.1',port=PORT,access_log=False,proxy_headers=False)

