"""Tests for deterministic resolution rule-trap linter."""
from app.services.rules_linter import lint_resolution_rules


def test_preserves_trailing_uma_clarification_past_20k_chars():
    padding = "Standard factual description text. " * 700  # > 24,000 chars
    tail = "\n\nClarification: If the vote is postponed past Dec 31 at 11:59 PM ET, this market resolves 50-50."
    rules = padding + tail
    assert len(rules) > 20_000

    res = lint_resolution_rules(
        title="Will bill pass by Dec 31?",
        description=rules,
        resolution_source="https://congress.gov",
    )
    assert res["full_rules_chars"] == len(rules)
    assert res["risk_level"] == "high"
    codes = {f["code"] for f in res["flags"]}
    assert "uma_clarification" in codes
    assert "cancel_50_50" in codes
    assert "timezone_cutoff" in codes
    assert len(res["clarifications"]) == 1
    assert "50-50" in res["clarifications"][0]


def test_detects_one_touch_and_subjective_authority():
    res = lint_resolution_rules(
        title="Will BTC touch $100k at any time in 2026?",
        description="Resolves Yes based on consensus of credible reporting at the sole discretion of the oracle.",
        resolution_source="",
    )
    codes = {f["code"] for f in res["flags"]}
    assert "one_touch_barrier" in codes
    assert "subjective_authority" in codes
    assert "missing_resolution_source" in codes
    assert res["risk_level"] == "high"
