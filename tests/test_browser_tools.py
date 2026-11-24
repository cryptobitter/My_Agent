"""Unit tests for the browser automation and auto-fill tool."""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from agent.tools.browser_tools import browse_and_fill, _resolve_upload_path
from agent.guardrails import assess_tool_risk, needs_approval, RISK_MEDIUM
from agent.config import WORKSPACE_DIR


def test_browse_and_fill_invalid_url():
    """Verify browse_and_fill rejects invalid URLs."""
    res = browse_and_fill("bad_url")
    assert "ERROR" in res


def test_browse_and_fill_missing_file():
    """Verify browse_and_fill returns error when resume file does not exist."""
    res = browse_and_fill("https://example.com", file_path="non_existent_resume_xyz.pdf")
    assert "ERROR" in res
    assert "was not found" in res


def test_browse_and_fill_guardrails():
    """Verify browse_and_fill is classified as RISK_MEDIUM."""
    risk_level, reason = assess_tool_risk("browse_and_fill", {"url": "https://careers.google.com"})
    assert risk_level == RISK_MEDIUM
    assert "Fills form fields in browser" in reason


def test_browse_and_fill_rejects_file_path_outside_workspace(tmp_path):
    """Phase 8: file_path outside workspace/ must be rejected."""
    # Create a real file outside workspace/
    outside_file = tmp_path / "secret.pdf"
    outside_file.write_bytes(b"%PDF-1.4 secret content")

    # Pass its absolute path as file_path
    res = browse_and_fill("https://example.com", file_path=str(outside_file))
    assert "ERROR" in res
    assert "outside workspace" in res.lower() or "was not found" in res.lower()


def test_resolve_upload_path_rejects_absolute_outside_workspace(tmp_path):
    """_resolve_upload_path must reject absolute paths outside workspace/."""
    outside_file = tmp_path / "resume_outside.pdf"
    outside_file.write_bytes(b"data")

    resolved, error = _resolve_upload_path(str(outside_file))
    assert resolved is None
    assert error is not None
    assert "outside workspace" in error.lower()


def test_resolve_upload_path_accepts_workspace_relative(tmp_path, monkeypatch):
    """_resolve_upload_path must accept relative paths that resolve inside workspace/."""
    # Temporarily point WORKSPACE_DIR at tmp_path
    import agent.tools.browser_tools as bt
    original = bt.WORKSPACE_DIR
    monkeypatch.setattr(bt, "WORKSPACE_DIR", tmp_path)

    test_resume = tmp_path / "resume.pdf"
    test_resume.write_bytes(b"%PDF-1.4")

    resolved, error = _resolve_upload_path("resume.pdf")
    assert error is None
    assert resolved is not None
    assert resolved.name == "resume.pdf"

    monkeypatch.setattr(bt, "WORKSPACE_DIR", original)


def test_browse_and_fill_stub_runs_without_playwright(monkeypatch):
    """With AGENT_BROWSER_TESTING=1, browse_and_fill returns a stub without real browser."""
    monkeypatch.setenv("AGENT_BROWSER_TESTING", "1")
    # Re-import to pick up env var (the flag is read at call time via os.environ.get)
    res = browse_and_fill("https://example.com", fields={"email": "test@example.com"})
    assert "TEST STUB" in res
    assert "example.com" in res
