"""Append-only Audit Log — Phase 7.

Writes one JSON line per tool call to logs/audit.jsonl with:
  timestamp, session_id, tool, args (secrets/tokens redacted),
  risk_level, approval_decision, source, result_status, duration_ms.

Rules:
- append-only: the file is opened with mode 'a', never truncated.
- Never logs .env values, API keys, or secrets.
- Argument values whose keys look like secrets are replaced with <redacted>.
"""

import json
import re
import time
from pathlib import Path
from typing import Any

from agent.config import BASE_DIR

# Audit log path; kept alongside other logs and covered by .gitignore (logs/*.jsonl)
AUDIT_LOG_PATH: Path = BASE_DIR / "logs" / "audit.jsonl"

# Pattern for argument keys that may contain secrets
_SECRET_KEY_RE = re.compile(
    r"(key|token|secret|password|passwd|api_key|apikey|credential|auth)",
    re.IGNORECASE,
)


def _redact_args(args: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of args with secret-looking values replaced by '<redacted>'."""
    redacted: dict[str, Any] = {}
    for k, v in args.items():
        if _SECRET_KEY_RE.search(k):
            redacted[k] = "<redacted>"
        elif isinstance(v, dict):
            redacted[k] = _redact_args(v)
        elif isinstance(v, str) and len(v) > 500:
            # Truncate very long strings to prevent log bloat
            redacted[k] = v[:500] + "… [truncated]"
        else:
            redacted[k] = v
    return redacted


def log_tool_call(
    *,
    session_id: str | None,
    tool: str,
    args: dict[str, Any],
    risk_level: str,
    approval_decision: str,  # "auto" | "approved" | "denied" | "timeout"
    source: str,             # "terminal" | "telegram" | "voice"
    result_status: str,      # "success" | "error" | "denied"
    duration_ms: float,
) -> None:
    """Append one audit record to logs/audit.jsonl.

    Never raises — if the write fails it is silently swallowed so the agent
    loop is never broken by audit failures.
    """
    record: dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "session_id": session_id,
        "tool": tool,
        "args": _redact_args(args),
        "risk_level": risk_level,
        "approval_decision": approval_decision,
        "source": source,
        "result_status": result_status,
        "duration_ms": round(duration_ms, 2),
    }
    try:
        AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT_LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass  # Audit failures must never crash the agent


# ---------------------------------------------------------------------------
# Context-manager helper for timing a tool call
# ---------------------------------------------------------------------------

class AuditTimer:
    """Context manager that measures wall-clock time and writes the audit record on exit.

    Usage::

        with AuditTimer(session_id=sid, tool="write_file", args=args,
                        risk_level=risk, approval_decision="approved",
                        source="terminal") as timer:
            result = run_tool(...)
        timer.write(result_status="success" if not result.startswith("ERROR") else "error")
    """

    def __init__(
        self,
        *,
        session_id: str | None,
        tool: str,
        args: dict[str, Any],
        risk_level: str,
        approval_decision: str,
        source: str,
    ) -> None:
        self.session_id = session_id
        self.tool = tool
        self.args = args
        self.risk_level = risk_level
        self.approval_decision = approval_decision
        self.source = source
        self._start: float = 0.0
        self._duration_ms: float = 0.0

    def __enter__(self) -> "AuditTimer":
        self._start = time.monotonic()
        return self

    def __exit__(self, *_: object) -> None:
        self._duration_ms = (time.monotonic() - self._start) * 1000

    def write(self, result_status: str) -> None:
        """Write the audit record after the context exits."""
        log_tool_call(
            session_id=self.session_id,
            tool=self.tool,
            args=self.args,
            risk_level=self.risk_level,
            approval_decision=self.approval_decision,
            source=self.source,
            result_status=result_status,
            duration_ms=self._duration_ms,
        )
