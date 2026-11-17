"""Unit tests for the browser automation and auto-fill tool."""

from unittest.mock import MagicMock, patch
from agent.tools.browser_tools import browse_and_fill
from agent.guardrails import assess_tool_risk, needs_approval, RISK_MEDIUM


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
