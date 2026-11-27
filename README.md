# AI Data Analyst Agent

Ask a business question in plain English. The agent writes SQL, checks it, runs it on a
read-only database user and answers with a short summary, a table and a chart. The SQL is
shown next to every answer, so anyone can verify the number.

When a question is ambiguous ("Who are our most valuable customers?"), the agent asks a
clarifying question instead of guessing.

## Results

Measured on **40 held-out business questions** that were not used to tune the prompt.
The prompt and the test set were frozen at git tag `eval-v1` before the first test run.

| Setting | Execution accuracy | Strict (no extra columns) |
| --- | --- | --- |
| With self-correction (max 2 attempts) | **95.0%** (38/40) | 87.5% (35/40) |
| Without self-correction | _pending_ | _pending_ |

| Category | Correct |
| --- | --- |
| Easy | 7/8 |
| Medium | 12/12 |
| Hard | 8/8 |
| Trap (a plausible query gives a wrong number) | 5/5 |
| Ambiguous (the agent must ask back) | 4/5 |
| Out of scope (the agent must decline) | 2/2 |

Self-correction was triggered on 3 hard questions, and all 3 were answered correctly after
the retry.

Model: `openai/gpt-oss-120b` via Groq. Dataset: theLook eCommerce (6 tables, about
180,000 order items).

**How a question is scored.** Each test question has a gold query. Both queries run, and
their result tables are compared. Row and column order are ignored, numbers are rounded to
2 decimals and rows must stay paired. "Strict" also requires the same number of columns;
the headline figure accepts an extra column, such as a product id next to its name.

### Error analysis

- **"How many customers came to us through search?"** The agent counted only search users
  who had placed an order, while the project defines a customer as any registered user.
  Both definitions are common in practice, which is why the business rules state one
  explicitly.
- **"Show me revenue for our main categories."** The test expects a clarifying question
  about what "main" means. The agent instead returned revenue for all categories, sorted
  from highest to lowest.

## Data findings

Several queries that looked correct returned wrong numbers. Each finding became a business
rule in the prompt and a trap question in the test set.

| Finding | Effect of the naive query |
| --- | --- |
| Product names are not unique (three products share one North Face jacket name) | Grouping by name merged them: one jacket showed 2,709 instead of 1,806 and was ranked first for December 2023 |
| Emails are not unique: 100,000 customers share 84,011 emails | Grouping customers by email merges different people |
| Suits are split across `Suits` and `Suits & Sport Coats` | Filtering on `Suits` alone reports 39,424 instead of 271,544 for 2023 |
| `created_at <= DATE '2024-01-17'` means midnight at the start of that day | Every sale on the last day is dropped |
| Joining `inventory_items` on `product_id` instead of the item id | Every total is multiplied by the number of stock items per product |
| Germany and Spain each have a second spelling (`Deutschland`, `España`) | A filter on one spelling misses the other |

## How it works

```mermaid
flowchart LR
    Q[Question] --> T{Triage}
    T -- ambiguous --> C[Ask a clarifying question]
    T -- out of scope --> R[Decline]
    T -- clear --> G[Generate SQL]
    G --> V{Validate}
    V -- rejected --> F[Correct, max 2]
    V -- ok --> E{Run as read-only user}
    E -- error --> F
    F --> G
    E -- ok --> A[Answer, table, chart, SQL]
```

- **Schema grounding.** Every prompt contains each table and column, the allowed values of
  short text columns (`src/schema.txt`), how the tables join and 13 business rules that
  define terms like "revenue", "last month" and "customer".
- **Few-shot prompting.** Six question and SQL pairs show the date, join and aggregation
  patterns.
- **Triage.** A first LLM call sorts each question into clear, ambiguous or out of scope,
  using the column list and the business rules.
- **Fixed steps.** The flow is a LangGraph graph with a fixed order. The LLM writes text;
  Python decides what runs next, so validation always happens before execution and
  corrections are capped at two.
- **Self-correction.** A validation or database error goes back to the LLM together with
  its query. A database outage stops the question instead, so it is never scored as a
  wrong answer.

## Safety: three independent layers

| Layer | Where | What it stops |
| --- | --- | --- |
| SQL validator (sqlglot) | `src/validator.py` | Anything that is not one SELECT on known tables, including writes hidden in a `WITH` clause, `SELECT INTO`, `FOR UPDATE` and functions like `pg_sleep`. Adds a row limit |
| Read-only transaction and timeout | `src/db.py` | Writes and long-running queries |
| Database role with SELECT rights only | `sql/01_readonly_role.sql` | Every write, even if both layers above fail |

`scripts/check_readonly.py` connects as the agent's user, switches the session back to
read-write, then tries INSERT, UPDATE, DELETE, DROP, CREATE and TRUNCATE. Postgres
refuses all six.

## Run it yourself

You need Python 3.11+, a free [Neon](https://neon.com/) Postgres database, a free
[Groq](https://console.groq.com/) API key and the
[theLook eCommerce CSVs](https://www.kaggle.com/datasets/mustafakeser4/looker-ecommerce-bigquery-dataset)
in a `data/` folder.

```bash
git clone https://github.com/Anju-Pushpaja-Dev/text-to-sql-agent.git
cd text-to-sql-agent
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cp .env.example .env               # fill in your keys and DATABASE_URL_ADMIN

python scripts/load_data.py        # loads 6 tables, prints the REFERENCE_DATE for .env
# run sql/01_readonly_role.sql in the Neon SQL Editor, then set DATABASE_URL_READONLY
python scripts/check_readonly.py   # proves the agent's user cannot write
python scripts/build_schema.py     # writes src/schema.txt
python -m pytest -q                # 50 tests, no API key needed

streamlit run app.py               # the chat page
python eval/run_eval.py --split test --runs 3
```

## Project layout

```text
app.py                  Streamlit chat page
src/agent.py            LangGraph graph: triage, generate, validate, execute, answer
src/prompts.py          schema grounding, business rules, few-shot examples
src/validator.py        SQL safety checks with sqlglot
src/db.py               read-only database access
src/llm.py              creates the LLM; provider and model come from .env
eval/questions.json     14 dev questions for tuning, 40 test questions for reporting
eval/run_eval.py        accuracy measurement over one or more runs
eval/scorer.py          result-table comparison
eval/show_gold.py       prints every gold result and flags ties at a LIMIT cut-off
eval/final/             the result files behind the numbers above
tests/                  50 automated tests
```

## Limitations

- The data is a synthetic snapshot ending on 17 January 2024, which the agent treats as
  "today".
- The test set has 40 questions, so each question is worth 2.5 percentage points.
- Every gold query was checked against the data, including ties at a LIMIT cut-off and
  whether each trap question changes the result.
- Comparing numbers at 2 decimals can treat two slightly different approaches as equal.
- A query can run and still answer a slightly different question. Showing the SQL next to
  every answer lets the reader check it.
- Results are capped at 200 rows.

## License

MIT