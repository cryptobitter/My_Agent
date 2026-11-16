"""Tool to fetch the current local date and time."""

from datetime import datetime

# Neutral schema definition for get_time tool.
# This schema adheres to standard JSON Schema format and is independent
# of any specific LLM provider (Gemini, Ollama, etc.).
GET_TIME_SCHEMA: dict = {
    "name": "get_time",
    "description": "Returns the current local date and time as a readable string. Use this whenever the user asks for the current time or date.",
    "parameters": {
        "type": "object",
        "properties": {},
    },
}


def get_time() -> str:
    """Return the current local date and time in YYYY-MM-DD HH:MM:SS format."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
