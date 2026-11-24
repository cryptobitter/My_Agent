"""Guardrails and Human Approval Module (Phase 3).

This module implements safety policies and human-in-the-loop (HITL) authorization:
1. Risk Assessment: Evaluates whether a requested tool call is safe (read-only)
   or risky (mutates filesystem, overwrites data, or executes system commands).
2. Human-in-the-Loop Approval: Prompts the user in the terminal for confirmation
   before executing potentially destructive actions.
3. Safe Rejection Recovery: If the user denies permission, returns a structured
   message to the LLM so it can gracefully apologize or adapt its plan.
"""

import re
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any
from agent.config import AUTO_APPROVE, WORKSPACE_DIR

# Define risk tiers for tools
RISK_SAFE = "SAFE"      # Read-only operations (get_time, read_file, list_dir)
RISK_LOW = RISK_SAFE    # Alias for use in loop.py taint gate
RISK_MEDIUM = "MEDIUM"  # Creating new files in workspace or safe form fills
RISK_HIGH = "HIGH"      # Overwriting existing files, deleting, executing shell, or submitting forms

# Chaining, redirection, subshell, and interpolation characters
_CHAINING_OR_REDIRECT_CHARS = set("&|;><`$\n\r")

# Exact allowlisted application names for safe 'start <app>' commands
_SAFE_APP_NAMES = {
    "chrome",
    "msedge",
    "brave",
    "notepad",
    "calc",
    "calculator",
    "explorer",
    "antigravity",
}


def _is_safe_shell_command(cmd: str) -> bool:
    """Determine whether a shell command is strictly in the safe allowlist without chaining."""
    cmd_clean = cmd.strip()
    if not cmd_clean:
        return False

    # 1. Reject ANY command containing chaining, redirection, or subshell characters
    if any(ch in cmd_clean for ch in _CHAINING_OR_REDIRECT_CHARS):
        return False

    # 2. Tokenize command safely using shlex
    try:
        tokens = shlex.split(cmd_clean, posix=False)
    except Exception:
        return False

    if not tokens:
        return False

    clean_tokens = [t.strip('"').strip("'") for t in tokens if t]
    if not clean_tokens:
        return False

    first = clean_tokens[0].lower()

    # 3. Exact allowlist checks

    # 'python --version' or 'python3 --version'
    if first in ("python", "python3") and clean_tokens[1:] == ["--version"]:
        return True

    # 'where <binary>' (strictly 1 argument, alphanumeric)
    if first == "where" and len(clean_tokens) == 2:
        target = clean_tokens[1]
        if re.match(r"^[a-zA-Z0-9_\.-]+$", target):
            return True

    # 'echo <words>' (chaining/redirection was already rejected above)
    if first == "echo":
        return True

    # 'start <app>' where app is in _SAFE_APP_NAMES
    # Note: start-process is explicitly REMOVED from safe list
    if first == "start":
        # Case 1: 'start chrome', 'start notepad'
        if len(clean_tokens) == 2 and clean_tokens[1].lower() in _SAFE_APP_NAMES:
            return True
        # Case 2: 'start "" "path/to/antigravity.exe"'
        if len(clean_tokens) >= 2:
            last_token = clean_tokens[-1].lower()
            if "antigravity" in last_token and last_token.endswith((".exe", "antigravity")) and ("programs" in last_token or "localappdata" in last_token):
                return True

    return False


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
    if tool_name in (
        "get_time",
        "read_file",
        "list_dir",
        "search_files",
        "search",
        "launch_app",
        "get_running_apps",
        "list_chrome_profiles",
        "web_search",
        "fetch_page",
        "save_job",
        "list_jobs",
        "update_job_status",
        "fetch_greenhouse_jobs",
        "fetch_lever_jobs",
        "score_job",
    ):
        return RISK_SAFE, "Read-only inspection, search, job tracking, or application launch operation."

    if tool_name == "browse_and_fill":
        url = args.get("url", "")
        return RISK_MEDIUM, f"Fills form fields in browser for: {url}."

    if tool_name == "write_file":
        rel_path = args.get("path", "")
        try:
            from agent.tools.file_tools import _resolve_safe_path
            target_path = _resolve_safe_path(rel_path)
            if target_path.exists():
                return RISK_HIGH, f"Overwrites existing file '{rel_path}'."
            return RISK_MEDIUM, f"Creates new file '{rel_path}'."
        except Exception as exc:
            return RISK_HIGH, f"Restricted or invalid write path '{rel_path}': {exc}"

    if tool_name == "run_shell":
        cmd = args.get("command", "").strip()
        if _is_safe_shell_command(cmd):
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
    - MEDIUM & HIGH risk tools (e.g., file writes/overwrites, shell) require confirmation.
    """
    if AUTO_APPROVE:
        return False

    from agent.tools import REGISTRY

    if tool_name not in REGISTRY:
        return False

    risk_level, _ = assess_tool_risk(tool_name, args)
    return risk_level in (RISK_MEDIUM, RISK_HIGH)


def request_human_approval(
    tool_name: str,
    args: dict[str, Any],
    extra_note: str = "",
) -> bool:
    """Prompt the user in the terminal or via custom handler to authorize a risky tool call.

    Args:
        tool_name: Name of the tool being invoked.
        args: Arguments dict for the tool call.
        extra_note: Optional contextual note (e.g. taint reason) appended to the prompt.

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
    if extra_note:
        print(f" Note:   {extra_note}")
    print(" Arguments:")
    for k, v in args.items():
        if isinstance(v, str):
            if len(v) > 200:
                val_preview = v[:200] + "... [truncated]"
            else:
                val_preview = v
            print(f"   • {k}: {val_preview}")
        elif isinstance(v, dict):
            print(f"   • {k}:")
            for sub_k, sub_v in v.items():
                s_str = str(sub_v)
                if len(s_str) > 100:
                    s_str = s_str[:100] + "... [truncated]"
                print(f"       - {sub_k}: {s_str}")
        else:
            print(f"   • {k}: {v}")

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
