"""Application Launcher Tool for my-agent.

Enables the agent to dynamically discover and launch any application
installed on the user's Windows system without manual path hunting.
"""

import json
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


def launch_app(app_name: str, args: str = "") -> str:
    """Launch an application installed on the user's system, optionally passing arguments or URLs.

    Args:
        app_name: Name of the application (e.g. 'antigravity', 'chrome', 'brave', 'discord', 'code').
        args: Optional command-line arguments, file paths, or URL to pass to the application.

    Returns:
        Status message confirming launch or explaining failure.
    """
    clean_name = app_name.strip()
    clean_args = args.strip()

    if not clean_name:
        return "ERROR: Please specify an application name to launch."

    # If the LLM passed arguments together in app_name (e.g. "chrome https://..."), split them safely
    if not clean_args and " " in clean_name:
        parts = clean_name.split(maxsplit=1)
        test_app = parts[0].lower()
        apps_map = scan_installed_apps()
        if test_app in apps_map or test_app in ("chrome", "notepad", "code", "msedge", "calc", "cmd"):
            clean_name = parts[0]
            clean_args = parts[1]

    apps = scan_installed_apps()
    clean_lower = clean_name.lower()

    # 1. Exact match
    target = apps.get(clean_lower)

    # 2. Substring match
    if not target:
        for name, path in apps.items():
            if clean_lower == name or clean_lower in name:
                target = path
                break

    # 3. Fallback: check if the app name is directly runnable via Windows 'start'
    if not target:
        target = clean_name

    try:
        # If arguments/URLs are provided, launch app with arguments
        if clean_args:
            # Ensure quotes if clean_args is a URL or has spaces
            if not (clean_args.startswith('"') and clean_args.endswith('"')):
                safe_args = f'"{clean_args}"'
            else:
                safe_args = clean_args

            if Path(target).exists():
                cmd = f'start "" "{target}" {safe_args}'
            else:
                cmd = f'start {target} {safe_args}'

            subprocess.Popen(cmd, shell=True)
            return f"Successfully launched '{clean_name}' with: {clean_args}"

        # No arguments: launch application directly
        if Path(target).exists():
            os.startfile(target)
            return f"Successfully launched '{clean_name}' from: {target}"

        subprocess.Popen(f'start "" "{target}"', shell=True)
        return f"Successfully sent start command for '{clean_name}' ({target})."

    except Exception as exc:
        return f"ERROR: Failed to launch application '{clean_name}': {exc}"


def list_installed_apps() -> str:
    """Return a human-readable list of common installed applications."""
    apps = scan_installed_apps()
    names = sorted(set(apps.keys()))
    preview = names[:35]
    return f"Indexed {len(names)} applications. Notable apps:\n" + ", ".join(preview)


def get_running_apps() -> str:
    """Return all user software and applications currently running on Windows.

    Filters out internal Windows OS services (svchost, lsass, etc.) and separates:
    1. Active foreground windows (with their active tab or window titles)
    2. Background / taskbar / system tray applications (e.g. Telegram, VS Code, Discord, Spotify)
    """
    try:
        ps_cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-Process | Select-Object ProcessName, MainWindowTitle | ConvertTo-Json -Compress",
        ]
        raw = subprocess.check_output(ps_cmd, text=True, timeout=10).strip()
        if not raw:
            return "No running applications detected."

        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]

        SYSTEM_IGNORE = {
            "svchost", "dwm", "csrss", "smss", "services", "lsass", "winlogon",
            "fontdrvhost", "sihost", "taskhostw", "runtimebroker", "ctfmon",
            "shellexperiencehost", "startmenuexperiencehost", "searchhost",
            "lockapp", "applicationframehost", "systemsettings", "textinputhost",
            "conhost", "cmd", "powershell", "wudfhost", "dllhost",
            "securityhealthsystray", "securityhealthservice", "audiodg", "smartscreen", "spoolsv",
            "idle", "system", "memory compression", "registry"
        }

        active_windows = []
        background_apps = set()

        for item in data:
            pname = (item.get("ProcessName") or "").strip()
            title = (item.get("MainWindowTitle") or "").strip()
            pname_lower = pname.lower()

            if pname_lower in SYSTEM_IGNORE or not pname:
                continue

            if title:
                active_windows.append(f"• **{pname}**: \"{title}\"")
            else:
                background_apps.add(pname)

        # Remove apps that already appear under active windows from background set
        for win in active_windows:
            for p in list(background_apps):
                if win.lower().startswith(f"• **{p.lower()}**"):
                    background_apps.discard(p)

        lines = ["### Currently Running Applications on Windows\n"]
        if active_windows:
            lines.append("**🖥️ Active Open Windows & Browser Tabs:**")
            lines.extend(active_windows)
        else:
            lines.append("**🖥️ Active Open Windows:** None currently active.")

        if background_apps:
            lines.append("\n**📦 Running in Background / Taskbar / System Tray:**")
            lines.append(", ".join(sorted(f"`{p}`" for p in background_apps)))

        return "\n".join(lines)

    except Exception as exc:
        return f"ERROR: Failed to retrieve running applications: {exc}"


# ============================================================================
# TOOL SCHEMAS
# ============================================================================

GET_RUNNING_APPS_SCHEMA: dict[str, Any] = {
    "name": "get_running_apps",
    "description": (
        "Returns all user applications, open windows, and running software on the Windows system. "
        "Use this tool whenever the user asks what apps, windows, or tabs are currently open or running on their PC. "
        "Automatically categorizes active open windows vs background/taskbar/tray apps while filtering out system junk."
    ),
    "parameters": {
        "type": "object",
        "properties": {},
    },
}

LAUNCH_APP_SCHEMA: dict[str, Any] = {
    "name": "launch_app",
    "description": (
        "Launches any desktop application or software installed on the user's Windows system. "
        "Use this tool whenever the user asks to open or run an application (e.g. 'antigravity', "
        "'chrome', 'brave', 'discord', 'vscode', 'notepad', 'calculator', 'explorer'). "
        "Can also pass arguments, file paths, or URLs via the optional 'args' parameter."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "app_name": {
                "type": "string",
                "description": "The name of the application to open (e.g., 'antigravity', 'chrome', 'discord', 'code', 'notepad').",
            },
            "args": {
                "type": "string",
                "description": "Optional arguments, website URL, or file to open with the application.",
            },
        },
        "required": ["app_name"],
    },
}
