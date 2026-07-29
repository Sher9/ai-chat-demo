"""数据模型层（models 层）。

为什么所有请求/响应都用 pydantic 定义？
1. 自动校验：FastAPI 把请求体反序列化成这些模型时，会自动校验类型、必填、取值范围，
   校验失败直接返回 422，业务代码里不用手写一堆 if 判断。
2. 自动序列化：返回这些模型时，FastAPI 自动转成 JSON，并保证字段类型正确。
3. 自动文档：这些模型会直接出现在 Swagger 文档里，前端一看就知道要传什么。
4. 单一事实来源：接口契约集中在此，改一处即可。

本项目数据全是 mock，但模型定义方式完全对标真实项目。
"""
from __future__ import annotations

from pydantic import BaseModel, Field, HttpUrl


# ---------------- 抓取（fetch）----------------
class FetchRequest(BaseModel):
    """抓取单个 URL 的请求体。"""
    # HttpUrl 类型：pydantic 会校验是不是合法 URL，并自动补全 scheme（如缺 https）。
    url: HttpUrl
    # 超时时间（秒）。Field 设置默认 5 秒、必须大于 0 且不超过 30。
    # gt=0：防止传 0 或负数导致请求立即失败或无限等待；le=30：防止过大拖垮服务。
    timeout: float = Field(default=5.0, gt=0, le=30)


class FetchResult(BaseModel):
    """单次抓取的结果（也是接口响应体）。"""
    url: str              # 实际抓取的地址
    client: str           # 使用的客户端：httpx / requests（标记来源，便于排查）
    status_code: int      # HTTP 状态码
    bytes: int            # 响应体字节数
    elapsed_ms: float     # 本次请求耗时（毫秒）


class BatchFetchRequest(BaseModel):
    """批量抓取请求体。"""
    # 一组 URL，限制 1~10 个：min_length=1 保证非空，max_length=10 防止一次刷太多拖垮服务。
    urls: list[HttpUrl] = Field(..., min_length=1, max_length=10)
    timeout: float = Field(default=5.0, gt=0, le=30)


class BatchFetchResult(BaseModel):
    """批量抓取汇总结果。"""
    total: int                 # 总 URL 数
    success: int               # 成功数
    failed: int                # 失败数
    results: list[FetchResult] # 成功的明细
    elapsed_ms: float          # 整体耗时（并发下约等于最慢那一个）


# ---------------- 商品（item）----------------
class Item(BaseModel):
    """商品模型（同时用作请求体与基础响应体）。"""
    # id 必须 > 0，防止 0/负数这种无意义主键
    id: int = Field(..., gt=0)
    # 名称必填，长度 1~100
    name: str = Field(..., min_length=1, max_length=100)
    # 价格必须 > 0
    price: float = Field(..., gt=0)
    # 标签列表，默认空列表（default_factory 避免共享可变默认值的内存陷阱）
    tags: list[str] = Field(default_factory=list)


class ItemCreated(Item):
    """创建商品后的响应模型，目前与 Item 完全一致。

    单独建一个类的好处：未来响应可能需要额外字段（如 created_at、owner），
    只需在这里加字段，而不用改请求模型 Item（请求/响应分离是好习惯）。
    """
    pass


# ---------------- 后台任务（task）----------------
class TaskInfo(BaseModel):
    """后台任务的状态快照（供轮询接口返回）。"""
    task_id: str
    name: str
    status: str            # pending / running / done
    progress: int = 0      # 进度百分比 0~100
    result: str | None = None  # 完成后的结果描述


# ---------------- 在线问答（chat / DeepSeek）----------------
class ChatMessage(BaseModel):
    """单条对话消息。

    角色（role）约定（OpenAI / DeepSeek 兼容）：
    - system：系统提示词，定义 AI 人设（通常只在第一条）。
    - user：用户提问。
    - assistant：AI 历史回答（多轮对话时回传，维持上下文）。
    """
    role: str = Field(..., description="角色：system / user / assistant")
    content: str = Field(..., min_length=1, description="消息内容")


class ChatRequest(BaseModel):
    """/chat/ask/stream 的请求体（SSE 流式问答）。

    设计取舍：
    - messages 是"完整对话历史"（含本轮用户提问），后端不再维护会话状态（无状态服务）。
      这样前端可以自己管理多轮上下文，后端只负责把这一串消息发给模型。
    - provider 选择使用哪个大模型供应商（deepseek / glm ...），不传则用后端 default_provider。
    - conversation_id 可选：带上后，本轮问答（用户提问 + AI 回答）会持久化到对应会话，
      实现"历史会话/多轮记忆"（无数据库，落本地 JSON）。
    - 控制参数全部可选：不传则用后端默认值（见 core/config）。
    """
    messages: list[ChatMessage] = Field(..., min_length=1, description="对话消息列表（含本轮提问）")
    provider: str = Field(default="", description="模型供应商：deepseek / glm。留空则用后端 default_provider。切换模型时复用同一会话历史（需求 #1）。")
    conversation_id: str = Field(default="", description="会话 ID：带上则把问答写入该会话（历史记录）。留空表示不持久化。")
    system_prompt: str | None = Field(default=None, description="系统提示词（覆盖默认人设/会话人设）。不传则用后端默认。")
    persona: str | None = Field(default=None, description="预设人设 id（如 coder/translator/teacher），见 /chat/personas。优先级低于 system_prompt。")
    resume_from: int = Field(default=0, ge=0, description="断流续传：已渲染的字符数，重连后只推送未返回片段（需求 #7）。")
    continue_last: bool = Field(default=False, description="续写：在已中断/停止的部分答案基础上接着生成（前端「继续」按钮触发）。")
    temperature: float = Field(default=0.7, ge=0.0, le=2.0, description="采样温度：越高越发散，越低越确定")
    max_tokens: int = Field(default=8192, gt=0, le=200000, description="单次最多生成的 token 数（上限放宽，保证长回答完整）")
    top_p: float = Field(default=1.0, gt=0.0, le=1.0, description="核采样概率阈值")
    presence_penalty: float = Field(default=0.0, ge=-2.0, le=2.0, description="存在惩罚（降低重复话题）")
    frequency_penalty: float = Field(default=0.0, ge=-2.0, le=2.0, description="频率惩罚（降低重复用词）")


# ---------------- 会话管理（conversation，无数据库持久化）----------------
class ConversationCreate(BaseModel):
    """新建会话的请求体。title / provider / system_prompt 均可选。"""
    title: str | None = Field(default=None, description="会话标题；留空则后端自动用首条问题命名")
    provider: str = Field(default="", description="供应商（仅记录用，便于列表展示）")
    system_prompt: str | None = Field(default=None, description="会话级自定义 system prompt（单 Agent 人设，需求 #4）")


class MessageItem(BaseModel):
    """会话里的一条消息（与 ChatMessage 类似，但可带 model 标记）。"""
    role: str = Field(..., description="角色：user / assistant")
    content: str = Field(..., description="消息内容")
    model: str | None = Field(default=None, description="assistant 消息标记由哪个模型生成（user 为 null）")


class ConversationOut(BaseModel):
    """会话详情（含完整消息），用于 GET 单个会话。"""
    id: str
    title: str
    provider: str
    created_at: str
    updated_at: str
    messages: list[MessageItem]


class ConversationListItem(BaseModel):
    """会话列表项（概览，不含完整消息），用于 GET 列表。"""
    id: str
    title: str
    provider: str
    created_at: str
    updated_at: str
    message_count: int


class ConversationRename(BaseModel):
    """重命名会话的请求体。"""
    title: str = Field(..., min_length=1, max_length=100, description="新标题")


class ConversationSystemPrompt(BaseModel):
    """更新会话 system prompt 的请求体（单 Agent 人设，需求 #4）。"""
    system_prompt: str | None = Field(default=None, description="新的会话级 system prompt；传空串清除自定义人设")
