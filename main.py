"""Main entry point for my-agent.

Provides an interactive command-line interface (CLI) to chat with the agent
with persistent SQLite memory across sessions (Phase 5).

Special Commands:
- /new       : Start a fresh session
- /clear     : Clear memory for the current session
- /history   : View recent conversation history
- /sessions  : List all saved sessions
- exit, quit : Exit the chat
"""

import sys
import uuid
from agent.config import LLM_PROVIDER, VOICE_ENABLED
from agent.context import get_system_info, load_primary_rules
from agent.loop import run_agent
from agent.memory import clear_session, get_history, list_sessions
from agent.voice import speak


def main() -> None:
    """Run either a one-shot CLI prompt or the interactive terminal loop."""
    current_session = "default"
    voice_mode = VOICE_ENABLED

    # Support direct one-shot CLI execution:
    # e.g. python main.py "open chrome" or python main.py --voice "open chrome"
    if len(sys.argv) > 1:
        args = sys.argv[1:]
        session_id = "default"
        one_shot_voice = voice_mode
        if "--voice" in args or "-v" in args:
            one_shot_voice = True
            args = [a for a in args if a not in ("--voice", "-v")]

        if args and args[0] in ("-s", "--session") and len(args) > 2:
            session_id = args[1]
            args = args[2:]
        goal = " ".join(args).strip()
        if goal:
            response = run_agent(goal=goal, session_id=session_id)
            print(f"\nAgent: {response}\n")
            if one_shot_voice:
                speak(response, wait=True)
            return

    sys_info = get_system_info()
    print("=" * 64)
    print(f" Welcome to my-agent | {sys_info['os']}")
    print(f" User: {sys_info['username']} | Shell: {sys_info['shell']} | Model: {LLM_PROVIDER}")
    print(" Commands: /voice, /new, /clear, /history, /sessions, /rules, /report, /sync, exit")
    print(f" Active Session: {current_session} | Voice Output: {'ON' if voice_mode else 'OFF'}")
    print("=" * 64)

    while True:
        try:
            user_input = input(f"\nYou [{current_session}]: ").strip()

            if not user_input:
                continue

            # Command handling
            cmd = user_input.lower()
            if cmd in ("exit", "quit"):
                try:
                    from agent.cloud_sync import sync_all
                    sync_all()
                except Exception:
                    pass
                print("Goodbye!")
                break

            if cmd in ("/sync", "/backup"):
                from agent.cloud_sync import sync_all
                print("Syncing workspace and database to cloud storage...")
                result = sync_all()
                if result["status"] == "unavailable":
                    print("Cloud sync directory is not accessible. Check your Google Drive.")
                else:
                    synced = result["synced_files"]
                    files_str = ", ".join(synced) if synced else "None"
                    print("Cloud sync completed successfully:")
                    print(f"  - Files synced: {len(synced)} ({files_str})")
                    print(f"  - Database backup: {result['db_backup']}")
                continue

            if cmd == "/rules":
                from agent.context import RULES_FILE_PATH, load_primary_rules
                print(f"\n--- Primary Rules & Profile ({RULES_FILE_PATH}) ---")
                print(load_primary_rules())
                print("-------------------------------------------------------\n")
                continue

            if cmd == "/report":
                from agent.config import WORKSPACE_DIR
                report_file = WORKSPACE_DIR / "reports" / "latest_report.md"
                if not report_file.exists():
                    print("\nNo task report generated yet. Run a task first!\n")
                else:
                    print(f"\n--- Latest Task Execution Report ({report_file}) ---")
                    print(report_file.read_text(encoding="utf-8"))
                    print("-------------------------------------------------------\n")
                continue

            if cmd == "/new":
                current_session = f"session_{uuid.uuid4().hex[:6]}"
                print(f"Started new session: {current_session}")
                continue

            if cmd == "/clear":
                clear_session(current_session)
                print(f"Memory cleared for session: {current_session}")
                continue

            if cmd == "/history":
                history = get_history(current_session, limit=10)
                if not history:
                    print(f"No history recorded yet for session '{current_session}'.")
                else:
                    print(f"\n--- History for {current_session} ({len(history)} turns) ---")
                    for h in history:
                        role = h["role"].upper()
                        content = h.get("content") or f"Tools: {[t['name'] for t in h.get('tool_calls', [])]}"
                        print(f"[{role}]: {content[:120]}")
                    print("--- End History ---\n")
                continue

            if cmd == "/sessions":
                sessions = list_sessions()
                print(f"\n--- Saved Sessions ({len(sessions)}) ---")
                for s in sessions:
                    active_marker = " * " if s["session_id"] == current_session else "   "
                    print(f"{active_marker}{s['session_id']} | Messages: {s['message_count']} | Updated: {s['updated_at'][:19]}")
                print("------------------------------\n")
                continue

            if cmd.startswith("/voice"):
                parts = cmd.split()
                if len(parts) > 1 and parts[1] in ("off", "disable", "false", "0"):
                    voice_mode = False
                elif len(parts) > 1 and parts[1] in ("on", "enable", "true", "1"):
                    voice_mode = True
                else:
                    voice_mode = not voice_mode
                status = "ON (agent will speak replies)" if voice_mode else "OFF (silent text only)"
                print(f"Voice output set to: {status}")
                continue

            response = run_agent(goal=user_input, session_id=current_session)
            print(f"Agent: {response}")
            if voice_mode:
                speak(response, wait=False)

        except (KeyboardInterrupt, EOFError):
            print("\nSession interrupted by user. Goodbye!")
            sys.exit(0)
        except Exception as exc:
            print(f"\nAn error occurred: {exc}")


if __name__ == "__main__":
    main()
