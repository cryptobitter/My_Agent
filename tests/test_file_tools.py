"""Tests for Phase 2: Local file tools and workspace sandbox security."""

import os
# Ensure dummy environment variable is set so config loads without real credentials in tests
os.environ.setdefault("GEMINI_API_KEY", "fake-test-key")

import pytest
from pathlib import Path
from agent.config import WORKSPACE_DIR
from agent.tools import run_tool
from agent.tools.file_tools import list_dir, read_file, search_files, write_file, _resolve_safe_path
from agent.llm import LLMResponse, ToolCall
import agent.loop
from agent.loop import run_agent


# Known test-generated files and folders to clean up without touching user files
TEST_ARTIFACTS = {"test.txt", "agent_output.txt", "alpha.txt", "sub", "subfolder"}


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


def test_write_and_read_file():
    """Verify write_file creates a file and read_file retrieves its contents."""
    write_res = write_file("test.txt", "Hello Agent World!")
    assert "Successfully wrote" in write_res

    read_res = read_file("test.txt")
    assert read_res == "Hello Agent World!"


def test_write_file_nested_subdirectories():
    """Verify write_file automatically creates nested parent directories."""
    write_res = write_file("sub/nested/deep/note.md", "# Deep Note")
    assert "Successfully wrote" in write_res

    read_res = read_file("sub/nested/deep/note.md")
    assert read_res == "# Deep Note"


def test_list_dir():
    """Verify list_dir displays files and directories properly."""
    write_file("alpha.txt", "123")
    write_file("subfolder/beta.txt", "456")

    listing = list_dir(".")
    assert "[FILE] alpha.txt" in listing
    assert "[DIR]  subfolder/" in listing


def test_security_sandbox_path_traversal_blocked():
    """Verify that attempting to escape the workspace via '../' is strictly blocked."""
    # Direct function call must return an error via run_tool or raise PermissionError in resolver
    with pytest.raises(PermissionError):
        _resolve_safe_path("../../passwords.txt")

    # Safe run_tool wrapper must catch and return an ERROR string without crashing
    res = run_tool("read_file", {"path": "../../passwords.txt"})
    assert "ERROR" in res
    assert "escapes the allowed workspace boundary" in res

    write_err = run_tool("write_file", {"path": "../hacked.txt", "content": "malicious"})
    assert "ERROR" in write_err
    assert "escapes the allowed workspace boundary" in write_err


def test_agent_loop_with_file_tool(monkeypatch):
    """Integration test: Agent uses write_file tool and returns confirmation."""
    call_count = 0

    def fake_call_llm(messages, tools, system_prompt):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First step: LLM asks to write a file
            return LLMResponse(
                text=None,
                tool_calls=[
                    ToolCall(
                        id="call_wf_1",
                        name="write_file",
                        args={"path": "agent_output.txt", "content": "Autonomous agents rock!"},
                    )
                ],
                input_tokens=30,
                output_tokens=15,
                finish_reason="STOP",
            )
        else:
            # Second step: LLM sees the tool output and replies to user
            tool_msg = next((m for m in messages if m.get("role") == "tool"), None)
            assert tool_msg is not None
            assert "Successfully wrote" in tool_msg["content"]

            return LLMResponse(
                text="I have saved 'agent_output.txt' to your workspace.",
                tool_calls=[],
                input_tokens=50,
                output_tokens=20,
                finish_reason="STOP",
            )

    monkeypatch.setattr(agent.loop, "call_llm", fake_call_llm)
    monkeypatch.setattr(agent.loop, "request_human_approval", lambda tool_name, args, **kw: True)

    result = run_agent("Save a note for me")
    assert call_count == 2
    assert "I have saved 'agent_output.txt'" in result

    # Check file actually exists in workspace
    created_file = WORKSPACE_DIR / "agent_output.txt"
    assert created_file.exists()
    assert created_file.read_text(encoding="utf-8") == "Autonomous agents rock!"


def test_search_files():
    """Verify search_files locates keyword occurrences across files."""
    write_file("search_test.txt", "def calculate_factorial(n):\n    return 1 if n <= 1 else n * calculate_factorial(n - 1)")
    try:
        res = search_files(query="factorial")
        assert "search_test.txt" in res
        assert "calculate_factorial" in res

        not_found = search_files(query="nonexistent_xyz")
        assert "No matches found" in not_found
    finally:
        target = WORKSPACE_DIR / "search_test.txt"
        if target.exists():
            target.unlink()
