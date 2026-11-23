"""Telegram Bot Interface for my-agent (Phase 6: Multi-Channel Messaging).

Enables interacting with your personal AI agent from your phone or desktop via Telegram:
- Dedicated memory sessions per Telegram chat
- Full tool execution (file editing, calculations, shell commands)
- File browsing and direct document download from workspace/
- Manual and automatic cloud backups
- Security allowlist to ensure only you can control the agent
"""

import asyncio
from difflib import SequenceMatcher
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any
import uuid

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

from agent.cloud_sync import sync_all
from agent.config import (
    TELEGRAM_ALLOWED_USERS,
    TELEGRAM_BOT_TOKEN,
    WORKSPACE_DIR,
)
from agent.guardrails import set_approval_handler
from agent.loop import run_agent
from agent.memory import clear_session, get_history

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Active session tracking per chat_id: chat_id -> session_id
_chat_sessions: dict[int, str] = {}

# Active voice reply mode per chat_id: chat_id -> bool
_chat_voice_mode: dict[int, bool] = {}


def _get_allowed_user_list() -> list[str]:
    """Parse comma-separated list of allowed user IDs / usernames."""
    if not TELEGRAM_ALLOWED_USERS:
        return []
    return [u.strip().lstrip("@").lower() for u in TELEGRAM_ALLOWED_USERS.split(",") if u.strip()]


def _is_user_authorized(update: Update) -> bool:
    """Verify if the sender is on the allowed list.

    If TELEGRAM_ALLOWED_USERS is empty, all users are permitted.
    """
    allowed = _get_allowed_user_list()
    if not allowed:
        return True

    user = update.effective_user
    if not user:
        return False

    user_id_str = str(user.id)
    username = (user.username or "").lower()

    return user_id_str in allowed or username in allowed


def _get_chat_session(chat_id: int) -> str:
    """Return active session_id for a Telegram chat, initializing if needed."""
    if chat_id not in _chat_sessions:
        _chat_sessions[chat_id] = f"tg_{chat_id}"
    return _chat_sessions[chat_id]


async def _split_and_send(update: Update, text: str) -> None:
    """Send text message, chunking if it exceeds Telegram's 4096 character limit."""
    chunk_size = 4000
    if len(text) <= chunk_size:
        await update.message.reply_text(text)
        return

    for i in range(0, len(text), chunk_size):
        await update.message.reply_text(text[i : i + chunk_size])


# ============================================================================
# COMMAND HANDLERS
# ============================================================================

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command: displays welcome message and command overview."""
    if not _is_user_authorized(update):
        await update.message.reply_text("⛔ Access Denied. Your Telegram account is not authorized.")
        return

    welcome_text = (
        "🤖 *Welcome to my-agent on Telegram!*\n\n"
        "I am your personal autonomous AI agent running on your machine.\n\n"
        "⚡ *Commands:*\n"
        "• `/voice [on|off]` — Toggle voice audio replies\n"
        "• `/new` — Start a fresh conversation session\n"
        "• `/clear` — Clear memory for current chat\n"
        "• `/history` — View recent conversation turns\n"
        "• `/files` — List files in workspace\n"
        "• `/get <filename>` — Download a file from workspace\n"
        "• `/report` — View latest task execution summary\n"
        "• `/stop` — Emergency stop to abort running tasks\n"
        "• `/sync` — Backup workspace and database to Google Drive\n"
        "• `/help` — Show this message\n\n"
        "🎙️ *Voice Enabled:* Send me a voice note anytime to talk to me!\n"
        "💬 *Or just type any message or task to begin!*"
    )
    await update.message.reply_text(welcome_text, parse_mode="Markdown")


async def cmd_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /new: switch to a new session."""
    if not _is_user_authorized(update):
        return

    chat_id = update.effective_chat.id
    new_sess = f"tg_{chat_id}_{uuid.uuid4().hex[:6]}"
    _chat_sessions[chat_id] = new_sess
    await update.message.reply_text(f"✨ Started fresh session: `{new_sess}`", parse_mode="Markdown")


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /clear: wipe memory for current session."""
    if not _is_user_authorized(update):
        return

    chat_id = update.effective_chat.id
    sess = _get_chat_session(chat_id)
    clear_session(sess)
    await update.message.reply_text(f"🧹 Memory cleared for session: `{sess}`", parse_mode="Markdown")


async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /history: show recent turns."""
    if not _is_user_authorized(update):
        return

    chat_id = update.effective_chat.id
    sess = _get_chat_session(chat_id)
    history = get_history(sess, limit=6)

    if not history:
        await update.message.reply_text(f"No history recorded yet for session `{sess}`.", parse_mode="Markdown")
        return

    lines = [f"📜 *Recent History for* `{sess}`:\n"]
    for h in history:
        role = h["role"].capitalize()
        content = h.get("content") or f"Tools: {[t['name'] for t in h.get('tool_calls', [])]}"
        snippet = content[:150] + ("..." if len(content) > 150 else "")
        lines.append(f"*{role}*: {snippet}\n")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_files(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /files: list files currently in workspace."""
    if not _is_user_authorized(update):
        return

    items = [
        f for f in WORKSPACE_DIR.iterdir()
        if f.is_file() and f.name != ".gitkeep"
    ]

    if not items:
        await update.message.reply_text("📂 Workspace is currently empty.")
        return

    lines = ["📂 *Files in Workspace:*\n"]
    for item in sorted(items, key=lambda p: p.name.lower()):
        size_kb = max(1, item.stat().st_size // 1024)
        lines.append(f"• `{item.name}` ({size_kb} KB) — `/get {item.name}`")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


IGNORE_SYSTEM_FILES = {
    "desktop.ini",
    "thumbs.db",
    ".ds_store",
    ".gitkeep",
    "ntuser.dat",
    "bootmgr",
    "pagefile.sys",
    "swapfile.sys",
    "hiberfil.sys",
}

IGNORE_SYSTEM_EXTENSIONS = {
    ".ini",
    ".sys",
    ".dll",
    ".tmp",
    ".lnk",
    ".bat",
    ".cmd",
    ".vbs",
    ".ps1",
}

FILLER_WORDS = {
    "it",
    "s",
    "is",
    "on",
    "the",
    "desktop",
    "in",
    "downloads",
    "from",
    "my",
    "system",
    "please",
    "pls",
    "file",
    "get",
    "send",
    "document",
    "folder",
}


def _normalize_tokens(text: str) -> list[str]:
    """Tokenize and clean string, removing symbols and conversational filler words."""
    # Replace en-dash, em-dash, hyphens, and punctuation with spaces
    text = (
        text.lower()
        .replace("\u2013", " ")
        .replace("\u2014", " ")
        .replace("-", " ")
        .replace("_", " ")
    )
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text)
    return [w for w in cleaned.split() if w and w not in FILLER_WORDS]


def _is_ignorable_file(f: Path, user_has_ext: bool = False) -> bool:
    """Check if file should be hidden from document searches."""
    name_lower = f.name.lower()
    if name_lower in IGNORE_SYSTEM_FILES or name_lower.startswith("."):
        return True
    if not user_has_ext and f.suffix.lower() in IGNORE_SYSTEM_EXTENSIONS:
        return True
    return False


def _find_system_file(query: str) -> Path | None:
    """Locate a requested file by query across workspace and common user folders.

    Supports:
    - Multi-word filenames and conversational filler phrases ("It's on the desktop")
    - Unicode dashes (en-dash, em-dash) and punctuation
    - Minor typos and spelling mistakes via fuzzy similarity
    - Missing file extensions
    - Automatically ignores hidden Windows system files (desktop.ini, thumbs.db, shortcuts)
    """
    clean_query = query.strip()
    if not clean_query:
        return None

    user_has_ext = bool(re.search(r"\.[a-zA-Z0-9]{1,5}$", clean_query))

    search_dirs = [
        Path.home() / "OneDrive" / "Desktop",
        Path.home() / "Desktop",
        WORKSPACE_DIR.resolve(),
        Path.home() / "Downloads",
        Path.home() / "OneDrive" / "Documents",
        Path.home() / "Documents",
    ]

    # 1. Exact match check (if user passed an exact filename like "resume.pdf")
    raw_lower = clean_query.lower()
    for d in search_dirs:
        if not d.exists():
            continue
        try:
            for f in d.iterdir():
                if f.is_file() and not _is_ignorable_file(f, user_has_ext):
                    if f.name.lower() == raw_lower or f.stem.lower() == raw_lower:
                        return f
        except Exception:
            continue

    # 2. Token-based fuzzy matching
    q_words = _normalize_tokens(clean_query)
    if not q_words:
        return None

    best_file: Path | None = None
    best_score: float = 0.0

    for d in search_dirs:
        if not d.exists():
            continue
        try:
            for f in d.iterdir():
                if not f.is_file() or _is_ignorable_file(f, user_has_ext):
                    continue

                f_words = _normalize_tokens(f.stem)
                if not f_words:
                    continue

                # Count query words matching file words (exact or close fuzzy match >= 0.75)
                matched = 0
                for qw in q_words:
                    if any(qw == fw or SequenceMatcher(None, qw, fw).ratio() >= 0.75 for fw in f_words):
                        matched += 1

                if matched == 0:
                    continue

                score = matched / len(q_words)
                # Prioritize non-empty documents and common document formats
                if f.suffix.lower() in (".pdf", ".docx", ".txt", ".py", ".md", ".json", ".xlsx", ".html"):
                    score += 0.05

                if score > best_score and score >= 0.35:
                    best_score = score
                    best_file = f
        except Exception:
            continue

    return best_file


async def cmd_get(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /get <filename>: send file as Telegram document."""
    if not _is_user_authorized(update):
        return

    if not context.args:
        await update.message.reply_text(
            "⚠️ Usage: `/get <filename>` (e.g. `/get resume.pdf` or `/get Sparks of Weight-space`)",
            parse_mode="Markdown",
        )
        return

    # Join all arguments to support files with spaces
    query = " ".join(context.args).strip()
    target_file = _find_system_file(query)

    if not target_file or not target_file.is_file():
        available: list[str] = []
        search_dirs = [
            Path.home() / "OneDrive" / "Desktop",
            WORKSPACE_DIR.resolve(),
            Path.home() / "Downloads",
        ]
        for d in search_dirs:
            if not d.exists():
                continue
            try:
                for f in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                    if f.is_file() and not _is_ignorable_file(f):
                        if f.suffix.lower() in (".pdf", ".docx", ".txt", ".html", ".py", ".md", ".json", ".csv"):
                            available.append(f"`{f.name}`")
                            if len(available) >= 5:
                                break
            except Exception:
                pass
            if len(available) >= 5:
                break

        msg = f"❌ Could not find any file matching `{query}` on Desktop, Workspace, or Downloads."
        if available:
            msg += "\n\n📂 *Available files you can download:*\n" + "\n".join(f"• `/get {fn}`" for fn in available)
        msg += "\n\n💡 Tip: Use `/files` to see all workspace files."
        await update.message.reply_text(msg, parse_mode="Markdown")
        return

    # Check file size for Telegram 50 MB limit
    size_mb = target_file.stat().st_size / (1024 * 1024)
    if size_mb > 50:
        await update.message.reply_text(
            f"⚠️ File `{target_file.name}` is {round(size_mb, 1)} MB, exceeding Telegram's 50 MB limit.",
            parse_mode="Markdown",
        )
        return

    await update.message.reply_text(f"📤 Uploading `{target_file.name}` ({round(size_mb, 2)} MB)...", parse_mode="Markdown")
    try:
        await update.message.reply_document(
            document=target_file,
            caption=f"📄 {target_file.name}",
            read_timeout=120.0,
            write_timeout=120.0,
        )
    except Exception as exc:
        # If Telegram servers deliver the file but delay the final HTTP response acknowledgment
        if "timed out" in str(exc).lower():
            logger.info("File upload dispatched successfully (HTTP confirmation delayed).")
        else:
            logger.exception("Error sending file via Telegram")
            await update.message.reply_text(f"⚠️ Failed to send file: {exc}")


async def cmd_sync(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /sync: mirror files and database snapshot to Google Drive."""
    if not _is_user_authorized(update):
        return

    status_msg = await update.message.reply_text("🔄 Syncing workspace and database to Google Drive...")
    res = sync_all()

    if res["status"] == "unavailable":
        await status_msg.edit_text("⚠️ Cloud sync directory is not accessible. Check your Google Drive.")
        return

    synced_str = ", ".join(f"`{f}`" for f in res["synced_files"]) if res["synced_files"] else "None"
    reply = (
        "✅ *Cloud Sync Successful!*\n\n"
        f"• *Files Synced:* {len(res['synced_files'])} ({synced_str})\n"
        f"• *Database Backup:* `{res['db_backup']}`\n"
        "📁 Available in your Google Drive under `/MyAgent`."
    )
    await status_msg.edit_text(reply, parse_mode="Markdown")


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /report: send the latest task execution report."""
    if not _is_user_authorized(update):
        return

    report_file = WORKSPACE_DIR / "reports" / "latest_report.md"
    if not report_file.exists():
        await update.message.reply_text("ℹ️ No task execution report found yet.")
        return

    content = report_file.read_text(encoding="utf-8")
    await _split_and_send(update, f"📋 *Latest Task Execution Report:*\n\n{content}")


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /stop or /cancel: immediately trigger emergency stop for active tasks."""
    if not _is_user_authorized(update):
        return

    from agent.emergency import request_abort
    request_abort("Telegram /stop command received from owner")
    await update.message.reply_text("🛑 *EMERGENCY STOP TRIGGERED!*\n\nHalting running task on PC immediately.", parse_mode="Markdown")


# ============================================================================
# MESSAGE HANDLER (AGENT LOOP)
# ============================================================================

def _telegram_approval_handler(tool_name: str, args: dict[str, Any], risk_level: str, reason: str) -> bool:
    """Authorization policy for Telegram requests.

    Since messages from Telegram have already passed _is_user_authorized,
    actions are authorized on behalf of the owner, while logging to console.
    """
    logger.info("Telegram User Authorized Action: %s (%s) - %s", tool_name, risk_level, reason)
    return True


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route user text message to agent loop and return response."""
    if not _is_user_authorized(update):
        await update.message.reply_text("⛔ Access Denied.")
        return

    user_text = update.message.text
    if not user_text:
        return

    clean_text = user_text.strip().lower()
    if clean_text in ("stop", "cancel", "abort", "halt"):
        from agent.emergency import request_abort
        request_abort("Telegram stop keyword sent by owner")
        await update.message.reply_text("🛑 *EMERGENCY STOP TRIGGERED!*\n\nHalting running task on PC immediately.", parse_mode="Markdown")
        return

    chat_id = update.effective_chat.id
    session_id = _get_chat_session(chat_id)

    # Show typing indicator
    await update.message.chat.send_action(ChatAction.TYPING)

    # Register Telegram approval handler for guardrail safety
    set_approval_handler(_telegram_approval_handler)

    try:
        # Run blocking agent loop in async thread pool to keep bot responsive
        loop = asyncio.get_running_loop()
        agent_reply = await loop.run_in_executor(
            None,
            lambda: run_agent(goal=user_text, session_id=session_id),
        )
        await _split_and_send(update, agent_reply)

        # If voice replies are toggled on, synthesize speech and send voice note
        if _chat_voice_mode.get(chat_id, False):
            try:
                from agent.voice import synthesize_speech
                await update.message.chat.send_action(ChatAction.RECORD_VOICE)
                voice_path = await loop.run_in_executor(None, lambda: synthesize_speech(agent_reply))
                if voice_path and voice_path.exists():
                    try:
                        with open(voice_path, "rb") as vf:
                            await update.message.reply_voice(voice=vf, caption="🗣️ *Audio Response*", parse_mode="Markdown")
                    finally:
                        voice_path.unlink(missing_ok=True)
            except Exception as v_err:
                logger.warning("Could not generate voice reply: %s", v_err)

    except Exception as exc:
        logger.exception("Error executing agent loop for Telegram message")
        await update.message.reply_text(f"⚠️ Error running agent: {exc}")
    finally:
        # Reset guardrail handler to default terminal input
        set_approval_handler(None)


async def cmd_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /voice [on|off]: toggle voice audio replies."""
    if not _is_user_authorized(update):
        return

    chat_id = update.effective_chat.id
    current_status = _chat_voice_mode.get(chat_id, False)

    arg = context.args[0].lower() if context.args else ""
    if arg in ("on", "enable", "true", "1"):
        _chat_voice_mode[chat_id] = True
    elif arg in ("off", "disable", "false", "0"):
        _chat_voice_mode[chat_id] = False
    else:
        # Toggle
        _chat_voice_mode[chat_id] = not current_status

    new_status = _chat_voice_mode[chat_id]
    if new_status:
        await update.message.reply_text(
            "🎙️ *Voice Mode: ON*\n"
            "I will now reply with natural voice notes alongside text summaries.\n"
            "Send `/voice off` to disable.",
            parse_mode="Markdown",
        )
    else:
        await update.message.reply_text(
            "🔇 *Voice Mode: OFF*\n"
            "I will now reply with text only.\n"
            "Note: Voice notes you send will still be transcribed and processed!\n"
            "Send `/voice on` to re-enable audio replies.",
            parse_mode="Markdown",
        )


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle incoming voice notes and audio messages from Telegram."""
    if not _is_user_authorized(update):
        await update.message.reply_text("⛔ Access Denied.")
        return

    voice = update.message.voice or update.message.audio
    if not voice:
        return

    chat_id = update.effective_chat.id
    session_id = _get_chat_session(chat_id)

    # Show recording / typing indicator
    await update.message.chat.send_action(ChatAction.RECORD_VOICE)
    status_msg = await update.message.reply_text("🎙️ *Listening to your voice note...*", parse_mode="Markdown")

    tmp_voice_file = None
    try:
        # 1. Download voice note
        voice_file = await context.bot.get_file(voice.file_id)
        suffix = ".ogg" if update.message.voice else ".mp3"
        tmp_fd, tmp_path_str = tempfile.mkstemp(suffix=suffix)
        os.close(tmp_fd)
        tmp_voice_file = Path(tmp_path_str)

        await voice_file.download_to_drive(custom_path=tmp_voice_file)

        # 2. Transcribe with Groq Whisper
        from agent.voice import synthesize_speech, transcribe_audio

        loop = asyncio.get_running_loop()
        transcribed_text = await loop.run_in_executor(
            None,
            lambda: transcribe_audio(tmp_voice_file),
        )

        if not transcribed_text:
            await status_msg.edit_text("⚠️ Could not hear or transcribe any speech in the audio.")
            return

        # Check for emergency stop keywords
        clean_text = transcribed_text.strip().lower()
        if clean_text in ("stop", "cancel", "abort", "halt"):
            from agent.emergency import request_abort
            request_abort("Telegram voice stop command received from owner")
            await status_msg.edit_text("🛑 *EMERGENCY STOP TRIGGERED!*\n\nHalting running task on PC immediately.", parse_mode="Markdown")
            return

        # Notify user what was heard
        await status_msg.edit_text(
            f"🎙️ *Heard:* \"{transcribed_text}\"\n\n⚙️ *Executing task...*",
            parse_mode="Markdown",
        )

        # 3. Execute agent loop with transcribed text
        await update.message.chat.send_action(ChatAction.TYPING)
        set_approval_handler(_telegram_approval_handler)

        agent_reply = await loop.run_in_executor(
            None,
            lambda: run_agent(goal=transcribed_text, session_id=session_id),
        )

        # 4. Send text response
        await _split_and_send(update, agent_reply)

        # 5. Generate and send voice reply
        await update.message.chat.send_action(ChatAction.RECORD_VOICE)
        voice_reply_path = await loop.run_in_executor(
            None,
            lambda: synthesize_speech(agent_reply),
        )
        if voice_reply_path and voice_reply_path.exists():
            try:
                with open(voice_reply_path, "rb") as vf:
                    await update.message.reply_voice(
                        voice=vf,
                        caption="🗣️ *Audio Response*",
                        parse_mode="Markdown",
                    )
            finally:
                voice_reply_path.unlink(missing_ok=True)

    except Exception as exc:
        logger.exception("Error processing voice message")
        await update.message.reply_text(f"⚠️ Error processing voice message: {exc}")
    finally:
        set_approval_handler(None)
        if tmp_voice_file and tmp_voice_file.exists():
            tmp_voice_file.unlink(missing_ok=True)


# ============================================================================
# BOT APPLICATION BUILDER & RUNNER
# ============================================================================

def build_telegram_app() -> Application:
    """Build and configure the Telegram Application instance."""
    if not TELEGRAM_BOT_TOKEN:
        raise ValueError(
            "TELEGRAM_BOT_TOKEN is not configured.\n"
            "Please create a bot with @BotFather on Telegram and set TELEGRAM_BOT_TOKEN in .env"
        )

    t_request = HTTPXRequest(
        connect_timeout=60.0,
        read_timeout=120.0,
        write_timeout=120.0,
        pool_timeout=60.0,
    )
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).request(t_request).build()

    # Register command handlers
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("new", cmd_new))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("files", cmd_files))
    app.add_handler(CommandHandler("get", cmd_get))
    app.add_handler(CommandHandler("report", cmd_report))
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CommandHandler("cancel", cmd_stop))
    app.add_handler(CommandHandler("sync", cmd_sync))
    app.add_handler(CommandHandler("backup", cmd_sync))
    app.add_handler(CommandHandler("voice", cmd_voice))

    # Register voice note and audio message handler
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))

    # Register message handler for text prompts
    app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), handle_message))

    return app


def run_bot() -> None:
    """Start the Telegram bot using long polling."""
    print("=" * 64)
    print(" Starting my-agent Telegram Bot...")
    print(" Bot: https://t.me/aditya_ai_agent_bot")
    print(" Press Ctrl+C in terminal to stop.")
    print("=" * 64)

    app = build_telegram_app()
    app.run_polling(bootstrap_retries=-1, timeout=30)


if __name__ == "__main__":
    run_bot()
