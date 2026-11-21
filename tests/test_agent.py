"""Tests the graph's routing with a scripted fake LLM and a fake database.

No API key and no database are needed. Run with: python -m pytest -q
"""
import pytest

from src import agent, db, llm, prompts


@pytest.fixture
def fake(monkeypatch):
    """Replace the LLM and the database with scripted stand-ins."""
    replies: list[str] = []
    executed: list[str] = []

    def call_llm(messages):
        return replies.pop(0)

    def run_query(sql, max_rows=200):
        executed.append(sql)
        if "db_is_down" in sql:
            raise db.DatabaseUnavailable("Cannot reach the database")
        if "no_such_column" in sql:
            raise RuntimeError('column "no_such_column" does not exist')
        return ["n"], [(42,)]

    monkeypatch.setattr(llm, "call_llm", call_llm)
    monkeypatch.setattr(db, "run_query", run_query)
    monkeypatch.setattr(prompts, "load_schema", lambda: "TABLE orders\n  order_id bigint")
    return replies, executed


CLEAR = '{"status": "clear", "message": ""}'


def test_happy_path(fake):
    replies, executed = fake
    replies += [CLEAR, "SELECT COUNT(*) AS n FROM orders", "There are 42 orders."]
    result = agent.ask("How many orders?")
    assert result["status"] == "answered"
    assert result["rows"] == [(42,)]
    assert result["corrections"] == 0
    assert executed[0].endswith("LIMIT 200")


def test_database_error_is_corrected(fake):
    replies, _ = fake
    replies += [CLEAR, "SELECT no_such_column FROM orders", "SELECT COUNT(*) AS n FROM orders", "42."]
    result = agent.ask("How many orders?")
    assert result["status"] == "answered"
    assert result["corrections"] == 1


def test_unsafe_sql_never_reaches_the_database(fake):
    replies, executed = fake
    replies += [CLEAR, "DROP TABLE orders", "DELETE FROM orders", "TRUNCATE orders"]
    result = agent.ask("Remove everything")
    assert result["status"] == "failed"
    assert result["corrections"] == 2
    assert executed == []


def test_gives_up_after_two_corrections(fake):
    replies, executed = fake
    replies += [CLEAR] + ["SELECT no_such_column FROM orders"] * 3
    result = agent.ask("How many orders?")
    assert result["status"] == "failed"
    assert len(executed) == 3          # first try + two corrections


def test_no_correction_mode(fake):
    replies, executed = fake
    replies += [CLEAR, "SELECT no_such_column FROM orders"]
    result = agent.ask("How many orders?", max_corrections=0)
    assert result["status"] == "failed"
    assert len(executed) == 1


def test_ambiguous_question_asks_back(fake):
    replies, executed = fake
    replies += ['{"status": "ambiguous", "message": "By revenue or by units sold?"}']
    result = agent.ask("What are our best products?")
    assert result["status"] == "ambiguous"
    assert "revenue" in result["message"]
    assert executed == []


def test_clarified_question_skips_triage(fake):
    replies, _ = fake
    replies += ["SELECT COUNT(*) AS n FROM orders", "42."]
    result = agent.ask("Best products? Clarification: by revenue", clarified=True)
    assert result["status"] == "answered"


def test_out_of_scope_is_refused(fake):
    replies, executed = fake
    replies += ['{"status": "out_of_scope", "message": "I can only read sales data."}']
    result = agent.ask("What is the weather in Erlangen?")
    assert result["status"] == "out_of_scope"
    assert executed == []


def test_eval_mode_skips_the_summary(fake):
    replies, _ = fake
    replies += [CLEAR, "SELECT COUNT(*) AS n FROM orders"]
    result = agent.ask("How many orders?", summarize=False)
    assert result["status"] == "answered"
    assert replies == []


def test_database_outage_stops_without_corrections(fake):
    replies, executed = fake
    replies += [CLEAR, "SELECT 1 AS db_is_down FROM orders"]
    with pytest.raises(db.DatabaseUnavailable):
        agent.ask("How many orders?")
    assert len(executed) == 1          # no correction attempts were made