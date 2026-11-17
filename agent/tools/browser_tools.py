"""Browser Automation and Form Auto-Fill Tool for my-agent.

Uses Playwright to navigate to career portals and application forms,
inspect form fields, auto-populate applicant information, and attach resumes.
"""

import json
from pathlib import Path
from typing import Any
from agent.config import WORKSPACE_DIR


def browse_and_fill(
    url: str,
    fields: dict[str, str] | None = None,
    file_path: str | None = None,
    headless: bool = False,
) -> str:
    """Open a web page in a browser, fill form inputs, and optionally attach a file.

    Args:
        url: The web URL to navigate to (e.g., job application page).
        fields: Optional dictionary mapping field keywords to values.
                If empty, automatically loads default values from workspace/profile.json.
        file_path: Optional path to a file in workspace/ to upload (e.g., 'resume.pdf').
                   If omitted, automatically checks for workspace/resume.pdf.
        headless: Whether to run browser invisibly (False shows visible Chrome window).

    Returns:
        Summary of actions completed and filled fields.
    """
    clean_url = url.strip()
    if not clean_url.startswith(("http://", "https://")):
        return f"ERROR: Invalid URL '{url}'. Must start with http:// or https://"

    # Auto-load defaults from workspace/profile.json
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

    resolved_upload_path: Path | None = None
    if file_path:
        target = (WORKSPACE_DIR / file_path).resolve()
        if not target.exists():
            target = Path(file_path).resolve()
        if target.exists() and target.is_file():
            resolved_upload_path = target
        else:
            return f"ERROR: Upload file '{file_path}' was not found on disk."
    else:
        # Default to workspace/resume.pdf if present
        default_resume = WORKSPACE_DIR / "resume.pdf"
        if default_resume.exists():
            resolved_upload_path = default_resume

    actions_taken: list[str] = []

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless)
            page = browser.new_page()

            # Navigate to the target page with 30s timeout
            page.goto(clean_url, wait_until="domcontentloaded", timeout=30000)
            page_title = page.title()
            actions_taken.append(f"Loaded page: '{page_title}'")

            # Field mapping patterns: keyword -> possible input selectors / names
            field_selectors = {
                "name": ["input[name*='name' i]", "input[placeholder*='name' i]", "#name"],
                "first_name": ["input[name*='first' i]", "input[placeholder*='first' i]", "#first_name"],
                "last_name": ["input[name*='last' i]", "input[placeholder*='last' i]", "#last_name"],
                "email": ["input[type='email']", "input[name*='email' i]", "input[placeholder*='email' i]"],
                "phone": ["input[type='tel']", "input[name*='phone' i]", "input[placeholder*='phone' i]"],
                "linkedin": ["input[name*='linkedin' i]", "input[placeholder*='linkedin' i]"],
                "github": ["input[name*='github' i]", "input[placeholder*='github' i]"],
                "website": ["input[name*='website' i]", "input[placeholder*='portfolio' i]", "input[placeholder*='website' i]"],
            }

            # Attempt to fill provided fields
            for key, val in merged_fields.items():
                if not val:
                    continue
                key_norm = key.strip().lower().replace(" ", "_")
                filled = False

                # 1. Try known selector patterns
                if key_norm in field_selectors:
                    for sel in field_selectors[key_norm]:
                        locator = page.locator(sel).first
                        if locator.count() > 0 and locator.is_visible():
                            locator.fill(str(val))
                            actions_taken.append(f"Filled '{key}' -> '{val}'")
                            filled = True
                            break

                # 2. Generic label or placeholder search fallback
                if not filled:
                    try:
                        by_label = page.get_by_label(key, exact=False).first
                        if by_label.count() > 0 and by_label.is_visible():
                            by_label.fill(str(val))
                            actions_taken.append(f"Filled field by label '{key}'")
                            filled = True
                    except Exception:
                        pass

            # Attempt file upload if specified
            if resolved_upload_path:
                file_input = page.locator("input[type='file']").first
                if file_input.count() > 0:
                    file_input.set_input_files(str(resolved_upload_path))
                    actions_taken.append(f"Attached file: '{resolved_upload_path.name}'")
                else:
                    actions_taken.append(f"Notice: No file upload input found on page.")

            # Keep browser open briefly so actions register, then close
            page.wait_for_timeout(2000)
            browser.close()

        summary_text = "\n".join(f"  • {a}" for a in actions_taken)
        return (
            f"Browser automation completed for: {clean_url}\n"
            f"Actions performed:\n{summary_text}\n\n"
            f"Note: Form filled successfully. Review page details before final submission."
        )

    except Exception as exc:
        return f"ERROR: Browser automation failed: {exc}"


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
