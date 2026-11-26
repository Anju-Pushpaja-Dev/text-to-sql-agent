"""Print every gold query's result so you can check it by eye, and flag ties.

Run from the project root:
    python eval/show_gold.py                 # all test questions
    python eval/show_gold.py --split dev
    python eval/show_gold.py --ids test-07 test-10
"""
import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

import sqlglot
from sqlglot import exp

sys.path.append(str(Path(__file__).resolve().parents[1]))
from src.config import REFERENCE_DATE  # noqa: E402
from src.db import run_query  # noqa: E402
from src.validator import validate  # noqa: E402

SHOW_ROWS = 8


def numbers(row: tuple) -> tuple:
    return tuple(v for v in row if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool))


def tie_at_cutoff(sql: str) -> bool:
    """For ORDER BY ... LIMIT n, fetch n + 1 rows and compare row n with row n + 1."""
    tree = sqlglot.parse_one(sql, read="postgres")
    limit = tree.args.get("limit")
    if not tree.args.get("order") or limit is None or not isinstance(limit.expression, exp.Literal):
        return False
    n = int(limit.expression.name)
    rows = run_query(tree.limit(n + 1).sql(dialect="postgres"), max_rows=n + 1)[1]
    return len(rows) > n and numbers(rows[n - 1]) == numbers(rows[n])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--ids", nargs="*", help="only these question ids")
    args = parser.parse_args()

    items = json.loads(Path("eval/questions.json").read_text(encoding="utf-8"))
    items = [q for q in items if q["split"] == args.split and (not args.ids or q["id"] in args.ids)]

    problems = 0
    for q in items:
        print(f"\n{q['id']}  [{q['category']}]  {q['question']}")
        if "gold_sql" not in q:
            print(f"    (no gold query: the agent must {q['expected']})")
            continue
        sql = validate(q["gold_sql"].replace("{today}", REFERENCE_DATE))
        columns, rows = run_query(sql)
        print(f"    {columns}")
        for row in rows[:SHOW_ROWS]:
            print(f"    {row}")
        if len(rows) > SHOW_ROWS:
            print(f"    ... {len(rows)} rows in total")
        if not rows or rows == [(None,)]:
            print("    WARNING: empty result. Check the filter values and dates.")
            problems += 1
        if tie_at_cutoff(sql):
            print("    WARNING: tie at the LIMIT cut-off. Change N or the period.")
            problems += 1

    print(f"\n{len(items)} question(s) shown, {problems} warning(s).")


if __name__ == "__main__":
    main()