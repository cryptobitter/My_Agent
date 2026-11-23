"""Hands-Free Voice Interface for my-agent.

Enables full bidirectional voice conversations directly on Windows:
1. Records user speech through the PC microphone.
2. Transcribes with Groq Whisper (~200ms).
3. Executes autonomous multi-step tasks.
4. Speaks back natural audio replies through the PC speakers.
"""

import sys
import uuid
from agent.config import LLM_PROVIDER
from agent.context import get_system_info
from agent.loop import run_agent
from agent.voice import record_audio, speak, transcribe_audio


def main() -> None:
    session_id = f"voice_{uuid.uuid4().hex[:6]}"
    sys_info = get_system_info()

    print("=" * 64)
    print(" 🎙️  MY-AGENT VOICE INTERACTION MODE")
    print(f" User: {sys_info['username']} | Model: {LLM_PROVIDER}")
    print(" Press [ENTER] to speak, or type 'exit' to quit.")
    print("=" * 64)

    # Initial friendly voice greeting
    speak("Voice system ready. Press enter and speak your task.", wait=False)

    while True:
        try:
            prompt = input("\n[Enter to Speak / 'q' to Quit] > ").strip()
            if prompt.lower() in ("q", "quit", "exit"):
                speak("Goodbye Aditya!", wait=True)
                print("Exiting voice mode. Have a great day!")
                break

            # If user typed text directly instead of speaking, allow that too
            if prompt:
                goal_text = prompt
            else:
                print("🔴 Recording (5 seconds)... Speak now!")
                wav_path = record_audio(duration=5.0)
                print("⚡ Transcribing with Groq Whisper...")
                try:
                    goal_text = transcribe_audio(wav_path)
                finally:
                    wav_path.unlink(missing_ok=True)

            if not goal_text:
                print("⚠️ No speech detected. Please try again.")
                continue

            print(f"\n🎙️ You said: \"{goal_text}\"")
            print("⚙️ Executing task...")

            response = run_agent(goal=goal_text, session_id=session_id)
            print(f"\nAgent: {response}\n")

            # Speak the answer back through speakers
            speak(response, wait=True)

        except (KeyboardInterrupt, EOFError):
            print("\nVoice session closed.")
            break
        except Exception as exc:
            print(f"\n⚠️ Error in voice loop: {exc}")


if __name__ == "__main__":
    main()
