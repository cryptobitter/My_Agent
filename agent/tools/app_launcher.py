"""Application Launcher Tool for my-agent.

Enables the agent to dynamically discover and launch any application
installed on the user's Windows system without manual path hunting.
"""

import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from typing import Any

# Cache of discovered applications
_APPS_CACHE: dict[str, str] | None = None


# Fallback known profiles for Aditya's machine if Local State is temporarily inaccessible
_KNOWN_CHROME_PROFILES: dict[str, dict[str, str]] = {
    "Profile 4": {"directory": "Profile 4", "name": "Aditya (Personal)", "email": "adityarajput.86046@gmail.com"},
    "Default": {"directory": "Default", "name": "Aditya (College)", "email": "2k24.cs1b.2412161@gmail.com"},
    "Profile 1": {"directory": "Profile 1", "name": "Sarita Rajput", "email": "sarita.rajput@gmail.com"},
    "Profile 2": {"directory": "Profile 2", "name": "Seema Rajput", "email": "seema.rajput@gmail.com"},
    "Profile 6": {"directory": "Profile 6", "name": "Google Developer Group", "email": "gdgoc.psit@gmail.com"},
}


def get_chrome_profiles() -> dict[str, dict[str, str]]:
    """Scan Chrome's Local State to find all configured user profiles, emails, and names."""
    local_state_path = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google"
        / "Chrome"
        / "User Data"
        / "Local State"
    )
    profiles: dict[str, dict[str, str]] = {}
    try:
        with open(local_state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        info_cache = data.get("profile", {}).get("info_cache", {})
        for dir_name, info in info_cache.items():
            name = info.get("name") or info.get("gaia_name") or info.get("given_name") or "User"
            user_name = info.get("user_name") or ""
            email = info.get("email") or user_name
            if not email and "@" in user_name:
                email = user_name
            profiles[dir_name] = {
                "directory": dir_name,
                "name": name,
                "email": email,
            }
    except Exception:
        pass

    return profiles or _KNOWN_CHROME_PROFILES


def list_chrome_profiles() -> str:
    """Return all Google Chrome profiles and accounts configured on this machine."""
    profiles = get_chrome_profiles()
    if not profiles:
        profiles = _KNOWN_CHROME_PROFILES

    lines = ["🌐 Configured Google Chrome Profiles:"]
    for idx, (dir_name, p) in enumerate(profiles.items(), 1):
        name = p.get("name") or "User"
        email = p.get("email") or "No email linked"
        lines.append(f"  {idx}. {name} ({email}) [Directory: {dir_name}]")
    return "\n".join(lines)


def find_chrome_profile_directory(query: str) -> str | None:
    """Find the Chrome profile directory (e.g. 'Default', 'Profile 4') by email or profile name.

    Matches exact email, email prefix (ignoring dots like adityarajput86046 vs adityarajput.86046),
    profile name, numeric index, or common aliases ('personal', 'college', 'gdg', 'sarita', 'seema').
    """
    profiles = get_chrome_profiles() or _KNOWN_CHROME_PROFILES
    if not query:
        return None

    clean_q = query.strip().lower()

    def normalize_email(em: str) -> str:
        em = em.strip().lower()
        if "@" in em:
            local, domain = em.split("@", 1)
            return local.replace(".", "") + "@" + domain
        return em.replace(".", "")

    norm_q = normalize_email(clean_q)

    # 1. Match on exact directory name
    for dir_name in profiles:
        if dir_name.lower() == clean_q:
            return dir_name

    # 2. Match on 1-based index (e.g. "1", "2")
    if clean_q.isdigit():
        idx = int(clean_q) - 1
        dir_names = list(profiles.keys())
        if 0 <= idx < len(dir_names):
            return dir_names[idx]

    # 3. Match on email or normalized email
    for dir_name, p in profiles.items():
        p_email = p.get("email", "").lower()
        if not p_email:
            continue
        if clean_q == p_email or norm_q == normalize_email(p_email):
            return dir_name
        if "@" in clean_q and "@" in p_email:
            if clean_q.split("@")[0].replace(".", "") == p_email.split("@")[0].replace(".", ""):
                return dir_name

    # 4. Known aliases for Aditya's profiles
    if clean_q in ("personal", "main", "primary", "aditya personal", "my email", "me"):
        for dir_name, p in profiles.items():
            if "adityarajput" in p.get("email", "").lower():
                return dir_name

    if clean_q in ("college", "student", "psit", "university", "aditya college"):
        for dir_name, p in profiles.items():
            em = p.get("email", "").lower()
            if "2k24" in em or "psit" in em:
                return dir_name

    if clean_q in ("gdg", "gdgoc", "developer", "google developer"):
        for dir_name, p in profiles.items():
            if "gdg" in p.get("email", "").lower() or "developer" in p.get("name", "").lower():
                return dir_name

    # 5. Exact match on profile name (e.g. "Sarita", "Seema")
    for dir_name, p in profiles.items():
        p_name = p.get("name", "").lower()
        if clean_q == p_name:
            return dir_name

    # 6. Substring match on profile name
    for dir_name, p in profiles.items():
        p_name = p.get("name", "").lower()
        if clean_q in p_name:
            return dir_name

    return None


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


def launch_app(app_name: str, args: str = "", profile_or_email: str = "") -> str:
    """Launch an application installed on the user's system, optionally passing arguments or URLs.

    Args:
        app_name: Name of the application (e.g. 'antigravity', 'chrome', 'brave', 'discord', 'code').
        args: Optional command-line arguments, file paths, or URL to pass to the application.
        profile_or_email: Optional Google Chrome profile directory or user email (e.g. 'adityarajput86046@gmail.com').

    Returns:
        Status message confirming launch or explaining failure.
    """
    clean_name = app_name.strip()
    clean_args = args.strip()
    clean_profile = profile_or_email.strip()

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

    # 3. Fallback: check if the app name is directly runnable via Windows
    if not target:
        target = clean_name

    # Handle Chrome profile resolution
    is_chrome = "chrome" in clean_lower or (target and "chrome.exe" in str(target).lower())
    if is_chrome:
        profile_query = clean_profile
        if not profile_query:
            # Check if an email was mentioned in args or app_name
            email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", f"{clean_args} {clean_name}")
            if email_match:
                profile_query = email_match.group(0)

        # Check if a known profile keyword is in args or app_name
        if not profile_query:
            for kw in ("sarita", "seema", "aditya", "personal", "college", "gdg", "developer"):
                if re.search(rf"\b{kw}\b", clean_name.lower()) or re.search(rf"\b{kw}\b", clean_args.lower()):
                    profile_query = kw
                    break

        if profile_query:
            matched_dir = find_chrome_profile_directory(profile_query)
            if matched_dir:
                profile_flag = f'--profile-directory="{matched_dir}"'
                if "--profile-directory" not in clean_args:
                    clean_args = f"{profile_flag} {clean_args}".strip()
            elif profile_query.lower().startswith("profile ") or profile_query.lower() in ("default", "guest"):
                clean_args = f'--profile-directory="{profile_query}" {clean_args}'.strip()
        elif "--profile-directory" not in clean_args:
            # User asked to open Chrome, but did NOT specify an email or profile.
            # Prevent bare Chrome launch to avoid the "Who's using Chrome?" profile picker!
            return (
                "CHROME_PROFILE_REQUIRED: Chrome has multiple profiles configured. Launching Chrome without "
                'specifying a profile opens the "Who\'s using Chrome?" selection screen. Please ask the user '
                "which email or profile they want to open Chrome with before launching:\n\n"
                f"{list_chrome_profiles()}"
            )

    try:
        # If arguments/URLs are provided, tokenize and launch
        if clean_args:
            try:
                tokens = shlex.split(clean_args, posix=False)
            except Exception:
                tokens = clean_args.split()

            clean_tokens = [t.strip('"') for t in tokens if t]

            # Direct execution with executable path on disk avoids Windows cmd 'start' bugs
            if Path(target).exists():
                subprocess.Popen([target, *clean_tokens])
                return f"Successfully launched '{clean_name}' with: {clean_args}"

            which_bin = shutil.which(target)
            if which_bin:
                subprocess.Popen([which_bin, *clean_tokens])
                return f"Successfully launched '{clean_name}' with: {clean_args}"

            cmd = f'start "" "{target}" {clean_args}'
            subprocess.Popen(cmd, shell=True)
            return f"Successfully launched '{clean_name}' with: {clean_args}"

        # No arguments: launch application directly
        if Path(target).exists():
            os.startfile(target)
            return f"Successfully launched '{clean_name}' from: {target}"

        which_bin = shutil.which(target)
        if which_bin:
            subprocess.Popen([which_bin])
            return f"Successfully launched '{clean_name}' from: {which_bin}"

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

LIST_CHROME_PROFILES_SCHEMA: dict[str, Any] = {
    "name": "list_chrome_profiles",
    "description": (
        "Lists all Google Chrome profiles, user display names, and signed-in email addresses on this machine. "
        "Use this tool when you need to find which Chrome profile belongs to a specific email or user."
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
        "Can also pass arguments, website URLs, or open a specific Chrome profile/email via 'profile_or_email'."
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
            "profile_or_email": {
                "type": "string",
                "description": (
                    "Email address (e.g. 'adityarajput.86046@gmail.com'), profile name (e.g. 'Sarita', 'Seema'), "
                    "or number when launching Chrome. If the user asked to open Chrome without specifying a profile, "
                    "DO NOT launch Chrome yet—ask them which email/profile to use first to avoid the profile chooser screen."
                ),
            },
        },
        "required": ["app_name"],
    },
}
