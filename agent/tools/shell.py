"""Shell command execution tool with workspace containment (Phase 4).

Allows the agent to execute terminal commands (such as 'python script.py',
running unit tests, or checking directory state).

Safety Features:
1. Workspace working directory: All commands are executed with cwd set strictly
   to `workspace/`.
2. Execution Timeout: Commands automatically terminate after 30 seconds to prevent
   infinite loops or blocked input prompts.
3. System Protection: Explicitly blocks destructive system commands (e.g. format, shutdown).
4. Output capture: Captures stdout, stderr, and exit codes without crashing.
"""

import subprocess
from agent.config import WORKSPACE_DIR

# Default timeout in seconds to prevent hung or infinite processes
DEFAULT_TIMEOUT_SECONDS: int = 30

# Maximum characters returned to prevent LLM context blowup and rate limit (TPM) errors
MAX_OUTPUT_CHARS: int = 3000

# High-risk system command patterns that are blocked outright
BLOCKED_COMMANDS: tuple[str, ...] = (
    "format",
    "shutdown",
    "diskpart",
    "reg delete",
    "del /f /s /q c:",
    "rmdir /s /q c:",
    ":(){ :|:& };:",  # Fork bomb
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

    # Check for blatantly destructive system commands
    lowered = clean_cmd.lower()
    for blocked in BLOCKED_COMMANDS:
        if blocked in lowered:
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
