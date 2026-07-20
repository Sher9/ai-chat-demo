"""日志配置模块（core 层）：把 loguru 与 structlog 集成到同一套输出中。

为什么要把两个日志库"捏"在一起？
- loguru：开箱即用、彩色控制台输出、API 极简，适合给人看。
- structlog：强调"结构化（键值对）"日志，输出 JSON，方便后续接入 ELK / Loki / 阿里云日志服务等做检索与告警。
- 我们的取舍：业务代码里统一用 structlog 的 `log.info("event", k=v)` 写法（结构化、利于机器解析）；
  但让它最终通过 loguru 的 sink 输出，这样控制台依然有 loguru 的彩色/格式，又保留了 structlog 的 JSON 字段。

核心技巧：
- structlog 的 `WriteLoggerFactory(file=...)` 需要一个"文件对象"（有 write/flush 方法）。
- 我们自己写一个小类 `_LoguruWriter`，把 structlog 渲染好的字符串再交给 loguru 打印，
  从而让两个库的日志走同一条输出通道，不互相打架。
"""
from __future__ import annotations

import sys

from loguru import logger as loguru_logger
import structlog


class _LoguruWriter:
    """充当 structlog 的"文件"，把每一行日志转交给 loguru 输出。

    为什么需要它？
    structlog 的 WriteLoggerFactory 要求传入的对象支持 `write()` / `flush()`。
    而 loguru 没有"任意字符串直接落盘"的通用文件接口，所以我们需要一个适配层。
    """

    def write(self, message: str) -> None:
        # raw=True：告诉 loguru 这条消息已经是最终渲染好的字符串，不要再额外套格式/加颜色。
        # depth=3：跳过 write -> WriteLogger -> 调用方 这几层，让日志里的函数名指向真正打日志的业务代码。
        loguru_logger.opt(depth=3, raw=True).info(message)

    def flush(self) -> None:
        # structlog 的 WriteLogger 在结束时可能调用 flush()，这里无需真正"刷盘"（loguru 自己管理），留空即可。
        pass


def setup_logging() -> None:
    """初始化日志体系。应在应用启动最早期调用一次（本文件底部已自动调用）。"""
    # 先移除 loguru 默认的控制台 handler，避免重复输出/格式冲突。
    loguru_logger.remove()
    # 重新挂一个 stderr 控制台 handler，用自定义彩色格式。
    loguru_logger.add(
        sys.stderr,                 # 输出到标准错误流（与 stdout 分流，方便重定向）
        level="INFO",               # 只输出 INFO 及以上级别
        colorize=True,              # 开启彩色
        format=(                    # 自定义一行格式：时间(绿) | 级别 | 模块:函数 - 消息
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>"
        ),
    )

    # 配置 structlog：让它的输出成为 JSON，并经由上面的 _LoguruWriter 交给 loguru 打印。
    structlog.configure(
        processors=[
            # 合并 structlog 的 contextvars（如果代码里用过 bind_contextvars，可在此合并进来）
            structlog.contextvars.merge_contextvars,
            # 自动给每条日志加上 level 字段（如 "info"）
            structlog.processors.add_log_level,
            # 自动加上 ISO 格式时间戳字段 timestamp
            structlog.processors.TimeStamper(fmt="iso"),
            # 若日志里带了 exc_info，渲染堆栈信息
            structlog.processors.StackInfoRenderer(),
            # 把异常信息格式化成可读字符串（配合 log.exception 使用）
            structlog.processors.format_exc_info,
            # 最终用 JSON 渲染：sort_keys 让字段有序，indent=None 表示压缩成一行（便于日志系统解析）
            structlog.processors.JSONRenderer(indent=None, sort_keys=True),
        ],
        # 过滤级别：复用 loguru 的 INFO 级别，低于该级别的日志直接丢弃，避免噪音。
        wrapper_class=structlog.make_filtering_bound_logger(
            loguru_logger.level("INFO").no
        ),
        # 关键：把日志"写"到我们的 _LoguruWriter，从而走 loguru 的 sink。
        logger_factory=structlog.WriteLoggerFactory(file=_LoguruWriter()),
        # 不缓存 logger：每次 get_logger 都重新构造，确保配置变更能立即生效（演示项目无所谓性能，求稳妥）。
        cache_logger_on_first_use=False,
    )


# 模块被 import 时立即执行一次初始化，之后全局 `log` 即可使用。
setup_logging()

# 业务代码统一从这里导入这把"结构化日志"对象：
#   from core.logging import log
#   log.info("event.name", key=value)
log = structlog.get_logger()
