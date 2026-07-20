"""统一异常处理模块（core 层）。

为什么要自定义异常 + 全局异常处理器？
1. 一致性：所有业务错误都返回统一格式的 JSON：`{"code": "...", "message": "..."}`，
   前端/调用方不需要为不同接口写不同的错误解析逻辑。
2. 安全性/可控性：未捕获的异常（500）不应该把 Python 堆栈细节直接泄露给客户端，
   统一成"服务器内部错误"即可，同时服务端仍记录完整堆栈便于排查。
3. 分层解耦：业务代码里只需 `raise BusinessError("...")`，不用关心 HTTP 状态码怎么拼、响应体怎么写，
   这些都由这里的异常处理器集中处理。

设计：用一个基类 AppError + 几个语义化子类（NotFoundError / BusinessError / UnauthorizedError）。
FastAPI 注册异常处理器时，对每个具体子类分别注册，但都指向同一个 `app_exception_handler`，
这样新增异常类型时只要加一个子类 + 一行注册即可。
"""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

# 本模块的处理器需要打日志，复用 core 的统一日志对象。
from .logging import log


class AppError(Exception):
    """所有业务异常的基类。

    通过类属性 status_code / code 提供默认 HTTP 状态与错误码，
    子类可以覆盖它们来表示不同语义（如 404 / 400 / 401）。
    """

    # HTTP 状态码默认值；子类可覆盖
    status_code: int = 500
    # 业务错误码（字符串，便于前端做精细判断，比纯数字状态码更语义化）
    code: str = "internal_error"

    def __init__(self, message: str, status_code: int | None = None, code: str | None = None):
        # 业务可读的错误信息
        self.message = message
        # 允许在实例化时临时覆盖默认状态码（不传就用类上定义的）
        if status_code is not None:
            self.status_code = status_code
        # 允许在实例化时临时覆盖默认错误码
        if code is not None:
            self.code = code
        # 调用父类 Exception.__init__，保留标准的异常链/字符串表示
        super().__init__(message)


class NotFoundError(AppError):
    """资源不存在（对应 HTTP 404）。"""
    status_code = 404
    code = "not_found"


class BusinessError(AppError):
    """业务校验不通过（对应 HTTP 400），例如"商品 ID 已存在"。"""
    status_code = 400
    code = "business_error"


class UnauthorizedError(AppError):
    """未授权 / 鉴权失败（对应 HTTP 401），例如"缺少 x-user-id 头"。"""
    status_code = 401
    code = "unauthorized"


async def app_exception_handler(request: Request, exc: AppError) -> JSONResponse:
    """业务异常处理器：把 AppError 及其子类转成统一 JSON 响应。

    FastAPI 在捕获到对应类型异常时会调用它。
    """
    # 记录错误日志（structured：带路径、错误码、信息），便于排查但不暴露给客户端。
    log.error("app_error", path=request.url.path, code=exc.code, message=exc.message)
    # 返回统一结构：状态码取异常里的，响应体固定为 {code, message}
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message},
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """兜底处理器：捕获任何未被业务异常覆盖的 Python 异常，返回 500。"""
    # 用 log.exception 会自动把当前异常的完整堆栈写进日志，方便定位 bug。
    log.exception("unhandled_error", path=request.url.path)
    # 给客户端的响应刻意"模糊化"，不泄露内部实现细节（安全最佳实践）。
    return JSONResponse(
        status_code=500,
        content={"code": "internal_error", "message": "服务器内部错误"},
    )
