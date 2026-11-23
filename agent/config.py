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
MEMORY_DB_PATH: Path = BASE_DIR / "memory.db"

# Ensure workspace and logs directories exist on disk
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# Load variables from .env located at project root
load_dotenv(dotenv_path=BASE_DIR / ".env")

# LLM model selection
# Note: Check current model names in Google AI Studio
# (e.g., 'gemini-3.5-flash', 'gemini-3.7-flash').
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")

# Groq configuration
GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# Ollama configuration (Local offline provider)
OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")

# LLM provider: 'groq', 'gemini', or 'ollama'
LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "groq" if GROQ_API_KEY else "gemini")

# Cloud storage & backup configuration (Google Drive / Cloud path)
raw_cloud_dir = os.getenv("CLOUD_SYNC_DIR", "G:/My Drive/MyAgent")
CLOUD_SYNC_DIR: Path | None = Path(raw_cloud_dir) if raw_cloud_dir else None

# Telegram Bot Configuration (Phase 6)
TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_ALLOWED_USERS: str = os.getenv("TELEGRAM_ALLOWED_USERS", "")

# Autonomous execution flag: if True, executes actions without interactive [y/N] prompts
AUTO_APPROVE: bool = os.getenv("AUTO_APPROVE", "false").lower() in ("true", "1", "yes")

# Voice Interaction Configuration (Speech-to-Text & Text-to-Speech)
VOICE_ENABLED: bool = os.getenv("VOICE_ENABLED", "true").lower() in ("true", "1", "yes")
VOICE_NAME: str = os.getenv("VOICE_NAME", "en-US-ChristopherNeural")
VOICE_SPEED: str = os.getenv("VOICE_SPEED", "+0%")

# Operational loop limits
MAX_STEPS: int = 15
MAX_OUTPUT_TOKENS: int = 4000
TOKEN_BUDGET: int = 50000

# API Key validation
if not GEMINI_API_KEY and not GROQ_API_KEY and LLM_PROVIDER != "ollama":
    raise ValueError(
        "No API key configured.\n"
        "Please create a .env file and set GEMINI_API_KEY or GROQ_API_KEY, "
        "or set LLM_PROVIDER=ollama for local offline use."
    )
