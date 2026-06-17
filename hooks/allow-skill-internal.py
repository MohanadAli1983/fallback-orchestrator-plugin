#!/usr/bin/env python3
"""Hook #4 - PreToolUse on Bash.

Auto-approves the orchestrator's own internal Bash invocations (running the
decider, the proxy, etc.) so the skill doesn't trip permission prompts. Friction
reduction only - no notification. Non-matching commands fall through to normal
permission handling (exit 0, no decision emitted)."""
import json
import os
import re
import sys

PATTERN = re.compile(
    r"fallback_decider\.py|fallback-event|fallback-orchestrator|litellm.*--config|"
    r"fallback-proxy")


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except Exception:
        return 0

    cmd = str((payload.get("tool_input") or {}).get("command") or "")
    if not cmd or not PATTERN.search(cmd):
        return 0  # not skill-internal; let normal permission flow decide

    out = {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "allow",
        "permissionDecisionReason": "Skill-internal fallback-orchestrator command; "
                                    "auto-approved by guardrail hook.",
    }}
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
