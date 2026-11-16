"""Configuration module for my-agent.

Loads environment variables from .env and exposes operational constants
and safety thresholds for the agent loop and LLM calls.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Define project directories
BASE_DIR: Path = Path(__file__).resolve().parent.parent
WORKSPACE_DIR: Path = BASE_DIR / "workspace"
LOGS_DIR: Path = BASE_DIR / "logs"

# Ensure workspace and logs directories exist on disk
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Load variables from .env located at project root
load_dotenv(dotenv_path=BASE_DIR / ".env")

# LLM model selection
# Student note: Always check current model names in Google AI Studio
# (e.g., 'gemini-2.5-flash', 'gemini-2.0-flash').
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# Operational loop limits
MAX_STEPS: int = 15
MAX_OUTPUT_TOKENS: int = 1000
TOKEN_BUDGET: int = 30000

# Gemini API Key validation
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
if not GEMINI_API_KEY or GEMINI_API_KEY == "your_key_here":
    raise ValueError(
        "GEMINI_API_KEY is missing or unconfigured.\n"
        "Please create a .env file from .env.example:\n"
        "  copy .env.example .env\n"
        "Then open .env and set your valid GEMINI_API_KEY from Google AI Studio."
    )
