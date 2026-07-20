"""第三方接口熔断（core 层）。

连续多次报错自动切换备用 Key 或返回友好提示，不无限重试。

设计：
- 每个供应商持有一组 Key（主 Key + 备用 Key，见 DEEPSEEK_API_KEYS / GLM_API_KEYS）。
- KeyCircuitBreaker 记录每个 Key 的「连续失败次数」：
  - 连续失败达到阈值 -> 该 Key 进入「熔断冷却」（冷却期内的请求不再选它）。
  - 冷却结束后自动半恢复；成功一次即清零失败计数。
- acquire() 选出下一个健康的 Key（round-robin，跳过熔断中的）；若全部熔断则抛 CircuitOpenError，
  路由层将其转成友好提示（如「服务暂时不可用，请稍后重试」），而非无限重试 / 500。
- 调用方在「请求成功」时调 success(key)，「失败」时调 failure(key)。

说明：本熔断器与 services/chat_service 的底层网络重试互补——
底层重试负责「单次连接抖动的短重试」，本熔断器负责「某 Key 持续不可用时的切换/熔断」，
避免对已经挂掉的 Key 反复重试浪费 token 与配额。

两种策略（见 requirements #6）：
- 有备用 Key：连续失败达到阈值 -> 熔断该 Key，下次自动切到下一个健康 Key。
- 无备用 Key（仅主 Key / 未配置多 Key）：首次失败即直接熔断，调用方立即返回「友好提示」，
  不再对同一挂掉的 Key 反复重试 / 烧 token / 无限重试。
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from core.logging import log

# 无可用 Key / 服务异常时统一返回给前端的友好提示。
SERVICE_UNAVAILABLE_MSG = "服务暂时不可用，请稍后重试（模型接口异常）"


class CircuitOpenError(RuntimeError):
    """所有 Key 均处于熔断冷却、无可用 Key 时抛出。"""


class KeyCircuitBreaker:
    """按 Key 的熔断器（单供应商一个实例）。"""

    def __init__(
        self,
        keys: list[str],
        failure_threshold: int = 5,
        cooldown: float = 30.0,
    ) -> None:
        # keys 可能含空串（未配置 Key 的场景）；空串视为「无 Key」，始终健康。
        self.keys: list[str] = keys or [""]
        self.failure_threshold = max(1, failure_threshold)
        self.cooldown = cooldown
        self._failures: dict[str, int] = {k: 0 for k in self.keys}
        self._open_until: dict[str, float] = {k: 0.0 for k in self.keys}
        self._pos = 0
        self._lock = asyncio.Lock()

    @property
    def has_backup(self) -> bool:
        """是否存在「备用 Key」：至少 2 个互不相同的非空 Key。无备用 Key 时失败直接转友好提示。"""
        distinct = {k for k in self.keys if k}
        return len(distinct) >= 2

    def _healthy(self, key: str, now: float) -> bool:
        # 空串 Key 永不熔断（没有 Key 可熔断，由上层报「未配置 Key」）。
        if key == "":
            return True
        return now >= self._open_until[key]

    async def acquire(self) -> str:
        """选出一个可用 Key（round-robin，跳过熔断中的）。全部熔断则抛 CircuitOpenError（友好提示）。"""
        async with self._lock:
            now = time.monotonic()
            n = len(self.keys)
            for i in range(n):
                idx = (self._pos + i) % n
                k = self.keys[idx]
                if self._healthy(k, now):
                    self._pos = (idx + 1) % n
                    return k
            raise CircuitOpenError(SERVICE_UNAVAILABLE_MSG)

    def success(self, key: str) -> None:
        """记录某 Key 调用成功：清零其失败计数与熔断状态。"""
        if key in self._failures:
            self._failures[key] = 0
            self._open_until[key] = 0.0

    def failure(self, key: str) -> None:
        """记录某 Key 调用失败。

        - 有备用 Key：累计失败，达到阈值才熔断（让熔断期间能切到其他 Key）。
        - 无备用 Key：首次失败即直接熔断，使后续请求在 acquire() 直接得到友好提示，
          且调用方不再重试同一个挂掉的 Key（节省 token / 配额）。
        """
        if key not in self._failures:
            return
        if not self.has_backup:
            self._open_until[key] = time.monotonic() + self.cooldown
            log.warning("cb.open_no_backup", key=key[:6] + "***", cooldown=self.cooldown)
            return
        self._failures[key] += 1
        if key and self._failures[key] >= self.failure_threshold:
            self._open_until[key] = time.monotonic() + self.cooldown
            log.warning("cb.open", key=key[:6] + "***", cooldown=self.cooldown)

    def status(self) -> dict:
        """返回各 Key 健康状态（调试/观测用）。"""
        now = time.monotonic()
        return {
            "has_backup": self.has_backup,
            "keys": [
                {
                    "key": (k[:6] + "***") if k else "<empty>",
                    "failures": self._failures[k],
                    "open": (not self._healthy(k, now)) and k != "",
                }
                for k in self.keys
            ]
        }
