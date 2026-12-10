#!/usr/bin/env python3
"""Deterministic gate for landing Weblate's translation PR without a person.

weblate-review.yml runs an agent over the PR's translations. The agent's verdict is
data, never an action: this script decides whether a landing is allowed.

The real boundary is deterministic: the diff touches only <project>/<locale>.xlf, and
the caller separately runs scripts/validate_translations.py on the content. Translation
text that clears both is bounded and revertible. The agent is an abuse filter on top.
Only an explicit "reject" blocks. "safe", "unknown", a missing verdict or a malformed
one all let a clean PR through, because an LLM is neither a reliable emitter nor a fair
judge of languages it doesn't speak.

Landing is allowed when BOTH hold:
  1. the verdict is not "reject"
  2. every changed file is <project>/<locale>.xlf (nothing under .github/, scripts/,
     or anywhere else)

Exit 0 = allowed. Exit 1 = not allowed (reason on stderr). Exit 2 = misuse.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

# Same shape as FILE_RE in validate_translations.py, minus folders that hold code.
_CATALOG_RE = re.compile(r"^([A-Za-z0-9_-]+)/[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]+)*\.xlf$")
# Add a project here when it gets its own folder (petabox later).
_PROJECTS = {"offshoot", "elements", "collection-browser"}

SAFE = "safe"
REJECT = "reject"


def parse_verdict(raw: str) -> str:
    """"safe" or "reject" from the agent's JSON, else "unknown"."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return "unknown"
    if not isinstance(data, dict):
        return "unknown"
    verdict = data.get("verdict")
    if not isinstance(verdict, str):
        return "unknown"
    verdict = verdict.strip().lower()
    return verdict if verdict in {SAFE, REJECT} else "unknown"


def is_catalog(path: str) -> bool:
    match = _CATALOG_RE.match(path)
    return bool(match) and match.group(1) in _PROJECTS


def non_catalog_files(changed_files) -> list[str]:
    return [p.strip() for p in changed_files if p.strip() and not is_catalog(p.strip())]


def decide(verdict: str, changed_files) -> tuple[bool, str]:
    files = [f.strip() for f in changed_files if f.strip()]
    if not files:
        return False, "no changed translation files detected"
    offenders = non_catalog_files(files)
    if offenders:
        return False, (
            "PR changes files other than <project>/<locale>.xlf, so a person has to "
            "review it: " + ", ".join(sorted(offenders))
        )
    if verdict == REJECT:
        return False, "agent verdict is 'reject' (abuse identified), held for a person"
    return True, f"diff is translation-only and the agent verdict is {verdict!r} (not a reject)"


def _read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verdict-file", required=True)
    parser.add_argument("--changed-files", required=True, help="One path per line, or '-'.")
    args = parser.parse_args(argv)
    try:
        verdict = parse_verdict(_read(args.verdict_file))
    except OSError as exc:
        print(f"could not read verdict file: {exc}", file=sys.stderr)
        return 2
    try:
        changed = _read(args.changed_files).splitlines()
    except OSError as exc:
        print(f"could not read changed-files: {exc}", file=sys.stderr)
        return 2
    allowed, reason = decide(verdict, changed)
    print(reason, file=sys.stderr)
    return 0 if allowed else 1


if __name__ == "__main__":
    raise SystemExit(main())
