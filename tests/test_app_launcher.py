"""Unit tests for the universal application launcher tool."""

import subprocess
from unittest.mock import patch
from agent.tools.app_launcher import (
    get_running_apps,
    launch_app,
    list_installed_apps,
    scan_installed_apps,
)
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


def test_launch_app_with_url_args(monkeypatch):
    """Verify launch_app handles passing URLs or arguments."""
    executed_cmds = []

    def mock_popen(cmd, *args, **kwargs):
        executed_cmds.append(cmd)

    monkeypatch.setattr(subprocess, "Popen", mock_popen)

    # 1. Passing args explicitly
    res1 = launch_app("chrome", args="https://mail.google.com/mail/u/?authuser=adityarajput86046@gmail.com")
    assert "Successfully launched" in res1
    assert any("chrome" in str(c) and "adityarajput86046@gmail.com" in str(c) for c in executed_cmds)

    # 2. Passing arguments combined in app_name
    res2 = launch_app("chrome https://mail.google.com/mail/u/?authuser=adityarajput86046@gmail.com")
    assert "Successfully launched" in res2
    assert any("chrome" in str(c) for c in executed_cmds)


def test_chrome_profile_matching(monkeypatch):
    """Verify Chrome profile directory resolution by email or name."""
    from agent.tools.app_launcher import find_chrome_profile_directory, list_chrome_profiles

    sample_profiles = {
        "Default": {"directory": "Default", "name": "Aditya", "email": "2k24.cs1b.2412161@gmail.com"},
        "Profile 4": {"directory": "Profile 4", "name": "Aditya", "email": "adityarajput.86046@gmail.com"},
        "Profile 6": {"directory": "Profile 6", "name": "Google Developer Group", "email": "gdgoc.psit@gmail.com"},
    }
    monkeypatch.setattr("agent.tools.app_launcher.get_chrome_profiles", lambda: sample_profiles)

    # Match normalized email (dots ignored)
    assert find_chrome_profile_directory("adityarajput86046@gmail.com") == "Profile 4"
    assert find_chrome_profile_directory("gdgoc.psit@gmail.com") == "Profile 6"
    assert find_chrome_profile_directory("Profile 4") == "Profile 4"
    # Match aliases and numeric index
    assert find_chrome_profile_directory("personal") == "Profile 4"
    assert find_chrome_profile_directory("college") == "Default"
    assert find_chrome_profile_directory("1") == "Default"

    profiles_text = list_chrome_profiles()
    assert "Profile 4" in profiles_text
    assert "adityarajput.86046@gmail.com" in profiles_text


def test_launch_app_chrome_without_profile_blocks_bare_launch(monkeypatch):
    """Verify launch_app refuses bare Chrome and requires the agent to ask which profile."""
    sample_profiles = {
        "Default": {"directory": "Default", "name": "Aditya (College)", "email": "2k24.cs1b.2412161@gmail.com"},
        "Profile 4": {"directory": "Profile 4", "name": "Aditya (Personal)", "email": "adityarajput.86046@gmail.com"},
    }
    monkeypatch.setattr("agent.tools.app_launcher.get_chrome_profiles", lambda: sample_profiles)

    res = launch_app("chrome")
    assert "CHROME_PROFILE_REQUIRED" in res
    assert "Who's using Chrome?" in res
    assert "adityarajput.86046@gmail.com" in res


def test_launch_app_chrome_with_profile_launches_directly(monkeypatch):
    """Verify launch_app with profile_or_email launches Chrome directly with --profile-directory."""
    sample_profiles = {
        "Default": {"directory": "Default", "name": "Aditya (College)", "email": "2k24.cs1b.2412161@gmail.com"},
        "Profile 4": {"directory": "Profile 4", "name": "Aditya (Personal)", "email": "adityarajput.86046@gmail.com"},
    }
    monkeypatch.setattr("agent.tools.app_launcher.get_chrome_profiles", lambda: sample_profiles)

    executed_cmds = []

    def mock_popen(cmd, *args, **kwargs):
        executed_cmds.append(cmd)

    monkeypatch.setattr(subprocess, "Popen", mock_popen)

    res = launch_app("chrome", profile_or_email="adityarajput.86046@gmail.com")
    assert "Successfully launched" in res
    assert any('--profile-directory="Profile 4"' in str(c) for c in executed_cmds)


def test_get_running_apps(monkeypatch):
    """Verify get_running_apps parses and categorizes processes."""
    sample_json = (
        '[{"ProcessName": "brave", "MainWindowTitle": "WhatsApp - Brave"}, '
        '{"ProcessName": "Telegram", "MainWindowTitle": ""}, '
        '{"ProcessName": "svchost", "MainWindowTitle": ""}]'
    )
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: sample_json)

    output = get_running_apps()
    assert "Active Open Windows" in output
    assert "brave" in output
    assert "WhatsApp - Brave" in output
    assert "Running in Background" in output
    assert "Telegram" in output
    # Ensure system daemons are filtered out
    assert "svchost" not in output

    # Check guardrail classification
    risk_level, _ = assess_tool_risk("get_running_apps", {})
    assert risk_level == RISK_SAFE
    assert needs_approval("get_running_apps", {}) is False
