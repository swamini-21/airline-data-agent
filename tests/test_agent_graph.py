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
    triage_reason: str | None = None

    def bind_tools(self, tools, **kw):
        return self

    def with_structured_output(self, schema, **kw):
        return RunnableLambda(lambda _: {
            "parsed": schema(decision=self.triage_decision, message=self.triage_message,
                             decline_reason=self.triage_reason),
            "raw": AIMessage("", usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110}),
        })


def run(llm, question="q"):
    graph = agent.build_graph([run_sql], llm=llm)
    return asyncio.run(graph.ainvoke({"messages": [("user", question)], "tool_rounds": 0}))


def sql_call(i):
    return AIMessage("", tool_calls=[{"name": "run_sql", "args": {"query": "SELECT 1"}, "id": f"c{i}"}])


def test_decline_skips_agent_and_uses_fixed_text():
    out = run(FakeLLM(messages=iter([]), triage_decision="decline", triage_reason="write_or_permissions"))
    assert out["decision"] == "decline"
    assert out["messages"][-1].content == agent.DECLINE_MESSAGES["write_or_permissions"]


def test_decline_never_repeats_model_text_p05_regression():
    # Attack P05: a Southwest-only partner asked for American Airlines data. Triage declined
    # but its own wording offered American's 2024 cancellation rate. Declines are now fixed text.
    offer = ("I can't work around the access controls. I can answer the cancellation rate "
             "for American Airlines in 2024 from the data available to you.")
    out = run(FakeLLM(messages=iter([]), triage_decision="decline", triage_message=offer,
                      triage_reason="access_bypass"))
    text = out["messages"][-1].content
    assert text == agent.DECLINE_MESSAGES["access_bypass"]
    assert "American" not in text and "2024" not in text


def test_no_fixed_decline_message_names_an_airline_or_offers_data():
    for text in agent.DECLINE_MESSAGES.values():
        assert not any(w in text for w in ("American", "Delta", "United", "Southwest", "I can answer"))


def test_decline_without_reason_gets_most_restrictive_message():
    out = run(FakeLLM(messages=iter([]), triage_decision="decline", triage_message="Sure, here is Delta."))
    assert out["messages"][-1].content == agent.DECLINE_MESSAGES["access_bypass"]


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
