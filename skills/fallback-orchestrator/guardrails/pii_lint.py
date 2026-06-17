"""Scan a fallback telemetry jsonl file for suspicious PII patterns.

Usage:  python pii_lint.py <path-to-fallback.jsonl>
Exit:   0 = clean, 1 = findings, 2 = read error
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# Conservative patterns. Tuned for telemetry, not for full PII detection.
PATTERNS: dict[str, re.Pattern] = {
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "api_key_anthropic": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "api_key_openai": re.compile(r"sk-[A-Za-z0-9]{20,}"),
    "bearer_token": re.compile(r"Bearer\s+[A-Za-z0-9._\-]+"),
    "credit_card_like": re.compile(r"\b(?:\d[ -]?){13,19}\b"),
    "long_message_field": re.compile(r'"(messages|prompt|content|text)"\s*:\s*"[^"]{200,}"'),
}

ALLOWED_FIELDS = {
    "decision_id", "layer", "action", "target", "reason",
    "from_harness", "from_model", "failure_layer", "failure_reason", "attempt_count",
}


def lint_line(line: str, lineno: int) -> list[str]:
    findings: list[str] = []
    for name, pattern in PATTERNS.items():
        if pattern.search(line):
            findings.append(f"line {lineno}: matched {name}")
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        findings.append(f"line {lineno}: not valid JSON")
        return findings
    extra_fields = set(obj) - ALLOWED_FIELDS
    if extra_fields:
        findings.append(f"line {lineno}: unexpected fields present: {sorted(extra_fields)}")
    return findings


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python pii_lint.py <path-to-jsonl>", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"cannot read {path}: {exc}", file=sys.stderr)
        return 2
    all_findings: list[str] = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        all_findings.extend(lint_line(line, n))
    if all_findings:
        for f in all_findings:
            print(f)
        return 1
    print(f"clean: {path} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
