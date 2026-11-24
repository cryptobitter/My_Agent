"""Job Search and Application Tracking Foundation (Phase 9).

Provides:
1. SQLite storage for discovered jobs, application statuses, and resume versions.
2. Deduplication by unique job URL so applications are never duplicated.
3. Fetchers for Greenhouse and Lever public job board APIs (with untrusted wrapping).
4. Structured job match scoring against user profile.
"""

from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

from agent.config import BASE_DIR
from agent.context import load_user_profile

_UNTRUSTED_OPEN = '<untrusted_web_content source="{source}">'
_UNTRUSTED_CLOSE = "</untrusted_web_content>"

JOBS_DB_PATH: Path = BASE_DIR / "jobs.db"

VALID_STATUSES = {"found", "shortlisted", "drafted", "applied", "replied", "rejected"}


def _get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Return an open SQLite connection with Row factory enabled."""
    actual_db = db_path or JOBS_DB_PATH
    conn = sqlite3.connect(str(actual_db))
    conn.row_factory = sqlite3.Row
    return conn


def init_jobs_db(db_path: Path | None = None) -> None:
    """Initialize the jobs table and associated indices."""
    with _get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT NOT NULL,
                role TEXT NOT NULL,
                url TEXT UNIQUE NOT NULL,
                source TEXT DEFAULT 'manual',
                status TEXT NOT NULL DEFAULT 'found',
                score INTEGER DEFAULT 0,
                notes TEXT DEFAULT '',
                found_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                resume_version TEXT DEFAULT ''
            );
            """
        )
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_url ON jobs (url);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status);")
        conn.commit()


def save_job(
    company: str,
    role: str,
    url: str,
    source: str = "manual",
    score: int = 0,
    notes: str = "",
    resume_version: str = "",
    db_path: Path | None = None,
) -> str:
    """Save a job opportunity to the database, enforcing deduplication by URL.

    Args:
        company: Company or organization name.
        role: Job position title.
        url: Direct link to the job posting (UNIQUE).
        source: Source channel (e.g., 'greenhouse', 'lever', 'web_search', 'manual').
        score: Match score (0-100).
        notes: User or agent notes.
        resume_version: Identifier or path of resume tailored for this role.
        db_path: Optional custom database path for testing.

    Returns:
        Status summary indicating whether the job was saved or already tracked.
    """
    clean_url = url.strip()
    clean_company = company.strip()
    clean_role = role.strip()

    if not clean_url:
        return "ERROR: Job URL cannot be empty."
    if not clean_company or not clean_role:
        return "ERROR: Company and role must be provided."

    init_jobs_db(db_path)
    now = datetime.now().isoformat()

    with _get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, status, company, role, score FROM jobs WHERE url = ?;", (clean_url,))
        existing = cursor.fetchone()
        if existing:
            return (
                f"NOTICE: Job already tracked (ID #{existing['id']}): '{existing['role']}' "
                f"at '{existing['company']}' with status '{existing['status']}'. "
                f"URL deduplicated; not added again."
            )

        cursor.execute(
            """
            INSERT INTO jobs (
                company, role, url, source, status, score, notes, found_at, updated_at, resume_version
            )
            VALUES (?, ?, ?, ?, 'found', ?, ?, ?, ?, ?);
            """,
            (
                clean_company,
                clean_role,
                clean_url,
                source.strip().lower(),
                max(0, min(100, score)),
                notes.strip(),
                now,
                now,
                resume_version.strip(),
            ),
        )
        job_id = cursor.lastrowid
        conn.commit()

    return (
        f"SUCCESS: Saved job #{job_id}: '{clean_role}' at '{clean_company}' "
        f"[Score: {score}/100, Status: 'found']."
    )


def list_jobs(
    status: str | None = None,
    min_score: int = 0,
    limit: int = 20,
    db_path: Path | None = None,
) -> str:
    """List tracked jobs matching optional status and minimum score filters.

    Args:
        status: Optional status filter ('found', 'shortlisted', 'drafted', 'applied', 'replied', 'rejected').
        min_score: Minimum match score threshold (0-100).
        limit: Maximum number of jobs to return.
        db_path: Optional custom database path for testing.

    Returns:
        Formatted summary of matching tracked jobs.
    """
    init_jobs_db(db_path)

    query = "SELECT id, company, role, url, source, status, score, notes, updated_at FROM jobs WHERE score >= ?"
    params: list[Any] = [min_score]

    if status:
        norm_status = status.strip().lower()
        if norm_status not in VALID_STATUSES:
            return f"ERROR: Invalid status '{status}'. Valid options: {sorted(VALID_STATUSES)}"
        query += " AND status = ?"
        params.append(norm_status)

    query += " ORDER BY score DESC, updated_at DESC LIMIT ?;"
    params.append(limit)

    with _get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()

    if not rows:
        filter_desc = f"status='{status}'" if status else "all statuses"
        return f"No jobs found with {filter_desc} and score >= {min_score}."

    lines = [f"Tracked Jobs ({len(rows)} results, min_score={min_score}):\n"]
    for row in rows:
        lines.append(
            f"• [#{row['id']}] {row['role']} at {row['company']}\n"
            f"  Status: {row['status'].upper()} | Score: {row['score']}/100 | Source: {row['source']}\n"
            f"  URL: {row['url']}\n"
            + (f"  Notes: {row['notes']}\n" if row['notes'] else "")
        )

    return "\n".join(lines)


def update_job_status(
    url: str,
    status: str,
    notes: str | None = None,
    resume_version: str | None = None,
    db_path: Path | None = None,
) -> str:
    """Update application tracking status and metadata for a job by its unique URL.

    Args:
        url: The exact URL of the tracked job.
        status: New status ('found', 'shortlisted', 'drafted', 'applied', 'replied', 'rejected').
        notes: Optional updated notes.
        resume_version: Optional updated resume version string.
        db_path: Optional custom database path for testing.

    Returns:
        Confirmation message of the updated record.
    """
    clean_url = url.strip()
    norm_status = status.strip().lower()

    if norm_status not in VALID_STATUSES:
        return f"ERROR: Invalid status '{status}'. Must be one of: {sorted(VALID_STATUSES)}"

    init_jobs_db(db_path)
    now = datetime.now().isoformat()

    with _get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, company, role, status FROM jobs WHERE url = ?;", (clean_url,))
        existing = cursor.fetchone()
        if not existing:
            return f"ERROR: No tracked job found for URL: {clean_url}"

        updates = ["status = ?", "updated_at = ?"]
        params: list[Any] = [norm_status, now]

        if notes is not None:
            updates.append("notes = ?")
            params.append(notes.strip())
        if resume_version is not None:
            updates.append("resume_version = ?")
            params.append(resume_version.strip())

        params.append(clean_url)
        cursor.execute(f"UPDATE jobs SET {', '.join(updates)} WHERE url = ?;", tuple(params))
        conn.commit()

    return (
        f"SUCCESS: Updated job #{existing['id']} ('{existing['role']}' at '{existing['company']}') "
        f"status: {existing['status']} -> {norm_status}."
    )


def fetch_greenhouse_jobs(board_token: str, max_results: int = 10) -> str:
    """Fetch public job listings from Greenhouse for a company, filtered by profile target roles.

    Text is treated as untrusted and wrapped in <untrusted_web_content> tags.

    Args:
        board_token: The company's greenhouse board token (e.g., 'stripe', 'figma', 'airbnb').
        max_results: Maximum postings to return.

    Returns:
        Delimited text representation of matching job postings.
    """
    clean_token = board_token.strip().lower()
    if not clean_token:
        return "ERROR: Please specify a greenhouse board token."

    api_url = f"https://boards-api.greenhouse.io/v1/boards/{clean_token}/jobs?content=true"

    try:
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": "my-agent-job-search/1.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return f"ERROR: Failed to fetch Greenhouse jobs for '{board_token}': {exc}"

    jobs_list = data.get("jobs", [])
    if not jobs_list:
        return f"No jobs returned for Greenhouse board '{board_token}'."

    profile = load_user_profile()
    target_roles = [r.lower() for r in profile.get("target_roles", []) if isinstance(r, str)]

    # Filter by target role keywords if available
    matched_jobs = []
    for job in jobs_list:
        title = job.get("title", "")
        if target_roles:
            title_lower = title.lower()
            if any(role in title_lower or any(word in title_lower for word in role.split()) for role in target_roles):
                matched_jobs.append(job)
        else:
            matched_jobs.append(job)

    selected = matched_jobs[:max_results] if matched_jobs else jobs_list[:max_results]

    lines = [f"Greenhouse Jobs for '{clean_token}' ({len(selected)} listings):\n"]
    for j in selected:
        title = j.get("title", "Untitled")
        url = j.get("absolute_url") or ""
        location = (j.get("location") or {}).get("name", "Unknown location")
        lines.append(f"• Title: {title}\n  URL: {url}\n  Location: {location}\n")

    inner_content = "\n".join(lines)
    source_tag = f"greenhouse:{clean_token}"
    return f'{_UNTRUSTED_OPEN.format(source=source_tag)}\n{inner_content}\n{_UNTRUSTED_CLOSE}'


def fetch_lever_jobs(site: str, max_results: int = 10) -> str:
    """Fetch public job listings from Lever for a company, filtered by profile target roles.

    Text is treated as untrusted and wrapped in <untrusted_web_content> tags.

    Args:
        site: The company's lever site identifier (e.g., 'netflix', 'spotify').
        max_results: Maximum postings to return.

    Returns:
        Delimited text representation of matching job postings.
    """
    clean_site = site.strip().lower()
    if not clean_site:
        return "ERROR: Please specify a Lever site name."

    api_url = f"https://api.lever.co/v0/postings/{clean_site}?mode=json"

    try:
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": "my-agent-job-search/1.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            postings = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return f"ERROR: Failed to fetch Lever jobs for '{clean_site}': {exc}"

    if not isinstance(postings, list) or not postings:
        return f"No jobs returned for Lever site '{clean_site}'."

    profile = load_user_profile()
    target_roles = [r.lower() for r in profile.get("target_roles", []) if isinstance(r, str)]

    matched_jobs = []
    for job in postings:
        title = job.get("text", "")
        if target_roles:
            title_lower = title.lower()
            if any(role in title_lower or any(word in title_lower for word in role.split()) for role in target_roles):
                matched_jobs.append(job)
        else:
            matched_jobs.append(job)

    selected = matched_jobs[:max_results] if matched_jobs else postings[:max_results]

    lines = [f"Lever Jobs for '{clean_site}' ({len(selected)} listings):\n"]
    for j in selected:
        title = j.get("text", "Untitled")
        url = j.get("hostedUrl") or j.get("applyUrl") or ""
        categories = j.get("categories") or {}
        location = categories.get("location") or "Unknown location"
        team = categories.get("team") or ""
        lines.append(f"• Title: {title}\n  URL: {url}\n  Location: {location} {f'({team})' if team else ''}\n")

    inner_content = "\n".join(lines)
    source_tag = f"lever:{clean_site}"
    return f'{_UNTRUSTED_OPEN.format(source=source_tag)}\n{inner_content}\n{_UNTRUSTED_CLOSE}'


def score_job(
    job_description: str,
    job_url: str | None = None,
    db_path: Path | None = None,
) -> str:
    """Analyze and score a job description against the active user profile.

    Computes match score (0-100), reasons, matched skills, and missing skills.
    If job_url is provided and exists in the jobs database, updates its score.

    Args:
        job_description: Plain text or excerpt of the job posting / requirements.
        job_url: Optional URL of the tracked job to update in the database.
        db_path: Optional custom database path for testing.

    Returns:
        Structured JSON string containing: score, reasons, matched_skills, missing_skills.
    """
    clean_desc = job_description.strip().lower()
    if not clean_desc:
        return json.dumps({"error": "Empty job description provided", "score": 0})

    profile = load_user_profile()

    # Heuristic skill checklist
    common_skills = [
        "python", "javascript", "typescript", "react", "fastapi", "django",
        "sql", "sqlite", "postgresql", "docker", "git", "linux", "rest", "api",
        "machine learning", "ai", "llm", "pytest", "playwright", "aws", "gcp",
        "ci/cd", "automation", "node", "c++", "java"
    ]

    # Target roles
    target_roles = [r.lower() for r in profile.get("target_roles", []) if isinstance(r, str)]

    matched_skills = [s for s in common_skills if s in clean_desc]
    # Highlight skills mentioned in JD that aren't prominent
    missing_candidates = [
        s for s in ["kubernetes", "graphql", "rust", "go", "terraform", "redis", "kafka", "spark"]
        if s in clean_desc
    ]

    base_score = 40
    reasons: list[str] = []

    # Role keyword relevance
    role_matched = False
    for role in target_roles:
        if role in clean_desc or any(w in clean_desc for w in role.split()):
            role_matched = True
            reasons.append(f"Job matches target role interest: '{role}'")
            base_score += 25
            break

    if not role_matched and target_roles:
        reasons.append("Role does not directly match primary target roles list.")

    # Skill matches
    if matched_skills:
        skill_boost = min(30, len(matched_skills) * 6)
        base_score += skill_boost
        reasons.append(f"Matched key technical competencies: {', '.join(matched_skills[:5])}")
    else:
        reasons.append("Few matching core technical keywords identified in posting.")

    # Location / student / intern relevance
    if "intern" in clean_desc or "internship" in clean_desc or "junior" in clean_desc or "new grad" in clean_desc:
        base_score += 10
        reasons.append("Role is open to interns or early-career candidates.")

    final_score = max(0, min(100, base_score))

    result = {
        "score": final_score,
        "reasons": reasons,
        "matched_skills": matched_skills,
        "missing_skills": missing_candidates,
    }

    # If job_url is provided, update score in database
    if job_url:
        try:
            init_jobs_db(db_path)
            now = datetime.now().isoformat()
            with _get_connection(db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE jobs SET score = ?, updated_at = ? WHERE url = ?;",
                    (final_score, now, job_url.strip()),
                )
                conn.commit()
        except Exception:
            pass

    return json.dumps(result, indent=2)


# ============================================================================
# TOOL SCHEMAS
# ============================================================================

SAVE_JOB_SCHEMA: dict[str, Any] = {
    "name": "save_job",
    "description": (
        "Saves a job posting to the personal tracking database. Automatically dedupes by URL "
        "to prevent applying multiple times to the same position."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "company": {"type": "string", "description": "Company name (e.g. 'Stripe')."},
            "role": {"type": "string", "description": "Job title (e.g. 'Software Engineer Intern')."},
            "url": {"type": "string", "description": "Direct application or posting URL."},
            "source": {"type": "string", "description": "Source (greenhouse, lever, search, manual)."},
            "score": {"type": "integer", "description": "Match score 0-100."},
            "notes": {"type": "string", "description": "Notes on requirements, referral, or status."},
            "resume_version": {"type": "string", "description": "Filename of resume used (e.g. 'resume.pdf')."},
        },
        "required": ["company", "role", "url"],
    },
}

LIST_JOBS_SCHEMA: dict[str, Any] = {
    "name": "list_jobs",
    "description": (
        "Lists tracked job applications filtered by status ('found', 'shortlisted', 'drafted', "
        "'applied', 'replied', 'rejected') and minimum match score."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "status": {"type": "string", "description": "Status filter (optional)."},
            "min_score": {"type": "integer", "description": "Minimum score filter (default 0)."},
            "limit": {"type": "integer", "description": "Max results to return (default 20)."},
        },
    },
}

UPDATE_JOB_STATUS_SCHEMA: dict[str, Any] = {
    "name": "update_job_status",
    "description": (
        "Updates tracking status for a job application by its URL (e.g., mark as 'applied', "
        "'shortlisted', 'rejected')."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "Exact job posting URL."},
            "status": {
                "type": "string",
                "description": "New status: 'found', 'shortlisted', 'drafted', 'applied', 'replied', 'rejected'.",
            },
            "notes": {"type": "string", "description": "Optional notes update."},
            "resume_version": {"type": "string", "description": "Optional resume version identifier."},
        },
        "required": ["url", "status"],
    },
}

FETCH_GREENHOUSE_JOBS_SCHEMA: dict[str, Any] = {
    "name": "fetch_greenhouse_jobs",
    "description": (
        "Fetches open job listings from a company's public Greenhouse board (boards-api.greenhouse.io), "
        "filtering by user's profile target roles. Output is treated as untrusted web content."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "board_token": {"type": "string", "description": "Greenhouse board identifier (e.g. 'stripe')."},
            "max_results": {"type": "integer", "description": "Max listings to fetch (default 10)."},
        },
        "required": ["board_token"],
    },
}

FETCH_LEVER_JOBS_SCHEMA: dict[str, Any] = {
    "name": "fetch_lever_jobs",
    "description": (
        "Fetches open job listings from a company's public Lever board (api.lever.co), "
        "filtering by user's profile target roles. Output is treated as untrusted web content."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "site": {"type": "string", "description": "Lever site identifier (e.g. 'netflix')."},
            "max_results": {"type": "integer", "description": "Max listings to fetch (default 10)."},
        },
        "required": ["site"],
    },
}

SCORE_JOB_SCHEMA: dict[str, Any] = {
    "name": "score_job",
    "description": (
        "Scores a job description against the user's profile (target roles, skills). "
        "Returns JSON with score (0-100), reasons, matched skills, and missing skills."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "job_description": {"type": "string", "description": "The text of the job description or requirements."},
            "job_url": {"type": "string", "description": "Optional URL of a saved job to update its score in the DB."},
        },
        "required": ["job_description"],
    },
}
