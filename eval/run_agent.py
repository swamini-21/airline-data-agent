"""Ask the LangGraph agent every eval question and save answer, SQL, result rows, tokens.

    python eval/run_agent.py                 # dev split
    python eval/run_agent.py --split test    # locked test split (run once, at the end)
    python eval/run_agent.py --split indep   # independent set B001-B020 (ChatGPT-written, locked)
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from langchain_core.messages import ToolMessage

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent  # noqa: E402
from eval.common import append, done_ids, load_questions, run_file  # noqa: E402


def tool_payload(msg: ToolMessage) -> dict:
    """MCP tool results arrive as text blocks holding JSON."""
    content = msg.content
    if isinstance(content, list):
        content = "".join(b.get("text", "") for b in content if isinstance(b, dict))
    try:
        return json.loads(content)
    except (TypeError, json.JSONDecodeError):
        return {}


def last_sql_result(messages) -> dict:
    """The last successful run_sql call (the result the answer is usually based on), plus all
    successful results, so the judge sees every number the answer could have used."""
    ok = [tool_payload(m) for m in messages if isinstance(m, ToolMessage) and m.name == "run_sql"]
    ok = [r for r in ok if r.get("status") == "ok"]
    if not ok:
        return {"sql": [], "columns": None, "rows": None, "all_results": []}
    last = ok[-1]
    return {"sql": [r.get("sql_run") for r in ok], "columns": last.get("columns"),
            "rows": (last.get("rows") or [])[:50],
            "all_results": [{"columns": r.get("columns"), "rows": (r.get("rows") or [])[:20]} for r in ok]}


def sql_statuses(messages) -> list[str]:
    return [tool_payload(m).get("status", "?") for m in messages
            if isinstance(m, ToolMessage) and m.name == "run_sql"]


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", default="dev", choices=["dev", "test", "indep", "all"])
    p.add_argument("--ids", nargs="*")
    p.add_argument("--resume")
    args = p.parse_args()

    path = run_file("agent", args.split, args.resume)
    skip = done_ids(path)
    questions = [q for q in load_questions(args.split, args.ids) if q["id"] not in skip]
    print(f"{len(questions)} questions -> {path}")
    for i, q in enumerate(questions, 1):
        start = time.perf_counter()
        try:
            out = await agent.ask(q["question"])
            res = {"status": "COMPLETED", "decision": out["decision"], "text": [out["answer"]],
                   **last_sql_result(out["messages"]), "sql_statuses": sql_statuses(out["messages"]),
                   "tool_calls": out["tool_calls"], "input_tokens": out["input_tokens"],
                   "output_tokens": out["output_tokens"]}
        except Exception as e:
            res = {"status": "CLIENT_ERROR", "error": str(e).splitlines()[0][:300]}
        res["latency_s"] = round(time.perf_counter() - start, 1)
        append(path, {"id": q["id"], "system": "agent", **res})
        print(f"[{i}/{len(questions)}] {q['id']} {res.get('decision', res['status'])} "
              f"sql={res.get('sql_statuses')} {res['latency_s']}s")


if __name__ == "__main__":
    asyncio.run(main())
