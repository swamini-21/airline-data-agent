"""Run every gold SQL in eval/questions.csv once and save the results as the answer key.

    python eval/build_gold.py            # all answerable questions
    python eval/build_gold.py A019 A024  # only these ids
    python eval/build_gold.py --split indep  # only the independent set (B001-B020)

Gold SQL goes through the same guard as the agent (so it only reads gold_serving),
then runs directly. Review the printed results and mark 'verified' in questions.csv.
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_tools import db  # noqa: E402
from agent_tools.sql_guard import check_sql  # noqa: E402

QUESTIONS = Path("eval/questions.csv")
GOLD = Path("eval/gold_results.json")


def main(only: set[str], split: str | None = None):
    gold = json.loads(GOLD.read_text()) if GOLD.exists() else {}
    with QUESTIONS.open(encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["gold_sql"]]
    for r in rows:
        if (only and r["id"] not in only) or (split and r["split"] != split):
            continue
        try:
            guarded = check_sql(r["gold_sql"], max_rows=50)
            columns, data = db._execute(guarded.sql)
            gold[r["id"]] = {"columns": columns, "rows": data, "sql": guarded.sql}
            preview = data[:5]
            print(f"{r['id']} [{r['category']}] {r['question']}\n    {columns} -> {preview}"
                  + (f" ... ({len(data)} rows)" if len(data) > 5 else ""))
        except Exception as e:
            print(f"{r['id']} FAILED: {str(e).splitlines()[0][:300]}")
        GOLD.write_text(json.dumps(gold, indent=1, default=str))  # save after each, so reruns are cheap
    print(f"\nSaved {len(gold)} gold results to {GOLD}")


if __name__ == "__main__":
    args = sys.argv[1:]
    split = None
    if "--split" in args:
        i = args.index("--split")
        split = args[i + 1]
        args = args[:i] + args[i + 2:]
    main(set(args), split)
