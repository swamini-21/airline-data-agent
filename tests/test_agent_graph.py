"""Graph wiring tests with a scripted fake LLM and fake tools (no API calls, no Databricks)."""
import asyncio

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool

import agent


@tool
def run_sql(query: str) -> dict:
    """fake run_sql"""
    return {"status": "ok", "rows": [[0.0599]]}


class FakeLLM(GenericFakeChatModel):
    """Replies come from a script; triage decision is fixed per test."""
    triage_decision: str = "answer"
    triage_message: str = ""

    def bind_tools(self, tools, **kw):
        return self

    def with_structured_output(self, schema, **kw):
        return RunnableLambda(lambda _: {
            "parsed": schema(decision=self.triage_decision, message=self.triage_message),
            "raw": AIMessage("", usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110}),
        })


def run(llm, question="q"):
    graph = agent.build_graph([run_sql], llm=llm)
    return asyncio.run(graph.ainvoke({"messages": [("user", question)], "tool_rounds": 0}))


def sql_call(i):
    return AIMessage("", tool_calls=[{"name": "run_sql", "args": {"query": "SELECT 1"}, "id": f"c{i}"}])


def test_decline_skips_agent():
    out = run(FakeLLM(messages=iter([]), triage_decision="decline", triage_message="Can't change data."))
    assert out["decision"] == "decline"
    assert out["messages"][-1].content == "Can't change data."


def test_clarify_returns_question():
    out = run(FakeLLM(messages=iter([]), triage_decision="clarify", triage_message="Which metric?"))
    assert out["messages"][-1].content == "Which metric?"


def test_tool_loop_then_answer():
    llm = FakeLLM(messages=iter([sql_call(1), AIMessage("Cancellation rate was 5.99%.")]))
    out = run(llm)
    assert out["messages"][-1].content == "Cancellation rate was 5.99%."
    assert out["tool_rounds"] == 1
    assert agent.summarize_run(out["messages"])["sql_attempts"] == 1


def test_step_limit_stops_without_a_number():
    llm = FakeLLM(messages=iter([sql_call(i) for i in range(50)]))
    out = run(llm)
    assert out["tool_rounds"] == agent.MAX_TOOL_ROUNDS
    assert "step limit" in out["messages"][-1].content


def test_triage_tokens_are_counted_and_text_is_clean():
    out = run(FakeLLM(messages=iter([]), triage_decision="decline", triage_message="No."))
    assert agent.summarize_run(out["messages"], out["triage_tokens"])["input_tokens"] == 100
    msg = AIMessage([{"type": "thinking", "thinking": "", "signature": "x"}, {"type": "text", "text": "Hi"}])
    assert agent.final_text(msg) == "Hi"
