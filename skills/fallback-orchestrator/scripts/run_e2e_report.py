"""End-to-end test of fallback-orchestrator decider across canonical scenarios.

Runs each fixture under examples/ through the decider, captures stdout/stderr/exit
code, and emits a PDF report summarizing the results.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak,
)

SKILL_DIR = Path(__file__).resolve().parent.parent
DECIDER = SKILL_DIR / "scripts" / "fallback_decider.py"
EXAMPLES = SKILL_DIR / "examples"
OUT_PDF = SKILL_DIR / "fallback_orchestrator_test_report.pdf"

# (fixture, scenario name, expected layer, expected action substring, expected exit code)
SCENARIOS = [
    ("fallback-event.example.json",        "Baseline: model timeout, attempt 1",          "model",   "switch_to_nearest_equivalent_model", 0),
    ("model-timeout-first-attempt.json",   "Model timeout on first attempt",              "model",   "retry",                              0),
    ("model-weak-output-retry-exhausted.json", "Weak output after retries exhausted",     "model",   "switch",                             0),
    ("schema-violation.json",              "Schema violation -> same-model retry",        "model",   "retry",                              0),
    ("routine-downshift.json",             "Routine task -> downshift to cheaper model",  "model",   "downshift",                          0),
    ("attempt-ceiling.json",               "Attempt ceiling reached -> escalate",         None,      "handoff",                            0),
    ("loop-detected.json",                 "Loop detector -> force human handoff",        None,      "handoff",                            0),
    ("harness-ci-failure.json",            "Harness CI failure",                          "harness", "",                                   0),
    ("harness-visual.json",                "Visual issue -> browser/manual",              "harness", "browser",                            0),
    ("both-layers.json",                   "Both layers failing",                         None,      "",                                   0),
    ("config-bail.json",                   "Config bail (never fallback)",                "config",  "",                                   2),
    ("walkthrough-timeout-1.json",         "Walkthrough: timeout step 1",                 "model",   "",                                   0),
    ("walkthrough-timeout-2.json",         "Walkthrough: timeout step 2",                 "model",   "",                                   0),
    ("walkthrough-timeout-3.json",         "Walkthrough: timeout step 3",                 None,      "",                                   0),
    ("walkthrough-mom-weak-1.json",        "Walkthrough: weak output step 1",             "model",   "retry",                              0),
    ("walkthrough-mom-weak-2.json",        "Walkthrough: weak output step 2",             "model",   "switch",                             0),
    ("walkthrough-latency.json",           "Latency budget exceeded",                     None,      "",                                   0),
]


def run_decider(fixture: Path) -> tuple[int, dict | None, str]:
    r = subprocess.run(
        [sys.executable, str(DECIDER), "--input", str(fixture)],
        capture_output=True, text=True,
    )
    decision = None
    if r.stdout.strip():
        try:
            decision = json.loads(r.stdout)
        except json.JSONDecodeError:
            pass
    return r.returncode, decision, (r.stderr or "").strip()


def evaluate(expected_layer, expected_action_sub, expected_exit, exit_code, decision):
    fails = []
    if exit_code != expected_exit:
        fails.append(f"exit={exit_code} (want {expected_exit})")
    if decision:
        if expected_layer and decision.get("layer") != expected_layer:
            fails.append(f"layer={decision.get('layer')} (want {expected_layer})")
        if expected_action_sub and expected_action_sub not in (decision.get("action") or ""):
            fails.append(f"action={decision.get('action')} (want ~{expected_action_sub})")
    return ("PASS", "") if not fails else ("FAIL", "; ".join(fails))


def main() -> int:
    results = []
    for fname, label, exp_layer, exp_action, exp_exit in SCENARIOS:
        path = EXAMPLES / fname
        if not path.exists():
            results.append({"file": fname, "label": label, "status": "SKIP",
                            "detail": "fixture missing", "decision": None, "exit": None})
            continue
        exit_code, decision, stderr = run_decider(path)
        status, detail = evaluate(exp_layer, exp_action, exp_exit, exit_code, decision)
        results.append({"file": fname, "label": label, "status": status, "detail": detail,
                        "decision": decision, "exit": exit_code, "stderr": stderr})

    build_pdf(results)
    passed = sum(1 for r in results if r["status"] == "PASS")
    print(f"Wrote {OUT_PDF}")
    print(f"{passed}/{len(results)} scenarios passed")
    return 0 if passed == len(results) else 1


def build_pdf(results: list[dict]) -> None:
    styles = getSampleStyleSheet()
    h1 = styles["Heading1"]; h2 = styles["Heading2"]; body = styles["BodyText"]
    mono = ParagraphStyle("mono", parent=body, fontName="Courier", fontSize=8, leading=10)

    doc = SimpleDocTemplate(str(OUT_PDF), pagesize=A4,
                            leftMargin=18*mm, rightMargin=18*mm,
                            topMargin=18*mm, bottomMargin=18*mm)
    flow = []

    flow.append(Paragraph("Fallback Orchestrator — End-to-End Test Report", h1))
    flow.append(Paragraph(f"Generated: {datetime.now().isoformat(timespec='seconds')}", body))
    flow.append(Paragraph(f"Skill path: {SKILL_DIR}", body))
    flow.append(Spacer(1, 6))

    passed = sum(1 for r in results if r["status"] == "PASS")
    failed = sum(1 for r in results if r["status"] == "FAIL")
    skipped = sum(1 for r in results if r["status"] == "SKIP")
    flow.append(Paragraph(f"<b>Summary:</b> {passed} passed, {failed} failed, {skipped} skipped "
                          f"(of {len(results)} scenarios)", body))
    flow.append(Spacer(1, 10))

    # Summary table
    rows = [["#", "Scenario", "Status", "Layer", "Action", "Target"]]
    for i, r in enumerate(results, 1):
        d = r["decision"] or {}
        rows.append([
            str(i),
            Paragraph(r["label"], body),
            r["status"],
            d.get("layer", "-"),
            Paragraph(d.get("action", "-") or "-", body),
            Paragraph(d.get("target", "-") or "-", body),
        ])
    tbl = Table(rows, colWidths=[8*mm, 60*mm, 16*mm, 18*mm, 42*mm, 30*mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#23221f")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
        ("FONTSIZE", (0,0), (-1,-1), 8),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("GRID", (0,0), (-1,-1), 0.25, colors.grey),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.HexColor("#faf9f7"), colors.white]),
    ]))
    for i, r in enumerate(results, 1):
        color = colors.HexColor("#0f4024") if r["status"] == "PASS" else (
            colors.HexColor("#a33") if r["status"] == "FAIL" else colors.grey)
        tbl.setStyle(TableStyle([("TEXTCOLOR", (2,i), (2,i), color),
                                 ("FONTNAME", (2,i), (2,i), "Helvetica-Bold")]))
    flow.append(tbl)
    flow.append(PageBreak())

    # Per-scenario detail
    for i, r in enumerate(results, 1):
        flow.append(Paragraph(f"{i}. {r['label']}", h2))
        flow.append(Paragraph(f"<b>Fixture:</b> examples/{r['file']}", body))
        flow.append(Paragraph(f"<b>Status:</b> {r['status']}"
                              + (f" — {r['detail']}" if r['detail'] else ""), body))
        flow.append(Paragraph(f"<b>Exit code:</b> {r['exit']}", body))
        if r["decision"]:
            pretty = json.dumps(r["decision"], indent=2)
            for line in pretty.splitlines():
                flow.append(Paragraph(line.replace(" ", "&nbsp;"), mono))
        else:
            flow.append(Paragraph("<i>No JSON decision on stdout.</i>", body))
        if r.get("stderr"):
            flow.append(Spacer(1, 4))
            flow.append(Paragraph("<b>Telemetry (stderr):</b>", body))
            for line in r["stderr"].splitlines()[:3]:
                flow.append(Paragraph(line.replace(" ", "&nbsp;")[:300], mono))
        flow.append(Spacer(1, 10))

    doc.build(flow)


if __name__ == "__main__":
    sys.exit(main())
