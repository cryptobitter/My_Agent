"""Memory and Persistence Module (Phase 5).

Provides long-term context retention using a local SQLite database:
1. Multi-turn Memory: The agent remembers previous queries and answers in the same chat.
2. Cross-Session Persistence: Resumes conversations even after restarting the CLI.
3. Context Compaction: Trims or summarizes older history so conversation never exceeds token limits.
"""

from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Any
import uuid

from agent.config import MEMORY_DB_PATH


def _get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite database connection with row factory enabled."""
    actual_db = db_path or MEMORY_DB_PATH
    conn = sqlite3.connect(str(actual_db))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Initialize database tables for sessions and messages if they do not exist."""
    actual_db = db_path or MEMORY_DB_PATH
    with _get_connection(actual_db) as conn:
        cursor = conn.cursor()

        # Sessions table: tracks different conversation threads
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )

        # Messages table: stores neutral message dicts in order
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT,
                tool_calls TEXT,
                tool_call_id TEXT,
                name TEXT,
                thought_signature TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions (session_id) ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_messages_session ON messages (session_id);
            """
        )
        conn.commit()


def create_session(
    session_id: str | None = None,
    title: str = "New Session",
    db_path: Path | None = None,
) -> str:
    """Create a new session or ensure an existing session is registered."""
    actual_db = db_path or MEMORY_DB_PATH
    init_db(actual_db)
    now = datetime.now().isoformat()
    sid = session_id or f"session_{uuid.uuid4().hex[:8]}"

    with _get_connection(actual_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT OR IGNORE INTO sessions (session_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?);
            """,
            (sid, title, now, now),
        )
        conn.commit()

    return sid


def save_message(
    session_id: str,
    message: dict[str, Any],
    db_path: Path | None = None,
) -> None:
    """Persist a single neutral message dictionary into the session's history."""
    actual_db = db_path or MEMORY_DB_PATH
    init_db(actual_db)
    now = datetime.now().isoformat()

    role = message.get("role", "")
    content = message.get("content")
    tool_calls_json = None
    if message.get("tool_calls"):
        tool_calls_json = json.dumps(message["tool_calls"])

    tool_call_id = message.get("tool_call_id")
    name = message.get("name")
    thought_sig = message.get("thought_signature")
    if isinstance(thought_sig, (bytes, bytearray)):
        thought_sig = thought_sig.hex()

    with _get_connection(actual_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT OR IGNORE INTO sessions (session_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?);
            """,
            (session_id, "Active Session", now, now),
        )

        cursor.execute(
            """
            INSERT INTO messages (
                session_id, role, content, tool_calls, tool_call_id, name, thought_signature, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                session_id,
                role,
                content,
                tool_calls_json,
                tool_call_id,
                name,
                thought_sig,
                now,
            ),
        )

        cursor.execute(
            "UPDATE sessions SET updated_at = ? WHERE session_id = ?;",
            (now, session_id),
        )
        conn.commit()


def get_history(
    session_id: str,
    limit: int = 50,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Retrieve chronological neutral message dictionaries for a session."""
    actual_db = db_path or MEMORY_DB_PATH
    init_db(actual_db)

    with _get_connection(actual_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT role, content, tool_calls, tool_call_id, name, thought_signature
            FROM messages
            WHERE session_id = ?
            ORDER BY id ASC
            LIMIT ?;
            """,
            (session_id, limit),
        )
        rows = cursor.fetchall()

    history: list[dict[str, Any]] = []
    for row in rows:
        role = row["role"]
        entry: dict[str, Any] = {"role": role}

        if row["content"] is not None:
            entry["content"] = row["content"]

        if role == "assistant" and row["tool_calls"]:
            try:
                entry["tool_calls"] = json.loads(row["tool_calls"])
            except Exception:
                entry["tool_calls"] = []

        if role == "tool":
            entry["tool_call_id"] = row["tool_call_id"] or ""
            entry["name"] = row["name"] or ""
            entry["content"] = row["content"] or ""

        history.append(entry)

    return history


def clear_session(session_id: str, db_path: Path | None = None) -> None:
    """Delete all messages associated with a given session."""
    actual_db = db_path or MEMORY_DB_PATH
    init_db(actual_db)
    with _get_connection(actual_db) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM messages WHERE session_id = ?;", (session_id,))
        conn.commit()


def list_sessions(db_path: Path | None = None) -> list[dict[str, Any]]:
    """List all stored sessions with their message counts."""
    actual_db = db_path or MEMORY_DB_PATH
    init_db(actual_db)
    with _get_connection(actual_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT s.session_id, s.title, s.created_at, s.updated_at,
                   COUNT(m.id) as message_count
            FROM sessions s
            LEFT JOIN messages m ON s.session_id = m.session_id
            GROUP BY s.session_id
            ORDER BY s.updated_at DESC;
            """
        )
        rows = cursor.fetchall()

    return [dict(row) for row in rows]


def compact_history(
    history: list[dict[str, Any]],
    max_recent_messages: int = 12,
) -> list[dict[str, Any]]:
    """Rolling Context Compactor.

    To prevent blowing through the LLM token budget on long chats:
    - Retains the most recent ``max_recent_messages`` turns intact.
    - If the history is longer, generates a concise summary note of older turns
      and prepends it as a context note.

    Correctness guarantee (Phase 6):
    - The cut-point is always adjusted backward to land on a ``user`` message
      boundary so that an ``assistant`` tool_call is never separated from its
      corresponding ``tool`` result.
    """
    if len(history) <= max_recent_messages:
        return history

    # Find a safe cut point: walk backward from the nominal split until we
    # land on a "user" role message so we never orphan a tool_call/result pair.
    nominal_split = len(history) - max_recent_messages
    cut = nominal_split
    while cut > 0 and history[cut].get("role") != "user":
        cut -= 1

    # If we can't find a user boundary (all older messages are tool turns), keep all.
    if cut == 0 and history[0].get("role") != "user":
        return history

    older_messages = history[:cut]
    recent_messages = history[cut:]

    # Summarize older interactions: keep more content for recent-older turns.
    summary_snippets: list[str] = []
    for idx, msg in enumerate(older_messages):
        role = msg.get("role", "")
        if role == "tool":
            continue  # tool results are captured via the assistant turn
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        # Keep more context for more-recent older turns
        chars = 160 if idx >= len(older_messages) - 4 else 80
        snippet = content[:chars] + ("..." if len(content) > chars else "")
        summary_snippets.append(f"{role.capitalize()}: {snippet}")

    if summary_snippets:
        summary_text = (
            "[Previous Conversation Summary: "
            + " | ".join(summary_snippets)
            + "]"
        )
        compacted: list[dict[str, Any]] = [{"role": "user", "content": summary_text}]
    else:
        compacted = []

    compacted.extend(recent_messages)
    return compacted
