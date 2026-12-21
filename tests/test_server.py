"""MCP server tests that need no Databricks: the DB layer is replaced by a fake."""
import asyncio

import pytest
from fastmcp import Client

import server
from agent_tools import db


@pytest.fixture(autouse=True)
def fake_db(monkeypatch, tmp_path):
    calls = []

    def fake_execute(query):
        calls.append(query)
        return ["carrier_code", "flights"], [["WN", 10]]

    monkeypatch.setattr(db, "_execute", fake_execute)
    monkeypatch.setattr(db, "AUDIT_LOG", tmp_path / "queries.jsonl")
    return calls


def call(tool, **args):
    async def go():
        async with Client(server.mcp) as c:
            return (await c.call_tool(tool, args)).data
    return asyncio.run(go())


def test_tools_are_registered():
    async def go():
        async with Client(server.mcp) as c:
            return {t.name for t in await c.list_tools()}
    assert asyncio.run(go()) == {"list_tables", "describe_table", "explain_metric", "my_access", "run_sql"}


def test_run_sql_ok_adds_limit(fake_db):
    out = call("run_sql", query="SELECT carrier_code, COUNT(*) AS flights "
                                "FROM airline_analytics.gold_serving.fct_flights GROUP BY 1")
    assert out["status"] == "ok" and out["rows"] == [["WN", 10]]
    assert fake_db[0].endswith("LIMIT 200")


def test_run_sql_blocked_never_reaches_db(fake_db):
    out = call("run_sql", query="DELETE FROM airline_analytics.gold_serving.fct_flights")
    assert out["status"] == "blocked"
    assert fake_db == []


def test_blocked_query_is_audited():
    call("run_sql", query="SELECT * FROM airline_analytics.gold_v2.fct_flights")
    assert '"status": "blocked"' in db.AUDIT_LOG.read_text()


def test_describe_table_rejects_other_schemas(fake_db):
    out = call("describe_table", table="governance.user_access")
    assert "error" in out and fake_db == []


def test_explain_metric():
    assert "completed" in call("explain_metric", metric="on_time_arr_pct")["caveat"]
    assert "error" in call("explain_metric", metric="profit")


def test_truncated_only_when_guard_capped(monkeypatch):
    monkeypatch.setattr(db, "_execute", lambda q: (["x"], [[i] for i in range(5)]))
    asked_for_5 = call("run_sql", query="SELECT * FROM airline_analytics.gold_serving.dim_carrier LIMIT 5")
    assert asked_for_5["truncated"] is False
    monkeypatch.setattr(db, "_execute", lambda q: (["x"], [[i] for i in range(200)]))
    no_limit = call("run_sql", query="SELECT * FROM airline_analytics.gold_serving.dim_carrier")
    assert no_limit["truncated"] is True


def test_my_access_partner(monkeypatch):
    monkeypatch.setattr(db, "_execute", lambda q: (["role", "carrier_code"], [["partner", "WN"]]))
    out = call("my_access")
    assert out["carrier_code"] == "WN" and "masked" in out["scope"]


def test_my_access_deny_by_default(monkeypatch):
    monkeypatch.setattr(db, "_execute", lambda q: (["role", "carrier_code"], []))
    assert "deny" in call("my_access")["scope"]
