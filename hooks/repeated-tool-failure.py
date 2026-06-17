#!/usr/bin/env python3
"""Hook #2 - PostToolUse on any tool.

Tracks per-session, per-tool consecutive failures in hooks/state/<session>.json.
On a success the counter resets; at >= 3 consecutive failures it emits a hard
signal + notification and exits 2 to block further use of that tool until the
approach changes (then clears the counter so one retry is allowed)."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _toast import show_toast  # noqa: E402

THRESHOLD = 3


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read())
    except Exception:
        return 0

    session = str(payload.get("session_id") or "")
    tool = str(payload.get("tool_name") or "")
    if not session or not tool:
        return 0

    state_dir = Path(__file__).resolve().parent / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file = state_dir / f"{session}.json"

    state = {}
    if state_file.exists():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8")) or {}
        except Exception:
            state = {}

    exit_code = 0
    tr = payload.get("tool_response") or {}
    if tr.get("exit_code") is not None:
        try:
            exit_code = int(tr["exit_code"])
        except (TypeError, ValueError):
            exit_code = 0

    if exit_code == 0:
        state.pop(tool, None)
    else:
        state[tool] = int(state.get(tool, 0)) + 1

    state_file.write_text(json.dumps(state), encoding="utf-8")
    count = int(state.get(tool, 0))

    if count >= THRESHOLD:
        print(f"Loop detected: {tool} failed {count} times in a row. Switch "
              f"harness (Claude/chat for diagnosis or CI for truth) before "
              f"retrying. Invoke the fallback-orchestrator if uncertain which "
              f"path.", file=sys.stderr)
        show_toast("Fallback Orchestrator: tool loop blocked",
                   f"{tool} failed {count} times. Switch harness before retrying.")
        state.pop(tool, None)  # clear so user can retry once after handling
        state_file.write_text(json.dumps(state), encoding="utf-8")
        return 2  # block the repeated tool call; approach must change

    return 0


if __name__ == "__main__":
    sys.exit(main())
