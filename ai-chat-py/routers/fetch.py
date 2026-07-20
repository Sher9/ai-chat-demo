"""抓取路由（routers 层）：把请求转发到 FetchService，并做统一的错误转译。

设计要点：
- 路由函数本身很薄：校验请求体（pydantic 自动完成）-> 调 service -> 返回结果。
- 网络类异常在路由层被转换成 502（Bad Gateway，语义上"上游抓取失败"），对外暴露统一的错误形态。
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException

from core.logging import log
from models.schemas import (
    BatchFetchRequest,
    BatchFetchResult,
    FetchRequest,
    FetchResult,
)
from services.fetch_service import FetchService

# prefix="/fetch"：本路由下所有路径都以 /fetch 开头，避免在每个函数上重复写。
router = APIRouter(prefix="/fetch", tags=["fetch"])


@router.post("/httpx", response_model=FetchResult)
async def fetch_httpx(req: FetchRequest, svc: FetchService = Depends()):
    """用 httpx（异步）抓取单个 URL。

    - req: FetchRequest：请求体，由 pydantic 校验（URL 合法、timeout 在范围）。
    - svc: FetchService = Depends()：FastAPI 直接实例化无状态服务（无需在 deps 里注册单例）。
    - response_model=FetchResult：限定响应结构，并自动序列化 dict -> JSON。
    """
    try:
        # 把 pydantic 的 HttpUrl 转回 str 再传给底层；service 内部带 tenacity 重试。
        return await svc.fetch_httpx(str(req.url), req.timeout)
    except Exception as exc:
        # 任何失败（包括重试耗尽）都转成 502，避免把底层异常细节直接抛给客户端。
        log.error("fetch.error", client="httpx", error=str(exc))
        raise HTTPException(status_code=502, detail=f"抓取失败: {exc}")


@router.post("/requests", response_model=FetchResult)
async def fetch_requests(req: FetchRequest, svc: FetchService = Depends()):
    """用 requests（线程池）抓取单个 URL。结构与 /httpx 完全一致，仅底层客户端不同。"""
    try:
        return await svc.fetch_requests(str(req.url), req.timeout)
    except Exception as exc:
        log.error("fetch.error", client="requests", error=str(exc))
        raise HTTPException(status_code=502, detail=f"抓取失败: {exc}")


@router.post("/batch", response_model=BatchFetchResult)
async def fetch_batch(req: BatchFetchRequest, svc: FetchService = Depends()):
    """批量并发抓取多个 URL，并汇总成功/失败。"""
    start = time.perf_counter()
    # service 内部用 asyncio.gather 并发；失败的任务在结果里是 Exception 对象而非崩溃。
    raw = await svc.fetch_batch([str(u) for u in req.urls], req.timeout)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)

    results: list[FetchResult] = []
    failed = 0
    for item in raw:
        if isinstance(item, Exception):
            # gather 以异常对象形式返回失败项，这里只计数并告警，不阻断整体结果
            failed += 1
            log.warning("batch.item_failed", error=str(item))
        else:
            # 成功项是个 dict，直接按 FetchResult 模型重建（顺便做了字段校验）
            results.append(FetchResult(**item))

    # 返回汇总结构：总数、成功数、失败数、明细、总耗时
    return BatchFetchResult(
        total=len(req.urls),
        success=len(results),
        failed=failed,
        results=results,
        elapsed_ms=elapsed_ms,
    )
