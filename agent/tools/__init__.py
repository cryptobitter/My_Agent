"""Tool registry module for my-agent.

Maintains available tools, provides their schemas to the LLM,
and safely executes tools without crashing the agent loop.
"""

from typing import Any, Callable
from agent.tools.get_time import GET_TIME_SCHEMA, get_time
from agent.tools.file_tools import (
    LIST_DIR_SCHEMA,
    READ_FILE_SCHEMA,
    SEARCH_ALIAS_SCHEMA,
    SEARCH_FILES_SCHEMA,
    WRITE_FILE_SCHEMA,
    list_dir,
    read_file,
    search_files,
    write_file,
)
from agent.tools.app_launcher import (
    GET_RUNNING_APPS_SCHEMA,
    LAUNCH_APP_SCHEMA,
    LIST_CHROME_PROFILES_SCHEMA,
    get_running_apps,
    launch_app,
    list_chrome_profiles,
)
from agent.tools.browser_tools import BROWSE_AND_FILL_SCHEMA, browse_and_fill
from agent.tools.shell import RUN_SHELL_SCHEMA, run_shell
from agent.tools.web_search import (
    FETCH_PAGE_SCHEMA,
    WEB_SEARCH_SCHEMA,
    fetch_page,
    web_search,
)
from agent.jobs import (
    FETCH_GREENHOUSE_JOBS_SCHEMA,
    FETCH_LEVER_JOBS_SCHEMA,
    LIST_JOBS_SCHEMA,
    SAVE_JOB_SCHEMA,
    SCORE_JOB_SCHEMA,
    UPDATE_JOB_STATUS_SCHEMA,
    fetch_greenhouse_jobs,
    fetch_lever_jobs,
    list_jobs,
    save_job,
    score_job,
    update_job_status,
)

# Central registry of all tools available to the agent.
# Maps tool name to its executable function and neutral schema dict.
REGISTRY: dict[str, dict[str, Any]] = {
    "get_time": {
        "function": get_time,
        "schema": GET_TIME_SCHEMA,
    },
    "read_file": {
        "function": read_file,
        "schema": READ_FILE_SCHEMA,
    },
    "write_file": {
        "function": write_file,
        "schema": WRITE_FILE_SCHEMA,
    },
    "list_dir": {
        "function": list_dir,
        "schema": LIST_DIR_SCHEMA,
    },
    "search_files": {
        "function": search_files,
        "schema": SEARCH_FILES_SCHEMA,
    },
    "search": {
        "function": search_files,
        "schema": SEARCH_ALIAS_SCHEMA,
    },
    "run_shell": {
        "function": run_shell,
        "schema": RUN_SHELL_SCHEMA,
    },
    "launch_app": {
        "function": launch_app,
        "schema": LAUNCH_APP_SCHEMA,
    },
    "get_running_apps": {
        "function": get_running_apps,
        "schema": GET_RUNNING_APPS_SCHEMA,
    },
    "list_chrome_profiles": {
        "function": list_chrome_profiles,
        "schema": LIST_CHROME_PROFILES_SCHEMA,
    },
    "web_search": {
        "function": web_search,
        "schema": WEB_SEARCH_SCHEMA,
    },
    "fetch_page": {
        "function": fetch_page,
        "schema": FETCH_PAGE_SCHEMA,
    },
    "browse_and_fill": {
        "function": browse_and_fill,
        "schema": BROWSE_AND_FILL_SCHEMA,
    },
    "save_job": {
        "function": save_job,
        "schema": SAVE_JOB_SCHEMA,
    },
    "list_jobs": {
        "function": list_jobs,
        "schema": LIST_JOBS_SCHEMA,
    },
    "update_job_status": {
        "function": update_job_status,
        "schema": UPDATE_JOB_STATUS_SCHEMA,
    },
    "fetch_greenhouse_jobs": {
        "function": fetch_greenhouse_jobs,
        "schema": FETCH_GREENHOUSE_JOBS_SCHEMA,
    },
    "fetch_lever_jobs": {
        "function": fetch_lever_jobs,
        "schema": FETCH_LEVER_JOBS_SCHEMA,
    },
    "score_job": {
        "function": score_job,
        "schema": SCORE_JOB_SCHEMA,
    },
}


def get_tool_schemas() -> list[dict]:
    """Return a list of neutral JSON schemas for all registered tools."""
    return [tool["schema"] for tool in REGISTRY.values()]


def run_tool(name: str, args: dict[str, Any]) -> str:
    """Execute a registered tool by name with arguments.

    Safety:
    This function will NEVER raise an exception to crash the agent loop.
    Unknown tools, argument mismatches, or runtime errors are caught and
    returned as descriptive error strings, allowing the LLM to inspect
    the failure and self-correct.
    """
    if name not in REGISTRY:
        return f"ERROR: Unknown tool '{name}'. Available tools: {list(REGISTRY.keys())}"

    tool_entry = REGISTRY[name]
    func: Callable = tool_entry["function"]

    try:
        # Pass arguments as keyword parameters if provided, else call without arguments
        result = func(**args) if args else func()
        return str(result)
    except TypeError as exc:
        return f"ERROR: Invalid arguments provided for tool '{name}': {exc}"
    except Exception as exc:
        return f"ERROR: Exception occurred while running tool '{name}': {exc}"
