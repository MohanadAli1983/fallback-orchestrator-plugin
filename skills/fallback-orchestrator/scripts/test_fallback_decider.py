"""Smoke tests pinning the decider contract. Run: python -m pytest scripts/test_fallback_decider.py"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from fallback_decider import decide, validate, _resolve_chain

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _load(name: str) -> dict:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8-sig"))


@pytest.mark.parametrize(
    "fixture,expected_action,expected_layer,expected_code",
    [
        ("model-timeout-first-attempt.json", "retry_same_model_with_clearer_constraints", "model", 0),
        ("model-weak-output-retry-exhausted.json", "switch_to_nearest_equivalent_model", "model", 0),
        ("routine-downshift.json", "downshift_to_cheaper_faster_model", "model", 0),
        ("harness-ci-failure.json", "use_ci_as_final_truth", "harness", 0),
        ("harness-visual.json", "switch_to_browser_manual_harness", "harness", 0),
        ("both-layers.json", "switch_harness", "harness", 0),
        ("config-bail.json", "stop_and_fix_configuration", "config", 2),
        ("attempt-ceiling.json", "escalate_to_human_handoff", "model", 0),
        ("loop-detected.json", "escalate_to_human_handoff", "harness", 0),
        ("schema-violation.json", "retry_same_model_with_schema", "model", 0),
    ],
)
def test_fixture(fixture, expected_action, expected_layer, expected_code):
    event = _load(fixture)
    assert validate(event) == []
    decision, code = decide(event)
    assert decision["action"] == expected_action
    assert decision["layer"] == expected_layer
    assert code == expected_code
    assert decision.get("decision_id")


def test_chain_walks_until_hard_cap():
    """A fallback_chain advances one model per attempt, but MAX_ATTEMPTS is an
    absolute hard cap: attempts 1..3 reach chain[1..3], and attempt 4 escalates to
    a human even when the chain has more entries left."""
    from fallback_decider import MAX_ATTEMPTS
    chain = _load("claude-primary-chain.json")["fallback_chain"]  # 6 models
    base = _load("claude-primary-chain.json")
    for attempt in range(1, MAX_ATTEMPTS):          # attempts 1..3 -> chain[1..3]
        event = {k: v for k, v in base.items() if k != "equivalent_model"}
        event["attempt_count"] = attempt
        _resolve_chain(event)
        decision, code = decide(event)
        assert decision["action"] == "switch_to_nearest_equivalent_model"
        assert decision["target"] == chain[attempt], f"attempt {attempt}"
        assert code == 0
    # hard cap reached at attempt == MAX_ATTEMPTS, even though chain has more models
    event = {k: v for k, v in base.items() if k != "equivalent_model"}
    event["attempt_count"] = MAX_ATTEMPTS
    _resolve_chain(event)
    decision, _ = decide(event)
    assert decision["action"] == "escalate_to_human_handoff"


def test_chain_demonstrator_fixtures_hit_deep_slots():
    for fixture, expected in [("chain-waterfall-google.json", "google/gemma-4-26b-a4b-it:free"),
                              ("chain-waterfall-deepseek.json", "deepseek/deepseek-v4-flash:free")]:
        event = _load(fixture)
        _resolve_chain(event)                       # mirrors main(): resolve then decide
        assert validate(event) == []
        decision, code = decide(event)
        assert decision["target"] == expected, fixture
        assert decision["action"] == "switch_to_nearest_equivalent_model"
        assert code == 0


def test_invalid_layer():
    errs = validate({"failure_layer": "nonsense", "failure_reason": "timeout"})
    assert any("failure_layer" in e for e in errs)


def test_unknown_reason():
    errs = validate({"failure_layer": "model", "failure_reason": "rate-limit"})
    assert any("failure_reason" in e for e in errs)


def test_negative_attempts():
    errs = validate({"failure_layer": "model", "failure_reason": "timeout", "attempt_count": -1})
    assert any("attempt_count" in e for e in errs)


def test_both_layer_appends_model_note():
    event = _load("both-layers.json")
    decision, _ = decide(event)
    assert any("Model layer also failed" in n for n in decision["notes"])


def test_missing_failure_reason_rejected():
    errs = validate({"failure_layer": "model", "attempt_count": 0})
    assert any("failure_reason is required" in e for e in errs)


def test_latency_only_switches_to_faster_equivalent():
    event = {
        "failure_layer": "model",
        "failure_reason": "timeout",
        "task_type": "summarization",
        "attempt_count": 0,
        "primary_model": "big-model",
        "cheaper_model": "fast-model",
        "latency_budget_ms": 1000,
        "latency_p50_ms": 2500,
    }
    decision, code = decide(event)
    assert decision["action"] == "switch_to_faster_equivalent_model"
    assert decision["target"] == "fast-model"
    assert code == 0


def test_latency_only_blocked_when_capabilities_required():
    event = {
        "failure_layer": "model",
        "failure_reason": "timeout",
        "task_type": "coding",
        "attempt_count": 0,
        "required_capabilities": ["tool_use"],
        "latency_budget_ms": 1000,
        "latency_p50_ms": 2500,
    }
    decision, _ = decide(event)
    assert decision["action"] != "switch_to_faster_equivalent_model"


def test_schema_violation_requires_json_schema():
    errs = validate({
        "failure_layer": "model",
        "failure_reason": "schema_violation",
        "task_type": "extraction",
        "attempt_count": 0,
    })
    assert any("json_schema" in e for e in errs)


def test_schema_violation_with_schema_passes():
    event = {
        "failure_layer": "model",
        "failure_reason": "schema_violation",
        "task_type": "extraction",
        "attempt_count": 0,
        "json_schema": {"type": "object"},
    }
    assert validate(event) == []
    decision, code = decide(event)
    assert decision["action"] == "retry_same_model_with_schema"
    assert code == 0


def test_cost_only_downshifts_for_routine():
    event = {
        "failure_layer": "model",
        "failure_reason": "cost",
        "task_type": "summarization",
        "attempt_count": 0,
        "cost_budget_usd": 1.0,
        "spent_so_far_usd": 1.5,
        "cheaper_model": "haiku-x",
    }
    decision, code = decide(event)
    assert decision["action"] == "downshift_to_cheaper_faster_model"
    assert decision["target"] == "haiku-x"
    assert code == 0


def test_cost_only_stops_for_complex():
    event = {
        "failure_layer": "model",
        "failure_reason": "cost",
        "task_type": "architecture",
        "attempt_count": 0,
        "cost_budget_usd": 1.0,
        "spent_so_far_usd": 1.5,
    }
    decision, code = decide(event)
    assert decision["action"] == "stop_budget_exhausted"
    assert code == 2


def test_vendor_neutrality_identical_decisions():
    base = {
        "failure_layer": "model",
        "failure_reason": "weak_output",
        "task_type": "debugging",
        "attempt_count": 1,
        "equivalent_model": "EQ",
        "cheaper_model": "CH",
        "required_capabilities": ["tool_use"],
    }
    d1, _ = decide({**base, "primary_model": "claude-opus-4-7"})
    d2, _ = decide({**base, "primary_model": "gpt-4o"})
    d3, _ = decide({**base, "primary_model": "gemini-2.5-pro"})
    for d in (d1, d2, d3):
        d.pop("decision_id", None)
    assert d1 == d2 == d3, "Decider must be vendor-neutral for identical events"
