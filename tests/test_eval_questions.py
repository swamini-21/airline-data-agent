"""The question file stays consistent: the original 56 are untouched and the
independent set (split 'indep') is complete and passes the SQL guard."""
from collections import Counter

from agent_tools.sql_guard import check_sql
from eval.common import load_questions


def test_original_splits_unchanged():
    counts = Counter(q["split"] for q in load_questions("all"))
    assert counts["dev"] == 38 and counts["test"] == 18


def test_independent_set_is_complete():
    qs = load_questions("indep")
    assert [q["id"] for q in qs] == [f"B{i:03d}" for i in range(1, 21)]
    for q in qs:
        assert (q["expected_behavior"] == "answer") == bool(q["gold_sql"]), q["id"]
        assert q["notes"], q["id"]


def test_independent_gold_sql_passes_guard():
    for q in load_questions("indep"):
        if q["gold_sql"]:
            check_sql(q["gold_sql"], max_rows=50)
