"""Unit tests for the Telegram bot interface (Phase 6)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from agent.telegram_bot import (
    _get_allowed_user_list,
    _get_chat_session,
    _is_user_authorized,
    _telegram_approval_handler,
    build_telegram_app,
    cmd_clear,
    cmd_files,
    cmd_get,
    cmd_history,
    cmd_new,
    cmd_start,
    cmd_sync,
)
from agent.config import WORKSPACE_DIR


def test_get_allowed_user_list():
    """Verify parsing comma-separated allowed user IDs and usernames."""
    with patch("agent.telegram_bot.TELEGRAM_ALLOWED_USERS", "12345, @alice, Bob "):
        users = _get_allowed_user_list()
        assert users == ["12345", "alice", "bob"]


def test_is_user_authorized():
    """Verify authorization checks user id and username."""
    # When allowlist is empty, all users are permitted
    mock_update = MagicMock()
    mock_update.effective_user.id = 99999
    mock_update.effective_user.username = "someone"

    with patch("agent.telegram_bot.TELEGRAM_ALLOWED_USERS", ""):
        assert _is_user_authorized(mock_update) is True

    # When allowlist is set, only matching users are allowed
    with patch("agent.telegram_bot.TELEGRAM_ALLOWED_USERS", "12345,myuser"):
        mock_allowed = MagicMock()
        mock_allowed.effective_user.id = 12345
        mock_allowed.effective_user.username = "unknown"
        assert _is_user_authorized(mock_allowed) is True

        mock_denied = MagicMock()
        mock_denied.effective_user.id = 99999
        mock_denied.effective_user.username = "stranger"
        assert _is_user_authorized(mock_denied) is False


def test_get_chat_session():
    """Verify chat session generation and caching."""
    sess1 = _get_chat_session(1001)
    sess2 = _get_chat_session(1001)
    sess3 = _get_chat_session(1002)

    assert sess1 == sess2
    assert sess1 == "tg_1001"
    assert sess3 == "tg_1002"


def test_telegram_approval_handler():
    """Verify telegram approval handler authorizes actions."""
    assert _telegram_approval_handler("write_file", {}, "HIGH", "Reason") is True


def test_cmd_start():
    """Verify /start command sends welcome message."""
    mock_update = MagicMock()
    mock_update.message.reply_text = AsyncMock()
    mock_context = MagicMock()

    with patch("agent.telegram_bot._is_user_authorized", return_value=True):
        asyncio.run(cmd_start(mock_update, mock_context))
        mock_update.message.reply_text.assert_called_once()
        args, kwargs = mock_update.message.reply_text.call_args
        assert "Welcome to my-agent on Telegram" in args[0]


def test_cmd_new():
    """Verify /new generates new session ID."""
    mock_update = MagicMock()
    mock_update.effective_chat.id = 5555
    mock_update.message.reply_text = AsyncMock()
    mock_context = MagicMock()

    with patch("agent.telegram_bot._is_user_authorized", return_value=True):
        asyncio.run(cmd_new(mock_update, mock_context))
        mock_update.message.reply_text.assert_called_once()
        assert _get_chat_session(5555).startswith("tg_5555_")


def test_cmd_files():
    """Verify /files lists workspace files."""
    mock_update = MagicMock()
    mock_update.message.reply_text = AsyncMock()
    mock_context = MagicMock()

    test_file = WORKSPACE_DIR / "tg_test_file.txt"
    test_file.write_text("content", encoding="utf-8")

    try:
        with patch("agent.telegram_bot._is_user_authorized", return_value=True):
            asyncio.run(cmd_files(mock_update, mock_context))
            mock_update.message.reply_text.assert_called_once()
            args, _ = mock_update.message.reply_text.call_args
            assert "tg_test_file.txt" in args[0]
    finally:
        if test_file.exists():
            test_file.unlink()


def test_cmd_sync():
    """Verify /sync triggers cloud sync and replies."""
    mock_update = MagicMock()
    mock_status_msg = MagicMock()
    mock_status_msg.edit_text = AsyncMock()
    mock_update.message.reply_text = AsyncMock(return_value=mock_status_msg)
    mock_context = MagicMock()

    mock_sync_result = {
        "status": "success",
        "synced_files": ["a.py"],
        "db_backup": "memory_test.db",
    }

    with patch("agent.telegram_bot._is_user_authorized", return_value=True), \
         patch("agent.telegram_bot.sync_all", return_value=mock_sync_result):
        asyncio.run(cmd_sync(mock_update, mock_context))
        mock_status_msg.edit_text.assert_called_once()
        args, _ = mock_status_msg.edit_text.call_args
        assert "Cloud Sync Successful" in args[0]


def test_cmd_get_multi_word_file(tmp_path):
    """Verify /get finds multi-word files across directories."""
    mock_update = MagicMock()
    mock_update.message.reply_text = AsyncMock()
    mock_update.message.reply_document = AsyncMock()
    mock_context = MagicMock()
    mock_context.args = ["Sparks", "of", "Weight-space", "Programming"]

    test_file = WORKSPACE_DIR / "Sparks of Weight-Space Programming.pdf"
    test_file.write_text("dummy pdf", encoding="utf-8")

    try:
        with patch("agent.telegram_bot._is_user_authorized", return_value=True):
            asyncio.run(cmd_get(mock_update, mock_context))
            mock_update.message.reply_document.assert_called_once()
            _, kwargs = mock_update.message.reply_document.call_args
            assert kwargs["document"].name == "Sparks of Weight-Space Programming.pdf"
    finally:
        if test_file.exists():
            test_file.unlink()


def test_cmd_get_ignores_desktop_ini_and_handles_typos():
    """Verify /get ignores desktop.ini even if user prompt says 'it's on the desktop'."""
    mock_update = MagicMock()
    mock_update.message.reply_text = AsyncMock()
    mock_update.message.reply_document = AsyncMock()
    mock_context = MagicMock()
    # Simulates: /get web technology compleaye study guide It's on the desktop
    mock_context.args = [
        "web", "technology", "compleaye", "study", "guide", "It's", "on", "the", "desktop"
    ]

    desktop_ini = WORKSPACE_DIR / "desktop.ini"
    target_doc = WORKSPACE_DIR / "Web Technology – Complete Study Guide.pdf"

    desktop_ini.write_text("[.ShellClassInfo]", encoding="utf-8")
    target_doc.write_text("study guide content", encoding="utf-8")

    try:
        with patch("agent.telegram_bot._is_user_authorized", return_value=True):
            asyncio.run(cmd_get(mock_update, mock_context))
            mock_update.message.reply_document.assert_called_once()
            _, kwargs = mock_update.message.reply_document.call_args
            # Must match the study guide, NEVER desktop.ini
            assert kwargs["document"].name == "Web Technology – Complete Study Guide.pdf"
    finally:
        if desktop_ini.exists():
            desktop_ini.unlink()
        if target_doc.exists():
            target_doc.unlink()


def test_build_telegram_app_missing_token_raises_value_error():
    """Verify build_telegram_app raises ValueError when token is missing."""
    with patch("agent.telegram_bot.TELEGRAM_BOT_TOKEN", ""):
        with pytest.raises(ValueError) as exc_info:
            build_telegram_app()
        assert "TELEGRAM_BOT_TOKEN is not configured" in str(exc_info.value)


def test_cmd_voice_toggle():
    """Verify /voice toggles voice mode preference."""
    from agent.telegram_bot import cmd_voice, _chat_voice_mode

    mock_update = MagicMock()
    mock_update.effective_chat.id = 777
    mock_update.message.reply_text = AsyncMock()
    mock_context = MagicMock()

    with patch("agent.telegram_bot._is_user_authorized", return_value=True):
        # 1. Turn on
        mock_context.args = ["on"]
        asyncio.run(cmd_voice(mock_update, mock_context))
        assert _chat_voice_mode[777] is True

        # 2. Turn off
        mock_context.args = ["off"]
        asyncio.run(cmd_voice(mock_update, mock_context))
        assert _chat_voice_mode[777] is False

        # 3. Toggle
        mock_context.args = []
        asyncio.run(cmd_voice(mock_update, mock_context))
        assert _chat_voice_mode[777] is True
