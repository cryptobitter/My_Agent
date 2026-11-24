"""Agent loop module for my-agent.

Implements the fundamental observe-think-act reasoning cycle:
1. Receives user goal.
2. Prompts the LLM with conversational context and registered tools.
3. If tool calls are requested, executes them safely and passes results back.
4. Repeats until the LLM returns a final response or safety limits are hit.

Security additions (Phase 5):
- A per-run ``tainted`` flag is set when untrusted web content enters the
  context.  While tainted, MEDIUM or HIGH tool calls always require approval
  even when AUTO_APPROVE is on.  The approval message notes the taint reason.

Loop correctness (Phase 6):
- ``_finalize_run`` is a single helper used for all early-exit paths so the
  "finalize + save report + format summary" block is never duplicated.
- The system prompt is built once per run (not at import time and again at
  each step).
- The token budget is checked BEFORE the LLM call as well as after.
"""

from typing import Any
from agent.config import MAX_STEPS, TOKEN_BUDGET
from agent.context import build_system_prompt
from agent.emergency import (
    get_abort_reason,
    is_abort_requested,
    request_abort,
    start_emergency_listener,
    stop_emergency_listener,
)
from agent.guardrails import (
    RISK_LOW,
    assess_tool_risk,
    needs_approval,
    request_human_approval,
)
from agent.llm import LLMResponse, call_llm
from agent.memory import compact_history, get_history, save_message
from agent.reporter import TaskReport
from agent.tools import get_tool_schemas, run_tool

# Marker strings produced by web_search / fetch_page (Phase 5)
# Imported from web_search to keep the definition in one place.
from agent.tools.web_search import _UNTRUSTED_MARKER

# Phase 7: append-only audit log
from agent.audit import AuditTimer, log_tool_call


def _is_tainted_content(text: str) -> bool:
    """Return True if ``text`` contains untrusted web content markers."""
    return _UNTRUSTED_MARKER in text


# ---------------------------------------------------------------------------
# Single helper: finalize a run and return the exit message
# ---------------------------------------------------------------------------

def _finalize_run(
    report: TaskReport,
    steps: int,
    total_tokens: int,
    status: str,
    base_message: str,
) -> str:
    """Finalize the TaskReport, optionally save it, and return the exit string."""
    report.finalize(steps=steps, total_tokens=total_tokens, status=status)
    if report.has_actions():
        try:
            report.save_report()
        except Exception:
            pass
        return base_message + f"\n{report.format_terminal_summary()}"
    return base_message


def run_agent(goal: str, session_id: str | None = None) -> str:
    """Execute the agent loop to accomplish the specified user goal.

    Args:
        goal: The user query or task instruction.
        session_id: Optional conversation session ID for persistent SQLite memory.
                    If None, the agent runs in stateless mode for this turn.

    Returns:
        The final text answer from the agent, or a safety-limit warning.
    """
    # 1. Load conversation history from SQLite memory if session_id is provided
    if session_id:
        past_history = get_history(session_id=session_id)
        messages: list[dict[str, Any]] = compact_history(past_history, max_recent_messages=12)
    else:
        messages = []

    # Append current user prompt and save to memory if session is active
    user_msg: dict[str, Any] = {"role": "user", "content": goal}
    messages.append(user_msg)
    if session_id:
        save_message(session_id=session_id, message=user_msg)

    tool_schemas = get_tool_schemas()
    total_tokens: int = 0
    # Build the system prompt exactly once per run (Phase 6)
    active_system_prompt = build_system_prompt()
    report = TaskReport(goal=goal, session_id=session_id)
    # Phase 5: tainted flag — set when untrusted web content enters the context
    tainted: bool = False
    taint_reason: str = ""
    # Phase 7: determine invocation source for audit records
    audit_source = "telegram" if session_id and session_id.startswith("tg_") else "terminal"

    start_emergency_listener()

    try:
        for step in range(1, MAX_STEPS + 1):
            # Check for user abort trigger
            if is_abort_requested():
                reason = get_abort_reason()
                return _finalize_run(
                    report, step, total_tokens,
                    status=f"Aborted: {reason}",
                    base_message=f"\n🛑 [EMERGENCY STOP] Task was immediately halted ({reason}).",
                )

            # Phase 6: check budget BEFORE the LLM call
            if total_tokens > TOKEN_BUDGET:
                return _finalize_run(
                    report, step, total_tokens,
                    status="Stopped: Token budget exceeded",
                    base_message=(
                        f"Agent stopped: Token budget exceeded "
                        f"({total_tokens} > {TOKEN_BUDGET} tokens used)."
                    ),
                )

            # 2. Call the provider-neutral LLM interface
            response: LLMResponse = call_llm(
                messages=messages,
                tools=tool_schemas,
                system_prompt=active_system_prompt,
            )

            # Update running token usage
            step_tokens = response.input_tokens + response.output_tokens
            total_tokens += step_tokens

            # Format and display step progress and token metrics
            tool_names = (
                ", ".join(tc.name for tc in response.tool_calls)
                if response.tool_calls
                else "None"
            )
            taint_indicator = " [TAINTED]" if tainted else ""
            print(
                f"[Step {step}{taint_indicator}] Tools: {tool_names} | "
                f"Tokens: in={response.input_tokens}, out={response.output_tokens} | "
                f"Total: {total_tokens}"
            )

            # Enforce the overall token budget (post-call check)
            if total_tokens > TOKEN_BUDGET:
                return _finalize_run(
                    report, step, total_tokens,
                    status="Stopped: Token budget exceeded",
                    base_message=(
                        f"Agent stopped: Token budget exceeded "
                        f"({total_tokens} > {TOKEN_BUDGET} tokens used)."
                    ),
                )

            # 3. Append assistant's reply to conversation history and memory
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": response.text,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "name": tc.name,
                        "args": tc.args,
                        "thought_signature": getattr(tc, "thought_signature", None),
                    }
                    for tc in response.tool_calls
                ],
            }
            messages.append(assistant_msg)
            if session_id:
                save_message(session_id=session_id, message=assistant_msg)

            # 4. If no tools are requested, we have reached the final answer
            if not response.tool_calls:
                final_text = response.text or ""
                # Handle reply cut off by max output tokens
                if response.finish_reason in ("MAX_TOKENS", "LENGTH", "FinishReason.MAX_TOKENS"):
                    final_text += (
                        "\n[Warning: Model output was truncated because max tokens was reached.]"
                    )
                return _finalize_run(
                    report, step, total_tokens,
                    status="Completed",
                    base_message=final_text,
                )

            # 5. Otherwise, execute each requested tool and append results to history
            for tc in response.tool_calls:
                # Check for user abort trigger between tool executions
                if is_abort_requested():
                    reason = get_abort_reason()
                    return _finalize_run(
                        report, step, total_tokens,
                        status=f"Aborted: {reason}",
                        base_message=f"\n🛑 [EMERGENCY STOP] Task was immediately halted ({reason}).",
                    )

                # Phase 5 taint gate: while tainted, force approval for MEDIUM/HIGH tools
                risk_level, _risk_reason = assess_tool_risk(tc.name, tc.args)
                force_approval_due_to_taint = tainted and risk_level != RISK_LOW

                # Phase 3: Human Approval & Guardrail Check
                if needs_approval(tool_name=tc.name, args=tc.args) or force_approval_due_to_taint:
                    approval_note = (
                        f" [requested after reading web content: {taint_reason}]"
                        if force_approval_due_to_taint
                        else ""
                    )
                    is_approved = request_human_approval(
                        tool_name=tc.name,
                        args=tc.args,
                        extra_note=approval_note,
                    )
                    if not is_approved:
                        # Provide feedback to the LLM that the user declined permission
                        denied_msg = (
                            f"USER_DENIED: The user denied permission to execute tool '{tc.name}'."
                        )
                        # Phase 7: audit the denial
                        log_tool_call(
                            session_id=session_id,
                            tool=tc.name,
                            args=tc.args,
                            risk_level=risk_level,
                            approval_decision="denied",
                            source=audit_source,
                            result_status="denied",
                            duration_ms=0.0,
                        )
                        report.record_action(
                            step=step,
                            tool_name=tc.name,
                            args=tc.args,
                            result=denied_msg,
                            status="denied",
                        )
                        denied_turn: dict[str, Any] = {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": denied_msg,
                        }
                        messages.append(denied_turn)
                        if session_id:
                            save_message(session_id=session_id, message=denied_turn)
                        continue

                # Phase 7: audit the tool call with timing
                _needs_human = needs_approval(tool_name=tc.name, args=tc.args) or force_approval_due_to_taint
                _approval_decision = "approved" if _needs_human else "auto"
                with AuditTimer(
                    session_id=session_id,
                    tool=tc.name,
                    args=tc.args,
                    risk_level=risk_level,
                    approval_decision=_approval_decision,
                    source=audit_source,
                ) as _audit:
                    result = run_tool(name=tc.name, args=tc.args)
                status = "error" if result.startswith("ERROR:") else "success"
                _audit.write(result_status=status)
                report.record_action(
                    step=step,
                    tool_name=tc.name,
                    args=tc.args,
                    result=result,
                    status=status,
                )

                # Phase 5: set tainted flag if the result contains untrusted web content
                if _is_tainted_content(result):
                    tainted = True
                    taint_reason = tc.name

                tool_turn: dict[str, Any] = {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": result,
                }
                messages.append(tool_turn)
                if session_id:
                    save_message(session_id=session_id, message=tool_turn)

        # Reached step limit without concluding
        return _finalize_run(
            report, MAX_STEPS, total_tokens,
            status=f"Stopped: Step limit reached ({MAX_STEPS} steps)",
            base_message=f"Agent stopped: step limit reached ({MAX_STEPS} steps).",
        )

    except KeyboardInterrupt:
        reason = "Keyboard interrupt (Ctrl+C)"
        request_abort(reason)
        return _finalize_run(
            report,
            step if "step" in locals() else 1,  # type: ignore[name-defined]
            total_tokens,
            status=f"Aborted: {reason}",
            base_message=f"\n🛑 [EMERGENCY STOP] Task was immediately halted by user ({reason}).",
        )

    finally:
        stop_emergency_listener()
