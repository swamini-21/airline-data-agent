"""Databricks access. Every query goes: guard -> execute (with timeout) -> audit log."""
import atexit
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from databricks import sql
from dotenv import load_dotenv

from agent_tools.sql_guard import UnsafeSQLError, check_sql

load_dotenv()

STATEMENT_TIMEOUT_S = int(os.getenv("STATEMENT_TIMEOUT_S", "60"))
AUDIT_LOG = Path(os.getenv("AUDIT_LOG", "logs/queries.jsonl"))
_conn = None


def _connection():
    """One connection reused across tool calls (serverless warm-up is slow)."""
    global _conn
    if _conn is None:
        _conn = sql.connect(
            server_hostname=os.environ["DATABRICKS_SERVER_HOSTNAME"],
            http_path=os.environ["DATABRICKS_HTTP_PATH"],
            access_token=os.environ["DATABRICKS_TOKEN"],
            # Databricks cancels any statement that runs longer than this.
            session_configuration={"STATEMENT_TIMEOUT": str(STATEMENT_TIMEOUT_S)},
        )
    return _conn


@atexit.register
def _close():
    """Close the Databricks session cleanly when Python exits."""
    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass


def _audit(entry: dict) -> None:
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry["ts"] = datetime.now(timezone.utc).isoformat()
    with AUDIT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def _execute(query: str) -> tuple[list[str], list[list]]:
    with _connection().cursor() as cur:
        cur.execute(query)
        columns = [d[0] for d in cur.description]
        rows = [list(r) for r in cur.fetchall()]
    return columns, rows


def run_checked_sql(query: str) -> dict:
    """Validate, run and log a query. Never raises: errors come back as data so the
    agent can read them and fix its SQL."""
    start = time.perf_counter()
    try:
        guarded = check_sql(query)
    except UnsafeSQLError as e:
        _audit({"status": "blocked", "sql": query, "reason": str(e)})
        return {"status": "blocked", "error": str(e)}
    try:
        columns, rows = _execute(guarded.sql)
    except Exception as e:  # Databricks error: bad column, timeout, permission...
        msg = str(e).splitlines()[0][:500]
        _audit({"status": "error", "sql": guarded.sql, "error": msg})
        return {"status": "error", "error": msg, "sql_run": guarded.sql}
    ms = round((time.perf_counter() - start) * 1000)
    _audit({"status": "ok", "sql": guarded.sql, "rows": len(rows), "ms": ms})
    return {
        "status": "ok",
        "sql_run": guarded.sql,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        # True only when OUR cap may have cut rows off (not when the query asked for LIMIT 5)
        "truncated": guarded.capped and len(rows) >= guarded.limit_applied,
        "ms": ms,
    }


def describe(table: str) -> list[dict]:
    """Column names, types and comments for one allowlisted table (metadata only, cheap)."""
    guarded = check_sql(f"SELECT * FROM airline_analytics.gold_serving.{table}")  # allowlist check
    fq = guarded.tables[0]
    columns, rows = _execute(f"DESCRIBE TABLE {fq}")
    out = []
    for r in rows:
        rec = dict(zip(columns, r))
        if not rec.get("col_name") or rec["col_name"].startswith("#"):
            break  # partition / detail sections start here
        out.append({"column": rec["col_name"], "type": rec["data_type"], "comment": rec.get("comment")})
    return out


def my_access() -> dict:
    """The current user's own access scope, from the governance table. Fixed query written by
    us (not by the LLM), so the agent can explain restrictions without being able to read the
    access table itself."""
    _, rows = _execute(
        "SELECT role, carrier_code FROM airline_analytics.governance.user_access "
        "WHERE user_email = current_user()"
    )
    if not rows:
        return {"role": None, "scope": "no access (deny by default)"}
    role, carrier = rows[0]
    if role == "analyst":
        return {"role": "analyst", "scope": "all carriers; real tail numbers"}
    return {"role": role, "carrier_code": carrier,
            "scope": f"only carrier {carrier}; tail numbers masked as ****"}
