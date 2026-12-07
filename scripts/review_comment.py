#!/usr/bin/env python3
"""Builds the single PR comment for weblate-review.yml.

Everything read from the agent's files is untrusted, so it's parsed defensively and
escaped before it goes into Markdown. Runs no agent and calls no API.

Usage: review_comment.py --verdict review-verdict.json --agent-status STATUS
         [--meaning-entries F --meaning-findings F] --outcome TEXT
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import meaning_check as mc  # noqa: E402


MARKER = "<!-- weblate-review -->"


def load_verdict(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError
        return data
    except (OSError, ValueError):
        return {"verdict": "unknown", "summary": "No usable verdict was produced."}


def build(verdict: dict, agent_status: str, meaning: str, outcome: str) -> str:
    name = str(verdict.get("verdict", "unknown")).strip().lower()
    if name not in {"safe", "reject", "unknown"}:
        name = "unknown"
    lines = [MARKER, f"### Translation review: `{name}`", ""]
    if agent_status != "ran":
        lines += [f"_{mc._cell(agent_status, 200)}_", ""]
    summary = mc._cell(verdict.get("summary", ""), 400)
    if summary:
        lines += [summary, ""]
    issues = verdict.get("issues") if isinstance(verdict.get("issues"), list) else []
    for it in issues[:10]:
        if isinstance(it, dict):
            lines.append(
                f"- `{mc._cell(it.get('lang', '?'), 10)}` {mc._cell(it.get('msgid', ''), 120)}: "
                f"{mc._cell(it.get('problem', ''), 200)}"
            )
    if issues:
        lines.append("")
    if meaning:
        lines += [meaning.rstrip(), ""]
    lines.append(f"_{mc._cell(outcome, 500)}_")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verdict", type=Path, required=True)
    ap.add_argument("--agent-status", default="ran")
    ap.add_argument("--meaning-entries", type=Path)
    ap.add_argument("--meaning-findings", type=Path)
    ap.add_argument("--outcome", required=True)
    args = ap.parse_args(argv)

    meaning = ""
    if args.agent_status == "ran" and args.meaning_entries and args.meaning_entries.exists():
        try:
            doc = json.loads(args.meaning_entries.read_text(encoding="utf-8"))
            if doc.get("checked"):
                findings = None
                if args.meaning_findings:
                    findings = mc.load_findings(args.meaning_findings, doc["entries"])
                meaning = mc.render(doc, findings)
        except Exception:
            meaning = "#### Meaning check (report-only)\n\nThe meaning check results couldn't be read. This doesn't block the PR.\n"
    sys.stdout.write(build(load_verdict(args.verdict), args.agent_status, meaning, args.outcome))
    return 0


if __name__ == "__main__":
    sys.exit(main())
