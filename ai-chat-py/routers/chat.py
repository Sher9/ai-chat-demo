"""在线问答路由（routers 层）：对接多个大模型供应商的流式 SSE 接口 + 会话管理。

本文件只做"参数解析 + 编排"，真正的网络调用与流式解析放在 services/chat_service.py。

本版本集成的进阶能力（对应需求）：
- #1 多模型共享历史、统一入参：``ChatRequest`` 统一用 provider 字段切换 DeepSeek/GLM；
     会话历史保存在后端记忆（内存 + MySQL），切换模型时复用同一套消息。
- #2 记忆分层：运行时短期记忆（内存，流式只读写内存，结束才落库）+ 持久化（MySQL/Redis）+ 摘要压缩。
- #3 异常中断：捕获客户端断开，停止第三方模型请求并保存已生成片段。
- #4 独立 system prompt 模块：全局默认 + 预设人设 + 单会话自定义人设。
- #5 token 计数、输出统计、单会话上下文上限、QPS/并发限流。
- #6 第三方接口熔断：连续失败自动切换备用 Key 或返回友好提示。
- #7 流式优化：SSE 预缓存块 + 节流 + 首包加速 + 断流续传。
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from core.config import settings
from core.deps import get_answer_cache, get_chat_services, get_conversation_store, get_memory_manager, get_rate_limiter
from core.exceptions import BusinessError
from core.logging import log
from core import guardrails as gr
from core import system_prompts as sp
from core.memory import SessionMemory
from core.stream_writer import StreamEmitter
from core.tokenizer import count_messages_tokens, count_tokens
from core.circuit_breaker import CircuitOpenError
from core.conversation_store import ConversationStore
from models.schemas import (
    ChatMessage,
    ChatRequest,
    ConversationCreate,
    ConversationListItem,
    ConversationOut,
    ConversationRename,
    ConversationSystemPrompt,
    MessageItem,
)
from services.cache_service import RedisAnswerCache
from services.chat_service import ChatAPIError, ChatService, KEEPALIVE, MissingAPIKeyError

router = APIRouter(prefix="/chat", tags=["chat"])


def _resolve_service(req: ChatRequest) -> ChatService:
    """根据请求里的 provider 选出对应的 ChatService 实例。"""
    provider = req.provider or settings.default_provider
    services = get_chat_services()
    svc = services.get(provider)
    if svc is None:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的模型供应商：{provider}，可用：{list(services)}",
        )
    return svc


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _sse(obj: dict) -> str:
    """把一个事件对象渲染成 SSE 行。"""
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


def _done_event(svc: ChatService, *, cached: bool, prompt_tokens: int, completion_tokens: int,
                compressed: bool, redacted: bool = False, resumed: bool = False,
                partial: bool = False) -> str:
    return _sse({
        "type": "done",
        "provider": svc.provider,
        "model": svc.model,
        "cached": cached,
        "compressed": compressed,
        "resumed": resumed,
        "partial": partial,
        "redacted": redacted,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    })


def _error_event(message: str) -> str:
    return _sse({"type": "error", "message": message})


def _sse_ping() -> str:
    """SSE 心跳注释行（以 `:` 开头）。前端/浏览器会忽略它，仅用于保持长连接活跃。"""
    return ": ping\n\n"


def _persist_slice(mem: Optional[SessionMemory], store: ConversationStore) -> None:
    """把内存记忆里尚未落库的新消息切片写入 MySQL（读写分离：流式结束才落库）。"""
    if mem is None or not mem.conv_id:
        return
    slice_msgs = mem.pending_slice()
    if not slice_msgs:
        return
    try:
        store.append_messages(mem.conv_id, slice_msgs)
        mem.mark_persisted()
    except Exception as exc:  # noqa: BLE001
        log.warning("chat.persist_failed", conv_id=mem.conv_id, error=str(exc))


def _make_summarizer(svc: ChatService):
    """构造摘要函数（需求 #2.3）。默认复用当前供应商，可用 SUMMARY_MODEL_PROVIDER 指定更便宜的模型。"""
    summary_provider = settings.summary_model_provider or svc.provider
    sum_svc = get_chat_services().get(summary_provider, svc)

    async def _sum(text: str) -> str:
        return await sum_svc.summarize(text)

    return _sum


def _guard_precheck(request: Request, req: ChatRequest, store: ConversationStore) -> str:
    """安全护栏前置校验（在把请求送进大模型之前执行）。返回 user_key。"""
    if not settings.guardrail_enabled:
        return gr.resolve_actor(request)[0]

    user_key, _ = gr.resolve_actor(request)
    user_text = req.messages[-1].content if req.messages else ""

    allowed, cnt = gr.check_rate(user_key)
    if not allowed:
        gr.audit(user_key, "rate", "blocked", "rate_exceed",
                 f"当日调用 {cnt} 超过上限 {settings.user_daily_max}", user_text)
        raise BusinessError(
            f"今日调用次数已达上限（{settings.user_daily_max}），请明日重试。",
            code="rate_limited",
        )

    res = gr.scan_input(user_text)
    if res.blocked:
        gr.audit(user_key, "input", "blocked", ",".join(res.categories),
                 "; ".join(res.reasons), user_text)
        raise BusinessError(
            "请求被安全护栏拦截：" + "; ".join(res.reasons),
            code="guardrail_blocked",
        )

    if req.conversation_id:
        conv = store.get(req.conversation_id)
        if conv:
            turns = sum(1 for m in conv.get("messages", []) if m.get("role") == "user")
            if turns >= settings.conv_max_turns:
                gr.audit(user_key, "rate", "blocked", "conv_turn_exceed",
                         f"会话轮次 {turns} 超过 {settings.conv_max_turns}", user_text)
                raise BusinessError(
                    f"该会话已达最大轮次（{settings.conv_max_turns}），请新建会话。",
                    code="conv_turn_limited",
                )
    return user_key


def _rate_check(request: Request, req: ChatRequest, rate) -> None:
    """QPS 限流（需求 #5）：单 IP + 单会话。"""
    ip = _client_ip(request)
    if not rate.allow(f"ip:{ip}", settings.qps_per_ip):
        raise BusinessError("请求过于频繁（IP 限速），请稍后再试", code="qps_limited")
    if req.conversation_id and not rate.allow(f"session:{req.conversation_id}", settings.qps_per_session):
        raise BusinessError("会话请求过于频繁（会话限速），请稍后再试", code="qps_limited")


# ============================================================
# 会话管理（持久化到 MySQL）
# ============================================================
@router.post("/conversations", response_model=ConversationOut, status_code=201)
async def conv_create(
    body: ConversationCreate,
    store: ConversationStore = Depends(get_conversation_store),
):
    """新建一个会话（可带单会话自定义 system prompt，需求 #4）。"""
    conv = store.create(title=body.title, provider=body.provider, system_prompt=body.system_prompt)
    return conv


@router.get("/conversations", response_model=list[ConversationListItem])
async def conv_list(store: ConversationStore = Depends(get_conversation_store)):
    """列出所有会话的概览（不含完整消息），按更新时间倒序。"""
    return store.list()


@router.get("/conversations/{conv_id}", response_model=ConversationOut)
async def conv_get(
    conv_id: str,
    store: ConversationStore = Depends(get_conversation_store),
):
    """取单个会话（含完整消息）。不存在 -> 404。"""
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"会话不存在：{conv_id}")
    return conv


@router.patch("/conversations/{conv_id}", response_model=ConversationOut)
async def conv_rename(
    conv_id: str,
    body: ConversationRename,
    store: ConversationStore = Depends(get_conversation_store),
):
    """重命名会话标题。"""
    conv = store.rename(conv_id, body.title)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"会话不存在：{conv_id}")
    return conv


@router.patch("/conversations/{conv_id}/system-prompt", response_model=ConversationOut)
async def conv_update_system_prompt(
    conv_id: str,
    body: ConversationSystemPrompt,
    store: ConversationStore = Depends(get_conversation_store),
):
    """更新会话级自定义 system prompt（单 Agent 人设，需求 #4）。"""
    conv = store.update_system_prompt(conv_id, body.system_prompt)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"会话不存在：{conv_id}")
    return conv


@router.delete("/conversations/{conv_id}", status_code=status.HTTP_200_OK)
async def conv_delete(
    conv_id: str,
    store: ConversationStore = Depends(get_conversation_store),
):
    """删除整个会话。"""
    ok = store.delete(conv_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"会话不存在：{conv_id}")
    return {"id": conv_id, "deleted": True}


@router.delete("/conversations/{conv_id}/messages/{index}", status_code=200)
async def conv_delete_message(
    conv_id: str,
    index: int,
    store: ConversationStore = Depends(get_conversation_store),
):
    """删除会话里下标为 index 的某条消息。越界 -> 404。"""
    conv = store.delete_message(conv_id, index)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"会话或消息不存在：{conv_id} / {index}")
    return {"id": conv_id, "deleted_index": index, "messages": conv["messages"]}


# ============================================================
# System Prompt / 记忆 辅助接口
# ============================================================
@router.get("/personas")
async def chat_personas():
    """列出预设 Agent 人设（需求 #4）。"""
    return {"personas": sp.list_personas()}


@router.get("/memory/stats")
async def chat_memory_stats(memory=Depends(get_memory_manager)):
    """查看内存记忆运行状态（活跃会话数 / TTL）。"""
    return memory.stats()


@router.get("/providers")
async def chat_providers():
    """列出当前已注册的模型供应商及其模型名与上下文窗口。"""
    services = get_chat_services()
    return {
        "default": settings.default_provider,
        "providers": [
            {"id": pid, "model": svc.model, "context_tokens": svc.context_tokens}
            for pid, svc in services.items()
        ],
    }


# ============================================================
# 问答接口
# ============================================================
@router.post("/ask/stream")
async def chat_ask_stream(
    req: ChatRequest,
    request: Request,
    svc: ChatService = Depends(_resolve_service),
    cache: RedisAnswerCache = Depends(get_answer_cache),
    memory=Depends(get_memory_manager),
    rate=Depends(get_rate_limiter),
):
    """流式问答（SSE，打字机效果）。

    集成：多模型共享历史(#1)、内存记忆+压缩(#2)、异常中断保存片段(#3)、
    system prompt 模块(#4)、token 计数/上限/QPS(#5)、熔断(#6)、流式优化+续传(#7)。
    """
    _rate_check(request, req, rate)
    store = get_conversation_store()

    # 会话存在性校验（带 conversation_id 时）
    if req.conversation_id:
        if store.get(req.conversation_id) is None:
            raise HTTPException(status_code=404, detail=f"会话不存在：{req.conversation_id}")

    # ---- 安全护栏：前置校验（命中直接 400，不送模型）----
    user_key = _guard_precheck(request, req, store)

    question = req.messages[-1].content if req.messages else ""

    # ---- 断流续传（需求 #7）：已有保存的部分/完整答案，只回推未返回片段 ----
    if req.conversation_id and req.resume_from and question:
        mem = memory.ensure(req.conversation_id, store, req.system_prompt, svc.provider)
        if mem.last_answer and len(mem.last_answer) > req.resume_from:
            return StreamingResponse(
                _resume_generator(mem, req.resume_from, svc),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

    async def sse_generator():
        # 续写模式：从已落库（或内存中）的部分答案恢复，并把它作为模型续写的前缀。
        continue_prefix = None
        if req.continue_last and req.conversation_id:
            mem = memory.ensure(req.conversation_id, store, req.system_prompt, svc.provider)
            if not (mem.messages and mem.messages[-1]["role"] == "assistant"):
                yield _error_event("没有可续写的内容")
                return
            prefix = mem.last_answer or (mem.messages[-1]["content"] if mem.messages else "")
            if not prefix:
                yield _error_event("没有可续写的内容")
                return
            # 删除 DB 中已落库的部分答案尾部消息，内存同步移除，使 user 消息成为末条且视为已落库；
            # 该部分答案稍后作为「续写前缀」喂给模型，让其在已有内容之后接着生成。
            try:
                store.delete_message(req.conversation_id, len(mem.messages) - 1)
            except Exception:  # noqa: BLE001
                log.warning("conv.delete_partial_failed", conv_id=req.conversation_id)
            mem.messages.pop()
            mem.persisted_count = len(mem.messages)
            continue_prefix = prefix
        else:
            # 内存记忆（无 conversation_id 时为 None = 无状态路径，仅走缓存）
            mem = memory.ensure(req.conversation_id, store, req.system_prompt, svc.provider) \
                if req.conversation_id else None

        # 解析 system prompt（请求自定义 > 会话人设 > 预设人设 > 全局默认），再拼安全护栏指令
        base_prompt = sp.resolve_system_prompt(
            req.system_prompt, req.persona, mem.system_prompt if mem else None
        )
        final_sys = gr.build_secure_system_prompt(base_prompt)

        # 并发安全：同一会话同时仅一路流式（需求 #2.4）
        lock_cm = mem.lock if mem is not None else contextlib.nullcontext()
        async with lock_cm:
            if mem is not None:
                if mem.streaming:
                    yield _error_event("该会话正在生成中，请稍后重试")
                    return
                mem.streaming = True
            try:
                # 追加用户消息（去重，避免前端重发历史导致重复）
                if mem is not None and question and not mem.last_is_user(question):
                    mem.add_user(question)

                # ---- 问答缓存命中：直接回放，不调用大模型（需求：相似/重复不调大模型）----
                # 续写时不走缓存（否则会回放被中断的部分答案，无法继续生成）。
                cached = await cache.get(req.conversation_id or "stateless", question) \
                    if (question and not req.continue_last) else None
                if cached is not None:
                    log.info("chat.cache_hit", provider=svc.provider)
                    if mem is not None:
                        mem.begin_assistant()
                        mem.finalize_assistant(cached, svc.model)
                        _persist_slice(mem, store)
                    yield await _emit_text(cached, settings)
                    yield _done_event(
                        svc, cached=True, compressed=False,
                        prompt_tokens=count_messages_tokens([{"role": "system", "content": final_sys},
                                                             {"role": "user", "content": question}]),
                        completion_tokens=count_tokens(cached),
                    )
                    return

                # ---- 编译上下文：严格顺序 + token 预算 + 摘要压缩（需求 #2.3 / #5）----
                if mem is not None:
                    budget = min(
                        settings.max_context_tokens,
                        settings.session_max_context_tokens,
                        max(1, svc.context_tokens - req.max_tokens - 512),
                    )
                    ctx, prompt_tokens, compressed = await mem.prepare_context(
                        final_sys, budget, settings.summary_compression_enabled,
                        settings.summary_keep_recent_turns, _make_summarizer(svc),
                    )
                    stream_messages = [ChatMessage(role=m["role"], content=m["content"]) for m in ctx]
                    # 续写：把被中断的部分答案作为「前缀」追加到上下文末尾，模型在其后接着生成。
                    if continue_prefix:
                        stream_messages = stream_messages + [ChatMessage(role="assistant", content=continue_prefix)]
                else:
                    stream_messages = req.messages
                    prompt_tokens = count_messages_tokens(
                        [{"role": m.role, "content": m.content} for m in req.messages]
                    )
                    compressed = False
                if mem is not None:
                    mem.begin_assistant()

                # ---- 流式生成（SSE 预缓存块 + 节流 + 首包加速，需求 #7）----
                emitter = StreamEmitter(
                    push_interval_ms=settings.stream_push_interval_ms,
                    min_chunk_chars=settings.stream_min_chunk_chars,
                    first_packet_fast=settings.stream_first_packet_fast,
                )
                parts: list[str] = []
                disconnect = False
                loop_n = 0
                try:
                    async for delta in svc.stream_chat(
                        messages=stream_messages,
                        system_prompt=None,  # system 已包含在 stream_messages 中
                        temperature=req.temperature,
                        max_tokens=req.max_tokens,
                        top_p=req.top_p,
                        presence_penalty=req.presence_penalty,
                        frequency_penalty=req.frequency_penalty,
                    ):
                        # 心跳哨兵：上游模型长时间无数据时由 chat_service 产出，
                        # 这里转成 SSE 注释行发出去保活，不进入答案/记忆。
                        if delta is KEEPALIVE:
                            yield _sse_ping()
                            continue
                        parts.append(delta)
                        if mem is not None:
                            mem.append_assistant(delta)
                        for sse in await emitter.feed(delta):
                            yield sse
                        loop_n += 1
                        # 周期性探测客户端是否断开，及时停止第三方模型（需求 #3）
                        if loop_n % 16 == 0 and await request.is_disconnected():
                            disconnect = True
                            break
                    if not disconnect:
                        for sse in await emitter.flush():
                            yield sse
                        # ---- 安全护栏：后置输出校验 ----
                        answer = "".join(parts)
                        out = gr.scan_output(answer)
                        if out.blocked:
                            gr.audit(user_key, "output", "blocked", ",".join(out.categories),
                                      "; ".join(out.reasons), answer)
                            yield _error_event("回答被安全策略拦截：" + "; ".join(out.reasons))
                            if mem is not None:
                                mem.finalize_assistant((continue_prefix or "") + answer, svc.model)
                                _persist_slice(mem, store)
                            return
                        safe = out.safe_text or answer
                        if mem is not None:
                            # 续写：落库/缓存的是「前缀 + 续写内容」的完整答案。
                            full = (continue_prefix or "") + safe
                            mem.finalize_assistant(full, svc.model)
                            _persist_slice(mem, store)
                            if question:
                                await cache.put(req.conversation_id, question, full)
                        else:
                            if question:
                                await cache.put("stateless", question, safe)
                        yield _done_event(
                            svc, cached=False, compressed=compressed,
                            prompt_tokens=prompt_tokens, completion_tokens=count_tokens(safe),
                            redacted=(out.action == "redacted"),
                        )
                    else:
                        # 客户端在生成中途断开：保存已生成片段（续写时为前缀 + 续写片段），停止模型
                        partial = (continue_prefix or "") + "".join(parts)
                        if mem is not None:
                            mem.finalize_assistant(partial, svc.model, partial=True)
                            _persist_slice(mem, store)
                            if question and partial:
                                await cache.put(req.conversation_id, question, partial)
                        log.info("chat.client_disconnected", saved_partial=len(partial))
                        return
                except (GeneratorExit, asyncio.CancelledError):
                    # 客户端断开触发关闭：保存片段、停止计费，不回推任何事件
                    partial = (continue_prefix or "") + "".join(parts)
                    if mem is not None:
                        mem.finalize_assistant(partial, svc.model, partial=True)
                        _persist_slice(mem, store)
                    log.info("chat.disconnected_saved", saved_partial=len(partial))
                    return
                except CircuitOpenError as exc:
                    yield _error_event(str(exc))
                except (MissingAPIKeyError, ChatAPIError) as exc:
                    log.warning("chat.stream_error", provider=svc.provider, error=str(exc))
                    yield _error_event(str(exc))
                except BusinessError as exc:
                    yield _error_event(exc.message)
                except Exception as exc:  # noqa: BLE001
                    log.exception("chat.stream_unexpected")
                    yield _error_event(f"服务内部错误：{exc}")
            finally:
                if mem is not None:
                    mem.streaming = False

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _emit_text(text: str, settings_mod) -> str:
    """把一段文本（缓存命中 / 断流续传）用 SSE 节流发射器回推。"""
    emitter = StreamEmitter(
        push_interval_ms=settings_mod.stream_push_interval_ms,
        min_chunk_chars=settings_mod.stream_min_chunk_chars,
        first_packet_fast=settings_mod.stream_first_packet_fast,
    )
    out: list[str] = []
    step = max(1, settings_mod.stream_min_chunk_chars * 4)
    for i in range(0, len(text), step):
        for sse in await emitter.feed(text[i:i + step]):
            out.append(sse)
    for sse in await emitter.flush():
        out.append(sse)
    return "".join(out)


async def _resume_generator(mem: SessionMemory, resume_from: int, svc: ChatService):
    """断流续传（需求 #7）：只回推「未返回片段」+ done。"""
    tail = mem.last_answer[resume_from:]
    if tail:
        yield await _emit_text(tail, settings)
    yield _done_event(
        svc, cached=False, compressed=mem.compressed, resumed=True, partial=mem.last_partial,
        prompt_tokens=mem.prompt_tokens, completion_tokens=mem.completion_tokens,
    )


@router.post("/ask")
async def chat_ask(
    req: ChatRequest,
    request: Request,
    svc: ChatService = Depends(_resolve_service),
    cache: RedisAnswerCache = Depends(get_answer_cache),
    memory=Depends(get_memory_manager),
    rate=Depends(get_rate_limiter),
):
    """非流式问答：等模型全部生成完，返回完整 JSON（含 token 用量）。"""
    _rate_check(request, req, rate)
    store = get_conversation_store()
    if req.conversation_id and store.get(req.conversation_id) is None:
        raise HTTPException(status_code=404, detail=f"会话不存在：{req.conversation_id}")

    user_key = _guard_precheck(request, req, store)
    question = req.messages[-1].content if req.messages else ""

    mem = memory.ensure(req.conversation_id, store, req.system_prompt, svc.provider) \
        if req.conversation_id else None
    base_prompt = sp.resolve_system_prompt(
        req.system_prompt, req.persona, mem.system_prompt if mem else None
    )
    final_sys = gr.build_secure_system_prompt(base_prompt)

    # 缓存命中
    cached = await cache.get(req.conversation_id or "stateless", question) if question else None
    if cached is not None:
        log.info("chat.cache_hit", provider=svc.provider)
        if mem is not None:
            if not mem.last_is_user(question):
                mem.add_user(question)
            mem.begin_assistant()
            mem.finalize_assistant(cached, svc.model)
            _persist_slice(mem, store)
        return {
            "provider": svc.provider, "model": svc.model, "answer": cached,
            "finish_reason": "cache_hit", "cached": True,
            "usage": {"prompt_tokens": 0, "completion_tokens": count_tokens(cached),
                      "total_tokens": count_tokens(cached)},
        }

    # 编译上下文
    if mem is not None:
        budget = min(settings.max_context_tokens, settings.session_max_context_tokens,
                     max(1, svc.context_tokens - req.max_tokens - 512))
        ctx, prompt_tokens, compressed = await mem.prepare_context(
            final_sys, budget, settings.summary_compression_enabled,
            settings.summary_keep_recent_turns, _make_summarizer(svc),
        )
        stream_messages = [ChatMessage(role=m["role"], content=m["content"]) for m in ctx]
    else:
        stream_messages = req.messages
        prompt_tokens = count_messages_tokens([{"role": m.role, "content": m.content} for m in req.messages])
        compressed = False

    if mem is not None and question and not mem.last_is_user(question):
        mem.add_user(question)
        mem.begin_assistant()

    parts: list[str] = []
    try:
        async for delta in svc.stream_chat(
            messages=stream_messages, system_prompt=None,
            temperature=req.temperature, max_tokens=req.max_tokens,
            top_p=req.top_p, presence_penalty=req.presence_penalty,
            frequency_penalty=req.frequency_penalty,
        ):
            # 非流式接口同样会收到心跳哨兵，必须跳过，否则对象无法 join 进答案。
            if delta is KEEPALIVE:
                continue
            parts.append(delta)
            if mem is not None:
                mem.append_assistant(delta)
    except CircuitOpenError as exc:
        raise BusinessError(str(exc), code="circuit_open")
    except (MissingAPIKeyError, ChatAPIError) as exc:
        log.warning("chat.ask_error", provider=svc.provider, error=str(exc))
        raise HTTPException(status_code=502, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        log.exception("chat.ask_unexpected")
        raise HTTPException(status_code=500, detail=f"服务内部错误：{exc}")

    answer = "".join(parts)
    out = gr.scan_output(answer)
    if out.blocked:
        gr.audit(user_key, "output", "blocked", ",".join(out.categories),
                 "; ".join(out.reasons), answer)
        raise BusinessError("回答被安全策略拦截：" + "; ".join(out.reasons), code="guardrail_blocked")
    safe = out.safe_text or answer
    warning = "; ".join(out.reasons) if out.action == "redacted" else None
    if mem is not None:
        mem.finalize_assistant(safe, svc.model)
        _persist_slice(mem, store)
        if question:
            await cache.put(req.conversation_id, question, safe)
    else:
        if question:
            await cache.put("stateless", question, safe)

    return {
        "provider": svc.provider, "model": svc.model, "answer": safe,
        "finish_reason": "stop", "cached": False, "compressed": compressed,
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": count_tokens(safe),
                  "total_tokens": prompt_tokens + count_tokens(safe)},
        **({"warning": warning} if warning else {}),
    }
