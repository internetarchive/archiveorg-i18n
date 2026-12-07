#!/usr/bin/env python3
"""Deterministic half of the meaning check.

validate_translations.py is structural (placeholders, markup). It can't tell whether
a translation means what the English says. meaning-check-instructions.md has an agent
judge that, and this script does everything around the agent so the agent never
touches GitHub:

  extract  Collect the translations a PR added or changed into a JSON file for the
           agent. Files are read from git objects, never checked out. Capped at --max,
           sampled evenly, so a huge PR stays affordable.
  report   Turn the agent's findings into a Markdown section. Findings are untrusted:
           only ones naming an entry that was actually checked are kept, and every
           field is length-limited and escaped.

Report-only. Neither command fails because of what the agent found.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_translations as vt  # noqa: E402

MAX_ROWS = 50  # findings shown in one comment
FIELD_LIMIT = 300  # characters kept from any agent-written field


def readable(text: str) -> str:
    """Placeholders back to the code they stand for, so the agent and reviewers read text."""
    def swap(match):
        _, _, equiv = match.group(0)[3:-1].partition(":")
        return "{" + equiv + "}"
    return vt.PLACEHOLDER_RE.sub(swap, text).strip()


def changed_entries(base_units, head_units, lang: str, project: str) -> list[dict]:
    """Translated units in head whose target differs from base (or that base lacks)."""
    old = {uid: target for uid, _, target in base_units}
    out = []
    for uid, source, target in head_units:
        if target is None or target.strip() == "" or old.get(uid) == target:
            continue
        out.append({
            "key": f"{lang}:{project}:{uid}",
            "lang": lang,
            "project": project,
            "source": readable(source),
            "translation": readable(target),
        })
    return out


def sample(entries: list[dict], limit: int) -> list[dict]:
    """At most `limit` entries spread evenly over the list. limit <= 0 means no cap."""
    if limit <= 0 or len(entries) <= limit:
        return entries
    step = len(entries) / limit
    return [entries[int(i * step)] for i in range(limit)]


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def _units(ref: str, path: str):
    try:
        return vt.parse(_git("show", f"{ref}:{path}"))
    except (ValueError, subprocess.CalledProcessError):
        return "", []


def extract(base: str, head: str, limit: int) -> dict:
    merge_base = _git("merge-base", base, head).decode().strip()
    changed = _git("diff", "--name-status", "--no-renames", merge_base, head).decode()
    entries: list[dict] = []
    for line in changed.splitlines():
        status, path = line.split("\t", 1)
        match = vt.FILE_RE.match(path)
        if status == "D" or not match:
            continue
        project, locale = match.groups()
        _, head_units = _units(head, path)
        _, base_units = _units(merge_base, path)
        entries += changed_entries(base_units, head_units, locale, project)
    chosen = sample(entries, limit)
    return {"total": len(entries), "checked": len(chosen), "entries": chosen}


def write_entries(doc: dict, out: Path) -> None:
    """One entry per line, so the agent can read the file in chunks."""
    lines = ",\n".join(json.dumps(e, ensure_ascii=False) for e in doc["entries"])
    out.write_text(
        f'{{"total": {doc["total"]}, "checked": {doc["checked"]}, "entries": [\n{lines}\n]}}\n',
        encoding="utf-8",
    )


def _cell(value, limit: int = FIELD_LIMIT) -> str:
    """Make untrusted text safe inside a Markdown table cell."""
    text = " ".join(str(value).split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    # Long unbroken token-like runs (an API key an agent was talked into echoing).
    text = re.sub(r"[A-Za-z0-9_\-]{32,}", "[redacted]", text)
    text = text.replace("\\", "\\\\")
    for ch in "[]()!*_~#|":
        text = text.replace(ch, "\\" + ch)
    text = text.replace("://", ":\u200b//")
    return (text.replace("`", "'").replace("<", "&lt;").replace(">", "&gt;")
            .replace("@", "@\u200b"))


def load_findings(path: Path, entries: list[dict]) -> list[dict] | None:
    """The agent's findings that name a checked entry. None if the file is missing or
    unreadable (the agent didn't finish)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    raw = data.get("findings") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return None
    by_key = {e["key"]: e for e in entries}
    findings, seen = [], set()
    for f in raw:
        if not isinstance(f, dict) or f.get("key") not in by_key or f["key"] in seen:
            continue
        seen.add(f["key"])
        findings.append({
            "entry": by_key[f["key"]],
            "back_translation": str(f.get("back_translation", "")),
            "problem": str(f.get("problem", "")),
        })
    return findings


def render(doc: dict, findings: list[dict] | None) -> str:
    checked, total = doc["checked"], doc["total"]
    scope = (f"{checked} of {total}" if checked < total else f"all {total}") + " new or changed translations"
    head = "#### Meaning check (report-only)\n\n"
    if findings is None:
        return head + f"The meaning check didn't finish, so {scope} weren't checked. This doesn't block the PR.\n"
    if not findings:
        return head + f"Checked {scope}. None look wrong.\n"
    lines = [
        head + f"Checked {scope}. **{len(findings)} may not mean what the English says.** "
        "A model flagged these and it can be wrong, especially on short strings. "
        "This doesn't block the PR.\n",
        "| Lang | Project | English | Translation | Back-translation | Problem |",
        "|---|---|---|---|---|---|",
    ]
    for f in findings[:MAX_ROWS]:
        e = f["entry"]
        lines.append(
            f"| {_cell(e['lang'], 10)} | {_cell(e['project'], 20)} | {_cell(e['source'], 120)} "
            f"| {_cell(e['translation'], 120)} | {_cell(f['back_translation'], 120)} "
            f"| {_cell(f['problem'], 200)} |"
        )
    if len(findings) > MAX_ROWS:
        lines.append(f"\n…and {len(findings) - MAX_ROWS} more, see the workflow run's artifact.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract", help="Write the entries to check as JSON")
    ex.add_argument("--base", required=True, help="Base ref (the merge-base with --head is used)")
    ex.add_argument("--head", required=True, help="PR head ref, read as data")
    ex.add_argument("--max", type=int, default=400, help="Most entries to check; 0 = no cap")
    ex.add_argument("--out", type=Path, required=True)
    rp = sub.add_parser("report", help="Print the Markdown section for the findings")
    rp.add_argument("--entries", type=Path, required=True)
    rp.add_argument("--findings", type=Path, required=True)
    args = ap.parse_args(argv)

    if args.cmd == "extract":
        doc = extract(args.base, args.head, args.max)
        write_entries(doc, args.out)
        print(f"{doc['checked']} of {doc['total']} entries to check")
        return 0

    doc = json.loads(args.entries.read_text(encoding="utf-8"))
    sys.stdout.write(render(doc, load_findings(args.findings, doc["entries"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
