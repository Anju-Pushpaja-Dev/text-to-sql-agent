"""The agent as a LangGraph graph.

    triage -> generate -> validate -> execute -> answer
                 ^            |           |
                 +---- fix (at most MAX_CORRECTIONS times) ----> give_up

Each box is a plain Python function that reads the state and returns the fields
it changed. The order of steps is fixed in code. The LLM never decides it.
"""
import json
import operator
import re
from functools import lru_cache
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from src import db, llm, prompts
from src.config import MAX_CORRECTIONS
from src.validator import ValidationError, validate


class AgentState(TypedDict, total=False):
    # input
    question: str
    clarified: bool          # True when the user already answered a clarifying question
    summarize: bool          # False in evaluation runs, to save LLM calls
    max_corrections: int
    # working fields
    sql: str
    error: str
    corrections: int
    # output
    status: str              # answered | ambiguous | out_of_scope | failed
    message: str             # answer text, clarifying question or refusal
    columns: list
    rows: list
    trace: Annotated[list, operator.add]   # one entry per step, shown in the UI


def _parse_triage(reply: str) -> dict:
    """Read the JSON the triage prompt asks for. Fall back to 'clear' if it is broken."""
    match = re.search(r"\{.*\}", reply, flags=re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    status = data.get("status")
    if status not in ("clear", "ambiguous", "out_of_scope"):
        status = "clear"
    return {"status": status, "message": str(data.get("message", ""))}


def triage(state: AgentState) -> dict:
    if state.get("clarified"):
        return {"status": "clear", "trace": [{"step": "triage", "detail": "skipped (user clarified)"}]}
    result = _parse_triage(llm.call_llm(prompts.triage_messages(state["question"])))
    return {
        "status": result["status"],
        "message": result["message"],
        "trace": [{"step": "triage", "detail": result["status"]}],
    }


def generate(state: AgentState) -> dict:
    if state.get("error"):
        # A previous attempt failed. Show the LLM its query and the error.
        messages = prompts.fix_messages(state["question"], state["sql"], state["error"])
        corrections = state.get("corrections", 0) + 1
        step = f"correction {corrections}"
    else:
        messages = prompts.sql_messages(state["question"])
        corrections = state.get("corrections", 0)
        step = "generate"
    sql = llm.call_llm(messages)
    return {"sql": sql, "corrections": corrections, "trace": [{"step": step, "detail": sql}]}


def validate_sql(state: AgentState) -> dict:
    try:
        safe_sql = validate(state["sql"])
    except ValidationError as exc:
        return {"error": f"Validation failed: {exc}",
                "trace": [{"step": "validate", "detail": f"rejected: {exc}"}]}
    return {"sql": safe_sql, "error": "", "trace": [{"step": "validate", "detail": "passed"}]}


def execute(state: AgentState) -> dict:
    try:
        columns, rows = db.run_query(state["sql"])
    except db.DatabaseUnavailable:
        raise  # an outage is not a SQL mistake: stop instead of asking the LLM to fix it
    except Exception as exc:  # noqa: BLE001  any other database error goes back to the LLM
        reason = str(getattr(exc, "orig", exc)).strip()[:500]
        return {"error": f"Database error: {reason}",
                "trace": [{"step": "execute", "detail": f"error: {reason}"}]}
    return {"columns": columns, "rows": rows, "error": "",
            "trace": [{"step": "execute", "detail": f"{len(rows)} row(s)"}]}


def answer(state: AgentState) -> dict:
    if not state.get("summarize", True):
        return {"status": "answered", "message": ""}
    text = llm.call_llm(
        prompts.answer_messages(state["question"], state["sql"], state["columns"], state["rows"])
    )
    return {"status": "answered", "message": text, "trace": [{"step": "answer", "detail": "written"}]}


def give_up(state: AgentState) -> dict:
    return {
        "status": "failed",
        "message": "I could not produce a working query for this question. "
                   f"Last error: {state.get('error', 'unknown')}",
        "trace": [{"step": "give_up", "detail": state.get("error", "")}],
    }


def after_triage(state: AgentState) -> str:
    return "generate" if state["status"] == "clear" else END


def after_check(next_step: str):
    """Build the routing rule used after validate and after execute."""
    def route(state: AgentState) -> str:
        if not state.get("error"):
            return next_step
        if state.get("corrections", 0) < state.get("max_corrections", MAX_CORRECTIONS):
            return "generate"
        return "give_up"
    return route


@lru_cache(maxsize=1)
def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("triage", triage)
    graph.add_node("generate", generate)
    graph.add_node("validate", validate_sql)
    graph.add_node("execute", execute)
    graph.add_node("answer", answer)
    graph.add_node("give_up", give_up)

    graph.add_edge(START, "triage")
    graph.add_conditional_edges("triage", after_triage, ["generate", END])
    graph.add_edge("generate", "validate")
    graph.add_conditional_edges("validate", after_check("execute"), ["execute", "generate", "give_up"])
    graph.add_conditional_edges("execute", after_check("answer"), ["answer", "generate", "give_up"])
    graph.add_edge("answer", END)
    graph.add_edge("give_up", END)
    return graph.compile()


def ask(question: str, clarified: bool = False, summarize: bool = True,
        max_corrections: int = MAX_CORRECTIONS) -> AgentState:
    """Run one question through the graph and return the final state."""
    return build_graph().invoke({
        "question": question,
        "clarified": clarified,
        "summarize": summarize,
        "max_corrections": max_corrections,
        "corrections": 0,
        "error": "",
        "trace": [],
    })


if __name__ == "__main__":
    import sys

    result = ask(" ".join(sys.argv[1:]) or "What were last month's top 5 products by revenue?")
    print("STATUS :", result["status"])
    print("SQL    :", result.get("sql", "-"))
    print("ANSWER :", result.get("message", ""))
    for row in result.get("rows", [])[:10]:
        print("  ", row)