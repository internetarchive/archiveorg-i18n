#!/usr/bin/env python3
"""Print the tool calls an agent step was denied: tool name and file path only.

Usage: print_denials.py <execution_file>...
The logs are public, so nothing else from a call is printed.
"""
import json
import sys


def denials(path):
    try:
        with open(path) as f:
            messages = json.load(f)
    except (OSError, ValueError):
        return None
    result = next((m for m in reversed(messages) if m.get("type") == "result"), {})
    return result.get("permission_denials", [])


def main(paths):
    for path in paths:
        if not path:
            continue
        found = denials(path)
        if found is None:
            print(f"{path}: no readable execution file")
            continue
        print(f"{path}: {len(found)} denied")
        for d in found:
            tool_input = d.get("tool_input") or {}
            target = tool_input.get("file_path") or tool_input.get("path") or ""
            # The path comes from the agent, so print it escaped and bounded.
            print(f"  {d.get('tool_name')} {json.dumps(str(target))[:200]}")


if __name__ == "__main__":
    main(sys.argv[1:])
