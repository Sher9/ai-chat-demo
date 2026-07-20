"""问答缓存（services 层）：基于 Redis 的「近 N 轮问答缓存」。

设计目的：
- 按会话（conversation_id）缓存最近 N 轮「用户问题 -> AI 回答」。
- 超过 N 轮后自动淘汰最早的对话（Redis LTRIM 只保留尾部 N 条），即「多的删除早期对话」。
- 命中「相同 / 相似」问题时，直接返回缓存答案，跳过大模型调用（省 token、降延迟、提吞吐）。

相似度判定（轻量演示方案，无需额外 embedding 服务）：
- 对问题做归一化（去空白、转小写）后用 difflib.SequenceMatcher 计算字符级相似度，
  达到阈值（默认 0.85）即视为「相似」。阈值/窗口都可在 .env 调整。

降级策略：
- Redis 未启用、包未安装、或运行时不连通时，缓存自动「退化为不命中」，绝不阻断主流程。
"""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher

from core.config import settings
from core.logging import log


def _normalize(text: str) -> str:
    """归一化问题：转小写 + 去所有空白，便于做「相似」比对。"""
    text = (text or "").lower()
    return re.sub(r"\s+", "", text)


def _is_similar(a: str, b: str, threshold: float) -> bool:
    """判断两句话是否「相似」（字符级）。完全相同直接命中。"""
    if not a or not b:
        return False
    if a == b:
        return True
    return SequenceMatcher(None, a, b).ratio() >= threshold


class RedisAnswerCache:
    """基于 Redis 的问答缓存。

    Redis 结构：key = ``chat:cache:{session_id}`` 的 List，元素为 JSON 字符串 ``{"q":..., "a":...}``。
    每写入一条新问答，先 RPUSH 再 LTRIM 保留尾部 ``max_turns`` 条（即「近 N 轮」）。
    """

    def __init__(self, redis_client) -> None:
        # redis_client: redis.asyncio.Redis 实例；不可用时为 None（缓存关闭）。
        self._redis = redis_client

    @property
    def enabled(self) -> bool:
        """Redis 是否可用（决定缓存是否生效）。"""
        return self._redis is not None

    def _key(self, session_id: str) -> str:
        return f"chat:cache:{session_id or 'global'}"

    async def get(self, session_id: str, question: str) -> str | None:
        """若命中相似/相同问题，返回缓存的回答；否则返回 None。"""
        if not self.enabled or not question:
            return None
        try:
            key = self._key(session_id)
            # 全部取出比对（最多 max_turns 条，开销极小）
            raw = await self._redis.lrange(key, 0, -1)
            norm_q = _normalize(question)
            threshold = settings.cache_similarity_threshold
            for item in raw:
                try:
                    rec = json.loads(item)
                except (json.JSONDecodeError, TypeError):
                    continue
                if _is_similar(norm_q, _normalize(rec.get("q", "")), threshold):
                    return rec.get("a")
        except Exception as exc:  # noqa: BLE001
            log.warning("cache.get_failed", error=str(exc))
        return None

    async def put(self, session_id: str, question: str, answer: str) -> None:
        """写入一条问答，并裁剪到仅保留最近 max_turns 条（淘汰更早的）。"""
        if not self.enabled or not question:
            return
        try:
            key = self._key(session_id)
            item = json.dumps({"q": question, "a": answer}, ensure_ascii=False)
            await self._redis.rpush(key, item)
            # 只保留尾部 max_turns 条 -> 早期的被删除
            await self._redis.ltrim(key, -settings.cache_max_turns, -1)
        except Exception as exc:  # noqa: BLE001
            log.warning("cache.put_failed", error=str(exc))
