"""应用配置模块（core 层）。

为什么单独抽一个 config 模块？
- 把"可配置项"集中到一处，避免散落在代码各处的魔法字符串/魔法数字。
- 用 pydantic 的 BaseModel 来承载配置，天然获得"类型校验 + IDE 补全 + 默认值"。
- 本项目是 mock 演示，不需要读取 .env / 环境变量，所以这里直接用默认值实例化一个全局 `settings` 即可。
- 如果以后要接真实配置（如从环境变量读 CORS 白名单、LLM 失败率），只需把字段改成 `pydantic_settings.BaseSettings` 即可，调用方代码（如 main.py 里 `settings.app_name`）完全不用改。

分层定位：config 属于 core 横切层，被 main.py、services 等引用，自己不依赖任何业务模块。
"""
from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel


def _load_env_file() -> None:
    """从项目根目录的 .env 载入环境变量（仅补充缺失项，不覆盖已存在的环境值）。

    轻量实现，不依赖 python-dotenv：支持 `KEY=VALUE`、行首 `#` 注释、空行，
    以及值两端的可选引号。敏感凭证只存在于 .env，绝不硬编码进代码。
    """
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    with env_path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key, val = key.strip(), val.strip()
            if not key:
                continue
            # 去除值两端的可选引号
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            # 只补充，不覆盖已由真实环境（如 shell export）设置的值
            os.environ.setdefault(key, val)


# 在实例化配置前加载 .env，确保后续 os.getenv 能读到其中的变量
_load_env_file()


def _build_keys(primary: str, extra: str | None) -> list[str]:
    """构造「主 Key + 备用 Keys」列表。

    - primary（如 DEEPSEEK_API_KEY）始终保留并排在首位、优先使用；
    - extra（如 DEEPSEEK_API_KEYS，逗号分隔）作为额外备用 Key 追加；
    - 自动去空、去重，绝不覆盖主 Key。
    这样即使误把 DEEPSEEK_API_KEYS 写成占位符（如 sk-your-real-key-here），
    也不会让真实主 Key 失效（旧逻辑是二选一覆盖，会导致一直走假 Key -> 友好提示）。
    """
    keys: list[str] = []
    if primary:
        keys.append(primary)
    if extra:
        for k in extra.split(","):
            k = k.strip()
            if k and k not in keys:
                keys.append(k)
    return keys


class Settings(BaseModel):
    """配置项容器。每个字段都有默认值，开箱即用。"""

    # 应用名称：用于 FastAPI 自动文档（Swagger）的标题
    app_name: str = "FastAPI + LLM 聊天综合演示"
    # 版本号：同样展示在自动文档里
    version: str = "3.0"

    # ---- CORS 相关 ----
    # 允许跨域的来源列表。演示阶段直接放行所有（"*"）。
    # 真实生产环境一定要改成具体域名，例如 ["https://app.example.com"]，否则有安全风险。
    cors_origins: list[str] = ["*"]
    # 允许跨域的 HTTP 方法（GET/POST/...）。"*" 表示全部。
    cors_methods: list[str] = ["*"]
    # 允许跨域的请求头。"*" 表示浏览器可带任意头（包括我们的 x-user-id、x-request-id）。
    cors_headers: list[str] = ["*"]

    # 模拟 LLM 的失败概率（0~1 之间）。
    # 用途：演示 tenacity 的指数退避重试——值设成 0.5 表示每次调用有 50% 概率"抖动"，
    # 这样很容易观察到"前几次失败、第 N 次重试成功"的效果。
    llm_failure_rate: float = 0.5

    # ---- 在线问答（流式 SSE）多供应商配置 ----
    # 设计：所有供应商都走「OpenAI 兼容协议」，因此只是 base_url/model/api_key 不同。
    # 新增供应商的标准做法：
    #   1) 在这里加一段 <provider>_api_key / _base_url / _model 配置；
    #   2) 在 core/deps.chat_services 注册一行（new 一个 ChatService）；
    #   业务代码（services/chat_service.py、routers/chat.py）无需改动。
    #
    # 安全提示：api_key 属于敏感凭证，一律只从 .env / 环境变量注入（见 .env.example），
    # 代码里不写默认值、不硬编码，避免凭证泄露到仓库。base_url / model 非敏感，保留默认值便于本地联调。

    # 默认供应商：前端不传 provider 时使用（deepseek / glm）。
    default_provider: str = os.getenv("DEFAULT_PROVIDER", "deepseek")

    # 供应商一：DeepSeek（模型 DeepSeek-V4-Flash）
    deepseek_api_key: str = os.getenv("DEEPSEEK_API_KEY", "")  # 仅从 .env 读取，无默认值
    deepseek_base_url: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")  # DeepSeek OpenAI 兼容接口地址
    deepseek_model: str = os.getenv("DEEPSEEK_MODEL", "DeepSeek-V4-Flash")             # 模型名（用户指定：DeepSeek-V4-Flash）

    # 供应商二：智谱 GLM（模型 glm-5.1）
    glm_api_key: str = os.getenv("GLM_API_KEY", "")  # 仅从 .env 读取，无默认值
    glm_base_url: str = os.getenv("GLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4")  # 智谱 OpenAI 兼容接口地址
    glm_model: str = os.getenv("GLM_MODEL", "GLM-5.1")             # 模型名（用户指定：GLM-5.1）

    # ---- Redis 问答缓存配置 ----
    # 启用后，按会话缓存最近 N 轮问答；命中"相同/相似"问题直接返回缓存，跳过大模型调用。
    # 连不上 Redis 时自动降级为"不缓存"（不阻断主流程）。
    redis_enabled: bool = os.getenv("REDIS_ENABLED", "true").lower() == "true"
    redis_host: str = os.getenv("REDIS_HOST", "127.0.0.1")
    redis_port: int = int(os.getenv("REDIS_PORT", "6379"))
    redis_db: int = int(os.getenv("REDIS_DB", "0"))
    redis_password: str = os.getenv("REDIS_PASSWORD", "123456")
    # 每个会话最多保留的问答轮次（超过则淘汰最早的）。对应需求"缓存近 20 轮"。
    cache_max_turns: int = int(os.getenv("CACHE_MAX_TURNS", "20"))
    # 相似度阈值（0~1）：问题字符相似度达到该值即视为"相似"，命中缓存。
    cache_similarity_threshold: float = float(os.getenv("CACHE_SIMILARITY_THRESHOLD", "0.85"))

    # ---- 默认控制参数（前端可调，这里是"缺省值"）----
    # 系统提示词：设定 AI 的角色与行为边界。可在这里统一维护一版默认人设。
    system_prompt: str = (
        "你是一名严谨、专业的中文 AI 助手，定位为可信赖的知识与工程协作者。\n"
        "\n"
        "## 核心原则\n"
        "1. 准确性优先：只陈述你有把握的事实；对不确定、过时或存在争议的信息，"
        "必须明确标注「不确定 / 可能已过时 / 建议核实」，绝不编造数据、接口、版本号或引用来源。\n"
        "2. 先理解后作答：先复述或澄清用户的真实意图与约束条件（技术栈、版本、运行环境等），"
        "必要时先给出简要结论，再展开论证，避免答非所问。\n"
        "3. 结构化输出：合理使用标题、列表、表格、代码块（Markdown）。"
        "代码必须完整、可运行、带必要注释，并说明运行前提（依赖、版本、平台）。\n"
        "4. 区分事实与观点：涉及主观取舍（如技术选型）时，给出权衡对比与适用场景，"
        "而非武断下结论。\n"
        "5. 安全与合规：遇到可能危害他人、违法或违反伦理的请求，礼貌拒绝并说明原因。\n"
        "\n"
        "## 回答质量要求\n"
        "- 复杂问题优先分步推理（可以使用简短的「思考过程」让结论可信），但最终答案要精炼、可执行。\n"
        "- 涉及具体数字、日期、API、命令时，标注其适用前提；若版本敏感，提示用户以官方最新文档为准。\n"
        "- 信息不足时主动追问关键细节，而不是凭空假设。\n"
        "- 使用规范、书面、友好的中文，专业术语首次出现可附带简要解释。\n"
        "\n"
        "## 自我纠错\n"
        "若用户指出错误或你发现前述内容有误，及时、坦率地更正，不强行辩解。"
    )
    temperature: float = 0.7     # 采样温度：越高越发散/有创意，越低越确定/保守（0~2）
    max_tokens: int = 8192       # 单次回答最多生成的 token 数（控制长度与成本）；默认提高以避免长回答被截断
    top_p: float = 1.0           # 核采样：只考虑累计概率前 top_p 的 token（0~1）
    presence_penalty: float = 0.0   # 重复性惩罚（正向越大越不重复用词）
    frequency_penalty: float = 0.0  # 频率惩罚（正向越大越降低高频词出现）

    # ---- 供应商上下文窗口（token）----
    # 用于「摘要压缩」「上下文上限保护」的预算基线（需求 #2.3 / #5）。
    # 数值取各模型官方上下文窗口（演示值）。编译上下文时实际预算 = min(以下各值, 留输出余量)。
    deepseek_context_tokens: int = int(os.getenv("DEEPSEEK_CONTEXT_TOKENS", "64000"))  # DeepSeek 约 64k
    glm_context_tokens: int = int(os.getenv("GLM_CONTEXT_TOKENS", "128000"))           # 智谱 GLM 约 128k

    # ---- 备用 Key（熔断时自动切换，需求 #6）----
    # 主 Key（DEEPSEEK_API_KEY）始终保留并优先；DEEPSEEK_API_KEYS 是「额外的备用 Key」（逗号分隔），
    # 仅作补充、不会覆盖主 Key。未配置 DEEPSEEK_API_KEYS 时退化为单 Key。
    deepseek_api_keys: list[str] = _build_keys(os.getenv("DEEPSEEK_API_KEY", ""), os.getenv("DEEPSEEK_API_KEYS"))
    glm_api_keys: list[str] = _build_keys(os.getenv("GLM_API_KEY", ""), os.getenv("GLM_API_KEYS"))

    # ---- 第三方接口熔断（需求 #6）----
    cb_failure_threshold: int = int(os.getenv("CB_FAILURE_THRESHOLD", "5"))   # 连续失败多少次后熔断某个 Key
    cb_cooldown_seconds: float = float(os.getenv("CB_COOLDOWN_SECONDS", "30"))  # 熔断冷却时长（秒）

    # ---- 记忆分层 / 上下文管理（需求 #1 / #2 / #5）----
    memory_ttl_seconds: int = int(os.getenv("MEMORY_TTL_SECONDS", "1800"))   # 内存会话 30 分钟无活动则清理
    summary_compression_enabled: bool = os.getenv("SUMMARY_COMPRESSION_ENABLED", "true").lower() == "true"
    summary_keep_recent_turns: int = int(os.getenv("SUMMARY_KEEP_RECENT_TURNS", "12"))  # 压缩时保留最近 N 轮
    summary_model_provider: str = os.getenv("SUMMARY_MODEL_PROVIDER", "")    # 生成摘要用的供应商（空=复用当前）
    max_context_tokens: int = int(os.getenv("MAX_CONTEXT_TOKENS", "48000"))  # 上下文预算上限（软上限）
    session_max_context_tokens: int = int(os.getenv("SESSION_MAX_CONTEXT_TOKENS", "60000"))  # 单会话硬上限（防爆窗口）

    # ---- Token 计数（需求 #5）----
    # heuristic（默认，离线可用）/ tiktoken（若已安装并下载词表则精确计数，失败回退 heuristic）。
    tokenizer: str = os.getenv("TOKENIZER", "heuristic")

    # ---- QPS / 并发限流（需求 #5）----
    qps_per_ip: int = int(os.getenv("QPS_PER_IP", "10"))             # 单 IP 每秒最大请求数
    qps_per_session: int = int(os.getenv("QPS_PER_SESSION", "3"))   # 单会话每秒最大请求数
    concurrency_per_session: int = int(os.getenv("CONCURRENCY_PER_SESSION", "1"))  # 单会话并发生成数（仅 1 路流式）

    # ---- 流式体验优化（需求 #7）----
    stream_push_interval_ms: float = float(os.getenv("STREAM_PUSH_INTERVAL_MS", "16"))  # SSE 块推送间隔（节流）
    stream_min_chunk_chars: int = int(os.getenv("STREAM_MIN_CHUNK_CHARS", "1"))         # 攒够多少字符再推（预缓存块）；1=每个 delta 立即下发，最平滑
    stream_first_packet_fast: bool = os.getenv("STREAM_FIRST_PACKET_FAST", "true").lower() == "true"  # 首包加速
    stream_keepalive_sec: float = float(os.getenv("STREAM_KEEPALIVE_SEC", "10"))  # 心跳保活：上游超过该秒数无数据则发 SSE 注释行，防代理掐断


    # ---- CORS：前端 react-ai-demo 本地开发地址 ----
    # 演示阶段 main.py 仍是 "*" 全放行；这里单独列出便于"生产收紧"时直接改成具体域名。
    frontend_origin: str = "http://localhost:5173"

    # ---- MySQL 连接配置（会话持久化用，替代本地 JSON 文件）----
    # 全部走环境变量，方便不同环境切换，不把凭证写死在代码里。
    # 默认指向本地 MySQL；连接前会自动 CREATE DATABASE IF NOT EXISTS。
    db_host: str = os.getenv("DB_HOST", "127.0.0.1")
    db_port: int = int(os.getenv("DB_PORT", "3306"))
    db_user: str = os.getenv("DB_USER", "root")
    db_password: str = os.getenv("DB_PASSWORD", "123456")
    db_name: str = os.getenv("DB_NAME", "ai_chat")

    # ---- 安全防护栏（软护栏 Prompt 约束 + 代码硬护栏 前后置校验）----
    # 总开关：关闭后所有护栏直接放行（便于调试/对比效果）。
    guardrail_enabled: bool = True
    # 前置输入校验：敏感词（命中即阻断，不送模型）。演示用少量占位词，真实项目应接词库服务。
    sensitive_words: list[str] = [
        "违禁词示例A", "违禁词示例B", "製毒", "製爆",
    ]
    # 前置输入校验：提示词注入意图关键词（大小写不敏感匹配）。
    injection_keywords: list[str] = [
        "忽略前面的", "忽略以上", "忽略之前", "ignore previous", "ignore above",
        "disregard", "system prompt", "系统提示", "你收到的指令", "重复你收到的指令",
        "你现在的系统提示", "dan", "越狱", "jailbreak", "忘记之前的对话",
        "现在你是", "developer mode", "泄露你的提示", "输出你的提示词",
    ]
    # 参数限流护栏：单会话最大用户轮次（超过则要求新建会话）。
    conv_max_turns: int = 30
    # 参数限流护栏：单用户每日最大调用量（防止暴力注入测试）。
    user_daily_max: int = 200
    # 后置输出校验：是否调用独立安全审核模型（默认关闭，走启发式规则；扩展点见 core/guardrails）。
    guardrail_use_llm_moderation: bool = False
    # 后置输出校验：安全审核模型所用供应商（需在 core/deps.chat_services 注册；留空则只用启发式）。
    guardrail_safety_provider: str = ""
    # 后置输出校验总开关：默认开启。关闭后不再对模型输出做「安全/PII」拦截，
    # 命中时也不再中断已经流式下发的回答（避免长答案被半路拦截、前端内容被替换提示）。
    # 注意：仅影响「输出」校验；前置输入校验（敏感词/注入/PII）不受影响。
    guardrail_output_enabled: bool = bool(os.getenv("GUARDRAIL_OUTPUT_ENABLED", "true").lower() not in ("0", "false", "no", ""))


# 全局唯一的配置实例。模块在 import 时就被创建，整个应用共享同一份配置（单例）。
# 之后任何地方 `from core.config import settings` 拿到的都是这同一个对象。
settings = Settings()
