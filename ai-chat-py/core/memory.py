"""记忆分层管理（core 层）：运行时短期记忆（内存）+ 持久化 + 摘要压缩。

对应需求 #1（多模型共享一套历史）、#2（记忆分层）、#3（异常中断保存片段）、#5（上下文上限）、#7（断流续传）。

设计要点：
- 运行时短期记忆（2.1）：每个会话在内存里维护完整消息列表
  ``[{role: user/assistant/system, content, model?}]``，流式过程中只读写内存，
  实时追加模型返回的增量片段；对话结束（或异常中断）才一次性落库（读写分离，减少 IO 阻塞）。
- 并发安全（2.4）：每个会话一把 ``asyncio.Lock``，同一会话同时仅一路流式生成，
  避免多条并发请求把历史消息写乱。
- 上下文拼接顺序（2.4）：严格 system -> 历史 user/assistant 交替 -> 当前 user，顺序错误模型会逻辑混乱。
- 摘要压缩（2.3）：编译上下文时若超预算（模型窗口），自动用模型把「最早的历史」压缩成一条摘要，
  放回流最前面；摘要失败（如无 Key）则退化为硬截断最早消息，同样避免超限报错。
- 过期清理（2.4）：长时间不活跃的会话从内存移除（已落库，下次访问自动从 DB 重建），防止内存膨胀。
- 断流续传（#7）：记录最近一轮生成的完整/部分文本 ``last_answer``，重连时只回推「未返回片段」。
"""
from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable, Optional

from core.config import settings
from core.logging import log
from core.tokenizer import count_messages_tokens, count_tokens

# summarizer: 输入一段历史文本，返回压缩后的摘要字符串（异步）。
Summarizer = Callable[[str], Awaitable[str]]


def _msg(role: str, content: str, model: str | None = None) -> dict:
    d: dict = {"role": role, "content": content}
    if model is not None:
        d["model"] = model
    return d


class SessionMemory:
    """单个会话的运行时短期记忆（内存）。"""

    def __init__(
        self,
        conv_id: str,
        system_prompt: Optional[str] = None,
        provider: str = "",
    ) -> None:
        self.conv_id = conv_id
        # 完整消息列表（仅 user/assistant；system 由 system_prompt 单独持有，不混入此列表）。
        self.messages: list[dict] = []
        self.system_prompt: Optional[str] = system_prompt
        self.provider = provider
        # 并发安全：同一会话同时仅一路流式。
        self.lock = asyncio.Lock()
        self.streaming = False
        self.last_active = time.monotonic()
        # 本轮已生成文本（用于断流续传 / 异常保存片段）。
        self.partial_assistant = ""
        # 最近一轮完整/部分答案（续传时回推的源）。
        self.last_answer = ""
        self.last_question = ""
        self.last_partial = False  # 最近一轮是否为「中断的部分答案」
        # token 统计。
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.compressed = False  # 本次上下文是否经过压缩/截断
        # 持久化游标：messages[persisted_count:] 为尚未落库的新消息。
        self.persisted_count = 0

    # ---------------- 基础读写 ----------------
    def touch(self) -> None:
        self.last_active = time.monotonic()

    def last_is_user(self, content: str) -> bool:
        """最近一条消息是否为「同一内容的 user」——用于去重（前端重发历史时避免重复追加）。"""
        return (
            bool(self.messages)
            and self.messages[-1]["role"] == "user"
            and self.messages[-1]["content"] == content
        )

    def add_user(self, content: str) -> None:
        self.messages.append(_msg("user", content))
        self.last_question = content
        self.touch()

    def begin_assistant(self) -> None:
        """开始一轮助手回复：先放空占位，流式时实时改其内容。"""
        self.partial_assistant = ""
        self.last_partial = False
        self.messages.append(_msg("assistant", ""))
        self.touch()

    def append_assistant(self, delta: str) -> None:
        """流式实时追加模型返回的片段（只改内存，不落库）。"""
        if not delta:
            return
        self.partial_assistant += delta
        if self.messages and self.messages[-1]["role"] == "assistant":
            self.messages[-1]["content"] += delta
        self.touch()

    def finalize_assistant(self, content: str, model: str, partial: bool = False) -> None:
        """对话结束 / 异常中断时收尾：定稿本轮助手消息，并记录 last_answer（续传源）。"""
        if self.messages and self.messages[-1]["role"] == "assistant":
            self.messages[-1]["content"] = content
            if model:
                self.messages[-1]["model"] = model
        self.last_answer = content
        self.partial_assistant = ""
        self.last_partial = partial
        self.completion_tokens = count_tokens(content)
        self.touch()

    # ---------------- 持久化切片 ----------------
    def pending_slice(self) -> list[dict]:
        """尚未落库的新消息（user + assistant 这一轮）。"""
        return self.messages[self.persisted_count:]

    def mark_persisted(self) -> None:
        self.persisted_count = len(self.messages)

    # ---------------- 上下文编译（含压缩） ----------------
    def _wrap(self, system_prompt: Optional[str], body: list[dict]) -> list[dict]:
        return ([_msg("system", system_prompt)] if system_prompt else []) + body

    def _truncate_to_budget(
        self, body: list[dict], system_prompt: Optional[str], budget: int, reserve_head: bool = False
    ) -> list[dict]:
        """从最早开始丢弃消息，直到（system + body）token 总量 <= budget；至少保留 1 条。"""
        head: list[dict] = []
        if reserve_head and body and body[0].get("role") == "system":
            head = [body.pop(0)]
        sys_cost = count_messages_tokens([_msg("system", system_prompt)]) if system_prompt else 0
        while len(body) > 1 and sys_cost + count_messages_tokens(head + body) > budget:
            body.pop(0)
        return head + body

    async def prepare_context(
        self,
        system_prompt: Optional[str],
        budget: int,
        compress_enabled: bool,
        keep_recent: int,
        summarizer: Optional[Summarizer],
    ) -> tuple[list[dict], int, bool]:
        """编译最终发给模型的 messages（严格顺序 + token 预算 + 摘要压缩）。

        返回 (context_list, prompt_tokens, compressed)。
        """
        msgs = self.messages
        base_cost = count_messages_tokens([_msg("system", system_prompt)]) if system_prompt else 0
        raw_cost = base_cost + count_messages_tokens(
            [_msg(m["role"], m["content"]) for m in msgs]
        )

        # 未超预算或历史过短：不压缩。
        if not compress_enabled or raw_cost <= budget or len(msgs) <= 1:
            self.compressed = False
            out = self._wrap(system_prompt, [_msg(m["role"], m["content"]) for m in msgs])
            self.prompt_tokens = count_messages_tokens(out)
            return out, self.prompt_tokens, False

        # 需要压缩：保留最近 keep_recent 轮（user+assistant 对）+ 当前 user，压缩更早的。
        keep = max(2, keep_recent * 2)
        if len(msgs) <= keep:
            body = self._truncate_to_budget(
                [_msg(m["role"], m["content"]) for m in msgs], system_prompt, budget
            )
            self.compressed = True
            out = self._wrap(system_prompt, body)
            self.prompt_tokens = count_messages_tokens(out)
            return out, self.prompt_tokens, True

        early = [_msg(m["role"], m["content"]) for m in msgs[: len(msgs) - keep]]
        recent = [_msg(m["role"], m["content"]) for m in msgs[len(msgs) - keep:]]

        summary = ""
        if summarizer is not None:
            try:
                early_text = "\n".join(f"{m['role']}: {m['content']}" for m in early)
                summary = await summarizer(early_text)
            except Exception as exc:  # noqa: BLE001
                log.warning("memory.summarize_failed", error=str(exc))
                summary = ""

        if summary:
            body = [_msg("system", f"[历史对话摘要]\n{summary}")] + recent
            # 摘要 + 最近轮仍可能超预算，再硬截断（保留摘要头）。
            body = self._truncate_to_budget(body, system_prompt, budget, reserve_head=True)
        else:
            # 摘要失败（如无 Key）：退化为只保留最近轮，避免超限报错。
            body = self._truncate_to_budget(recent, system_prompt, budget)

        self.compressed = True
        out = self._wrap(system_prompt, body)
        self.prompt_tokens = count_messages_tokens(out)
        return out, self.prompt_tokens, True


class MemoryManager:
    """会话运行时记忆管理器（应用级单例）。"""

    def __init__(self) -> None:
        self._sessions: dict[str, SessionMemory] = {}

    def get_or_create(
        self, conv_id: str, system_prompt: Optional[str] = None, provider: str = ""
    ) -> SessionMemory:
        mem = self._sessions.get(conv_id)
        if mem is None:
            mem = SessionMemory(conv_id, system_prompt, provider)
            self._sessions[conv_id] = mem
        else:
            mem.touch()
            if system_prompt is not None:
                mem.system_prompt = system_prompt
            if provider:
                mem.provider = provider
        return mem

    def load_from_store(self, conv: dict) -> SessionMemory:
        """从 DB 会话字典构建内存记忆（持久化游标置满，表示全部已落库）。"""
        mem = SessionMemory(
            conv["id"], conv.get("system_prompt"), conv.get("provider", "")
        )
        mem.messages = [
            _msg(m["role"], m["content"], m.get("model")) for m in conv.get("messages", [])
        ]
        mem.persisted_count = len(mem.messages)
        self._sessions[conv["id"]] = mem
        return mem

    def ensure(
        self, conv_id: str, store, system_prompt: Optional[str] = None, provider: str = ""
    ) -> SessionMemory:
        """确保会话在内存中存在：优先命中内存；否则从 DB 重建；否则新建。"""
        mem = self._sessions.get(conv_id)
        if mem is not None:
            mem.touch()
            if system_prompt is not None:
                mem.system_prompt = system_prompt
            if provider:
                mem.provider = provider
            return mem
        conv = store.get(conv_id) if store is not None else None
        if conv is not None:
            mem = self.load_from_store(conv)
            if system_prompt is not None:
                mem.system_prompt = system_prompt
            if provider:
                mem.provider = provider
            return mem
        return self.get_or_create(conv_id, system_prompt, provider)

    def cleanup_expired(self) -> int:
        """移除超过 TTL 未活跃的内存会话（已落库，可安全卸载）。返回清理数。"""
        now = time.monotonic()
        expired = [
            cid
            for cid, m in self._sessions.items()
            if now - m.last_active > settings.memory_ttl_seconds
        ]
        for cid in expired:
            self._sessions.pop(cid, None)
        if expired:
            log.info("memory.cleanup", cleared=len(expired))
        return len(expired)

    def stats(self) -> dict:
        return {
            "active_sessions": len(self._sessions),
            "ttl_seconds": settings.memory_ttl_seconds,
        }


# 应用级单例
memory_manager = MemoryManager()
