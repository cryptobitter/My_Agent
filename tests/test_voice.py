"""Unit tests for the Voice Interaction module (STT & TTS)."""

from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from agent.voice import (
    clean_text_for_speech,
    play_audio,
    synthesize_speech,
    transcribe_audio,
)


def test_clean_text_for_speech():
    """Verify that text cleaning removes markdown symbols, code blocks, and URLs for speech."""
    sample = (
        "# Task Report\n\n"
        "I have created the requested file. Here is the code:\n"
        "```python\n"
        "print('Hello world!')\n"
        "```\n"
        "You can check the documentation at `workspace/docs.md` or visit https://example.com.\n"
        "- Item 1: Complete\n"
        "- Item 2: Ready\n"
        "**Status**: *Success*."
    )
    cleaned = clean_text_for_speech(sample)

    # Code block, markdown headers, and raw URLs should be stripped
    assert "print('Hello world!')" not in cleaned
    assert "#" not in cleaned
    assert "https://" not in cleaned
    assert "*" not in cleaned
    assert "`" not in cleaned
    assert "created the requested file" in cleaned


def test_clean_text_for_speech_strips_execution_report_and_equals():
    """Verify that execution report and repeated equals signs are never read out."""
    sample = (
        "Chrome has been launched.\n"
        "================================================================\n"
        " 📋 TASK EXECUTION REPORT\n"
        "================================================================\n"
        " • Status: Completed\n"
        " • Goal: open chrome\n"
        "================================================================"
    )
    cleaned = clean_text_for_speech(sample)
    assert "=" not in cleaned
    assert "TASK EXECUTION REPORT" not in cleaned
    assert cleaned.strip() == "Chrome has been launched."


def test_synthesize_speech_creates_file(tmp_path):
    """Verify speech synthesis creates an audio file."""
    out_file = tmp_path / "speech_test.mp3"

    async def mock_async_synth(text, dest, voice, rate):
        dest.write_bytes(b"ID3_dummy_mp3_data_test")

    with patch("agent.voice._async_synthesize_speech", side_effect=mock_async_synth):
        result_path = synthesize_speech("Hello test", output_path=out_file)
        assert result_path.exists()
        assert result_path.stat().st_size > 0


def test_transcribe_audio_calls_groq(tmp_path):
    """Verify transcribe_audio invokes Groq Whisper client with correct model."""
    dummy_audio = tmp_path / "voice_sample.wav"
    dummy_audio.write_bytes(b"RIFFdummydata")

    mock_client = MagicMock()
    mock_transcription = MagicMock()
    mock_transcription.text = "Open Chrome and check my email"
    mock_client.audio.transcriptions.create.return_value = mock_transcription

    with patch("groq.Groq", return_value=mock_client), \
         patch("agent.voice.GROQ_API_KEY", "test_key"):
        text = transcribe_audio(dummy_audio)
        assert text == "Open Chrome and check my email"
        mock_client.audio.transcriptions.create.assert_called_once()
        _, kwargs = mock_client.audio.transcriptions.create.call_args
        assert kwargs["model"] == "whisper-large-v3-turbo"


def test_play_audio_nonexistent_file():
    """Verify play_audio safely returns if file does not exist."""
    # Should not raise exception
    play_audio("nonexistent_audio_file.mp3", wait=True)
