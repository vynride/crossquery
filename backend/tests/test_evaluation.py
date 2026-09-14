from __future__ import annotations

from app.evaluation.harness import score_entry


def test_set_mode_perfect_match():
    entry = {"mode": "set", "columns": ["claim_no"], "expected": ["A", "B"]}
    rows = [{"claim_no": "A"}, {"claim_no": "B"}]
    assert score_entry(entry, rows) == 1.0


def test_set_mode_partial_match():
    entry = {"mode": "set", "columns": ["claim_no"], "expected": ["A", "B"]}
    rows = [{"claim_no": "A"}, {"claim_no": "C"}]
    score = score_entry(entry, rows)
    assert 0.0 < score < 1.0


def test_set_mode_suffix_column():
    entry = {"mode": "set", "columns": ["claim_no"], "expected": ["A"]}
    rows = [{"s1.claim_no": "A"}]
    assert score_entry(entry, rows) == 1.0


def test_contains_mode_with_lists():
    entry = {"mode": "contains", "columns": ["tags"], "expected": ["legal"]}
    rows = [{"tags": ["legal", "urgent"]}]
    assert score_entry(entry, rows) == 1.0


def test_contains_mode_scalar_fallback():
    entry = {"mode": "contains", "columns": ["count"], "expected": [5]}
    rows = [{"under_review_count": 5}]
    assert score_entry(entry, rows) == 1.0
