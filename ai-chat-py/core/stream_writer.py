"""SSE 流式缓冲发射器（core 层）。

需求 #7：流式体验优化——
- 预缓存 SSE 响应块（把零散 token 攒成块再发），减少前端解析次数与卡顿；
- 控制推送间隔（节流），避免刷屏；
- 首包加速：第一块立即推出，降低首字等待时间。

用法（在 chat / ws 路由的异步生成器里）：
    emitter = StreamEmitter(push_interval_ms=16, min_chunk_chars=3, first_packet_fast=True)
    async for delta in model_stream:
        for sse in await emitter.feed(delta):
            yield sse          # sse 形如 "data: {...}\n\n"
    for sse in await emitter.flush():
        yield sse

本类只负责「攒块 + 节流 + 出 SSE 字符串」，不关心业务；与模型调用解耦。
"""
from __future__ import annotations

import json
import time


class StreamEmitter:
    """把零散文本增量攒成 SSE 块，按节流策略吐出 ``data: ...\\n\\n`` 行。"""

    def __init__(
        self,
        push_interval_ms: float = 16.0,
        min_chunk_chars: int = 3,
        first_packet_fast: bool = True,
    ) -> None:
        self.push_interval = max(0.0, push_interval_ms / 1000.0)
        self.min_chunk = max(1, int(min_chunk_chars))
        self.first_packet_fast = first_packet_fast
        self._buf = ""
        self._last_flush = 0.0
        self._first = True

    async def feed(self, text: str) -> list[str]:
        """喂入一段增量文本，返回此刻应下发的 SSE 行列表（可能为空）。"""
        if not text:
            return []
        self._buf += text
        now = time.monotonic()
        # 首包加速：第一块不经节流立即发；
        # 之后：攒够 min_chunk 字符，或超过 push_interval 间隔，才下推。
        due = (self._first and self.first_packet_fast) or \
              len(self._buf) >= self.min_chunk or \
              (now - self._last_flush) >= self.push_interval
        if due:
            return self._drain()
        return []

    async def flush(self) -> list[str]:
        """强制下发剩余缓冲（流结束/断开时调用）。"""
        return self._drain()

    def _drain(self) -> list[str]:
        if not self._buf:
            return []
        event = json.dumps({"type": "delta", "content": self._buf}, ensure_ascii=False)
        self._last_flush = time.monotonic()
        self._first = False
        out = [f"data: {event}\n\n"]
        self._buf = ""
        return out
