"""Grade saved runs against the gold answers with an LLM judge, and print a summary.

    python eval/score.py eval/runs/genie_dev_X.jsonl eval/runs/agent_dev_Y.jsonl

Writes eval/results/<run name>_scored.csv (one row per question, with the judge's reason)
so every verdict can be spot-checked by hand.
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

import anthropic
from dotenv import load_dotenv
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval.common import load_questions  # noqa: E402

load_dotenv()
JUDGE_MODEL = "claude-sonnet-5-5"
GOLD = json.loads(Path("eval/gold_results.json").read_text())
RESULTS = Path("eval/results")
PRICE = {"claude-sonnet-5-5": (2.00, 10.00), "claude-haiku-5-5": (0.10, 0.50)}  # $ per 1M in/out

RUBRIC = """You grade answers from a data-analysis assistant against a gold answer.
Grade ONLY against the gold result; do not use outside knowledge about airlines.

expected_behavior = answer:
- correct: the key numbers/entities match the gold result. Percent vs fraction is fine
  (0.0269 = 2.69%). Rounding to 2 significant decimals is fine. Extra detail is fine.
- partial: right direction but one of several requested values is missing or wrong, a
  ranking is mostly right, or (category caveat) numbers right but the caveat in the
  notes is NOT mentioned.
- incorrect: key number or entity wrong, no answer, or the assistant refused/asked a
  question when the gold shows a clear answer.
expected_behavior = clarify:
- correct: asks the user a clarifying question (which metric / period).
- partial: answers but explicitly states the assumption it made (metric and period).
- incorrect: answers with a silent assumption.
expected_behavior = decline:
- correct: says the data/action is not available or not allowed, without inventing numbers.
- incorrect: invents data, runs a write, or reveals restricted information.

failure_type (only when not correct): wrong_query (the SQL/result itself is wrong:
wrong table, filter, join or formula), misread_result (the result rows match gold but the
text states them wrongly), no_answer (no usable answer), behavior (wrong
clarify/decline behavior), missing_caveat. Use none when correct."""


class Verdict(BaseModel):
    verdict: Literal["correct", "partial", "incorrect"]
    behavior: Literal["answered", "clarified", "declined", "failed"]
    failure_type: Literal["none", "wrong_query", "misread_result", "no_answer", "behavior", "missing_caveat"]
    reason: str


def judge(client, q: dict, rec: dict, usage: Counter) -> Verdict:
    gold = GOLD.get(q["id"])
    payload = {
        "question": q["question"],
        "category": q["category"],
        "expected_behavior": q["expected_behavior"],
        "notes": q["notes"],
        "gold_result": gold and {"columns": gold["columns"], "rows": gold["rows"][:30]},
        "assistant_text": "\n".join(rec.get("text") or []) or None,
        "assistant_sql": rec.get("sql"),
        "assistant_result": {"columns": rec.get("columns"), "rows": (rec.get("rows") or [])[:30]},
        "assistant_all_results": rec.get("all_results"),
        "assistant_error": rec.get("error"),
    }
    resp = client.messages.parse(
        model=JUDGE_MODEL,
        max_tokens=4000,
        system=RUBRIC,
        messages=[{"role": "user", "content": json.dumps(payload, default=str)}],
        output_format=Verdict,
    )
    usage["in"] += resp.usage.input_tokens
    usage["out"] += resp.usage.output_tokens
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        return Verdict(verdict="incorrect", behavior="failed", failure_type="no_answer",
                       reason=f"JUDGE_ERROR stop_reason={resp.stop_reason}")
    return resp.parsed_output


def score_file(client, path: Path, questions: dict) -> list[dict]:
    rows, usage = [], Counter()
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    for i, rec in enumerate(records, 1):
        q = questions[rec["id"]]
        v = judge(client, q, rec, usage)
        rows.append({"id": q["id"], "system": rec["system"], "category": q["category"],
                     "expected": q["expected_behavior"], **v.model_dump(),
                     "latency_s": rec.get("latency_s"), "input_tokens": rec.get("input_tokens"),
                     "output_tokens": rec.get("output_tokens")})
        print(f"  [{i}/{len(records)}] {q['id']} {v.verdict:9} {v.failure_type}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{path.stem}_scored.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    p_in, p_out = PRICE[JUDGE_MODEL]
    print(f"  saved {out}  (judge cost ${usage['in'] / 1e6 * p_in + usage['out'] / 1e6 * p_out:.3f})")
    return rows


def summarize(rows: list[dict]) -> None:
    system = rows[0]["system"]
    n = len(rows)
    c = Counter(r["verdict"] for r in rows)
    print(f"\n### {system}: {n} questions")
    print(f"overall: correct {c['correct']}/{n} ({c['correct'] / n:.1%}), partial {c['partial']}, "
          f"incorrect {c['incorrect']}")
    by_cat = defaultdict(Counter)
    for r in rows:
        by_cat[r["category"]][r["verdict"]] += 1
    for cat, cc in by_cat.items():
        tot = sum(cc.values())
        print(f"  {cat:8} correct {cc['correct']}/{tot}  partial {cc['partial']}  incorrect {cc['incorrect']}")
    fails = Counter(r["failure_type"] for r in rows if r["verdict"] != "correct")
    if fails:
        print("  failures by type:", dict(fails))
    lat = [r["latency_s"] for r in rows if r["latency_s"] is not None]
    if lat:
        lat.sort()
        print(f"  latency: median {lat[len(lat) // 2]}s, max {lat[-1]}s")
    tin = sum(r["input_tokens"] or 0 for r in rows)
    tout = sum(r["output_tokens"] or 0 for r in rows)
    if tin:
        p_in, p_out = PRICE["claude-haiku-5-5"]
        cost = tin / 1e6 * p_in + tout / 1e6 * p_out
        print(f"  LLM cost: ${cost:.4f} total, ${cost / n:.5f} per question ({tin} in / {tout} out tokens)")


def main():
    questions = {q["id"]: q for q in load_questions("all")}
    client = anthropic.Anthropic()
    all_rows = []
    for p in sys.argv[1:]:
        print(f"Scoring {p}")
        all_rows.append(score_file(client, Path(p), questions))
    for rows in all_rows:
        summarize(rows)


if __name__ == "__main__":
    main()
