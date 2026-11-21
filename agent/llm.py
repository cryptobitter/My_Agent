"""Provider-neutral LLM interface for my-agent.

This module isolates all provider-specific code (Gemini, Groq, and later Ollama).
The rest of the codebase (loop.py, tools, main.py) only interacts with
the provider-neutral message dicts, ToolCall, and LLMResponse dataclasses.
"""

from dataclasses import dataclass, field
import json
import logging
import re
import time
from typing import Any
import uuid

from google import genai
from google.genai import errors, types

from agent.config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_MODEL,
    LLM_PROVIDER,
    MAX_OUTPUT_TOKENS,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
)


# ============================================================================
# NEUTRAL DATA FORMATS
# Used across the entire agent codebase.
# ============================================================================

@dataclass
class ToolCall:
    """Represents a tool invocation requested by the model."""
    id: str
    name: str
    args: dict[str, Any]
    thought_signature: Any = None


@dataclass
class LLMResponse:
    """Normalized response returned by any LLM provider."""
    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    finish_reason: str = "UNKNOWN"


# Module-level Gemini client cache
_gemini_client: genai.Client | None = None


def _get_gemini_client() -> genai.Client:
    """Return a singleton instance of the Gemini API client."""
    global _gemini_client
    if _gemini_client is None:
        _gemini_client = genai.Client(api_key=GEMINI_API_KEY)
    return _gemini_client


# ============================================================================
# GEMINI ADAPTER
# ============================================================================

def _convert_neutral_messages_to_gemini(messages: list[dict[str, Any]]) -> list[types.Content]:
    """Convert neutral message dictionaries to Gemini's types.Content objects."""
    contents: list[types.Content] = []

    for msg in messages:
        role = msg["role"]

        if role == "user":
            content_part = types.Part.from_text(text=msg["content"])
            contents.append(types.Content(role="user", parts=[content_part]))

        elif role == "assistant":
            parts: list[types.Part] = []
            if msg.get("content"):
                parts.append(types.Part.from_text(text=msg["content"]))

            for tc in msg.get("tool_calls", []):
                name = tc.name if isinstance(tc, ToolCall) else tc["name"]
                args = tc.args if isinstance(tc, ToolCall) else (tc.get("args") or {})
                call_id = tc.id if isinstance(tc, ToolCall) else tc.get("id")
                thought_sig = (
                    getattr(tc, "thought_signature", None)
                    if isinstance(tc, ToolCall)
                    else tc.get("thought_signature")
                )
                parts.append(
                    types.Part(
                        function_call=types.FunctionCall(name=name, args=args, id=call_id),
                        thought_signature=thought_sig,
                    )
                )

            contents.append(types.Content(role="model", parts=parts))

        elif role == "tool":
            tool_part = types.Part.from_function_response(
                name=msg["name"],
                response={"content": msg["content"]},
            )

            if contents and contents[-1].role == "user" and all(
                p.function_response is not None for p in contents[-1].parts
            ):
                contents[-1].parts.append(tool_part)
            else:
                contents.append(types.Content(role="user", parts=[tool_part]))

        else:
            raise ValueError(f"Unsupported neutral message role: {role}")

    return contents


def _convert_neutral_tools_to_gemini(tools: list[dict[str, Any]]) -> list[types.Tool] | None:
    """Convert neutral JSON-schema tool declarations to Gemini types.Tool."""
    if not tools:
        return None

    declarations = []
    for tool_schema in tools:
        declarations.append(
            types.FunctionDeclaration(
                name=tool_schema["name"],
                description=tool_schema.get("description", ""),
                parameters=tool_schema.get("parameters", {"type": "object", "properties": {}}),
            )
        )
    return [types.Tool(function_declarations=declarations)]


def _call_gemini(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    system_prompt: str,
) -> LLMResponse:
    """Call Google Gemini API."""
    gemini_contents = _convert_neutral_messages_to_gemini(messages)
    gemini_tools = _convert_neutral_tools_to_gemini(tools)

    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        tools=gemini_tools,
        automatic_function_calling=(
            types.AutomaticFunctionCallingConfig(disable=True)
            if gemini_tools
            else None
        ),
    )

    client = _get_gemini_client()
    max_retries = 3
    backoff_seconds = 2.0
    last_error: Exception | None = None

    for attempt in range(1, max_retries + 1):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=gemini_contents,
                config=config,
            )
            break
        except errors.APIError as exc:
            last_error = exc
            is_rate_limit = getattr(exc, "code", None) == 429 or "RESOURCE_EXHAUSTED" in str(exc)
            is_server_error = isinstance(exc, errors.ServerError) or (
                getattr(exc, "code", 0) is not None and exc.code >= 500
            )

            if is_rate_limit and attempt < max_retries:
                rate_limit_wait = 10.0 * attempt
                print(
                    f"\n[Rate Limit Notice] Gemini free-tier quota reached (attempt {attempt}/{max_retries}). "
                    f"Pausing {int(rate_limit_wait)}s to allow quota window to reset..."
                )
                time.sleep(rate_limit_wait)
                continue

            if is_server_error and attempt < max_retries:
                time.sleep(backoff_seconds * attempt)
                continue

            raise RuntimeError(
                f"Gemini API returned an error (attempt {attempt}/{max_retries}): {exc}"
            ) from exc

        except (ConnectionError, TimeoutError, OSError, Exception) as exc:
            last_error = exc
            if attempt < max_retries:
                time.sleep(backoff_seconds * attempt)
                continue

            raise RuntimeError(
                f"Network failure while contacting Gemini API (attempt {attempt}/{max_retries}): {exc}"
            ) from exc
    else:
        raise RuntimeError(
            f"Failed to communicate with Gemini API after {max_retries} attempts: {last_error}"
        )

    text: str | None = None
    tool_calls: list[ToolCall] = []
    finish_reason: str = "UNKNOWN"

    if response.candidates:
        candidate = response.candidates[0]
        if candidate.finish_reason:
            finish_reason = str(candidate.finish_reason)

        if candidate.content and candidate.content.parts:
            text_chunks: list[str] = []
            for part in candidate.content.parts:
                if part.text:
                    text_chunks.append(part.text)
                if part.function_call:
                    call_id = getattr(part.function_call, "id", None) or f"call_{uuid.uuid4().hex[:8]}"
                    tool_calls.append(
                        ToolCall(
                            id=call_id,
                            name=part.function_call.name,
                            args=dict(part.function_call.args or {}),
                            thought_signature=getattr(part, "thought_signature", None),
                        )
                    )
            if text_chunks:
                text = "".join(text_chunks)

    input_tokens = 0
    output_tokens = 0
    if response.usage_metadata:
        input_tokens = response.usage_metadata.prompt_token_count or 0
        output_tokens = response.usage_metadata.candidates_token_count or 0

    return LLMResponse(
        text=text,
        tool_calls=tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        finish_reason=finish_reason,
    )


# ============================================================================
# OPENAI-COMPATIBLE HELPERS (Groq & Ollama)
# ============================================================================

def _format_openai_compatible_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Format neutral tool declarations into standard OpenAI/Groq/Ollama tool specs."""
    if not tools:
        return None
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("parameters", {"type": "object", "properties": {}}),
            },
        }
        for t in tools
    ]


def _format_openai_compatible_messages(
    messages: list[dict[str, Any]], system_prompt: str
) -> list[dict[str, Any]]:
    """Format neutral messages into standard OpenAI/Groq/Ollama message dicts."""
    formatted: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt}
    ]

    for msg in messages:
        role = msg["role"]
        if role == "user":
            formatted.append({"role": "user", "content": msg["content"]})
        elif role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": msg.get("content")}
            if msg.get("tool_calls"):
                entry["tool_calls"] = [
                    {
                        "id": tc.id if isinstance(tc, ToolCall) else tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc.name if isinstance(tc, ToolCall) else tc["name"],
                            "arguments": json.dumps(
                                tc.args if isinstance(tc, ToolCall) else tc.get("args", {})
                            ),
                        },
                    }
                    for tc in msg["tool_calls"]
                ]
            formatted.append(entry)
        elif role == "tool":
            formatted.append({
                "role": "tool",
                "tool_call_id": msg["tool_call_id"],
                "content": str(msg["content"]),
            })

    return formatted


# ============================================================================
# GROQ ADAPTER (Ultra-fast, generous free tier)
# ============================================================================

def _call_groq(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    system_prompt: str,
) -> LLMResponse:
    """Call Groq API using standard OpenAI-compatible format."""
    from groq import Groq

    client = Groq(api_key=GROQ_API_KEY)
    groq_tools = _format_openai_compatible_tools(tools)
    groq_messages = _format_openai_compatible_messages(messages, system_prompt)

    kwargs: dict[str, Any] = {
        "model": GROQ_MODEL,
        "messages": groq_messages,
        "max_tokens": MAX_OUTPUT_TOKENS,
    }
    if groq_tools:
        kwargs["tools"] = groq_tools

    try:
        response = client.chat.completions.create(**kwargs)
    except Exception as exc:
        err_msg = str(exc).lower()

        # Handle tool validation failure (attempted to call unknown tool or hallucinated tool)
        if any(w in err_msg for w in ("tool_use_failed", "tool call validation failed")):
            logging.warning("Groq tool validation failed (%s). Extracting failed tool call...", exc)
            recovered_call = None
            try:
                # Extract failed generation from error representation: failed_generation: '{"name": "...", "arguments": ...}'
                match = re.search(r'failed_generation[\'"]?:\s*[\'"]?(\{.*?\})[\'"]?\s*\}', str(exc))
                if match:
                    parsed = json.loads(match.group(1))
                    fn_name = parsed.get("name")
                    fn_args = parsed.get("arguments", {})
                    if fn_name:
                        recovered_call = ToolCall(id="call_rec_" + uuid.uuid4().hex[:6], name=fn_name, args=fn_args)
            except Exception:
                recovered_call = None

            if recovered_call:
                # Return recovered tool call directly so run_tool can execute or provide safe error feedback
                return LLMResponse(
                    text=None,
                    tool_calls=[recovered_call],
                    input_tokens=0,
                    output_tokens=0,
                    finish_reason="tool_calls",
                )

        # Handle Groq model not found (404) or TPM / Rate limit / Request Too Large (413, 429)
        if any(w in err_msg for w in ("404", "model_not_found", "does not exist", "413", "rate_limit", "too large", "tpm", "tokens per minute")):
            available_fallbacks = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
            # Find an alternative model from the available fallbacks
            fallback_model = next((m for m in available_fallbacks if m != kwargs.get("model")), "qwen/qwen3.8-27b")
            logging.warning("Groq call failed (%s). Retrying with fallback model %s...", exc, fallback_model)
            kwargs["model"] = fallback_model

            # Compact tool outputs in message payload to reduce token count
            compacted_messages = []
            for m in groq_messages:
                content_str = str(m.get("content") or "")
                if m.get("role") == "tool" and len(content_str) > 1200:
                    compacted_messages.append({**m, "content": content_str[:1200] + "... [truncated to fit token limit]"})
                else:
                    compacted_messages.append(m)
            kwargs["messages"] = compacted_messages

            try:
                response = client.chat.completions.create(**kwargs)
            except Exception as second_exc:
                logging.error("Fallback Groq model %s also failed: %s", fallback_model, second_exc)
                raise exc
        else:
            raise

    choice = response.choices[0]
    choice_msg = choice.message

    tool_calls: list[ToolCall] = []
    if choice_msg.tool_calls:
        for tc in choice_msg.tool_calls:
            call_id = tc.id
            fn_name = tc.function.name
            try:
                fn_args = json.loads(tc.function.arguments) if tc.function.arguments else {}
            except Exception:
                fn_args = {}
            tool_calls.append(ToolCall(id=call_id, name=fn_name, args=fn_args))

    input_tokens = response.usage.prompt_tokens if response.usage else 0
    output_tokens = response.usage.completion_tokens if response.usage else 0

    return LLMResponse(
        text=choice_msg.content,
        tool_calls=tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        finish_reason=str(choice.finish_reason),
    )


# ============================================================================
# OLLAMA ADAPTER (100% Local, Offline, No Keys Needed)
# ============================================================================

def _call_ollama(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    system_prompt: str,
) -> LLMResponse:
    """Call local Ollama server using standard library urllib."""
    import urllib.error
    import urllib.request

    endpoint = f"{OLLAMA_BASE_URL.rstrip('/')}/v1/chat/completions"
    payload: dict[str, Any] = {
        "model": OLLAMA_MODEL,
        "messages": _format_openai_compatible_messages(messages, system_prompt),
        "stream": False,
    }
    formatted_tools = _format_openai_compatible_tools(tools)
    if formatted_tools:
        payload["tools"] = formatted_tools

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        # Bypass any environment HTTP proxies for direct local loopback connection
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=120) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Could not connect to local Ollama server at {OLLAMA_BASE_URL}.\n"
            f"Please ensure Ollama is installed and running ('ollama serve' or Ollama tray app).\n"
            f"Error details: {exc}"
        ) from exc

    choice = body["choices"][0]
    choice_msg = choice.get("message", {})

    tool_calls: list[ToolCall] = []
    if choice_msg.get("tool_calls"):
        for tc in choice_msg["tool_calls"]:
            call_id = tc.get("id") or f"call_{uuid.uuid4().hex[:8]}"
            fn = tc.get("function", {})
            fn_name = fn.get("name", "")
            raw_args = fn.get("arguments", {})
            if isinstance(raw_args, str):
                try:
                    fn_args = json.loads(raw_args) if raw_args else {}
                except Exception:
                    fn_args = {}
            elif isinstance(raw_args, dict):
                fn_args = raw_args
            else:
                fn_args = {}
            tool_calls.append(ToolCall(id=call_id, name=fn_name, args=fn_args))

    # Smart fallback for local open models that output JSON tool calls in content
    if not tool_calls and choice_msg.get("content"):
        content_str = choice_msg["content"].strip()
        if content_str.startswith("{") and content_str.endswith("}"):
            try:
                parsed_json = json.loads(content_str)
                if isinstance(parsed_json, dict) and "name" in parsed_json:
                    fn_name = parsed_json["name"]
                    fn_args = parsed_json.get("arguments", {})
                    if isinstance(fn_args, str):
                        try:
                            fn_args = json.loads(fn_args)
                        except Exception:
                            fn_args = {}
                    call_id = f"call_{uuid.uuid4().hex[:8]}"
                    tool_calls.append(ToolCall(id=call_id, name=fn_name, args=fn_args))
                    choice_msg["content"] = None
            except Exception:
                pass

    usage = body.get("usage", {})
    input_tokens = usage.get("prompt_tokens", 0)
    output_tokens = usage.get("completion_tokens", 0)

    return LLMResponse(
        text=choice_msg.get("content"),
        tool_calls=tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        finish_reason=str(choice.get("finish_reason", "UNKNOWN")),
    )


# ============================================================================
# MAIN DISPATCHER
# ============================================================================

def call_llm(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    system_prompt: str,
) -> LLMResponse:
    """Call the active LLM provider (Ollama, Groq, or Gemini).

    If the primary provider is Gemini and hits quota exhaustion, it will
    automatically fall back to Groq if GROQ_API_KEY is configured.
    """
    if LLM_PROVIDER == "ollama":
        return _call_ollama(messages, tools, system_prompt)

    if LLM_PROVIDER == "groq" and GROQ_API_KEY:
        try:
            return _call_groq(messages, tools, system_prompt)
        except Exception as exc:
            if GEMINI_API_KEY and GEMINI_API_KEY != "AIzaSyA88_TEST_KEY_OR_BACKUP":
                print(f"\n[Provider Notice] Groq unavailable ({exc}). Failing over to Gemini ({GEMINI_MODEL})...\n")
                return _call_gemini(messages, tools, system_prompt)
            raise

    try:
        return _call_gemini(messages, tools, system_prompt)
    except Exception as exc:
        # Automatic fallback: if Gemini fails and Groq is ready, switch over seamlessly
        if GROQ_API_KEY:
            print(f"\n[Provider Notice] Gemini unavailable ({exc}). Failing over to Groq ({GROQ_MODEL})...\n")
            return _call_groq(messages, tools, system_prompt)
        raise
