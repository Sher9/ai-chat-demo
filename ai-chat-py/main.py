"""应用入口（main.py）。

职责：把"横切能力"和"业务路由"装配到 FastAPI 实例上。
分层：
    routers  -> services -> repositories -> models   （业务逻辑自顶向下调用）
    core     -> 横切关注点（config / logging / exceptions / middleware / deps）

装配顺序很重要，下面逐条说明为什么这么排。
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# 配置单例（标题/版本/CORS 设置都来自这里）
from core.config import settings
# 统一异常处理（业务异常 -> 结构化 JSON；未捕获异常 -> 500）
from core.exceptions import (
    AppError,
    NotFoundError,
    BusinessError,
    UnauthorizedError,
    app_exception_handler,
    unhandled_exception_handler,
)
# 全局原始 ASGI 中间件（请求拦截/耗时/请求ID）
from core.middleware import RequestLoggingMiddleware
# 数据库初始化（启动时确保 MySQL 库与表就绪）
from core.db import init_db
from core.memory import memory_manager
from core.ratelimit import rate_limiter
from core.logging import log
# 各业务路由模块
from routers import basic, chat, fetch, items, tasks, ws


async def _periodic_cleanup() -> None:
    """后台清理：定期卸载超时内存会话、清理限流桶，防止内存无限膨胀（需求 #2.4）。"""
    while True:
        await asyncio.sleep(60)
        try:
            memory_manager.cleanup_expired()
            rate_limiter.cleanup()
        except Exception:  # noqa: BLE001
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时确保数据库与表存在（CREATE DATABASE / TABLE IF NOT EXISTS，幂等）。
    try:
        init_db()
    except Exception as exc:  # noqa: BLE001
        log.warning("db.init_failed", error=str(exc))
    # 启动后台清理任务（内存会话 TTL / 限流桶回收）
    cleanup_task = asyncio.create_task(_periodic_cleanup())
    try:
        yield
    finally:
        cleanup_task.cancel()


# 创建 FastAPI 应用实例；标题/版本来自配置，会出现在 Swagger 文档。
app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan)

# ---- 中间件顺序说明 ----
# Starlette 的中间件是"后 add 的先执行（更靠近路由）"。我们这样安排：
#   1) 内层：RequestLoggingMiddleware（最贴近业务，能拿到最终响应状态码/耗时）
app.add_middleware(RequestLoggingMiddleware)

#   2) 外层：CORS（最靠外，保证 OPTIONS 预检和所有响应都带上跨域头，连异常响应也不漏）
# 若反过来，CORS 在某些异常路径下可能漏掉头，导致浏览器拦截。
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,   # 允许的来源（演示为 "*"）
    allow_methods=settings.cors_methods,    # 允许的方法
    allow_headers=settings.cors_headers,    # 允许的请求头
    allow_credentials=True,                 # 允许携带 Cookie/凭据（与具体头配合）
)

# ---- 统一异常处理 ----
# 注册基类 AppError 及其三个子类（都指向同一个处理器）。
# 注册顺序无所谓，FastAPI 会按"最具体"的异常类型匹配。
# 这样业务代码里只要 raise BusinessError/NotFoundError/...，就能自动变成统一 JSON。
app.add_exception_handler(AppError, app_exception_handler)
app.add_exception_handler(NotFoundError, app_exception_handler)
app.add_exception_handler(BusinessError, app_exception_handler)
app.add_exception_handler(UnauthorizedError, app_exception_handler)
# 兜底：任何没被上面捕获的 Python 异常，都走 500 处理器（不泄露堆栈给客户端）。
app.add_exception_handler(Exception, unhandled_exception_handler)

# ---- 装配路由（含 WebSocket）----
# include_router 把各 router 模块里定义的所有路径挂到 app 上。
app.include_router(basic.router)   # / , /hello/{name}, /user, /me
app.include_router(fetch.router)   # /fetch/httpx, /fetch/requests, /fetch/batch
app.include_router(items.router)   # /items (GET/POST)
app.include_router(tasks.router)   # /tasks, /tasks/{task_id}
app.include_router(ws.router)      # /ws/chat（WebSocket）
app.include_router(chat.router)    # /chat/ask, /chat/ask/stream（DeepSeek 在线问答 SSE）


# ---- 本地开发启动入口 ----
# 直接 `python main.py` 即可启动服务（等价于 `uvicorn main:app --reload`）。
# 注意：运行目录必须是项目根目录（main.py 及其依赖包在此可导入）。
# 生产环境请用 gunicorn/uvicorn 多进程方式启动，而非此入口。
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",   # 监听所有网卡；纯本机可用 "127.0.0.1"
        port=8000,
        reload=True,      # 开发热重载
    )
