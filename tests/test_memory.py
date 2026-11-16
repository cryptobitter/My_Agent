"""Tests for Phase 5: Memory and Persistence (SQLite)."""

import os
os.environ.setdefault("GEMINI_API_KEY", "fake-test-key")

import pytest
from pathlib import Path
from agent.memory import (
    init_db,
    create_session,
    save_message,
    get_history,
    clear_session,
    list_sessions,
    compact_history,
)
from agent.llm import LLMResponse, ToolCall
import agent.loop
from agent.loop import run_agent


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Use an isolated SQLite database file for testing."""
    test_db = tmp_path / "test_memory.db"
    monkeypatch.setattr("agent.config.MEMORY_DB_PATH", test_db)
    monkeypatch.setattr("agent.memory.MEMORY_DB_PATH", test_db)
    init_db(test_db)
    return test_db


def test_session_lifecycle(temp_db):
    """Test creating, listing, and clearing sessions."""
    sid = create_session("test_sess_1", title="Test Thread", db_path=temp_db)
    assert sid == "test_sess_1"

    save_message(sid, {"role": "user", "content": "Hello Memory!"}, db_path=temp_db)
    save_message(sid, {"role": "assistant", "content": "Hi there!"}, db_path=temp_db)

    sessions = list_sessions(db_path=temp_db)
    assert len(sessions) >= 1
    found = next(s for s in sessions if s["session_id"] == "test_sess_1")
    assert found["message_count"] == 2

    # Clear session
    clear_session(sid, db_path=temp_db)
    history = get_history(sid, db_path=temp_db)
    assert len(history) == 0


def test_save_and_retrieve_all_message_types(temp_db):
    """Verify storing user, assistant with tool_calls, and tool response turns."""
    sid = "thread_types"

    # 1. User message
    save_message(sid, {"role": "user", "content": "What is the time?"}, db_path=temp_db)

    # 2. Assistant message with tool calls
    save_message(
        sid,
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "c1", "name": "get_time", "args": {}}],
        },
        db_path=temp_db,
    )

    # 3. Tool response message
    save_message(
        sid,
        {
            "role": "tool",
            "tool_call_id": "c1",
            "name": "get_time",
            "content": "2026-11-16 19:00:00",
        },
        db_path=temp_db,
    )

    history = get_history(sid, db_path=temp_db)
    assert len(history) == 3

    assert history[0]["role"] == "user"
    assert history[0]["content"] == "What is the time?"

    assert history[1]["role"] == "assistant"
    assert history[1]["tool_calls"][0]["name"] == "get_time"

    assert history[2]["role"] == "tool"
    assert history[2]["tool_call_id"] == "c1"
    assert history[2]["content"] == "2026-11-16 19:00:00"


def test_context_compaction():
    """Verify rolling context compactor summarizes older turns when history is long."""
    long_history = []
    for i in range(20):
        long_history.append({"role": "user", "content": f"User question {i}"})
        long_history.append({"role": "assistant", "content": f"Answer {i}"})

    compacted = compact_history(long_history, max_recent_messages=6)
    # Must contain 1 summary message + 6 recent messages = 7 items
    assert len(compacted) == 7
    assert "[Previous Conversation Summary:" in compacted[0]["content"]
    assert compacted[-1]["content"] == "Answer 19"


def test_agent_multi_turn_conversational_recall(temp_db, monkeypatch):
    """Integration: Agent recalls context from Turn 1 when answering Turn 2."""
    sid = "interactive_recall_session"
    turn = 0

    def fake_llm(messages, tools, system_prompt):
        nonlocal turn
        turn += 1
        if turn == 1:
            # Turn 1: User says my name is Alice
            return LLMResponse(
                text="Nice to meet you, Alice!",
                tool_calls=[],
                input_tokens=20,
                output_tokens=10,
                finish_reason="STOP",
            )
        else:
            # Turn 2: LLM must be able to see Alice from the history messages
            user_messages = [m for m in messages if m.get("role") == "user"]
            history_text = " ".join(m.get("content", "") for m in user_messages)
            assert "Alice" in history_text

            return LLMResponse(
                text="Your name is Alice.",
                tool_calls=[],
                input_tokens=50,
                output_tokens=10,
                finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_llm)

    # First turn
    res1 = run_agent("My name is Alice.", session_id=sid)
    assert "Alice" in res1

    # Second turn in the same session
    res2 = run_agent("What is my name?", session_id=sid)
    assert res2 == "Your name is Alice."

    # History in DB should now have 4 messages: (user, assistant, user, assistant)
    db_history = get_history(sid, db_path=temp_db)
    assert len(db_history) == 4
