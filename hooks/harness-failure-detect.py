#!/usr/bin/env python3
"""Hook #1 - PostToolUse on Bash/Edit/Write.

Detects harness-layer failures (Permission denied / ENOENT / command not found /
etc.) in a tool's response and surfaces a system message + desktop notification
suggesting the fallback-orchestrator. Never blocks (exit 0 always)."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _toast import show_toast  # noqa: E402

PATTERN = re.compile(
    r"Permission denied|ENOENT|command not found|No such file|cannot access|"
    r"Access is denied|operation not permitted")


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except Exception:
        return 0  # malformed input - never block

    tr = payload.get("tool_response") or {}
    stderr = str(tr.get("stderr") or "")
    exit_code = 0
    if tr.get("exit_code") is not None:
        try:
            exit_code = int(tr["exit_code"])
        except (TypeError, ValueError):
            exit_code = 0

    if exit_code == 0 and not stderr:
        return 0
    if not PATTERN.search(stderr):
        return 0

    tool = payload.get("tool_name", "")
    print(f"Harness-layer signal detected on {tool}. Consider invoking the "
          f"fallback-orchestrator skill with failure_layer: harness, "
          f"failure_reason: tool_failure.", file=sys.stderr)
    show_toast("Fallback Orchestrator: harness signal",
               f"{tool} failed with a harness-level error. Consider switching "
               f"harness (chat / CI) before retrying.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
