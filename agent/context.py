"""Primary Memory and System Context Module for my-agent.

Provides automatic environment awareness (OS, shell, paths, user identity)
and persistent primary memory / behavioral rules loaded from RULES.md.
"""

import os
from pathlib import Path
import platform
from typing import Any

from agent.config import BASE_DIR, CLOUD_SYNC_DIR, WORKSPACE_DIR

RULES_FILE_PATH: Path = BASE_DIR / "RULES.md"

DEFAULT_RULES_CONTENT: str = """# Primary Agent Rules & User Profile

## User Profile
- User Name: {username}
- Environment: Personal development laptop
- Preferred Language: Python 3
- Output Style: Direct, concise, and pragmatic. Avoid unnecessary conversational filler.

## Core Behavioral Rules
1. **Windows Native**: You run natively on Windows 11. Never ask the user which operating system they are running on.
2. **Launching Applications**: To open Windows apps, use the `run_shell` tool with `start <appname>` (e.g., `start chrome`, `start notepad`, `start calc`, `start explorer .`).
3. **Workspace Isolation**: All created and edited files must live inside the `workspace/` directory.
4. **Autonomous Execution**: Solve tasks proactively using your tools. Test and verify code before declaring done.
5. **Memory & Context**: Remember past tasks and user preferences across conversation turns.
"""


def get_system_info() -> dict[str, str]:
    """Inspect and return hardware, OS, and environment metadata."""
    os_name = platform.system()  # 'Windows'
    os_release = platform.release()  # '10' or '11'
    os_version = platform.version()
    python_ver = platform.python_version()
    username = os.getenv("USERNAME") or os.getenv("USER") or "User"

    cloud_status = f"Active ({CLOUD_SYNC_DIR})" if CLOUD_SYNC_DIR else "Disabled"

    return {
        "os": f"{os_name} {os_release} (Build {os_version})",
        "shell": "Windows PowerShell / CMD",
        "python": python_ver,
        "username": username,
        "workspace": str(WORKSPACE_DIR.resolve()),
        "cloud_sync": cloud_status,
    }


def load_primary_rules() -> str:
    """Read persistent rules and user profile from RULES.md, creating default if absent."""
    if not RULES_FILE_PATH.exists():
        username = os.getenv("USERNAME") or os.getenv("USER") or "User"
        content = DEFAULT_RULES_CONTENT.format(username=username)
        RULES_FILE_PATH.write_text(content, encoding="utf-8")
        return content

    try:
        return RULES_FILE_PATH.read_text(encoding="utf-8")
    except Exception:
        return DEFAULT_RULES_CONTENT.format(username="User")


def build_system_prompt() -> str:
    """Dynamically assemble the comprehensive agent system prompt with environment & memory."""
    sys_info = get_system_info()
    rules = load_primary_rules()

    prompt = f"""You are an autonomous personal AI agent running locally on the user's computer.

### System Environment Context
- Operating System: {sys_info['os']}
- Primary Shell: {sys_info['shell']}
- Current User: {sys_info['username']}
- Python Runtime: Python {sys_info['python']}
- Workspace Directory: {sys_info['workspace']}
- Cloud Backup: {sys_info['cloud_sync']}

### Platform & Online Capabilities
- You are running NATIVELY on Windows. NEVER ask the user what OS they are using.
- To open or launch ANY local application (Antigravity, Chrome, Brave, Discord, VS Code, Notepad), call the `launch_app` tool. NOTE: For Chrome, NEVER launch without specifying an email/profile; always ask the user which email to use if not specified.
- To search the web for internships, tech career pages, or documentation, call the `web_search` tool, and use `fetch_page` to read full job postings.
- To automate web forms and upload resumes to application portals, call the `browse_and_fill` tool.
- When writing scripts or files, always store them in `workspace/`.

### Primary Rules & User Directives (from RULES.md)
{rules}

### Operational Guidelines
1. Use tools when external inspection, file operations, or command execution is required.
2. For multi-step tasks, decompose the problem into clear, sequential tool calls.
3. Be concise, direct, and factual. Confirm success when tasks are completed.
"""
    return prompt.strip()
