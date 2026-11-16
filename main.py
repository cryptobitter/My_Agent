"""Main entry point for my-agent.

Provides an interactive command-line interface (CLI) to chat with the agent.
Type 'exit' or 'quit' (or press Ctrl+C) to terminate the session.
"""

import sys
from agent.loop import run_agent


def main() -> None:
    """Run the interactive terminal chat loop."""
    print("=" * 60)
    print(" Welcome to my-agent (Phase 0 & 1: Bare Agent Loop)")
    print(" Type 'exit', 'quit', or press Ctrl+C to leave.")
    print("=" * 60)

    while True:
        try:
            user_input = input("\nYou: ").strip()

            if not user_input:
                continue

            if user_input.lower() in ("exit", "quit"):
                print("Goodbye!")
                break

            response = run_agent(goal=user_input)
            print(f"Agent: {response}")

        except (KeyboardInterrupt, EOFError):
            print("\nSession interrupted by user. Goodbye!")
            sys.exit(0)
        except Exception as exc:
            print(f"\nAn error occurred: {exc}")


if __name__ == "__main__":
    main()
