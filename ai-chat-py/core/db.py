"""数据库连接与初始化（core 层）。

用 pymysql 直连本地 MySQL（纯 Python 驱动，零额外 C 依赖，安装简单）。
设计取舍：
- 连接策略：每次操作新建一条连接并关闭（演示流量低，足够；避免了连接池/线程安全的复杂度）。
  如果以后并发高，可换成 dbutils.PooledDB 或 aiomysql，调用方（conversation_store）接口不变。
- 配置来自 core/config.settings（均可用环境变量覆盖：DB_HOST / DB_PORT / DB_USER / DB_PASSWORD / DB_NAME）。
- init_db()：幂等地创建数据库（若不存在）与两张表（conversations / messages），应用在启动时调用一次。
- 时间统一存 UTC naive datetime；输出时转成 ISO 字符串交回前端。
"""
from __future__ import annotations

import pymysql
from datetime import datetime
from pymysql.cursors import DictCursor

from core.config import settings
from core.logging import log


def connect(use_db: bool = True) -> pymysql.connections.Connection:
    """创建一条 MySQL 连接。use_db=False 时不指定 database（用于建库前的连接）。"""
    kwargs = dict(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        charset="utf8mb4",
        cursorclass=DictCursor,
        connect_timeout=10,
    )
    if use_db:
        kwargs["database"] = settings.db_name
    return pymysql.connect(**kwargs)


def init_db() -> None:
    """确保数据库与表存在。幂等，可重复调用。"""
    # 1) 先连到 MySQL 服务（不带 database），创建库（若不存在）。
    srv = pymysql.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        charset="utf8mb4",
        cursorclass=DictCursor,
        connect_timeout=10,
    )
    try:
        with srv.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        srv.commit()
    finally:
        srv.close()

    # 2) 连到目标库，建表（IF NOT EXISTS 幂等）。
    conn = connect(use_db=True)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id          VARCHAR(32)  NOT NULL,
                    title       VARCHAR(255) NOT NULL DEFAULT '新对话',
                    provider    VARCHAR(64)  NOT NULL DEFAULT '',
                    system_prompt MEDIUMTEXT NULL,
                    created_at  DATETIME(3)  NOT NULL,
                    updated_at  DATETIME(3)  NOT NULL,
                    PRIMARY KEY (id),
                    INDEX idx_conv_updated (updated_at)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            # 兼容已有库：若表已存在但缺 system_prompt 列，则补列（忽略「列已存在」错误）。
            try:
                cur.execute(
                    "ALTER TABLE conversations ADD COLUMN system_prompt MEDIUMTEXT NULL"
                )
            except Exception:  # noqa: BLE001
                pass
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id              BIGINT       NOT NULL AUTO_INCREMENT,
                    conversation_id VARCHAR(32)  NOT NULL,
                    role            VARCHAR(16)  NOT NULL,
                    content         MEDIUMTEXT   NOT NULL,
                    model           VARCHAR(64)  DEFAULT NULL,
                    created_at      DATETIME(3)  NOT NULL,
                    PRIMARY KEY (id),
                    INDEX idx_msg_conv (conversation_id, id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            # 3) 限流计数表（参数限流护栏：单用户每日调用量）— 仍在同一 cursor 内
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS rate_limits (
                    user_key VARCHAR(128) NOT NULL,
                    day      DATE         NOT NULL,
                    cnt       INT          NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_key, day)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
            # 4) 安全审计日志表（日志审计护栏：拦截/拒绝/脱敏全量落库）
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS guardrail_logs (
                    id        BIGINT       NOT NULL AUTO_INCREMENT,
                    ts        DATETIME(3)  NOT NULL,
                    user_key  VARCHAR(128) NOT NULL,
                    stage     VARCHAR(16)  NOT NULL,
                    action    VARCHAR(16)  NOT NULL,
                    category  VARCHAR(32)  NOT NULL,
                    detail    VARCHAR(255) DEFAULT NULL,
                    snippet   MEDIUMTEXT,
                    PRIMARY KEY (id),
                    INDEX idx_gl_ts (ts)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """
            )
        conn.commit()
        log.info("db.init_ok", db=settings.db_name)
    finally:
        conn.close()


# ============================================================
# 安全护栏辅助：限流计数 + 审计日志（均优雅降级）
# ============================================================
def rate_check_and_incr(user_key: str, daily_max: int) -> tuple[bool, int]:
    """检查并递增「当日调用计数」。返回 (allowed, count_after)。

    - 用 INSERT ... ON DUPLICATE KEY UPDATE 原子地 +1，避免并发竞态。
    - 数据库不可用时返回 (True, 0)，放行主流程，仅告警。
    """
    try:
        conn = connect(use_db=True)
        try:
            with conn.cursor() as cur:
                day = datetime.now().strftime("%Y-%m-%d")
                cur.execute(
                    "INSERT INTO rate_limits (user_key, day, cnt) VALUES (%s, %s, 1) "
                    "ON DUPLICATE KEY UPDATE cnt = cnt + 1",
                    (user_key, day),
                )
                cur.execute(
                    "SELECT cnt FROM rate_limits WHERE user_key=%s AND day=%s",
                    (user_key, day),
                )
                row = cur.fetchone()
                cnt = row["cnt"] if row else 1
            conn.commit()
            return (cnt <= daily_max, cnt)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("rate.check_failed", error=str(exc))
        return (True, 0)


def log_guardrail(
    user_key: str,
    stage: str,
    action: str,
    category: str,
    detail: str,
    snippet: str,
    ts: datetime | None = None,
) -> None:
    """把一次护栏动作（拦截/拒绝/脱敏）全量写入审计表。失败仅告警。"""
    try:
        conn = connect(use_db=True)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO guardrail_logs "
                    "(ts, user_key, stage, action, category, detail, snippet) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        ts or datetime.now(),
                        user_key,
                        stage,
                        action,
                        category,
                        (detail or "")[:255],
                        (snippet or "")[:4000],
                    ),
                )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("guardrail.log_failed", error=str(exc))
