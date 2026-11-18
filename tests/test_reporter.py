"""Unit tests for the TaskReport execution reporting system."""

from pathlib import Path
from agent.reporter import ActionRecord, TaskReport


def test_task_report_no_actions():
    """Verify task report behaves properly when no tools were run."""
    report = TaskReport(goal="Hello world", session_id="test_sess")
    report.finalize(steps=1, total_tokens=150, status="Completed")

    assert report.has_actions() is False
    assert report.format_terminal_summary() == ""
    assert "No tools were executed" in report.format_markdown_report()


def test_task_report_with_actions(tmp_path: Path):
    """Verify task report logs actions, files, commands, and saves reports."""
    report = TaskReport(goal="Create a script and search internships", session_id="test_sess")

    # Record multiple tools
    report.record_action(
        step=1,
        tool_name="web_search",
        args={"query": "AI Engineer Intern"},
        result="Found 5 postings",
        status="success",
    )
    report.record_action(
        step=2,
        tool_name="write_file",
        args={"path": "workspace/app.py", "content": "print('hello')"},
        result="Successfully wrote 20 bytes to workspace/app.py",
        status="success",
    )
    report.record_action(
        step=3,
        tool_name="run_shell",
        args={"command": "python app.py"},
        result="hello",
        status="success",
    )

    report.finalize(steps=3, total_tokens=1850, status="Completed")

    assert report.has_actions() is True
    assert "workspace/app.py" in report.get_files_affected()
    assert "python app.py" in report.get_commands_run()
    assert any("AI Engineer Intern" in act for act in report.get_web_activity())

    # Check terminal formatting
    term_summary = report.format_terminal_summary()
    assert "TASK EXECUTION REPORT" in term_summary
    assert "Completed (3 steps | 1,850 tokens" in term_summary
    assert "[web_search]" in term_summary
    assert "[write_file]" in term_summary
    assert "[run_shell]" in term_summary

    # Check saving reports
    latest_file, archive_file = report.save_report(base_workspace=tmp_path)
    assert latest_file.exists()
    assert archive_file.exists()

    content = latest_file.read_text(encoding="utf-8")
    assert "# Task Execution Report" in content
    assert "Create a script and search internships" in content
    assert "### 1. Tool: `web_search`" in content
    assert "### 2. Tool: `write_file`" in content
    assert "### 3. Tool: `run_shell`" in content
