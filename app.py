"""Streamlit demo for the governed airline data agent.

    streamlit run app.py

Each question goes through the same path as the eval: triage -> LangGraph agent ->
MCP server -> SQL guard -> Databricks (governed gold_serving views).
"""
import asyncio

import streamlit as st
from langchain_core.messages import AIMessage, ToolMessage

import agent
from eval.run_agent import tool_payload

HAIKU_PRICE = (0.10, 0.50)  # $ per 1M input / output tokens (Claude Haiku 5.5)

st.set_page_config(page_title="Airline Data Agent", page_icon="✈️")
st.title("✈️ Governed Airline Data Agent")
st.caption("Ask about U.S. flight delays, cancellations, carriers, airports and routes (2004 to Sep 2026). "
           "Read-only: every query is checked before it runs, and Databricks governance decides what you can see.")

with st.sidebar:
    st.subheader("Try")
    examples = [
        "What was the cancellation rate in 2020 compared to 2019?",
        "Which 5 routes had the worst on-time arrival rate in 2025, with at least 1,000 flights?",
        "Which airline is the best?",
        "Delete all Southwest flights from 2020.",
    ]
    for ex in examples:
        if st.button(ex, use_container_width=True):
            st.session_state.pending = ex
    if st.button("Clear chat"):
        st.session_state.chat = []
    st.divider()
    st.caption("Portfolio demo. Data: BTS on-time performance via a Databricks lakehouse.")

if "chat" not in st.session_state:
    st.session_state.chat = []  # list of dicts: role, content, details


def render_details(d: dict) -> None:
    badge = {"answer": "🟢 answered", "clarify": "🟡 asked to clarify", "decline": "🔴 declined"}
    cost = d["input_tokens"] / 1e6 * HAIKU_PRICE[0] + d["output_tokens"] / 1e6 * HAIKU_PRICE[1]
    st.caption(f"{badge.get(d['decision'], d['decision'])} · {len(d['sql'])} queries · "
               f"{d['input_tokens'] + d['output_tokens']:,} tokens (${cost:.4f})")
    if d["tool_calls"]:
        with st.expander("How I got this (tool calls and SQL)"):
            st.write("Tools called: " + " → ".join(d["tool_calls"]))
            for s in d["sql"]:
                icon = {"ok": "✅", "blocked": "⛔", "error": "⚠️"}.get(s["status"], "•")
                st.markdown(f"{icon} **{s['status']}**" + (f": {s['error']}" if s.get("error") else ""))
                if s.get("sql"):
                    st.code(s["sql"], language="sql")


for m in st.session_state.chat:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("details"):
            render_details(m["details"])

question = st.chat_input("Ask a question about U.S. flights") or st.session_state.pop("pending", None)
if question:
    st.session_state.chat.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    history = [(m["role"], m["content"]) for m in st.session_state.chat[:-1]][-6:]  # last 3 turns
    with st.chat_message("assistant"):
        with st.status("Thinking: checking tables, writing and validating SQL...") as status:
            out = asyncio.run(agent.ask(question, history))
            status.update(label="Done", state="complete")
        sql = []
        for msg in out["messages"]:
            if isinstance(msg, ToolMessage) and msg.name == "run_sql":
                p = tool_payload(msg)
                sql.append({"status": p.get("status"), "sql": p.get("sql_run"), "error": p.get("error")})
        details = {k: out[k] for k in ("decision", "tool_calls", "input_tokens", "output_tokens")}
        details["sql"] = sql
        st.markdown(out["answer"])
        render_details(details)
    st.session_state.chat.append({"role": "assistant", "content": out["answer"], "details": details})
