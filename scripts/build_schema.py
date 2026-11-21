"""Phase 3: write a plain-text description of the database to src/schema.txt.

Run from the project root:
    python scripts/build_schema.py

The agent pastes this file into every prompt. Commit it, so readers can see
exactly what the LLM is told about the database.
"""
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))
from src.config import ALLOWED_TABLES  # noqa: E402
from src.db import run_query  # noqa: E402

OUT = Path("src/schema.txt")
MAX_VALUES = 30  # list the values of a text column only if it has this many or fewer


def describe(table: str) -> str:
    _, count = run_query(f'SELECT COUNT(*) FROM "{table}"')
    _, cols = run_query(
        "SELECT column_name, data_type FROM information_schema.columns "
        f"WHERE table_schema = 'public' AND table_name = '{table}' "
        "ORDER BY ordinal_position"
    )
    lines = [f"TABLE {table}  ({count[0][0]:,} rows)"]
    for name, dtype in cols:
        line = f"  {name} {dtype}"
        if dtype == "text":
            _, values = run_query(
                f'SELECT DISTINCT "{name}" FROM "{table}" '
                f'WHERE "{name}" IS NOT NULL LIMIT {MAX_VALUES + 1}'
            )
            if len(values) <= MAX_VALUES:
                listed = ", ".join(repr(v[0]) for v in sorted(values))
                line += f"   -- values: {listed}"
        lines.append(line)
    return "\n".join(lines)


def main() -> None:
    text = "\n\n".join(describe(t) for t in sorted(ALLOWED_TABLES))
    OUT.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"\nWritten to {OUT}")


if __name__ == "__main__":
    main()