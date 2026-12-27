"""Summarize scored runs, before and after the manual review in eval/overrides.csv.

    python eval/summarize.py eval/results/genie_dev_X_scored.csv eval/results/agent_dev_Y_scored.csv

Both numbers are reported: 'judge' (raw LLM verdicts) and 'reviewed' (after documented
manual overrides). Every override has a written reason in eval/overrides.csv.
"""
import csv
import sys
from collections import Counter
from pathlib import Path

OVERRIDES = Path("eval/overrides.csv")


def load_overrides() -> dict:
    if not OVERRIDES.exists():
        return {}
    with OVERRIDES.open(encoding="utf-8") as f:
        # Overrides are tied to one run: a new run gives new answers that need their own review.
        return {(r["run"], r["id"]): r for r in csv.DictReader(f)}


def line(label: str, rows: list[dict], key: str) -> str:
    n = len(rows)
    c = Counter(r[key] for r in rows)
    return f"  {label:9} correct {c['correct']:2}/{n} ({c['correct'] / n:5.1%})  partial {c['partial']:2}  incorrect {c['incorrect']:2}"


def main():
    overrides = load_overrides()
    per_system = {}
    for p in sys.argv[1:]:
        run = Path(p).stem.replace("_scored", "")
        with open(p, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        changed = []
        for r in rows:
            o = overrides.get((run, r["id"]))
            r["reviewed"] = o["new_verdict"] if o else r["verdict"]
            r["reviewed_failure"] = o["new_failure_type"] if o else r["failure_type"]
            if o and o["new_verdict"] != r["verdict"]:
                changed.append(f"{r['id']} {r['verdict']}->{o['new_verdict']}")
        print(f"\n### {rows[0]['system']} ({Path(p).name})")
        print(line("judge", rows, "verdict"))
        print(line("reviewed", rows, "reviewed"))
        for cat in dict.fromkeys(r["category"] for r in rows):
            print(line(cat, [r for r in rows if r["category"] == cat], "reviewed"))
        print("  overrides:", ", ".join(changed) or "none")
        print("  failures (reviewed):",
              dict(Counter(r["reviewed_failure"] for r in rows if r["reviewed"] != "correct")))
        key = (rows[0]["system"], run.split("_")[1])  # agent_test_2026... -> test
        per_system.setdefault(key, []).append(
            (sum(r["reviewed"] == "correct" for r in rows) / len(rows),
             sum(r["reviewed"] in ("correct", "partial") for r in rows) / len(rows)))
    print("\n### Across runs (reviewed)")
    for (system, split), scores in per_system.items():
        c = [s[0] for s in scores]
        cp = [s[1] for s in scores]
        print(f"  {system:5} {split:5} runs={len(c)}  correct avg {sum(c) / len(c):.1%} "
              f"(range {min(c):.1%}-{max(c):.1%})  correct+partial avg {sum(cp) / len(cp):.1%}")


if __name__ == "__main__":
    main()
