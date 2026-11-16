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
from agent.loop import run_agent
from agent.memory import clear_session, get_history, list_sessions


def main() -> None:
    """Run the interactive terminal chat loop."""
    current_session = "default"

    print("=" * 64)
    print(" Welcome to my-agent (Phase 5: Persistent Memory Enabled)")
    print(" Commands: /new, /clear, /history, /sessions, /sync, exit")
    print(f" Active Session: {current_session}")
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

            response = run_agent(goal=user_input, session_id=current_session)
            print(f"Agent: {response}")

        except (KeyboardInterrupt, EOFError):
            print("\nSession interrupted by user. Goodbye!")
            sys.exit(0)
        except Exception as exc:
            print(f"\nAn error occurred: {exc}")


if __name__ == "__main__":
    main()
