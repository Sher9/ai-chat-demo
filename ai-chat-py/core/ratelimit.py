"""QPS / 并发限流（core 层，内存版）。

需求 #5：单 IP / 单会话限制 QPS，防止高频请求耗尽余额。

实现：滑动窗口令牌桶（每个 key 一个时间戳队列）。
- allow(key, limit)：检查 key 在最近 1 秒内的请求数是否 < limit，是则放行并记录。
- 内存存储：单进程演示足够；多实例部署应换成 Redis（接口一致，仅需替换底层存储）。

全部为纯内存、无外部依赖；限流失败（理论上不会）不阻断主流程——调用方自行决定是否拦截。
"""
from __future__ import annotations

import time
from collections import defaultdict, deque

from core.config import settings


class RateLimiter:
    """内存滑动窗口限流器（按 key）。"""

    def __init__(self) -> None:
        # key -> 该 key 最近若干次请求的进入时间（monotonic 秒）
        self._buckets: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str, limit: int, window: float = 1.0) -> bool:
        """是否放行该 key 的本次请求（窗口内不超过 limit 次）。

        - key：限流维度，如 ``ip:1.2.3.4`` 或 ``session:abc``。
        - limit：窗口内最大次数；window：窗口秒数（默认 1s）。
        """
        if limit <= 0:
            return True
        now = time.monotonic()
        dq = self._buckets[key]
        # 丢弃窗口外的旧时间戳
        while dq and now - dq[0] >= window:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True

    def cleanup(self) -> None:
        """定期清理长时间不活跃的桶，防止内存无限增长。"""
        now = time.monotonic()
        for k in list(self._buckets.keys()):
            dq = self._buckets[k]
            while dq and now - dq[0] >= 60:
                dq.popleft()
            if not dq:
                self._buckets.pop(k, None)


# 应用级单例
rate_limiter = RateLimiter()
