"""ASGI composition root. Run one worker per data directory."""

import time
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from . import VERSION, store as db, library, workspace, news
from .api import system, projects, tasks, experiments
from .lifecycle import lifespan, log
from .runtime import OFFLINE


async def access_log(request, call_next):
    if OFFLINE and request.method not in ("GET", "HEAD"):
        path = request.url.path.rstrip("/")
        if path.startswith(("/api/settings", "/api/news")) or path.endswith(
            ("/papers/from-news", "/papers")
        ):
            return JSONResponse(
                {"detail": "离线演示仅处理内置材料，联网与模型配置请切换到研究模式。"}, status_code=403
            )
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("%s %s raised", request.method, request.url.path)
        raise
    if request.url.path.startswith("/api"):
        log.info(
            "%s %s -> %s (%.0f ms)",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - start) * 1000,
        )
    return response


def create_app():
    app = FastAPI(title="研序 · Research Agent Studio", version=VERSION, lifespan=lifespan)
    app.middleware("http")(access_log)
    for module, tag in (
        (system, "系统与模型"),
        (projects, "项目与资料"),
        (tasks, "协作任务"),
        (experiments, "执行评测"),
        (workspace, "报告复核"),
        (news, "论文动态"),
        (library, "全文导入"),
    ):
        app.include_router(module.router, tags=[tag])
    app.mount("/static", StaticFiles(directory=db.ROOT / "static"), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(db.ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
