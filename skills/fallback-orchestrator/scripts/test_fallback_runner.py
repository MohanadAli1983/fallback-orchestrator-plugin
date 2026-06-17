"""End-to-end fallback ladder test.

Calls models in sequence via OpenRouter. First tier is force-failed with a
deliberately bad model ID. On each failure, the decider picks the next target.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CHAIN_FILE = SKILL_DIR / "examples" / "claude-primary-chain.json"
DECIDER = SKILL_DIR / "scripts" / "fallback_decider.py"

# Force-fail the first tier by aliasing claude-opus-4-7 to a bogus model id.
FORCE_FAIL = {"anthropic/claude-opus-4.7": "anthropic/claude-does-not-exist-99"}

PROMPT = "Reply with the single word: PONG"


def call_openrouter(model: str, api_key: str) -> tuple[bool, str]:
    real_model = FORCE_FAIL.get(model, model)
    body = json.dumps({
        "model": real_model,
        "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": 20,
    }).encode()
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
        if "choices" in data and data["choices"]:
            content = data["choices"][0].get("message", {}).get("content")
            if content:
                return True, content.strip()
            return False, f"empty content (provider returned null): {str(data)[:200]}"
        return False, f"no choices: {data}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode(errors='replace')[:200]}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def ask_decider(chain: list[str], current: str, attempts: int) -> str | None:
    event = {
        "task_type": "coding",
        "failure_layer": "model",
        "failure_reason": "unavailable",
        "fallback_chain": chain,
        "primary_model": current,
        "current_harness": "Codex/agentic",
        "attempt_count": attempts,
        "required_capabilities": [],
    }
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(event, f)
        path = f.name
    try:
        r = subprocess.run(
            [sys.executable, str(DECIDER), "--input", path],
            capture_output=True, text=True,
        )
    finally:
        os.unlink(path)
    if r.returncode != 0:
        return None
    decision = json.loads(r.stdout)
    target = decision.get("target")
    if target in {"human", "Codex/agentic", "CI", "browser/manual"}:
        return None
    if target not in chain:
        return None  # decider returned a placeholder; chain is exhausted
    return target


def main() -> int:
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        print("ERROR: OPENROUTER_API_KEY not set in process environment.", file=sys.stderr)
        return 2
    chain = json.loads(CHAIN_FILE.read_text(encoding="utf-8-sig"))["fallback_chain"]
    print(f"Chain ({len(chain)} tiers):")
    for i, m in enumerate(chain, 1):
        tag = "  [force-fail]" if m in FORCE_FAIL else ""
        print(f"  {i}. {m}{tag}")
    print()

    current = chain[0]
    attempts = 1  # set to 1 so decider goes straight to switch, no retry loop
    for step in range(1, len(chain) + 2):
        print(f"--- step {step}: calling {current}")
        ok, output = call_openrouter(current, api_key)
        if ok:
            print(f"    SUCCESS -> {output!r}")
            print(f"\nLadder resolved at tier {chain.index(current) + 1}: {current}")
            return 0
        print(f"    FAIL    -> {output}")
        nxt = ask_decider(chain, current, attempts)
        if not nxt or nxt == current:
            print("\nDecider escalated / chain exhausted.")
            return 1
        print(f"    decider -> {nxt}")
        current = nxt
    return 1


if __name__ == "__main__":
    sys.exit(main())
