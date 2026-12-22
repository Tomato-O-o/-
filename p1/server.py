"""Serve only the current machine's isolated pilot."""

import json
import secrets
import sqlite3
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import base as b
from . import service as s

PORT = 18737
HOST = f"127.0.0.1:{PORT}"
ORIGIN = "http://" + HOST
SESSION = secrets.token_urlsafe(32)
HERE = Path(__file__).parent
Ratio = Literal["9:16", "3:4", "1:1"]
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(req: Request, call_next):
    headers = req.headers
    prefix = req.scope.get("root_path", "")
    origin = getattr(app.state, "origin", ORIGIN) if prefix else ORIGIN
    cookie = "jx_p1_desktop" if prefix else "jx_p1"
    if (
        headers.get("host") != origin.removeprefix("http://")
        or headers.get("origin", origin) != origin
        or headers.get("sec-fetch-site", "none") not in ("same-origin", "none")
    ):
        return JSONResponse({"detail": "仅支持本机同源访问"}, 403)
    if (
        req.url.path.removeprefix(prefix) not in ("/", "/status")
        and req.cookies.get(cookie) != SESSION
    ):
        return JSONResponse({"detail": "请重新打开本机试点"}, 403)
    if req.method == "POST" and (
        headers.get("origin") != origin or headers.get("x-jx") != "1"
    ):
        return JSONResponse({"detail": "拒绝跨站请求"}, 403)
    resp = await call_next(req)
    resp.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
        }
    )
    return resp


@app.exception_handler(sqlite3.Error)
@app.exception_handler(OSError)
@app.exception_handler(ValueError)
@app.exception_handler(KeyError)
def unavailable(req, exc):
    return JSONResponse({"detail": "无法核对本机索引或来源，请检查文件后重试"}, 503)


@app.get("/")
def page(request: Request):
    result = FileResponse(HERE / "index.html")
    prefix = request.scope.get("root_path", "")
    result.set_cookie(
        "jx_p1_desktop" if prefix else "jx_p1",
        SESSION,
        path=prefix + "/",
        httponly=True,
        samesite="strict",
    )
    return result


@app.get("/app.js")
def script():
    return FileResponse(HERE / "app.js", media_type="text/javascript")


@app.get("/app.css")
def css():
    return FileResponse(HERE / "app.css", media_type="text/css")


@app.get("/status")
def status():
    return {"app": "jianxu-p1", "rule": b.RULE}


@app.get("/p1/catalog")
def items():
    shop = b.read(b.HOME / "S0/对账.json")["shop"]
    return {
        "shop": shop,
        "items": [{"id": k, "name": v["name"]} for k, v in s.catalog(shop).items()],
    }


@app.get("/p1/films")
def films(shop: str):
    with b.connect(b.DB) as db:
        return s.archive(db, shop)


@app.get("/p1/topics")
def topics(shop: str):
    s.scope(shop)
    with b.connect(b.DB) as db:
        rows = db.execute("""select snapshot from topic t where revision=(
            select max(revision) from topic where id=t.id) order by id""")
        return [v for r in rows if not (v := json.loads(r[0])).get("inactive")]


@app.get("/p1/jobs")
def jobs(shop: str):
    s.scope(shop)
    with b.connect(b.DB) as db:
        return [dict(r) for r in db.execute("select id,plan,revision,stage from job")]


class ProductionControl(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    shop: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, le=2147483647)
    request: str = Field(pattern="^[a-f0-9]{32}$")
    enabled: bool


@app.get("/p1/production")
def production(shop: str, item: str = Query("", max_length=19)):
    s.scope(shop)
    worker = getattr(app.state, "stock", None)
    if not worker:
        return {"available": False, "rows": []}
    if not worker.initialized:
        raise HTTPException(503, "预生产尚未就绪，请稍后刷新")
    import stock_queue

    return dict(stock_queue.status(shop, item), available=True, note=worker.note)


@app.post("/p1/production")
def set_production(change: ProductionControl):
    s.scope(change.shop)
    worker = getattr(app.state, "stock", None)
    if not worker or not worker.initialized:
        raise HTTPException(409, "请在剪序主程序中设置预生产")
    import stock_queue

    result = stock_queue.control(
        change.shop, change.revision, change.request, change.enabled
    )
    worker.wake.set()
    return result


@app.get("/p1/production/{key}")
def production_media(key: str, shop: str):
    s.scope(shop)
    if not getattr(app.state, "stock", None):
        raise HTTPException(409, "请在剪序主程序中播放")
    import stock_queue

    return FileResponse(stock_queue.play(shop, key), media_type="video/mp4")


@app.get("/p1/matches")
def matches(
    shop: str,
    item: str = Query(min_length=1, max_length=60),
    ratio: Ratio = "9:16",
    low: int = Query(5, ge=5, le=60),
    high: int = Query(60, ge=5, le=60),
):
    with b.connect(b.DB) as db:
        return s.matches(db, shop, item, ratio, low, high)


class Use(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    shop: str = Field(min_length=1, max_length=100)
    item: str = Field(min_length=1, max_length=60)
    version: str = Field(pattern="^[a-f0-9]{64}$")
    revision: int = Field(ge=1)
    facts: str = Field(pattern="^[a-f0-9]{64}$")
    request: str = Field(pattern="^[a-zA-Z0-9-]{12,80}$")
    ratio: Ratio
    low: int = Field(ge=5, le=60)
    high: int = Field(ge=5, le=60)
    action: Literal["预览", "领取", "导出"]

    @model_validator(mode="after")
    def ranges(self):
        if self.low > self.high:
            raise ValueError("时长范围颠倒")
        return self


@app.post("/p1/take")
def take(req: Use):
    payload, key = s.take(req)
    kind = "attachment" if req.action == "导出" else "inline"
    return Response(
        payload,
        media_type="video/mp4",
        headers={
            "Content-Disposition": f'{kind}; filename="{key}.mp4"',
            "X-Content-SHA256": key,
        },
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False)
