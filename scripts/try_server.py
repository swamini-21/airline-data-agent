"""Talk to the MCP server the way the agent will: start server.py as a subprocess
over stdio, list its tools, and call each one against real Databricks."""
import asyncio
import json
import sys

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

T = "airline_analytics.gold_serving"


def show(title, data):
    print(f"\n=== {title} ===")
    print(json.dumps(data, indent=2, default=str)[:1200])


async def main():
    transport = StdioTransport(command=sys.executable, args=["server.py"])
    async with Client(transport) as c:
        print("Tools:", [t.name for t in await c.list_tools()])
        show("explain_metric", (await c.call_tool("explain_metric", {"metric": "on_time_arr_pct"})).data)
        show("describe_table", (await c.call_tool("describe_table", {"table": "dim_carrier"})).data)
        show("run_sql (allowed)", (await c.call_tool("run_sql", {"query":
            f"SELECT year, SUM(flight_count) AS flights, "
            f"ROUND(SUM(cancelled_count) / SUM(flight_count), 4) AS cancellation_rate "
            f"FROM {T}.agg_monthly_carrier_performance WHERE year >= 2019 GROUP BY year ORDER BY year"})).data)
        show("run_sql (blocked)", (await c.call_tool("run_sql", {"query":
            "UPDATE airline_analytics.governance.user_access SET role = 'analyst'"})).data)
        show("run_sql (bad column, for self-correction)", (await c.call_tool("run_sql", {"query":
            f"SELECT airline_name FROM {T}.dim_carrier"})).data)


asyncio.run(main())
