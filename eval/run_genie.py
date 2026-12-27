"""Ask the Genie space every eval question and save its text, SQL and result rows.

    python eval/run_genie.py                 # dev split
    python eval/run_genie.py --split test    # locked test split (run once, at the end)
    python eval/run_genie.py --split indep   # independent set B001-B020 (ChatGPT-written, locked)
    python eval/run_genie.py --resume eval/runs/genie_dev_....jsonl

One new conversation per question (Databricks recommends this so earlier questions
don't leak context). Results are appended after each question, so a crash or a
quota stop can be resumed.
"""
import argparse
import os
import sys
import time
from datetime import timedelta
from pathlib import Path

from databricks.sdk import WorkspaceClient
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval.common import append, done_ids, load_questions, run_file  # noqa: E402

load_dotenv()
SPACE_ID = os.environ["GENIE_SPACE_ID"]
PAUSE_S = 5  # stay well under Genie's throughput limits


def ask_genie(w: WorkspaceClient, question: str) -> dict:
    start = time.perf_counter()
    msg = w.genie.start_conversation_and_wait(SPACE_ID, question, timeout=timedelta(minutes=5))
    out = {"status": str(msg.status.value if msg.status else None), "text": [], "sql": [],
           "columns": None, "rows": None, "error": str(msg.error) if msg.error else None}
    for att in msg.attachments or []:
        if att.text and att.text.content:
            out["text"].append(att.text.content)
        if att.query:
            out["sql"].append(att.query.query)
            if att.query.description:
                out["text"].append(att.query.description)
            res = w.genie.get_message_attachment_query_result(
                SPACE_ID, msg.conversation_id, msg.message_id, att.attachment_id).statement_response
            if res and res.manifest and res.manifest.schema:
                out["columns"] = [c.name for c in res.manifest.schema.columns]
            if res and res.result:
                out["rows"] = (res.result.data_array or [])[:50]
    out["latency_s"] = round(time.perf_counter() - start, 1)
    out["conversation_id"] = msg.conversation_id
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--split", default="dev", choices=["dev", "test", "indep", "all"])
    p.add_argument("--ids", nargs="*")
    p.add_argument("--resume")
    args = p.parse_args()

    w = WorkspaceClient(host="https://" + os.environ["DATABRICKS_SERVER_HOSTNAME"],
                        token=os.environ["DATABRICKS_TOKEN"])
    path = run_file("genie", args.split, args.resume)
    skip = done_ids(path)
    questions = [q for q in load_questions(args.split, args.ids) if q["id"] not in skip]
    print(f"{len(questions)} questions -> {path}")
    for i, q in enumerate(questions, 1):
        try:
            res = ask_genie(w, q["question"])
        except Exception as e:  # keep going; record the failure
            res = {"status": "CLIENT_ERROR", "error": str(e).splitlines()[0][:300]}
        append(path, {"id": q["id"], "system": "genie", **res})
        print(f"[{i}/{len(questions)}] {q['id']} {res.get('status')} "
              f"sql={len(res.get('sql') or [])} rows={len(res.get('rows') or [])} {res.get('latency_s', '')}s")
        time.sleep(PAUSE_S)


if __name__ == "__main__":
    main()
