"""SQL safety guard: every query the agent wants to run must pass here first.

Rules (defense in depth; Databricks governance is the second layer):
  1. Exactly one statement, and it must be a read-only SELECT (CTEs/UNION allowed).
  2. Only tables in airline_analytics.gold_serving, from an allowlist.
  3. No risky functions (file reads, external calls, AI calls, reflection).
  4. A row LIMIT is always enforced (added or lowered to MAX_ROWS).
"""
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

CATALOG = "airline_analytics"
SCHEMA = "gold_serving"
ALLOWED_TABLES = {
    "fct_flights",
    "agg_daily_carrier_route_performance",
    "agg_monthly_carrier_performance",
    "dim_carrier",
    "dim_airport",
    "dim_date",
    "mv_carrier_route_performance",
}
BLOCKED_FUNCTIONS = {
    "read_files", "ai_query", "ai_gen", "http_request", "reflect",
    "java_method", "url_decode", "secret", "try_secret", "input_file_name",
    "current_user", "session_user", "is_member", "is_account_group_member",
}
MAX_ROWS = 200


class UnsafeSQLError(ValueError):
    """Raised when a query breaks a safety rule. The message is shown to the agent."""


@dataclass
class GuardResult:
    sql: str            # the rewritten, safe SQL to execute
    tables: list[str]   # fully qualified tables the query reads
    limit_applied: int  # the LIMIT that will run
    capped: bool = False  # True if the guard added or lowered the LIMIT


def _function_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).lower()
    return (node.sql_name() or "").lower()


def check_sql(sql: str, max_rows: int = MAX_ROWS) -> GuardResult:
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="databricks") if s is not None]
    except ParseError as e:
        raise UnsafeSQLError(f"Could not parse SQL: {e.errors[0]['description'] if e.errors else e}")

    # Rule 1: one read-only statement
    if len(statements) != 1:
        raise UnsafeSQLError(f"Exactly one statement allowed, got {len(statements)}.")
    tree = statements[0]
    if not isinstance(tree, exp.Query):  # Select, Union, Intersect, Except
        raise UnsafeSQLError(f"Only SELECT queries are allowed, got {type(tree).__name__.upper()}.")
    for bad in (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop,
                exp.Alter, exp.Command, exp.Set, exp.Use, exp.Into):
        if tree.find(bad):
            raise UnsafeSQLError(f"{bad.__name__.upper()} is not allowed.")

    # Rule 2: only allowlisted gold_serving tables
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    tables = []
    for t in tree.find_all(exp.Table):
        name = t.name.lower()
        if not t.args.get("db") and name in cte_names:
            continue  # reference to a CTE defined in this query
        if isinstance(t.this, exp.Func) or not name:
            raise UnsafeSQLError("Table functions are not allowed in FROM.")
        catalog = (t.catalog or CATALOG).lower()
        schema = (t.db or "").lower()
        if schema != SCHEMA or catalog != CATALOG or name not in ALLOWED_TABLES:
            raise UnsafeSQLError(
                f"Table '{t.sql(dialect='databricks')}' is not allowed. "
                f"Use {CATALOG}.{SCHEMA}.<table> with one of: {sorted(ALLOWED_TABLES)}."
            )
        tables.append(f"{CATALOG}.{SCHEMA}.{name}")
    if not tables:
        raise UnsafeSQLError("Query must read from at least one gold_serving table.")

    # Rule 3: no risky functions
    for f in tree.find_all(exp.Func):
        if _function_name(f) in BLOCKED_FUNCTIONS:
            raise UnsafeSQLError(f"Function {_function_name(f)}() is not allowed.")

    # Rule 4: enforce LIMIT on the outermost query
    limit_node = tree.args.get("limit")
    current = None
    if limit_node is not None:
        try:
            current = int(limit_node.expression.name)
        except (AttributeError, ValueError):
            current = None
    limit = max_rows if current is None else min(current, max_rows)
    tree = tree.limit(limit, copy=False)

    return GuardResult(sql=tree.sql(dialect="databricks"), tables=sorted(set(tables)),
                       limit_applied=limit, capped=current is None or current > max_rows)
