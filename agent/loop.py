"""Agent loop module for my-agent.

Implements the fundamental observe-think-act reasoning cycle:
1. Receives user goal.
2. Prompts the LLM with conversational context and registered tools.
3. If tool calls are requested, executes them safely and passes results back.
4. Repeats until the LLM returns a final response or safety limits are hit.
"""

from typing import Any
from agent.config import MAX_STEPS, TOKEN_BUDGET
from agent.guardrails import needs_approval, request_human_approval
from agent.llm import LLMResponse, call_llm
from agent.tools import get_tool_schemas, run_tool

# System prompt defining the identity, behavioral constraints, and instructions
SYSTEM_PROMPT: str = """You are a careful personal assistant running on the user's laptop.
Rules:
1. Use tools when you need external or up-to-date information.
2. Ask the user if unclear.
3. Never invent or hallucinate tool results; only use what tools return.
4. Be concise, direct, and factual in your answers.
5. For large or complex tasks, break the work down into small, logical steps. Create or modify one file at a time rather than trying to do everything in a single turn.
"""


def run_agent(goal: str) -> str:
    """Execute the agent loop to accomplish the specified user goal.

    Args:
        goal: The user query or task instruction.

    Returns:
        The final text answer from the agent, or a safety-limit warning.
    """
    # 1. Initialize neutral conversation history with the user's goal
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": goal}
    ]

    tool_schemas = get_tool_schemas()
    total_tokens: int = 0

    for step in range(1, MAX_STEPS + 1):
        # 2. Call the provider-neutral LLM interface
        response: LLMResponse = call_llm(
            messages=messages,
            tools=tool_schemas,
            system_prompt=SYSTEM_PROMPT,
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
            return (
                f"Agent stopped: Token budget exceeded "
                f"({total_tokens} > {TOKEN_BUDGET} tokens used)."
            )

        # 3. Append assistant's reply to conversation history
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

        # 4. If no tools are requested, we have reached the final answer
        if not response.tool_calls:
            final_text = response.text or ""
            # Handle reply cut off by max output tokens
            if response.finish_reason in ("MAX_TOKENS", "LENGTH", "FinishReason.MAX_TOKENS"):
                final_text += (
                    "\n[Warning: Model output was truncated because max tokens was reached.]"
                )
            return final_text

        # 5. Otherwise, execute each requested tool and append results to history
        for tc in response.tool_calls:
            # Phase 3: Human Approval & Guardrail Check
            # Check if this tool invocation poses risk (e.g. mutating files).
            if needs_approval(tool_name=tc.name, args=tc.args):
                is_approved = request_human_approval(tool_name=tc.name, args=tc.args)
                if not is_approved:
                    # Provide feedback to the LLM that the user declined permission
                    denied_msg = (
                        f"USER_DENIED: The user denied permission to execute tool '{tc.name}'."
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": denied_msg,
                        }
                    )
                    continue

            result = run_tool(name=tc.name, args=tc.args)

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tc.name,
                    "content": result,
                }
            )

    # Reached step limit without concluding
    return f"Agent stopped: step limit reached ({MAX_STEPS} steps)."
