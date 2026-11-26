"""Everything the LLM is told: schema, relationships, business rules, examples."""
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.config import REFERENCE_DATE, ROW_LIMIT

SCHEMA_FILE = Path(__file__).with_name("schema.txt")


def load_schema() -> str:
    if not SCHEMA_FILE.exists():
        raise RuntimeError("src/schema.txt is missing. Run: python scripts/build_schema.py")
    return SCHEMA_FILE.read_text(encoding="utf-8")



def compact_schema() -> str:
    """Table and column names only: enough for triage to know what exists, at few tokens."""
    tables = []
    for line in load_schema().splitlines():
        if line.startswith("TABLE "):
            tables.append((line.split()[1], []))
        elif line.startswith("  ") and line.strip() and tables:
            tables[-1][1].append(line.split()[0])
    return "\n".join(f"- {name}: {', '.join(columns)}" for name, columns in tables)

# How the tables connect. The LLM cannot guess this from column names alone.
RELATIONSHIPS = """\
- orders.user_id            -> users.id               (one user, many orders)
- order_items.order_id      -> orders.order_id        (one order, many items)
- order_items.user_id       -> users.id
- order_items.product_id    -> products.id
- order_items.inventory_item_id -> inventory_items.id (exactly one inventory item per sold item)
- inventory_items.product_id -> products.id           (one product, MANY inventory items)
- products.distribution_center_id -> distribution_centers.id
One row in order_items is one unit sold. Its price is order_items.sale_price."""

# One definition per business term, so the same question always means the same thing.
BUSINESS_RULES = f"""\
1. Today is {REFERENCE_DATE}. Never use CURRENT_DATE or NOW(). Write the date as DATE '{REFERENCE_DATE}'.
      Data for today ends before DATE '{REFERENCE_DATE}' + INTERVAL '1 day'. End a date range with <
   that value, never with <= DATE '{REFERENCE_DATE}' (that silently drops today).
   "Last month" = the full calendar month before the month of today.
   "Last N months" = the N full calendar months before the month of today.
   "Last N days" = the N days up to and including today.
2. Revenue (also "sales") = SUM(order_items.sale_price). Leave out items whose order_items.status is
   'Cancelled' or 'Returned', unless the user asks about cancellations or returns.
   "Completed revenue" or "delivered revenue" = only items with status 'Complete'.
   "Gross revenue" or "bookings" = all statuses.
3. Unless the user names another date, filter by the order date: order_items.created_at
   for revenue and units, orders.created_at for order counts.
4. Units sold = number of rows in order_items (same status rule as revenue).
5. Join order_items to inventory_items ONLY on order_items.inventory_item_id = inventory_items.id.
   Never join them on product_id. That multiplies rows and inflates every total.
6. Cost of a sold item = inventory_items.cost. Profit = sale_price - cost.
7. Average order value = revenue per order, averaged over orders. Aggregate per order first.
8. A customer is a row in users. Count customers with COUNT(DISTINCT ...).
9. Round money to 2 decimals. Give every output column a clear name.
10. Some countries have two spellings. Germany = country IN ('Germany', 'Deutschland').
    Spain = country IN ('Spain', 'España'). Brazil is stored as 'Brasil'.
11. When the user's word matches several categories, use all of them:
    socks = 'Socks' and 'Socks & Hosiery', suits = 'Suits' and 'Suits & Sport Coats',
    pants = 'Pants' and 'Pants & Capris'.
12. Group products by products.id and products.name, and customers by users.id, never by
    name or email alone. Names and emails are not unique, so grouping by them merges people.
    name or email alone. Names and emails are not unique, so grouping by them merges people.
13. An order's status is orders.status. "Returned orders" or "cancelled orders" means orders whose
    orders.status has that value."""

SYSTEM_SQL = """\
You write PostgreSQL queries for a business analyst.

Return exactly one SELECT statement and nothing else. No explanation, no markdown fences.
Use only the tables and columns below. Return at most {row_limit} rows.

DATABASE SCHEMA
{schema}

RELATIONSHIPS
{relationships}

BUSINESS RULES
{rules}"""

_LAST_MONTH = (
    f"oi.created_at >= date_trunc('month', DATE '{REFERENCE_DATE}') - INTERVAL '1 month'\n"
    f"  AND oi.created_at <  date_trunc('month', DATE '{REFERENCE_DATE}')"
)

# Question -> SQL pairs shown to the LLM as examples. Each one teaches one pattern.
# Never copy a question from eval/questions.json into this list.
FEW_SHOT = [
    (
        "What were last month's top 5 products by revenue?",
        "SELECT p.id AS product_id, p.name AS product,\n"
        "       ROUND(SUM(oi.sale_price)::numeric, 2) AS revenue\n"
        "FROM order_items oi\n"
        "JOIN products p ON p.id = oi.product_id\n"
        f"WHERE {_LAST_MONTH}\n"
        "  AND oi.status NOT IN ('Cancelled', 'Returned')\n"
        "GROUP BY p.id, p.name\n"
        "ORDER BY revenue DESC\n"
        "LIMIT 5",
    ),
    (
        "How many orders were placed in 2023?",
        "SELECT COUNT(*) AS orders_placed\n"
        "FROM orders\n"
        "WHERE created_at >= DATE '2023-01-01' AND created_at < DATE '2024-01-01'",
    ),
    (
        "What is the average order value?",
        "SELECT ROUND(AVG(order_total)::numeric, 2) AS average_order_value\n"
        "FROM (\n"
        "  SELECT order_id, SUM(sale_price) AS order_total\n"
        "  FROM order_items\n"
        "  WHERE status NOT IN ('Cancelled', 'Returned')\n"
        "  GROUP BY order_id\n"
        ") per_order",
    ),
    (
        "Which 5 brands made the most profit?",
        "SELECT ii.product_brand AS brand,\n"
        "       ROUND(SUM(oi.sale_price - ii.cost)::numeric, 2) AS profit\n"
        "FROM order_items oi\n"
        "JOIN inventory_items ii ON ii.id = oi.inventory_item_id\n"
        "WHERE oi.status NOT IN ('Cancelled', 'Returned')\n"
        "GROUP BY ii.product_brand\n"
        "ORDER BY profit DESC\n"
        "LIMIT 5",
    ),
    (
        "Show monthly revenue for 2023.",
        "SELECT to_char(date_trunc('month', created_at), 'YYYY-MM') AS month,\n"
        "       ROUND(SUM(sale_price)::numeric, 2) AS revenue\n"
        "FROM order_items\n"
        "WHERE created_at >= DATE '2023-01-01' AND created_at < DATE '2024-01-01'\n"
        "  AND status NOT IN ('Cancelled', 'Returned')\n"
        "GROUP BY 1\n"
        "ORDER BY 1",
    ),
    (
        "How many customers from each country have placed an order?",
        "SELECT u.country, COUNT(DISTINCT u.id) AS customers\n"
        "FROM users u\n"
        "JOIN orders o ON o.user_id = u.id\n"
        "GROUP BY u.country\n"
        "ORDER BY customers DESC",
    ),
]

SYSTEM_TRIAGE = """\
You are the first step of a data assistant for an online clothing shop.
Decide whether a question can be answered with SQL right away.

Tables and their columns:
{columns}
One row in order_items is one unit sold, with sale_price and status.
Orders and items carry four dates: created (placed), shipped, delivered, returned.

Fixed definitions (these are NOT ambiguous):
{rules}

Reply with one JSON object and nothing else:
{{"status": "clear" | "ambiguous" | "out_of_scope", "message": "..."}}

- "ambiguous": two readings would give different numbers and the definitions above do not
  settle it. Typical cases:
  a) a time period next to shipping, delivery, completion or returns, with no hint which
     date counts ("returns last month": ordered last month, or returned last month?)
  b) "best", "top", "worst" or "most popular" with no measure (revenue, units or profit?)
  c) a vague word with no definition ("recent", "big customers", "loyal")
  message = one short question that names the options.
- "out_of_scope": no table or column listed above can answer it, or it asks to change or
  delete data, or it is not a data question. message = one sentence saying why.
- "clear": everything else. message = "".

Prefer "clear" when the fixed definitions settle the question."""

SYSTEM_ANSWER = """\
You report query results to a manager.
Answer the question in one to three plain sentences using only the result rows.
State the key numbers and the exact date range the query covered.
Describe a trend only as far as the numbers show it; mention clear dips.
If the query left out cancelled and returned items, or assumed a
date field, say so in a short final sentence. Do not mention SQL. Do not invent numbers.
If there are no rows, say that no matching data was found."""


def triage_messages(question: str) -> list:
    return [
        SystemMessage(SYSTEM_TRIAGE.format(columns=compact_schema(), rules=BUSINESS_RULES)),
        HumanMessage(question),
    ]


def sql_messages(question: str) -> list:
    system = SYSTEM_SQL.format(
        row_limit=ROW_LIMIT,
        schema=load_schema(),
        relationships=RELATIONSHIPS,
        rules=BUSINESS_RULES,
    )
    messages = [SystemMessage(system)]
    for example_question, example_sql in FEW_SHOT:
        messages.append(HumanMessage(example_question))
        messages.append(AIMessage(example_sql))
    messages.append(HumanMessage(question))
    return messages


def fix_messages(question: str, bad_sql: str, error: str) -> list:
    messages = sql_messages(question)
    messages.append(AIMessage(bad_sql))
    messages.append(
        HumanMessage(
            "That query failed with this error:\n"
            f"{error}\n\n"
            "Write a corrected query for the same question. Return only the SQL."
        )
    )
    return messages


def answer_messages(question: str, sql: str, columns: list, rows: list) -> list:
    preview = "\n".join(str(tuple(r)) for r in rows[:20]) or "(no rows)"
    return [
        SystemMessage(SYSTEM_ANSWER),
        HumanMessage(
            f"Question: {question}\n\nSQL used:\n{sql}\n\n"
            f"Columns: {columns}\nRows ({len(rows)} total, first 20 shown):\n{preview}"
        ),
    ]