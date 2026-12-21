"""Shared helpers for the eval runners."""
import csv
import json
from datetime import datetime
from pathlib import Path

QUESTIONS = Path("eval/questions.csv")
RUNS = Path("eval/runs")


def load_questions(split: str = "dev", ids: list[str] | None = None) -> list[dict]:
    with QUESTIONS.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if ids:
        return [r for r in rows if r["id"] in ids]
    return [r for r in rows if split == "all" or r["split"] == split]


def run_file(system: str, split: str, resume: str | None) -> Path:
    """New timestamped results file, or an existing one to resume."""
    RUNS.mkdir(parents=True, exist_ok=True)
    if resume:
        return Path(resume)
    return RUNS / f"{system}_{split}_{datetime.now():%Y%m%d_%H%M%S}.jsonl"


def done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {json.loads(line)["id"] for line in path.read_text(encoding="utf-8").splitlines() if line}


def append(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")
