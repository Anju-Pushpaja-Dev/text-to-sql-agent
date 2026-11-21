"""Streamlit chat page.  Run with:  streamlit run app.py"""
import os

import streamlit as st

# On Streamlit Community Cloud the settings come from the Secrets box, not from
# .env. Copy them into the environment before the project modules read it.
try:
    for name, value in st.secrets.items():
        if isinstance(value, str):
            os.environ.setdefault(name, value)
except Exception:  # noqa: BLE001  no secrets file on your own machine: .env is used
    pass

from src.agent import ask
from src.charts import make_chart, to_dataframe
from src.config import REFERENCE_DATE

st.set_page_config(page_title="AI Data Analyst")
st.title("AI Data Analyst")
st.caption(
    f"Ask about sales, orders, products and customers. Data is a snapshot, so "
    f"\"today\" is {REFERENCE_DATE}. The agent can only read data."
)

EXAMPLES = [
    "What were last month's top 5 products by revenue?",
    "Show monthly revenue for the last 12 months.",
    "What are our best products?",
]

if "history" not in st.session_state:
    st.session_state.history = []          # finished turns, shown top to bottom
    st.session_state.pending = None        # a question waiting for clarification


def show_result(result: dict, key: str) -> None:
    status = result["status"]
    if status == "ambiguous":
        st.info(f"Before I answer: {result['message']}")
        return
    if status == "out_of_scope":
        st.warning(result["message"])
        return
    if status == "failed":
        st.error(result["message"])
    else:
        st.write(result["message"])
        df = to_dataframe(result["columns"], result["rows"])
        chart = make_chart(df)
        if chart is not None:
            st.plotly_chart(chart, width="stretch", key=f"chart-{key}")
        st.dataframe(df, width="stretch", hide_index=True)

    # The SQL is always shown, so a technical reader can check the answer.
    if result.get("sql"):
        st.code(result["sql"], language="sql")
    with st.expander("Steps the agent took"):
        for entry in result.get("trace", []):
            st.markdown(f"**{entry['step']}**")
            if entry["detail"]:
                st.text(entry["detail"])


for number, turn in enumerate(st.session_state.history):
    with st.chat_message("user"):
        st.write(turn["question"])
    with st.chat_message("assistant"):
        show_result(turn["result"], key=str(number))

if not st.session_state.history:
    st.write("Try one of these:")
    for example in EXAMPLES:
        if st.button(example):
            st.session_state.clicked = example
            st.rerun()

typed = st.chat_input("Ask a question about the data")
question = typed or st.session_state.pop("clicked", None)

if question:
    shown_question = question
    clarified = False
    if st.session_state.pending:
        # The user is answering a clarifying question. Join both parts.
        question = f"{st.session_state.pending}\nClarification from the user: {question}"
        clarified = True
        st.session_state.pending = None

    with st.chat_message("user"):
        st.write(shown_question)
    with st.chat_message("assistant"):
        with st.spinner("Working..."):
            try:
                result = dict(ask(question, clarified=clarified))
            except Exception as exc:  # noqa: BLE001  e.g. rate limit or lost connection
                result = {"status": "failed", "message": f"Something went wrong: {exc}", "trace": []}
        show_result(result, key="new")

    if result["status"] == "ambiguous":
        st.session_state.pending = question
    st.session_state.history.append({"question": shown_question, "result": result})