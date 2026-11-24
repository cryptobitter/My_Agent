"""Tests for Phase 3: Guardrails and Human-in-the-Loop (HITL) approval."""

import os
os.environ.setdefault("GEMINI_API_KEY", "fake-test-key")

import pytest
from pathlib import Path
from agent.config import WORKSPACE_DIR
from agent.guardrails import (
    RISK_SAFE,
    RISK_MEDIUM,
    RISK_HIGH,
    assess_tool_risk,
    needs_approval,
    request_human_approval,
)
from agent.llm import LLMResponse, ToolCall
import agent.loop
from agent.loop import run_agent


TEST_ARTIFACTS = {"approved.txt", "denied.txt", "existing.txt"}


@pytest.fixture(autouse=True)
def cleanup_test_artifacts():
    """Clean up only test-generated files in workspace, leaving user files safe."""
    yield
    for name in TEST_ARTIFACTS:
        target = WORKSPACE_DIR / name
        if target.exists():
            if target.is_file():
                target.unlink()
            elif target.is_dir():
                import shutil
                shutil.rmtree(target)


def test_guardrail_risk_assessment():
    """Test risk classification for read-only vs. mutating tools."""
    # Read-only tools must be SAFE
    assert assess_tool_risk("get_time", {})[0] == RISK_SAFE
    assert not needs_approval("get_time", {})

    assert assess_tool_risk("read_file", {"path": "data.txt"})[0] == RISK_SAFE
    assert not needs_approval("read_file", {"path": "data.txt"})

    assert assess_tool_risk("list_dir", {})[0] == RISK_SAFE
    assert not needs_approval("list_dir", {})

    # New file write is MEDIUM risk
    assert assess_tool_risk("write_file", {"path": "new_file.txt", "content": "hi"})[0] == RISK_MEDIUM
    assert needs_approval("write_file", {"path": "new_file.txt", "content": "hi"})

    # Existing file write is HIGH risk (destructive overwrite)
    (WORKSPACE_DIR / "existing.txt").write_text("old content", encoding="utf-8")
    assert assess_tool_risk("write_file", {"path": "existing.txt", "content": "new"})[0] == RISK_HIGH
    assert needs_approval("write_file", {"path": "existing.txt", "content": "new"})


def test_human_approval_prompts(monkeypatch):
    """Test user approval response parsing (yes vs. no)."""
    # User types 'y'
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert request_human_approval("write_file", {"path": "test.txt", "content": "code"}) is True

    # User types 'yes'
    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")
    assert request_human_approval("write_file", {"path": "test.txt", "content": "code"}) is True

    # User types 'n'
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    assert request_human_approval("write_file", {"path": "test.txt", "content": "code"}) is False

    # User presses Enter (default No)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert request_human_approval("write_file", {"path": "test.txt", "content": "code"}) is False


def test_agent_loop_when_human_approves(monkeypatch):
    """Integration: When user grants approval, tool executes normally."""
    call_count = 0

    def fake_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="c1", name="write_file", args={"path": "approved.txt", "content": "OK"})],
                input_tokens=20,
                output_tokens=10,
                finish_reason="STOP",
            )
        else:
            return LLMResponse(
                text="File approved.txt was successfully created.",
                tool_calls=[],
                input_tokens=40,
                output_tokens=15,
                finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_llm)
    # Simulate user approving action
    monkeypatch.setattr(agent.loop, "request_human_approval", lambda tool_name, args, **kw: True)

    result = run_agent("Create approved.txt")
    assert "successfully created" in result
    assert (WORKSPACE_DIR / "approved.txt").exists()


def test_shell_command_chaining_and_redirection_classified_high():
    """Verify commands with chaining or redirection are strictly HIGH risk."""
    dangerous_chaining = [
        "echo hi & del x",
        "echo hi && del x",
        "where x | del y",
        "del x & echo antigravity.exe",
        "start-process notepad",
        "echo hi; del x",
        "dir > output.txt",
        "type < input.txt",
        "echo `del x`",
        "echo $(del x)",
        "echo hi\ndel x",
    ]
    for cmd in dangerous_chaining:
        risk, _ = assess_tool_risk("run_shell", {"command": cmd})
        assert risk == RISK_HIGH, f"Expected HIGH risk for chained command: {cmd}"
        assert needs_approval("run_shell", {"command": cmd}) is True


def test_write_file_to_desktop_risk_when_file_exists(tmp_path, monkeypatch):
    """Verify write_file to desktop/ computes HIGH risk when file already exists on Desktop."""
    fake_desktop = tmp_path / "Desktop"
    fake_desktop.mkdir(parents=True, exist_ok=True)
    existing_desktop_file = fake_desktop / "test_doc.txt"
    existing_desktop_file.write_text("existing", encoding="utf-8")

    # Mock Path.home() so Desktop points to fake_desktop
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    # Overwriting existing desktop file must be HIGH risk
    risk, reason = assess_tool_risk("write_file", {"path": "desktop/test_doc.txt", "content": "updated"})
    assert risk == RISK_HIGH
    assert "Overwrites existing file" in reason

    # Creating a new non-existent desktop file is MEDIUM risk
    risk_new, reason_new = assess_tool_risk("write_file", {"path": "desktop/brand_new.txt", "content": "hello"})
    assert risk_new == RISK_MEDIUM
    assert "Creates new file" in reason_new


def test_agent_loop_when_human_denies(monkeypatch):
    """Integration: When user denies approval, tool does NOT execute and LLM recovers."""
    call_count = 0

    def fake_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="c1", name="write_file", args={"path": "denied.txt", "content": "secret"})],
                input_tokens=20,
                output_tokens=10,
                finish_reason="STOP",
            )
        else:
            # Model receives USER_DENIED in tool messages
            tool_msg = next((m for m in messages if m.get("role") == "tool"), None)
            assert tool_msg is not None
            assert "USER_DENIED" in tool_msg["content"]

            return LLMResponse(
                text="I understand you denied file creation. No changes were made.",
                tool_calls=[],
                input_tokens=50,
                output_tokens=20,
                finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_llm)
    # Simulate user rejecting action
    monkeypatch.setattr(agent.loop, "request_human_approval", lambda tool_name, args, **kw: False)

    result = run_agent("Create denied.txt")
    assert "No changes were made" in result
    # Verify file was NOT created on disk
    assert not (WORKSPACE_DIR / "denied.txt").exists()
