"""Shell command execution tool with workspace default directory (Phase 4).

Allows the agent to execute terminal commands (such as 'python script.py',
running unit tests, or checking directory state).

SECURITY NOTICE:
Setting `cwd=workspace/` is a working directory default, NOT a security sandbox.
Commands executed here run with the user's full operating system permissions.
Primary security control is Human-in-the-Loop guardrail approval before execution.
The secondary denylist below catches catastrophic accidental system commands
using word-boundary regexes rather than brittle substring matching.
"""

import re
import subprocess
from agent.config import WORKSPACE_DIR

# Default timeout in seconds to prevent hung or infinite processes
DEFAULT_TIMEOUT_SECONDS: int = 30

# Maximum characters returned to prevent LLM context blowup and rate limit (TPM) errors
MAX_OUTPUT_CHARS: int = 3000

# High-risk system command patterns that are blocked outright (secondary safety layer)
BLOCKED_PATTERNS: tuple[re.Pattern, ...] = (
    re.compile(r"\bformat\s+[a-zA-Z]:", re.IGNORECASE),  # format drive, e.g. format C:
    re.compile(r"\bshutdown\b", re.IGNORECASE),          # shutdown command
    re.compile(r"\bdiskpart\b", re.IGNORECASE),          # diskpart tool
    re.compile(r"\breg\s+delete\b", re.IGNORECASE),      # registry deletion
    re.compile(r"\bdel\s+.*[/\\][sqf].*c:", re.IGNORECASE),  # recursive delete c:
    re.compile(r"\brmdir\s+.*[/\\][sq].*c:", re.IGNORECASE), # recursive rmdir c:
    re.compile(r":\(\)\s*\{\s*:\|:&\s*\};:"),           # fork bomb
)


def run_shell(command: str) -> str:
    """Execute a shell command with the current working directory set to workspace/.

    Args:
        command: The terminal command to execute.

    Returns:
        The command output (stdout/stderr) or a descriptive error string.
    """
    clean_cmd = command.strip()
    if not clean_cmd:
        return "ERROR: Empty command provided."

    # Check for blatantly destructive system commands via word-boundary patterns
    for pattern in BLOCKED_PATTERNS:
        if pattern.search(clean_cmd):
            return f"ERROR: Command '{clean_cmd}' is blocked by security policy."

    try:
        process = subprocess.run(
            clean_cmd,
            shell=True,
            cwd=str(WORKSPACE_DIR.resolve()),
            capture_output=True,
            text=True,
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )

        stdout = process.stdout.strip()
        stderr = process.stderr.strip()

        def _cap(text: str) -> str:
            if len(text) > MAX_OUTPUT_CHARS:
                excess = len(text) - MAX_OUTPUT_CHARS
                return (
                    text[:MAX_OUTPUT_CHARS]
                    + f"\n... [Output truncated: {excess} extra characters omitted to prevent token limits. Filter command using Select-Object or findstr.]"
                )
            return text

        if process.returncode == 0:
            if stdout and stderr:
                return _cap(f"{stdout}\n[STDERR]: {stderr}")
            if stdout:
                return _cap(stdout)
            if stderr:
                return _cap(f"[STDERR]: {stderr}")
            return "Command executed successfully (no output)."
        else:
            return _cap(
                f"Command failed with exit code {process.returncode}.\n"
                f"STDOUT:\n{stdout if stdout else '(none)'}\n"
                f"STDERR:\n{stderr if stderr else '(none)'}"
            )

    except subprocess.TimeoutExpired:
        return f"ERROR: Command timed out after {DEFAULT_TIMEOUT_SECONDS} seconds."
    except Exception as exc:
        return f"ERROR: Failed to run command '{clean_cmd}': {exc}"


RUN_SHELL_SCHEMA: dict = {
    "name": "run_shell",
    "description": (
        "Executes a terminal shell command inside the workspace directory. "
        "Use this to run Python scripts (e.g. 'python operation.py'), execute "
        "commands, or test generated code."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "The shell command to run (e.g., 'python operation.py').",
            }
        },
        "required": ["command"],
    },
}
