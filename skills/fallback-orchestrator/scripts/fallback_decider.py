"""Deterministic two-layer fallback decider.

Input:  JSON file describing a model or harness failure.
Output: JSON recommendation on stdout. One structured log line on stderr.
Exit:   0 = decided, 1 = invalid inputs, 2 = unrecoverable.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any

ROUTINE_TASKS = {"routine", "summarization", "formatting", "extraction", "boilerplate"}
COMPLEX_TASKS = {"coding", "debugging", "architecture", "spec", "review", "security"}
ALL_TASKS = ROUTINE_TASKS | COMPLEX_TASKS | {"visual", "auth", "deploy", "ci"}

MODEL_REASONS = {"timeout", "unavailable", "rate_limit", "overloaded", "weak_output", "schema_violation", "cost"}
HARNESS_REASONS = {"tool_failure", "repo_state", "tests", "environment", "visual_unknown", "auth_unknown", "deploy_unknown", "ci_failure"}
CONFIG_FAILURES = {"invalid_credentials", "missing_api_key", "malformed_request", "policy_refusal", "cancelled"}
ALL_REASONS = MODEL_REASONS | HARNESS_REASONS | CONFIG_FAILURES

LAYERS = {"model", "harness", "both"}
CAPABILITIES = {"tool_use", "vision", "long_context", "json_schema", "test_execution"}
DOWNSHIFT_BLOCKERS = {"tool_use", "vision", "long_context"}

MAX_ATTEMPTS = 4  # base ceiling: up to 4 attempts, then hand off to a human.
# An explicit fallback_chain still walks its full length (see the chain-aware
# ceiling in decide()): ceiling = max(MAX_ATTEMPTS, remaining chain hops).


def _as_set(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {value}
    return {str(item) for item in value}


def _chain_index(event: dict[str, Any]) -> int | None:
    """Position of the current primary_model within fallback_chain, or None if
    no usable chain is present."""
    chain = event.get("fallback_chain")
    if not isinstance(chain, list) or not chain:
        return None
    try:
        return chain.index(event.get("primary_model", chain[0]))
    except ValueError:
        return 0


def _resolve_chain(event: dict[str, Any]) -> None:
    """If fallback_chain is provided, derive primary/equivalent/cheaper from it.

    Chain semantics: an ordered, best-first WATERFALL of model IDs. Each failed
    attempt advances one step down the chain, so *every* entry is reachable:
    attempt 1 switches to the model right after primary, attempt 2 to the one
    after that, and so on until the chain is exhausted (then escalate). The final
    entry doubles as the routine-downshift target. Explicit primary/equivalent/
    cheaper fields in the event still override the chain-derived values.
    """
    chain = event.get("fallback_chain")
    if not isinstance(chain, list) or not chain:
        return
    if "primary_model" not in event:
        event["primary_model"] = chain[0]
    idx = _chain_index(event) or 0
    attempts = event.get("attempt_count", 0)
    attempts = attempts if isinstance(attempts, int) and attempts > 0 else 1
    if "equivalent_model" not in event:
        nxt = idx + attempts                       # one hop per failed attempt
        event["equivalent_model"] = chain[nxt] if nxt < len(chain) else chain[-1]
    if "cheaper_model" not in event:
        event["cheaper_model"] = chain[-1]


def validate(event: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    chain = event.get("fallback_chain")
    if chain is not None:
        if not isinstance(chain, list) or not chain:
            errors.append("fallback_chain must be a non-empty list of model id strings")
        elif not all(isinstance(m, str) and m for m in chain):
            errors.append("fallback_chain entries must be non-empty strings")
    layer = event.get("failure_layer", "model")
    reason = event.get("failure_reason", "")
    task_type = event.get("task_type", "routine")
    attempts = event.get("attempt_count", 0)
    caps = _as_set(event.get("required_capabilities"))

    if layer not in LAYERS:
        errors.append(f"failure_layer '{layer}' not in {sorted(LAYERS)}")
    if not reason:
        errors.append("failure_reason is required")
    elif reason not in ALL_REASONS:
        errors.append(f"failure_reason '{reason}' is unknown")
    if task_type not in ALL_TASKS:
        errors.append(f"task_type '{task_type}' is unknown")
    if not isinstance(attempts, int) or attempts < 0:
        errors.append(f"attempt_count must be a non-negative int, got {attempts!r}")
    unknown_caps = caps - CAPABILITIES
    if unknown_caps:
        errors.append(f"required_capabilities contains unknown values: {sorted(unknown_caps)}")
    # Guardrail: schema_violation routing only works if a schema is attached.
    if reason == "schema_violation" and not event.get("json_schema"):
        errors.append("failure_reason='schema_violation' requires 'json_schema' field in the event")
    return errors


def _cost_blown(event: dict[str, Any]) -> bool:
    cost_budget = event.get("cost_budget_usd")
    spent = event.get("spent_so_far_usd")
    return bool(cost_budget and spent and spent >= cost_budget)


def _latency_blown(event: dict[str, Any]) -> bool:
    latency_budget = event.get("latency_budget_ms")
    latency_p50 = event.get("latency_p50_ms")
    return bool(latency_budget and latency_p50 and latency_p50 >= latency_budget)


def _budget_exhausted(event: dict[str, Any]) -> bool:
    return _cost_blown(event) and _latency_blown(event)


def _loop_detected(event: dict[str, Any], layer: str, reason: str) -> bool:
    last = event.get("last_decision") or {}
    return last.get("layer") == layer and last.get("reason") == reason


def decide(event: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Return (decision, exit_code)."""
    layer = event.get("failure_layer", "model")
    reason = event.get("failure_reason", "")
    task_type = event.get("task_type", "routine")
    attempts = int(event.get("attempt_count", 0))
    primary = event.get("primary_model", "primary model")
    equivalent = event.get("equivalent_model", "nearest equivalent model")
    cheaper = event.get("cheaper_model", "cheaper/faster model")
    harness = event.get("current_harness", "Codex/agentic")
    capabilities = _as_set(event.get("required_capabilities"))
    decision_id = str(uuid.uuid4())

    base = {"decision_id": decision_id}

    if reason in CONFIG_FAILURES:
        return {
            **base,
            "layer": "config",
            "action": "stop_and_fix_configuration",
            "target": harness if layer == "harness" else primary,
            "reason": f"{reason} is not a fallback-safe failure",
            "handoff_required": False,
            "notes": ["Fix credentials, request shape, policy issue, or cancellation before retrying."],
        }, 2

    if _budget_exhausted(event):
        return {
            **base,
            "layer": layer,
            "action": "stop_budget_exhausted",
            "target": harness,
            "reason": "budget_exhausted: cost and latency budgets both exceeded",
            "handoff_required": True,
            "notes": ["Return partial result with explicit budget-hit explanation."],
        }, 2

    # Escalation ceiling. MAX_ATTEMPTS is an ABSOLUTE hard cap - never more than
    # this many attempts before a human handoff, regardless of chain length. A
    # fallback_chain that runs out sooner escalates earlier (chain exhausted),
    # so the effective ceiling is the smaller of the two.
    ceiling = MAX_ATTEMPTS
    idx = _chain_index(event)
    if idx is not None:
        ceiling = min(MAX_ATTEMPTS, len(event["fallback_chain"]) - idx)
    if attempts >= ceiling:
        chain_note = ("Fallback chain exhausted; no models left to try."
                      if idx is not None else
                      "Package state, last error, and acceptance criteria for the human.")
        return {
            **base,
            "layer": layer,
            "action": "escalate_to_human_handoff",
            "target": "human",
            "reason": f"attempt_count={attempts} exceeds ceiling ({ceiling}); stop looping",
            "handoff_required": True,
            "notes": [chain_note],
        }, 0

    if _loop_detected(event, layer, reason):
        return {
            **base,
            "layer": layer,
            "action": "escalate_to_human_handoff",
            "target": "human",
            "reason": "Loop detected: same (layer, reason) pair as last decision",
            "handoff_required": True,
            "notes": ["Previous fallback did not change the failure signature."],
        }, 0

    if _latency_blown(event) and not _cost_blown(event) and not (capabilities & DOWNSHIFT_BLOCKERS):
        return {
            **base,
            "layer": "model",
            "action": "switch_to_faster_equivalent_model",
            "target": cheaper,
            "reason": "Latency budget exceeded; switch to a faster equivalent model.",
            "handoff_required": True,
            "notes": ["Preserve task state; faster model must keep required capabilities."],
        }, 0

    if _cost_blown(event) and not _latency_blown(event):
        if task_type in ROUTINE_TASKS and not (capabilities & DOWNSHIFT_BLOCKERS):
            return {
                **base,
                "layer": "model",
                "action": "downshift_to_cheaper_faster_model",
                "target": cheaper,
                "reason": "Cost budget exceeded on a routine task with no blocker capabilities; downshift.",
                "handoff_required": True,
                "notes": ["Preserve task state; cheaper model is acceptable for routine work."],
            }, 0
        return {
            **base,
            "layer": "model",
            "action": "stop_budget_exhausted",
            "target": harness,
            "reason": "Cost budget exceeded and downshift is not safe (non-routine task or blocker capability).",
            "handoff_required": True,
            "notes": ["Return partial result with explicit cost-hit explanation."],
        }, 2

    harness_decision: dict[str, Any] | None = None
    if layer in {"harness", "both"} and reason in HARNESS_REASONS:
        if reason in {"visual_unknown", "auth_unknown", "deploy_unknown"}:
            harness_decision = {
                "action": "switch_to_browser_manual_harness",
                "target": "browser/manual",
                "reason": "Requires direct observation of UI, auth, or deployment state.",
                "notes": ["Produce a human-handoff packet: URLs, screenshots, credentials, acceptance criteria."],
            }
        elif reason in {"ci_failure", "tests"}:
            harness_decision = {
                "action": "use_ci_as_final_truth",
                "target": "CI",
                "reason": "Build, lint, test, integration, deploy truth belongs to CI.",
                "notes": ["Inspect failing jobs and logs before claiming the fix works."],
            }
        else:  # tool_failure, repo_state, environment
            target = "Claude/chat" if task_type in COMPLEX_TASKS else "CI"
            harness_decision = {
                "action": "switch_harness",
                "target": target,
                "reason": "Agentic execution blocked by tools, repo state, or environment.",
                "notes": ["Use chat for fresh reasoning or CI when verification truth is needed."],
            }

    if harness_decision is not None:
        decision = {
            **base,
            "layer": "harness",
            **harness_decision,
            "handoff_required": True,
        }
        if layer == "both":
            decision["notes"] = list(decision["notes"]) + [
                f"Model layer also failed: inside the new harness, prefer {equivalent} over {primary}.",
            ]
        return decision, 0

    if layer in {"model", "both"} and reason in MODEL_REASONS:
        if reason == "schema_violation":
            return {
                **base,
                "layer": "model",
                "action": "retry_same_model_with_schema",
                "target": primary,
                "reason": "Output shape was wrong; re-attach the schema and retry the same model.",
                "handoff_required": False,
                "notes": ["Include the exact schema and reject reasons; do not switch models."],
            }, 0
        if attempts < 1:
            return {
                **base,
                "layer": "model",
                "action": "retry_same_model_with_clearer_constraints",
                "target": primary,
                "reason": "Primary model has not yet received the one allowed clarified retry.",
                "handoff_required": False,
                "notes": ["Restate acceptance criteria, schema, verified facts, and uncertainty rules."],
            }, 0
        if task_type in ROUTINE_TASKS and not (capabilities & DOWNSHIFT_BLOCKERS):
            return {
                **base,
                "layer": "model",
                "action": "downshift_to_cheaper_faster_model",
                "target": cheaper,
                "reason": "Task is routine (or cost-pressured) and needs no advanced capabilities.",
                "handoff_required": True,
                "notes": ["Preserve the original request and current state in the handoff prompt."],
            }, 0
        return {
            **base,
            "layer": "model",
            "action": "switch_to_nearest_equivalent_model",
            "target": equivalent,
            "reason": "Task needs equivalent capability after the clarified retry failed.",
            "handoff_required": True,
            "notes": ["Preserve reasoning constraints, tool outputs, schemas, and open risks."],
        }, 0

    return {
        **base,
        "layer": layer,
        "action": "continue_current_harness_with_handoff_summary",
        "target": harness,
        "reason": "No stronger fallback rule matched.",
        "handoff_required": False,
        "notes": ["Summarize state, reduce scope, and continue carefully."],
    }, 0


def _log(decision: dict[str, Any], event: dict[str, Any]) -> None:
    line = {
        "decision_id": decision.get("decision_id"),
        "layer": decision.get("layer"),
        "action": decision.get("action"),
        "target": decision.get("target"),
        "reason": decision.get("reason"),
        "from_harness": event.get("current_harness"),
        "from_model": event.get("primary_model"),
        "failure_layer": event.get("failure_layer"),
        "failure_reason": event.get("failure_reason"),
        "attempt_count": event.get("attempt_count"),
    }
    print(json.dumps(line), file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to fallback event JSON.")
    args = parser.parse_args()

    try:
        event = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": f"cannot read input: {exc}"}), file=sys.stderr)
        sys.exit(1)

    _resolve_chain(event)
    errors = validate(event)
    if errors:
        print(json.dumps({"error": "invalid input", "details": errors}, indent=2))
        sys.exit(1)

    decision, code = decide(event)
    print(json.dumps(decision, indent=2))
    _log(decision, event)
    sys.exit(code)


if __name__ == "__main__":
    main()
