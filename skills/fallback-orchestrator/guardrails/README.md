# fallback-orchestrator guardrails

Policies that protect the decider from misuse, runaway cost, stale logs, and vendor drift. Some are enforced inline in `scripts/fallback_decider.py`; others are standalone tools in this directory.

| # | Guardrail | Where enforced | How to verify |
|---|---|---|---|
| 1 | Hard attempt ceiling (MAX_ATTEMPTS=4) | `fallback_decider.py` | `pytest scripts/ -k attempt-ceiling` |
| 2 | Cost-only circuit breaker | `fallback_decider.py` | `pytest scripts/ -k cost_only` |
| 3 | Config-bail returns exit code 2 | `fallback_decider.py` | `pytest scripts/ -k config-bail` |
| 4 | Telemetry log rotation | `guardrails/log_rotation.ps1` (scheduled) | Run script manually; confirms file size cap |
| 5 | No PII in telemetry | `guardrails/pii_lint.py` (CI / periodic) | `python guardrails/pii_lint.py logs/fallback.jsonl` |
| 6 | schema_violation requires json_schema | `fallback_decider.validate()` | `pytest scripts/ -k schema_violation_requires` |
| 7 | Vendor neutrality | `scripts/test_fallback_decider.py::test_vendor_neutrality_identical_decisions` | `pytest scripts/ -k vendor_neutrality` |

## Running the standalone tools

```powershell
# PII lint (read-only; flags suspicious patterns in telemetry)
python .claude\skills\fallback-orchestrator\guardrails\pii_lint.py path\to\fallback.jsonl

# Log rotation (truncates files > 10 MB; keeps 30 daily backups)
powershell -File .claude\skills\fallback-orchestrator\guardrails\log_rotation.ps1 -LogDir D:\projects\project-management\fallback-proxy\logs
```

## Inline guardrails (already in the decider)

- **`MAX_ATTEMPTS = 4`** at the top of `fallback_decider.py` - an absolute hard cap: never more than 4 attempts before a human handoff, regardless of chain length. A shorter `fallback_chain` escalates earlier when exhausted.
- **`CONFIG_FAILURES` set** maps to exit code 2 - never retried. Callers and proxies must respect exit 2 as "stop, surface to user."
- **`DOWNSHIFT_BLOCKERS`** = {tool_use, vision, long_context}. Downshift is permanently blocked when any of these is in `required_capabilities`.
- **schema_violation requires `json_schema`** - enforced in `validate()`. Empty schemas raise validation errors.
- **`weak_output` does NOT bypass the attempt ladder** - it still gets one clarified retry before a switch.

## What is intentionally NOT enforced

- **Caller identity** - the decider trusts whoever supplies the event JSON. If running behind a proxy with multiple callers, the proxy must authenticate.
- **Model-name validity** - model names are opaque strings. Typos produce decisions targeting a non-existent model. Validate at the proxy/caller, not in the decider.
- **Telemetry transport** - the script writes one line to stderr. Where it lands (file, syslog, OTel) is the caller's choice.
