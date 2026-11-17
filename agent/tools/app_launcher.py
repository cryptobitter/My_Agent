"""Application Launcher Tool for my-agent.

Enables the agent to dynamically discover and launch any application
installed on the user's Windows system without manual path hunting.
"""

import os
from pathlib import Path
import subprocess
from typing import Any

# Cache of discovered applications
_APPS_CACHE: dict[str, str] | None = None


def scan_installed_apps() -> dict[str, str]:
    """Scan Start Menu and Program directories to index all installed Windows apps.

    Returns:
        Dictionary mapping lower-case application names to their launch path/command.
    """
    global _APPS_CACHE
    if _APPS_CACHE is not None:
        return _APPS_CACHE

    apps: dict[str, str] = {
        # Standard Windows built-in applications
        "chrome": "chrome",
        "google chrome": "chrome",
        "msedge": "msedge",
        "edge": "msedge",
        "notepad": "notepad",
        "calc": "calc",
        "calculator": "calc",
        "explorer": "explorer",
        "file explorer": "explorer",
        "taskmgr": "taskmgr",
        "task manager": "taskmgr",
        "paint": "mspaint",
        "cmd": "cmd",
        "command prompt": "cmd",
        "powershell": "powershell",
        "settings": "ms-settings:",
    }

    # Standard Windows installation directories to search for shortcuts (.lnk) and executables (.exe)
    search_dirs: list[Path] = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
    ]

    for base_dir in search_dirs:
        if not base_dir.exists():
            continue

        try:
            # 1. Search Start Menu shortcuts
            for link in base_dir.rglob("*.lnk"):
                name_lower = link.stem.lower()
                if "uninstall" not in name_lower and "help" not in name_lower:
                    apps[name_lower] = str(link.resolve())

            # 2. Search direct executables in Local Programs
            for exe in base_dir.rglob("*.exe"):
                name_lower = exe.stem.lower()
                if "uninstall" not in name_lower and "crash" not in name_lower:
                    # Don't overwrite if shortcut already registered
                    if name_lower not in apps:
                        apps[name_lower] = str(exe.resolve())

        except Exception:
            continue

    # Dedicated explicit aliases for popular developer tools
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    antigravity_exe = local_app_data / "Programs" / "antigravity" / "Antigravity.exe"
    if antigravity_exe.exists():
        apps["antigravity"] = str(antigravity_exe)
        apps["antigravity ide"] = str(antigravity_exe)

    vscode_exe = local_app_data / "Programs" / "Microsoft VS Code" / "Code.exe"
    if vscode_exe.exists():
        apps["vscode"] = str(vscode_exe)
        apps["vs code"] = str(vscode_exe)
        apps["code"] = str(vscode_exe)

    _APPS_CACHE = apps
    return apps


def launch_app(app_name: str) -> str:
    """Launch an application installed on the user's system.

    Args:
        app_name: Name of the application (e.g. 'antigravity', 'chrome', 'brave', 'discord', 'code').

    Returns:
        Status message confirming launch or explaining failure.
    """
    clean_name = app_name.strip().lower()
    if not clean_name:
        return "ERROR: Please specify an application name to launch."

    apps = scan_installed_apps()

    # 1. Exact match
    target = apps.get(clean_name)

    # 2. Substring match
    if not target:
        for name, path in apps.items():
            if clean_name == name or clean_name in name:
                target = path
                break

    # 3. Fallback: check if the app name is directly runnable via Windows 'start'
    if not target:
        target = clean_name

    try:
        # If target is an existing path on disk, use native Windows os.startfile
        if Path(target).exists():
            os.startfile(target)
            return f"Successfully launched '{app_name}' from: {target}"

        # Otherwise launch using Windows shell start
        subprocess.Popen(f'start "" "{target}"', shell=True)
        return f"Successfully sent start command for '{app_name}' ({target})."

    except Exception as exc:
        return f"ERROR: Failed to launch application '{app_name}': {exc}"


def list_installed_apps() -> str:
    """Return a human-readable list of common installed applications."""
    apps = scan_installed_apps()
    names = sorted(set(apps.keys()))
    preview = names[:35]
    return f"Indexed {len(names)} applications. Notable apps:\n" + ", ".join(preview)


# ============================================================================
# TOOL SCHEMAS
# ============================================================================

LAUNCH_APP_SCHEMA: dict[str, Any] = {
    "name": "launch_app",
    "description": (
        "Launches any desktop application or software installed on the user's Windows system. "
        "Use this tool whenever the user asks to open or run an application (e.g. 'antigravity', "
        "'chrome', 'brave', 'discord', 'vscode', 'notepad', 'calculator', 'explorer')."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "app_name": {
                "type": "string",
                "description": "The name of the application to open (e.g., 'antigravity', 'chrome', 'discord', 'code', 'notepad').",
            }
        },
        "required": ["app_name"],
    },
}
