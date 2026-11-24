"""Unit tests for the primary memory and system context module."""

from pathlib import Path
from unittest.mock import patch

from agent.context import (
    build_system_prompt,
    get_system_info,
    load_primary_rules,
    load_user_profile,
)
from agent.guardrails import assess_tool_risk, needs_approval, RISK_SAFE


def test_get_system_info():
    """Verify system info dictionary contains critical environment keys."""
    info = get_system_info()
    assert "os" in info
    assert "shell" in info
    assert "username" in info
    assert "python" in info
    assert "workspace" in info


def test_load_primary_rules(tmp_path: Path):
    """Verify rules load from file and create default if missing."""
    fake_rules_path = tmp_path / "RULES.md"
    with patch("agent.context.RULES_FILE_PATH", fake_rules_path):
        # Should create default
        content = load_primary_rules()
        assert "Primary Agent Rules" in content
        assert fake_rules_path.exists()

        # Should read custom content
        fake_rules_path.write_text("Custom User Rule 123", encoding="utf-8")
        custom_content = load_primary_rules()
        assert "Custom User Rule 123" in custom_content


def test_build_system_prompt():
    """Verify system prompt contains Windows guidelines and system context."""
    prompt = build_system_prompt()
    assert "System Environment Context" in prompt
    assert "Windows" in prompt
    assert "launch_app" in prompt
    assert "workspace" in prompt


def test_safe_app_launch_guardrail():
    """Verify safe app launches (like start chrome) are classified as RISK_SAFE."""
    risk_level, reason = assess_tool_risk("run_shell", {"command": "start chrome"})
    assert risk_level == RISK_SAFE
    assert "Safe desktop application launch" in reason

    # Safe app launch does not need approval
    assert needs_approval("run_shell", {"command": "start chrome"}) is False
    assert needs_approval("run_shell", {"command": "start notepad"}) is False
    assert needs_approval("run_shell", {"command": "start antigravity"}) is False
    assert needs_approval("run_shell", {"command": 'start "" "%LOCALAPPDATA%\\Programs\\antigravity\\Antigravity.exe"'}) is False


def test_load_user_profile_loads_fields():
    """Verify load_user_profile loads profile data and build_system_prompt injects non-sensitive fields."""
    profile = load_user_profile()
    assert isinstance(profile, dict)
    assert "target_roles" in profile or "email" in profile

    prompt = build_system_prompt()
    # Personal phone or CGPA should NOT be hardcoded in RULES.md or injected blindly
    rules_text = load_primary_rules()
    assert "8604672115" not in rules_text
    assert "CGPA" not in rules_text
    assert "Active User Profile" in prompt or "Target Roles" in prompt
