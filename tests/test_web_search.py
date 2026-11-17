"""Unit tests for web search and page fetch tools."""

from unittest.mock import MagicMock, patch
from agent.tools.web_search import fetch_page, web_search
from agent.guardrails import assess_tool_risk, needs_approval, RISK_SAFE


def test_web_search_empty():
    """Verify web_search returns error for empty query."""
    res = web_search("   ")
    assert "ERROR" in res


def test_web_search_success():
    """Verify web_search formats results properly."""
    mock_results = [
        {"title": "OpenAI Careers", "href": "https://openai.com/careers", "body": "Join OpenAI."},
        {"title": "Stripe Internships", "href": "https://stripe.com/jobs", "body": "Intern at Stripe."}
    ]
    with patch("agent.tools.web_search._search_ddg", return_value=mock_results):
        res = web_search("tech internships 2026")
        assert "OpenAI Careers" in res
        assert "https://openai.com/careers" in res
        assert "Stripe Internships" in res


def test_fetch_page_invalid_url():
    """Verify fetch_page rejects invalid URLs."""
    res = fetch_page("ftp://bad.com")
    assert "ERROR" in res


def test_fetch_page_success():
    """Verify fetch_page strips HTML and extracts readable text."""
    html = b"<html><head><title>Job</title><script>alert(1)</script></head><body><h1>Software Engineer Intern</h1><p>We are hiring.</p></body></html>"
    mock_resp = MagicMock()
    mock_resp.read.return_value = html
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp):
        res = fetch_page("https://example.com/job")
        assert "Software Engineer Intern" in res
        assert "We are hiring" in res
        assert "alert(1)" not in res


def test_web_search_guardrails():
    """Verify web search and fetch tools are classified as RISK_SAFE."""
    risk_level, _ = assess_tool_risk("web_search", {"query": "test"})
    assert risk_level == RISK_SAFE
    assert needs_approval("web_search", {"query": "test"}) is False

    risk_level2, _ = assess_tool_risk("fetch_page", {"url": "https://test.com"})
    assert risk_level2 == RISK_SAFE
    assert needs_approval("fetch_page", {"url": "https://test.com"}) is False
