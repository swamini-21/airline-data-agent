"""Airline lakehouse MCP server: read-only tools over the governed gold_serving layer.

Run directly for a quick check:   python server.py   (speaks MCP over stdio)
The LangGraph agent starts it the same way and talks to it through MCP.
"""
from fastmcp import FastMCP

from agent_tools import db
from agent_tools.catalog import JOIN_RULES, METRICS, TABLES
from agent_tools.sql_guard import UnsafeSQLError

mcp = FastMCP(
    "airline-lakehouse",
    instructions="Read-only access to U.S. airline on-time performance data (2004 to Sep 2026). "
                 "Call list_tables first, describe_table before writing SQL, explain_metric for KPI "
                 "definitions, and run_sql to execute one SELECT.",
)


@mcp.tool
def list_tables() -> dict:
    """List the tables you may query, what each one holds, and the join rules. Call this first."""
    return {"tables": TABLES, "join_rules": JOIN_RULES}


@mcp.tool
def describe_table(table: str) -> dict:
    """Return the columns (name, type, description) of one table from list_tables, e.g. 'dim_carrier'."""
    name = table.split(".")[-1].strip().lower()
    try:
        return {"table": name, "columns": db.describe(name)}
    except UnsafeSQLError as e:
        return {"error": str(e)}
    except Exception as e:  # Databricks error: return it so the agent can react
        return {"error": str(e).splitlines()[0][:500]}


@mcp.tool
def explain_metric(metric: str) -> dict:
    """Return the official definition, SQL formula and caveats for a KPI such as 'on_time_arr_pct'.
    Call with metric='all' to list every metric."""
    key = metric.strip().lower()
    if key == "all":
        return {"metrics": {k: v[0] for k, v in METRICS.items()}}
    if key not in METRICS:
        return {"error": f"Unknown metric '{metric}'. Known: {sorted(METRICS)}"}
    meaning, formula, caveat = METRICS[key]
    return {"metric": key, "meaning": meaning, "formula": formula, "caveat": caveat}


@mcp.tool
def my_access() -> dict:
    """Return the current user's data access scope (analyst = all carriers; partner = one
    carrier, tail numbers masked). Call this when a question involves other airlines or tail
    numbers, or when results show fewer carriers than expected."""
    try:
        return db.my_access()
    except Exception as e:
        return {"error": str(e).splitlines()[0][:300]}


@mcp.tool
def run_sql(query: str) -> dict:
    """Run ONE read-only SELECT on airline_analytics.gold_serving tables. The query is checked
    first (no writes, allowlisted tables only, max 200 rows, 60s timeout). If status is 'blocked'
    or 'error', read the message, fix the SQL and try again."""
    return db.run_checked_sql(query)


if __name__ == "__main__":
    mcp.run(show_banner=False)  # stdio transport by default
