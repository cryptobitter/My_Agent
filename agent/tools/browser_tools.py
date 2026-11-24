"""Browser Automation and Form Auto-Fill Tool for my-agent.

Uses Playwright to navigate to career portals and application forms,
inspect form fields, auto-populate applicant information, and attach resumes.

SECURITY NOTES:
- file_path uploads are restricted to workspace/ only. Absolute paths or paths
  outside the workspace are rejected.
- The browser uses a persistent profile under workspace/.browser_profile so
  logins survive across sessions.
- The browser window is kept open until the user explicitly confirms. The agent
  NEVER auto-clicks submit; submission is a separate HIGH-risk tool call.
"""

import json
import os
from pathlib import Path
from typing import Any
from agent.config import WORKSPACE_DIR

# Persistent Chromium profile lives inside workspace so it is never committed
_BROWSER_PROFILE_DIR = WORKSPACE_DIR / ".browser_profile"

# Sentinel environment variable: set to "1" in tests to skip real Playwright I/O.
# Read at CALL TIME (not module import time) so monkeypatch.setenv works in tests.
def _is_testing() -> bool:
    return os.environ.get("AGENT_BROWSER_TESTING", "0") == "1"


def _resolve_upload_path(file_path: str | None) -> tuple[Path | None, str | None]:
    """Return (resolved_path, error_string).

    Only accepts paths that resolve to a file inside WORKSPACE_DIR.
    The old fallback that resolved arbitrary absolute paths is intentionally removed.
    """
    if not file_path:
        default_resume = WORKSPACE_DIR / "resume.pdf"
        if default_resume.exists():
            return default_resume, None
        return None, None

    # Resolve relative to workspace/ ONLY – no arbitrary absolute path fallback.
    candidate = (WORKSPACE_DIR / file_path).resolve()
    try:
        candidate.relative_to(WORKSPACE_DIR.resolve())
    except ValueError:
        return None, (
            f"ERROR: Upload file path '{file_path}' resolves outside workspace/. "
            "Only files inside workspace/ may be uploaded."
        )

    if not candidate.exists() or not candidate.is_file():
        return None, f"ERROR: Upload file '{file_path}' was not found inside workspace/."

    return candidate, None


def browse_and_fill(
    url: str,
    fields: dict[str, str] | None = None,
    file_path: str | None = None,
    headless: bool = False,
) -> str:
    """Open a web page in a persistent browser, fill form inputs, and optionally attach a file.

    The browser window stays open after filling. The user must review the form and
    close the browser manually (or via a future ``close_browser`` tool) — the agent
    never auto-submits.

    Args:
        url: The web URL to navigate to (e.g., job application page).
        fields: Optional dictionary mapping field keywords to values.
                If empty, automatically loads default values from workspace/profile.json.
        file_path: Optional relative path **inside workspace/** to upload (e.g. 'resume.pdf').
                   Absolute paths and paths that escape workspace/ are rejected.
                   If omitted, defaults to workspace/resume.pdf when it exists.
        headless: Whether to run browser invisibly (False shows visible Chrome window).

    Returns:
        Honest summary: which fields were filled, which were not found, and
        confirmation that the browser is waiting for the user.
    """
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        return f"ERROR: Invalid URL '{url}'. Must start with http:// or https://"

    # --- Resolve upload path (workspace/ only) -----------------------------------
    resolved_upload_path, upload_error = _resolve_upload_path(file_path)
    if upload_error:
        return upload_error

    # --- Auto-load defaults from workspace/profile.json --------------------------
    profile_path = WORKSPACE_DIR / "profile.json"
    default_fields: dict[str, str] = {}
    if profile_path.exists():
        try:
            profile_data = json.loads(profile_path.read_text(encoding="utf-8"))
            default_fields = {
                "name": profile_data.get("full_name", ""),
                "first_name": profile_data.get("first_name", ""),
                "last_name": profile_data.get("last_name", ""),
                "email": profile_data.get("email", ""),
                "phone": profile_data.get("phone", ""),
                "linkedin": profile_data.get("linkedin", ""),
                "github": profile_data.get("github", ""),
                "website": profile_data.get("portfolio", ""),
                "city": profile_data.get("city", ""),
            }
        except Exception:
            pass

    merged_fields = {**default_fields, **(fields or {})}

    # --- Short-circuit for unit tests -------------------------------------------
    if _is_testing():
        return _testing_stub(clean_url, merged_fields, resolved_upload_path)

    # --- Real Playwright path ----------------------------------------------------
    filled_fields: list[str] = []
    not_found_fields: list[str] = []
    extra_actions: list[str] = []

    try:
        from playwright.sync_api import sync_playwright

        # Persistent context keeps cookies/logins across runs; profile dir is gitignored.
        _BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)

        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                str(_BROWSER_PROFILE_DIR),
                headless=headless,
                viewport={"width": 1280, "height": 900},
            )
            page = context.new_page() if context.pages == [] else context.pages[0]

            page.goto(clean_url, wait_until="domcontentloaded", timeout=30000)
            page_title = page.title()

            # Field mapping patterns: keyword -> CSS selectors to try
            field_selectors: dict[str, list[str]] = {
                "name": ["input[name*='name' i]", "input[placeholder*='name' i]", "#name"],
                "first_name": ["input[name*='first' i]", "input[placeholder*='first' i]", "#first_name"],
                "last_name": ["input[name*='last' i]", "input[placeholder*='last' i]", "#last_name"],
                "email": ["input[type='email']", "input[name*='email' i]", "input[placeholder*='email' i]"],
                "phone": ["input[type='tel']", "input[name*='phone' i]", "input[placeholder*='phone' i]"],
                "linkedin": ["input[name*='linkedin' i]", "input[placeholder*='linkedin' i]"],
                "github": ["input[name*='github' i]", "input[placeholder*='github' i]"],
                "website": [
                    "input[name*='website' i]",
                    "input[placeholder*='portfolio' i]",
                    "input[placeholder*='website' i]",
                ],
            }

            for key, val in merged_fields.items():
                if not val:
                    continue
                key_norm = key.strip().lower().replace(" ", "_")
                filled = False

                if key_norm in field_selectors:
                    for sel in field_selectors[key_norm]:
                        try:
                            locator = page.locator(sel).first
                            if locator.count() > 0 and locator.is_visible():
                                locator.fill(str(val))
                                filled_fields.append(f"'{key}' → '{val}'")
                                filled = True
                                break
                        except Exception:
                            pass

                if not filled:
                    try:
                        by_label = page.get_by_label(key, exact=False).first
                        if by_label.count() > 0 and by_label.is_visible():
                            by_label.fill(str(val))
                            filled_fields.append(f"'{key}' (by label) → '{val}'")
                            filled = True
                    except Exception:
                        pass

                if not filled:
                    not_found_fields.append(key)

            # File upload
            if resolved_upload_path:
                try:
                    file_input = page.locator("input[type='file']").first
                    if file_input.count() > 0:
                        file_input.set_input_files(str(resolved_upload_path))
                        extra_actions.append(f"Attached file: '{resolved_upload_path.name}'")
                    else:
                        extra_actions.append("Notice: No file upload input found on page.")
                except Exception as exc:
                    extra_actions.append(f"Notice: File upload failed: {exc}")

            # --- Keep browser open; do NOT submit -----------------------------------
            # The user reviews the filled form and closes the browser themselves.
            # Submission must be a separate HIGH-risk tool call with explicit approval.
            extra_actions.append(
                "⚠ Browser is OPEN and waiting for your review. "
                "Close it manually or confirm before submitting."
            )

            # Block here until the page is closed by the user (or the context is closed).
            try:
                page.wait_for_event("close", timeout=0)  # 0 = no timeout
            except Exception:
                pass  # context closed externally

            context.close()

    except Exception as exc:
        return f"ERROR: Browser automation failed: {exc}"

    # Build honest result message
    lines: list[str] = [f"Browser automation for: {clean_url}", f"Page title: '{page_title}'", ""]
    if filled_fields:
        lines.append("✅ Fields filled:")
        lines.extend(f"  • {f}" for f in filled_fields)
    if not_found_fields:
        lines.append("❌ Fields NOT found on page:")
        lines.extend(f"  • {f}" for f in not_found_fields)
    if extra_actions:
        lines.append("")
        lines.extend(extra_actions)
    lines.append("")
    lines.append("Note: Form was NOT submitted. Submit manually after review.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Test stub (used when AGENT_BROWSER_TESTING=1 to avoid real Playwright I/O)
# ---------------------------------------------------------------------------

def _testing_stub(
    url: str,
    merged_fields: dict[str, str],
    resolved_upload_path: Path | None,
) -> str:
    """Return a deterministic result string for unit tests."""
    filled = [k for k, v in merged_fields.items() if v]
    upload_note = (
        f"Would attach: '{resolved_upload_path.name}'" if resolved_upload_path else "No file to upload"
    )
    return (
        f"[TEST STUB] browse_and_fill called for {url}.\n"
        f"Fields that would be filled: {filled}\n"
        f"{upload_note}"
    )


# ============================================================================
# TOOL SCHEMAS
# ============================================================================

BROWSE_AND_FILL_SCHEMA: dict[str, Any] = {
    "name": "browse_and_fill",
    "description": (
        "Navigates to an online application page (e.g. Greenhouse, Lever, career portal) using "
        "a real browser, auto-fills form inputs (name, email, phone, links), and attaches files "
        "(such as resume.pdf). Useful for automating job and internship applications."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The URL of the job application page or form to fill.",
            },
            "fields": {
                "type": "object",
                "description": "Dictionary of fields to fill (e.g. {'first_name': '...', 'email': '...', 'linkedin': '...'}).",
            },
            "file_path": {
                "type": "string",
                "description": "Optional path to a resume file in workspace/ to upload (e.g. 'resume.pdf').",
            },
            "headless": {
                "type": "boolean",
                "description": "Whether to run invisible (True) or show the visible browser window (False). Default False.",
            },
        },
        "required": ["url"],
    },
}
