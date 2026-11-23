#!/usr/bin/env python3
"""Interactive calculator program.

Provides a simple REPL where the user can enter arithmetic expressions
or commands. Supported operations:
  - addition (+)
  - subtraction (-)
  - multiplication (*)
  - division (/)
  - exponentiation (**)
  - parentheses for grouping
The user can type 'quit' or 'exit' to leave the program.
"""

def evaluate_expression(expr: str) -> float:
    """Safely evaluate a mathematical expression.

    Uses Python's eval with a restricted globals dict that only contains
    the built‑in math functions we explicitly allow.
    """
    import math
    # Allowed names from the math module
    allowed_names = {k: getattr(math, k) for k in dir(math) if not k.startswith("__")}
    # Add built‑in functions we want to expose
    allowed_names.update({"abs": abs, "round": round})
    # Evaluate the expression
    return eval(expr, {"__builtins__": {}}, allowed_names)

def repl() -> None:
    print("Simple Interactive Calculator. Type 'quit' or 'exit' to stop.")
    while True:
        try:
            expr = input('>>> ').strip()
        except (EOFError, KeyboardInterrupt):
            print('\nExiting.')
            break
        if expr.lower() in {'quit', 'exit'}:
            print('Goodbye!')
            break
        if not expr:
            continue
        try:
            result = evaluate_expression(expr)
            print(result)
        except Exception as e:
            print(f"Error: {e}")

if __name__ == "__main__":
    repl()
