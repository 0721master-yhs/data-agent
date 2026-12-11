import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse

from app.api.lifespan import lifespan
from app.api.routers.query_router import query_router
from app.core.context import request_id_context_var

app = FastAPI(lifespan=lifespan)

app.include_router(query_router)


@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    # 请求被处理之前
    request_id = uuid.uuid4()
    request_id_context_var.set(request_id)
    response = await call_next(request)
    # 请求被处理之后
    return response


# ===================== 前端页面 =====================
# 单页问数界面：输入自然语言 → 调用 /api/query → 展示节点进度与结果表格
WEB_INDEX = Path(__file__).resolve().parent / "web" / "index.html"


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    """返回问数前端页面（web/index.html）。"""
    return FileResponse(WEB_INDEX, media_type="text/html")
