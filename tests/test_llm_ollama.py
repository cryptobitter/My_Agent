"""Unit tests for the local Ollama LLM adapter."""

import json
from unittest.mock import MagicMock, patch
import pytest

from agent.llm import _call_ollama, ToolCall


def test_ollama_text_response():
    """Verify Ollama adapter parses a standard assistant text response."""
    mock_response_data = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": "Hello from local Ollama!",
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 12,
            "completion_tokens": 5,
        },
    }

    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(mock_response_data).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    mock_opener = MagicMock()
    mock_opener.open.return_value = mock_resp

    with patch("urllib.request.build_opener", return_value=mock_opener):
        res = _call_ollama(
            messages=[{"role": "user", "content": "Hi"}],
            tools=[],
            system_prompt="You are a helpful assistant.",
        )

    assert res.text == "Hello from local Ollama!"
    assert res.tool_calls == []
    assert res.input_tokens == 12
    assert res.output_tokens == 5
    assert res.finish_reason == "stop"


def test_ollama_tool_call_response():
    """Verify Ollama adapter correctly parses tool calls."""
    mock_response_data = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_12345",
                            "type": "function",
                            "function": {
                                "name": "get_current_time",
                                "arguments": "{}",
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10},
    }

    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(mock_response_data).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    mock_opener = MagicMock()
    mock_opener.open.return_value = mock_resp

    with patch("urllib.request.build_opener", return_value=mock_opener):
        res = _call_ollama(
            messages=[{"role": "user", "content": "What time is it?"}],
            tools=[{"name": "get_current_time", "description": "Get time"}],
            system_prompt="You are a helpful assistant.",
        )

    assert len(res.tool_calls) == 1
    assert res.tool_calls[0].name == "get_current_time"
    assert res.tool_calls[0].id == "call_12345"
    assert res.finish_reason == "tool_calls"


def test_ollama_connection_error_raises_runtime_error():
    """Verify friendly error message when Ollama is not running."""
    import urllib.error

    mock_opener = MagicMock()
    mock_opener.open.side_effect = urllib.error.URLError("Connection refused")

    with patch("urllib.request.build_opener", return_value=mock_opener):
        with pytest.raises(RuntimeError) as exc_info:
            _call_ollama(
                messages=[{"role": "user", "content": "Hi"}],
                tools=[],
                system_prompt="",
            )

    assert "Could not connect to local Ollama server" in str(exc_info.value)
