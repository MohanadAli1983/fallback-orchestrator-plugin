---
name: fallback-orchestrator
description: Two-layer (model + harness) fallback decider for any LLM workflow. AUTO-INVOKE when the user or the conversation surfaces a model failure (timeout, rate limit, overloaded, unavailable, weak/wrong answer, hallucination, schema/JSON violation, cost overrun, latency overrun) OR a harness failure (tool errors, can't read/write files, can't install deps, tests broken, environment issue, CI failure, browser/visual/auth/deploy state unknown). Also invoke when the user asks "what should I do when X fails", "fall back to another model", "retry strategy", or pastes an LLM error message. Works with Claude, GPT, Gemini, Llama, Mistral, and any other provider - model names are configuration, not hardcoded.
---

# Fallback Orchestrator

Use this skill to choose the next recovery step when either the model or the execution harness is no longer the best path.

## When to auto-invoke

Trigger on any of these signals in the conversation:
- An LLM API error: timeout, 429 rate_limit, 5xx, 529 overloaded, schema/JSON parse failure, context-window exceeded.
- A subjective quality failure: user says "the answer is wrong / weak / hallucinated / missed the point".
- A harness signal: tool calls failing repeatedly, "permission denied", "ENOENT", "command not found", failing tests, CI red, repo in unexpected state.
- A cost or latency signal: "spent too much", "this is too slow", explicit budget mention.
- A direct ask: user mentions fallback, retry strategy, model switching, downshift, escalation.

Do NOT trigger for: routine code questions, normal model calls that succeeded, generic "what model should I use" questions without a failure context.

## Reliability self-check (run on first invocation of a session)

Before producing a decision, verify the decider script is reachable:
```bash
python3 ${CLAUDE_PLUGIN_ROOT}/skills/fallback-orchestrator/scripts/fallback_decider.py --input ${CLAUDE_PLUGIN_ROOT}/skills/fallback-orchestrator/examples/fallback-event.example.json
```
If this fails (FileNotFoundError, ImportError, non-zero exit on a valid fixture), report the breakage to the user and stop - do not hand-roll a decision. The whole point of the skill is deterministic routing; a hand-rolled answer defeats it.

## Principle

Fallback is a controlled transition, not a restart. Preserve the original request, current state, known facts, tool outputs, constraints, and open risks before moving to another model or harness.

## Canonical Enums (single source of truth)

The script and this document must agree on these values.

- `task_type`: `routine`, `summarization`, `formatting`, `extraction`, `boilerplate`, `coding`, `debugging`, `architecture`, `spec`, `review`, `security`, `visual`, `auth`, `deploy`, `ci`
- `failure_layer`: `model`, `harness`, `both`
- `failure_reason`:
  - Model: `timeout`, `unavailable`, `rate_limit`, `overloaded`, `weak_output`, `schema_violation`, `cost`
  - Harness: `tool_failure`, `repo_state`, `tests`, `environment`, `visual_unknown`, `auth_unknown`, `deploy_unknown`, `ci_failure`
  - Config-bail (never fallback): `invalid_credentials`, `missing_api_key`, `malformed_request`, `policy_refusal`, `cancelled`
- `required_capabilities`: `tool_use`, `vision`, `long_context`, `json_schema`, `test_execution`
- Harnesses: `Codex/agentic`, `Claude/chat`, `browser/manual`, `CI`

## Inputs To Collect

Before deciding, capture:

- `task_type` (see enums)
- `failure_layer`
- `failure_reason`
- `primary_model`, `equivalent_model`, `cheaper_model`
- `current_harness`
- `attempt_count` (int)
- `required_capabilities` (list)
- `cost_budget_usd`, `latency_budget_ms`, `spent_so_far_usd`, `latency_p50_ms` (optional budgets)
- `last_decision` (optional `{layer, reason}` from previous fallback - used for loop detection). **Only set this after a transition (switch model / switch harness) failed.** Do not set it after a same-model clarified retry, otherwise the loop detector will pre-empt the normal "retry then switch" progression and escalate to human handoff too early.
- Current state summary and latest verified facts

## Model Selection Map

Treat model names as configuration, not hardcoded truth. The event JSON should provide:

- `primary_model`: the model that just failed or underperformed
- `equivalent_model`: the nearest available model with the same required capabilities
- `cheaper_model`: the cheaper/faster model allowed for routine work

Choose the equivalent model by capability first, then quality tier:

| Need | Equivalent must preserve | Downshift allowed? |
|-|-|-|
| Complex reasoning | comparable reasoning depth and context | No |
| Code/repo work | tool use, code quality, long context when needed | No |
| Vision/UI analysis | image or browser-observation capability | No |
| JSON/schema work | reliable structured output support | Only after schema retry succeeds or task is routine |
| Routine text work | basic instruction following | Yes |

Never downshift when the task needs `tool_use`, `vision`, or `long_context`, or when the work is security, architecture, CI diagnosis, or ambiguous debugging.

### Fallback chain (waterfall)

Instead of supplying `primary`/`equivalent`/`cheaper` separately, an event may
provide a single ordered, best-first `fallback_chain` of model IDs spanning any
providers:

```json
"fallback_chain": [
  "anthropic/claude-opus-4.7",
  "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
  "google/gemma-4-31b-it:free",
  "deepseek/deepseek-v4-flash:free",
  "~anthropic/claude-haiku-latest"
]
```

It is a **waterfall**: each failed attempt advances exactly one step down the
chain. With `primary_model` at chain index `i`, `attempt_count == 0` retries the
primary and `attempt_count == n` switches to `chain[i + n]`. Escalation to a
human happens when the chain is **exhausted** OR the hard `MAX_ATTEMPTS` cap
(4) is hit, whichever comes first - so only the first few entries of a long
chain are ever tried. The final entry doubles as the routine-downshift target. Explicit
`primary_model`/`equivalent_model`/`cheaper_model` fields still override the
chain. Model IDs are configuration — Anthropic, NVIDIA, Google, DeepSeek, etc.
are interchangeable.

## Attempt and Budget Ceilings

- `attempt_count == 0` - first failure: retry same model with clearer constraints.
- `attempt_count 1..3` - switch to the next model (the next entry down the
  `fallback_chain` if one is provided, otherwise the nearest equivalent), or
  switch harness if the harness layer failed.
- `attempt_count >= 4` - stop retrying; escalate to chat / CI / human handoff.
  **4 is an absolute hard cap** - never more than 4 attempts before a human, no
  matter how long the `fallback_chain` is. A chain that runs out sooner escalates
  earlier (chain exhausted). A chain longer than 4 only ever tries its first few
  entries.
- Reset `attempt_count` to 0 on any successful tool result or verified state change.
- If the remaining task is routine and no `tool_use`/`vision`/`long_context` is required - downshift to the cheaper/faster model (cost pressure reinforces this but is not strictly required).
- If `latency_p50_ms >= latency_budget_ms` and cost is not also blown - switch to a faster equivalent model.
- If both cost and latency budgets are exhausted - stop and return a partial result with reason `budget_exhausted`.

## Model Fallback

1. Retry the same model once with clearer constraints (restate task, schema, verified facts, ask for uncertainty).
2. Switch to the nearest equivalent model (preserve required capabilities first).
3. Downshift to a cheaper/faster model only when the remaining task is routine AND none of `tool_use`, `vision`, `long_context` are required.

Do not model-fallback for any config-bail reason. Fix the request or configuration instead.

`weak_output` (wrong content) gets one clarified retry on the same model (per the attempt ceiling), then switches to the nearest equivalent if the retry also disappoints. `schema_violation` (right idea, wrong format) routes to a same-model retry with the schema attached.

## Harness Fallback

- **Codex/agentic** - repo work, edits, tests, shell, implementation. Leave when tools/repo/env break.
- **Claude/chat** - fresh reasoning, critique, spec, architecture, planning.
- **browser/manual** - visual, auth, or deploy state that must be observed directly. Produces a structured human-handoff packet (URLs, screenshots, credentials, acceptance criteria).
- **CI** - final truth for build/lint/test/integration/deploy claims.

## Decision Rules

- If tools cannot read/write files, install deps, or run tests - move from Codex/agentic to Claude/chat (diagnosis) or CI (truth).
- If the issue is visual/auth/deploy - browser/manual.
- If local tests pass but confidence is low - CI.
- If CI fails but local cannot reproduce - inspect CI logs, then back to Codex/agentic.
- If quality is weak but tools are fine - model fallback, not harness fallback.
- If both layers failed - choose harness first, then choose model inside that harness.
- **Loop detector:** if `last_decision` equals the current `(layer, reason)`, force escalation to human handoff. The fallback itself isn't working. The orchestrator should only record `last_decision` after a real transition has failed (model switch, harness switch, downshift) - not after a same-model clarified retry, which is part of the normal ladder, not a transition.

## Handoff Prompt

```text
Fallback transition requested.

Original request:
<request>

Current state:
<state>

Verified facts and tool results:
<facts>

Failure observed:
<failure>

Fallback target:
<model_or_harness>

Constraints to preserve:
<constraints>

Acceptance criteria:
<criteria>

Continue from the current state. Do not restart unless the state is insufficient.
Call out uncertainty and do not invent missing tool results.
```

## Tool Script

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/skills/fallback-orchestrator/scripts/fallback_decider.py --input fallback-event.json
```

**Input schema:** see "Inputs To Collect" and "Canonical Enums" above. UTF-8 or UTF-8-BOM JSON.

**Output (stdout, JSON):**
- `layer` - one of `model`, `harness`, `both`, `config`
- `action` - string identifier (see script)
- `target` - model name or harness name
- `reason` - plain-English justification
- `handoff_required` - bool
- `notes` - list of strings
- `decision_id` - UUID, also emitted as one-line JSON log to stderr for telemetry

**Exit codes:**
- `0` - decision returned
- `1` - insufficient or invalid inputs (unknown enum, missing required field, negative attempt_count)
- `2` - unrecoverable (config-bail or budget_exhausted)

Fixtures live in `examples/` and are exercised by `scripts/test_fallback_decider.py`.

## Quality Bar

A good fallback decision:

- Avoids infinite retry loops (attempt ceiling + loop detector).
- Preserves task state (handoff packet).
- Chooses the smallest transition that can recover the task.
- Makes CI the final authority for build/test/deploy claims.
- Emits one structured telemetry line per decision.
- Does not hide capability loss from the user.


