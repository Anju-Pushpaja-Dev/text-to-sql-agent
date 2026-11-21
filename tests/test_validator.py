"""Run with: python -m pytest -q"""
import pytest

from src.validator import ValidationError, validate

GOOD = [
    "SELECT COUNT(*) FROM orders",
    "select status, count(*) from order_items group by 1 order by 2 desc limit 5",
    "WITH t AS (SELECT order_id, SUM(sale_price) s FROM order_items GROUP BY 1) SELECT AVG(s) FROM t",
    "SELECT name FROM products WHERE name LIKE '%Jeans%'",
    "SELECT id FROM users UNION SELECT user_id FROM orders",
    "```sql\nSELECT COUNT(*) FROM users;\n```",
]

BAD = [
    "DROP TABLE orders",
    "DELETE FROM order_items",
    "UPDATE products SET cost = 0",
    "INSERT INTO users (id) VALUES (1)",
    "TRUNCATE orders",
    "SELECT 1; DROP TABLE orders",
    "WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone",
    "SELECT * INTO copy_of_users FROM users",
    "SELECT * FROM users FOR UPDATE",
    "SELECT pg_sleep(60)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT * FROM pg_catalog.pg_roles",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM secret_table",
    "CREATE TABLE x (id int)",
    "GRANT ALL ON orders TO public",
    "",
    "this is not sql",
]


@pytest.mark.parametrize("sql", GOOD)
def test_good_queries_pass(sql):
    assert validate(sql).upper().startswith(("SELECT", "WITH"))


@pytest.mark.parametrize("sql", BAD)
def test_bad_queries_are_rejected(sql):
    with pytest.raises(ValidationError):
        validate(sql)


def test_limit_is_added():
    assert validate("SELECT * FROM orders", row_limit=200).endswith("LIMIT 200")


def test_high_limit_is_lowered():
    assert validate("SELECT * FROM orders LIMIT 100000", row_limit=200).endswith("LIMIT 200")


def test_small_limit_is_kept():
    assert validate("SELECT * FROM orders LIMIT 5", row_limit=200).endswith("LIMIT 5")