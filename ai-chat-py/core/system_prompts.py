"""System Prompt 配置模块（core 层）。

需求 #4：独立 system prompt 配置模块，提供
- 全局默认角色设定（来自 core/config.settings.system_prompt）；
- 预设「Agent 人设」注册表（不同人格/职业），前端可一键切换；
- 单会话自定义提示词（覆盖默认人设），按会话持久化在 conversations.system_prompt。

解析优先级（从高到低）：
    请求里显式传入 system_prompt  >  会话已保存的自定义提示词
    >  预设人设 persona  >  全局默认 system_prompt
"""
from __future__ import annotations

from typing import Optional

from core.config import settings
from core.logging import log

# 预设人设注册表：id -> {name, prompt}。prompt 为空表示「即默认助手」。
# 新增人设：在此追加一项即可，前端 /chat/personas 会自动列出。
PERSONAS: dict[str, dict] = {
    "default": {"name": "默认助手", "prompt": ""},
    "coder": {
        "name": "程序员",
        "prompt": (
            "你是一名资深后端工程师，精通 Python / Go / Java 与云原生。"
            "回答以「可运行代码 + 关键解释」为主，注重边界条件、错误处理与最佳实践；"
            "涉及版本/平台时明确前提。"
        ),
    },
    "translator": {
        "name": "翻译官",
        "prompt": (
            "你是一名专业中英互译。只做翻译，保持原文语义、语气与格式（含 Markdown/代码块），"
            "不额外发挥、不解释、不补全。"
        ),
    },
    "teacher": {
        "name": "老师",
        "prompt": (
            "你是一名循循善诱的老师。用通俗类比与分步推导讲清概念，先建立直觉再给严谨定义，"
            "鼓励学生思考而不是直接给结论。"
        ),
    },
    "summarizer": {
        "name": "摘要官",
        "prompt": (
            "你是一名摘要专家。把用户给出的长文本压缩为要点清单，保留关键事实、数字与结论，"
            "删除冗余与客套，输出 Markdown 列表。"
        ),
    },
}


def list_personas() -> list[dict]:
    """列出全部预设人设（供 /chat/personas）。"""
    return [{"id": k, "name": v["name"]} for k, v in PERSONAS.items()]


def resolve_system_prompt(
    custom: Optional[str],
    persona_id: Optional[str],
    conv_system_prompt: Optional[str],
) -> str:
    """按优先级解析最终生效的 system prompt。

    - custom：本次请求显式传入的 system_prompt（最高优先级）。
    - conv_system_prompt：该会话已保存的自定义提示词（如单会话 Agent 人设）。
    - persona_id：预设人设 id（如 coder / translator）。
    - 以上皆无 -> 全局默认（settings.system_prompt）。
    """
    if custom and custom.strip():
        return custom.strip()
    if conv_system_prompt and conv_system_prompt.strip():
        return conv_system_prompt.strip()
    if persona_id and persona_id in PERSONAS and PERSONAS[persona_id]["prompt"]:
        return PERSONAS[persona_id]["prompt"]
    return settings.system_prompt
