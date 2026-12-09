"""AI 智能合同审查台 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health

除原有 18 个通用业务模块外，本入口挂载 S11「模板发布席」子系统
（``app.publishing``）：按单份例外许可回放模板 DOM 检查、例外凭据生命周期、
候选冻结/部分批准/发布与证据留存。
"""
from __future__ import annotations

import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.contract_ai import router as ai_router
from app.config import settings
from app.publishing.router import alias_router as publish_alias_router
from app.publishing.router import router as publish_router
from app.publishing.store import EVIDENCE_DIR, publish_store
from app.routers import ROUTERS
from app.store import store
from app.triage_feature import router as triage_router

app = FastAPI(title="AI 智能合同审查台", version="1.1.0")

# 浏览器回归产出的证据包与截图可通过 /publish-evidence/... 直接查看。
EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
app.mount(
    "/publish-evidence",
    StaticFiles(directory=str(EVIDENCE_DIR)),
    name="publish-evidence",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def publish_request_evidence(request, call_next):
    """为发布席留存请求证据：记录 /api/publish 与 /api/templates 的每个请求。"""
    path = request.url.path
    is_publish_api = path.startswith("/api/publish") or path.startswith("/api/templates")
    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    if is_publish_api:
        try:
            publish_store.append_request_log(
                {
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "method": request.method,
                    "path": path,
                    "query": str(request.url.query or ""),
                    "status": response.status_code,
                    "duration_ms": elapsed_ms,
                }
            )
        except Exception:  # noqa: BLE001 - 证据日志失败不得影响业务
            pass
    return response


@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
app.include_router(ai_router)
app.include_router(triage_router)
app.include_router(publish_router)
app.include_router(publish_alias_router)
for module in ROUTERS:
    app.include_router(module.router)
