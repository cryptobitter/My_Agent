"""Task execution reporter module for my-agent.

Tracks and compiles comprehensive execution reports for tasks performed by the agent:
- Actions and tools executed with inputs and outputs
- Files created or modified
- Shell commands run and applications launched
- Web searches performed and browser interactions
- Step counts and token consumption metrics
- Automatic export to workspace/reports/ and Google Drive cloud sync
"""

from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from agent.config import WORKSPACE_DIR


@dataclass
class ActionRecord:
    """Record of an individual tool invocation."""

    step: int
    tool_name: str
    args: dict[str, Any]
    result: str
    status: str = "success"  # "success", "denied", "error"
    timestamp: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


class TaskReport:
    """Aggregates execution metrics, actions taken, and outputs for a task turn."""

    def __init__(self, goal: str, session_id: str | None = None):
        self.goal = goal
        self.session_id = session_id or "default"
        self.start_time = datetime.now()
        self.end_time: datetime | None = None
        self.steps: int = 0
        self.total_tokens: int = 0
        self.status: str = "In Progress"
        self.actions: list[ActionRecord] = []

    def record_action(
        self,
        step: int,
        tool_name: str,
        args: dict[str, Any],
        result: str,
        status: str = "success",
    ) -> None:
        """Record an executed tool action."""
        record = ActionRecord(
            step=step,
            tool_name=tool_name,
            args=args,
            result=result,
            status=status,
        )
        self.actions.append(record)

    def finalize(self, steps: int, total_tokens: int, status: str = "Completed") -> None:
        """Finalize the report upon task conclusion."""
        self.end_time = datetime.now()
        self.steps = steps
        self.total_tokens = total_tokens
        self.status = status

    def has_actions(self) -> bool:
        """Return True if any tools were called during this task."""
        return len(self.actions) > 0

    def get_files_affected(self) -> list[str]:
        """Extract paths of all files created, read, or modified."""
        files = []
        for a in self.actions:
            if a.tool_name in ("write_file", "read_file"):
                p = a.args.get("path")
                if p and p not in files:
                    files.append(str(p))
        return files

    def get_commands_run(self) -> list[str]:
        """Extract shell commands executed."""
        cmds = []
        for a in self.actions:
            if a.tool_name == "run_shell":
                c = a.args.get("command")
                if c and c not in cmds:
                    cmds.append(str(c))
        return cmds

    def get_apps_launched(self) -> list[str]:
        """Extract desktop applications opened."""
        apps = []
        for a in self.actions:
            if a.tool_name == "launch_app":
                app = a.args.get("app_name")
                if app and app not in apps:
                    apps.append(str(app))
        return apps

    def get_web_activity(self) -> list[str]:
        """Extract web searches and visited URLs."""
        activities = []
        for a in self.actions:
            if a.tool_name == "web_search":
                q = a.args.get("query")
                if q:
                    activities.append(f"Searched: \"{q}\"")
            elif a.tool_name in ("fetch_page", "browse_and_fill"):
                u = a.args.get("url")
                action_kind = "Filled Application at" if a.tool_name == "browse_and_fill" else "Fetched"
                if u:
                    activities.append(f"{action_kind} {u}")
        return activities

    def format_terminal_summary(self) -> str:
        """Format a clear, concise terminal banner summarizing the task execution."""
        if not self.has_actions():
            return ""

        dur = ""
        if self.end_time:
            secs = round((self.end_time - self.start_time).total_seconds(), 1)
            dur = f" | {secs}s"

        lines = [
            "\n" + "=" * 64,
            " 📋 TASK EXECUTION REPORT",
            "=" * 64,
            f" • Status: {self.status} ({self.steps} steps | {self.total_tokens:,} tokens{dur})",
            f" • Goal: {self.goal[:60]}{'...' if len(self.goal) > 60 else ''}",
        ]

        # Summarize actions by step
        if self.actions:
            lines.append(" • Actions Taken:")
            for idx, a in enumerate(self.actions, 1):
                status_mark = "✔" if a.status == "success" else ("⛔ Denied" if a.status == "denied" else "✖ Error")
                detail = _summarize_action_detail(a)
                lines.append(f"   {idx}. [{a.tool_name}] {detail} ({status_mark})")

        files = self.get_files_affected()
        if files:
            lines.append(f" • Files Involved: {', '.join(files[:4])}{'...' if len(files) > 4 else ''}")

        apps = self.get_apps_launched()
        if apps:
            lines.append(f" • Apps Launched: {', '.join(apps)}")

        cmds = self.get_commands_run()
        if cmds:
            lines.append(f" • Shell Commands: {', '.join(cmds[:2])}{'...' if len(cmds) > 2 else ''}")

        lines.append(" • Full Report: workspace/reports/latest_report.md")
        lines.append("=" * 64)
        return "\n".join(lines)

    def format_markdown_report(self) -> str:
        """Generate a complete Markdown report documenting every tool invocation."""
        start_str = self.start_time.strftime("%Y-%m-%d %H:%M:%S")
        end_str = self.end_time.strftime("%Y-%m-%d %H:%M:%S") if self.end_time else "N/A"
        duration_sec = (
            round((self.end_time - self.start_time).total_seconds(), 2)
            if self.end_time
            else "N/A"
        )

        md = [
            f"# Task Execution Report",
            f"",
            f"**Task / Goal**: {self.goal}  ",
            f"**Status**: `{self.status}`  ",
            f"**Session**: `{self.session_id}`  ",
            f"**Started**: {start_str} | **Ended**: {end_str} ({duration_sec}s)  ",
            f"**Total Steps**: {self.steps} | **Total Tokens**: {self.total_tokens:,}  ",
            f"",
            f"---",
            f"",
            f"## Executive Summary",
            f"",
            f"- **Actions Executed**: {len(self.actions)}",
            f"- **Files Involved**: {len(self.get_files_affected())}",
            f"- **Shell Commands**: {len(self.get_commands_run())}",
            f"- **Applications Opened**: {len(self.get_apps_launched())}",
            f"- **Web/Browser Interactions**: {len(self.get_web_activity())}",
            f"",
            f"---",
            f"",
            f"## Detailed Action Log",
            f"",
        ]

        if not self.actions:
            md.append("*No tools were executed for this query (handled purely via model reasoning).*")
        else:
            for idx, a in enumerate(self.actions, 1):
                md.append(f"### {idx}. Tool: `{a.tool_name}` (Step {a.step})")
                md.append(f"- **Time**: {a.timestamp}")
                md.append(f"- **Status**: `{a.status}`")
                md.append(f"- **Arguments**:")
                md.append("```json")
                md.append(json.dumps(a.args, indent=2, ensure_ascii=False))
                md.append("```")
                
                # Truncate large result for clean presentation
                preview = a.result
                if len(preview) > 800:
                    preview = preview[:800] + f"\n... [truncated {len(preview) - 800} additional characters]"

                md.append(f"- **Output Preview**:")
                md.append("```text")
                md.append(preview)
                md.append("```")
                md.append("")

        md.append("---")
        md.append("*Generated automatically by my-agent execution reporter.*")
        return "\n".join(md)

    def save_report(self, base_workspace: Path | None = None) -> tuple[Path, Path]:
        """Save report to workspace/reports/latest_report.md and a timestamped file."""
        ws = base_workspace or WORKSPACE_DIR
        reports_dir = ws / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)

        timestamp_slug = self.start_time.strftime("%Y%m%d_%H%M%S")
        archive_path = reports_dir / f"report_{timestamp_slug}.md"
        latest_path = reports_dir / "latest_report.md"

        content = self.format_markdown_report()
        archive_path.write_text(content, encoding="utf-8")
        latest_path.write_text(content, encoding="utf-8")

        return latest_path, archive_path


def _summarize_action_detail(action: ActionRecord) -> str:
    """Generate a clean 1-line description of what the tool did."""
    name = action.tool_name
    args = action.args

    if name == "write_file":
        return f"Wrote {args.get('path', 'file')}"
    elif name == "read_file":
        return f"Read {args.get('path', 'file')}"
    elif name == "list_dir":
        return f"Listed directory {args.get('path', '.')}"
    elif name == "run_shell":
        cmd = args.get("command", "")
        return f"Ran `{cmd[:40]}{'...' if len(cmd) > 40 else ''}`"
    elif name == "launch_app":
        return f"Launched app: {args.get('app_name', '')}"
    elif name == "web_search":
        return f"Web search: \"{args.get('query', '')[:35]}\""
    elif name == "fetch_page":
        return f"Fetched URL: {args.get('url', '')[:40]}"
    elif name == "browse_and_fill":
        return f"Form auto-fill: {args.get('url', '')[:40]}"
    elif name == "get_time":
        return "Checked system clock"
    else:
        return f"Invoked {name}"
