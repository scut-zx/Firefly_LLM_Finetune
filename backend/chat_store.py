"""
聊天持久化存储 (Chat Store)

SQLite 数据库存储会话和消息历史。
支持创建/切换会话、保存消息、加载历史。

Schema:
    sessions:
        id TEXT PRIMARY KEY
        title TEXT
        created_at TEXT
        updated_at TEXT

    messages:
        id INTEGER PRIMARY KEY AUTOINCREMENT
        session_id TEXT (FK -> sessions.id)
        role TEXT (user/assistant/system)
        content TEXT
        feedback TEXT (NULL/like/dislike)
        created_at TEXT

    feedback:
        id INTEGER PRIMARY KEY AUTOINCREMENT
        message_id INTEGER (FK -> messages.id)
        rating TEXT (like/dislike)
        comment TEXT
        created_at TEXT
"""

import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from datetime import datetime
from typing import Optional


DB_DIR = Path(__file__).parent.parent / "data"
DB_PATH = Path(os.environ.get("FIREFLY_CHAT_DB", DB_DIR / "firefly_chat.db"))


def get_db_path() -> str:
    """获取数据库路径"""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return str(DB_PATH)


def _ensure_schema(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            title TEXT DEFAULT '新对话',
            created_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
            content TEXT NOT NULL,
            feedback TEXT DEFAULT NULL,
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            rating TEXT NOT NULL CHECK(rating IN ('like', 'dislike')),
            comment TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_messages_session
            ON messages(session_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_feedback_message
            ON feedback(message_id, id);
        CREATE INDEX IF NOT EXISTS idx_sessions_updated
            ON sessions(updated_at DESC);
    """)


def get_connection() -> sqlite3.Connection:
    """首次使用存储时建表，无会话的推理请求不要求数据目录可写。"""
    conn = sqlite3.connect(get_db_path())
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _ensure_schema(conn)
    except Exception:
        conn.close()
        raise
    return conn


def init_db():
    """保留显式初始化接口。"""
    get_connection().close()


class ChatStore:
    """聊天持久化存储"""

    @staticmethod
    def create_session(title: str = "新对话") -> dict:
        now = datetime.now().isoformat()
        session_id = uuid.uuid4().hex
        with closing(get_connection()) as conn, conn:
            conn.execute(
                "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (session_id, title, now, now),
            )
        return {"id": session_id, "title": title, "created_at": now, "updated_at": now}

    @staticmethod
    def list_sessions(limit: int = 50) -> list:
        with closing(get_connection()) as conn:
            rows = conn.execute(
                "SELECT id, title, created_at, updated_at FROM sessions "
                "ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_session(session_id: str) -> Optional[dict]:
        with closing(get_connection()) as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def delete_session(session_id: str):
        """删除会话，级联删除消息与反馈。"""
        with closing(get_connection()) as conn, conn:
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    @staticmethod
    def update_session_title(session_id: str, title: str):
        with closing(get_connection()) as conn, conn:
            conn.execute(
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (title, datetime.now().isoformat(), session_id),
            )

    @staticmethod
    def add_message(session_id: str, role: str, content: str) -> dict:
        with closing(get_connection()) as conn, conn:
            return ChatStore._insert_message(conn, session_id, role, content)

    @staticmethod
    def save_turn(session_id: str, user_text: str, assistant_text: str) -> int:
        """一次只保存最新的问答。任意一条写入失败则整体回滚。"""
        with closing(get_connection()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone():
                raise LookupError("unknown session")
            ChatStore._insert_message(conn, session_id, "user", user_text)
            return ChatStore._insert_message(conn, session_id, "assistant", assistant_text)["id"]

    @staticmethod
    def _insert_message(conn, session_id: str, role: str, content: str) -> dict:
        now = datetime.now().isoformat()
        cursor = conn.execute(
            "INSERT INTO messages (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (session_id, role, content, now),
        )
        conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
        if role == "user":
            title = content[:30] + ("..." if len(content) > 30 else "")
            conn.execute(
                "UPDATE sessions SET title = ? WHERE id = ? AND title = '新对话' "
                "AND NOT EXISTS (SELECT 1 FROM messages WHERE session_id = ? AND role = 'user' AND id < ?)",
                (title, session_id, session_id, cursor.lastrowid),
            )
        return {
            "id": cursor.lastrowid, "session_id": session_id, "role": role,
            "content": content, "created_at": now,
        }

    @staticmethod
    def get_messages(session_id: str, limit: int = 100) -> list:
        """获取最近的消息，按实际写入顺序展示。"""
        with closing(get_connection()) as conn:
            rows = conn.execute(
                "SELECT id, session_id, role, content, feedback, created_at "
                "FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    @staticmethod
    def record_feedback(message_id: int, rating: str, comment: str = ""):
        """只接受助手消息，重复提交幂等。改票保留历史，统计以最后一票为准。"""
        if rating not in ("like", "dislike"):
            raise ValueError("invalid rating")
        with closing(get_connection()) as conn, conn:
            changed = conn.execute(
                "UPDATE messages SET feedback = ? WHERE id = ? AND role = 'assistant'",
                (rating, message_id),
            )
            if changed.rowcount != 1:
                raise LookupError("unknown assistant message")
            previous = conn.execute(
                "SELECT rating, comment FROM feedback WHERE message_id = ? ORDER BY id DESC LIMIT 1",
                (message_id,),
            ).fetchone()
            if previous and tuple(previous) == (rating, comment):
                return
            conn.execute(
                "INSERT INTO feedback (message_id, rating, comment) VALUES (?, ?, ?)",
                (message_id, rating, comment),
            )

    @staticmethod
    def get_feedback_stats() -> dict:
        with closing(get_connection()) as conn:
            like, dislike = conn.execute(
                "SELECT COUNT(CASE WHEN feedback = 'like' THEN 1 END), "
                "COUNT(CASE WHEN feedback = 'dislike' THEN 1 END) "
                "FROM messages WHERE role = 'assistant'"
            ).fetchone()
        total = like + dislike
        return {
            "total_rated": total,
            "likes": like,
            "dislikes": dislike,
            "satisfaction_rate": round(like / max(1, total), 3),
        }
