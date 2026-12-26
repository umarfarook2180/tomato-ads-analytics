"""AI analyst chat page (calls the same `ask()` function that powers POST /api/ask)."""
from __future__ import annotations

import plotly.express as px
import streamlit as st

from agent.text_to_sql import ask
from dashboards.common import INDIGO, callout, page_header

EXAMPLES = [
    "Which city has the highest incremental ROAS?",
    "What was our total ad spend last month?",
    "Which campaigns have the lowest conversion rate?",
    "Why did GMV decrease in Week 21?",
    "Are Boost ads generating incremental orders?",
    "Which cuisine converts clicks to orders best?",
    "Show me weekly GMV for Kolkata",
    "Update the daily budget of CMP0001 to 5000",
]


def _chart(res):
    t, ch = res.table, res.chart
    if ch is None:
        return
    data = ch.get("data")
    if data is None:
        data = t
    if data is None or ch["x"] not in data.columns or ch["y"] not in data.columns or len(data) < 2:
        return
    data = data.head(25)
    if ch["type"] == "line":
        fig = px.line(data, x=ch["x"], y=ch["y"], markers=True, title=ch.get("title"))
    elif data[ch["x"]].astype(str).str.len().max() > 14:       # long labels read better on a horizontal bar chart
        fig = px.bar(data.iloc[::-1], x=ch["y"], y=ch["x"], orientation="h", title=ch.get("title"), color_discrete_sequence=[INDIGO])
    else:
        fig = px.bar(data, x=ch["x"], y=ch["y"], title=ch.get("title"), color_discrete_sequence=[INDIGO])
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=50, b=10))
    st.plotly_chart(fig, use_container_width=True)


def _show(res, key: str) -> None:
    tone = {"refused": "bad", "error": "bad", "clarify": "warn", "unavailable": "warn"}.get(res.status, "")
    st.markdown(f'<div class="callout {tone}">{res.text}</div>', unsafe_allow_html=True)
    if res.value is not None and res.status == "answered":
        v = res.value
        shown = f"{v:,.4f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)
        st.markdown(f"**Headline value:** `{shown}`")
    _chart(res)
    if res.table is not None and len(res.table):
        with st.expander("Result table"):
            st.dataframe(res.table.head(100), hide_index=True, use_container_width=True)
    if res.sql:
        with st.expander("SQL that ran (read-only, validated)"):
            st.code(res.sql, language="sql")


def render() -> None:
    page_header("AI analyst", "Ask in plain English. Questions become read-only SQL on the semantic layer; every answer shows the number, the SQL and a chart.")
    if "chat" not in st.session_state:
        st.session_state.chat = []
    cols = st.columns(4)
    for i, ex in enumerate(EXAMPLES):
        if cols[i % 4].button(ex, key=f"ex{i}", use_container_width=True):
            st.session_state.pending = ex
    for i, m in enumerate(st.session_state.chat):
        with st.chat_message(m["role"]):
            if m["role"] == "user":
                st.write(m["content"])
            else:
                _show(m["res"], f"h{i}")
    prompt = st.chat_input("Ask about GMV, spend, CTR, conversion, ROAS, incrementality, week 21 ...")
    prompt = prompt or st.session_state.pop("pending", None)
    if prompt:
        st.session_state.chat.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.write(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Planning the query and running it read-only..."):
                res = ask(prompt)
            _show(res, "new")
        st.session_state.chat.append({"role": "assistant", "res": res})
    with st.expander("Safety and accuracy"):
        st.markdown("""
- **Read-only by construction:** SQL is parsed with a real SQL parser (sqlglot); only a single `SELECT` over approved tables is allowed. `INSERT/UPDATE/DELETE/DROP/ALTER/CREATE`, file readers (`read_csv`), table functions and unknown tables are rejected before execution. The DuckDB connection is also opened read-only with external access disabled, results are capped at 1,000 rows and queries time out after 15 s.
- **Doesn't guess:** vague questions get a clarifying question; metrics/periods the dataset doesn't contain get an explicit "not available".
- **Semantic layer:** metric definitions live in `agent/semantic_layer.yaml` so the chat, dashboards and report use identical numbers.
- **Accuracy:** see `docs/accuracy_evaluation.md` (20 test questions with expected vs actual).
""")
