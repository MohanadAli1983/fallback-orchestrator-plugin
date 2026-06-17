"""Generate an explainer PDF for the /fallback-orchestrator skill.

Covers: step-by-step flow, hooks, and guardrails. All table cells are wrapped
Paragraphs so long text reflows instead of truncating.
"""
from __future__ import annotations

from pathlib import Path
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak,
)

OUT = Path(__file__).resolve().parent.parent / "fallback_orchestrator_explainer.pdf"

styles = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=18, spaceAfter=10, textColor=colors.HexColor("#0f4024"))
H2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=13, spaceBefore=10, spaceAfter=6, textColor=colors.HexColor("#23221f"))
BODY = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=10, leading=14, spaceAfter=6)
CELL = ParagraphStyle("Cell", parent=styles["BodyText"], fontSize=9, leading=12)
CELL_BOLD = ParagraphStyle("CellBold", parent=CELL, fontName="Helvetica-Bold")
CODE = ParagraphStyle("Code", parent=styles["Code"], fontSize=8.5, leading=11, backColor=colors.HexColor("#f3f1ec"), borderPadding=6)


def P(t, s=CELL):
    return Paragraph(t, s)


def wrapped_table(headers, rows, col_widths):
    data = [[P(h, CELL_BOLD) for h in headers]]
    for r in rows:
        data.append([P(c, CELL) for c in r])
    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f4024")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9a948a")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#faf9f7")]),
    ]))
    return t


story = []

story.append(Paragraph("/fallback-orchestrator — How It Works", H1))
story.append(Paragraph(f"Generated {datetime.now():%Y-%m-%d %H:%M} &middot; Skill base: <font face='Courier'>C:\\Users\\faisa\\.claude\\skills\\fallback-orchestrator</font>", BODY))
story.append(Spacer(1, 6))

story.append(Paragraph("1. Purpose", H2))
story.append(Paragraph(
    "The fallback-orchestrator is a deterministic decision script that chooses the next "
    "recovery step when an LLM call or its execution harness underperforms. It treats "
    "model names as configuration (so it works across Claude, GPT, Gemini, etc.) and emits "
    "a single structured JSON decision per invocation. The skill itself is just the "
    "rulebook plus six event hooks and seven guardrails wrapped around the script.",
    BODY))

story.append(Paragraph("2. Step-by-Step Flow", H2))
steps = [
    ("1. Trigger",
     "Auto-invoked when the conversation surfaces an LLM error (timeout, 429, 5xx, 529, "
     "schema/JSON parse failure, context overflow), a quality complaint ('wrong/weak/"
     "hallucinated'), a harness signal (tool errors, ENOENT, failing tests, red CI), a "
     "cost/latency budget concern, or a direct user request to fall back."),
    ("2. Reliability self-check",
     "On first invocation per session the skill runs the decider against the bundled "
     "example fixture. If the script can't be executed or exits non-zero on a valid input, "
     "the skill aborts and reports the breakage instead of hand-rolling an answer."),
    ("3. Input collection",
     "Caller assembles an event JSON: task_type, failure_layer, failure_reason, "
     "primary_model + equivalent_model + cheaper_model, current_harness, attempt_count, "
     "required_capabilities, optional cost/latency budgets, optional last_decision (for "
     "loop detection), plus a state summary and verified facts."),
    ("4. Validation",
     "fallback_decider.validate() rejects unknown enums, negative attempt_count, missing "
     "required fields, and schema_violation events that omit a json_schema capability. "
     "Invalid input exits with code 1."),
    ("5. Config-bail short-circuit",
     "If failure_reason is in CONFIG_FAILURES (invalid_credentials, missing_api_key, "
     "malformed_request, policy_refusal, cancelled), the script exits 2 immediately — "
     "these are never recoverable by retry."),
    ("6. Budget evaluation",
     "If both cost and latency budgets are exhausted, return a partial result with reason "
     "'budget_exhausted'. If only latency is blown, switch to a faster equivalent. "
     "Cost-only is a soft hint toward downshift but does not force it."),
    ("7. Loop detection",
     "If last_decision equals the current (layer, reason), force escalation to human "
     "handoff — the fallback strategy itself is failing. last_decision is only set after "
     "a real transition has failed, not after a same-model clarified retry."),
    ("8. Attempt ladder",
     "attempt_count == 0 → retry same model with clearer constraints. "
     "attempt_count == 1 → switch to nearest equivalent model (or harness if failure_layer "
     "is harness). attempt_count >= 2 → stop retrying; escalate to chat / CI / human."),
    ("9. Capability-aware routing",
     "Downshift to the cheaper model is permanently blocked when required_capabilities "
     "contains tool_use, vision, or long_context. Schema-violation events get one same-"
     "model retry with the schema attached before any switch."),
    ("10. Harness routing",
     "If failure_layer is harness: visual/auth/deploy → browser/manual; tool/repo/env "
     "failures → Claude/chat for diagnosis; CI is the final authority for build/test/"
     "deploy claims. If both layers failed, harness is resolved first, then model within it."),
    ("11. Decision output",
     "Stdout receives a JSON object: {decision_id, layer, action, target, reason, "
     "handoff_required, notes}. A one-line structured log goes to stderr for telemetry. "
     "Exit codes: 0 normal, 1 invalid input, 2 unrecoverable."),
    ("12. Handoff packet",
     "When handoff_required is true, the caller assembles the canonical handoff prompt: "
     "original request, current state, verified facts, observed failure, fallback target, "
     "constraints, and acceptance criteria — so the next model/harness continues rather "
     "than restarts."),
]
story.append(wrapped_table(["Step", "What happens"], steps, [40 * mm, 130 * mm]))

story.append(PageBreak())
story.append(Paragraph("3. Hooks", H2))
story.append(Paragraph(
    "Six PowerShell hooks register against Claude Code events in settings.local.json. "
    "They surface signals the decider needs and enforce skill hygiene. Toasts use the "
    "built-in WinRT notification manager; failures are swallowed so a broken toast never "
    "breaks a hook.",
    BODY))
hooks = [
    ("1", "harness-failure-detect.ps1", "PostToolUse",
     "Bash, Edit, Write",
     "Watches tool output for Permission denied / ENOENT / command not found / etc. "
     "Raises a toast so the user (and the model) sees a harness signal in real time."),
    ("2", "repeated-tool-failure.ps1", "PostToolUse", "* (all tools)",
     "Per-session counter in hooks/state/&lt;session_id&gt;.json. After 3 consecutive "
     "failures of the same tool, toasts AND blocks the tool — forcing a harness "
     "fallback decision instead of an infinite retry."),
    ("3", "weak-output-trigger.ps1", "UserPromptSubmit",
     "Regex on weak/wrong/hallucinated/missed-the-point phrasing",
     "Detects subjective quality complaints from the user and toasts to invoke the "
     "orchestrator for a clarified-retry → model-switch decision."),
    ("4", "allow-skill-internal.ps1", "PreToolUse", "Bash",
     "Silent auto-approve for the skill's own internal commands (python decider invocations, "
     "guardrail scripts). Keeps the self-check and built-in tests from hitting permission "
     "prompts."),
    ("5", "session-start-selfcheck.ps1", "SessionStart", "—",
     "Runs the reliability self-check at session start. Toasts only on FAIL so a healthy "
     "skill stays quiet."),
    ("6", "stop-fallback-followthrough.ps1", "Stop", "—",
     "On session stop, checks whether the last decision's handoff packet was actually "
     "produced. Writes diagnostics to stderr (no toast) so missed follow-through shows up "
     "in telemetry."),
]
story.append(wrapped_table(
    ["#", "File", "Event", "Matcher", "What it does"],
    hooks,
    [10 * mm, 38 * mm, 22 * mm, 30 * mm, 70 * mm],
))

story.append(Spacer(1, 8))
story.append(Paragraph("4. Guardrails", H2))
story.append(Paragraph(
    "Seven policies protect the decider from misuse, runaway cost, stale logs, and vendor "
    "drift. Five are enforced inline in fallback_decider.py; two are standalone tools.",
    BODY))
guards = [
    ("1", "Hard attempt ceiling (MAX_ATTEMPTS = 2)",
     "Inline in fallback_decider.py",
     "Prevents infinite retry loops. Raising it would mask the real failure upstream."),
    ("2", "Cost-only circuit breaker",
     "Inline in fallback_decider.py",
     "Cost pressure alone never forces a downshift if capabilities are required; instead "
     "it nudges toward the cheaper model only when the task is genuinely routine."),
    ("3", "Config-bail → exit code 2",
     "Inline in fallback_decider.py",
     "invalid_credentials / missing_api_key / malformed_request / policy_refusal / "
     "cancelled never retry. Callers must respect exit 2 as 'stop and surface to user.'"),
    ("4", "Telemetry log rotation",
     "guardrails/log_rotation.ps1 (scheduled task)",
     "Truncates fallback.jsonl above 10 MB and keeps 30 daily backups, so unbounded "
     "telemetry can never fill the disk."),
    ("5", "No PII in telemetry",
     "guardrails/pii_lint.py (CI / periodic)",
     "Read-only scanner that flags suspicious patterns (emails, tokens, credit-card-like "
     "digits) in the telemetry stream before logs leave the machine."),
    ("6", "schema_violation requires json_schema",
     "fallback_decider.validate()",
     "An event claiming a JSON-schema failure must declare json_schema in "
     "required_capabilities. Empty/absent schemas raise validation errors so the wrong "
     "fallback path can't be selected."),
    ("7", "Vendor neutrality",
     "scripts/test_fallback_decider.py::test_vendor_neutrality_identical_decisions",
     "Property test: swapping model-name strings for any other vendor's must produce an "
     "identical decision. Locks in the rule that model names are configuration, not logic."),
]
story.append(wrapped_table(
    ["#", "Guardrail", "Where enforced", "What it prevents"],
    guards,
    [10 * mm, 50 * mm, 45 * mm, 65 * mm],
))

story.append(Spacer(1, 8))
story.append(Paragraph("5. Intentionally NOT Enforced", H2))
not_enforced = [
    ("Caller identity",
     "The decider trusts whoever supplies the event JSON. Multi-tenant proxies must "
     "authenticate the caller themselves."),
    ("Model-name validity",
     "Model names are opaque strings. A typo will produce a decision targeting a "
     "non-existent model. Validate at the proxy/caller, not in the decider."),
    ("Telemetry transport",
     "The script writes a single JSON line to stderr. Whether that lands in a file, "
     "syslog, or an OpenTelemetry collector is the caller's choice."),
]
story.append(wrapped_table(["Area", "Rationale"], not_enforced, [45 * mm, 125 * mm]))

story.append(Spacer(1, 10))
story.append(Paragraph("6. Minimal Invocation", H2))
story.append(Paragraph(
    "python %USERPROFILE%\\.claude\\skills\\fallback-orchestrator\\scripts\\fallback_decider.py "
    "--input event.json",
    CODE))

doc = SimpleDocTemplate(
    str(OUT), pagesize=A4,
    leftMargin=18 * mm, rightMargin=18 * mm,
    topMargin=18 * mm, bottomMargin=18 * mm,
    title="/fallback-orchestrator Explainer",
)
doc.build(story)
print(f"Wrote {OUT}")
