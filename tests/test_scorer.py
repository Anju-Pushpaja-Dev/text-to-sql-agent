from datetime import date, datetime, timezone
from decimal import Decimal

from eval.scorer import compare


def test_identical_tables_match():
    assert compare([("a", 1), ("b", 2)], [("a", 1), ("b", 2)]) == {"strict": True, "lenient": True}


def test_row_order_is_ignored():
    assert compare([("a", 1), ("b", 2)], [("b", 2), ("a", 1)])["strict"]


def test_row_order_matters_when_ordered():
    assert not compare([("a", 1), ("b", 2)], [("b", 2), ("a", 1)], ordered=True)["lenient"]


def test_column_order_is_ignored():
    assert compare([("a", 1), ("b", 2)], [(1, "a"), (2, "b")])["strict"]


def test_numbers_are_rounded():
    assert compare([(Decimal("10.50"),)], [(10.499999,)])["strict"]


def test_wrong_number_fails():
    assert not compare([("a", 100.0)], [("a", 300.0)])["lenient"]


def test_rows_stay_paired():
    # Same values per column, but attached to the wrong labels.
    assert not compare([("a", 1), ("b", 2)], [("a", 2), ("b", 1)])["lenient"]


def test_extra_column_is_lenient_only():
    assert compare([("a", 1)], [(7, "a", 1)]) == {"strict": False, "lenient": True}


def test_missing_column_fails():
    assert not compare([("a", 1)], [("a",)])["lenient"]


def test_different_row_count_fails():
    assert not compare([("a", 1)], [("a", 1), ("b", 2)])["lenient"]


def test_two_empty_results_match():
    assert compare([], [])["strict"]


def test_month_label_matches_truncated_timestamp():
    month_start = datetime(2023, 7, 1, tzinfo=timezone.utc)
    assert compare([("2023-07", 5)], [(month_start, 5)])["strict"]


def test_month_label_matches_date():
    assert compare([("2023-07", 5)], [(date(2023, 7, 1), 5)])["strict"]