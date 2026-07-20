"""全局中间件（core 层）：原始 ASGI 中间件。

作用：拦截所有进来的 HTTP 请求，统一做三件事：
1. 请求 ID 透传：从请求头取 x-request-id，没有就生成一个；响应时回写该头，方便链路追踪/上下游串联。
2. 耗时统计：计算整个请求处理耗时，并在响应头里加 x-process-time-ms。
3. 结构化日志：请求开始、请求结束各打一条 JSON 日志。

为什么用"原始 ASGI 中间件"而不是 Starlette 的 `BaseHTTPMiddleware`？
- FastAPI/Starlette 的 BaseHTTPMiddleware 在配合 TestClient（底层 anyio portal）测试 async 端点时，
  会与事件循环发生死锁（这是一个已知的坑，会导致请求永久挂起）。
- 原始 ASGI 中间件直接实现 `__call__(scope, receive, send)` 协议，更轻量、没有这层包装，
  既能在真实 uvicorn 下工作，也能在测试下工作，同样能"全局拦截所有请求"。
- 代价是：不能像 BaseHTTPMiddleware 那样直接拿 `Request` 对象，需要自己从 `scope` 里取头/方法/路径。

WebSocket 与中间件：WebSocket 的 scope type 是 "websocket" 而非 "http"，本中间件直接透传，不做拦截，
避免干扰长连接（WS 的日志/鉴权在路由层单独处理）。
"""
from __future__ import annotations

import time
import uuid

from core.logging import log


def _get_header(scope: dict, name: str) -> str | None:
    """从 ASGI scope 的 headers 里按名字取请求头值（大小写不敏感）。

    scope["headers"] 是一个 [(b"key", b"value"), ...] 的字节元组列表，
    所以要先编码、转小写再比较；找不到返回 None。
    """
    target = name.lower().encode()
    for key, value in scope.get("headers", []):
        if key.lower() == target:
            return value.decode()
    return None


class RequestLoggingMiddleware:
    """HTTP 全局中间件。

    ASGI 中间件的标准写法：构造函数保存被包装的 app，__call__ 实现拦截逻辑。
    """

    def __init__(self, app):
        # app 是更内层的 ASGI 应用（FastAPI 实例），最终请求要交给它处理。
        self.app = app

    async def __call__(self, scope, receive, send):
        # 只对 HTTP 请求做处理；WebSocket 等其他协议类型直接放行。
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # 取或生成请求 ID：优先用调用方传来的（便于分布式链路追踪），否则本地生成。
        request_id = _get_header(scope, "x-request-id") or uuid.uuid4().hex
        method = scope.get("method", "")
        path = scope.get("path", "")

        # 计时起点
        start = time.perf_counter()
        elapsed_ms = 0.0
        status_code = 500  # 默认值，若后续解析到真实状态码会被覆盖；否则以 500 记
        # 请求开始日志
        log.info("request.start", request_id=request_id, method=method, path=path)

        async def send_wrapper(message):
            """包装 send，在响应"起始"那一刻拦截，注入自定义响应头并采集耗时/状态码。"""
            nonlocal elapsed_ms, status_code  # 修改外层闭包变量
            if message["type"] == "http.response.start":
                # ASGI 规定 status 在 response.start 消息里
                status_code = message["status"]
                # 计算耗时（从请求进入到现在）
                elapsed_ms = (time.perf_counter() - start) * 1000
                # 把已有的响应头取出来，追加我们要的两个头
                headers = list(message.get("headers", []))
                headers.append((b"x-request-id", request_id.encode()))
                headers.append((b"x-process-time-ms", f"{elapsed_ms:.2f}".encode()))
                message["headers"] = headers
            # 无论如何都把消息继续往外层 send（真正返回给客户端）
            await send(message)

        try:
            # 把包装后的 send 传进去：内层 handler 调用 send 时就会先经过我们的 send_wrapper
            await self.app(scope, receive, send_wrapper)
        except Exception:
            # 异常发生时也打日志，方便定位；注意这里不吞异常，重新抛出交给异常处理器
            log.exception("request.failed", request_id=request_id)
            raise
        finally:
            # 无论成功还是失败，都记录一条"请求结束"日志（含状态码与耗时）
            log.info(
                "request.done",
                request_id=request_id,
                status=status_code,
                elapsed_ms=round(elapsed_ms, 2),
            )
