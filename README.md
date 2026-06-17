# Fallback Orchestrator (Claude Code plugin)

Deterministic, two-layer fallback for any LLM workflow. When a model or harness
fails, it classifies the failure, walks a provider-agnostic fallback chain up to
a **hard 4-attempt ceiling**, gates irreversible steps behind a human, and
preserves state across every transition. **It routes deterministically — it never
hand-rolls the recovery.**

## What's inside

| Component | Purpose |
|---|---|
| `skills/fallback-orchestrator/` | The skill: `SKILL.md` (router), the deterministic `fallback_decider.py` + tests, decision fixtures, guardrails, docs. |
| `agents/fallback-router.md` | Gathers the failure event, runs the decider, **executes** its decision (retry / switch / downshift / escalate). |
| `agents/failure-triage.md` | Classifies an ambiguous failure into the canonical enums → event JSON (read-only). |
| `agents/handoff-packager.md` | Builds the structured handoff packet on a harness switch or human escalation (drafts only). |
| `agents/telemetry-analyst.md` | Summarizes the decision log — escalation rate, chain health, loops (read-only). |
| `hooks/` | 6 cross-platform Python hooks (see below) + `hooks.json`. |

## Hooks (cross-platform Python)

| Hook | Event | Effect |
|---|---|---|
| `harness-failure-detect.py` | PostToolUse (Bash/Edit/Write) | notify on permission-denied / ENOENT / … |
| `repeated-tool-failure.py` | PostToolUse (*) | block a tool after 3 consecutive failures |
| `weak-output-trigger.py` | UserPromptSubmit | route through the decider when you flag a weak/wrong answer |
| `allow-skill-internal.py` | PreToolUse (Bash) | auto-approve the skill's own internal commands |
| `session-start-selfcheck.py` | SessionStart | run the decider self-check; notify on FAIL only |
| `stop-fallback-followthrough.py` | Stop | nudge if a failure was discussed but no decision was recorded |

Notifications are best-effort (Windows toast / macOS `osascript` / Linux
`notify-send`) and never break a hook. Set `FALLBACK_NO_TOAST=1` to silence them.

## Requirements

- **Python 3** available as `python3` on PATH (the hooks and decider are pure
  stdlib — no third-party packages needed at runtime).

## Install

```
/plugin marketplace add <your-marketplace>
/plugin install fallback-orchestrator@<your-marketplace>
```

`${CLAUDE_PLUGIN_ROOT}` resolves all internal paths, so the plugin works from any
install location on Windows, macOS, and Linux.

## Activation model

The orchestrator is **reactive** — it activates on a failure signal (or when you
ask for a retry/fallback strategy), not on a schedule. Session start only runs
the lightweight self-check hook; there is intentionally no session-start agent.

## Verify

```
python3 skills/fallback-orchestrator/scripts/fallback_decider.py \
  --input skills/fallback-orchestrator/examples/fallback-event.example.json
python3 -m pytest skills/fallback-orchestrator/scripts/test_fallback_decider.py -q
```

## Known portability follow-up

`skills/fallback-orchestrator/guardrails/log_rotation.ps1` is still PowerShell
(a standalone, scheduled maintenance tool — not one of the runtime hooks). Port
it to Python if you need log rotation on macOS/Linux. `pii_lint.py` is already
cross-platform.
