"""WebSocket 路由（routers 层）：实时对话，服务端用大模型流式把回答逐 token 发回。

本版本与 HTTP 流式接口对齐，复用同一套能力：
- 多供应商（DeepSeek / GLM，按消息里的 provider 切换，统一入参，需求 #1）；
- 内存记忆 + 持久化 + 摘要压缩（需求 #2）；
- 断流停止：客户端中途断开立即停第三方模型请求、保存片段（需求 #3）；
- system prompt 模块（需求 #4）；
- token 统计（需求 #5）；
- 第三方接口熔断（需求 #6）；
- 流式节流（需求 #7）。
"""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from core.config import settings
from core.deps import get_answer_cache, get_chat_services, get_conversation_store, get_memory_manager
from core.logging import log
from core import guardrails as gr
from core import system_prompts as sp
from core.memory import SessionMemory
from core.stream_writer import StreamEmitter
from core.tokenizer import count_messages_tokens, count_tokens
from core.circuit_breaker import CircuitOpenError
from services.cache_service import RedisAnswerCache
from services.chat_service import ChatAPIError, ChatService, MissingAPIKeyError
from models.schemas import ChatMessage

router = APIRouter(tags=["ws"])


def _make_summarizer(svc: ChatService):
    summary_provider = settings.summary_model_provider or svc.provider
    sum_svc = get_chat_services().get(summary_provider, svc)

    async def _sum(text: str) -> str:
        return await sum_svc.summarize(text)

    return _sum


def _persist_slice(mem: Optional[SessionMemory], store) -> None:
    if mem is None or not mem.conv_id:
        return
    slice_msgs = mem.pending_slice()
    if not slice_msgs:
        return
    try:
        store.append_messages(mem.conv_id, slice_msgs)
        mem.mark_persisted()
    except Exception as exc:  # noqa: BLE001
        log.warning("ws.persist_failed", conv_id=mem.conv_id, error=str(exc))


def _sse_content(sse_line: str) -> str:
    """从 SSE 行里取出 delta content（用于把节流发射器的输出转发到 WebSocket）。"""
    try:
        return json.loads(sse_line[len("data: "):])["content"]
    except Exception:  # noqa: BLE001
        return ""


@router.websocket("/ws/chat")
async def ws_chat(ws: WebSocket, cache: RedisAnswerCache = Depends(get_answer_cache)):
    """WebSocket 聊天端点。"""
    await ws.accept()
    log.info("ws.connect")
    services = get_chat_services()
    svc_default = services.get(settings.default_provider, next(iter(services.values())))
    memory = get_memory_manager()
    store = get_conversation_store()

    try:
        while True:
            raw = await ws.receive_text()
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                data = {"text": raw}
            text = (data.get("text") or "").strip()
            provider = data.get("provider") or settings.default_provider
            conv_id = data.get("conversation_id") or ""
            persona = data.get("persona")
            custom_sp = data.get("system_prompt")

            if not text:
                await ws.send_json({"type": "error", "message": "消息为空"})
                continue

            svc = services.get(provider, svc_default)

            # 缓存命中：相同/相似问题直接回放，不调用大模型
            cached = await cache.get(conv_id or "ws", text) if text else None
            if cached is not None:
                await ws.send_json({"type": "cached"})
                await _ws_send_text(ws, cached)
                continue

            # 前置护栏：输入校验（命中直接拦截）
            res = gr.scan_input(text)
            if res.blocked:
                await ws.send_json({"type": "error", "message": "请求被安全护栏拦截：" + "; ".join(res.reasons)})
                continue

            mem = memory.ensure(conv_id, store, custom_sp, svc.provider) if conv_id else None
            base = sp.resolve_system_prompt(custom_sp, persona, mem.system_prompt if mem else None)
            final_sys = gr.build_secure_system_prompt(base)
            if mem is not None and not mem.last_is_user(text):
                mem.add_user(text)
            if mem is not None:
                budget = min(settings.max_context_tokens, settings.session_max_context_tokens,
                             max(1, svc.context_tokens - 2048 - 512))
                ctx, prompt_tokens, compressed = await mem.prepare_context(
                    final_sys, budget, settings.summary_compression_enabled,
                    settings.summary_keep_recent_turns, _make_summarizer(svc),
                )
                stream_messages = [ChatMessage(role=m["role"], content=m["content"]) for m in ctx]
            else:
                stream_messages = [ChatMessage(role="user", content=text)]
                prompt_tokens = count_tokens(text)
                compressed = False
            if mem is not None:
                mem.begin_assistant()

            emitter = StreamEmitter(
                push_interval_ms=settings.stream_push_interval_ms,
                min_chunk_chars=settings.stream_min_chunk_chars,
                first_packet_fast=settings.stream_first_packet_fast,
            )
            parts: list[str] = []
            try:
                async for delta in svc.stream_chat(
                    messages=stream_messages, system_prompt=None,
                    temperature=0.7, max_tokens=2048,
                ):
                    parts.append(delta)
                    if mem is not None:
                        mem.append_assistant(delta)
                    for sse in await emitter.feed(delta):
                        await ws.send_json({"type": "delta", "content": _sse_content(sse)})
                for sse in await emitter.flush():
                    await ws.send_json({"type": "delta", "content": _sse_content(sse)})

                answer = "".join(parts)
                out = gr.scan_output(answer)
                safe = out.safe_text or answer
                if mem is not None:
                    mem.finalize_assistant(safe, svc.model)
                    _persist_slice(mem, store)
                    await cache.put(conv_id, text, safe)
                else:
                    await cache.put("ws", text, safe)
                await ws.send_json({
                    "type": "done", "provider": svc.provider, "model": svc.model,
                    "compressed": compressed,
                    "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": count_tokens(safe),
                              "total_tokens": prompt_tokens + count_tokens(safe)},
                })
            except WebSocketDisconnect:
                # 客户端中途断开：保存已生成片段，停止第三方模型请求
                partial = "".join(parts)
                if mem is not None:
                    mem.finalize_assistant(partial, svc.model, partial=True)
                    _persist_slice(mem, store)
                log.info("ws.disconnect_midgen", saved_partial=len(partial))
                return
            except CircuitOpenError as exc:
                await ws.send_json({"type": "error", "message": str(exc)})
            except (MissingAPIKeyError, ChatAPIError) as exc:
                await ws.send_json({"type": "error", "message": str(exc)})
            except Exception as exc:  # noqa: BLE001
                await ws.send_json({"type": "error", "message": f"服务内部错误：{exc}"})
    except WebSocketDisconnect:
        log.info("ws.disconnect")


async def _ws_send_text(ws: WebSocket, text: str) -> None:
    """把一段文本（缓存命中）分块作为 delta 推给客户端。"""
    emitter = StreamEmitter(
        push_interval_ms=settings.stream_push_interval_ms,
        min_chunk_chars=settings.stream_min_chunk_chars,
        first_packet_fast=settings.stream_first_packet_fast,
    )
    step = max(1, settings.stream_min_chunk_chars * 4)
    for i in range(0, len(text), step):
        for sse in await emitter.feed(text[i:i + step]):
            await ws.send_json({"type": "delta", "content": _sse_content(sse)})
    for sse in await emitter.flush():
        await ws.send_json({"type": "delta", "content": _sse_content(sse)})
