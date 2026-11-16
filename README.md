# my-agent: Personal AI Agent from Scratch

A lightweight, provider-neutral personal AI agent built in pure Python without external agent frameworks (no LangChain, LangGraph, CrewAI). Designed for learning, transparency, and full control over every step of the agent reasoning loop.

Currently runs locally on Windows 11 with Google Gemini as the cloud LLM provider, architected to allow offline Ollama models to plug into the same neutral interface in later phases.

---

## Folder Structure

```text
my-agent/
  agent/
    __init__.py          # Package initialization
    config.py            # Environment configuration and safety limits
    llm.py               # Provider-neutral LLM interface with Gemini adapter
    loop.py              # Core observe-think-act reasoning cycle
    guardrails.py        # Placeholder for safety & approval checks (Phase 3)
    memory.py            # Placeholder for context persistence (Phase 5)
    tools/
      __init__.py        # Tool registry and safe execution wrapper
      get_time.py        # Local time retrieval tool and schema
      file_tools.py      # Local file operations (read, write, list) with sandbox
  workspace/
    .gitkeep             # Agent's sandboxed working folder
  logs/
    .gitkeep             # Agent log storage
  tests/
    __init__.py          # Test suite package
    test_loop.py         # Mocked unit tests for agent loop and recovery
    test_file_tools.py   # Unit and security tests for file tools & sandbox
  main.py                # Interactive terminal chat CLI
  requirements.txt       # Pinned project dependencies
  .env.example           # Example environment template
  .gitignore             # Git ignore rules for virtualenvs, keys, caches
  README.md              # Project documentation and setup guide
```

---

## Setup & Running (Windows 11 PowerShell)

### 1. Prerequisites
- Windows 11
- Python 3.11+ installed and available on PATH
- A Google Gemini API key from [Google AI Studio](https://aistudio.google.com/)

### 2. Navigate to Project
```powershell
cd "my-agent"
```

### 3. Create & Activate Virtual Environment
```powershell
# Create virtual environment
python -m venv .venv

# Enable script execution for this session (if not already enabled)
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process

# Activate virtual environment
.\.venv\Scripts\Activate.ps1
```

### 4. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 5. Configure Environment Variables
Copy the template to `.env` and fill in your Gemini API key:
```powershell
Copy-Item .env.example .env
```
Open `.env` in your editor and update:
```dotenv
GEMINI_API_KEY=your_actual_gemini_api_key_here
GEMINI_MODEL=gemini-2.5-flash
```
*(Note: Always verify current model names in Google AI Studio, such as `gemini-2.5-flash` or `gemini-2.0-flash`.)*

### 6. Run Tests
Verify the agent loop logic and file sandboxing with mocked responses:
```powershell
pytest -v
```

### 7. Start the Agent CLI
Once your `.env` contains a valid key:
```powershell
python main.py
```
Try asking:
```text
You: What time is it?
You: Create a file called notes.txt with a shopping list for apples and milk.
You: Read the contents of notes.txt.
You: What files are in the workspace?
```

---

## Workspace Containment & Guardrails Security Model

1. **Path Traversal Protection**:
   - All file tools (`read_file`, `write_file`, `list_dir`) strictly check `.is_relative_to(WORKSPACE_DIR)` on the canonical path.
   - Any attempt to escape the workspace via `../` or absolute system paths is rejected.

2. **Human-in-the-Loop Guardrails (Phase 3)**:
   - **SAFE** operations (`get_time`, `read_file`, `list_dir`) execute automatically.
   - **MUTATING** operations (`write_file`, overwriting files) pause the agent and prompt you for approval in the terminal:
     ```text
     ================================================================
      [GUARDRAIL ALERT] Human Approval Required (HIGH RISK)
     ================================================================
      Tool:   write_file
      Reason: Overwrites existing file 'app.py'.
      Target: workspace/app.py
      Preview:
        | def main(): ...
     ----------------------------------------------------------------
      Authorize this action? [y/N]:
     ```
   - If denied (`n`), a `USER_DENIED` message is sent back into the conversation turn so the LLM knows you declined and can suggest an alternative without crashing.

3. **Smart Rate-Limit Recovery**:
   - Automatically detects free-tier quota limits (HTTP 429) and pauses gracefully (10s backoff) to allow the quota window to reset without aborting your conversation.

4. **Sandboxed Shell Execution (Phase 4)**:
   - Tool `run_shell` executes terminal commands strictly inside `workspace/`.
   - Enforces a 30-second timeout to prevent runaway scripts or stuck input loops.
   - Automatically blocks destructive system commands (`format`, `shutdown`, etc.).
   - Always triggers Human-in-the-Loop approval before execution.

5. **Persistent SQLite Memory & Compaction (Phase 5)**:
   - Stores multi-turn conversations on disk in `memory.db` across CLI restarts.
   - Session management (`/new`, `/clear`, `/history`, `/sessions`).
   - Rolling context compactor summarizes older turns to preserve token limits while retaining full context.

---

## Project Roadmap / Phases

- [x] **Phase 0: Project Setup** — Folder layout, virtualenv, dependencies, git tracking, neutral templates.
- [x] **Phase 1: The Bare Agent Loop** — Provider-neutral interface, Gemini adapter, `get_time` tool, step logging, and loop limits.
- [x] **Phase 2: Local File Tools** — Reading, writing, and workspace containment security.
- [x] **Phase 3: Guardrails & Human Approval** — Risk assessment, human confirmation for file writes, rejection recovery.
- [x] **Phase 4: Shell Execution** — Sandboxed command runner with timeouts, safety blocklist, and human approval.
- [x] **Phase 5: Memory & Persistence** — SQLite database, multi-turn recall, session threads, context compaction.
- [ ] **Phase 6: Multi-Channel Messaging** — Telegram / Discord interface.
- [ ] **Phase 7: Offline Ollama Support** — Provider routing without altering the agent loop.
