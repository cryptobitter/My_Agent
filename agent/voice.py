"""Voice Interaction Module for my-agent.

Provides bidirectional voice capabilities:
1. Speech-to-Text (STT) via Groq Whisper (whisper-large-v3-turbo).
2. Natural Neural Text-to-Speech (TTS) via Microsoft edge-tts.
3. Windows native audio playback and microphone capture.
"""

import asyncio
import logging
import os
from pathlib import Path
import re
import subprocess
import tempfile
import wave
from typing import Any

from agent.config import GROQ_API_KEY, VOICE_ENABLED, VOICE_NAME, VOICE_SPEED

logger = logging.getLogger(__name__)


def play_beep(freq: int = 1200, duration_ms: int = 120) -> None:
    """Play a short audible tone on Windows to signal microphone state."""
    try:
        import winsound
        winsound.Beep(freq, duration_ms)
    except Exception:
        pass


def clean_text_for_speech(text: str, max_words: int = 70) -> str:
    """Format and simplify agent response text for natural human speech.

    Removes task execution report banners, equals signs, code blocks,
    markdown punctuation, file paths, URLs, and tables, keeping only
    the conversational response and summary.
    """
    if not text:
        return ""

    raw = text

    # 1. Strip terminal summary / execution report banners before processing
    for marker in ("TASK EXECUTION REPORT", "Task Execution Report", "=================", "-----------------"):
        if marker in raw:
            raw = raw.split(marker)[0]

    # 2. Remove fenced code blocks first
    cleaned = re.sub(r"```[\s\S]*?```", " [Code generated in file] ", raw)
    # 3. Remove inline code backticks: `code` -> code
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    # 4. Remove markdown links: [text](url) -> text
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", cleaned)
    # 5. Remove raw URLs
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    # 6. Remove markdown headers (#, ##, etc.) anywhere or at start of lines
    cleaned = re.sub(r"#+\s*", "", cleaned)
    # 7. Remove list markers (-, *, •) at start of line
    cleaned = re.sub(r"(?m)^\s*[\*\-•]\s*", "", cleaned)
    # 8. Remove repeated delimiter symbols (=, -, _, ~) so it never reads out "equals equals equals"
    cleaned = re.sub(r"[=\-_~]{2,}", " ", cleaned)
    # 9. Remove all markdown bold/italics and standalone symbols (*, _, =, ~)
    cleaned = re.sub(r"[\*_=~]", "", cleaned)
    # 10. Clean up whitespace
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # If the text is empty after stripping the report block, fallback to polite confirmation
    if not cleaned or cleaned in ("=", "-"):
        cleaned = "Task completed successfully."

    # If the response is very long, cap to first few sentences for speech
    words = cleaned.split()
    if len(words) > max_words:
        # Find the last period within the word limit
        shortened = " ".join(words[:max_words])
        last_period = shortened.rfind(".")
        if last_period > 30:
            cleaned = shortened[: last_period + 1]
        else:
            cleaned = shortened + "..."

    return cleaned


async def _async_synthesize_speech(
    text: str,
    output_path: Path,
    voice: str,
    rate: str,
) -> None:
    """Internal helper to invoke edge-tts communicate."""
    import edge_tts

    communicate = edge_tts.Communicate(text, voice, rate=rate)
    await communicate.save(str(output_path))


def synthesize_speech(
    text: str,
    output_path: str | Path | None = None,
    voice: str | None = None,
    rate: str | None = None,
) -> Path:
    """Convert text to speech using natural Microsoft Neural voices.

    Args:
        text: Text to speak out loud.
        output_path: Destination path for .mp3. If None, creates a temporary file.
        voice: Voice identifier (defaults to config.VOICE_NAME).
        rate: Speed adjustment (e.g. "+0%", "+10%").

    Returns:
        Path to the generated .mp3 file.
    """
    voice_name = voice or VOICE_NAME or "en-US-ChristopherNeural"
    voice_rate = rate or VOICE_SPEED or "+0%"
    clean_speech_text = clean_text_for_speech(text)

    if not clean_speech_text:
        clean_speech_text = "Task completed successfully."

    if output_path:
        dest = Path(output_path)
    else:
        tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
        dest = Path(tmp.name)
        tmp.close()

    try:
        # Run async edge-tts in current or new event loop
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # If already running inside async context, schedule in executor or run_until_complete
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor() as executor:
                    future = executor.submit(
                        asyncio.run,
                        _async_synthesize_speech(
                            clean_speech_text, dest, voice_name, voice_rate
                        ),
                    )
                    future.result(timeout=15)
            else:
                loop.run_until_complete(
                    _async_synthesize_speech(
                        clean_speech_text, dest, voice_name, voice_rate
                    )
                )
        except RuntimeError:
            asyncio.run(
                _async_synthesize_speech(
                    clean_speech_text, dest, voice_name, voice_rate
                )
            )

        return dest
    except Exception as exc:
        logger.error("Failed to synthesize speech via edge-tts: %s", exc)
        if dest.exists() and dest.stat().st_size == 0:
            dest.unlink(missing_ok=True)
        raise exc


def transcribe_audio(audio_path: str | Path) -> str:
    """Transcribe spoken audio to text using Groq's whisper-large-v3-turbo.

    Args:
        audio_path: Path to the audio file (.ogg, .mp3, .wav, .m4a).

    Returns:
        Transcribed plain text string.
    """
    from groq import Groq

    if not GROQ_API_KEY:
        raise ValueError("GROQ_API_KEY is required for audio transcription.")

    path = Path(audio_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"Audio file not found: {path}")

    client = Groq(api_key=GROQ_API_KEY)

    with open(path, "rb") as audio_file:
        transcription = client.audio.transcriptions.create(
            file=(path.name, audio_file.read()),
            model="whisper-large-v3-turbo",
            response_format="json",
            temperature=0.0,
        )

    text = transcription.text.strip()
    return text


def play_audio(audio_path: str | Path, wait: bool = True) -> None:
    """Play audio file (.mp3 or .wav) on Windows using native MCI Multimedia API.

    100% native Windows C API (winmm.dll), zero external processes, zero dependencies.
    """
    path = Path(audio_path).resolve()
    if not path.exists():
        return

    try:
        import ctypes
        import threading
        import time
        import uuid

        winmm = ctypes.windll.winmm
        alias = f"agent_voice_{uuid.uuid4().hex[:6]}"
        open_cmd = f'open "{str(path)}" type mpegvideo alias {alias}'
        res_open = winmm.mciSendStringW(open_cmd, None, 0, 0)
        if res_open != 0:
            logger.warning("MCI open returned error code: %s", res_open)
            return

        play_flag = "wait" if wait else ""
        play_cmd = f"play {alias} {play_flag}".strip()
        winmm.mciSendStringW(play_cmd, None, 0, 0)

        if wait:
            winmm.mciSendStringW(f"close {alias}", None, 0, 0)
        else:
            def auto_close():
                time.sleep(15)
                try:
                    winmm.mciSendStringW(f"close {alias}", None, 0, 0)
                except Exception:
                    pass
            threading.Thread(target=auto_close, daemon=True).start()

    except Exception as exc:
        logger.warning("Native MCI audio playback failed: %s", exc)


def record_audio(duration: float = 6.0, sample_rate: int = 16000, beep: bool = True) -> Path:
    """Record audio from the default Windows microphone.

    Args:
        duration: Recording duration in seconds.
        sample_rate: Sampling frequency in Hz (16kHz recommended for Whisper).
        beep: Whether to play a start and stop audio cue.

    Returns:
        Path to the temporary recorded .wav file.
    """
    import sounddevice as sd

    total_samples = int(duration * sample_rate)

    if beep:
        play_beep(1200, 120)  # Start cue

    # Record mono 16-bit PCM audio
    recording = sd.rec(
        total_samples,
        samplerate=sample_rate,
        channels=1,
        dtype="int16",
    )
    sd.wait()

    if beep:
        play_beep(800, 120)  # End cue

    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    wav_path = Path(tmp.name)
    tmp.close()

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit = 2 bytes
        wf.setframerate(sample_rate)
        wf.writeframes(recording.tobytes())

    return wav_path


def speak(text: str, wait: bool = False) -> None:
    """Convenience function: synthesize text and speak it through PC speakers."""
    if not VOICE_ENABLED or not text:
        return

    try:
        audio_path = synthesize_speech(text)
        play_audio(audio_path, wait=wait)
        # Note: if wait=False, audio file will be cleaned up on next run or temp cleanup
        if wait:
            audio_path.unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("Could not speak text: %s", exc)
