"""LLM 服务（services 层）—— 业务核心之一。

服务层（service）的定位：
- 放"业务逻辑"，不碰 HTTP（没有 Request/Response），也不碰数据存储细节。
- 这一层是"可单元测试的纯业务"，路由层只负责把它接上 HTTP。

本文件演示两个重点能力：
1. tenacity 重试：模拟大模型 API 易抖动的特性，调用失败自动按"指数退避"重试。
2. 流式生成：以异步生成器（async generator）逐 token 产出，作为 StreamingResponse / SSE / WebSocket 的数据源头。

为什么用 mock 而不是真 LLM？
- 本项目是演示框架能力的，不依赖外部 key/网络；且 50% 概率失败能直观看到重试效果。
- 接入真实 LLM 时，把 generate/stream_generate 内部换成 `httpx.AsyncClient.post(<你的LLM endpoint>)`，
  重试与退避装饰器可以原样复用，业务代码几乎不用改。
"""
from __future__ import annotations

import asyncio
import random

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from core.logging import log


class LLMService:
    """模拟大模型服务。"""

    def __init__(self, failure_rate: float = 0.5) -> None:
        # 失败概率，默认用配置里的 0.5（见 core.config）。便于演示重试。
        self.failure_rate = failure_rate

    @retry(
        stop=stop_after_attempt(4),                       # 最多尝试 4 次（1 次原始 + 3 次重试）
        wait=wait_exponential(multiplier=0.5, min=0.5, max=3),  # 指数退避：0.5s, 1s, 2s... 封顶 3s
        retry=retry_if_exception_type(RuntimeError),      # 只有抛出 RuntimeError 才重试（精准重试，不retry其它错误）
        reraise=True,                                     # 重试耗尽后，把最后一次异常原样抛出给调用方
    )
    async def generate(self, prompt: str, max_tokens: int = 256) -> str:
        """生成回答（非流式）。

        约 failure_rate 概率主动抛 RuntimeError 模拟"服务抖动"，触发上面的重试；
        否则返回一个拼装的 mock 回答字符串。
        """
        if random.random() < self.failure_rate:
            log.warning("llm.call_failed", prompt=prompt[:20])  # 只截前 20 字，避免日志过长
            raise RuntimeError("LLM 服务暂时不可用（模拟抖动）")
        return (
            f"【模拟回答】针对「{prompt[:40]}」：根据检索到的资料，"
            f"结论是——该主题在现代 Python 异步栈中非常实用，最多生成 {max_tokens} 个 token。"
        )

    async def stream_generate(self, prompt: str, max_tokens: int = 256):
        """逐 token 流式生成（异步生成器）。

        它是 StreamingResponse、SSE、WebSocket 的"数据源头"：
        调用方用 `async for token in svc.stream_generate(...)` 就能逐块拿到内容。
        """
        # 先拿到完整回答（内部同样受 generate 的重试保护）
        answer = await self.generate(prompt, max_tokens)
        # 按空格切分成"token"序列，逐块 yield；每 yield 一次 await sleep 模拟"逐字生成"的网络/推理延迟
        for token in answer.split(" "):
            yield token + " "
            await asyncio.sleep(0.05)  # 模拟逐字生成延迟（真实 LLM 的 token 间天然有间隔）
