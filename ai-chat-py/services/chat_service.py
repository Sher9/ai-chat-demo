"""在线问答通用服务（services 层）—— 对接任意「OpenAI 兼容协议」的大模型流式接口。

为什么叫"通用"？
- DeepSeek、智谱 GLM（以及 GPT/Qwen/文心 等）都提供了 OpenAI 兼容的
  `/chat/completions` 接口：同样的请求体格式、同样的 SSE 流式返回、同样的
  `data: {...}` / `data: [DONE]` 协议。
- 因此我们把"与具体厂商无关"的流式调用逻辑抽到本文件，做成 `ChatService`；
  不同厂商只是 base_url / model / api_key 不同，由配置层（core/config）注入。
- 新增一个厂商 = 在 config 加一段配置 + 在 core/deps 的 chat_services 注册一行，
  业务代码（本文件、路由层）完全不用改。

本文件集成的进阶能力：
- 需求 #6（熔断）：每个供应商持有一组 Key（主 + 备用）。`KeyCircuitBreaker` 在「连续失败达到阈值」
  时熔断某个 Key，下次自动切换到健康 Key；全部熔断则抛 `CircuitOpenError` 由路由转成友好提示。
- 需求 #2.3（摘要压缩）：`summarize()` 用模型把长历史压成要点，供记忆层做上下文压缩。
- 需求 #3（异常中断）：流式生成器在客户端断开（外层 `aclose`）时会自然退出 `async with client.stream`，
  从而关闭与第三方的连接、停止计费（路由层负责捕获并保存已生成片段）。
- 统一的网络层短重试（手动指数退避，仅对连接级错误），与熔断互补。
"""
from __future__ import annotations

import asyncio
import json
from typing import AsyncGenerator, List, Optional, Union

import httpx

from core.config import settings
from core.logging import log
from core.circuit_breaker import SERVICE_UNAVAILABLE_MSG, CircuitOpenError, KeyCircuitBreaker
from models.schemas import ChatMessage

# 仅对"网络/连接层"异常做重试；API 返回的 4xx/5xx 业务错误不重试（避免无意义放大错误）。
_RETRYABLE = (httpx.TransportError, httpx.TimeoutException)
_MAX_RETRIES = 3


class _KeepAlive:
    """心跳哨兵（单例）。

    _raw_stream 在「上游模型超过心跳间隔仍无任何字节」时产出它，用于驱动 SSE 心跳保活。
    设计成非字符串对象：既不会被当作文本拼进答案（避免污染摘要/非流式输出），
    又能让 SSE 路由用 `is` 精确识别、单独转成 `: ping` 注释行。
    """

    _inst: "Optional[_KeepAlive]" = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst


# 全局唯一心跳哨兵实例（SSE 路由与 chat_service 共用，便于 `is` 判等）。
KEEPALIVE = _KeepAlive()

# 后台读取协程用于通知「流已结束」的哨兵（模块级单例）。
_STREAM_END = object()


async def _stream_reader(resp, q: "asyncio.Queue") -> None:
    """后台读取协程：持续把上游字节流逐块放进队列；结束或异常时放入哨兵。

    与「主循环 wait_for 底层读」不同，读动作放在独立协程里，主循环只 wait_for 队列。
    这样超时时只触发 SSE 心跳、绝不取消底层读，避免慢分块被反复丢弃造成死循环。
    """

    try:
        async for chunk in resp.aiter_raw():
            await q.put(chunk)
    except Exception as exc:  # noqa: BLE001
        await q.put(("_exc_", exc))
    finally:
        await q.put(_STREAM_END)


class ChatService:
    """封装对某一个「OpenAI 兼容」大模型服务的流式问答。

    一个实例对应一个供应商（如 deepseek / glm）。多供应商通过在本类基础上
    传入不同 base_url/model/api_key(s) 来构造多个实例，由 core/deps.chat_services 统一管理。
    """

    def __init__(
        self,
        provider: str,                 # 供应商标识：deepseek / glm（用于日志与默认人设）
        api_key: str,
        base_url: str,
        model: str,
        api_keys: Optional[List[str]] = None,   # 主 + 备用 Key 列表（熔断切换用）
        breaker: Optional[KeyCircuitBreaker] = None,
        context_tokens: int = 64000,
        default_system_prompt: str | None = None,
    ) -> None:
        self.provider = provider
        self.api_key = api_key
        self.api_keys = api_keys or ([api_key] if api_key else [])
        self.base_url = base_url
        self.model = model
        self.breaker = breaker
        self.context_tokens = context_tokens
        # 该供应商的默认 system 提示词（缺省用全局默认；可按供应商覆盖）。
        self.default_system_prompt = default_system_prompt or settings.system_prompt
        # OpenAI 兼容的 chat/completions 端点。
        self.chat_endpoint = f"{self.base_url.rstrip('/')}/chat/completions"

    @property
    def has_backup(self) -> bool:
        """是否存在备用 Key：至少 2 个互不相同的非空 Key。无备用 Key 时失败直接转友好提示。"""
        distinct = {k for k in self.api_keys if k}
        return len(distinct) >= 2

    # ------------------------------------------------------------------
    # 1) 把业务层的 ChatMessage 列表转换成模型要求的 messages 格式
    # ------------------------------------------------------------------
    def _build_messages(
        self, messages: List[ChatMessage], system_prompt: str
    ) -> List[dict]:
        """构造最终发给模型的 messages。

        - 如果提供了 system_prompt，且 messages 里没有 role=system 的消息，则自动补一条 system。
        - 这样前端即使不传 system，也能用后端默认的 system_prompt 充当人设。
        """
        has_system = any(m.role == "system" for m in messages)
        out: List[dict] = []
        if system_prompt and not has_system:
            out.append({"role": "system", "content": system_prompt})
        for m in messages:
            out.append({"role": m.role, "content": m.content})
        return out

    # ------------------------------------------------------------------
    # 2) 底层流式调用（手动网络重试 + httpx 流解析）
    # ------------------------------------------------------------------
    async def _raw_stream(
        self,
        api_key: str,
        messages: List[dict],
        temperature: float,
        max_tokens: int,
        top_p: float,
        presence_penalty: float,
        frequency_penalty: float,
        max_retries: int = _MAX_RETRIES,
        keepalive_sec: float = settings.stream_keepalive_sec,
    ) -> AsyncGenerator[Union[str, _KeepAlive], None]:
        """真正发起一次 SSE 流式请求，逐块 yield 文本增量。

        仅对连接层异常做有限次退避重试；API 业务错误直接抛出（不重试）。
        - 有备用 Key：保留底层短重试（max_retries=_MAX_RETRIES），弥补瞬时抖动。
        - 无备用 Key：调用方传入 max_retries=0，首次失败即失败（避免对同一挂掉的 Key 反复重试烧 token）。
        - keepalive_sec>0 时：上游超过该秒数未发任何字节则 yield 一个 KEEPALIVE 哨兵（驱动 SSE 心跳保活）。
        """
        if not api_key:
            raise MissingAPIKeyError(
                f"未配置 {self.provider} 的 API Key。请在 core/config.py / .env 设置 "
                f"对应的环境变量（参考 .env.example）。"
            )

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "top_p": top_p,
            "presence_penalty": presence_penalty,
            "frequency_penalty": frequency_penalty,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

        last_exc: Optional[Exception] = None
        # max_retries 表示「额外重试次数」；首次请求始终执行（至少 1 次），
        # 所以无备用 Key 传 1 = 发 1 次、不重试；有备用 Key 传 _MAX_RETRIES = 发 1 次 + 重试多次。
        for attempt in range(max(1, max_retries)):
            try:
                # 使用 httpx 异步客户端；读超时放宽到 300s，避免超长回答被中途掐断。
                async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
                    async with client.stream(
                        "POST", self.chat_endpoint, json=payload, headers=headers
                    ) as resp:
                        if resp.status_code != 200:
                            body = await resp.aread()
                            log.error(
                                "chat.http_error",
                                provider=self.provider,
                                status=resp.status_code,
                                body=body[:500].decode("utf-8", "ignore"),
                            )
                            raise ChatAPIError(
                                f"{self.provider} 接口返回错误（HTTP {resp.status_code}）："
                                f"{body[:200].decode('utf-8', 'ignore')}"
                            )
                        # 字节级流式读取 + 空闲心跳检测（后台读取协程 + 队列，避免取消底层读丢数据）：
                        # 后台协程持续读字节放进队列；主循环用 wait_for 等队列，
                        # 若「keepalive_sec 秒内没读到任何字节」就 yield KEEPALIVE 哨兵（SSE 心跳），
                        # 防止中间代理/网关因连接空闲超时而掐断长回答。
                        buf = b""
                        q: asyncio.Queue = asyncio.Queue()
                        read_task = asyncio.create_task(_stream_reader(resp, q))
                        try:
                            while True:
                                if keepalive_sec and keepalive_sec > 0:
                                    try:
                                        item = await asyncio.wait_for(q.get(), timeout=keepalive_sec)
                                    except asyncio.TimeoutError:
                                        yield KEEPALIVE
                                        continue
                                else:
                                    item = await q.get()
                                if item is _STREAM_END:
                                    break
                                if isinstance(item, tuple) and item[0] == "_exc_":
                                    raise item[1]
                                # item 为 bytes 分块
                                buf += item
                                while b"\n" in buf:
                                    line_bytes, buf = buf.split(b"\n", 1)
                                    line = line_bytes.decode("utf-8", "ignore")
                                    if not line or not line.startswith("data:"):
                                        continue
                                    data = line[len("data:"):].strip()
                                    if data == "[DONE]":
                                        return
                                    try:
                                        chunk_obj = json.loads(data)
                                    except json.JSONDecodeError:
                                        continue
                                    try:
                                        delta = chunk_obj["choices"][0]["delta"].get("content")
                                    except (KeyError, IndexError, TypeError):
                                        delta = None
                                    if delta:
                                        yield delta
                        finally:
                            read_task.cancel()
                return  # 成功走完整个流
            except _RETRYABLE as exc:
                last_exc = exc
                log.warning("chat.retry", provider=self.provider, attempt=attempt + 1, error=str(exc))
                await asyncio.sleep(min(2 ** attempt * 0.2, 1))
                continue
        # 重试耗尽：统一转成 ChatAPIError（便于上层熔断/友好提示捕获），不把底层传输异常直接抛出。
        if last_exc is not None:
            raise ChatAPIError(f"{self.provider} 接口连接失败（重试耗尽）：{last_exc}")
        raise ChatAPIError(f"{self.provider} 流式请求失败（重试耗尽）")

    # ------------------------------------------------------------------
    # 3) 对外流式问答（叠加熔断：选 Key / 成功清零 / 失败记熔断）
    # ------------------------------------------------------------------
    async def stream_chat(
        self,
        messages: List[ChatMessage],
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        top_p: float = 1.0,
        presence_penalty: float = 0.0,
        frequency_penalty: float = 0.0,
    ) -> AsyncGenerator[Union[str, _KeepAlive], None]:
        """流式问答（核心方法）。Yields 模型每次返回的"增量文本片段"。

        熔断策略（需求 #6）：
        - 有备用 Key：底层短重试 + 连续失败达到阈值后熔断该 Key，下次自动切到健康 Key。
        - 无备用 Key：首次失败即直接返回友好提示（不重试、不无限重试、不烧 token）。
        """
        key = ""
        has_backup = self.has_backup
        if self.breaker is not None:
            # 选一个健康 Key；全部熔断则抛 CircuitOpenError -> 路由转友好提示。
            key = await self.breaker.acquire()
        built = self._build_messages(messages, system_prompt or self.default_system_prompt)
        try:
            async for delta in self._raw_stream(
                key, built, temperature, max_tokens, top_p, presence_penalty, frequency_penalty,
                # 无备用 Key：fail-fast，仅发 1 次请求、失败即失败，不反复重试同一个 Key。
                max_retries=(1 if not has_backup else _MAX_RETRIES),
            ):
                yield delta
        except (MissingAPIKeyError, ChatAPIError, CircuitOpenError) as exc:
            if self.breaker is not None and key:
                # 记录失败（无备用 Key 时 failure() 会立即熔断该 Key）。
                self.breaker.failure(key)
            # 无备用 Key：模型接口异常直接转友好提示，不暴露原始报错、不无限重试。
            # 但把真实异常打到后端日志，便于排查根因（401/404/连接失败等）。
            if isinstance(exc, ChatAPIError) and not has_backup:
                log.warning("chat.unavailable", provider=self.provider, error=str(exc))
                raise CircuitOpenError(SERVICE_UNAVAILABLE_MSG)
            raise
        else:
            if self.breaker is not None and key:
                self.breaker.success(key)

    # ------------------------------------------------------------------
    # 4) 摘要压缩（需求 #2.3）：用模型把长文本压成要点
    # ------------------------------------------------------------------
    async def summarize(self, text: str) -> str:
        """用当前模型把一段历史文本压缩为要点摘要；失败/无 Key 返回空串（由记忆层退化截断）。"""
        if not self.api_keys:
            return ""
        primary = self.api_keys[0]
        if not primary:
            return ""
        try:
            parts: List[str] = []
            async for delta in self._raw_stream(
                primary,
                [
                    {
                        "role": "user",
                        "content": (
                            "请用 Markdown 要点清单摘要以下内容，保留关键事实、数字、结论与待办，"
                            "删除冗余与客套，不要额外解释：\n\n" + text
                        ),
                    }
                ],
                "你是一名严谨的摘要助手，只输出摘要本身。",
                temperature=0.2,
                max_tokens=1024,
                top_p=1.0,
                presence_penalty=0.0,
                frequency_penalty=0.0,
                # 无备用 Key：摘要调用也 fail-fast，仅发 1 次、不重试，避免对同一挂掉的 Key 反复重试。
                max_retries=(1 if not self.has_backup else _MAX_RETRIES),
                # 摘要是非 SSE 调用，不需要心跳保活（也不会消费 KEEPALIVE），关闭以免无意义产出。
                keepalive_sec=0,
            ):
                # 心跳哨兵不是文本，不能拼进摘要；直接跳过（等价于把它当空白增量）。
                if delta is KEEPALIVE:
                    continue
                parts.append(delta)
            return "".join(parts).strip()
        except Exception as exc:  # noqa: BLE001
            log.warning("chat.summarize_failed", provider=self.provider, error=str(exc))
            return ""


class MissingAPIKeyError(RuntimeError):
    """未配置 API Key 时抛出（运行时错误，便于上层转成友好响应）。"""


class ChatAPIError(RuntimeError):
    """模型接口返回非预期结果时抛出。"""
