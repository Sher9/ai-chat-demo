"""抓取服务（services 层）：演示三种"对外发请求"的方式及其差异。

重点不是"怎么发请求"，而是"在异步框架里怎么正确地发请求"：
1. httpx：原生异步客户端，直接 `await`，不阻塞事件循环——首选。
2. requests：经典同步阻塞库。如果在 async 函数里直接调它，会把整个事件循环卡住（其它请求都等着）。
   正确做法：用 anyio.to_thread 把它丢到线程池里跑，把阻塞留在别的线程，事件循环照样转。
3. asyncio.gather：把多个 httpx 抓取任务并发调度，整体耗时约等于"最慢那一个"，而不是逐个相加。

外加 tenacity 为网络调用提供"指数退避重试"——网络易失败，重试是标配。
"""
from __future__ import annotations

import asyncio
import anyio
import time

import httpx
import requests
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from core.logging import log


class FetchService:
    """HTTP 抓取服务。"""

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
        retry=retry_if_exception_type((httpx.TransportError, httpx.HTTPStatusError)),
        reraise=True,
    )
    async def fetch_httpx(self, url: str, timeout: float) -> dict:
        """用 httpx（异步）抓取单个 URL。"""
        log.info("fetch.start", client="httpx", url=url)
        start = time.perf_counter()
        # httpx.AsyncClient 是异步上下文管理器；timeout 控制整体超时。
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)     # await：挂起当前协程，让出事件循环去处理别的请求
            resp.raise_for_status()          # 状态码 >=400 时抛 HTTPStatusError（会被上面 retry 捕获重试）
        elapsed_ms = (time.perf_counter() - start) * 1000
        # 返回结构化结果（与 models.FetchResult 对齐）
        return {
            "url": url,
            "client": "httpx",
            "status_code": resp.status_code,
            "bytes": len(resp.content),      # resp.content 是 bytes，len 即字节数
            "elapsed_ms": round(elapsed_ms, 2),
        }

    def _fetch_requests_sync(self, url: str, timeout: float) -> dict:
        """真正执行 requests 同步抓取的"内部函数"（会阻塞当前线程）。"""
        log.info("fetch.start", client="requests", url=url)
        start = time.perf_counter()
        resp = requests.get(url, timeout=timeout)  # 这是阻塞调用，只能在独立线程里跑
        resp.raise_for_status()
        elapsed_ms = (time.perf_counter() - start) * 1000
        return {
            "url": url,
            "client": "requests",
            "status_code": resp.status_code,
            "bytes": len(resp.content),
            "elapsed_ms": round(elapsed_ms, 2),
        }

    async def fetch_requests(self, url: str, timeout: float) -> dict:
        """用 requests 抓取，但放进线程池，避免阻塞 asyncio 事件循环。"""
        # anyio.to_thread.run_sync：把同步阻塞函数提交到线程池执行，
        # 当前协程 await 它时，事件循环可以去处理其它请求——这是"异步里用同步库"的标准姿势。
        return await anyio.to_thread.run_sync(self._fetch_requests_sync, url, timeout)

    async def fetch_batch(self, urls: list[str], timeout: float) -> list:
        """并发抓取多个 URL（用 httpx + asyncio.gather）。"""
        # 先为每个 URL 创建一个协程任务（注意：这里只是"创建"，还没开始跑）
        tasks = [self.fetch_httpx(u, timeout) for u in urls]
        # asyncio.gather 并发调度所有任务；return_exceptions=True 让单个失败不连累整体，
        # 失败的任务会以"异常对象"而不是崩溃的形式出现在结果列表里，便于路由层逐个统计。
        return await asyncio.gather(*tasks, return_exceptions=True)
