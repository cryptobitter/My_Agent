"""Guardrails and Human Approval Module (Phase 3).

This module implements safety policies and human-in-the-loop (HITL) authorization:
1. Risk Assessment: Evaluates whether a requested tool call is safe (read-only)
   or risky (mutates filesystem, overwrites data, or executes system commands).
2. Human-in-the-Loop Approval: Prompts the user in the terminal for confirmation
   before executing potentially destructive actions.
3. Safe Rejection Recovery: If the user denies permission, returns a structured
   message to the LLM so it can gracefully apologize or adapt its plan.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any
from agent.config import AUTO_APPROVE, WORKSPACE_DIR


# Define risk tiers for tools
RISK_SAFE = "SAFE"      # Read-only operations (get_time, read_file, list_dir)
RISK_MEDIUM = "MEDIUM"  # Creating new files in workspace
RISK_HIGH = "HIGH"      # Overwriting existing files, deleting, or executing shell

# Pluggable approval handler (e.g. for Telegram bot or automated tests)
_approval_handler: Callable[[str, dict[str, Any], str, str], bool] | None = None


def set_approval_handler(
    handler: Callable[[str, dict[str, Any], str, str], bool] | None,
) -> None:
    """Set a custom authorization callback for headless or messaging channels.

    Signature: handler(tool_name, args, risk_level, reason) -> bool
    """
    global _approval_handler
    _approval_handler = handler


def assess_tool_risk(tool_name: str, args: dict[str, Any]) -> tuple[str, str]:
    """Classify the risk level of a tool call and return a human-readable reason.

    Returns:
        tuple of (risk_level, reason_description)
    """
    if tool_name in ("get_time", "read_file", "list_dir", "search_files", "search", "launch_app", "get_running_apps", "list_chrome_profiles", "web_search", "fetch_page"):
        return RISK_SAFE, "Read-only inspection, search, or application launch operation."

    if tool_name == "browse_and_fill":
        url = args.get("url", "")
        return RISK_MEDIUM, f"Fills form fields in browser for: {url}."

    if tool_name == "write_file":
        rel_path = args.get("path", "")
        clean_path = rel_path.lstrip("\\/") if rel_path else "."
        target_path = (WORKSPACE_DIR / clean_path).resolve()

        if target_path.exists():
            return RISK_HIGH, f"Overwrites existing file '{rel_path}'."
        return RISK_MEDIUM, f"Creates new file '{rel_path}' in workspace."

    if tool_name == "run_shell":
        cmd = args.get("command", "").strip()
        cmd_lower = cmd.lower()
        safe_prefixes = (
            "start chrome",
            "start msedge",
            "start brave",
            "start notepad",
            "start calc",
            "start explorer",
            "start antigravity",
            "start \"\" \"%localappdata%\\programs\\antigravity",
            "start-process",
            "python --version",
            "where ",
            "echo ",
        )
        if any(cmd_lower.startswith(p) for p in safe_prefixes) or "antigravity.exe" in cmd_lower:
            return RISK_SAFE, f"Safe desktop application launch or query: '{cmd}'."

        return RISK_HIGH, f"Executes terminal command: '{cmd}' in workspace."

    # Unknown or future tools default to HIGH risk for safety
    return RISK_HIGH, f"Unknown or unclassified tool '{tool_name}'."


def needs_approval(tool_name: str, args: dict[str, Any]) -> bool:
    """Determine whether a tool invocation requires explicit human authorization.

    Policy:
    - If AUTO_APPROVE is enabled, all actions are authorized automatically.
    - If a tool is not registered, do not prompt (run_tool handles unknown tools safely).
    - SAFE tools (read-only, safe app launch) run automatically without interrupting the user.
    - MEDIUM & HIGH risk tools (e.g., file writes/overwrites) require confirmation.
    """
    if AUTO_APPROVE:
        return False

    from agent.tools import REGISTRY

    if tool_name not in REGISTRY:
        return False

    risk_level, _ = assess_tool_risk(tool_name, args)
    return risk_level in (RISK_MEDIUM, RISK_HIGH)


def request_human_approval(tool_name: str, args: dict[str, Any]) -> bool:
    """Prompt the user in the terminal or via custom handler to authorize a risky tool call.

    Returns:
        True if the user grants permission ('y' or 'yes'), False otherwise.
    """
    risk_level, reason = assess_tool_risk(tool_name, args)

    # Delegate to custom handler if registered (e.g. Telegram or automated runner)
    if _approval_handler is not None:
        return _approval_handler(tool_name, args, risk_level, reason)

    print("\n" + "=" * 64)
    print(f" [GUARDRAIL ALERT] Human Approval Required ({risk_level} RISK)")
    print("=" * 64)
    print(f" Tool:   {tool_name}")
    print(f" Reason: {reason}")

    # Display preview of arguments if writing content
    if tool_name == "write_file":
        path = args.get("path", "")
        content = args.get("content", "")
        preview_lines = content.strip().splitlines()[:4]
        preview_text = "\n".join(f"   | {line}" for line in preview_lines)
        if len(content.strip().splitlines()) > 4:
            preview_text += "\n   | ... (truncated)"
        print(f" Target: workspace/{path}")
        print(" Preview:")
        print(preview_text)

    if tool_name == "run_shell":
        cmd = args.get("command", "")
        print(f" Command: {cmd}")
        print(" Working Directory: workspace/")

    print("-" * 64)

    try:
        choice = input(" Authorize this action? [y/N]: ").strip().lower()
        is_approved = choice in ("y", "yes")
    except (KeyboardInterrupt, EOFError):
        # Treat interrupt or closed input as rejection
        is_approved = False

    if is_approved:
        print(" -> Authorized by user. Executing tool...\n")
    else:
        print(" -> Denied by user. Cancelling tool execution.\n")

    return is_approved
