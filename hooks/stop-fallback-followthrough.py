#!/usr/bin/env python3
"""Hook #6 - Stop.

If the turn discussed a model/harness failure but recorded no decider action,
nudge Claude to actually invoke the orchestrator next turn rather than just talk
about it. Best-effort; reads only the tail of the transcript. Always exits 0."""
import json
import os
import re
import sys

FAILURE = re.compile(
    r"\b(timeout|rate.?limit|weak[_ ]?output|schema.?violation|tool.?failure|"
    r"fallback|hallucinat)\b", re.IGNORECASE)
DECISION = re.compile(
    r"(fallback_decider|decision_id|retry_same_model|switch_to_nearest|"
    r"downshift_to|escalate_to_human|switch_to_faster|switch_harness)", re.IGNORECASE)


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except Exception:
        return 0

    path = str(payload.get("transcript_path") or "")
    if not path or not os.path.exists(path):
        return 0

    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-30:]
    except Exception:
        return 0
    blob = "".join(tail)

    if FAILURE.search(blob) and not DECISION.search(blob):
        print("[fallback-orchestrator] A failure was discussed but no decider "
              "action was recorded. If the user wanted recovery, invoke the "
              "fallback-orchestrator next turn.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
