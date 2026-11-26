"""Decide whether the agent's result table equals the gold result table.

We compare results, not SQL text. Two different queries can both be right.

Rules:
- row order is ignored, unless the question is marked "ordered"
- column order and column names are ignored
- numbers are rounded to 2 decimals
- rows stay paired: a value may not wander to another row
- lenient mode also accepts extra columns in the prediction (e.g. an id next to a name)
"""
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from itertools import permutations


_MONTH = re.compile(r"^\d{4}-\d{2}$")

def normalize(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), 2)
    if isinstance(value, datetime):
        if (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0):
            return value.date().isoformat()          # a truncated month or day
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if _MONTH.match(text):
        return text + "-01"                          # '2023-07' -> '2023-07-01'
    return text


def _table(rows: list) -> list[tuple]:
    return [tuple(normalize(v) for v in row) for row in rows]


def _same(gold: list[tuple], pred: list[tuple], ordered: bool) -> bool:
    if ordered:
        return gold == pred
    return Counter(gold) == Counter(pred)


def compare(gold_rows: list, pred_rows: list, ordered: bool = False) -> dict:
    """Return {"strict": bool, "lenient": bool}."""
    gold, pred = _table(gold_rows), _table(pred_rows)
    if len(gold) != len(pred):
        return {"strict": False, "lenient": False}
    if not gold:
        return {"strict": True, "lenient": True}

    n_gold, n_pred = len(gold[0]), len(pred[0])
    if n_pred < n_gold:
        return {"strict": False, "lenient": False}

    # A predicted column can stand for a gold column only if it holds the same values.
    gold_cols = [Counter(row[i] for row in gold) for i in range(n_gold)]
    pred_cols = [Counter(row[j] for row in pred) for j in range(n_pred)]
    candidates = [[j for j in range(n_pred) if pred_cols[j] == gold_cols[i]] for i in range(n_gold)]
    if any(not c for c in candidates):
        return {"strict": False, "lenient": False}

    # Try each way of matching gold columns to predicted columns.
    for choice in permutations(range(n_pred), n_gold):
        if any(choice[i] not in candidates[i] for i in range(n_gold)):
            continue
        projected = [tuple(row[j] for j in choice) for row in pred]
        if _same(gold, projected, ordered):
            return {"strict": n_pred == n_gold, "lenient": True}
    return {"strict": False, "lenient": False}