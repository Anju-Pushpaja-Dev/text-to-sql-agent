"""Check LLM-written SQL before it reaches the database.

The rule is simple: one read-only SELECT on known tables, with a row limit.
sqlglot parses the SQL into a tree, so we inspect its structure and not its text.
"""
import sqlglot
from sqlglot import exp

from src.config import ALLOWED_TABLES, ROW_LIMIT

# Node types that change data or settings. They may hide inside a WITH clause,
# so we search the whole tree, not only the top level.
FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Drop, exp.Create,
    exp.Alter, exp.TruncateTable, exp.Copy, exp.Grant, exp.Set, exp.Command,
    exp.Into,   # SELECT ... INTO new_table creates a table
    exp.Lock,   # SELECT ... FOR UPDATE takes row locks
)

# Functions that read files, sleep, change settings or reach other servers.
FORBIDDEN_FUNCTIONS = ("pg_", "lo_", "dblink", "set_config", "current_setting", "query_to_xml")


class ValidationError(Exception):
    """Raised when a query is not allowed. The message goes back to the LLM."""


def clean(sql: str) -> str:
    """Strip markdown fences and a trailing semicolon that LLMs often add."""
    sql = sql.strip()
    if sql.startswith("```"):
        sql = sql.strip("`").strip()
        if sql.lower().startswith("sql"):
            sql = sql[3:]
    return sql.strip().rstrip(";").strip()


def validate(sql: str, row_limit: int = ROW_LIMIT) -> str:
    """Return a safe version of the query, or raise ValidationError."""
    sql = clean(sql)
    if not sql:
        raise ValidationError("The query is empty.")

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.SqlglotError as exc:
        raise ValidationError(f"SQL syntax error: {exc}") from exc

    if len(statements) != 1:
        raise ValidationError("Exactly one statement is allowed.")
    tree = statements[0]

    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise ValidationError("Only SELECT statements are allowed.")

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise ValidationError(f"{node.key.upper()} is not allowed. Only read data.")
        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name.startswith(FORBIDDEN_FUNCTIONS):
                raise ValidationError(f"Function {name}() is not allowed.")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        if table.db or (name not in ALLOWED_TABLES and name not in cte_names):
            shown = f"{table.db}.{table.name}" if table.db else table.name
            raise ValidationError(
                f"Table '{shown}' is not available. Use only: {', '.join(sorted(ALLOWED_TABLES))}."
            )

    # Cap the number of rows. Add a LIMIT if missing, lower it if too high.
    limit = tree.args.get("limit")
    current = None
    if limit is not None and isinstance(limit.expression, exp.Literal):
        try:
            current = int(limit.expression.name)
        except ValueError:
            current = None
    if current is None or current > row_limit:
        tree = tree.limit(row_limit)

    return tree.sql(dialect="postgres", pretty=True)