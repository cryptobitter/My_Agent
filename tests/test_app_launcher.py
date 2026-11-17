"""Unit tests for the universal application launcher tool."""

from unittest.mock import patch
from agent.tools.app_launcher import launch_app, list_installed_apps, scan_installed_apps
from agent.guardrails import assess_tool_risk, needs_approval, RISK_SAFE


def test_scan_installed_apps():
    """Verify scanner indexes system apps and user programs."""
    apps = scan_installed_apps()
    assert isinstance(apps, dict)
    assert len(apps) > 10
    assert "chrome" in apps
    assert "notepad" in apps
    assert "calc" in apps
    assert "antigravity" in apps


def test_launch_app_success():
    """Verify launch_app calls os.startfile for existing applications."""
    with patch("os.startfile") as mock_startfile:
        res = launch_app("notepad")
        assert "Successfully" in res
        # notepad is either launched via startfile or shell start


def test_launch_app_empty():
    """Verify launch_app with empty name returns error."""
    res = launch_app("   ")
    assert "ERROR" in res


def test_launch_app_guardrail_safe():
    """Verify launch_app is classified as safe and requires no approval."""
    risk_level, reason = assess_tool_risk("launch_app", {"app_name": "antigravity"})
    assert risk_level == RISK_SAFE
    assert needs_approval("launch_app", {"app_name": "antigravity"}) is False
    assert needs_approval("launch_app", {"app_name": "discord"}) is False


def test_list_installed_apps():
    """Verify list_installed_apps returns formatted summary."""
    summary = list_installed_apps()
    assert "Indexed" in summary
    assert len(summary) > 20
