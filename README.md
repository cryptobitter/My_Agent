# 🤖 Autonomous AI Agent (Windows 11)

> An autonomous, multimodal personal AI agent built in pure Python from scratch—without external agent frameworks (no LangChain, LangGraph, or CrewAI). Operates natively on Windows 11 with voice input/output, Telegram mobile control, deep operating system integration, web scouting, and automated form filling.

[![Python](https://img.shields.io/badge/Python-3.14%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%2011-0078D6.svg?logo=windows&logoColor=white)](https://microsoft.com/windows)
[![LLM](https://img.shields.io/badge/LLM-Groq%20%7C%20GPT--OSS--120B-F05A28.svg)](https://groq.com/)
[![Voice](https://img.shields.io/badge/Voice-Groq%20Whisper%20%2B%20Edge%20TTS-00A4EF.svg)](https://github.com/rany2/edge-tts)
[![Telegram](https://img.shields.io/badge/Telegram-Bot%20Integration-2CA5E0.svg?logo=telegram&logoColor=white)](https://telegram.org/)
[![Tests](https://img.shields.io/badge/Tests-79%20Passed-brightgreen.svg)](https://pytest.org/)

---

## 🌟 Highlights & Philosophy

- **Zero Framework Bloat**: No opaque abstractions. Complete transparency over the prompt construction, token usage, tool routing, and reasoning loop.
- **Multimodal Interaction**: Talk to your agent through your PC microphone, receive spoken neural voice replies, type in the interactive REPL, or send voice messages from your phone via Telegram.
- **Native Windows 11 Control**: Dynamically scans installed software, launches desktop apps, navigates Chrome accounts bypassing the profile chooser, and inspects active foreground windows and background tasks.
- **Autonomous Career & Web Scouting**: Searches live job boards, reads full postings, auto-populates web application forms, and uploads your resume PDF using Playwright.
- **Built-in Safety & Human-in-the-Loop**: 3-tier security classification (Safe, Moderate, Dangerous) ensures high-impact operations require explicit user approval.
- **Cloud & Local Persistence**: SQLite-backed session memory with automatic context compaction, plus one-command backup of workspaces and databases to Google Drive.

---

## 🏛️ Architecture Overview

```mermaid
flowchart TD
    User([User: Terminal / Voice / Telegram]) --> Gateway{Input Gateway}
    
    subgraph Input Processing
        Gateway -->|Text REPL| Memory[SQLite Memory / Session Store]
        Gateway -->|Microphone Audio| GroqWhisper[Groq Whisper Large-v3-Turbo]
        Gateway -->|Telegram Message / Voice Note| TelegramBot[Telegram Bot Client]
        GroqWhisper --> Memory
        TelegramBot --> Memory
    end

    Memory --> PromptBuilder[System Context & Rules Engine]
    PromptBuilder --> LLM[Groq LLM Engine]

    subgraph Autonomous Reasoning Loop
        LLM --> ToolDecider{Tool Call Requested?}
        ToolDecider -->|No: Final Response| ResponseHandler
        ToolDecider -->|Yes| Guardrails[Risk Assessment & HITL Guardrails]
        Guardrails -->|Safe / Approved| ToolDispatcher[Tool Registry Execution]
        Guardrails -->|Denied| DenialFeedback[Inject Rejection to Context]
        DenialFeedback --> LLM
        ToolDispatcher --> ToolOutput[Tool Result]
        ToolOutput --> LLM
    end

    subgraph Output Modalities
        ResponseHandler --> TerminalDisplay[Console Output]
        ResponseHandler --> SpeechEngine[Microsoft Neural Edge-TTS]
        ResponseHandler --> TelegramReply[Telegram Bot Reply]
        SpeechEngine --> WinMM[Windows winmm.dll Audio Player]
    end
```

---

## 🛠️ Tool Suite & Capabilities

| Tool | Function | Description |
| :--- | :--- | :--- |
| **`launch_app`** | Universal App Launcher | Scans Start Menu and launches any Windows app (Antigravity, VS Code, Discord, Spotify). Supports targeted Chrome profiles (`--profile-directory`). |
| **`get_running_apps`** | Process & Window Inspector | Returns active foreground windows with document/tab titles and active background software while filtering OS daemons. |
| **`web_search`** | Live Web Search | Live DuckDuckGo search without API keys or rate limits. |
| **`fetch_page`** | Web Scraper & Reader | Fetches full article, documentation, or job posting content cleanly formatted. |
| **`browse_and_fill`** | Browser Automation | Playwright automation that loads career pages, fills applicant data from `profile.json`, and attaches `resume.pdf`. |
| **`write_file` / `read_file`** | File Management | Sandboxed file operations within `workspace/` and direct file generation on the Windows Desktop. |
| **`search_files`** | Code Search | Recursively searches codebases for text patterns, functions, or variables. |
| **`run_shell`** | PowerShell Runner | Executes system commands and scripts inside `workspace/` with strict timeout controls. |
| **`get_time`** | Clock & Date | Returns current local date, time, and timezone. |

---

## 🎙️ Dual-Voice Interaction System

1. **Audible Speech-to-Text (STT)**:
   - Hit **Enter** or type `v` in the REPL.
   - An audible **1200 Hz chime** alerts you that the microphone is actively recording.
   - Captured in 16 kHz mono WAV via `sounddevice` and `numpy`, transcribed in milliseconds using **Groq Whisper Large-v3-Turbo**.
   - An **800 Hz chime** confirms recording completion.
2. **Natural Text-to-Speech (TTS)**:
   - High-definition speech synthesized via Microsoft Neural Voices (`en-US-ChristopherNeural` via `edge-tts`).
   - Automatically sanitizes markdown code blocks, ASCII report banners, and repeated symbols so it never reads out formatting characters.
   - Plays audio asynchronously via the native Windows Multimedia C API (`winmm.dll`) with zero GUI popups or external dependencies.

---

## 🌐 Smart Multi-Profile Chrome Launcher

Chrome installations with multiple Google profiles display the *"Who's using Chrome?"* picker when started bare. This agent solves that:
- **Profile Awareness**: Scans Chrome's `Local State` to detect configured Google accounts and directories (`Default`, `Profile 1`, `Profile 4`, etc.).
- **Interactive Disambiguation**: When asked to *"Open Chrome"*, the agent asks which profile you want to open and lists your accounts.
- **Direct Launching**: State an email (e.g. `adityarajput.86046@gmail.com`) or an alias (*"personal"*, *"college"*, *"gdg"*), and the agent launches Chrome with `--profile-directory="Profile X"`, jumping straight into your browser window in 0 clicks.

---

## 📱 Telegram Remote Bot (`@aditya_ai_agent_bot`)

Control your computer securely from anywhere via your smartphone:
- **Voice Notes**: Send voice messages from Telegram; the agent transcribes them, executes on your PC, and replies.
- **File Retrieval**: Use `/get <filename>` to retrieve any file from your Desktop or workspace directly into your Telegram chat.
- **Cloud Backup**: Run `/sync` to trigger a remote Google Drive backup.
- **Whitelist Security**: Enforces strict user ID authorization (`TELEGRAM_ALLOWED_USERS`).

---

## 📁 Project Structure

```text
my-agent/
├── agent/
│   ├── config.py             # App configurations, voice settings, and paths
│   ├── context.py            # Dynamic prompt builder & environment inspector
│   ├── guardrails.py         # 3-tier risk assessment & human approval handler
│   ├── llm.py                # Provider-neutral Groq client with function calling
│   ├── loop.py               # Core observe-think-act reasoning engine
│   ├── memory.py             # SQLite persistence, thread management & compaction
│   ├── reporter.py           # Markdown task execution report generator
│   ├── voice.py              # SoundDevice recording, Groq Whisper STT & Edge-TTS
│   ├── cloud_sync.py         # Google Drive workspace & database backup engine
│   └── tools/                # Extensible tool registry
│       ├── app_launcher.py   # Windows app scanner & Chrome profile manager
│       ├── browser_tools.py  # Playwright browser automation & form filler
│       ├── file_tools.py     # Workspace sandboxed file read/write/search
│       ├── shell.py          # PowerShell command runner
│       ├── web_search.py     # Live DuckDuckGo search & page fetcher
│       └── get_time.py       # Time and timezone utility
├── workspace/                # Sandboxed operational directory for generated files
│   ├── profile.json          # Applicant details for form autofill
│   └── resume.pdf            # Primary resume document
├── tests/                    # 79 automated pytest unit tests
├── main.py                   # Interactive console REPL with instant mic input
├── bot.py                    # Standalone Telegram long-polling bot
├── agent.bat                 # Unified single-click Windows launcher
├── RULES.md                  # Primary persona rules and behavioral guidelines
└── requirements.txt          # Pinned dependencies
```

---

## 🚀 Getting Started

### 1. Prerequisites
- **Windows 11**
- **Python 3.11+** (Tested on Python 3.14)
- **Groq API Key**: Get one from [Groq Console](https://console.groq.com/)
- *(Optional)* **Telegram Bot Token**: Get from [@BotFather](https://t.me/botfather)

### 2. Installation
```powershell
# Clone the repository
git clone https://github.com/cryptobitter/my-agent.git
cd my-agent

# Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Install Playwright browser engines
playwright install chromium
```

### 3. Configure Environment Variables & Profile
Create a `.env` file in the root directory:
```dotenv
# LLM & Voice API
GROQ_API_KEY=gsk_your_groq_api_key_here
GROQ_MODEL=openai/gpt-oss-120b

# Voice Engine Settings
VOICE_ENABLED=true
VOICE_NAME=en-US-ChristopherNeural
VOICE_SPEED=+0%

# Telegram Bot (Optional)
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
TELEGRAM_ALLOWED_USERS=123456789  # Required numeric user ID

# Cloud Backup (Optional)
GOOGLE_DRIVE_PATH=G:\My Drive\Agent_Backup
```

Set up your local personal profile (gitignored):
```powershell
# Copy the example profile and edit with your details
Copy-Item workspace/profile.example.json workspace/profile.json
```

### 4. Running the Agent
Double-click `agent.bat` or run:
```powershell
python main.py
```

- **Type your task** and press Enter.
- **Or press Enter (or type `v`)** to speak your task immediately into your microphone.
- Use `/voice on` or `/voice off` to toggle spoken replies.
- Use `/report` to view the latest execution breakdown.
- Use `/sync` to back up files to Google Drive.

---

## 🧪 Testing

The system includes 79 comprehensive unit tests covering the reasoning loop, tool execution, safety guardrails, speech sanitation, and memory compaction:

```powershell
pytest -v
```

```text
============================= 79 passed in 25.62s =============================
```

---

## 👤 Author
**Aditya Rajput**  
- **GitHub**: [@cryptobitter](https://github.com/cryptobitter)  
- **LinkedIn**: [Aditya Rajput](https://www.linkedin.com/in/aditya-rajput-aa7702438)  
- **Portfolio**: [portfolio-dun-nine-80.vercel.app](https://portfolio-dun-nine-80.vercel.app/)  
- **University**: Pranveer Singh Institute of Technology (PSIT), Kanpur (B.Tech CSE, 2028)
