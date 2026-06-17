#!/usr/bin/env python3
"""Hook #5 - SessionStart.

Runs the decider's smoke check against the canonical fixture so a broken install
is caught early. Notifies on FAIL only (PASS is silent to avoid per-session
noise). Always exits 0 - a self-check must never block a session."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _toast import show_toast  # noqa: E402


def _locate():
    """Find (decider, fixture). Works both as an installed plugin (CLAUDE_PLUGIN_ROOT
    set, skill nested under skills/) and as a bare skill directory."""
    roots = []
    env_root = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if env_root:
        roots.append(Path(env_root))
    here = Path(__file__).resolve().parent.parent  # hooks/ -> root
    roots.append(here)
    for root in roots:
        for base in (root / "skills" / "fallback-orchestrator", root):
            decider = base / "scripts" / "fallback_decider.py"
            fixture = base / "examples" / "fallback-event.example.json"
            if decider.exists() and fixture.exists():
                return decider, fixture
    return None, None


def main() -> int:
    decider, fixture = _locate()
    if not decider:
        print("Fallback Orchestrator self-check FAIL: decider or example fixture "
              "not found. Skill is not usable from this session.", file=sys.stderr)
        show_toast("Fallback Orchestrator: self-check FAIL",
                   "Decider or fixture missing. Skill is degraded.")
        return 0

    try:
        r = subprocess.run([sys.executable, str(decider), "--input", str(fixture)],
                           capture_output=True, text=True, timeout=30)
    except Exception as e:
        print(f"Fallback Orchestrator self-check FAIL: {e}", file=sys.stderr)
        show_toast("Fallback Orchestrator: self-check FAIL", f"{e}")
        return 0

    if r.returncode != 0:
        out = (r.stdout or "") + (r.stderr or "")
        print(f"Fallback Orchestrator self-check FAIL (exit={r.returncode}). "
              f"Output: {out.strip()[:300]}", file=sys.stderr)
        show_toast("Fallback Orchestrator: self-check FAIL",
                   f"Decider exited {r.returncode} on the canonical fixture.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
