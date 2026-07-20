"""依赖注入（Dependency Injection）模块（core 层）。

FastAPI 的 Depends 机制：路由函数声明某个参数 = Depends(某个可调用对象)，
框架会在处理请求时自动调用它并把结果注入。这带来三个好处：
1. 解耦：路由不直接 new 对象，而是由"依赖工厂"提供，便于替换/测试（如测试时换成 mock 仓储）。
2. 复用/共享：有状态的对象（仓储、服务）我们以"单例"形式放在这里，多个请求共享同一份（例如任务进度、已创建商品）。
3. 横切逻辑：鉴权这类逻辑也可以写成依赖（get_current_user），在路由执行前先跑，失败直接抛异常。

本模块分两部分：
- 服务/仓储的依赖工厂（返回应用级单例）。
- 当前用户依赖 get_current_user（演示"鉴权依赖"）。
"""
from __future__ import annotations

from fastapi import Request

from core.config import settings
from core.exceptions import UnauthorizedError
from core.logging import log
from repositories.item_repo import ItemRepository
from services.cache_service import RedisAnswerCache
from services.chat_service import ChatService
from services.llm_service import LLMService
from services.task_service import TaskService
from core.conversation_store import ConversationStore, conversation_store
from core.memory import memory_manager
from core.ratelimit import rate_limiter
from core.circuit_breaker import KeyCircuitBreaker

# Redis 客户端为可选依赖：包未安装或配置关闭时，缓存自动降级为"不命中"。
try:
    import redis.asyncio as aioredis
    _REDIS_AVAILABLE = True
except ImportError:  # pragma: no cover - redis 未安装时仍可运行（仅关闭缓存）
    aioredis = None
    _REDIS_AVAILABLE = False


# ---- 应用级单例（模块加载时创建一次，整个进程共享）----
# 为什么是单例？因为仓储/任务服务需要"跨请求保留状态"：
#   - 商品仓储要在多次 POST/GET 之间记住已创建的商品；
#   - 任务服务要让"后台任务跑进度的同时，另一个 GET 请求能查到进度"。
# 如果每次请求都 new 一个，状态就丢了。所以在这里只 new 一次，全局复用。
_item_repo = ItemRepository()
_llm_service = LLMService(failure_rate=settings.llm_failure_rate)
_task_service = TaskService()

# Redis 客户端：lazy 连接（创建对象不立即建连），运行时连不通会被缓存层捕获并降级。
_redis_client = None
if settings.redis_enabled and _REDIS_AVAILABLE:
    _redis_client = aioredis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=settings.redis_db,
        password=settings.redis_password or None,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
    )
# 问答缓存单例（基于 Redis；Redis 不可用时内部自动"不命中"）。
_answer_cache = RedisAnswerCache(_redis_client)

# 在线问答多供应商注册表：provider 名 -> ChatService 实例。
# 每个供应商都是 OpenAI 兼容协议，区别只是 base_url / model / api_key(s)（来自 core/config）。
# 新增供应商：在 core/config 加配置段 + 在这里加一行即可。
# 每个供应商自带一组 Key 与对应的熔断器（连续失败自动切换备用 Key / 熔断，需求 #6）。
def _make_breaker(keys: list[str]) -> KeyCircuitBreaker:
    return KeyCircuitBreaker(
        keys=keys or [""],
        failure_threshold=settings.cb_failure_threshold,
        cooldown=settings.cb_cooldown_seconds,
    )


_chat_services: dict[str, ChatService] = {
    "deepseek": ChatService(
        provider="deepseek",
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        model=settings.deepseek_model,
        api_keys=settings.deepseek_api_keys,
        breaker=_make_breaker(settings.deepseek_api_keys),
        context_tokens=settings.deepseek_context_tokens,
    ),
    "glm": ChatService(
        provider="glm",
        api_key=settings.glm_api_key,
        base_url=settings.glm_base_url,
        model=settings.glm_model,
        api_keys=settings.glm_api_keys,
        breaker=_make_breaker(settings.glm_api_keys),
        context_tokens=settings.glm_context_tokens,
    ),
}


def get_item_repo() -> ItemRepository:
    """返回商品仓储单例。"""
    return _item_repo


def get_llm_service() -> LLMService:
    """返回 LLM 服务单例。"""
    return _llm_service


def get_chat_services() -> dict[str, ChatService]:
    """返回在线问答供应商注册表（provider -> ChatService 实例）。"""
    return _chat_services


def get_answer_cache() -> RedisAnswerCache:
    """返回问答缓存（基于 Redis）。Redis 不可用时退化为"不缓存"，不阻断主流程。"""
    return _answer_cache


def get_conversation_store() -> ConversationStore:
    """返回会话存储单例（会话持久化，无数据库场景）。"""
    return conversation_store


def get_memory_manager():
    """返回会话运行时记忆管理器单例（内存短期记忆 + 压缩 + 续传，需求 #1/#2/#3/#7）。"""
    return memory_manager


def get_rate_limiter():
    """返回内存 QPS / 并发限流器单例（需求 #5）。"""
    return rate_limiter


def get_chat_service(provider: str) -> ChatService:
    """按 provider 名取对应的 ChatService 实例；不存在则抛 ValueError。"""
    svc = _chat_services.get(provider)
    if svc is None:
        raise ValueError(
            f"不支持的模型供应商：{provider}，可用：{list(_chat_services)}"
        )
    return svc


def get_task_service() -> TaskService:
    """返回任务服务单例（内部用 dict 记录任务进度，需要跨请求共享）。"""
    return _task_service


# ---- 当前用户（演示"鉴权依赖注入"）----
class User:
    """简单的当前用户模型（演示用）。真实项目可用 pydantic 模型或 ORM 用户对象。"""

    def __init__(self, user_id: str, name: str, roles: list[str]):
        self.id = user_id
        self.name = name
        self.roles = roles


def get_current_user(request: Request) -> User:
    """鉴权依赖：从请求头取 x-user-id，取不到就抛 401。

    用法：路由函数声明 `user: User = Depends(get_current_user)`，
    FastAPI 会先调用本函数；若抛出 UnauthorizedError，会被全局异常处理器转成 401 JSON。
    """
    user_id = request.headers.get("x-user-id")
    if not user_id:
        # 没有身份标识 -> 统一业务异常 -> 自动变成 401 响应
        raise UnauthorizedError("缺少 x-user-id 请求头（演示用鉴权）")
    log.info("auth.ok", user_id=user_id)
    # 简单起见，直接用请求头里的 id 拼一个 User 返回（真实项目应查数据库/缓存）
    return User(user_id, f"user-{user_id}", ["user"])
