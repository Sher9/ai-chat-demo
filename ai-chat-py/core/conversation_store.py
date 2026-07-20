"""会话存储（core 层）：基于 MySQL 的持久化（替代原本地 JSON 方案）。

用 pymysql 直连（见 core/db.connect）。接口与原来完全一致，路由层（routers/chat.py）
无需改动：

- create(title, provider) -> dict
- list() -> list[dict]            （按 updated_at 倒序，不含完整消息）
- get(cid) -> dict | None         （含完整 messages，按插入顺序）
- delete(cid) -> bool
- rename(cid, title) -> dict | None
- append_messages(cid, msgs) -> dict | None
- delete_message(cid, index) -> dict | None

消息顺序：messages 表用自增 id 保序，get() 按 id ASC 取出；前端按下标删除时，
delete_message(index) 取"该会话第 index 条"再按主键删除，保证前后端下标一致。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from core.db import connect
from core.logging import log


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(dt) -> str:
    if dt is None:
        return ""
    if isinstance(dt, datetime):
        return dt.isoformat()
    return str(dt)


class ConversationStore:
    """会话仓储：负责会话的 MySQL 持久化与 CRUD。"""

    # ---- CRUD ----
    def create(self, title: Optional[str] = None, provider: str = "", system_prompt: Optional[str] = None) -> Optional[dict]:
        """新建会话，返回完整 conversation dict。"""
        cid = uuid.uuid4().hex[:12]
        now = _now()
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO conversations (id, title, provider, system_prompt, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (cid, title or "新对话", provider, system_prompt or None, now, now),
                )
            conn.commit()
            return self.get(cid)
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            log.warning("conv.create_failed", error=str(exc))
            return None
        finally:
            conn.close()

    def list(self) -> list[dict]:
        """列出会话概览（不含完整消息），按更新时间倒序。"""
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT c.id, c.title, c.provider, c.created_at, c.updated_at,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                    FROM conversations c
                    ORDER BY c.updated_at DESC
                    """
                )
                rows = cur.fetchall()
            return [
                {
                    "id": r["id"],
                    "title": r["title"],
                    "provider": r["provider"],
                    "created_at": _iso(r["created_at"]),
                    "updated_at": _iso(r["updated_at"]),
                    "message_count": r["message_count"] or 0,
                }
                for r in rows
            ]
        finally:
            conn.close()

    def get(self, cid: str) -> Optional[dict]:
        """取单个会话（含完整 messages，按插入顺序）。"""
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title, provider, system_prompt, created_at, updated_at "
                    "FROM conversations WHERE id=%s",
                    (cid,),
                )
                c = cur.fetchone()
                if c is None:
                    return None
                cur.execute(
                    "SELECT role, content, model FROM messages "
                    "WHERE conversation_id=%s ORDER BY id ASC",
                    (cid,),
                )
                msgs = cur.fetchall()
            return {
                "id": c["id"],
                "title": c["title"],
                "provider": c["provider"],
                "system_prompt": c.get("system_prompt") or "",
                "created_at": _iso(c["created_at"]),
                "updated_at": _iso(c["updated_at"]),
                "messages": [
                    {"role": m["role"], "content": m["content"], "model": m["model"]}
                    for m in msgs
                ],
            }
        finally:
            conn.close()

    def delete(self, cid: str) -> bool:
        """删除会话（连同其消息，靠数据库无外键也手动清），返回是否成功。"""
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM conversations WHERE id=%s", (cid,))
                if not cur.fetchone():
                    return False
                cur.execute("DELETE FROM messages WHERE conversation_id=%s", (cid,))
                cur.execute("DELETE FROM conversations WHERE id=%s", (cid,))
            conn.commit()
            return True
        finally:
            conn.close()

    def rename(self, cid: str, title: str) -> Optional[dict]:
        """重命名会话标题。"""
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM conversations WHERE id=%s", (cid,))
                if not cur.fetchone():
                    return None
                cur.execute(
                    "UPDATE conversations SET title=%s, updated_at=%s WHERE id=%s",
                    (title or "新对话", _now(), cid),
                )
            conn.commit()
            return self.get(cid)
        finally:
            conn.close()

    def update_system_prompt(self, cid: str, system_prompt: str | None) -> Optional[dict]:
        """更新会话的自定义 system prompt（单会话 Agent 人设，需求 #4）。"""
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM conversations WHERE id=%s", (cid,))
                if not cur.fetchone():
                    return None
                cur.execute(
                    "UPDATE conversations SET system_prompt=%s, updated_at=%s WHERE id=%s",
                    (system_prompt or None, _now(), cid),
                )
            conn.commit()
            return self.get(cid)
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            log.warning("conv.update_sp_failed", cid=cid, error=str(exc))
            return None
        finally:
            conn.close()

    def append_messages(self, cid: str, msgs: list[dict]) -> Optional[dict]:
        """向会话追加若干消息（user/assistant），并自动用首条用户消息命名。"""
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title FROM conversations WHERE id=%s", (cid,)
                )
                c = cur.fetchone()
                if c is None:
                    return None
                now = _now()
                for m in msgs:
                    cur.execute(
                        "INSERT INTO messages (conversation_id, role, content, model, created_at) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (
                            cid,
                            m.get("role"),
                            m.get("content", ""),
                            m.get("model"),
                            now,
                        ),
                    )
                # 标题还是默认"新对话"且来了用户消息时，用其内容自动命名。
                if c["title"] == "新对话":
                    for m in msgs:
                        if m.get("role") == "user":
                            text = (m.get("content") or "").strip()
                            if text:
                                cur.execute(
                                    "UPDATE conversations SET title=%s WHERE id=%s",
                                    (text[:20], cid),
                                )
                                break
                cur.execute(
                    "UPDATE conversations SET updated_at=%s WHERE id=%s", (now, cid)
                )
            conn.commit()
            return self.get(cid)
        except Exception as exc:  # noqa: BLE001
            conn.rollback()
            log.warning("conv.append_failed", cid=cid, error=str(exc))
            return None
        finally:
            conn.close()

    def delete_message(self, cid: str, index: int) -> Optional[dict]:
        """删除会话里下标为 index 的某条消息；会话不存在或越界返回 None。"""
        conn = connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM conversations WHERE id=%s", (cid,))
                if not cur.fetchone():
                    return None
                # 按下标取第 index 条消息的主键（与 get 的 ORDER BY id ASC 一致）。
                cur.execute(
                    "SELECT id FROM messages WHERE conversation_id=%s "
                    "ORDER BY id ASC LIMIT 1 OFFSET %s",
                    (cid, index),
                )
                row = cur.fetchone()
                if not row:
                    return None
                cur.execute(
                    "UPDATE conversations SET updated_at=%s WHERE id=%s", (_now(), cid)
                )
                cur.execute("DELETE FROM messages WHERE id=%s", (row["id"],))
            conn.commit()
            return self.get(cid)
        finally:
            conn.close()


# 应用级单例：整个进程共享一份（与 core/deps 里的其它单例一致）。
conversation_store = ConversationStore()
