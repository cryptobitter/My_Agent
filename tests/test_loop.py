"""Tests for the agent loop using monkeypatched LLM responses."""

import os
# Ensure dummy environment variable is set so config loads without real credentials in tests
os.environ.setdefault("GEMINI_API_KEY", "fake-test-key")

from unittest.mock import MagicMock, patch
import pytest

from agent.llm import LLMResponse, ToolCall
import agent.loop
from agent.loop import run_agent


def test_agent_immediate_text(monkeypatch):
    """1. The agent returns text immediately when the fake LLM makes no tool call."""
    fake_response = LLMResponse(
        text="Hello! How can I help you today?",
        tool_calls=[],
        input_tokens=15,
        output_tokens=10,
        finish_reason="STOP",
    )
    monkeypatch.setattr(
        agent.loop,
        "call_llm",
        lambda messages, tools, system_prompt: fake_response,
    )

    result = run_agent("Hi")
    assert result == "Hello! How can I help you today!" or result == "Hello! How can I help you today?"


def test_agent_runs_get_time(monkeypatch):
    """2. The agent runs get_time when requested, then returns the final answer."""
    call_count = 0

    def fake_call_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="call_time_1", name="get_time", args={})],
                input_tokens=25,
                output_tokens=12,
                finish_reason="STOP",
            )
        else:
            tool_msg = next((m for m in messages if m.get("role") == "tool"), None)
            assert tool_msg is not None
            assert tool_msg["name"] == "get_time"
            assert len(tool_msg["content"]) > 0

            return LLMResponse(
                text=f"The current date and time is {tool_msg['content']}.",
                tool_calls=[],
                input_tokens=45,
                output_tokens=18,
                finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_call_llm)

    result = run_agent("What time is it?")
    assert call_count == 2
    assert "The current date and time is" in result


def test_unknown_tool_recovers(monkeypatch):
    """3. An unknown tool name returns an ERROR string and the loop continues."""
    call_count = 0

    def fake_call_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="call_bad_1", name="unknown_search_tool", args={"q": "test"})],
                input_tokens=30,
                output_tokens=15,
                finish_reason="STOP",
            )
        else:
            tool_msg = next((m for m in messages if m.get("role") == "tool"), None)
            assert tool_msg is not None
            assert "ERROR: Unknown tool 'unknown_search_tool'" in tool_msg["content"]

            return LLMResponse(
                text="The search tool is unavailable, but I can assist directly.",
                tool_calls=[],
                input_tokens=60,
                output_tokens=20,
                finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_call_llm)

    result = run_agent("Search something")
    assert call_count == 2
    assert "The search tool is unavailable" in result


def test_loop_stops_at_max_steps(monkeypatch):
    """4. The loop stops at MAX_STEPS if the fake LLM keeps requesting tools forever."""
    step_count = 0

    def fake_infinite_tools(messages, tools, system_prompt):
        nonlocal step_count
        step_count += 1
        return LLMResponse(
            text=None,
            tool_calls=[ToolCall(id=f"call_{step_count}", name="get_time", args={})],
            input_tokens=10,
            output_tokens=5,
            finish_reason="STOP",
        )

    monkeypatch.setattr(agent.loop, "call_llm", fake_infinite_tools)

    result = run_agent("Please loop forever")
    assert step_count == agent.loop.MAX_STEPS
    assert "Agent stopped: step limit reached" in result


def test_tainted_run_forces_approval_even_with_auto_approve(monkeypatch):
    """Phase 8: After untrusted web content is read, MEDIUM/HIGH tools need approval even
    when AUTO_APPROVE=True, and the approval message mentions web content."""
    import agent.guardrails as guardrails

    # Simulate AUTO_APPROVE=True
    monkeypatch.setattr(guardrails, "AUTO_APPROVE", True)
    monkeypatch.setattr(agent.loop, "AUTO_APPROVE", True, raising=False)

    approval_calls: list[dict] = []

    def fake_approval(tool_name, args, extra_note=""):
        approval_calls.append({"tool_name": tool_name, "extra_note": extra_note})
        return False  # deny so loop can exit

    monkeypatch.setattr(agent.loop, "request_human_approval", fake_approval)

    call_count = 0

    def fake_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First step: call web_search -> returns untrusted content, sets tainted=True
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="c1", name="web_search", args={"query": "jobs"})],
                input_tokens=10, output_tokens=5, finish_reason="STOP",
            )
        else:
            # Second step (after tainted): call write_file (MEDIUM/HIGH) which must trigger approval
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="c2", name="write_file",
                                     args={"rel_path": "out.txt", "content": "data"})],
                input_tokens=10, output_tokens=5, finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_llm)

    # Patch web_search to return untrusted-tagged output
    from agent.tools.web_search import _UNTRUSTED_MARKER
    monkeypatch.setattr(
        agent.loop, "run_tool",
        lambda name, args: (
            f"{_UNTRUSTED_MARKER} source=\"web_search\">\nsome job result\n</untrusted_web_content>"
            if name == "web_search"
            else "written"
        ),
    )

    run_agent("Search for jobs then write results")

    # The write_file call must have triggered approval with a web-content note
    assert any(
        "web content" in (call.get("extra_note") or "").lower()
        for call in approval_calls
    ), f"Expected taint approval note, got: {approval_calls}"
