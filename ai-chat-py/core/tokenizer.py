"""Token 计数（core 层）。

为什么需要它？
- 需求 #5：统计「当前提问 token 数」「模型输出 token 数」，并限制单会话最大上下文 token，
  防止超出模型窗口（如 GLM 128k、DeepSeek 64k）导致报错或超额扣费。
- 需求 #2.3：上下文超长时触发「摘要压缩」，需要先估算上下文 token 总量。

实现策略：
- 默认用轻量启发式（无需任何外部依赖，离线可用）：CJK 按字计 1 token/字，
  其余字符按 ~4 字符≈1 token 估算。对中文场景足够近似。
- 若配置 ``TOKENIZER=tiktoken`` 且环境安装并下载了 tiktoken，则用 cl100k_base 精确计数，
  失败自动回退启发式（优雅降级）。
"""
from __future__ import annotations

import re

from core.config import settings

# CJK 统一表意文字 + 全角符号范围
_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]")


def _tiktoken_count(text: str) -> int | None:
    """尝试用 tiktoken 精确计数；不可用（未安装/未下载/异常）返回 None。"""
    if settings.tokenizer != "tiktoken":
        return None
    try:
        import tiktoken
    except Exception:  # noqa: BLE001
        return None
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:  # noqa: BLE001
        return None


def count_tokens(text: str) -> int:
    """估算一段文本的 token 数（非负整数）。空串返回 0。"""
    if not text:
        return 0
    tk = _tiktoken_count(text)
    if tk is not None:
        return tk
    cjk = len(_CJK.findall(text))
    other = len(text) - cjk
    # 非 CJK 部分按 4 字符≈1 token；至少计 1，避免极小片段被记成 0。
    return cjk + max(1, other // 4)


def count_messages_tokens(messages: list[dict]) -> int:
    """估算一组 OpenAI 格式消息的总 token（含每条 ~4 token 的角色/结构开销）。"""
    total = 0
    for m in messages:
        total += 4
        content = m.get("content") or ""
        if isinstance(content, list):  # 多模态占位（如有）
            content = " ".join(str(c) for c in content)
        total += count_tokens(content)
    return total
