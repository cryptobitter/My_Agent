"""Unit tests for the emergency abort and killswitch system."""

from unittest.mock import MagicMock
import pytest

from agent.emergency import (
    get_abort_reason,
    is_abort_requested,
    request_abort,
    reset_abort,
    start_emergency_listener,
    stop_emergency_listener,
)
from agent.llm import LLMResponse, ToolCall
import agent.loop
from agent.loop import run_agent


def test_emergency_state_management():
    """Verify reset, request, and reason tracking."""
    reset_abort()
    assert is_abort_requested() is False

    request_abort("Test trigger")
    assert is_abort_requested() is True
    assert "Test trigger" in get_abort_reason()

    reset_abort()
    assert is_abort_requested() is False


def test_agent_aborts_on_emergency_trigger(monkeypatch):
    """Verify run_agent halts immediately when abort is signaled."""
    reset_abort()

    call_count = 0

    def fake_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        # Signal abort right on step 1
        request_abort("HotKey Ctrl+Shift+S")
        return LLMResponse(
            text=None,
            tool_calls=[ToolCall(id="call_time_1", name="get_time", args={})],
            input_tokens=25,
            output_tokens=10,
            finish_reason="STOP",
        )

    monkeypatch.setattr(agent.loop, "call_llm", fake_llm)

    result = run_agent("Do something dangerous")
    assert "EMERGENCY STOP" in result
    assert "HotKey Ctrl+Shift+S" in result
    reset_abort()


def test_keyboard_interrupt_caught_gracefully(monkeypatch):
    """Verify KeyboardInterrupt (Ctrl+C) cancels task cleanly without crashing."""
    reset_abort()

    def fake_interrupt(messages, tools, system_prompt):
        raise KeyboardInterrupt()

    monkeypatch.setattr(agent.loop, "call_llm", fake_interrupt)

    result = run_agent("Interrupt me")
    assert "EMERGENCY STOP" in result
    assert "Ctrl+C" in result
    reset_abort()
