"""Agent loop module for my-agent.

Implements the fundamental observe-think-act reasoning cycle:
1. Receives user goal.
2. Prompts the LLM with conversational context and registered tools.
3. If tool calls are requested, executes them safely and passes results back.
4. Repeats until the LLM returns a final response or safety limits are hit.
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
from agent.guardrails import needs_approval, request_human_approval
from agent.llm import LLMResponse, call_llm
from agent.memory import compact_history, get_history, save_message
from agent.reporter import TaskReport
from agent.tools import get_tool_schemas, run_tool

# Default fallback system prompt (dynamically enriched per run)
SYSTEM_PROMPT: str = build_system_prompt()


def run_agent(goal: str, session_id: str | None = None) -> str:
    """Execute the agent loop to accomplish the specified user goal.

    Args:
        goal: The user query or task instruction.
        session_id: Optional conversation session ID for persistent SQLite memory (Phase 5).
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
    active_system_prompt = build_system_prompt()
    report = TaskReport(goal=goal, session_id=session_id)

    start_emergency_listener()

    try:
        for step in range(1, MAX_STEPS + 1):
            # Check for user abort trigger
            if is_abort_requested():
                reason = get_abort_reason()
                report.finalize(steps=step, total_tokens=total_tokens, status=f"Aborted: {reason}")
                if report.has_actions():
                    try:
                        report.save_report()
                    except Exception:
                        pass
                msg = f"\n🛑 [EMERGENCY STOP] Task was immediately halted ({reason})."
                if report.has_actions():
                    msg += f"\n{report.format_terminal_summary()}"
                return msg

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
            print(
                f"[Step {step}] Tools: {tool_names} | "
                f"Tokens: in={response.input_tokens}, out={response.output_tokens} | "
                f"Total: {total_tokens}"
            )

            # Enforce the overall token budget
            if total_tokens > TOKEN_BUDGET:
                report.finalize(
                    steps=step,
                    total_tokens=total_tokens,
                    status="Stopped: Token budget exceeded",
                )
                msg = (
                    f"Agent stopped: Token budget exceeded "
                    f"({total_tokens} > {TOKEN_BUDGET} tokens used)."
                )
                if report.has_actions():
                    try:
                        report.save_report()
                    except Exception:
                        pass
                    msg += f"\n{report.format_terminal_summary()}"
                return msg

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
                report.finalize(
                    steps=step,
                    total_tokens=total_tokens,
                    status="Completed",
                )
                if report.has_actions():
                    try:
                        report.save_report()
                    except Exception:
                        pass
                    final_text += f"\n{report.format_terminal_summary()}"
                return final_text

            # 5. Otherwise, execute each requested tool and append results to history
            for tc in response.tool_calls:
                # Check for user abort trigger between tool executions
                if is_abort_requested():
                    reason = get_abort_reason()
                    report.finalize(steps=step, total_tokens=total_tokens, status=f"Aborted: {reason}")
                    if report.has_actions():
                        try:
                            report.save_report()
                        except Exception:
                            pass
                    msg = f"\n🛑 [EMERGENCY STOP] Task was immediately halted ({reason})."
                    if report.has_actions():
                        msg += f"\n{report.format_terminal_summary()}"
                    return msg

                # Phase 3: Human Approval & Guardrail Check
                # Check if this tool invocation poses risk (e.g. mutating files).
                if needs_approval(tool_name=tc.name, args=tc.args):
                    is_approved = request_human_approval(tool_name=tc.name, args=tc.args)
                    if not is_approved:
                        # Provide feedback to the LLM that the user declined permission
                        denied_msg = (
                            f"USER_DENIED: The user denied permission to execute tool '{tc.name}'."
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

                result = run_tool(name=tc.name, args=tc.args)
                status = "error" if result.startswith("ERROR:") else "success"
                report.record_action(
                    step=step,
                    tool_name=tc.name,
                    args=tc.args,
                    result=result,
                    status=status,
                )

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
        report.finalize(
            steps=MAX_STEPS,
            total_tokens=total_tokens,
            status=f"Stopped: Step limit reached ({MAX_STEPS} steps)",
        )
        msg = f"Agent stopped: step limit reached ({MAX_STEPS} steps)."
        if report.has_actions():
            try:
                report.save_report()
            except Exception:
                pass
            msg += f"\n{report.format_terminal_summary()}"
        return msg

    except KeyboardInterrupt:
        reason = "Keyboard interrupt (Ctrl+C)"
        request_abort(reason)
        report.finalize(steps=step if "step" in locals() else 1, total_tokens=total_tokens, status=f"Aborted: {reason}")
        if report.has_actions():
            try:
                report.save_report()
            except Exception:
                pass
        msg = f"\n🛑 [EMERGENCY STOP] Task was immediately halted by user ({reason})."
        if report.has_actions():
            msg += f"\n{report.format_terminal_summary()}"
        return msg

    finally:
        stop_emergency_listener()
