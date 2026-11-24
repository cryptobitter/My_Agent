"""Unit tests for Phase 7: Append-Only Audit Log."""

import json
from pathlib import Path
from unittest.mock import patch
import pytest

from agent.audit import (
    AUDIT_LOG_PATH,
    AuditTimer,
    _redact_args,
    log_tool_call,
)
from agent.llm import LLMResponse, ToolCall
import agent.loop
from agent.loop import run_agent


def test_redact_args_sensitive_keys():
    """Verify secret keys are redacted and harmless keys are kept intact."""
    args = {
        "api_key": "secret123",
        "user_token": "tok_xyz",
        "auth_password": "mypassword",
        "credential_blob": "creds",
        "normal_arg": "hello_world",
        "nested": {
            "token": "nested_secret",
            "file": "path.txt",
        },
    }
    redacted = _redact_args(args)
    assert redacted["api_key"] == "<redacted>"
    assert redacted["user_token"] == "<redacted>"
    assert redacted["auth_password"] == "<redacted>"
    assert redacted["credential_blob"] == "<redacted>"
    assert redacted["normal_arg"] == "hello_world"
    assert redacted["nested"]["token"] == "<redacted>"
    assert redacted["nested"]["file"] == "path.txt"


def test_log_tool_call_appends_valid_json(tmp_path, monkeypatch):
    """Verify log_tool_call writes append-only JSONL entries with all required fields."""
    test_log = tmp_path / "test_audit.jsonl"
    monkeypatch.setattr("agent.audit.AUDIT_LOG_PATH", test_log)

    log_tool_call(
        session_id="sess_123",
        tool="write_file",
        args={"rel_path": "test.txt", "content": "hi", "api_token": "should_be_redacted"},
        risk_level="MEDIUM",
        approval_decision="approved",
        source="terminal",
        result_status="success",
        duration_ms=45.2,
    )

    log_tool_call(
        session_id="sess_123",
        tool="run_shell",
        args={"command": "where python"},
        risk_level="SAFE",
        approval_decision="auto",
        source="telegram",
        result_status="success",
        duration_ms=120.0,
    )

    lines = test_log.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2

    entry1 = json.loads(lines[0])
    assert entry1["session_id"] == "sess_123"
    assert entry1["tool"] == "write_file"
    assert entry1["risk_level"] == "MEDIUM"
    assert entry1["approval_decision"] == "approved"
    assert entry1["source"] == "terminal"
    assert entry1["result_status"] == "success"
    assert entry1["duration_ms"] == 45.2
    assert entry1["args"]["api_token"] == "<redacted>"
    assert "timestamp" in entry1

    entry2 = json.loads(lines[1])
    assert entry2["tool"] == "run_shell"
    assert entry2["source"] == "telegram"
    assert entry2["approval_decision"] == "auto"


def test_audit_timer_context_manager(tmp_path, monkeypatch):
    """Verify AuditTimer measures elapsed time and logs appropriately on write."""
    test_log = tmp_path / "test_audit_timer.jsonl"
    monkeypatch.setattr("agent.audit.AUDIT_LOG_PATH", test_log)

    with AuditTimer(
        session_id="sess_timer",
        tool="get_time",
        args={},
        risk_level="SAFE",
        approval_decision="auto",
        source="terminal",
    ) as timer:
        # simulate small work
        pass

    timer.write(result_status="success")

    lines = test_log.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["tool"] == "get_time"
    assert entry["duration_ms"] >= 0.0


def test_agent_loop_logs_audit_entries(tmp_path, monkeypatch):
    """Integration: Tool calls and user denials in the agent loop write audit records."""
    test_log = tmp_path / "loop_audit.jsonl"
    monkeypatch.setattr("agent.audit.AUDIT_LOG_PATH", test_log)

    call_count = 0

    def fake_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="c1", name="get_time", args={})],
                input_tokens=10,
                output_tokens=5,
                finish_reason="STOP",
            )
        return LLMResponse(
            text="Done",
            tool_calls=[],
            input_tokens=10,
            output_tokens=5,
            finish_reason="STOP",
        )

    monkeypatch.setattr(agent.loop, "call_llm", fake_llm)

    res = run_agent("What time is it?", session_id="tg_12345")
    assert "Done" in res

    lines = test_log.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) >= 1
    record = json.loads(lines[0])
    assert record["tool"] == "get_time"
    assert record["source"] == "telegram"  # tg_ session prefix identifies telegram source
    assert record["approval_decision"] == "auto"
    assert record["result_status"] == "success"
