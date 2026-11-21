"""Local file operation tools with strict workspace containment.

This module provides tools for reading, writing, and listing files.
For safety, all operations are sandboxed to the `workspace/` directory
to prevent path traversal attacks (e.g. attempting to read ../../passwords).
"""

from pathlib import Path
from agent.config import WORKSPACE_DIR


def _resolve_safe_path(rel_path: str) -> Path:
    """Resolve a relative path, safely permitting workspace and user Desktop when requested.

    Security (Sandbox Boundary):
    Path traversal attacks happen when user or LLM input contains '..' sequences
    or absolute paths like 'C:\\Windows\\System32'. By resolving the path to its
    canonical absolute form and verifying that it is relative to WORKSPACE_DIR
    (or specifically the Desktop when explicitly prefixed with 'desktop/'),
    we prevent escaping to sensitive system directories.
    """
    clean_path = rel_path.strip()

    # Check if target is explicitly on Desktop (e.g. 'desktop/form.html')
    if clean_path.lower().startswith(("desktop/", "desktop\\")):
        sub_path = clean_path[8:].lstrip("\\/")
        desktop_dirs = [
            Path.home() / "OneDrive" / "Desktop",
            Path.home() / "Desktop",
        ]
        for d in desktop_dirs:
            if d.exists():
                target = (d / sub_path).resolve()
                if target.is_relative_to(d.resolve()):
                    return target

    # Standard workspace resolution
    clean_workspace_path = clean_path.lstrip("\\/") if clean_path else "."
    target_path = (WORKSPACE_DIR / clean_workspace_path).resolve()
    workspace_root = WORKSPACE_DIR.resolve()

    if not target_path.is_relative_to(workspace_root):
        raise PermissionError(
            f"Access denied: '{rel_path}' escapes the allowed workspace boundary."
        )

    return target_path


# ============================================================================
# TOOL IMPLEMENTATIONS
# ============================================================================

def read_file(path: str) -> str:
    """Read and return the plain text contents of a file inside workspace."""
    target_path = _resolve_safe_path(path)

    if not target_path.exists():
        return f"ERROR: File '{path}' does not exist in workspace."
    if not target_path.is_file():
        return f"ERROR: '{path}' is a directory, not a file."

    try:
        content = target_path.read_text(encoding="utf-8")
        return content
    except UnicodeDecodeError:
        return f"ERROR: File '{path}' appears to be a binary file and cannot be read as text."
    except Exception as exc:
        return f"ERROR: Failed to read file '{path}': {exc}"


def write_file(path: str, content: str) -> str:
    """Write text content to a file inside workspace, creating parent directories if needed."""
    target_path = _resolve_safe_path(path)

    # Protect against trying to overwrite workspace directory itself as a file
    if target_path == WORKSPACE_DIR.resolve():
        return "ERROR: Cannot overwrite the root workspace directory."

    try:
        # Automatically create any parent directories if they don't exist yet
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(content, encoding="utf-8")

        # Automatically mirror to cloud storage if enabled
        try:
            from agent.cloud_sync import sync_workspace_file
            sync_workspace_file(target_path)
        except Exception:
            pass

        return f"Successfully wrote {len(content)} characters to '{path}'."
    except Exception as exc:
        return f"ERROR: Failed to write to file '{path}': {exc}"


def list_dir(path: str = ".") -> str:
    """List files and subdirectories inside a directory in the workspace."""
    target_path = _resolve_safe_path(path)

    if not target_path.exists():
        return f"ERROR: Directory '{path}' does not exist in workspace."
    if not target_path.is_dir():
        return f"ERROR: '{path}' is a file, not a directory."

    try:
        entries = sorted(target_path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        # Filter out .gitkeep from the human-facing display
        visible_entries = [e for e in entries if e.name != ".gitkeep"]

        if not visible_entries:
            return f"Directory '{path}' is empty."

        lines: list[str] = []
        for entry in visible_entries:
            if entry.is_dir():
                lines.append(f"[DIR]  {entry.name}/")
            else:
                size_bytes = entry.stat().st_size
                lines.append(f"[FILE] {entry.name} ({size_bytes} bytes)")

        return "\n".join(lines)
    except Exception as exc:
        return f"ERROR: Failed to list directory '{path}': {exc}"


def search_files(query: str, path: str = ".", file_pattern: str = "*") -> str:
    """Search for text or keyword inside files in workspace or specified directory.

    Args:
        query: String or keyword to search for.
        path: Relative directory to search in (default is workspace root '.').
        file_pattern: File glob pattern (e.g. '*.html', '*.py', '*').
    """
    clean_q = query.strip()
    if not clean_q:
        return "ERROR: Please provide a query to search for."

    try:
        target_dir = _resolve_safe_path(path)
        if not target_dir.is_dir():
            target_dir = target_dir.parent

        matches: list[str] = []
        q_lower = clean_q.lower()

        for f in target_dir.rglob(file_pattern):
            if f.is_file() and not f.name.startswith(".") and f.name != "desktop.ini":
                try:
                    text = f.read_text(encoding="utf-8", errors="ignore")
                    lines = text.splitlines()
                    for idx, line in enumerate(lines, 1):
                        if q_lower in line.lower():
                            rel_name = f.name
                            try:
                                rel_name = str(f.relative_to(WORKSPACE_DIR.resolve()))
                            except Exception:
                                pass
                            matches.append(f"{rel_name}:{idx}: {line.strip()[:100]}")
                            if len(matches) >= 30:
                                break
                except Exception:
                    continue
            if len(matches) >= 30:
                break

        if not matches:
            return f"No matches found for '{query}' in '{path}'."

        return f"Found {len(matches)} match(es) for '{query}':\n" + "\n".join(matches)
    except Exception as exc:
        return f"ERROR: Failed to search files: {exc}"


# ============================================================================
# NEUTRAL TOOL SCHEMAS
# ============================================================================

READ_FILE_SCHEMA: dict = {
    "name": "read_file",
    "description": "Reads the plain text contents of a file inside the workspace. Use this to inspect notes, source code, or documents.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path of the file to read inside workspace (e.g., 'notes.txt' or 'docs/readme.md').",
            }
        },
        "required": ["path"],
    },
}

WRITE_FILE_SCHEMA: dict = {
    "name": "write_file",
    "description": "Writes text content into a file inside the workspace. Creates parent folders automatically. Overwrites existing files.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path of the file to create or overwrite inside workspace.",
            },
            "content": {
                "type": "string",
                "description": "Text content to write into the file.",
            },
        },
        "required": ["path", "content"],
    },
}

LIST_DIR_SCHEMA: dict = {
    "name": "list_dir",
    "description": "Lists the files and subdirectories located inside a workspace directory.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path of the directory to list inside workspace. Defaults to '.' for the root of workspace.",
            }
        },
    },
}

SEARCH_FILES_SCHEMA: dict = {
    "name": "search_files",
    "description": (
        "Searches for text, code snippets, or keywords inside files across the workspace. "
        "Returns matching filenames, line numbers, and lines of code. Use this whenever looking for where variables, functions, or text appear in project files."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The text, keyword, or snippet to search for inside files.",
            },
            "path": {
                "type": "string",
                "description": "Optional directory to search in (defaults to '.' for workspace root).",
            },
            "file_pattern": {
                "type": "string",
                "description": "Optional file extension or pattern to filter (e.g. '*.html', '*.py', '*').",
            },
        },
        "required": ["query"],
    },
}

# Alias for models that hallucinate 'search'
SEARCH_ALIAS_SCHEMA: dict = {
    "name": "search",
    "description": "Alias for search_files. Searches for text or keywords inside files in the project.",
    "parameters": SEARCH_FILES_SCHEMA["parameters"],
}
