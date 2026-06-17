#!/usr/bin/env python3
"""Hook #3 - UserPromptSubmit.

Detects quality-failure language in the user's prompt (weak / wrong /
hallucinated / ...) and injects additional context nudging Claude to route the
turn through the fallback-orchestrator (failure_layer=model,
failure_reason=weak_output) before answering."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _toast import show_toast  # noqa: E402

PATTERN = re.compile(
    r"\b(weak|wrong|hallucinat|missed|that's not right|not correct|bad answer|"
    r"off the mark|made up|fabricat)\b", re.IGNORECASE)

CONTEXT = (
    "[fallback-orchestrator] The user flagged the previous assistant turn as "
    "low-quality (weak_output). Before answering: invoke the fallback-orchestrator "
    "skill with failure_layer=model, failure_reason=weak_output, and an "
    "attempt_count reflecting how many tries have already happened. Follow its "
    "decision (clarified retry vs. switch).")


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except Exception:
        return 0

    prompt = str(payload.get("prompt") or "")
    if not prompt or not PATTERN.search(prompt):
        return 0

    out = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                  "additionalContext": CONTEXT}}
    print(json.dumps(out))
    show_toast("Fallback Orchestrator: weak output flagged",
               "Routing through the fallback decider before responding.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
