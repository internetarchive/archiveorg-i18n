#!/usr/bin/env python3
"""Checks the translation files a pull request changes.

The rules are the ones offshoot applies when it pulls this repo
(support/scripts/i18n-validate.mts): the file parses as XLIFF 1.2, every
translated unit is plain text plus the same placeholders and markup as its
source, and nothing else is in there. Files are read from git objects, never
checked out or run.

Usage: validate_translations.py BASE_SHA HEAD_SHA [HEAD_REF]
"""
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

MAX_BYTES = 2 * 1024 * 1024
MAX_ATTRIBUTES_PER_TAG = 30
FILE_RE = re.compile(r"^([A-Za-z0-9_-]+)/([A-Za-z]{2,3}(?:[-_][A-Za-z0-9]+)*)\.xlf$")
PLACEHOLDER_RE = re.compile(r"\x00x:[^\x00]*\x00")
TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")
EQUIV_CODE_RE = re.compile(r"\$\{[^}]*\}")
MARKUP_RE = re.compile(r"[<>`'\"\\]")


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True
    ).stdout


def local(tag):
    return tag.rsplit("}", 1)[-1]


def flatten(node):
    """Text with each <x/> as a NUL-delimited token. Anything else raises."""
    out = node.text or ""
    for child in node:
        if local(child.tag) != "x":
            raise ValueError(f"unexpected <{local(child.tag)}> element")
        if len(child) or (child.text or "").strip():
            raise ValueError("an <x> placeholder has content")
        pid = child.get("id", "").replace(":", "_").replace("\x00", "_")
        equiv = child.get("equiv-text", "").replace("\x00", "")
        out += f"\x00x:{pid}:{equiv}\x00" + (child.tail or "")
    return out


def parse(xml_bytes):
    """Returns (target_language, [(id, source, target or None)]). Raises ValueError."""
    if len(xml_bytes) > MAX_BYTES:
        raise ValueError("file is too large")
    xml = xml_bytes.decode("utf-8", errors="replace")
    if re.search(r"<!DOCTYPE|<!ENTITY", xml, re.I):
        raise ValueError("DOCTYPE and ENTITY declarations are not allowed")
    if re.search(r"<(group|alt-trans)[\s>/]", xml, re.I):
        raise ValueError("<group> and <alt-trans> are not allowed")
    if re.search(r"<!--|<\?(?!xml[\s?])", xml):
        raise ValueError("comments and processing instructions are not allowed")
    for tag in re.findall(r"<[A-Za-z][^<>]*>", xml):
        if tag.count("=") > MAX_ATTRIBUTES_PER_TAG:
            raise ValueError("a tag has too many attributes")
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise ValueError(f"XML does not parse: {e}")
    if local(root.tag) != "xliff":
        raise ValueError("root element is not <xliff>")
    if root.get("version") != "1.2":
        raise ValueError("not XLIFF version 1.2")
    files = [c for c in root if local(c.tag) == "file"]
    if len(files) != 1:
        raise ValueError("expected exactly one <file>")
    bodies = [c for c in files[0] if local(c.tag) == "body"]
    if len(bodies) != 1:
        raise ValueError("expected exactly one <body>")
    units, seen = [], set()
    for unit in (c for c in bodies[0] if local(c.tag) == "trans-unit"):
        uid = unit.get("id", "")
        if uid == "" or uid in seen:
            raise ValueError(f'missing or duplicate trans-unit id "{uid}"')
        seen.add(uid)
        sources = [c for c in unit if local(c.tag) == "source"]
        targets = [c for c in unit if local(c.tag) == "target"]
        if len(sources) != 1 or len(targets) > 1:
            raise ValueError(f"unit {uid} needs one <source> and at most one <target>")
        units.append(
            (uid, flatten(sources[0]), flatten(targets[0]) if targets else None)
        )
    count = lambda name: sum(1 for e in root.iter() if local(e.tag) == name)
    if count("trans-unit") != len(units) or count("target") != sum(
        1 for u in units if u[2] is not None
    ):
        raise ValueError("trans-unit or target in an unexpected place")
    return files[0].get("target-language", ""), units


def placeholders(text):
    out = []
    for token in PLACEHOLDER_RE.findall(text):
        body = token[3:-1]
        pid, _, equiv = body.partition(":")
        out.append((pid, equiv))
    return out


def target_matches_source(source, target):
    """None when the target keeps the source's placeholders and markup, else why not."""
    sh, th = placeholders(source), placeholders(target)
    if sorted(p[0] for p in sh) != sorted(p[0] for p in th):
        return "placeholders differ from the source"
    equiv_of = dict(sh)
    source_equivs = {p[1] for p in sh}
    skeleton = lambda e: EQUIV_CODE_RE.sub("${}", e)
    for pid, equiv in th:
        expected = equiv_of.get(pid, "")
        if equiv == expected:
            continue
        if equiv in source_equivs:
            return "placeholders are swapped"
        want, got = skeleton(expected), skeleton(equiv)
        if got != want and (MARKUP_RE.search(want) or MARKUP_RE.search(got)):
            return "placeholder markup differs from the source"
    st, tt = PLACEHOLDER_RE.sub("", source), PLACEHOLDER_RE.sub("", target)
    if sorted(TAG_RE.findall(st)) != sorted(TAG_RE.findall(tt)):
        return "markup differs from the source"
    stray = lambda s: TAG_RE.sub("", s).count("<")
    if stray(st) != stray(tt):
        return 'stray "<" in the translation'
    return None


def base_sources(base, folder):
    """Source text by unit id, from every catalog in the folder on the base commit."""
    sources = {}
    names = git("ls-tree", "--name-only", base, f"{folder}/").decode().split("\n")
    for name in filter(None, names):
        if not name.endswith(".xlf"):
            continue
        try:
            _, units = parse(git("show", f"{base}:{name}"))
        except (ValueError, subprocess.CalledProcessError):
            continue
        for uid, source, _ in units:
            sources.setdefault(uid, source)
    return sources


def main():
    base, head = sys.argv[1], sys.argv[2]
    head_ref = sys.argv[3] if len(sys.argv) > 3 else ""
    changed = git("diff", "--name-status", "--no-renames", f"{base}...{head}")
    failed = False

    def fail(path, msg):
        nonlocal failed
        failed = True
        print(f"::error file={path}::{msg}")

    checked = 0
    for line in changed.decode().splitlines():
        status, path = line.split("\t", 1)
        if status == "D":
            continue
        match = FILE_RE.match(path)
        if not match:
            if head_ref.startswith("weblate"):
                fail(path, "A Weblate PR may only change <project>/<locale>.xlf files.")
            continue
        folder, locale = match.groups()
        checked += 1
        try:
            language, units = parse(git("show", f"{head}:{path}"))
        except (ValueError, subprocess.CalledProcessError) as e:
            fail(path, str(e))
            continue
        if language.replace("_", "-") != locale.replace("_", "-"):
            fail(path, f'target-language is "{language}" but the file is {locale}.xlf.')
            continue
        sources = base_sources(base, folder)
        bad = 0
        for uid, source, target in units:
            if target is None or target.strip() == "":
                continue
            ref = sources.get(uid)
            if ref is None:
                # No source to compare with, so only plain text is safe.
                if "\x00" in target or "<" in target:
                    print(f"::warning file={path}::unit {uid} has markup and is not in {base[:7]}, offshoot will drop it.")
                continue
            why = target_matches_source(ref, target)
            if why:
                bad += 1
                fail(path, f"unit {uid}: {why}")
        print(f"{path}: {len(units)} units, {bad} failed")
    print(f"checked {checked} translation file(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
