"""Telegram Bot Interface for my-agent (Phase 6: Multi-Channel Messaging).

Enables interacting with your personal AI agent from your phone or desktop via Telegram:
- Dedicated memory sessions per Telegram chat
- Full tool execution (file editing, calculations, shell commands)
- File browsing and direct document download from workspace/
- Manual and automatic cloud backups
- Security allowlist to ensure only you can control the agent
"""

import asyncio
import concurrent.futures
from concurrent.futures import Future, TimeoutError as FuturesTimeoutError
from difflib import SequenceMatcher
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any
import uuid

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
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

# Pending approval requests: request_id -> {"future": Future, "chat_id": int, "user_id": int, "tool_name": str}
_pending_approvals: dict[str, dict[str, Any]] = {}

# Active Telegram execution context: bot, loop, chat_id, user_id
_current_telegram_context: dict[str, Any] = {}

TELEGRAM_APPROVAL_TIMEOUT: int = int(os.getenv("TELEGRAM_APPROVAL_TIMEOUT", "120"))


def _get_allowed_user_list() -> list[str]:
    """Parse comma-separated list of allowed user IDs / usernames."""
    raw = os.getenv("TELEGRAM_ALLOWED_USERS") or TELEGRAM_ALLOWED_USERS or ""
    if not raw.strip():
        return []
    return [u.strip().lstrip("@").lower() for u in raw.split(",") if u.strip()]


def _is_user_authorized(update: Update) -> bool:
    """Verify if the sender is on the allowed list.

    Fail-closed: If TELEGRAM_ALLOWED_USERS is empty, NOBODY is authorized.
    Prefer matching immutable numeric user IDs.
    """
    allowed = _get_allowed_user_list()
    if not allowed:
        logger.warning("Rejecting Telegram access: TELEGRAM_ALLOWED_USERS is empty.")
        return False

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


def _get_allowed_system_directories() -> list[Path]:
    """Return strictly allowed directories for /get."""
    dirs = [
        WORKSPACE_DIR.resolve(),
        (Path.home() / "Desktop").resolve(),
        (Path.home() / "OneDrive" / "Desktop").resolve(),
        (Path.home() / "Documents").resolve(),
        (Path.home() / "OneDrive" / "Documents").resolve(),
        (Path.home() / "Downloads").resolve(),
    ]
    return [d for d in dirs if d.exists()]


def _is_forbidden_system_file(f: Path) -> bool:
    """Check if a file is strictly forbidden from being sent."""
    name_lower = f.name.lower()
    # Hidden files
    if name_lower.startswith("."):
        return True
    # Secrets and environment files
    if name_lower == ".env" or name_lower.startswith(".env."):
        return True
    # Database files
    if name_lower.endswith(".db") or name_lower.endswith(".sqlite") or name_lower.endswith(".sqlite3"):
        return True
    # Git contents
    for part in f.parts:
        if part.lower() == ".git":
            return True
    # Windows system / shortcut files
    if name_lower in IGNORE_SYSTEM_FILES or f.suffix.lower() in IGNORE_SYSTEM_EXTENSIONS:
        return True
    return False


def _is_path_in_allowed_dirs(f: Path, allowed_dirs: list[Path]) -> bool:
    """Ensure path resolves to within one of the allowed directories."""
    try:
        resolved = f.resolve()
        for base in allowed_dirs:
            if resolved.is_relative_to(base):
                return True
    except Exception:
        pass
    return False


def _find_system_file_with_status(query: str) -> tuple[Path | None, Path | None]:
    """Locate a requested file by query.

    Returns:
        tuple (exact_file, candidate_file)
        - exact_file is non-None ONLY if the user query was an exact match for filename or stem.
        - candidate_file is non-None if a fuzzy match was found that requires confirmation.
    """
    clean_query = query.strip()
    if not clean_query:
        return None, None

    # Immediate rejection of sensitive names
    q_lower = clean_query.lower()
    if q_lower.startswith(".env") or q_lower.endswith((".db", ".sqlite", ".sqlite3")) or ".git" in q_lower:
        return None, None

    allowed_dirs = _get_allowed_system_directories()
    raw_lower = clean_query.lower()
    user_has_ext = bool(re.search(r"\.[a-zA-Z0-9]{1,5}$", clean_query))

    # 1. Exact match check
    for d in allowed_dirs:
        try:
            for f in d.iterdir():
                if f.is_file() and not _is_forbidden_system_file(f) and _is_path_in_allowed_dirs(f, allowed_dirs):
                    if f.name.lower() == raw_lower or f.stem.lower() == raw_lower:
                        return f, None
        except Exception:
            continue

    # 2. Token-based fuzzy candidate search (requires confirmation, NEVER sent silently)
    q_words = _normalize_tokens(clean_query)
    if not q_words:
        return None, None

    best_candidate: Path | None = None
    best_score: float = 0.0

    for d in allowed_dirs:
        try:
            for f in d.iterdir():
                if not f.is_file() or _is_forbidden_system_file(f) or not _is_path_in_allowed_dirs(f, allowed_dirs):
                    continue

                f_words = _normalize_tokens(f.stem)
                if not f_words:
                    continue

                matched = 0
                for qw in q_words:
                    if any(qw == fw or SequenceMatcher(None, qw, fw).ratio() >= 0.75 for fw in f_words):
                        matched += 1

                if matched == 0:
                    continue

                score = matched / len(q_words)
                if f.suffix.lower() in (".pdf", ".docx", ".txt", ".py", ".md", ".json", ".xlsx", ".html"):
                    score += 0.05

                if score > best_score and score >= 0.35:
                    best_score = score
                    best_candidate = f
        except Exception:
            continue

    return None, best_candidate


def _find_system_file(query: str) -> Path | None:
    """Backward compatibility helper: only returns file on EXACT match (no silent fuzzy dispatch)."""
    exact, _ = _find_system_file_with_status(query)
    return exact


async def cmd_get(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /get <filename>: send file as Telegram document."""
    if not _is_user_authorized(update):
        await update.message.reply_text("⛔ Access Denied.")
        return

    if not context.args:
        await update.message.reply_text(
            "⚠️ Usage: `/get <filename>` (e.g. `/get resume.pdf`)",
            parse_mode="Markdown",
        )
        return

    query = " ".join(context.args).strip()
    clean_lower = query.lower()

    # Block sensitive patterns
    if clean_lower.startswith(".env") or clean_lower.endswith((".db", ".sqlite", ".sqlite3")) or ".git" in clean_lower:
        await update.message.reply_text("⛔ Access Denied: Cannot access sensitive, database, or hidden files.")
        return

    exact_file, candidate_file = _find_system_file_with_status(query)

    # If fuzzy candidate matched but not exact, ASK FOR CONFIRMATION
    if candidate_file and not exact_file:
        await update.message.reply_text(
            f"❓ Did you mean `{candidate_file.name}`?\n\n"
            f"To download this file, please confirm by sending:\n"
            f"`/get {candidate_file.name}`",
            parse_mode="Markdown",
        )
        return

    if not exact_file or not exact_file.is_file():
        available: list[str] = []
        allowed_dirs = _get_allowed_system_directories()
        for d in allowed_dirs:
            try:
                for f in sorted(d.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                    if f.is_file() and not _is_forbidden_system_file(f):
                        if f.suffix.lower() in (".pdf", ".docx", ".txt", ".html", ".py", ".md", ".json", ".csv"):
                            available.append(f"`{f.name}`")
                            if len(available) >= 5:
                                break
            except Exception:
                pass
            if len(available) >= 5:
                break

        msg = f"❌ Could not find any exact file matching `{query}`."
        if available:
            msg += "\n\n📂 *Available files you can download:*\n" + "\n".join(f"• `/get {fn}`" for fn in available)
        msg += "\n\n💡 Tip: Use `/files` to see all workspace files."
        await update.message.reply_text(msg, parse_mode="Markdown")
        return

    target_file = exact_file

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
    """Real approval flow for Telegram:

    Sends an interactive message with tool name, risk level, full arguments,
    and inline Approve / Deny buttons, then waits synchronously for the tap.
    Default timeout is 120s (configurable via TELEGRAM_APPROVAL_TIMEOUT), which counts as DENY.
    """
    ctx = _current_telegram_context
    bot = ctx.get("bot")
    loop = ctx.get("loop")
    chat_id = ctx.get("chat_id")
    user_id = ctx.get("user_id")

    if not bot or not loop or not chat_id:
        logger.warning("Telegram approval requested without active bot context. Rejecting action.")
        return False

    req_id = uuid.uuid4().hex[:8]
    fut: Future[bool] = Future()
    _pending_approvals[req_id] = {
        "future": fut,
        "chat_id": chat_id,
        "user_id": user_id,
        "tool_name": tool_name,
    }

    try:
        args_str = json.dumps(args, indent=2, ensure_ascii=False)
    except Exception:
        args_str = str(args)

    if len(args_str) > 1500:
        args_str = args_str[:1500] + "\n... [truncated]"

    message_text = (
        f"🛡️ *Human Approval Required ({risk_level} RISK)*\n\n"
        f"• *Tool:* `{tool_name}`\n"
        f"• *Reason:* {reason}\n"
        f"• *Full Arguments:*\n```json\n{args_str}\n```\n"
        f"⏱️ *Expires in {TELEGRAM_APPROVAL_TIMEOUT}s* (timeout = Deny)"
    )

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Approve", callback_data=f"appr:{req_id}"),
            InlineKeyboardButton("❌ Deny", callback_data=f"deny:{req_id}"),
        ]
    ])

    sent_msg_holder: list[Any] = []

    async def _send_approval():
        try:
            msg = await bot.send_message(
                chat_id=chat_id,
                text=message_text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
            sent_msg_holder.append(msg)
        except Exception as e:
            logger.error("Failed to send approval message via Telegram: %s", e)

    asyncio.run_coroutine_threadsafe(_send_approval(), loop)

    try:
        approved = fut.result(timeout=TELEGRAM_APPROVAL_TIMEOUT)
        logger.info("Telegram approval result for %s (req %s): %s", tool_name, req_id, approved)
        return bool(approved)
    except (FuturesTimeoutError, TimeoutError):
        logger.warning("Telegram approval timed out after %ds for %s. Defaulting to DENY.", TELEGRAM_APPROVAL_TIMEOUT, tool_name)

        async def _notify_timeout():
            if sent_msg_holder:
                try:
                    await sent_msg_holder[0].edit_text(
                        f"⏱️ *APPROVAL TIMED OUT ({TELEGRAM_APPROVAL_TIMEOUT}s)*\n\n"
                        f"Action `{tool_name}` was automatically *DENIED* for safety.",
                        parse_mode="Markdown",
                        reply_markup=None,
                    )
                except Exception:
                    pass

        try:
            if loop.is_running():
                asyncio.run_coroutine_threadsafe(_notify_timeout(), loop)
        except Exception:
            pass
        return False
    finally:
        _pending_approvals.pop(req_id, None)


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle interactive button taps for approvals/denials."""
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    if not (data.startswith("appr:") or data.startswith("deny:")):
        return

    # Verify if clicking user is authorized
    if not _is_user_authorized(update):
        await query.answer("⛔ Access Denied: You are not authorized to approve actions.", show_alert=True)
        return

    action, req_id = data.split(":", 1)
    entry = _pending_approvals.get(req_id)

    if not entry:
        await query.answer("⚠️ This approval request has expired or was already resolved.", show_alert=True)
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    # Verify authorized user ID if recorded
    expected_user_id = entry.get("user_id")
    if expected_user_id and query.from_user.id != expected_user_id:
        allowed = _get_allowed_user_list()
        if str(query.from_user.id) not in allowed:
            await query.answer("⛔ Only the authorized requester can approve this.", show_alert=True)
            return

    fut = entry["future"]
    is_approved = (action == "appr")
    if not fut.done():
        fut.set_result(is_approved)

    tool_name = entry.get("tool_name", "Tool")
    status_icon = "✅ Approved" if is_approved else "❌ Denied"

    await query.answer(f"Action {status_icon}")
    try:
        user_display = query.from_user.username or str(query.from_user.id)
        await query.edit_message_text(
            text=f"{query.message.text}\n\n*Decision:* {status_icon} by @{user_display}",
            parse_mode="Markdown",
            reply_markup=None,
        )
    except Exception:
        pass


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
    loop = asyncio.get_running_loop()

    # Show typing indicator
    await update.message.chat.send_action(ChatAction.TYPING)

    # Register Telegram approval handler for guardrail safety
    _current_telegram_context.clear()
    _current_telegram_context.update({
        "bot": context.bot,
        "loop": loop,
        "chat_id": chat_id,
        "user_id": update.effective_user.id if update.effective_user else None,
    })
    set_approval_handler(_telegram_approval_handler)

    try:
        # Run blocking agent loop in async thread pool to keep bot responsive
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
        _current_telegram_context.clear()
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
        _current_telegram_context.clear()
        _current_telegram_context.update({
            "bot": context.bot,
            "loop": loop,
            "chat_id": chat_id,
            "user_id": update.effective_user.id if update.effective_user else None,
        })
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
        _current_telegram_context.clear()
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

    allowed = _get_allowed_user_list()
    if not allowed:
        raise ValueError(
            "TELEGRAM_ALLOWED_USERS is empty or not configured.\n"
            "The bot refuses to start without an allowlist of authorized users.\n"
            "Please configure TELEGRAM_ALLOWED_USERS in your .env with your numeric Telegram user ID."
        )

    numeric_ids = [u for u in allowed if u.isdigit()]
    if not numeric_ids:
        logger.warning(
            "TELEGRAM_ALLOWED_USERS contains only usernames (%s). Usernames can be changed on Telegram; prefer using immutable numeric user IDs for security.",
            allowed,
        )

    t_request = HTTPXRequest(
        connect_timeout=60.0,
        read_timeout=120.0,
        write_timeout=120.0,
        pool_timeout=60.0,
    )
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).request(t_request).build()

    # Register callback query handler for inline button approvals
    app.add_handler(CallbackQueryHandler(handle_callback_query))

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
