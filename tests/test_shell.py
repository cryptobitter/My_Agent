"""Tests for Phase 4: Shell execution tool and safety features."""

import os
os.environ.setdefault("GEMINI_API_KEY", "fake-test-key")

import sys
import pytest
from agent.config import WORKSPACE_DIR
from agent.tools.shell import run_shell
from agent.guardrails import assess_tool_risk, needs_approval
from agent.llm import LLMResponse, ToolCall
import agent.loop
from agent.loop import run_agent


def test_run_shell_success():
    """Verify executing a basic python command returns expected output."""
    output = run_shell('python -c "print(40 + 2)"')
    assert "42" in output


def test_run_shell_cwd_is_workspace():
    """Verify commands execute with current working directory set strictly to workspace/."""
    output = run_shell('python -c "import os; print(os.path.basename(os.getcwd()))"')
    assert "workspace" in output.strip()


def test_run_shell_nonzero_exit():
    """Verify failed commands capture non-zero exit codes and stderr."""
    output = run_shell('python -c "import sys; sys.stderr.write(\'err_msg\'); sys.exit(7)"')
    assert "Command failed with exit code 7" in output
    assert "err_msg" in output


def test_run_shell_blocks_dangerous_commands():
    """Verify blatantly destructive system commands are blocked outright."""
    res1 = run_shell("shutdown /s /t 0")
    assert "ERROR: Command 'shutdown /s /t 0' is blocked by security policy" in res1

    res2 = run_shell("format d:")
    assert "ERROR: Command 'format d:' is blocked by security policy" in res2


def test_run_shell_does_not_block_harmless_format():
    """Verify harmless commands using Python .format() or git format-patch are not blocked."""
    output = run_shell('python -c "print(\'{}\'.format(1))"')
    assert "1" in output
    assert "blocked by security policy" not in output


def test_run_shell_timeout(monkeypatch):
    """Verify commands that exceed timeout are caught safely."""
    # Temporarily set timeout to 1 second for fast testing
    monkeypatch.setattr("agent.tools.shell.DEFAULT_TIMEOUT_SECONDS", 1)
    output = run_shell('python -c "import time; time.sleep(3)"')
    assert "ERROR: Command timed out after 1 seconds." in output


def test_run_shell_output_truncation():
    """Verify massive output is truncated to prevent LLM token overflow."""
    output = run_shell('python -c "print(\'A\' * 5000)"')
    assert "Output truncated" in output
    assert len(output) < 3500


def test_run_shell_guardrail_classification():
    """Verify run_shell is classified as HIGH risk and requires human approval."""
    risk, reason = assess_tool_risk("run_shell", {"command": "python test.py"})
    assert risk == "HIGH"
    assert "Executes terminal command" in reason
    assert needs_approval("run_shell", {"command": "python test.py"}) is True


def test_agent_loop_runs_shell(monkeypatch):
    """Integration: Agent calls run_shell and responds with command output."""
    call_count = 0

    def fake_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return LLMResponse(
                text=None,
                tool_calls=[ToolCall(id="c_sh_1", name="run_shell", args={"command": 'python -c "print(\'Agent Online\')"' })],
                input_tokens=25,
                output_tokens=15,
                finish_reason="STOP",
            )
        else:
            tool_msg = next((m for m in messages if m.get("role") == "tool"), None)
            assert tool_msg is not None
            assert "Agent Online" in tool_msg["content"]

            return LLMResponse(
                text="The script executed and returned 'Agent Online'.",
                tool_calls=[],
                input_tokens=45,
                output_tokens=20,
                finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_llm)
    # Auto-approve in test
    monkeypatch.setattr(agent.loop, "request_human_approval", lambda tool_name, args, **kw: True)

    result = run_agent("Test shell command")
    assert "The script executed and returned 'Agent Online'" in result
